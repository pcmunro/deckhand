"""Records keys as they are pressed in any program, for a macro. Listens only between start() and stop()."""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from . import keys

user32 = ctypes.WinDLL("user32", use_last_error=True)
MAX_EVENTS, MAX_GAP = 600, 30000
NAMES = {vk: n for n, (_, vk) in keys.KEYS.items() if n != "numenter"}
NAMES |= {0x10: "shift", 0xA0: "shift", 0xA1: "shift", 0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl", 0x12: "alt", 0xA4: "alt", 0xA5: "alt", 0x5B: "win", 0x5C: "win"}


class _KEY(ctypes.Structure):
    _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


_HOOK = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOK, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]


class Recorder:
    def __init__(self, changed=lambda: None, injected=False):
        self.changed = changed          # called for each key and when it stops
        self.injected = injected        # also record keys typed by programs, for tests
        self.on = False
        self.events: list[list] = []    # [milliseconds since the one before, key, 1 down or 0 up]
        self._down: dict[str, int] = {}  # key: where in `events` it went down
        self._last = 0
        self._thread = 0
        self._running: threading.Thread | None = None

    def start(self):
        self.stop()
        self.events, self._down, self._last = [], {}, 0
        ready = threading.Event()
        self._running = threading.Thread(target=self._listen, args=(ready,), name="recorder", daemon=True)
        self._running.start()
        ready.wait(3)
        if not self.on:
            raise ValueError("Windows didn't allow listening to the keyboard.")

    def stop(self) -> list[list]:
        if self._running and self._running.is_alive():
            user32.PostThreadMessageW(self._thread, 0x12, 0, 0)
            self._running.join(3)
        return self.result()

    def result(self) -> list[list]:
        """What was recorded, with keys that were still down let go at the end."""
        return self.events + [[0, k, 0] for k in reversed(self._down)]

    def _listen(self, ready: threading.Event):
        self._thread = ctypes.windll.kernel32.GetCurrentThreadId()
        proc = _HOOK(self._hear)
        hook = user32.SetWindowsHookExW(13, proc, None, 0)
        self.on = bool(hook)
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # gives this thread a message queue
        ready.set()
        if not hook:
            return
        user32.SetTimer(None, 0, 300_000, None)  # never listen for more than five minutes
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0 and msg.message != 0x113 and self.on:
            pass
        user32.UnhookWindowsHookEx(hook)
        self.on = False
        self.changed()

    def _hear(self, code: int, what: int, at: int) -> int:
        if code == 0 and self.on:
            k = ctypes.cast(at, ctypes.POINTER(_KEY)).contents
            if (not k.flags & 0x10 or self.injected) and self.take(k.vk, bool(k.flags & 1), what in (0x100, 0x104), k.time):
                return 1  # the stop shortcut is not for the program in front
        return user32.CallNextHookEx(None, code, what, at)

    def take(self, vk: int, extended: bool, down: bool, at: int) -> bool:
        """One key from the keyboard. True if it was the shortcut that ends the recording."""
        name = "numenter" if vk == 0x0D and extended else NAMES.get(vk)
        if not name or down == (name in self._down):
            return False  # an unknown key, or the keyboard repeating a held one
        if down and name == "s" and set(self._down) == {"ctrl", "alt"}:
            del self.events[min(self._down.values()):]
            self._down = {}
            self._finish()
            return True
        gap = min(MAX_GAP, max(0, at - self._last)) if self.events else 0
        self._last = at
        if down:
            self._down[name] = len(self.events)
        else:
            del self._down[name]
        self.events.append([gap, name, int(down)])
        if len(self.events) >= MAX_EVENTS:
            self._finish()
        self.changed()
        return False

    def _finish(self):
        self.on = False
        user32.PostThreadMessageW(self._thread, 0x12, 0, 0)
