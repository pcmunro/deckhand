"""Key names -> USB HID usage codes (for the board) and Windows virtual keys (for this PC)."""
from __future__ import annotations

MODS = {"ctrl": (0x01, 0x11), "shift": (0x02, 0x10), "alt": (0x04, 0x12), "win": (0x08, 0x5B)}

KEYS: dict[str, tuple[int, int]] = {}
for _i, _c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    KEYS[_c] = (0x04 + _i, 0x41 + _i)
for _i, _c in enumerate("1234567890"):
    KEYS[_c] = (0x1E + _i, ord(_c))
for _i in range(12):
    KEYS[f"f{_i + 1}"] = (0x3A + _i, 0x70 + _i)
    KEYS[f"f{_i + 13}"] = (0x68 + _i, 0x7C + _i)
for _i in range(9):
    KEYS[f"num{_i + 1}"] = (0x59 + _i, 0x61 + _i)
KEYS |= {
    "enter": (0x28, 0x0D), "esc": (0x29, 0x1B), "backspace": (0x2A, 0x08), "tab": (0x2B, 0x09),
    "space": (0x2C, 0x20), "-": (0x2D, 0xBD), "=": (0x2E, 0xBB), "[": (0x2F, 0xDB), "]": (0x30, 0xDD),
    "\\": (0x31, 0xDC), ";": (0x33, 0xBA), "'": (0x34, 0xDE), "`": (0x35, 0xC0), ",": (0x36, 0xBC),
    ".": (0x37, 0xBE), "/": (0x38, 0xBF), "capslock": (0x39, 0x14), "printscreen": (0x46, 0x2C),
    "scrolllock": (0x47, 0x91), "pause": (0x48, 0x13), "insert": (0x49, 0x2D), "home": (0x4A, 0x24),
    "pageup": (0x4B, 0x21), "delete": (0x4C, 0x2E), "end": (0x4D, 0x23), "pagedown": (0x4E, 0x22),
    "right": (0x4F, 0x27), "left": (0x50, 0x25), "down": (0x51, 0x28), "up": (0x52, 0x26),
    "numlock": (0x53, 0x90), "num/": (0x54, 0x6F), "num*": (0x55, 0x6A), "num-": (0x56, 0x6D),
    "numplus": (0x57, 0x6B), "numenter": (0x58, 0x0D), "num0": (0x62, 0x60), "num.": (0x63, 0x6E),
    "menu": (0x65, 0x5D),
}
# Virtual keys Windows treats as "extended"; without the flag it may type numpad keys instead.
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5D, 0x6F, 0x90}

# name: (consumer usage, virtual key, label)
MEDIA = {
    "playpause": (0xCD, 0xB3, "Play / pause"),
    "next": (0xB5, 0xB0, "Next track"),
    "prev": (0xB6, 0xB1, "Previous track"),
    "stop": (0xB7, 0xB2, "Stop"),
    "mute": (0xE2, 0xAD, "Mute sound"),
    "volup": (0xE9, 0xAF, "Volume up"),
    "voldown": (0xEA, 0xAE, "Volume down"),
}


def parse(combo: str) -> tuple[list[str], list[str]]:
    """'ctrl+shift+m' -> (['ctrl', 'shift'], ['m']). Raises ValueError with a readable message."""
    mods, keys = [], []
    for part in (p.strip().lower() for p in combo.split("+")):
        if not part:
            raise ValueError("The shortcut is incomplete.")
        if part in MODS:
            if part not in mods:
                mods.append(part)
        elif part in KEYS:
            keys.append(part)
        else:
            raise ValueError(f"Unknown key: {part}")
    if not mods and not keys:
        raise ValueError("No keys set.")
    if len(keys) > 6:
        raise ValueError("At most six keys can be held at once.")
    return mods, keys
