"""Finds the programs and games on this PC, with a picture for each.

An entry is {"name", "target"} plus "icon" when the picture comes from somewhere other than the target.
Every launcher is read on its own, so one that is missing or damaged can't empty the list.
"""
from __future__ import annotations

import json
import os
import re
import traceback
import winreg
from pathlib import Path
from urllib.parse import quote

from PIL import Image

from . import shell

SHARP = 64  # a smaller icon looks blurred on a button
STEAM_URL = re.compile(r"steam://(?:rungameid|run|launch)/(\d+)", re.I)
STEAM_TOOLS = re.compile(r"Steamworks Common|Steam Linux Runtime|Proton\b", re.I)
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
VIEWS = ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_CURRENT_USER, 0))


def _values(path: str) -> dict[str, str]:
    """A registry key's text values, from whichever view of the registry has it."""
    for root, view in VIEWS:
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
                rows = [winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1])]
                if rows:
                    return {n.lower(): str(v) for n, v, _ in rows}
        except OSError:
            pass
    return {}


def _children(path: str) -> list[str]:
    for root, view in VIEWS:
        try:
            with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
                return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            pass
    return []


def _icon_file(value: str) -> str:
    """'C:\\game.exe,0' or '"C:\\game.exe"' as a plain path, or '' if the file is gone."""
    path = os.path.expandvars(re.sub(r",\s*-?\d+$", "", (value or "").strip()).strip('" '))
    return path if os.path.isfile(path) else ""


# -- Steam ---------------------------------------------------------------------
def steam_folder() -> Path | None:
    v = _values(r"Software\Valve\Steam")
    for p in (v.get("steampath"), v.get("installpath"), r"C:\Program Files (x86)\Steam"):
        if p and os.path.isdir(p):
            return Path(p)
    return None


def steam_games(root: Path | None = None) -> list[dict]:
    root = root or steam_folder()
    if not root:
        return []
    folders = {os.path.normcase(os.path.normpath(root)): root}
    try:
        text = (root / "steamapps/libraryfolders.vdf").read_text("utf-8", "replace")
        for p in re.findall(r'"path"\s+"([^"]+)"', text):
            p = p.replace("\\\\", "\\")
            folders.setdefault(os.path.normcase(os.path.normpath(p)), Path(p))
    except OSError:
        pass
    out = {}
    for f in folders.values():
        for m in f.glob("steamapps/appmanifest_*.acf"):
            text = m.read_text("utf-8", "replace")
            name, app = (re.search(rf'"{k}"\s+"([^"]+)"', text) for k in ("name", "appid"))
            if name and app and not STEAM_TOOLS.match(name[1]):
                out[app[1]] = {"name": name[1], "target": f"steam://rungameid/{app[1]}"}
    return list(out.values())


def steam_picture(app: str, root: Path | None = None) -> tuple[Image.Image, bool]:
    """The game's icon if it is sharp enough, else its cover. The flag says it should fill the button."""
    small = None
    shortcut = next((s["icon"] for s in shortcuts() if s.get("icon") and STEAM_URL.match(s["target"]) and STEAM_URL.match(s["target"])[1] == app), "")
    for path in (_icon_file(_values(rf"{UNINSTALL}\Steam App {app}").get("displayicon", "")), shortcut):
        try:
            im = _open(path) if path else None
        except (OSError, ValueError):
            im = None
        if im and max(im.size) >= SHARP:
            return im, False
        small = small or im
    root = root or steam_folder()
    if root:
        cache = root / "appcache/librarycache"
        for pattern in (f"{app}/**/library_capsule.jpg", f"{app}/**/library_600x900.jpg", f"{app}_library_600x900.jpg", f"{app}/**/library_header.jpg",
                        f"{app}/**/header.jpg", f"{app}_header.jpg"):
            for p in cache.glob(pattern):
                try:
                    im = _open(str(p))
                    if im.height > im.width:  # square, from near the top, where most covers have their title
                        y = (im.height - im.width) // 6
                        im = im.crop((0, y, im.width, y + im.width))
                    return im, True
                except (OSError, ValueError):
                    pass
        if not small:  # the 32-dot icon from Steam's own list
            for p in cache.glob(f"{app}/*.jpg"):
                if re.fullmatch(r"[0-9a-f]{40}", p.stem):
                    small = _open(str(p))
    if not small:
        raise ValueError("Steam has no picture for this game yet. Open the game's page in Steam once, then try again.")
    return small, False


# -- Other launchers --------------------------------------------------------------
def epic_games(folder: Path | None = None) -> list[dict]:
    folder = folder or Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    out = []
    for f in folder.glob("*.item"):
        try:
            d = json.loads(f.read_text("utf-8", "replace"))
            if not d.get("LaunchExecutable") or d.get("AppName") != (d.get("MainGameAppName") or d.get("AppName")):
                continue  # an add-on, not a game
            ids = [d[k] for k in ("CatalogNamespace", "CatalogItemId", "AppName")]
            exe = _icon_file(os.path.join(d.get("InstallLocation", ""), d["LaunchExecutable"]))
            out.append({"name": d["DisplayName"], "target": f"com.epicgames.launcher://apps/{quote(':'.join(ids), safe='')}?action=launch&silent=true", "icon": exe})
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    return out


def gog_games() -> list[dict]:
    out = []
    for i in _children(r"Software\GOG.com\Games"):
        v = _values(rf"Software\GOG.com\Games\{i}")
        exe = _icon_file(v.get("exe", ""))
        if exe and v.get("gamename") and not v.get("dependson"):
            out.append({"name": v["gamename"], "target": exe})
    return out


def ubisoft_games() -> list[dict]:
    out = []
    for i in _children(r"Software\Ubisoft\Launcher\Installs"):
        v = _values(rf"{UNINSTALL}\Uplay Install {i}")
        if v.get("displayname"):
            out.append({"name": v["displayname"], "target": f"uplay://launch/{i}/0", "icon": _icon_file(v.get("displayicon", ""))})
    return out


def _folder(name: str) -> Path | None:
    """Where Windows keeps this folder: a desktop is often moved into OneDrive."""
    root = winreg.HKEY_LOCAL_MACHINE if name.startswith("Common") else winreg.HKEY_CURRENT_USER
    try:
        with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, name)[0]))
    except OSError:
        return None


def read_url(path: Path) -> dict | None:
    """A .url shortcut that starts something, as opposed to a web page."""
    text = path.read_bytes()
    text = text.decode("utf-16", "replace") if text[:2] == b"\xff\xfe" else text.decode("utf-8", "replace")
    url, icon = (re.search(rf"^{k}=(.+)$", text, re.M | re.I) for k in ("URL", "IconFile"))
    if not url or re.match(r"(https?|file):", url[1].strip(), re.I) or "://" not in url[1]:
        return None
    return {"name": path.stem, "target": url[1].strip(), "icon": _icon_file(icon[1]) if icon else ""}


def shortcuts() -> list[dict]:
    out = []
    for name in ("Programs", "Common Programs", "Desktop", "Common Desktop"):
        folder = _folder(name)
        if not folder or not folder.is_dir():
            continue
        desktop = name.endswith("Desktop")
        try:
            for p in folder.glob("*.*") if desktop else folder.rglob("*.url"):
                if p.suffix.lower() == ".url":
                    out += filter(None, [read_url(p)])
                elif p.suffix.lower() == ".lnk":  # the Start menu's own come from Windows
                    out.append({"name": p.stem, "target": str(p)})
        except OSError:
            pass
    return out


# -- All together --------------------------------------------------------------------
def programs() -> list[dict]:
    found, seen, errors = [], set(), []
    for source in (steam_games, epic_games, gog_games, ubisoft_games, shell.installed_apps, shortcuts):
        try:
            rows = source()
        except Exception as e:
            traceback.print_exc()
            errors.append(e)
            continue
        for a in rows:
            a = {k: v for k, v in a.items() if v}
            a["target"] = re.sub(r"^shell:AppsFolder\\(?=[\w.+-]+://)", "", a["target"])
            game = STEAM_URL.match(a["target"])
            keys = {re.sub(r"[™®©]", "", a["name"]).strip().casefold(), f"steam {game[1]}" if game else a["target"].casefold()}
            if not keys & seen:
                found.append(a)
            seen |= keys
    if errors and not found:
        raise errors[0]
    return sorted(found, key=lambda a: a["name"].casefold())


def _open(path: str) -> Image.Image:
    """A picture file at its largest size, without the empty border."""
    with Image.open(path) as im:
        im = im.convert("RGBA")
    box = im.getchannel("A").getbbox()
    if not box:
        raise ValueError("This picture is empty.")
    return im.crop(box)


def picture(source: str) -> tuple[Image.Image, bool]:
    """The picture for a target or icon file, and whether it should fill the button."""
    game = STEAM_URL.match(source)
    if game:
        return steam_picture(game[1])
    if "://" in source:  # started through its launcher: a shortcut may know the icon
        source = next((s["icon"] for s in shortcuts() if s["target"] == source and s.get("icon")), "")
        if not source:
            raise ValueError("Windows has no icon for this.")
    if source.lower().endswith(".ico"):
        try:
            return _open(source), False
        except OSError:
            pass
    return shell.icon_image(source), False
