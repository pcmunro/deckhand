"""Checks a board connected through the port marked USB, where it types like a real keyboard. Close Deckhand first.
   python tests/board_usb.py
It listens to the keyboard and stops the board's test keys before any program sees them, so nothing is typed anywhere.
Don't type for the second or so in which it checks text. Like board_check.py it uses a throwaway profile."""
import ctypes, os, sys, tempfile, threading, time
from ctypes import wintypes

os.environ["DECKHAND_HOME"] = tempfile.mkdtemp(prefix="deckhand-check-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import actions, keys, profile, recorder, render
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
        time.sleep(0.005)
    return False

user32 = recorder.user32
STOP = keys.MEDIA["stop"][1]
heard, everything = [], False   # heard: (seconds, virtual key, 1 down or 0 up, typed by a program)
MODS = {0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl"}
TEST = {0x84: "f21", 0x85: "f22", 0x86: "f23", 0x87: "f24", STOP: "stop"}

@recorder._HOOK
def hear(code, what, at):
    if code == 0:
        k = ctypes.cast(at, ctypes.POINTER(recorder._KEY)).contents
        if everything or k.vk in TEST or k.vk in MODS:
            heard.append((time.perf_counter(), k.vk, int(what in (0x100, 0x104)), bool(k.flags & 0x10)))
        if k.vk in TEST or (everything and not k.flags & 0x10): return 1
    return user32.CallNextHookEx(None, code, what, at)

def listen():
    if not user32.SetWindowsHookExW(13, hear, None, 0): print("can't listen to the keyboard"); os._exit(1)
    ready.set(); m = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0: pass
ready = threading.Event(); threading.Thread(target=listen, daemon=True).start(); ready.wait(5)
names = lambda: [({**MODS, **TEST}.get(v, hex(v)), d) for _, v, d, _ in heard]
def quiet(secs=.25):  # until nothing new has been typed for a while
    n = -1
    while n != len(heard): n = len(heard); time.sleep(secs)

app = App(); dev = app.dev
app.store.data["settings"].update(autoSync=False, autoPages=False)
app.start()
ok("connects", until(lambda: dev.connected, 12), dev.error)
if not dev.connected: sys.exit(1)
ok("through the USB port, ready to type", dev.info["link"] == "usb" and dev.info["usbKeys"], f"{dev.port}, firmware {dev.info['fw']}")
if not dev.info["usbKeys"]: sys.exit(1)

TEXT = "Good game! 09 aZ @#$%^&*() -_=+ [{]} \\| ;: '\" ,<.>/? `~"
b = lambda *tap, **x: {"label": "t", "bg": "#33415c", "fg": "#ffffff", "tap": list(tap), **x}
hk = lambda k: {"type": "hotkey", "keys": k}
long = {"type": "macro", "timing": True, "times": 1, "events": [[0, "f22", 1], [3000, "f22", 0], [10, "f21", 1], [20, "f21", 0]]}
short = {"type": "macro", "timing": True, "times": 3, "events": [[0, "shift", 1], [40, "f23", 1], [90, "f24", 1], [30, "f23", 0], [30, "f24", 0], [20, "shift", 0]]}
P = app.store.data; one = P["pages"][0]
one["buttons"] = {"0": b(hk("ctrl+shift+f24"), hold=[hk("f23")]), "1": b({"type": "media", "key": "stop"}), "2": b({"type": "text", "text": TEXT}),
                  "3": b(short), "4": b(long), "5": b(hk("f22"))}
P["knobs"][0] = {"label": "K", "left": [hk("f23")], "right": [hk("f24")], "press": [hk("f22")], "hold": []}
app.store.data = P = profile.clean(P); one = P["pages"][0]
t = time.time(); app.sync(); print(f"      layout sent in {time.time() - t:.2f} s"); dev.request("page", page=one["id"]); dev.info["page"] = one["id"]
rects = render.grid_rects(5, 3, True)
def tap(i, ms=80): x, y, w, h = rects[i]; heard.clear(); dev.request("tap", x=x + w // 2, y=y + h // 2, ms=ms)

want = [("ctrl", 1), ("shift", 1), ("f24", 1), ("f24", 0), ("ctrl", 0), ("shift", 0)]
t = time.perf_counter(); tap(0); until(lambda: len(heard) >= 6); quiet()
ok("a shortcut is typed once, by the board", sorted(names()[:2]) == want[:2] and names()[2:3] == want[2:3] and sorted(names()[3:]) == sorted(want[3:]) and not any(h[3] for h in heard), names())
ok("and at once", heard and heard[0][0] - t < .2, f"{(heard[0][0] - t) * 1000 - 80:.0f} ms after the finger lifts" if heard else "")
tap(0, 800); until(lambda: len(heard) >= 2); quiet(.6); ok("holding types the other shortcut only", names() == [("f23", 1), ("f23", 0)], names())
tap(1); until(lambda: len(heard) >= 2); quiet(); ok("media keys", names() == [("stop", 1), ("stop", 0)], names())

if actions.us_keyboard():
    everything = True; tap(2); until(lambda: len(heard) > 2 * len(TEXT.replace(" ", "")), 6); quiet(.4); everything = False
    out, shift, state, buf = "", False, (ctypes.c_ubyte * 256)(), ctypes.create_unicode_buffer(8)
    for _, vk, down, prog in heard:
        if prog: continue
        if vk in (0xA0, 0xA1): shift = bool(down)
        elif down:
            state[0x10] = 0x80 if shift else 0
            n = user32.ToUnicode(vk, user32.MapVirtualKeyW(vk, 0), state, buf, 8, 4); out += buf[:n] if n > 0 else "?"
    ok("text comes out letter for letter", out == TEXT, repr(out) if out != TEXT else f"{len(TEXT)} characters in {heard[-1][0] - heard[0][0]:.2f} s")
else: print("SKIP text: this keyboard language is typed by the app")

tap(3); until(lambda: len(heard) >= 18); quiet()
due = [sum(e[0] for e in short["events"][: i + 1]) for i in range(6)]
ok("a macro, three times over", [(k, d) for k, d in names()] == [(e[1], e[2]) for e in short["events"]] * 3, "" if len(heard) == 18 else names())
ok("with its timing", len(heard) == 18 and max(abs((heard[i][0] - heard[0][0]) * 1000 - due[i]) for i in range(6)) < 20, [round((h[0] - heard[0][0]) * 1000) for h in heard[:6]])
tap(4); until(lambda: heard); time.sleep(.3); x, y, w, h = rects[4]; t = time.perf_counter(); dev.request("tap", x=x + w // 2, y=y + h // 2, ms=80); until(lambda: len(heard) >= 2, 2); quiet()
ok("a second press stops it and lets go of the key", names() == [("f22", 1), ("f22", 0)] and heard[-1][0] - t < .4, names())

dev.request("knob", fake=True); until(lambda: dev.info and dev.info["knobs"], 5); heard.clear()
for _ in range(20): dev.request("knob", i=0, turn=1)
until(lambda: len(heard) >= 40); quiet(); ok("fast knob turning, 20 clicks", names() == [("f24", 1), ("f24", 0)] * 20, len(heard)); dev.request("knob", fake=False)

# With the app gone: a finger that lifts well after the board has noticed.
ok("works again and again", all((tap(5), until(lambda: len(heard) >= 2))[1] for _ in range(5)))
quiet(); tap(5, 8000); lifted = time.perf_counter() + 8; dev.stop()
until(lambda: len(heard) >= 2, 10); quiet()
ok("types with the app closed", names() == [("f22", 1), ("f22", 0)] and heard[0][0] > lifted - .5, names())
print("all passed" if not fails else f"{fails} failed"); sys.stdout.flush(); os._exit(bool(fails))
