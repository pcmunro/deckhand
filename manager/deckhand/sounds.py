"""Plays sound clips, several at once, through Windows' own player. Clips are copied to the `sounds` folder."""
from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path

from . import com

TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4", "aac": "audio/aac", "flac": "audio/flac",
         "wma": "audio/x-ms-wma", "ogg": "audio/ogg", "opus": "audio/ogg"}
FILE = re.compile(r"[0-9a-f]{16}\.(?:%s)" % "|".join(TYPES))
LIMIT = 20_000_000
ALARM = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Media" / "Alarm01.wav"


def _folder() -> Path:
    from . import profile
    return profile.HOME / "sounds"


def _source(data: bytes, kind: str):
    """The clip, ready to play. Given as bytes because Windows' player trips over accents in a file's path."""
    com.ready()
    from winrt.windows.media.core import MediaSource
    from winrt.windows.storage.streams import Buffer, InMemoryRandomAccessStream

    buf, stream = Buffer(len(data)), InMemoryRandomAccessStream()
    buf.length = len(data)
    memoryview(buf)[:] = data
    stream.write_async(buf).get()
    stream.seek(0)
    source = MediaSource.create_from_stream(stream, TYPES[kind])
    source.open_async().get()  # raises OSError if Windows can't play it
    return source


class Clip:
    """One sound that is playing."""

    def __init__(self, name: str, data: bytes, kind: str, volume: int, loop: bool, ended):
        source = _source(data, kind)
        from winrt.windows.media.playback import MediaPlayer, MediaPlayerAudioCategory

        self.name, self.over = name, False
        p = self.player = MediaPlayer()
        p.command_manager.is_enabled = False  # it is not the song that is playing
        p.audio_category = MediaPlayerAudioCategory.SOUND_EFFECTS
        p.volume = max(0, min(100, volume)) / 100
        p.is_looping_enabled = loop

        def end(*_):  # called by Windows, where closing the player would hang
            self.over = True
            ended()
        p.add_media_ended(end)
        p.add_media_failed(end)
        p.source = source
        p.play()

    def stop(self):
        self.over = True
        self.player.pause()
        self.player.close()


class Sounds:
    def __init__(self):
        self.lock = threading.RLock()
        self.clips: list[Clip] = []
        self.changed = lambda: None  # called when a sound starts or ends

    def add(self, name: str, data: bytes) -> dict:
        """Keeps a copy of a sound file, if Windows can play it."""
        kind = name.rsplit(".", 1)[-1].lower()
        if kind not in TYPES:
            raise ValueError("Choose a sound file: MP3, WAV, M4A, FLAC, OGG or WMA.")
        if len(data) > LIMIT:
            raise ValueError("This sound is too large. Use one under 20 MB.")
        try:
            _source(data, kind)
        except (OSError, ImportError, RuntimeError) as e:
            raise ValueError("Windows can't play this file. Try it as MP3 or WAV.") from e
        file = f"{hashlib.sha256(data).hexdigest()[:16]}.{kind}"
        _folder().mkdir(parents=True, exist_ok=True)
        if not (_folder() / file).exists():
            (_folder() / file).write_bytes(data)
        return {"file": file, "name": name.rsplit(".", 1)[0][:80]}

    def _sweep(self):
        for c in [c for c in self.clips if c.over]:
            c.stop()
            self.clips.remove(c)

    def playing(self, files) -> bool:
        with self.lock:
            self._sweep()
            return any(c.name in files for c in self.clips)

    def play(self, file: str, volume: int = 100, again: str = "restart", loop: bool = False):
        """`again` says what a press does while the sound still plays: "restart", "stop" or "over" (play another on top)."""
        if not FILE.fullmatch(file or ""):
            raise ValueError("Choose a sound first.")
        with self.lock:
            busy = self.playing({file})
            if busy and (loop or again != "over"):
                self.stop(file)
                if loop or again == "stop":
                    return
            try:
                data = (_folder() / file).read_bytes()
            except OSError as e:
                raise ValueError("This sound's file is gone. Choose it again.") from e
            self._start(file, data, file.rsplit(".", 1)[1], volume, loop)

    def _start(self, name, data, kind, volume, loop):
        try:
            self.clips.append(Clip(name, data, kind, volume, loop, lambda: self.changed()))
        except (OSError, ImportError, RuntimeError) as e:
            raise ValueError("Windows can't play this sound.") from e
        self.changed()

    def alarm(self, file: str, key: str):
        """Repeats a sound until `stop(key)`: a clip, or Windows' own alarm."""
        own = bool(FILE.fullmatch(file))
        path = _folder() / file if own else ALARM
        with self.lock:
            try:
                self._start(key, path.read_bytes(), path.suffix[1:].lower(), 100, True)
            except (OSError, ValueError):
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)

    def stop(self, name: str = ""):
        """Stops one sound, or all of them."""
        with self.lock:
            for c in self.clips:
                if not name or c.name == name:
                    c.stop()
            self.clips = [c for c in self.clips if not c.over]
        self.changed()


board = Sounds()
