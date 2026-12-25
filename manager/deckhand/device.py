"""Serial link to the board: finds it, keeps it connected, sends layouts and firmware."""
from __future__ import annotations

import json
import queue
import threading
import time
import zlib

import serial
from serial.tools import list_ports

BAUD = 921600
CHUNK = 4096
# USB IDs worth trying: the board's UART chip (CH343) and the ESP32-S3's own USB port.
KNOWN_IDS = {(0x1A86, 0x55D3), (0x303A, 0x822E)}


class DeviceError(Exception):
    pass


class Device:
    """`on_event(dict)` is called from the reader thread for presses, page changes and link changes."""

    def __init__(self, on_event=lambda e: None):
        self.on_event = on_event
        self.info: dict | None = None
        self.port: str | None = None
        self.error = ""
        self.paused = False  # set while esptool needs the port
        self._ser: serial.Serial | None = None
        self._next = 1
        self._waiting: dict[int, queue.Queue] = {}
        self._write = threading.Lock()
        self._job = threading.Lock()  # one transfer at a time
        self._stop = threading.Event()
        self.busy = False
        self.retries = 0  # chunks sent again during the last transfer
        self.looks: tuple[int, float] | None = None  # live pictures the board shows, and when it said so; None if it can't

    # -- connection -------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self._ser is not None and self.info is not None

    def start(self):
        threading.Thread(target=self._run, name="deck-link", daemon=True).start()

    def stop(self):
        self._stop.set()
        self._close()

    @staticmethod
    def candidates() -> list[tuple[str, bool]]:
        """Ports worth trying, and whether each is the ESP32-S3's own USB port."""
        ports = [p for p in list_ports.comports() if (p.vid, p.pid) in KNOWN_IDS]
        # Prefer the native USB port when both cables are plugged in: it is faster.
        ports.sort(key=lambda p: p.vid != 0x303A)
        return [(p.device, p.vid == 0x303A) for p in ports]

    def _run(self):
        last_ping = 0.0
        while not self._stop.is_set():
            if self.paused:
                self._close()
                time.sleep(0.2)
                continue
            if not self.connected:
                if not self._connect():
                    self._stop.wait(1.5)
                continue
            if time.time() - last_ping > 2 and not self.busy:
                last_ping = time.time()
                try:
                    r = self.request("ping", timeout=2.5)
                    self.looks = (r["looks"], last_ping) if "looks" in r else None
                    now = {k: r[k] for k in ("usbKeys", "knobs") if k in r}
                    if self.info and any(self.info.get(k) != v for k, v in now.items()):
                        self.info.update(now)
                        self.on_event({"evt": "link"})
                except DeviceError:
                    if not self.busy:
                        self._close()
            self._stop.wait(0.25)

    def _connect(self) -> bool:
        ports = self.candidates()
        if not ports:
            self.error = "No board found. Plug it in with a USB data cable."
        for port, native in ports:
            ser = serial.Serial()
            ser.port, ser.baudrate, ser.timeout, ser.write_timeout = port, BAUD, 0.05, 3
            # On the UART port these lines can reset the board. The native port only answers while DTR is on.
            ser.dtr, ser.rts = native, False
            try:
                ser.open()
            except (serial.SerialException, OSError):
                self.error = f"{port} is in use by another program."
                continue
            self._ser = ser
            threading.Thread(target=self._read, args=(ser,), name="deck-read", daemon=True).start()
            for _ in range(4):
                try:
                    info = self.request("hello", timeout=0.8)
                except DeviceError:
                    continue
                if info.get("app") == "deckhand":
                    self.info, self.port, self.error = info, port, ""
                    self.on_event({"evt": "link"})
                    return True
            self.error = f"A board on {port} isn't running Deckhand firmware yet."
            self._close()
        return False

    def _close(self):
        ser, self._ser = self._ser, None
        had = self.info is not None
        self.info = self.port = None
        if ser:
            try:
                ser.close()
            except Exception:
                pass
        for q in list(self._waiting.values()):
            q.put({"ok": False, "err": "the board was disconnected"})
        if had:
            self.on_event({"evt": "link"})

    def _read(self, ser: serial.Serial):
        buf = bytearray()
        raw_left, raw_msg = 0, None
        while self._ser is ser:
            try:
                data = ser.read(max(1, ser.in_waiting))
            except Exception:
                if self._ser is ser:
                    self._close()
                return
            buf += data
            while buf:
                if raw_msg is not None:
                    if len(buf) < raw_left:
                        break
                    raw_msg["data"] = bytes(buf[:raw_left])
                    del buf[:raw_left]
                    self._deliver(raw_msg)
                    raw_msg = None
                    continue
                cut = buf.find(b"\n")
                if cut < 0:
                    if len(buf) > 65536:
                        buf.clear()
                    break
                line = bytes(buf[:cut]).strip()
                del buf[: cut + 1]
                at = line.find(b"{")
                if at < 0:
                    continue
                try:
                    msg = json.loads(line[at:])
                except ValueError:
                    continue
                if msg.get("raw"):
                    raw_left, raw_msg = msg["raw"], msg
                else:
                    self._deliver(msg)

    def _deliver(self, msg: dict):
        if "evt" in msg:
            if msg["evt"] == "ready" and self.info is not None:
                self.info = None  # it restarted: greet it again
                threading.Thread(target=self._close, daemon=True).start()
                return
            try:
                self.on_event(msg)
            except Exception as e:  # a faulty handler must not kill the link
                print("event handler:", e)
            return
        q = self._waiting.get(msg.get("id"))
        if q:
            q.put(msg)

    # -- requests ---------------------------------------------------------
    def request(self, cmd: str, timeout: float = 3, raw: bytes = b"", **args) -> dict:
        ser = self._ser
        if ser is None:
            raise DeviceError("The board isn't connected.")
        q: queue.Queue = queue.Queue()
        with self._write:
            rid, self._next = self._next, self._next + 1
            self._waiting[rid] = q
            try:
                line = json.dumps({"id": rid, "cmd": cmd, **args}, separators=(",", ":")).encode() + b"\n"
                # The leading newline ends whatever a garbled earlier message left behind.
                ser.write(b"\n" + line + raw)
            except Exception as e:
                self._waiting.pop(rid, None)
                raise DeviceError(f"Could not write to the board: {e}") from e
        try:
            r = q.get(timeout=timeout)
        except queue.Empty:
            raise DeviceError(f"The board didn't answer ({cmd}).") from None
        finally:
            self._waiting.pop(rid, None)
        if not r.get("ok"):
            raise DeviceError(r.get("err", "unknown error"))
        return r

    def transfer(self, kind: str, data: bytes, progress=lambda f: None):
        if not self.connected:
            raise DeviceError("The board isn't connected.")
        if not self._job.acquire(timeout=5):
            raise DeviceError("Another transfer is still running.")
        self.busy = True
        self.retries = 0
        try:
            self.request("begin", timeout=10, kind=kind, size=len(data), crc=zlib.crc32(data))
            for off in range(0, len(data), CHUNK):
                part = data[off : off + CHUNK]
                for attempt in range(5):
                    try:
                        self.request("data", timeout=2.5, raw=part, off=off, len=len(part), crc=zlib.crc32(part))
                        break
                    except DeviceError:
                        if attempt == 4 or self._ser is None:
                            raise
                        self.retries += 1
                        time.sleep(0.1)
                progress(min(1.0, (off + len(part)) / len(data)))
            self.request("end", timeout=30)
        except DeviceError:
            try:
                self.request("abort", timeout=2)
            except DeviceError:
                pass
            raise
        finally:
            self.busy = False
            self._job.release()

    def send_look(self, page: str, slot: int, packed: bytes) -> bool:
        """A new picture for one button, or its stored one again if `packed` is empty. False if the link is taken."""
        if not self._job.acquire(blocking=False):
            return False
        try:
            if not packed:
                self.request("look", page=page, slot=slot, size=0, len=0)
            for attempt in range(3):
                try:
                    for off in range(0, len(packed), CHUNK):
                        part = packed[off : off + CHUNK]
                        first = {"page": page, "slot": slot, "size": len(packed)} if off == 0 else {}
                        self.request("look", raw=part, off=off, len=len(part), crc=zlib.crc32(part), **first)
                    return True
                except DeviceError:
                    if attempt == 2 or self._ser is None:
                        raise
                    time.sleep(0.05)
            return True
        finally:
            self._job.release()

    def send_layout(self, blob: bytes, progress=lambda f: None):
        self.transfer("layout", blob, progress)
        info = self.request("hello")
        if self.info:
            self.info = info

    def screenshot(self):
        """What the board is showing right now, as a PIL image."""
        import numpy as np
        from PIL import Image

        r = self.request("shot", timeout=20)
        a = np.frombuffer(r["data"], dtype="<u2").reshape(-1, 2)
        px = np.repeat(a[:, 1], a[:, 0]).reshape(480, 800).astype(np.uint32)
        r8, g8, b8 = (px >> 11) << 3, ((px >> 5) & 63) << 2, (px & 31) << 3
        return Image.fromarray(np.dstack([r8 | r8 >> 5, g8 | g8 >> 6, b8 | b8 >> 5]).astype("uint8"))
