"""Where the mark on each knob points. The knobs only report clicks, so the app counts them and remembers the count between runs."""
from __future__ import annotations

import json
import os
import threading
import time

from . import profile

CLICKS = 24  # in a full turn of the Bourns PEC11R-4215F-S0024
SETTLE = 2.0  # seconds without a turn before the place is written down


class Dials:
    def __init__(self):
        self.lock = threading.Lock()
        self.save_at: float | None = None
        try:
            at = json.loads(self.file().read_text("utf-8"))
            self.at = [int(at[i]) % CLICKS for i in range(profile.KNOBS)]
        except (OSError, ValueError, TypeError, LookupError):
            self.at = [0] * profile.KNOBS

    @staticmethod
    def file():
        return profile.HOME / "knobs.json"

    def turn(self, i: int, clicks: int):
        """Clockwise is positive."""
        if 0 <= i < len(self.at):
            with self.lock:
                self.at[i] = (self.at[i] + clicks) % CLICKS
                self.save_at = time.monotonic() + SETTLE

    def zero(self, i: int | None = None):
        """The mark on this knob, or on all of them, points straight up right now."""
        with self.lock:
            for n in range(len(self.at)) if i is None else [i]:
                self.at[n] = 0
            self.save_at = time.monotonic()

    def save(self):
        """Called often; writes only once a knob has come to rest."""
        with self.lock:
            if self.save_at is None or time.monotonic() < self.save_at:
                return
            self.save_at, text = None, json.dumps(self.at)
        tmp = self.file().with_suffix(".tmp")
        tmp.write_text(text, "utf-8")
        os.replace(tmp, self.file())
