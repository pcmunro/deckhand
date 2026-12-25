"""Just enough COM to call Windows interfaces by their place in the method table."""
from __future__ import annotations

import ctypes
import uuid
from ctypes import wintypes

ole32 = ctypes.WinDLL("ole32")


class GUID(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]

    def __init__(self, text: str):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


def ready():
    """COM has to be started once in every thread that uses it; repeating it does no harm."""
    ole32.CoInitializeEx(None, 0)


class Ref:
    """An interface pointer that is let go when this object is."""

    def __init__(self, ptr: ctypes.c_void_p):
        self.ptr = ptr

    def call(self, index: int, *args, ok=(0, 1)):
        table = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        types = [type(a) if isinstance(a, (ctypes._SimpleCData, ctypes.Structure)) else ctypes.c_void_p for a in args]
        r = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])(self.ptr, *args)
        if r not in ok:
            raise OSError(f"Windows reported error 0x{r & 0xFFFFFFFF:08x}.")
        return r

    def get(self, index: int, *args) -> "Ref":
        """For methods whose last argument returns another interface."""
        out = ctypes.c_void_p()
        self.call(index, *args, ctypes.byref(out))
        return Ref(out)

    def query(self, iid: str) -> "Ref":
        return self.get(0, ctypes.byref(GUID(iid)))

    def __del__(self):
        if self.ptr:
            table = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(table[2])(self.ptr)
            self.ptr = None


def create(clsid: str, iid: str) -> Ref:
    ready()
    out = ctypes.c_void_p()
    ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    r = ole32.CoCreateInstance(ctypes.byref(GUID(clsid)), None, 23, ctypes.byref(GUID(iid)), ctypes.byref(out))
    if r:
        raise OSError(f"Windows reported error 0x{r & 0xFFFFFFFF:08x}.")
    return Ref(out)
