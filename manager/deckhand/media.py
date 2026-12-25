"""What is playing, from the same place Windows gets its media controls. Works with Spotify and most players, without an account."""
from __future__ import annotations

import hashlib
import io
import threading
import time

from PIL import Image

from . import com

DO = {"playpause": "try_toggle_play_pause_async", "next": "try_skip_next_async", "prev": "try_skip_previous_async"}


class Player:
    def __init__(self):
        self.lock = threading.Lock()
        self.manager = None
        self.covers: dict[str, Image.Image] = {}  # the last few, by their fingerprint
        self.known: dict[tuple, str] = {}
        self.missed: dict[tuple, float] = {}

    def _sessions(self) -> list:
        if self.manager is None:
            com.ready()
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
            self.manager = Manager.request_async().get()
        now = self.manager.get_current_session()
        rest = [s for s in self.manager.get_sessions() or [] if not now or s.source_app_user_model_id != now.source_app_user_model_id]
        return ([now] if now else []) + rest

    def _find(self, app: str):
        app = app.strip().lower().removesuffix(".exe")
        return next((s for s in self._sessions() if app in s.source_app_user_model_id.lower()), None)

    def now(self, app: str = "") -> dict | None:
        """Title, artist, whether it plays, and its cover's key in `covers`. None if there is nothing."""
        with self.lock:
            try:
                s = self._find(app)
                if s is None:
                    return None
                playing = int(s.get_playback_info().playback_status) == 4
                p = s.try_get_media_properties_async().get()
                song = (s.source_app_user_model_id, p.title, p.artist, p.album_title)
                return {"title": p.title or "", "artist": p.artist or "", "playing": playing, "art": self._cover(song, p.thumbnail)}
            except (OSError, ImportError, RuntimeError):
                self.manager = None  # Windows restarts this service now and then
                return None

    def _cover(self, song: tuple, thumb) -> str:
        if song in self.known:
            return self.known[song]
        if thumb is None or time.time() - self.missed.get(song, 0) < 1:
            return ""
        try:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions
            stream = thumb.open_read_async().get()
            data = Buffer(stream.size)
            stream.read_async(data, data.capacity, InputStreamOptions.READ_AHEAD).get()
            raw = bytes(memoryview(data)[: data.length])
            im = Image.open(io.BytesIO(raw)).convert("RGB")
        except (OSError, ValueError, RuntimeError):
            self.missed[song] = time.time()  # players often add the cover a moment after the title
            return ""
        im.thumbnail((512, 512), Image.LANCZOS)
        key = hashlib.sha256(raw).hexdigest()[:16]
        self.covers[key] = im
        self.known[song] = key
        while len(self.covers) > 6:
            old = next(iter(self.covers))
            del self.covers[old]
            self.known = {s: k for s, k in self.known.items() if k != old}
        return key

    def do(self, what: str, app: str = "") -> None:
        with self.lock:
            s = self._find(app)
            if s is None:
                raise ValueError(f"{app or 'A player'} isn't open, or hasn't played anything yet.")
            if not getattr(s, DO[what])().get():
                raise ValueError("The player didn't accept that.")


player = Player()
