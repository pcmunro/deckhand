"""Checks live buttons, on/off buttons and macros on a connected board. Close Deckhand first.
   python tests/board_features.py [firmware.bin]      (a firmware file is sent before the checks)
Like board_check.py it uses a throwaway profile."""
import os, random, sys, tempfile, time, zlib

os.environ["DECKHAND_HOME"] = tempfile.mkdtemp(prefix="deckhand-check-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import actions, firmware, keys, profile, recorder, render
from deckhand.device import DeviceError
from deckhand.server import App

fails = 0
def ok(name, good, extra=""):
    global fails
    fails += not good
    print(("PASS " if good else "FAIL ") + name, extra, flush=True)
def until(f, secs=4):
    end = time.time() + secs
    while time.time() < end:
        if f(): return True
        time.sleep(0.02)
    return False

app = App(); dev = app.dev
app.store.data["settings"].update(autoSync=False, autoPages=False)
app.start()
ok("connects", until(lambda: dev.connected, 12), dev.error)
if not dev.connected: sys.exit(1)
if len(sys.argv) > 1:
    data = open(sys.argv[1], "rb").read()
    firmware.update(dev, data, lambda f: None)
    until(lambda: not dev.connected, 8)
    ok("firmware update", until(lambda: dev.connected, 15) and dev.info["fw"] == firmware.version_of(data), dev.info and dev.info["fw"])

hk = lambda k: [{"type": "hotkey", "keys": k}]
F21, F22, F23, F24 = (keys.KEYS[k][0] for k in ("f21", "f22", "f23", "f24"))
short = {"type": "macro", "timing": True, "times": 2, "events": [[0, "shift", 1], [50, "f23", 1], [120, "f24", 1], [40, "f23", 0], [30, "f24", 0], [10, "shift", 0]]}
long = {"type": "macro", "timing": True, "times": 1, "events": [[0, "f22", 1], [100, "f22", 0], [4000, "f21", 1], [100, "f21", 0]]}
P = app.store.data
one, two = P["pages"][0], P["pages"][1]
switch = {"label": "Off", "bg": "#33415c", "fg": "#ffffff", "tap": hk("f24"), "state": {"kind": "press"}, "on": {"label": "On", "bg": "#2e7d5b"}}
one["buttons"] = {"0": {"label": "CPU", "bg": "#33415c", "fg": "#ffffff", "tap": [], "live": {"kind": "cpu"}}, "1": switch,
                  "2": {"label": "short", "bg": "#33415c", "fg": "#ffffff", "tap": [short]}, "3": {"label": "long", "bg": "#33415c", "fg": "#ffffff", "tap": [long]},
                  "4": {**switch, "label": "Two", "tap": [{"type": "page", "page": two["id"]}], "on": {"label": "Two on", "tap": hk("f22")}},
                  "5": {"label": "", "bg": "#1f6f8b", "fg": "#ffffff", "tap": [], "live": {"kind": "clock"}}}
two["buttons"] = {"0": {"label": "back", "bg": "#33415c", "fg": "#ffffff", "tap": [{"type": "page", "page": one["id"]}]}, "1": {**switch, "label": "Far"}}
app.store.data = P = profile.clean(P); one, two = P["pages"][0], P["pages"][1]
app.sync(); dev.request("page", page=one["id"]); dev.info["page"] = one["id"]
rects = render.grid_rects(5, 3, True); back = P["settings"]["background"]
def tap(i, ms=80):
    x, y, w, h = rects[i]; dev.request("tap", x=x + w // 2, y=y + h // 2, ms=ms); time.sleep(ms / 1000 + .05)  # a screenshot would hide it from the board
def showing(i, look):
    x, y, w, h = rects[i]
    got = dev.screenshot().crop((x, y, x + w, y + h)).tobytes()
    return max(abs(a - b) for a, b in zip(got, render.tile(look, w, h, back, profile.ICONS).tobytes())) <= 8
live = app.live
def now(i, page=one): return live.look(page["buttons"][str(i)], (page["id"], i))

ok("board can show live buttons", until(lambda: dev.looks is not None), dev.info["fw"])
until(lambda: (one["id"], 5) in live.sent)
ok("the time is on the screen", until(lambda: showing(5, now(5))), now(5)["value"])
frozen = {"label": "CPU", "bg": "#33415c", "fg": "#ffffff", "value": "73%", "level": 73}
real, live.senses._cpu = live.senses._cpu, lambda: 73
ok("processor load is on the screen", until(lambda: showing(0, frozen)))
tap(1); ok("a press switches the look", until(lambda: showing(1, {**switch, **switch["on"]})))
t = time.time(); tap(1); until(lambda: live.sent.get((one["id"], 1)) is None); took = time.time() - t - .08
ok("and back", until(lambda: showing(1, switch)), f"{took * 1000:.0f} ms after the finger lifts")
live.flipped[(two["id"], 1)] = True; live.poke(); until(lambda: (two["id"], 1) in live.sent)
dev.request("page", page=two["id"]); ok("a button on another page is already right when it appears", showing(1, {**switch, "label": "On", "bg": "#2e7d5b"}))
dev.info["page"] = one["id"]; dev.request("page", page=one["id"])
tap(4); ok("on/off with its own steps: first press", until(lambda: dev.request("hello")["page"] == two["id"]))
tap(0); until(lambda: dev.request("hello")["page"] == one["id"]); time.sleep(.3)
combo, pressed = actions.press_combo, []
actions.press_combo = lambda c: (pressed.append(c), combo(c))
tap(4); ok("second press does the other thing", until(lambda: pressed == ["f22"]) and dev.request("hello")["page"] == one["id"])

for bad in (lambda: dev.send_look("nope", 0, zlib.compress(b"x")), lambda: dev.send_look(one["id"], 2, random.randbytes(6000))):
    try: bad(); err = ""
    except DeviceError as e: err = str(e)
    ok("refuses a wrong picture", bool(err), err)
ok("and keeps showing the old one", showing(2, one["buttons"]["2"]))

# Macros played by the board itself. No USB cable needed: it writes down what it would type.
wired = dev.info["usbKeys"]  # through the port marked USB the board really types
dev.request("keys", fake=True); ok("board can type", until(lambda: dev.info["usbKeys"], 5))
tap(2); time.sleep(1.4)
rows = dev.request("keys")["typed"]
want = [(0, 2, []), (50, 2, [F23]), (170, 2, [F23, F24]), (210, 2, [F24]), (240, 2, []), (250, 0, [])]
want += [(t + 310, m, k) for t, m, k in want] + [(560, 0, [])]
ok("macro: the right keys in the right order", [(r[1], r[2:]) for r in rows] == [w[1:] for w in want], [r[1:] for r in rows])
ok("macro: with the recorded timing", max(abs(r[0] - w[0]) for r, w in zip(rows, want)) <= 15, [r[0] - w[0] for r, w in zip(rows, want)])
dev.request("keys", fake=True); tap(3); until(lambda: len(dev.request("keys")["typed"]) == 2)
slow = 0
for page in (two, one) * 6:
    t = time.time(); dev.request("page", page=page["id"]); slow = max(slow, time.time() - t)
ok("the screen stays quick while a macro runs", slow < .3 and dev.request("keys")["running"] >= 0, f"slowest page change {slow * 1000:.0f} ms")
tap(3); time.sleep(.5); r = dev.request("keys")
ok("a second press stops it with no key left down", r["running"] == -1 and r["typed"][-1][1:] == [0] and not any(F21 in x[2:] for x in r["typed"]), r["typed"])
dev.request("keys", fake=False); wired or until(lambda: not dev.info["usbKeys"], 5)

# The same macro typed for real, heard by the real recorder.
who = "board" if wired else "PC"
rec = recorder.Recorder(injected=not wired); rec.start(); tap(2); time.sleep(1.6); heard = rec.stop()
ok(f"macro typed by the {who}, recorded again", [e[1:] for e in heard] == [e[1:] for e in short["events"]] * 2, heard)
gaps = [abs(a[0] - b[0]) for a, b in zip(heard, profile.macro_times(profile._macro(short)))][1:]
ok("with the recorded timing", bool(gaps) and max(gaps) <= 35, gaps)
n = len(app.log); tap(3); time.sleep(.5); tap(3); ok(f"the {who}'s macro stops on a second press", dev.request("keys")["running"] == -1 if wired else until(lambda: any("stopped" in r["text"] for r in app.log[n:]), 2) and until(lambda: app.running is None, 1))

d = dev.request("diag"); t = time.time(); count = 0
while time.time() - t < 8:
    value = count % 101; live.senses._cpu = lambda: value; live.poke(); count += 1
    if count % 8 == 0: dev.request("tap", x=600 if count % 16 else 200, y=240, x2=200 if count % 16 else 600, y2=245, ms=90)
    time.sleep(.06)
e = dev.request("diag"); ok("many updates while swiping leave the picture whole", e["badFrames"] == d["badFrames"], f"{e['badFrames'] - d['badFrames']} cut short, {count} updates")
time.sleep(1); f = dev.request("diag"); ok("no memory is lost", abs(f["psram"] - d["psram"]) < 400_000 and abs(f["heap"] - d["heap"]) < 20_000, (d["psram"] - f["psram"], d["heap"] - f["heap"]))
dev.request("page", page=one["id"]); dev.info["page"] = one["id"]; live.senses._cpu = lambda: 73; live.poke(); until(lambda: showing(0, frozen))
dev.busy = True; time.sleep(7); alone = showing(0, one["buttons"]["0"]); dev.busy = False
ok("without the app, stored pictures come back instead of old numbers", alone)
ok("and the live ones return with it", until(lambda: showing(0, frozen), 8))
dev.stop(); print("all passed" if not fails else f"{fails} failed"); sys.exit(bool(fails))
