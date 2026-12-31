"""Local web server behind the window. It can run programs, so every request needs this run's secret token."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import mimetypes
import queue
import re
import secrets
import threading
import time
import traceback
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image

from . import actions, audio, dials, firmware, keys, library, live, obs, profile, recorder, render, shell, sounds
from .device import Device, DeviceError
from .glyphs import GLYPHS

WEB = firmware.ROOT / "web"
MAX_BODY = 300 * 1024 * 1024  # a backup with many sounds
INSTANT = {"sound", "timer"}  # steps that never wait for another button's
OWN_APPS = {"deckhand.exe", "python.exe", "pythonw.exe", "msedgewebview2.exe"}


class App:
    def __init__(self):
        self.store = profile.Store()
        self.dials = dials.Dials()
        self.dev = Device(self.on_device)
        self.token = secrets.token_urlsafe(24)
        self.listeners: set[queue.Queue] = set()
        self.jobs: queue.Queue = queue.Queue()
        self.instant: queue.Queue = queue.Queue()
        self.sync_at: float | None = None
        self.sync_state = "idle"
        self.log: list[dict] = []
        self.window = None  # set by the desktop shell
        self.auto_from: str | None = None
        self.auto_page: str | None = None
        self.last_app = ""  # the last program in front, not counting this one
        self.live = live.Live(self)
        self.running: tuple | None = None  # the button whose steps run now
        self.halt = threading.Event()      # stops them
        self.recorder = recorder.Recorder(lambda: self.emit("record", on=self.recorder.on, events=len(self.recorder.events)))
        obs.client.changed = self._obs_changed
        sounds.board.changed = self.live.poke

    def _obs_changed(self):
        self.live.poke()
        self.emit("obs", obs=obs.client.public())

    # -- events to the window ------------------------------------------------
    def emit(self, kind: str, **data):
        for q in list(self.listeners):
            q.put({"kind": kind, **data})

    def note(self, text: str, bad=False):
        row = {"at": time.strftime("%H:%M:%S"), "text": text, "bad": bad}
        self.log = (self.log + [row])[-100:]
        self.emit("log", row=row)

    def device_state(self) -> dict:
        d = self.dev
        return {"connected": d.connected, "port": d.port, "error": d.error, "info": d.info if d.connected else None,
                "sync": self.sync_state, "bundled": firmware.bundled_version(), "uart": firmware.uart_ports()}

    # -- device ----------------------------------------------------------------
    def on_device(self, e: dict):
        if e["evt"] == "link":
            self.emit("device", device=self.device_state())
            self.live.forget()
            if self.dev.connected:
                self.want_sync(0.1)
        elif e["evt"] == "press":
            self.emit("press", page=e["page"], slot=e["slot"])
            b = self.store.find(e["page"], e["slot"])
            if b:
                self.pressed(b, (e["page"], e["slot"]), e.get("kind", "tap"), e.get("done"))
        elif e["evt"] == "knob":
            i, kind, n = int(e["knob"]), e["kind"], int(e.get("n", 1))
            self.dials.turn(i, {"left": -n, "right": n}.get(kind, 0))
            self.emit("knob", knob=i, turn=kind, dials=list(self.dials.at))
            k = self.store.knob(e["page"], i)
            name = k["label"] or f"Knob {i + 1}"
            turned = kind in ("left", "right")
            if e.get("done"):
                if k[kind] and not turned:  # a line for every click of a knob would bury the rest
                    self.note(f"{name}: done by the board")
            elif not turned:
                self.queue_for(k[kind]).put((name, k[kind]))
                self.live.poke()
            elif self.jobs.qsize() < 10:  # a slow action must not keep going long after the knob has stopped
                self.jobs.put((name, k[kind] * n, True))
        elif e["evt"] == "page":
            self.auto_page = None  # chosen by hand: don't switch back later
            if self.dev.info:
                self.dev.info["page"] = e["page"]
            self.emit("page", page=e["page"])
            self.live.poke()

    def pressed(self, b: dict, where: tuple, kind: str, done: bool):
        name = b["label"].replace("\n", " ") or f"Button {where[1] + 1}"
        steps, go = b.get(kind, []), None
        if kind == "tap" and b.get("state"):
            self.live.senses.round = {}  # ask again: it may have changed since the last look
            if b["on"].get("tap"):
                steps = b["on"]["tap"] if self.live.is_on(b, where) else steps
                go = self.go_page
            if b["state"]["kind"] == "press":
                self.live.flipped[where] = not self.live.flipped.get(where, False)
        if done:
            self.note(f"{name}: done by the board")
            self.live.poke()
        elif self.running == where and any(s["type"] in ("macro", "wait") for s in steps):
            self.halt.set()  # pressed again while its macro runs: stop it
            self.note(f"{name}: stopped")
        else:
            self.queue_for(steps).put((name, steps, False, where, go))

    def queue_for(self, steps: list[dict]) -> queue.Queue:
        return self.instant if steps and all(s["type"] in INSTANT for s in steps) else self.jobs

    def go_page(self, to: str):
        ids = [p["id"] for p in self.store.data["pages"]]
        here = (self.dev.info or {}).get("page")
        at = ids.index(here) if here in ids else 0
        to = ids[(at + (1 if to == "next" else -1)) % len(ids)] if to in ("next", "prev") else to
        if to in ids:
            self.auto_page = None
            self.show_page(to)

    def want_sync(self, delay=0.6):
        if self.store.data["settings"]["autoSync"]:
            self.sync_at = time.time() + delay

    def sync(self):
        if not self.dev.connected:
            raise DeviceError("The board isn't connected.")
        blob = profile.compile_layout(self.store.data)
        if self.dev.info and self.dev.info.get("layout") == zlib.crc32(blob):
            self.set_sync("done")
            self.live.poke()
            return
        if len(blob) > 4 * 1024 * 1024:
            self.set_sync("failed")
            raise DeviceError("There are too many full-size pictures for the board. Remove some, or untick Fill the whole button.")
        self.set_sync("sending")
        try:
            self.dev.send_layout(blob, lambda f: self.emit("progress", what="layout", value=f))
        except DeviceError:
            self.set_sync("failed")
            raise
        self.set_sync("done")
        self.live.forget()

    def set_sync(self, s: str):
        self.sync_state = s
        self.emit("device", device=self.device_state())

    # -- background threads ------------------------------------------------------
    def start(self):
        for f in (self._run_jobs, self._run_instant, self._run_sync, self._watch_apps):
            threading.Thread(target=f, name=f.__name__, daemon=True).start()
        self.live.start()
        obs.client.start()
        self.dev.start()

    def _run_jobs(self):
        while True:
            name, steps, quiet, where, go = (*self.jobs.get(), False, None, None)[:5]
            self.halt.clear()
            self.running = where
            try:
                actions.run(steps, self.halt, go, self.clock_of(where))
                if not quiet and not self.halt.is_set():
                    self.note(f"{name}: done")
            except Exception as e:
                self.note(f"{name}: {getattr(e, 'strerror', None) or e}", bad=True)
            self.running = None
            self.live.poke()

    def clock_of(self, where: tuple | None):
        return (lambda do: self.live.clock(where, do)) if where else None

    def _run_instant(self):
        while True:
            name, steps, _, where, _ = (*self.instant.get(), False, None, None)[:5]
            try:
                actions.run(steps, clock=self.clock_of(where))
                self.note(f"{name}: done")
            except Exception as e:
                self.note(f"{name}: {getattr(e, 'strerror', None) or e}", bad=True)
            self.live.poke()

    def _run_sync(self):
        while True:
            time.sleep(0.1)
            try:
                self.dials.save()
            except OSError:
                pass  # the marks start from the last saved place next time
            if self.sync_at and time.time() >= self.sync_at and self.dev.connected and not self.dev.busy:
                self.sync_at = None
                try:
                    self.sync()
                except Exception as e:
                    self.note(f"Sending to the board failed: {e}", bad=True)

    def _watch_apps(self):
        last = ""
        while True:
            time.sleep(0.5)
            try:
                exe = actions.foreground_app()
                if exe and exe not in OWN_APPS:
                    self.last_app = exe
                if not (self.dev.connected and self.store.data["settings"]["autoPages"]) or self.dev.busy:
                    continue
                if not exe or exe == last:
                    continue
                last = exe
                match = next((p["id"] for p in self.store.data["pages"] if exe in p["apps"]), None)
                here = (self.dev.info or {}).get("page")
                if match:
                    if match != self.auto_page:
                        self.auto_from = self.auto_from if self.auto_page else here
                        self.auto_page = match
                        self.show_page(match)
                elif self.auto_page:
                    back, self.auto_page = self.auto_from, None
                    if back:
                        self.show_page(back)
            except DeviceError:
                pass
            except Exception:
                traceback.print_exc()

    def show_page(self, page_id: str):
        self.dev.request("page", page=page_id)
        if self.dev.info:
            self.dev.info["page"] = page_id
        self.emit("page", page=page_id)
        self.live.poke()

    # -- API ---------------------------------------------------------------------
    def state(self) -> dict:
        return {
            "profile": self.store.data, "device": self.device_state(), "glyphs": GLYPHS, "grids": profile.GRIDS,
            "media": {k: v[2] for k, v in keys.MEDIA.items()}, "keys": list(keys.KEYS), "log": self.log,
            "autostart": shell.autostart(), "notice": self.store.notice, "obs": obs.client.public(), "looks": self.live.looks, "dials": self.dials.at, "home": str(profile.HOME), "desktop": self.window is not None,
        }

    def add_icon(self, im: Image.Image) -> str:
        im = im.convert("RGBA")
        im.thumbnail((512, 512), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        name = hashlib.sha256(buf.getvalue()).hexdigest()[:16] + ".png"
        path = profile.ICONS / name
        if not path.exists():
            path.write_bytes(buf.getvalue())
        return name

    def export(self) -> bytes:
        buf = io.BytesIO()
        pictures, clips = profile.files(self.store.data)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("profile.json", json.dumps(self.store.data, indent=1, ensure_ascii=False))
            for folder, names in (("icons", pictures), ("sounds", clips)):
                for f in sorted(names):
                    if (profile.HOME / folder / f).is_file():
                        z.write(profile.HOME / folder / f, f"{folder}/{f}")
        return buf.getvalue()

    def import_(self, body: bytes) -> dict:
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                data = profile.clean(json.loads(z.read("profile.json")))
                for n in z.namelist():
                    if re.fullmatch(r"icons/[0-9a-f]{16}\.png", n) and z.getinfo(n).file_size < 5_000_000:
                        with Image.open(io.BytesIO(z.read(n))) as im:
                            im.verify()
                        (profile.ICONS / n[6:]).write_bytes(z.read(n))
                    elif n.startswith("sounds/") and sounds.FILE.fullmatch(n[7:]) and z.getinfo(n).file_size <= sounds.LIMIT:
                        (profile.HOME / "sounds").mkdir(exist_ok=True)
                        (profile.HOME / "sounds" / n[7:]).write_bytes(z.read(n))
        except (zipfile.BadZipFile, KeyError, OSError, ValueError, AttributeError, TypeError) as e:
            raise ValueError("This isn't a Deckhand backup.") from e
        keep = profile.BACKUPS / time.strftime("before-import-%Y%m%d-%H%M%S.deckhand")
        keep.write_bytes(self.export())
        return self.store.save(data)

    def flash(self, how: str, data: bytes | None):
        """Runs in the request's thread; progress goes out as events."""
        report = lambda f: self.emit("progress", what="firmware", value=f)
        if how == "install":
            firmware.install(self.dev, report)
        else:
            firmware.update(self.dev, data or (firmware.BUNDLE / "firmware.bin").read_bytes(), report)
        self.note("Firmware sent. The board is restarting.")


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def allowed(self) -> bool:
            host = self.headers.get("Host", "")
            if host != f"127.0.0.1:{self.server.server_port}":  # stops DNS rebinding
                return False
            given = self.headers.get("X-Token") or self.q.get("t", "")
            return hmac.compare_digest(given.encode(), app.token.encode())

        def reply(self, body, ctype="application/json", code=200, cache="no-store"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def handle_one(self, method: str):
            u = urlparse(self.path)
            self.q = {k: v[0] for k, v in parse_qs(u.query).items()}
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self.close_connection = True
                return self.reply({"error": "That file is too large."}, code=413)
            body = self.rfile.read(n) if n else b""
            if method == "GET" and u.path in ("/style.css", "/app.js", "/icon.png"):
                return self.static(u.path[1:])
            if not self.allowed():
                return self.reply({"error": "Open Deckhand from its own window."}, code=403)
            if method == "GET" and u.path == "/":
                return self.static("index.html")
            f = getattr(self, f"{method.lower()}_{u.path.removeprefix('/api/').replace('/', '_')}", None)
            if not u.path.startswith("/api/") or not f:
                return self.reply({"error": "Not found"}, code=404)
            try:
                f(body)
            except (ConnectionError, TimeoutError):
                raise
            except Exception as e:
                if not isinstance(e, (DeviceError, ValueError, OSError, RuntimeError)):
                    traceback.print_exc()
                self.reply({"error": str(getattr(e, "strerror", None) or e)}, code=400)

        def do_GET(self):
            self.handle_one("GET")

        def do_POST(self):
            self.handle_one("POST")

        def static(self, name):
            self.reply((WEB / name).read_bytes(), (mimetypes.guess_type(name)[0] or "text/plain") + ("" if name.endswith(".png") else "; charset=utf-8"))

        # GET
        def get_state(self, _):
            self.reply(app.state())

        def get_events(self, _):
            q: queue.Queue = queue.Queue()
            app.listeners.add(q)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while True:
                    try:
                        msg = "data: " + json.dumps(q.get(timeout=15), ensure_ascii=False) + "\n\n"
                    except queue.Empty:
                        msg = ": still here\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                app.listeners.discard(q)

        def get_apps(self, _):
            self.reply(library.programs())

        def get_shot(self, _):
            buf = io.BytesIO()
            app.dev.screenshot().save(buf, "PNG")
            self.reply(buf.getvalue(), "image/png")

        def get_export(self, _):
            self.reply(app.export(), "application/octet-stream")

        # POST
        def post_tile(self, body):
            d = json.loads(body)
            buf = io.BytesIO()
            if "name" in d:  # a knob's
                im = render.name_plate(str(d["name"])[:40], d["background"])
            else:
                _, _, w, h = render.grid_rects(int(d["grid"]["cols"]), int(d["grid"]["rows"]), bool(d.get("names")))[0]
                im = render.tile(d["button"], w, h, d["background"], profile.ICONS)
            im.save(buf, "PNG")
            self.reply(buf.getvalue(), "image/png")

        def post_profile(self, body):
            data = app.store.save(json.loads(body))
            app.want_sync()
            app.live.poke()
            self.reply(data)

        def post_sync(self, _):
            app.sync()
            self.reply({"ok": True})

        def post_test(self, body):
            d = json.loads(body)
            at = d.get("at")  # the button's page and place, for its timer
            actions.run([s for s in d["steps"] if s.get("type") != "page"], clock=app.clock_of((str(at[0]), int(at[1])) if at else None))
            app.live.poke()
            self.reply({"ok": True})

        def post_record(self, body):
            r = app.recorder
            do = json.loads(body)["do"]
            if do == "start":
                r.start()
            self.reply({"events": r.stop() if do == "stop" else []})

        def post_obs(self, body):
            d = json.loads(body)
            obs.client.configure(d.get("on", True), d.get("host"), d.get("port"), d.get("password"))
            self.reply(obs.client.public())

        def get_sounds(self, _):
            """Programs that can be given a volume of their own, for choosing one."""
            self.reply(sorted({n for n, _ in audio.programs()} - OWN_APPS))

        def post_knobzero(self, body):
            i = json.loads(body).get("knob")  # none for all of them
            if i is not None and i not in range(profile.KNOBS):
                raise ValueError("There is no such knob.")
            app.dials.zero(i)
            app.emit("dials", dials=list(app.dials.at))
            self.reply({"dials": app.dials.at})

        def post_page(self, body):
            app.show_page(str(json.loads(body)["page"]))
            self.reply({"ok": True})

        def post_icon(self, body):
            try:
                with Image.open(io.BytesIO(body)) as im:
                    im.load()
                    self.reply({"file": app.add_icon(im)})
            except (OSError, SyntaxError, Image.DecompressionBombError) as e:
                raise ValueError("This picture can't be read. Try PNG, JPG, WebP or ICO.") from e

        def post_sound(self, body):
            self.reply(sounds.board.add(self.q.get("name", ""), body))

        def post_appicon(self, body):
            im, cover = library.picture(json.loads(body)["target"])
            self.reply({"file": app.add_icon(im), "cover": cover})

        def post_pick(self, body):
            if app.window is None:
                raise ValueError("Paste the path instead: file picking needs the desktop window.")
            self.reply({"path": app.window.pick(json.loads(body).get("kind", "file"))})

        def post_saveexport(self, _):
            path = app.window.pick("save") if app.window else None
            if path:
                with open(path, "wb") as f:
                    f.write(app.export())
            self.reply({"path": path})

        def post_import(self, body):
            data = app.import_(body)
            app.want_sync()
            self.reply(data)

        def post_autostart(self, body):
            self.reply({"on": shell.autostart(bool(json.loads(body)["on"]))})

        def post_flash(self, body):
            how = self.q.get("how", "bundled")
            if how == "file" and not body:
                raise ValueError("Choose a firmware file.")
            app.flash(how, body if how == "file" else None)
            self.reply({"ok": True})

        def post_openhome(self, _):
            actions.open_target(str(profile.HOME))
            self.reply({"ok": True})

        def post_show(self, _):
            if app.window:
                app.window.show()
            self.reply({"ok": True})

        def post_foreground(self, _):
            """The last program used before this window, for linking a page to it."""
            self.reply({"exe": app.last_app})

    return H


def serve(app: App, port: int = 0) -> ThreadingHTTPServer:
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False

        def handle_error(self, request, client_address):
            pass  # a closed window drops its event stream

    srv = Server(("127.0.0.1", port), make_handler(app))
    threading.Thread(target=srv.serve_forever, name="web", daemon=True).start()
    return srv
