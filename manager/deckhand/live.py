"""Buttons that change by themselves: on/off looks, clocks, load, the song that is playing.

Works out what each of them should look like now, and sends the board only what is different."""
from __future__ import annotations

import math
import threading
import time
import traceback
import zlib

from . import audio, media, obs, profile, render, sounds, stats
from .device import DeviceError

BUDGET = 1_500_000  # bytes of pictures the board may hold for pages that aren't shown


class Senses:
    """Answers questions about the PC, each at most once per round."""

    def __init__(self):
        self.cpu, self.gpu, self.temp = None, None, None  # started when a button first needs them
        self.apps, self.apps_at = set(), 0.0
        self.round: dict = {}

    def ask(self, *what):
        if what not in self.round:
            try:
                self.round[what] = getattr(self, "_" + what[0])(*what[1:])
            except (OSError, ValueError):
                self.round[what] = None
        return self.round[what]

    def _mic(self): return audio.mic_muted()
    def _volume(self, app): return audio.level(app)
    def _track(self, app): return media.player.now(app)
    def _obs(self, what, name): return obs.client.is_on(what, name)
    def _memory(self): return stats.memory()
    def _24h(self): return stats.clock_24h()

    def _app(self, exe):
        if time.time() - self.apps_at > 1.5:
            self.apps, self.apps_at = stats.running(), time.time()
        return exe.strip().lower() in self.apps if exe.strip() else None

    def _cpu(self):
        self.cpu = self.cpu or stats.Processor()
        return self.cpu()

    def _gpu(self):
        self.gpu = self.gpu or stats.Graphics()
        return self.gpu()

    def _gputemp(self):
        self.temp = self.temp or stats.Temperature()
        return self.temp()


TIMED = ("timer", "stopwatch")
RINGS, BLINKS = 30, 60  # seconds that a finished timer keeps sounding and blinking


class Clock:
    """A timer or stopwatch that was started."""

    def __init__(self):
        self.since: float | None = None  # running since then
        self.before = 0.0                # seconds counted before that
        self.rang: float | None = None   # when the time was up

    def total(self) -> float:
        return self.before + (time.monotonic() - self.since if self.since is not None else 0)

    def pause(self):
        self.before, self.since = self.total(), None


def hms(secs: int) -> str:
    h, m, s = secs // 3600, secs // 60 % 60, secs % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


class Live:
    def __init__(self, app):
        self.app, self.senses = app, Senses()
        self.flipped: dict[tuple, bool] = {}   # buttons that switch each time they are pressed
        self.clocks: dict[tuple, Clock] = {}   # timers and stopwatches that aren't at their start
        self._ticking = threading.RLock()
        self.sent: dict[tuple, str] = {}       # what the board shows, by (page, slot)
        self.sure = False                      # False: the board may show looks from before
        self.looks: dict[str, dict] = {}       # the same for the editor
        self._wake = threading.Event()
        self._sent_at = 0.0

    def start(self):
        threading.Thread(target=self._run, name="live", daemon=True).start()

    def poke(self):
        self._wake.set()

    def forget(self):
        """The board has a new layout or was away: it shows only stored pictures now, or something unknown."""
        self.sure = False
        self._wake.set()

    # -- timers ------------------------------------------------------------------------
    def clock(self, where: tuple, do: str):
        """Starts, pauses or resets the timer or stopwatch on a button."""
        b = self.app.store.find(*where)
        if not b or (b.get("live") or {}).get("kind") not in TIMED:
            raise ValueError("This button doesn't show a timer. Choose one under Changes by itself.")
        with self._ticking:
            c = self.clocks.setdefault(where, Clock())
            if do == "reset" or c.rang is not None:
                self._drop(where)
            elif c.since is None:
                c.since = time.monotonic()
            else:
                c.pause()
        self.poke()

    def _drop(self, where: tuple):
        if self.clocks.pop(where).rang is not None:
            sounds.board.stop(f"alarm {where}")

    def tick(self) -> float:
        """Rings timers that are done. Returns the seconds until any of them has to be drawn again."""
        wait = 0.5
        with self._ticking:
            for where, c in list(self.clocks.items()):
                b = self.app.store.find(*where) or {}
                lv = b.get("live") or {}
                if lv.get("kind") not in TIMED:
                    self._drop(where)  # the button was changed or removed
                    continue
                now, total = time.monotonic(), c.total()
                if c.rang is not None:
                    if now - c.rang > RINGS:
                        sounds.board.stop(f"alarm {where}")
                    wait = min(wait, 0.5 - (now - c.rang) % 0.5)
                elif c.since is None:
                    continue
                elif lv["kind"] == "stopwatch":
                    wait = min(wait, 1 - total % 1)
                elif total < lv["secs"]:
                    left = lv["secs"] - total
                    wait = min(wait, left - math.ceil(left) + 1)
                else:
                    c.pause()
                    c.rang = now
                    threading.Thread(target=self._ring, args=(where, b), daemon=True).start()
        return max(0.01, wait + 0.005)

    def _ring(self, where: tuple, b: dict):
        self.app.note(f"{b['label'] or 'Timer'}: time is up")
        if b["live"]["alarm"] != "none":
            sounds.board.alarm(b["live"]["alarm"], f"alarm {where}")
            with self._ticking:
                if where not in self.clocks or self.clocks[where].rang is None:  # silenced while it was starting
                    sounds.board.stop(f"alarm {where}")
        dev = self.app.dev
        if dev.connected and (dev.info or {}).get("page") == where[0]:
            try:
                dev.request("sleep", on=False)
            except DeviceError:
                pass

    def _time(self, out: dict, lv: dict, where: tuple):
        c, name = self.clocks.get(where), "Timer" if lv["kind"] == "timer" else "Stopwatch"
        total = c.total() if c else 0
        if lv["kind"] == "timer":
            left = max(0, math.ceil(lv["secs"] - total - 0.001))
            out["value"], out["level"] = hms(left), math.ceil(100 * left / lv["secs"])
        else:
            out["value"] = hms(int(total))
        if c and c.rang is not None:
            since = time.monotonic() - c.rang
            if since > BLINKS or int(since * 2) % 2 == 0:
                out["bg"], out["fg"] = "#c8502b", "#ffffff"
            name = "Time's up"
        elif c and c.since is None:
            name = "Paused"
        out["label"] = out.get("label") or name

    # -- what a button looks like --------------------------------------------------
    def is_on(self, b: dict, where: tuple) -> bool:
        st = b.get("state")
        if not st:
            return False
        kind, ask = st["kind"], self.senses.ask
        if kind == "press":
            return self.flipped.get(where, False)
        if kind == "timer":
            c = self.clocks.get(where)
            return c is not None and c.since is not None
        if kind == "clip":
            return sounds.board.playing({s.get("file") for s in b.get("tap", []) + b.get("hold", []) if s["type"] == "sound"})
        if kind == "sound":
            return bool((ask("volume", st["name"]) or (0, False))[1])
        if kind == "playing":
            return bool((ask("track", st["name"]) or {}).get("playing"))
        if kind == "app":
            return bool(ask("app", st["name"]))
        if kind == "obs":
            return bool(ask("obs", st["what"], st["name"]))
        return bool(ask("mic"))

    def look(self, b: dict, where: tuple) -> dict:
        out = {k: b[k] for k in ("label", "icon", "bg", "fg") if k in b}
        if self.is_on(b, where):
            out.update({k: v for k, v in b.get("on", {}).items() if k != "tap"})
        lv = b.get("live")
        if not lv:
            return out
        kind, ask = lv["kind"], self.senses.ask
        now = time.localtime()
        if kind in TIMED:
            self._time(out, lv, where)
        elif kind == "clock":
            out["value"] = time.strftime("%H:%M", now) if ask("24h") else time.strftime("%I:%M", now).lstrip("0")
            out["label"] = out.get("label") or ("" if ask("24h") else time.strftime("%p", now))
        elif kind == "date":
            out["value"] = str(now.tm_mday)
            out["label"] = out.get("label") or time.strftime("%A", now)
        elif kind == "track":
            t = ask("track", lv["app"])
            if t and (t["title"] or t["art"]):
                out["label"], out["single"] = "\n".join(filter(None, (t["title"], t["artist"])))[:120], True
                if t["art"]:
                    out["icon"] = {"kind": "image", "art": t["art"], "cover": True}
        elif kind == "volume":
            v = ask("volume", lv["app"])
            out["value"], out["level"] = ("—", 0) if v is None else ("Muted" if v[1] else f"{v[0]}%", 0 if v[1] else v[0])
        else:
            v = ask(kind)
            out["value"] = "—" if v is None else f"{v}°" if kind == "gputemp" else f"{v}%"
            out["level"] = min(100, v or 0)
        return out

    # -- keeping up ------------------------------------------------------------------
    def _run(self):
        wait = 0.5
        while True:
            self._wake.wait(wait)
            self._wake.clear()
            try:
                self.tick()
                self.step()
                wait = self.tick()
            except DeviceError:
                self.sure = False
                self._wake.wait(0.5)
            except Exception:
                traceback.print_exc()
                time.sleep(1)

    def step(self):
        p, dev = self.app.store.data, self.app.dev
        self.senses.round = {}
        here = (dev.info or {}).get("page")
        moving = [((pg["id"], int(s)), b) for pg in p["pages"] for s, b in pg["buttons"].items() if b.get("state") or b.get("live")]
        moving.sort(key=lambda m: m[0][0] != here)
        g, back = p["grid"], p["settings"]["background"]
        rects = render.grid_rects(g["cols"], g["rows"])
        moving = [m for m in moving if m[0][1] < len(rects)]
        # Pages that aren't shown: on/off looks are kept right, numbers are brought up to date when the page appears.
        now = lambda at, b: at[0] == here or (b.get("state") and (b.get("live") or {}).get("kind") not in TIMED)
        looks = {at: self.look(b, at) for at, b in moving if now(at, b) or self.app.listeners}
        shown = {f"{at[0]}:{at[1]}": lk for at, lk in looks.items() if render.key(lk) != render.key(dict(moving)[at])}
        if shown != self.looks:
            self.looks = shown
            self.app.emit("looks", looks=shown)
        if not dev.connected or dev.busy or dev.looks is None or self.app.sync_state != "done":
            return
        count, asked = dev.looks
        if self.sure and asked > self._sent_at and count != len(self.sent):
            self.sure = False
        fresh, self.sure = not self.sure, True
        if fresh:
            self.sent = {}
        spent = 0
        for at, b in moving:
            _, _, w, h = rects[at[1]]
            want = looks.get(at) if now(at, b) else None
            if want is None and not fresh:
                continue  # a clock on another page: brought up to date when that page is shown
            if at[0] != here and want:
                spent += w * h * 2
            plain = want is None or spent > BUDGET or render.key(want) == render.key(b)
            key = "" if plain else render.key(want, w, h, back)
            if self.sent.get(at, "" if not fresh else None) == key:
                continue
            packed = b"" if plain else zlib.compress(render.rgb565(render.tile(want, w, h, back, profile.ICONS)), 6)
            if not dev.send_look(*at, packed):
                self.sure = not fresh  # a layout is on its way: start over after it
                return
            self._sent_at = time.time()
            if plain:
                self.sent.pop(at, None)
            else:
                self.sent[at] = key
            if (dev.info or {}).get("page") != here:
                self._wake.set()  # the page was changed meanwhile: do that one first
                return
