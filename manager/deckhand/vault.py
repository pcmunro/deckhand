"""Settings for connections, such as the OBS password. Windows encrypts them for this user, and they stay out of backups."""
from __future__ import annotations

import base64
import ctypes
import json
import os
from ctypes import wintypes


def _file():
    from . import profile
    return profile.HOME / "connections.json"


class _BLOB(ctypes.Structure):
    _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


def _crypt(data: bytes, lock: bool) -> bytes:
    crypt32, kernel32 = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    src, out = _BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))), _BLOB()
    f = crypt32.CryptProtectData if lock else crypt32.CryptUnprotectData
    if not f(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("Windows could not read the saved password. Enter it again.")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        kernel32.LocalFree(out.p)


def load(name: str) -> dict:
    try:
        d = json.loads(_file().read_text("utf-8"))[name]
        d["password"] = _crypt(base64.b64decode(d["password"]), False).decode() if d.get("password") else ""
        return d
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save(name: str, data: dict) -> None:
    try:
        everything = json.loads(_file().read_text("utf-8"))
    except (OSError, ValueError):
        everything = {}
    d = dict(data)
    if d.get("password"):
        d["password"] = base64.b64encode(_crypt(d["password"].encode(), True)).decode()
    everything[name] = d
    at = _file()
    tmp = at.with_suffix(".tmp")
    tmp.write_text(json.dumps(everything, indent=1), "utf-8")
    os.replace(tmp, at)
