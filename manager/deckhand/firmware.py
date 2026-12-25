"""Firmware updates: over the normal link, or a full install through the UART port."""
from __future__ import annotations

import contextlib
import io
import re
import sys
import time
from pathlib import Path

from serial.tools import list_ports

from .device import Device, DeviceError

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
BUNDLE = ROOT / "firmware"
PARTS = [(0x0, "bootloader.bin"), (0x8000, "partitions.bin"), (0xE000, "boot_app0.bin"), (0x10000, "firmware.bin")]


def version_of(data: bytes) -> str:
    m = re.search(rb"Firmware (\d+\.\d+\.\d+)\0", data)
    return m.group(1).decode() if m else ""


def bundled_version() -> str:
    try:
        return version_of((BUNDLE / "firmware.bin").read_bytes())
    except OSError:
        return ""


def check(data: bytes):
    if len(data) < 100_000 or data[0] != 0xE9 or data[12:14] != b"\x09\x00":
        raise DeviceError("This isn't firmware for an ESP32-S3.")
    if b"Deckhand" not in data:
        raise DeviceError("This firmware isn't Deckhand. Sending it would cut the board off from this app.")
    if len(data) > 0x300000:
        raise DeviceError("This firmware is too large for the board.")


def update(dev: Device, data: bytes, progress):
    check(data)
    dev.transfer("firmware", data, progress)


def uart_ports() -> list[str]:
    return [p.device for p in list_ports.comports() if (p.vid, p.pid) == (0x1A86, 0x55D3)]


class _Tee(io.TextIOBase):
    """Turns esptool's printed percentages into progress."""

    def __init__(self, progress):
        self.progress, self.text = progress, ""

    def write(self, s):
        self.text += s
        m = re.findall(r"(\d+(?:\.\d+)?)%", s)
        if m:
            self.progress(float(m[-1]) / 100)
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


def install(dev: Device, progress):
    """Writes everything, bootloader included. Works on a blank or broken board."""
    import esptool

    ports = uart_ports()
    if not ports:
        raise DeviceError("Connect the USB-C port marked UART for a full install.")
    if any(not (BUNDLE / n).exists() for _, n in PARTS):
        raise DeviceError("The firmware files are missing from this copy of Deckhand.")
    dev.paused = True
    out = _Tee(progress)
    try:
        time.sleep(0.8)  # let the link release the port
        args = ["--chip", "esp32s3", "--port", ports[0], "--baud", "921600", "write-flash"]
        for at, name in PARTS:
            args += [hex(at), str(BUNDLE / name)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                esptool.main(args)
            except SystemExit as e:
                if e.code:
                    raise DeviceError("Install failed: " + (out.text.strip().splitlines() or ["unknown error"])[-1]) from e
    except DeviceError:
        raise
    except Exception as e:
        raise DeviceError(f"Install failed: {e}") from e
    finally:
        dev.paused = False
