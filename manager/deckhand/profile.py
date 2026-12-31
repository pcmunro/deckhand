"""The user's setup: stored as plain JSON, checked on load, compiled into what the board needs."""
from __future__ import annotations

import copy
import json
import os
import re
import struct
import threading
import uuid
import zlib
from pathlib import Path

from . import actions, keys, render, sounds

HOME = Path(os.environ.get("DECKHAND_HOME") or Path.home() / "Deckhand")
FILE = HOME / "profile.json"
ICONS = HOME / "icons"
BACKUPS = HOME / "backups"
GRIDS = [(3, 2), (4, 2), (4, 3), (5, 3), (6, 3), (6, 4), (8, 4)]
KNOBS, KNOB_KINDS = 4, ("left", "right", "press", "hold")
ACTION_TYPES = {"hotkey", "macro", "media", "text", "open", "command", "page", "wait", "volume", "mic", "player", "obs", "sound", "timer"}
# What can decide whether a button shows its "on" look, and what a button can show live.
STATES = {"press", "mic", "sound", "playing", "app", "obs", "clip", "timer"}  # sound: Windows is muted; clip: its own sound plays
LIVE = {"clock", "date", "cpu", "memory", "gpu", "gputemp", "volume", "track", "timer", "stopwatch"}
MAX_REPORTS = 400  # a longer macro is left to the PC


def new_id() -> str:
    return "p" + uuid.uuid4().hex[:8]


def _b(label, code, bg, *steps, hold=None):
    b = {"label": label, "icon": {"kind": "glyph", "code": code}, "bg": bg, "fg": "#ffffff", "tap": list(steps)}
    if hold:
        b["hold"] = hold
    return b


def default_knobs(home: str) -> list[dict]:
    """`home` is the id of the page that pressing the last knob goes back to."""
    hk = lambda k: [{"type": "hotkey", "keys": k}]
    md = lambda k: [{"type": "media", "key": k}]
    pg = lambda t: [{"type": "page", "page": t}]
    return [
        {"label": "Volume", "left": md("voldown"), "right": md("volup"), "press": md("mute"), "hold": []},
        {"label": "Tracks", "left": md("prev"), "right": md("next"), "press": md("playpause"), "hold": []},
        {"label": "Zoom", "left": hk("ctrl+-"), "right": hk("ctrl+="), "press": hk("ctrl+0"), "hold": []},
        {"label": "Pages", "left": pg("prev"), "right": pg("next"), "press": pg(home), "hold": []},
    ]


def default() -> dict:
    main, edit = new_id(), new_id()
    hk = lambda k: {"type": "hotkey", "keys": k}
    md = lambda k: {"type": "media", "key": k}
    op = lambda t: {"type": "open", "target": t}
    return {
        "version": 1,
        "grid": {"cols": 5, "rows": 3},
        "settings": {"background": "#0b0e14", "sleepMinutes": 15, "swipe": True, "flip": False, "autoSync": True, "autoPages": True,
                     "knobReverse": False, "knobMirror": False, "knobNames": True},
        "knobs": default_knobs(main),
        "pages": [
            {"id": main, "name": "Main", "apps": [], "buttons": {
                "0": _b("Previous", "E892", "#33415c", md("prev")),
                "1": _b("Play / pause", "E768", "#c8502b", md("playpause")),
                "2": _b("Next", "E893", "#33415c", md("next")),
                "3": _b("Quieter", "E992", "#33415c", md("voldown")),
                "4": _b("Louder", "E767", "#33415c", md("volup")),
                "5": _b("Browser", "E774", "#1f6f8b", op("https://www.google.com")),
                "6": _b("Files", "E8B7", "#8a6a1f", hk("win+e")),
                "7": _b("Calculator", "E8EF", "#4b5563", op("calc.exe")),
                "8": _b("Settings", "E713", "#4b5563", op("ms-settings:")),
                "9": {**_b("Mute", "E74F", "#33415c", md("mute")), "state": {"kind": "sound"}, "on": {"label": "Muted", "bg": "#8c2f39"}},
                "10": _b("Screenshot", "E7A8", "#6b3fa0", hk("win+shift+s")),
                "11": _b("Task view", "E7C4", "#1f6f8b", hk("win+tab")),
                "12": _b("Desktop", "E7F4", "#1f6f8b", hk("win+d")),
                "13": _b("Lock PC", "E72E", "#8c2f39", {"type": "command", "shell": "cmd", "command": "rundll32.exe user32.dll,LockWorkStation"}),
                "14": _b("Editing", "E72A", "#2f3a4d", {"type": "page", "page": edit}),
            }},
            {"id": edit, "name": "Editing", "apps": [], "buttons": {
                "0": _b("Undo", "E7A7", "#33415c", hk("ctrl+z")),
                "1": _b("Redo", "E7A6", "#33415c", hk("ctrl+y")),
                "2": _b("Cut", "E8C6", "#33415c", hk("ctrl+x")),
                "3": _b("Copy", "E8C8", "#33415c", hk("ctrl+c")),
                "4": _b("Paste", "E77F", "#33415c", hk("ctrl+v")),
                "5": _b("Save", "E74E", "#2e7d5b", hk("ctrl+s")),
                "6": _b("Find", "E721", "#33415c", hk("ctrl+f")),
                "10": _b("Back", "E72B", "#2f3a4d", {"type": "page", "page": main}),
            }},
        ],
    }


HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _steps(raw) -> list[dict]:
    steps = [a for a in raw or [] if isinstance(a, dict) and a.get("type") in ACTION_TYPES][:20]
    return [{"macro": _macro, "sound": _sound}.get(a["type"], dict)(a) for a in steps]


def _sound(a: dict) -> dict:
    if a.get("do") == "stop":
        return {"type": "sound", "do": "stop"}
    file = a.get("file") if sounds.FILE.fullmatch(str(a.get("file"))) else ""
    return {"type": "sound", "do": "play", "file": file, "name": str(a.get("name") or "")[:80], "volume": max(0, min(100, int(a.get("volume", 100)))),
            "again": a.get("again") if a.get("again") in ("stop", "over") else "restart", "loop": bool(a.get("loop"))}


def _live(lv: dict) -> dict:
    out = {"kind": lv["kind"], "app": str(lv.get("app") or "")[:100]}
    if lv["kind"] == "timer":
        a = str(lv.get("alarm") or "alarm")  # "alarm", "none" or a clip of one's own
        out |= {"secs": max(1, min(359_999, int(lv.get("secs") or 300))), "alarm": a if a == "none" or sounds.FILE.fullmatch(a) else "alarm",
                "name": str(lv.get("name") or "")[:80]}
    return out


def files(p: dict) -> tuple[set, set]:
    """The pictures and the sounds that a profile uses."""
    pictures, clips = set(), set()

    def walk(x):
        if isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
            if x.get("kind") == "image" and x.get("file"):
                pictures.add(x["file"])
            clips.update(f for f in (x.get("file"), x.get("alarm")) if isinstance(f, str) and sounds.FILE.fullmatch(f))
    walk([p["pages"], p["knobs"]])
    return pictures, clips


def _macro(a: dict) -> dict:
    known, events = {**keys.KEYS, **keys.MODS}, []
    for e in a.get("events") or []:
        if isinstance(e, list) and len(e) == 3 and e[1] in known and isinstance(e[0], (int, float)):
            events.append([int(max(0, min(30000, e[0]))), e[1], int(bool(e[2]))])
    return {"type": "macro", "events": events[:1200], "timing": bool(a.get("timing", True)), "times": max(1, min(100, int(a.get("times") or 1)))}


def macro_times(a: dict) -> list[list]:
    """The macro's events with the waits it will really use, repeats included."""
    out = []
    for n in range(a["times"]):
        for i, (ms, key, down) in enumerate(a["events"]):
            out.append([(60 if n else 0) if i == 0 else ms if a["timing"] else 20, key, down])
    return out


def _look(b: dict) -> dict:
    """The parts of a button that say what it looks like. Missing ones stay as they are when it is off."""
    out = {}
    if b.get("label"):
        out["label"] = str(b["label"])[:80]
    for k in ("bg", "fg"):
        if isinstance(b.get(k), str) and HEX.match(b[k]):
            out[k] = b[k].lower()
    if isinstance(b.get("icon"), dict) and b["icon"].get("kind") in ("glyph", "emoji", "image"):
        out["icon"] = {k: v for k, v in b["icon"].items() if k in ("kind", "code", "text", "file", "cover", "scale", "color")}
    return out


def _knob(k) -> dict:
    k = k if isinstance(k, dict) else {}
    return {"label": str(k.get("label") or "")[:40], **{kind: _steps(k.get(kind)) for kind in KNOB_KINDS}}


def clean(p: dict) -> dict:
    """Returns a checked copy. Raises ValueError where the data can't be used."""
    if not isinstance(p, dict) or not isinstance(p.get("pages"), list) or not p["pages"]:
        raise ValueError("This isn't a Deckhand profile.")
    out = {"version": 1}
    g = p.get("grid") or {}
    grid = (g.get("cols"), g.get("rows"))
    out["grid"] = dict(zip(("cols", "rows"), grid if grid in GRIDS else (5, 3)))
    s = p.get("settings") or {}
    hexed = lambda v, d: v.lower() if isinstance(v, str) and HEX.match(v) else d
    out["settings"] = {
        "background": hexed(s.get("background"), "#0b0e14"),
        "sleepMinutes": max(0, min(720, int(s.get("sleepMinutes") or 0))),
        **{k: bool(s.get(k, d)) for k, d in (("swipe", True), ("flip", False), ("autoSync", True), ("autoPages", True),
                                                 ("knobReverse", False), ("knobMirror", False), ("knobNames", True))},
    }
    ids, pages = set(), []
    for pg in p["pages"][:30]:
        pid = str(pg.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pid) or pid in ids:
            pid = new_id()
        ids.add(pid)
        buttons = {}
        for slot, b in (pg.get("buttons") or {}).items():
            if not (str(slot).isdigit() and int(slot) < 64 and isinstance(b, dict)):
                continue
            nb = {"label": "", "bg": "#33415c", "fg": "#ffffff", **_look(b)}
            for when in ("tap", "hold"):
                acts = _steps(b.get(when))
                if acts or when == "tap":
                    nb[when] = acts
            st, lv = b.get("state"), b.get("live")
            if isinstance(st, dict) and st.get("kind") in STATES:
                nb["state"] = {"kind": st["kind"], "what": str(st.get("what") or "")[:40], "name": str(st.get("name") or "")[:200]}
                on = b.get("on") if isinstance(b.get("on"), dict) else {}
                nb["on"] = _look(on)
                if _steps(on.get("tap")):
                    nb["on"]["tap"] = _steps(on["tap"])
            if isinstance(lv, dict) and lv.get("kind") in LIVE:
                nb["live"] = _live(lv)
            buttons[str(int(slot))] = nb
        apps = [str(a).strip().lower()[:100] for a in pg.get("apps") or [] if str(a).strip()][:20]
        pages.append({"id": pid, "name": str(pg.get("name") or "Page")[:40], "apps": apps, "buttons": buttons})
        own = pg.get("knobs") or {}  # knobs that do something else on this page
        pages[-1]["knobs"] = {str(i): _knob(own[str(i)]) for i in range(KNOBS) if str(i) in own}
    out["pages"] = pages
    knobs = p["knobs"] if isinstance(p.get("knobs"), list) else default_knobs(pages[0]["id"])  # saved before knobs existed
    out["knobs"] = [_knob(k) for k in (knobs + [None] * KNOBS)[:KNOBS]]
    return copy.deepcopy(out)


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        for d in (HOME, ICONS, BACKUPS):
            d.mkdir(parents=True, exist_ok=True)
        self.notice = ""
        try:
            self.data = clean(json.loads(FILE.read_text("utf-8")))
        except FileNotFoundError:
            self.data = default()
            self.save(self.data)
        except (ValueError, TypeError, OSError, AttributeError) as e:
            keep = BACKUPS / f"unreadable-{uuid.uuid4().hex[:6]}.json"
            try:
                keep.write_bytes(FILE.read_bytes())
            except OSError:
                pass
            self.notice = f"Your saved buttons couldn't be read ({e}). A copy is in {keep}, and the starter set is loaded."
            self.data = default()

    def save(self, data: dict) -> dict:
        data = clean(data)
        with self.lock:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), "utf-8")
            os.replace(tmp, FILE)
            self.data = data
        return data

    def find(self, page_id: str, slot) -> dict | None:
        for pg in self.data["pages"]:
            if pg["id"] == page_id:
                return pg["buttons"].get(str(slot))
        return None

    def knob(self, page_id: str, i: int) -> dict:
        own = next((pg["knobs"].get(str(i)) for pg in self.data["pages"] if pg["id"] == page_id), None)
        return own or self.data["knobs"][i]


def compile_steps(steps: list[dict], pages: list[str], us_layout: bool) -> list[dict]:
    """What the board can do by itself becomes USB steps; anything else is handed to this app."""
    usb, nav, host = [], [], False
    for s in steps:
        k = s["type"]
        if k == "page":
            t = s.get("page")
            if t in ("next", "prev"):
                nav.append({"t": "page", "n": 1 if t == "next" else -1})
            elif t in pages:
                nav.append({"t": "page", "p": pages.index(t)})
        elif k == "hotkey":
            try:
                mods, ks = keys.parse(s.get("keys", ""))
            except ValueError:
                continue
            usb.append({"t": "key", "m": sum(keys.MODS[m][0] for m in mods), "k": [keys.KEYS[x][0] for x in ks]})
        elif k == "media" and s.get("key") in keys.MEDIA:
            usb.append({"t": "media", "c": keys.MEDIA[s["key"]][0]})
        elif k == "wait":
            usb.append({"t": "wait", "ms": max(0, min(30000, int(s.get("ms") or 0)))})
        elif k == "macro":
            if len(s["events"]) * s["times"] > MAX_REPORTS:
                host = True
                continue
            held: list[str] = []
            for ms, key, down in macro_times(s):
                held = [x for x in held if x != key] + ([key] if down else [])
                usb.append({"t": "rep", "w": ms, "m": sum(keys.MODS[x][0] for x in held if x in keys.MODS),
                            "k": [keys.KEYS[x][0] for x in held if x in keys.KEYS][:6]})
        elif k == "text":
            t = str(s.get("text") or "")
            # The board types on a US layout, so other layouts and symbols go through Windows.
            if us_layout and len(t) <= 300 and all(c == "\n" or 32 <= ord(c) < 127 for c in t):
                usb.append({"t": "text", "s": t})
            else:
                host = True
        else:
            host = True
    return ([{"t": "host"}] if host else usb) + nav


def compile_button(b: dict, ids: list[str], us: bool) -> dict:
    out = {"tap": compile_steps(b.get("tap", []), ids, us)}
    if (b.get("on") or {}).get("tap"):
        out["tap"] = [{"t": "host"}]  # which steps are due depends on something only this app knows
    if b.get("hold"):
        out["hold"] = compile_steps(b["hold"], ids, us)
    return out


def compile_knob(k: dict, pages: list[str], us_layout: bool) -> dict:
    return {kind: compile_steps(k[kind], pages, us_layout) for kind in KNOB_KINDS if k[kind]}


_tiles: dict[str, bytes] = {}


def button_rects(p: dict) -> list[tuple[int, int, int, int]]:
    return render.grid_rects(p["grid"]["cols"], p["grid"]["rows"], p["settings"]["knobNames"])


NAME_SLOT = 90  # the knobs' names are pictures that do nothing when touched, numbered after every button


def compile_layout(p: dict) -> bytes:
    st = p["settings"]
    rects, plates = button_rects(p), render.name_rects(KNOBS) if st["knobNames"] else []
    ids = [x["id"] for x in p["pages"]]
    us = actions.us_keyboard()
    bg = struct.unpack("<H", render.rgb565(render.Image.new("RGB", (1, 1), st["background"])))[0]
    data, offsets, pages, used = bytearray(), {}, [], set()

    def place(tiles, slot, rect, k, draw, **steps):
        nonlocal data
        used.add(k)
        if k not in _tiles:
            _tiles[k] = zlib.compress(render.rgb565(draw()), 9)
        if k not in offsets:
            offsets[k] = len(data)
            data += _tiles[k]
        tiles.append({**dict(zip("xywh", rect)), "slot": slot, "off": offsets[k], "len": len(_tiles[k]), **steps})

    for pg in p["pages"]:
        tiles = []
        for slot, rect in enumerate(rects):
            b = pg["buttons"].get(str(slot))
            if b:
                w, h = rect[2:]
                place(tiles, slot, rect, render.key(b, w, h, st["background"]), lambda: render.tile(b, w, h, st["background"], ICONS), **compile_button(b, ids, us))
        for i, rect in enumerate(plates):
            name = (pg["knobs"].get(str(i)) or p["knobs"][i])["label"].strip()
            if name:
                place(tiles, NAME_SLOT + i, rect, f"name:{st['background']}:{name}", lambda: render.name_plate(name, st["background"]))
        pages.append({"id": pg["id"], "bg": bg, "tiles": tiles,
                      "knobs": {i: compile_knob(k, ids, us) for i, k in pg["knobs"].items()}})
    for k in set(_tiles) - used:
        del _tiles[k]
    head = json.dumps({"v": 1, "sleep": st["sleepMinutes"] * 60, "swipe": st["swipe"], "flip": st["flip"], "pages": pages,
                       "knobs": [compile_knob(k, ids, us) for k in p["knobs"]],
                       "knobReverse": st["knobReverse"], "knobMirror": st["knobMirror"]},
                      separators=(",", ":")).encode()
    return b"DKH1" + struct.pack("<I", len(head)) + head + bytes(data)
