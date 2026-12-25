"""Windows shell helpers: installed apps, program icons, start with Windows."""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import uuid
import winreg
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def installed_apps() -> list[dict]:
    """Everything in the Start menu, Store apps included."""
    ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
    r = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-Command", ps], capture_output=True, timeout=30,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    rows = json.loads(r.stdout.decode("utf-8", "replace") or "[]")
    rows = [rows] if isinstance(rows, dict) else rows
    apps = [{"name": a["Name"], "target": "shell:AppsFolder\\" + a["AppID"]} for a in rows
            if a.get("Name") and a.get("AppID") and not str(a["AppID"]).startswith("http")]
    return sorted(apps, key=lambda a: a["name"].lower())


class _GUID(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG), ("bmWidthBytes", wintypes.LONG),
                ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD), ("bmBits", ctypes.c_void_p)]


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("x", wintypes.LONG), ("y", wintypes.LONG), ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


def icon_image(target: str, size: int = 256) -> Image.Image:
    """The icon Explorer shows for a program, file, folder or Store app."""
    shell32, gdi32, user32, ole32 = (ctypes.WinDLL(n) for n in ("shell32", "gdi32", "user32", "ole32"))
    ole32.CoInitializeEx(None, 0)
    shell32.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
    shell32.SHCreateItemFromParsingName.restype = ctypes.c_long
    item = ctypes.c_void_p()
    iid = _GUID("bcc18b79-ba16-442f-80c4-8a59c30c463b")  # IShellItemImageFactory
    if shell32.SHCreateItemFromParsingName(target, None, ctypes.byref(iid), ctypes.byref(item)) != 0:
        raise ValueError("Windows has no icon for this.")
    vtbl = ctypes.cast(item, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_image = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.SIZE, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(vtbl[3])
    release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtbl[2])
    hbm = ctypes.c_void_p()
    try:
        if get_image(item, wintypes.SIZE(size, size), 0x4, ctypes.byref(hbm)) != 0:  # icon only, never a thumbnail
            raise ValueError("Windows has no icon for this.")
    finally:
        release(item)
    gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    user32.GetDC.restype = ctypes.c_void_p
    user32.GetDC.argtypes = [ctypes.c_void_p]
    user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    try:
        bm = _BITMAP()
        gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm))
        w, h = bm.bmWidth, abs(bm.bmHeight)
        bih = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        dc = user32.GetDC(None)
        gdi32.GetDIBits(dc, hbm, 0, h, buf, ctypes.byref(bih), 0)
        user32.ReleaseDC(None, dc)
    finally:
        gdi32.DeleteObject(hbm)
    a = np.frombuffer(buf.raw, np.uint8).reshape(h, w, 4).astype(np.float32)
    alpha = a[..., 3:4]
    rgb = np.where(alpha > 0, a[..., 2::-1] * 255 / np.maximum(alpha, 1), 0).clip(0, 255)  # undo premultiplied alpha
    im = Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8), "RGBA")
    if size > 48:  # an icon that only exists in small comes back tiny, inside a thin frame
        inner = im.crop((6, 6, w - 6, h - 6)).getchannel("A").getbbox()
        if inner and max(inner[2] - inner[0], inner[3] - inner[1]) <= 64:
            return icon_image(target, 48)
    box = im.getbbox()
    if not box:
        raise ValueError("Windows has no icon for this.")
    return im.crop(box)


def _launch_line() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    main = Path(__file__).resolve().parent.parent / "deckhand.pyw"
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pyw}" "{main}" --background'


def autostart(on: bool | None = None) -> bool:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
        if on is True:
            winreg.SetValueEx(k, "Deckhand", 0, winreg.REG_SZ, _launch_line())
        elif on is False:
            try:
                winreg.DeleteValue(k, "Deckhand")
            except FileNotFoundError:
                pass
        try:
            winreg.QueryValueEx(k, "Deckhand")
            return True
        except FileNotFoundError:
            return False
