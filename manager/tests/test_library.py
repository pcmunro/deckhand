"""Run from the manager folder:  python -m unittest discover tests"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from PIL import Image

os.environ.setdefault("DECKHAND_HOME", tempfile.mkdtemp(prefix="deckhand-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import library


def put(path: Path, data="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, Image.Image):
        data.save(path)
    else:
        path.write_text(data, "utf-8")
    return path


class Library(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def patch(self, **kw):
        for k, v in kw.items():
            p = mock.patch.object(library, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_steam_games_on_two_drives(self):
        a, b = self.dir / "Steam", self.dir / "Games"
        esc = str(b).replace("\\", "\\\\")
        put(a / "steamapps/libraryfolders.vdf", f'"libraryfolders" {{ "0" {{ "path" "{str(a)}" }} "1" {{ "path" "{esc}" }} }}')
        put(a / "steamapps/appmanifest_10.acf", '"AppState" { "appid" "10" "name" "First® Game" }')
        put(a / "steamapps/appmanifest_228980.acf", '"AppState" { "appid" "228980" "name" "Steamworks Common Redistributables" }')
        put(b / "steamapps/appmanifest_20.acf", '"AppState" { "appid" "20" "name" "Second" }')
        put(b / "steamapps/appmanifest_30.acf", "damaged")
        self.assertEqual({(g["name"], g["target"]) for g in library.steam_games(a)},
                         {("First® Game", "steam://rungameid/10"), ("Second", "steam://rungameid/20")})

    def test_steam_picture_is_never_a_blurred_icon_when_there_is_a_cover(self):
        big, small = (put(self.dir / f"{n}.ico", Image.new("RGBA", (n, n), "red")) for n in (128, 32))
        put(self.dir / "appcache/librarycache/2/abc/library_capsule.jpg", Image.new("RGB", (300, 450)))
        put(self.dir / "appcache/librarycache/4_library_600x900.jpg", Image.new("RGB", (600, 900)))
        icons = {"1": big, "2": small, "3": small}
        self.patch(_values=lambda p: {"displayicon": str(icons.get(p.rsplit(" ", 1)[1], ""))}, shortcuts=lambda: [])
        got = {i: library.steam_picture(i, self.dir) for i in "1234"}
        self.assertEqual({i: (im.size, cover) for i, (im, cover) in got.items()},
                         {"1": ((128, 128), False), "2": ((300, 300), True), "3": ((32, 32), False), "4": ((600, 600), True)})
        with self.assertRaises(ValueError):
            library.steam_picture("5", self.dir)

    def test_epic(self):
        exe = put(self.dir / "Game/Bin/game.exe")
        base = {"DisplayName": "Epic One", "InstallLocation": str(self.dir / "Game"), "LaunchExecutable": "Bin/game.exe",
                "CatalogNamespace": "ns", "CatalogItemId": "item", "AppName": "App", "MainGameAppName": "App"}
        put(self.dir / "1.item", json.dumps(base))
        put(self.dir / "2.item", json.dumps({**base, "DisplayName": "Add-on", "AppName": "Extra"}))
        put(self.dir / "3.item", "{damaged")
        got, = library.epic_games(self.dir)
        self.assertEqual(got["target"], "com.epicgames.launcher://apps/ns%3Aitem%3AApp?action=launch&silent=true")
        self.assertEqual((got["name"], os.path.normpath(got["icon"])), ("Epic One", str(exe)))

    def test_gog_and_ubisoft(self):
        exe = str(put(self.dir / "g.exe"))
        keys = {r"Software\GOG.com\Games\1": {"gamename": "Gog One", "exe": exe}, r"Software\GOG.com\Games\2": {"gamename": "Add-on", "exe": exe, "dependson": "1"},
                rf"{library.UNINSTALL}\Uplay Install 7": {"displayname": "Ubi One", "displayicon": exe + ",0"}}
        self.patch(_values=lambda p: keys.get(p, {}), _children=lambda p: ["1", "2"] if "GOG" in p else ["7", "8"])
        self.assertEqual(library.gog_games(), [{"name": "Gog One", "target": exe}])
        self.assertEqual(library.ubisoft_games(), [{"name": "Ubi One", "target": "uplay://launch/7/0", "icon": exe}])

    def test_url_shortcuts(self):
        ico = put(self.dir / "a.ico", Image.new("RGBA", (64, 64), "red"))
        game = put(self.dir / "Some Game.url", f"[InternetShortcut]\nURL=origin2://game/launch?id=1\nIconFile={ico}\n")
        web = put(self.dir / "Site.url", "[InternetShortcut]\nURL=https://example.com\n")
        self.assertEqual(library.read_url(game), {"name": "Some Game", "target": "origin2://game/launch?id=1", "icon": str(ico)})
        self.assertIsNone(library.read_url(web))

    def test_one_list_without_repeats_even_if_a_launcher_fails(self):
        def broken():
            raise OSError("damaged")
        self.patch(steam_games=lambda: [{"name": "Game™", "target": "steam://rungameid/1"}], epic_games=broken, gog_games=lambda: [], ubisoft_games=lambda: [])
        self.patch(shortcuts=lambda: [{"name": "Renamed", "target": "steam://rungameid/1"}, {"name": "Tool", "target": "C:\\Tool.lnk"}])
        apps = [{"name": "Game", "target": "shell:AppsFolder\\steam://rungameid/1"}, {"name": "Tool", "target": "shell:AppsFolder\\tool"}]
        with mock.patch.object(library.shell, "installed_apps", lambda: apps), mock.patch.object(library.traceback, "print_exc"):
            self.assertEqual(library.programs(), [{"name": "Game™", "target": "steam://rungameid/1"}, {"name": "Tool", "target": "shell:AppsFolder\\tool"}])


if __name__ == "__main__":
    unittest.main()
