"""Checks a connected board end to end. Close Deckhand first: it uses the same port.
   python tests/board_check.py [firmware.bin]      (a firmware file is sent before the checks)
It uses a throwaway profile, so your own buttons are not touched, but the board shows test pages
until Deckhand next connects."""
import copy, ctypes, os, random, sys, tempfile, time, zlib

os.environ["DECKHAND_HOME"] = tempfile.mkdtemp(prefix="deckhand-check-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
from deckhand import firmware, profile, render
from deckhand.device import DeviceError
from deckhand.server import App

fails = 0
def ok(name, good, extra=""):
    global fails
    fails += not good
    print(("PASS " if good else "FAIL ") + name, extra, flush=True)
def until(f, secs=6):
    end = time.time() + secs
    while time.time() < end:
        if f(): return True
        time.sleep(0.02)
    return False

app = App()
events = []
real = app.on_device
def spy(e):
    if e["evt"] != "link": events.append(e)
    real(e)
app.dev.on_event = spy
app.store.data["settings"]["autoSync"] = app.store.data["settings"]["autoPages"] = False
app.start()
dev = app.dev
ok("connects", until(lambda: dev.connected, 12), dev.error)
if not dev.connected: sys.exit(1)
print("     ", dev.info)

if len(sys.argv) > 1:
    data = open(sys.argv[1], "rb").read()
    t = time.time()
    firmware.update(dev, data, lambda f: None)
    took = time.time() - t
    until(lambda: not dev.connected, 8)
    back = until(lambda: dev.connected, 15)
    ok("firmware update", back and dev.info["fw"] == firmware.version_of(data), f"{took:.0f} s, {dev.retries} resent, now {dev.info and dev.info['fw']}")

P = app.store.data
main, second = P["pages"][0], P["pages"][1]
main["buttons"] = {
    "0": {"label": "tap", "bg": "#33415c", "fg": "#ffffff", "tap": [{"type": "hotkey", "keys": "f24"}], "hold": [{"type": "hotkey", "keys": "f23"}]},
    "1": {"label": "page", "bg": "#33415c", "fg": "#ffffff", "tap": [{"type": "page", "page": second["id"]}]},
    "2": {"label": "cmd", "bg": "#33415c", "fg": "#ffffff", "tap": [{"type": "command", "shell": "cmd", "command": f'echo hi> "{profile.HOME}\\ran.txt"'}]},
}
app.store.data = profile.clean(P)
t = time.time(); app.sync(); ok("sends layout", dev.info["pages"] == 2, f"{time.time() - t:.2f} s")
dev.request("page", page=main["id"])
rects = render.grid_rects(5, 3, True)
mid = lambda i: (rects[i][0] + rects[i][2] // 2, rects[i][1] + rects[i][3] // 2)
def tap(i, ms=80, **kw):
    events.clear(); x, y = mid(i); dev.request("tap", x=x, y=y, ms=ms, **kw)
got = ctypes.windll.user32.GetAsyncKeyState
F23, F24 = 0x86, 0x87

shot = dev.screenshot(); x, y, w, h = rects[0]
want = render.tile(main["buttons"]["0"], w, h, P["settings"]["background"], profile.ICONS)
near = max(abs(a - b) for a, b in zip(shot.crop((x, y, x + w, y + h)).tobytes(), want.tobytes()))
ok("screen matches the editor's picture", near <= 8, f"largest color difference {near}")

got(F24); got(F23); tap(0)
ok("tap reaches the PC", until(lambda: any(e["evt"] == "press" for e in events)))
ok("tap types its key", until(lambda: got(F24) & 0x8001, 2) or dev.info["usbKeys"])
time.sleep(.2); got(F24); got(F23); tap(0, ms=800)
ok("hold runs the hold action", until(lambda: got(F23) & 0x8001, 3) or any(e.get("kind") == "hold" for e in events))
time.sleep(.5); ok("hold does not also tap", sum(e["evt"] == "press" for e in events) == 1)
tap(2); ok("command runs", until(lambda: (profile.HOME / "ran.txt").exists()))
tap(1); ok("page button", until(lambda: any(e.get("page") == second["id"] and e["evt"] == "page" for e in events)))
events.clear(); dev.request("tap", x=200, y=200, x2=600, y2=210, ms=200)
ok("swipe right goes back", until(lambda: any(e.get("page") == main["id"] and e["evt"] == "page" for e in events)))
time.sleep(.3); ok("swipe presses nothing", not any(e["evt"] == "press" for e in events))
dev.request("sleep", on=True); tap(0); time.sleep(.6); ok("first touch only wakes the screen", not events)
tap(0); ok("next touch works", until(lambda: any(e["evt"] == "press" for e in events)))

dev.request("tap", x=mid(14)[0], y=mid(14)[1], ms=400); time.sleep(.15); dev.request("page", page=second["id"]); time.sleep(.5); events.clear()
ok("page change under a finger", dev.request("hello")["page"] == second["id"] and not events); dev.request("page", page=main["id"])

# Knobs, with a pretend knob board inside the firmware: everything but the wires is the real thing.
hk = lambda k: [{"type": "hotkey", "keys": k}]
P = app.store.data
P["knobs"][0] = {"label": "Keys", "left": hk("f23"), "right": hk("f24"), "press": hk("f22"), "hold": []}
P["knobs"][1] = {"label": "Pages", "left": [{"type": "page", "page": "prev"}], "right": [{"type": "page", "page": "next"}], "press": [], "hold": hk("f21")}
P["pages"][1]["knobs"] = {"0": {"label": "Other", "left": [], "right": [{"type": "command", "shell": "cmd", "command": f'echo x>> "{profile.HOME}\\turns.txt"'}], "press": [], "hold": []}}
app.store.data = profile.clean(P); app.sync()
knob = lambda **kw: dev.request("knob", **kw)
seen = lambda: [(e["knob"], e["kind"]) for e in events if e["evt"] == "knob"]
turns = lambda i, kind: sum(e["n"] for e in events if e["evt"] == "knob" and (e["knob"], e["kind"]) == (i, kind))
real_board = dev.info["knobs"]
knob(fake=True); time.sleep(.3)
ok("knob board is found", until(lambda: dev.connected and dev.info["knobs"], 5), "a real one is connected too" if real_board else "")
time.sleep(.3); ok("nothing moves by itself", not seen(), seen())
got(F24); events.clear(); knob(i=0, turn=3)
ok("turning right, three clicks", until(lambda: turns(0, "right") == 3) and until(lambda: got(F24) & 0x8001, 2) or dev.info["usbKeys"], seen())
shot = dev.screenshot().crop((132, 476, 188, 480)); time.sleep(.4); after = dev.screenshot().crop((132, 476, 188, 480))
got(F23); events.clear(); knob(i=0, turn=-2)
ok("turning left, two clicks", until(lambda: turns(0, "left") == 2) and until(lambda: got(F23) & 0x8001, 2) or dev.info["usbKeys"], seen())
events.clear()
for _ in range(30): knob(i=0, turn=1)
ok("fast turning loses nothing", until(lambda: turns(0, "right") == 30), turns(0, "right"))
events.clear(); knob(i=0, ms=60); ok("knob press", until(lambda: seen() == [(0, "press")]), seen())
time.sleep(.3); events.clear(); knob(i=1, ms=800); ok("knob hold", until(lambda: (1, "hold") in seen(), 2) and not time.sleep(.6) and seen() == [(1, "hold")], seen())
events.clear(); knob(i=0, ms=300); time.sleep(.1); knob(i=0, turn=2); time.sleep(.5); ok("turns while pressed don't count", seen() == [(0, "press")], seen())
events.clear(); knob(i=1, turn=1); ok("knob changes the page", until(lambda: any(e["evt"] == "page" and e["page"] == second["id"] for e in events)))
events.clear(); knob(i=0, turn=3); ran = profile.HOME / "turns.txt"
ok("a page's own knob, run by the PC", until(lambda: ran.exists() and len(ran.read_text().split()) == 3), seen())
events.clear(); dev.request("sleep", on=True); knob(i=0, turn=1); ok("works while the screen is off", until(lambda: turns(0, "right") == 1))
P = app.store.data; P["settings"].update(knobReverse=True, knobMirror=True); app.store.data = profile.clean(P); app.sync(); dev.request("page", page=main["id"])
events.clear(); knob(i=3, turn=1); ok("reversed and counted from the other end", until(lambda: turns(0, "left") == 1), seen())
knob(fake=False); ok("knob board removed", real_board or until(lambda: not dev.info["knobs"], 5))
events.clear(); time.sleep(.3); ok("and nothing fires", not seen(), seen())
P = app.store.data; P["settings"].update(knobReverse=False, knobMirror=False); app.store.data = profile.clean(P); app.sync()

crc = dev.info["layout"]
def refused(kind, data):
    try: dev.transfer(kind, data)
    except DeviceError as e: return str(e)
r = refused("layout", random.randbytes(9000)); ok("refuses a damaged layout", bool(r), r or "")
r = refused("firmware", random.randbytes(200000)); ok("refuses damaged firmware", bool(r), r or "")
ok("keeps the old layout", dev.request("hello")["layout"] == crc)
dev.request("reboot"); until(lambda: not dev.connected, 5); until(lambda: dev.connected, 12)
ok("layout survives a restart", dev.connected and dev.info["layout"] == crc)

big = copy.deepcopy(app.store.data); big["grid"] = {"cols": 5, "rows": 3}; big["pages"] = []
files = []
for i in range(6):
    im = Image.effect_noise((3, 3), 90).resize((256, 256), Image.BICUBIC).convert("RGB")
    files.append(app.add_icon(Image.merge("RGB", [im.getchannel(0), im.getchannel(1).rotate(90), im.getchannel(2).rotate(180)])))
for n in range(10):
    big["pages"].append({"id": f"big{n}", "name": f"Big {n}", "apps": [], "buttons": {str(s): {"label": f"{n}-{s}", "bg": "#1f6f8b", "fg": "#ffffff",
        "icon": {"kind": "image", "file": files[(s + n) % 6], "cover": True}, "tap": [{"type": "page", "page": "next"}]} for s in range(15)}})
app.store.data = profile.clean(big); blob = profile.compile_layout(app.store.data)
r = refused("layout", bytes(4 * 1024 * 1024 + 1)); ok("refuses a layout that is too large", bool(r), r or "")
t = time.time(); dev.send_layout(blob); ok("10 pages of photos", dev.info["pages"] == 10, f"{len(blob) / 1e6:.1f} MB in {time.time() - t:.0f} s, {dev.retries} resent")
slow = 0
for n in list(range(10)) * 2:
    t = time.time(); dev.request("page", page=f"big{n}"); slow = max(slow, time.time() - t)
d = dev.request("diag"); before = d["badFrames"]
for i in range(20):
    dev.request("tap", x=600 if i % 2 else 200, y=240, x2=200 if i % 2 else 600, y2=245, ms=100); time.sleep(.45)
d = dev.request("diag"); ok("swiping leaves the picture whole", d["badFrames"] == before, f"{d['badFrames'] - before} pictures cut short")
ok("turning through them", slow < 1.2, f"slowest {slow * 1000:.0f} ms, {d['psram'] // 1024} KB PSRAM and {d['heap'] // 1024} KB RAM free")
crc = dev.info["layout"]
dev.request("begin", timeout=10, kind="layout", size=4 * 1024 * 1024, crc=0); dev.request("abort", timeout=10)
h = dev.request("hello"); ok("makes room for a large layout, and keeps the old one if it never arrives", h["layout"] == crc and h["page"] == "big9", h["page"])
app.dev.stop()
print("all passed" if not fails else f"{fails} failed"); sys.exit(bool(fails))
