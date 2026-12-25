"""Runs button actions on this PC."""
from __future__ import annotations

import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes

from . import audio, keys, media, obs, sounds

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):  # only here so INPUT gets its real size
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
KEYUP, UNICODE, EXTENDEDKEY = 2, 4, 1


def _send(items: list[tuple[int, int, int]]):
    if not items:
        return
    arr = (_INPUT * len(items))()
    for a, (vk, scan, flags) in zip(arr, items):
        a.type = 1
        a.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
    if user32.SendInput(len(arr), arr, ctypes.sizeof(_INPUT)) != len(arr):
        raise OSError("Windows blocked the keystroke. If the active window runs as administrator, "
                      "connect the board's USB port so it can type directly.")


def _vk(vk: int, up=False):
    scan = user32.MapVirtualKeyW(vk, 0)
    return vk, scan, (EXTENDEDKEY if vk in keys.EXTENDED else 0) | (KEYUP if up else 0)


def press_combo(combo: str):
    mods, ks = keys.parse(combo)
    vks = [keys.MODS[m][1] for m in mods] + [keys.KEYS[k][1] for k in ks]
    _send([_vk(v) for v in vks])
    time.sleep(0.03)
    _send([_vk(v, True) for v in reversed(vks)])


def play_macro(events: list[list], stop: threading.Event):
    """`events`: [milliseconds to wait, key, 1 down or 0 up]. Never leaves a key down, even when stopped."""
    vks = {k: v[1] for k, v in {**keys.KEYS, **keys.MODS}.items()}
    held, due = [], time.perf_counter()
    try:
        for ms, key, down in events:
            due += ms / 1000  # counted from the start, so small delays don't add up
            if stop.wait(max(0, due - time.perf_counter())):
                break
            _send([_vk(vks[key], not down)])
            held = [k for k in held if k != key] + ([key] if down else [])
    finally:
        _send([_vk(vks[k], True) for k in reversed(held)])


def press_media(name: str):
    vk = keys.MEDIA[name][1]
    _send([(vk, 0, EXTENDEDKEY), (vk, 0, EXTENDEDKEY | KEYUP)])


def type_text(text: str):
    for ch in text.replace("\r\n", "\n"):
        if ch == "\n":
            _send([_vk(0x0D), _vk(0x0D, True)])
        else:
            raw = ch.encode("utf-16-le")
            units = [int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)]
            _send([(0, u, UNICODE) for u in units] + [(0, u, UNICODE | KEYUP) for u in units])
        time.sleep(0.002)


def open_target(target: str, args: str = ""):
    target = os.path.expandvars(target.strip().strip('"'))
    if not target:
        raise ValueError("Nothing to open: choose an app, file or link.")
    if "://" not in target and target.lower().startswith("www."):
        target = "https://" + target
    folder = os.path.dirname(target) if os.path.isabs(target) else ""
    kw = {"cwd": folder} if os.path.isdir(folder) else {}
    os.startfile(target, "open", args, **kw)


def run_command(command: str, shell: str = "powershell", window: bool = False):
    if not command.strip():
        raise ValueError("The command is empty.")
    if shell == "cmd":
        line = f'cmd.exe /d /s {"/k" if window else "/c"} "{command}"'
    else:
        line = ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass"]
        line += (["-NoExit"] if window else []) + ["-Command", command]
    flags = subprocess.CREATE_NEW_CONSOLE if window else subprocess.CREATE_NO_WINDOW
    home = os.path.expanduser("~")
    if window:
        subprocess.Popen(line, creationflags=flags, cwd=home)
        return
    p = subprocess.Popen(line, creationflags=flags, cwd=home, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        out, _ = p.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        return  # still running: fine, leave it
    if p.returncode:
        tail = out.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no output"]
        raise RuntimeError(f"The command ended with code {p.returncode}: {tail[0][:200]}")


def run(steps: list[dict], stop: threading.Event | None = None, go=None, clock=None):
    """Runs the steps until `stop` is set. `go` changes the page; without it the board does that itself.
    `clock` starts, pauses or resets the timer on the button that was pressed."""
    from . import profile

    stop = stop or threading.Event()
    for s in steps:
        kind = s.get("type")
        if stop.is_set():
            return
        if kind == "macro":
            play_macro(profile.macro_times(profile._macro(s)), stop)
        elif kind == "volume":
            audio.change(s.get("app", ""), s.get("how", "up"), float(s.get("by") or 5))
        elif kind == "mic":
            audio.set_mic(s.get("do", "toggle"))
        elif kind == "player":
            media.player.do(s.get("do", "playpause"), s.get("app", ""))
        elif kind == "obs":
            obs.client.do(s.get("what", "scene"), s.get("name", ""))
        elif kind == "sound":
            if s.get("do") == "stop":
                sounds.board.stop()
            else:
                sounds.board.play(s.get("file", ""), int(s.get("volume", 100)), s.get("again", "restart"), bool(s.get("loop")))
        elif kind == "timer":
            if clock is None:
                raise ValueError("A timer needs a button that shows it.")
            clock(s.get("do", "toggle"))
        elif kind == "page" and go:
            go(s.get("page", "next"))
        elif kind == "hotkey":
            press_combo(s.get("keys", ""))
        elif kind == "media":
            press_media(s.get("key", "playpause"))
        elif kind == "text":
            type_text(s.get("text", ""))
        elif kind == "open":
            open_target(s.get("target", ""), s.get("args", ""))
        elif kind == "command":
            run_command(s.get("command", ""), s.get("shell", "powershell"), bool(s.get("window")))
        elif kind == "wait":
            stop.wait(min(30000, max(0, int(s.get("ms", 0)))) / 1000)


def foreground_app() -> str:
    """File name of the program in front, such as 'chrome.exe'."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(n))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(h))


def us_keyboard() -> bool:
    user32.GetKeyboardLayout.restype = ctypes.c_size_t
    tid = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    return (user32.GetKeyboardLayout(tid) & 0xFFFF) == 0x0409
