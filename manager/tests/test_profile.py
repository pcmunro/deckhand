"""Run from the manager folder:  python -m unittest discover tests"""
import os, struct, sys, tempfile, unittest, zlib, json

os.environ.setdefault("DECKHAND_HOME", tempfile.mkdtemp(prefix="deckhand-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import keys, profile, render


class Keys(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(keys.parse("Ctrl+Shift+M"), (["ctrl", "shift"], ["m"]))
        self.assertEqual(keys.parse("win"), (["win"], []))
        for bad in ("", "ctrl+", "ctrl+nope", "a+b+c+d+e+f+g"):
            with self.assertRaises(ValueError):
                keys.parse(bad)


class Compile(unittest.TestCase):
    ids = ["a", "b"]

    def steps(self, *s, us=True):
        return profile.compile_steps(list(s), self.ids, us)

    def test_board_steps(self):
        self.assertEqual(self.steps({"type": "hotkey", "keys": "ctrl+s"}), [{"t": "key", "m": 1, "k": [0x16]}])
        self.assertEqual(self.steps({"type": "page", "page": "b"}), [{"t": "page", "p": 1}])
        self.assertEqual(self.steps({"type": "page", "page": "gone"}), [])

    def test_mixed_steps_go_to_the_pc_but_pages_stay(self):
        got = self.steps({"type": "hotkey", "keys": "a"}, {"type": "open", "target": "x"}, {"type": "page", "page": "next"})
        self.assertEqual(got, [{"t": "host"}, {"t": "page", "n": 1}])

    def test_text(self):
        self.assertEqual(self.steps({"type": "text", "text": "hi"})[0]["t"], "text")
        self.assertEqual(self.steps({"type": "text", "text": "hi"}, us=False), [{"t": "host"}])
        self.assertEqual(self.steps({"type": "text", "text": "né"}), [{"t": "host"}])

    def test_layout_file(self):
        p = profile.clean(profile.default())
        blob = profile.compile_layout(p)
        self.assertEqual(blob, profile.compile_layout(p))
        n = struct.unpack("<I", blob[4:8])[0]
        head, data = json.loads(blob[8 : 8 + n]), blob[8 + n :]
        for pg in head["pages"]:
            for t in pg["tiles"]:
                self.assertEqual(len(zlib.decompress(data[t["off"] : t["off"] + t["len"]])), t["w"] * t["h"] * 2)

    def test_knobs(self):
        p = profile.default()
        p["pages"][1]["knobs"] = {"0": {"label": "Undo", "left": [{"type": "hotkey", "keys": "ctrl+z"}], "right": [{"type": "open", "target": "x"}]}}
        p = profile.clean(p)
        blob = profile.compile_layout(p)
        head = json.loads(blob[8 : 8 + struct.unpack("<I", blob[4:8])[0]])
        self.assertEqual(head["knobs"][0], {"left": [{"t": "media", "c": 0xEA}], "right": [{"t": "media", "c": 0xE9}], "press": [{"t": "media", "c": 0xE2}]})
        self.assertEqual(head["knobs"][3]["press"], [{"t": "page", "p": 0}])
        self.assertEqual(head["pages"][0]["knobs"], {})
        self.assertEqual(head["pages"][1]["knobs"], {"0": {"left": [{"t": "key", "m": 1, "k": [0x1D]}], "right": [{"t": "host"}]}})

    def test_knob_names_are_on_the_screen(self):
        def names(p):
            blob = profile.compile_layout(profile.clean(p)); n = struct.unpack("<I", blob[4:8])[0]
            return [{t["slot"]: t for t in pg["tiles"] if t["slot"] >= profile.NAME_SLOT} for pg in json.loads(blob[8 : 8 + n])["pages"]]
        p = profile.default()
        p["pages"][1]["knobs"] = {"0": {"label": "Undo"}, "2": {"label": " "}}
        one, two = names(p)
        self.assertEqual(sorted(one), [90, 91, 92, 93])
        self.assertEqual(sorted(two), [90, 91, 93])  # one without a name has no plate
        self.assertEqual([one[s]["x"] + one[s]["w"] // 2 for s in sorted(one)], [160, 320, 480, 640])  # right above the knobs
        self.assertNotEqual(one[90]["off"], two[90]["off"])
        self.assertEqual(one[91]["off"], two[91]["off"])  # the same picture is stored once
        self.assertFalse(any(k in one[90] for k in ("tap", "hold")))
        p["settings"]["knobNames"] = False
        self.assertEqual(names(p), [{}, {}])

    def test_grids_fit(self):
        for g in profile.GRIDS:
            for x, y, w, h in render.grid_rects(*g):
                self.assertTrue(x >= 0 and y >= 0 and x + w <= 800 and y + h <= 464 and w > 60 and h > 60)
            for x, y, w, h in render.grid_rects(*g, True):
                self.assertTrue(y + h < render.name_rects(4)[0][1] and w > 60 and h > 60)
        self.assertTrue(all(x >= 0 and x + w <= 800 and y + h <= 464 for x, y, w, h in render.name_rects(4)))


class Clean(unittest.TestCase):
    def test_rejects_junk(self):
        for bad in ([], {}, {"pages": []}, {"pages": "x"}):
            with self.assertRaises(ValueError):
                profile.clean(bad)

    def test_repairs(self):
        p = profile.clean({"grid": {"cols": 99}, "pages": [{"id": "../x", "buttons": {"0": {"bg": "red", "tap": [{"type": "evil"}]}, "zz": {}}}, {"id": "ok"}, {"id": "ok"}]})
        self.assertEqual(p["grid"], {"cols": 5, "rows": 3})
        self.assertEqual(len({x["id"] for x in p["pages"]}), 3)
        self.assertEqual(p["knobs"][0]["label"], "Volume")  # profiles from before knobs get the starter set
        self.assertEqual(p["knobs"][3]["press"][0]["page"], p["pages"][0]["id"])
        self.assertEqual(p["pages"][0]["buttons"], {"0": {"label": "", "bg": "#33415c", "fg": "#ffffff", "tap": []}})

    def test_repairs_knobs(self):
        p = profile.clean({"pages": [{"id": "a", "knobs": {"1": {"press": [{"type": "evil"}, {"type": "wait", "ms": 5}]}, "9": {}, "x": {}}}], "knobs": [{"label": "A"}, "junk"]})
        self.assertEqual([k["label"] for k in p["knobs"]], ["A", "", "", ""])
        self.assertEqual(p["pages"][0]["knobs"], {"1": {"label": "", "left": [], "right": [], "press": [{"type": "wait", "ms": 5}], "hold": []}})
        self.assertEqual(profile.clean(p), p)


if __name__ == "__main__":
    unittest.main()
