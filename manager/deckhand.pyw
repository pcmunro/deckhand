"""Deckhand for Windows. Run with --background to start in the tray, --browser to use a web browser."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request

if sys.stdout is None:  # started without a console
    sys.stdout = sys.stderr = open(os.devnull, "w")

from PIL import Image

from deckhand import firmware, profile
from deckhand.server import App, serve

SESSION = profile.HOME / ".session.json"


def already_running() -> bool:
    """Asks a running copy to show its window."""
    try:
        s = json.loads(SESSION.read_text())
        req = urllib.request.Request(f"http://127.0.0.1:{int(s['port'])}/api/show", b"{}", {"X-Token": s["token"]})
        return urllib.request.urlopen(req, timeout=2).status == 200
    except Exception:
        return False


class Window:
    """The desktop window and tray icon. Closing the window keeps the buttons working."""

    def __init__(self, app: App, url: str, hidden: bool):
        import pystray
        import webview

        self.webview, self.quitting = webview, False
        self.win = webview.create_window("Deckhand", url, width=1240, height=780, min_size=(900, 600), hidden=hidden)
        self.win.events.closing += self._closing
        self.tray = pystray.Icon("Deckhand", Image.open(firmware.ROOT / "web" / "icon.png"), "Deckhand", pystray.Menu(
            pystray.MenuItem("Open Deckhand", lambda: self.show(), default=True),
            pystray.MenuItem("Quit", lambda: self.quit())))
        app.window = self

    def _closing(self):
        if self.quitting:
            return True
        threading.Thread(target=self.win.hide, daemon=True).start()
        return False

    def show(self):
        self.win.show()
        self.win.restore()

    def quit(self):
        self.quitting = True
        self.tray.stop()
        self.win.destroy()

    def pick(self, kind: str) -> str | None:
        d = self.webview.FileDialog
        if kind == "save":
            r = self.win.create_file_dialog(d.SAVE, save_filename="buttons.deckhand", file_types=("Deckhand backup (*.deckhand)",))
        else:
            r = self.win.create_file_dialog(d.FOLDER if kind == "folder" else d.OPEN)
        return (r if isinstance(r, str) else r[0]) if r else None

    def run(self):
        self.tray.run_detached()
        self.webview.start(private_mode=False, storage_path=str(profile.HOME / "webview"))


def main():
    if already_running():
        return
    app = App()
    port = int(os.environ.get("DECKHAND_PORT", "0"))
    srv = serve(app, port)
    url = f"http://127.0.0.1:{srv.server_port}/?t={app.token}"
    SESSION.write_text(json.dumps({"port": srv.server_port, "token": app.token}))
    app.start()
    try:
        if "--browser" in sys.argv:
            print(url, flush=True)
            while True:
                time.sleep(3600)
        Window(app, url, hidden="--background" in sys.argv).run()
    finally:
        app.dev.stop()
        SESSION.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
