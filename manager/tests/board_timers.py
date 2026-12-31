"""Checks timers, the stopwatch and sound buttons on a connected board. Close Deckhand first. Its sounds are silent.
   python tests/board_timers.py"""
import os, sys, tempfile, time

os.environ["DECKHAND_HOME"] = tempfile.mkdtemp(prefix="deckhand-check-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_sounds_timers import silence
from deckhand import profile, render, sounds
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
        time.sleep(0.01)
    return False

app = App(); dev, live = app.dev, app.live
app.store.data["settings"].update(autoSync=False, autoPages=False)
app.start()
ok("connects", until(lambda: dev.connected, 12), dev.error)
if not dev.connected: sys.exit(1)
clip, ring = sounds.board.add("clip.wav", silence(2))["file"], sounds.board.add("ring.wav", silence(.5))["file"]
P = app.store.data; one, two = P["pages"][:2]
T = {"label": "", "bg": "#33415c", "tap": [{"type": "timer", "do": "toggle"}], "hold": [{"type": "timer", "do": "reset"}], "state": {"kind": "timer"}, "on": {"bg": "#2e7d5b"}}
one["buttons"] = {"0": {**T, "live": {"kind": "timer", "secs": 4, "alarm": ring}}, "1": {**T, "live": {"kind": "stopwatch"}},
                  "2": {"label": "Clip", "bg": "#6b3fa0", "tap": [{"type": "sound", "file": clip}], "state": {"kind": "clip"}, "on": {"bg": "#2e7d5b"}},
                  "3": {"label": "Stop", "bg": "#8c2f39", "tap": [{"type": "sound", "do": "stop"}]}, "4": {"label": "slow", "tap": [{"type": "wait", "ms": 6000}, {"type": "command", "shell": "cmd", "command": "exit 0"}]}}
two["buttons"] = {}
app.store.data = P = profile.clean(P); one, two = P["pages"][:2]
app.sync(); dev.request("page", page=one["id"]); dev.info["page"] = one["id"]; until(lambda: dev.looks is not None)
rects = render.grid_rects(5, 3, True); back = P["settings"]["background"]
def tap(i, ms=80): x, y, w, h = rects[i]; dev.request("tap", x=x + w // 2, y=y + h // 2, ms=ms); time.sleep(ms / 1000 + .05)
def showing(i, want):
    x, y, w, h = rects[i]; got = dev.screenshot().crop((x, y, x + w, y + h)).tobytes()
    return max(abs(a - b) for a, b in zip(got, render.tile(want, w, h, back, profile.ICONS).tobytes())) <= 8
timer = lambda v, lvl, label="Timer", bg="#33415c": {"label": label, "bg": bg, "fg": "#ffffff", "value": v, "level": lvl}
watch = lambda v, label="Stopwatch", bg="#33415c": {"label": label, "bg": bg, "fg": "#ffffff", "value": v}
at = lambda i: (one["id"], i)

ok("a timer waits at its start", until(lambda: showing(0, timer("0:04", 100))))
tap(0); ok("a press starts it", until(lambda: at(0) in live.clocks) and until(lambda: showing(0, timer("0:03", 75, bg="#2e7d5b")), 2))
tap(0); c = live.clocks[at(0)]; ok("another pauses it", c.since is None and until(lambda: showing(0, timer("0:03", 75, "Paused"))), f"{c.before:.2f} s counted")
tap(0); t = time.monotonic(); left = 4 - c.total(); ok("it rings on time", until(lambda: c.rang is not None, 5) and abs(c.rang - t - left) < .05, f"{(c.rang - t - left) * 1000:.0f} ms off")
seen = []
until(lambda: seen.append("red" if (p := dev.screenshot().getpixel((rects[0][0] + 20, rects[0][1] + 20)))[0] > 180 else "own" if p[2] > p[1] else "other") or
      "own" in seen and "red" in seen[seen.index("own"):], 4); ok("it blinks", "own" in seen and "red" in seen[seen.index("own"):], seen)
ok("and sounds", until(lambda: any(k.name.startswith("alarm") for k in sounds.board.clips), 1))
tap(0); ok("a press ends that", until(lambda: at(0) not in live.clocks and not sounds.board.clips) and until(lambda: showing(0, timer("0:04", 100))))
tap(1); t = time.monotonic(); ok("the stopwatch counts", until(lambda: showing(1, watch("0:02", bg="#2e7d5b")), 4), f"shown {time.monotonic() - live.clocks[at(1)].since:.2f} s after its start")
tap(1, 800); ok("holding sets it back", until(lambda: at(1) not in live.clocks) and until(lambda: showing(1, watch("0:00"))))

tap(0); dev.request("page", page=two["id"]); dev.info["page"] = two["id"]; n = dev.request("diag")["badFrames"]
ok("a timer rings while another page is shown", until(lambda: live.clocks[at(0)].rang is not None, 6))
dev.request("page", page=one["id"]); dev.info["page"] = one["id"]; live.poke(); ok("and shows it on return", until(lambda: showing(0, timer("0:00", 0, "Time's up", "#c8502b")), 3)); tap(0)
dev.request("sleep", on=True); live.clock(at(0), "toggle"); until(lambda: live.clocks[at(0)].rang is not None, 6); time.sleep(.6)
before = len(app.log); tap(0); ok("a finished timer wakes the screen", until(lambda: at(0) not in live.clocks, 2))  # a touch on a dark screen would only wake it

purple, green = ({"label": "Clip", "bg": b, "fg": "#ffffff"} for b in ("#6b3fa0", "#2e7d5b"))
tap(4); t = time.time(); tap(2); ok("a sound starts, even while another button is busy", until(lambda: sounds.board.playing({clip}), 2), f"{(time.time() - t - .13) * 1000:.0f} ms after the finger lifts")
ok("its button shows it", until(lambda: showing(2, green), 1.5)); ok("and stops when it ends", until(lambda: showing(2, purple), 4))
tap(2); until(lambda: sounds.board.playing({clip})); tap(3); ok("stop button", until(lambda: not sounds.board.playing({clip}), 1) and until(lambda: showing(2, purple), 1.5))
ok("no picture was cut short", dev.request("diag")["badFrames"] == n); ok("nothing went wrong", not [r for r in app.log if r["bad"]], [r for r in app.log if r["bad"]])
sounds.board.stop(); dev.stop(); print("all passed" if not fails else f"{fails} failed"); sys.stdout.flush(); os._exit(bool(fails))
