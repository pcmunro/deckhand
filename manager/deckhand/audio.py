"""Windows sound: the main volume, the microphone, and each program's own volume."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from . import com

SPEAKERS, MICROPHONE = 0, 1
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def process_name(pid: int) -> str:
    """File name of a running program, such as 'chrome.exe'."""
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return os.path.basename(buf.value).lower() if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    finally:
        kernel32.CloseHandle(h)


class Control:
    """Volume and mute, of a device or of one program: both work the same, at different places in their tables."""

    def __init__(self, ref: com.Ref, set_volume: int, get_volume: int, set_mute: int, get_mute: int):
        self.ref, self.at = ref, (set_volume, get_volume, set_mute, get_mute)

    @property
    def volume(self) -> float:
        v = ctypes.c_float()
        self.ref.call(self.at[1], ctypes.byref(v))
        return v.value

    @volume.setter
    def volume(self, v: float):
        self.ref.call(self.at[0], ctypes.c_float(min(1.0, max(0.0, v))), None)

    @property
    def muted(self) -> bool:
        m = wintypes.BOOL()
        self.ref.call(self.at[3], ctypes.byref(m))
        return bool(m.value)

    @muted.setter
    def muted(self, on: bool):
        self.ref.call(self.at[2], wintypes.BOOL(on), None)


def _devices() -> com.Ref:
    return com.create("bcde0395-e52f-467c-8e3d-c4579291692e", "a95664d2-9614-4f35-a746-de8db63617e6")


def device(kind: int = SPEAKERS, role: int = 0) -> Control:
    """The device Windows uses by default. Role 2 is the one for calls, which can be a different one."""
    try:
        dev = _devices().get(4, ctypes.c_int(kind), ctypes.c_int(role))
    except OSError:
        raise ValueError("Windows has no microphone." if kind else "Windows has no speakers or headphones.") from None
    end = dev.get(3, ctypes.byref(com.GUID("5cdf2c82-841e-4546-9722-0cf74078229a")), wintypes.DWORD(23), None)
    return Control(end, 7, 9, 14, 15)


def programs() -> list[tuple[str, Control]]:
    """Every program that has a sound channel open now, on any output."""
    out = []
    many = _devices().get(3, ctypes.c_int(SPEAKERS), wintypes.DWORD(1))
    n = wintypes.UINT()
    many.call(3, ctypes.byref(n))
    for i in range(n.value):
        try:
            manager = many.get(4, wintypes.UINT(i)).get(3, ctypes.byref(com.GUID("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f")), wintypes.DWORD(23), None)
            sessions = manager.get(5)
            count = ctypes.c_int()
            sessions.call(3, ctypes.byref(count))
            for j in range(count.value):
                s = sessions.get(4, ctypes.c_int(j))
                pid = wintypes.DWORD()
                s.query("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d").call(14, ctypes.byref(pid), ok=(0, 1, 0x0889000D))
                name = process_name(pid.value) if pid.value else ""
                if name:
                    out.append((name, Control(s.query("87ce5498-68d6-44e5-9215-6da47ef883d8"), 3, 4, 5, 6)))
        except OSError:
            continue  # unplugged meanwhile
    return out


def _pick(app: str) -> list[Control]:
    app = app.strip().lower()
    if not app:
        return [device()]
    exe = app if app.endswith(".exe") else app + ".exe"
    found = [c for name, c in programs() if name == exe]
    if not found:
        raise ValueError(f"{app.removesuffix('.exe').capitalize()} isn't playing or using sound right now.")
    return found


def change(app: str = "", how: str = "up", by: float = 5) -> None:
    """Without `app` this is the main volume. `how`: up, down, set, mute (switches), on, off."""
    targets = _pick(app)
    if how in ("up", "down", "set"):
        base = targets[0].volume
        to = by / 100 if how == "set" else round(base * 100 + (by if how == "up" else -by)) / 100
        for c in targets:
            c.volume = to
            if how == "up" and c.muted:
                c.muted = False
    else:
        muted = not targets[0].muted if how == "mute" else how == "off"
        for c in targets:
            c.muted = muted


def level(app: str = "") -> tuple[int, bool] | None:
    """Volume in percent and whether it is muted, or None if there is nothing to ask."""
    try:
        c = _pick(app)[0]
        return round(c.volume * 100), c.muted
    except (ValueError, OSError):
        return None


def microphones() -> list[Control]:
    return [device(MICROPHONE, 0), device(MICROPHONE, 2)]


def mic_muted() -> bool | None:
    try:
        return device(MICROPHONE, 2).muted
    except (ValueError, OSError):
        return None


def set_mic(do: str = "toggle") -> None:
    """Mutes the microphone in Windows itself, so it is silent in every program."""
    mics = microphones()
    muted = not mics[1].muted if do == "toggle" else do == "mute"
    for m in mics:
        m.muted = muted
