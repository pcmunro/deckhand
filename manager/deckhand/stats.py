"""What this PC is doing: processor, memory and graphics card, without any extra program."""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

kernel32 = ctypes.WinDLL("kernel32")


class _MEMORY(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD)] + [(n, ctypes.c_ulonglong) for n in "abcdefg"]


def memory() -> int:
    m = _MEMORY(ctypes.sizeof(_MEMORY))
    kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.load


class Processor:
    def __init__(self):
        self.last = self._times()
        self.at, self.value = time.time(), 0

    @staticmethod
    def _times() -> tuple[int, int]:
        t = [wintypes.FILETIME() for _ in range(3)]
        kernel32.GetSystemTimes(*map(ctypes.byref, t))
        idle, kernel, user = ((x.dwHighDateTime << 32) | x.dwLowDateTime for x in t)
        return idle, kernel + user  # kernel time includes idle time

    def __call__(self) -> int:
        """Average load since the last reading, at least a second ago."""
        if time.time() - self.at >= 1:
            now = self._times()
            idle, total = now[0] - self.last[0], now[1] - self.last[1]
            self.last, self.at = now, time.time()
            if total > 0:
                self.value = round(100 * (1 - idle / total))
        return self.value


class _VALUE(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class _ITEM(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("v", _VALUE)]


class Graphics:
    """Load of any graphics card, from Windows' own counters: the busiest engine, as Task Manager shows it."""

    def __init__(self):
        self.pdh = ctypes.WinDLL("pdh")
        self.query, self.counter = ctypes.c_void_p(), ctypes.c_void_p()
        self.at, self.value = 0.0, None
        self.pdh.PdhOpenQueryW(None, None, ctypes.byref(self.query))
        self.found = not self.pdh.PdhAddEnglishCounterW(self.query, r"\GPU Engine(*)\Utilization Percentage", None, ctypes.byref(self.counter))
        self.pdh.PdhCollectQueryData(self.query)

    def __call__(self) -> int | None:
        if not self.found or time.time() - self.at < 1.5:
            return self.value
        self.at = time.time()
        self.pdh.PdhCollectQueryData(self.query)
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        self.pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return self.value
        buf = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), buf):
            return self.value
        engines: dict[str, float] = {}
        for item in (_ITEM * count.value).from_buffer(buf):
            if item.v.status in (0, 1):  # "pid_1_luid_0x0_0x1_phys_0_eng_0_engtype_3D": one row for each program
                engine = item.name.split("_luid_", 1)[-1]
                engines[engine] = engines.get(engine, 0) + item.v.value
        self.value = min(100, round(max(engines.values(), default=0)))
        return self.value


class Temperature:
    """Graphics card temperature. Only NVIDIA's driver offers it to every program."""

    def __init__(self):
        self.at, self.value, self.card = 0.0, None, ctypes.c_void_p()
        try:
            self.nvml = ctypes.WinDLL(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "nvml.dll"))
            self.found = not self.nvml.nvmlInit_v2() and not self.nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.card))
        except (OSError, AttributeError):
            self.found = False

    def __call__(self) -> int | None:
        if self.found and time.time() - self.at >= 2:
            self.at, t = time.time(), wintypes.UINT()
            self.value = t.value if not self.nvml.nvmlDeviceGetTemperature(self.card, 0, ctypes.byref(t)) else None
        return self.value


class _PROCESS(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("pri", wintypes.LONG),
                ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]


def running() -> set[str]:
    """File names of everything that is running, in small letters."""
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    h = wintypes.HANDLE(kernel32.CreateToolhelp32Snapshot(2, 0))
    p, out = _PROCESS(ctypes.sizeof(_PROCESS)), set()
    more = kernel32.Process32FirstW(h, ctypes.byref(p))
    while more:
        out.add(p.exe.lower())
        more = kernel32.Process32NextW(h, ctypes.byref(p))
    kernel32.CloseHandle(h)
    return out


def clock_24h() -> bool:
    buf = ctypes.create_unicode_buffer(80)
    kernel32.GetLocaleInfoEx(None, 0x79, buf, 80)  # the user's short time format
    return "H" in buf.value
