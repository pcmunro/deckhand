"""Where the marks on the knobs point.  Run from the manager folder:  python -m unittest discover tests"""
import json, os, sys, tempfile, unittest
from unittest import mock

os.environ.setdefault("DECKHAND_HOME", tempfile.mkdtemp(prefix="deckhand-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import dials, server


class Marks(unittest.TestCase):
    def setUp(self):
        dials.Dials.file().unlink(missing_ok=True)
        self.now = 1000.0
        clock = mock.patch.object(dials.time, "monotonic", lambda: self.now); clock.start(); self.addCleanup(clock.stop)

    def test_the_mark_follows_the_knob_and_wraps(self):
        app = server.App()
        page = app.store.data["pages"][0]["id"]
        turn = lambda i, kind, n=1: app.on_device({"evt": "knob", "knob": i, "kind": kind, "n": n, "page": page, "done": True})
        turn(0, "right", 3); turn(0, "left"); turn(1, "left", 2); turn(2, "right", 25); turn(3, "press"); turn(3, "hold")
        self.assertEqual(app.dials.at, [2, 22, 1, 0])

    def test_the_place_is_kept_for_the_next_run_once_the_knob_rests(self):
        d = dials.Dials()
        d.turn(1, 5); d.save()
        self.assertFalse(d.file().exists())
        self.now += dials.SETTLE; d.save()
        self.assertEqual(dials.Dials().at, [0, 5, 0, 0])

    def test_set_zero_for_one_or_all(self):
        d = dials.Dials()
        for i in range(4): d.turn(i, i + 1)
        d.zero(2)
        self.assertEqual(d.at, [1, 2, 0, 4])
        d.zero(); d.save()
        self.assertEqual(dials.Dials().at, [0, 0, 0, 0])

    def test_a_damaged_file_starts_at_zero(self):
        for text in ("", "[1, 2]", "{}", '["a", 0, 0, 0]', "null"):
            dials.Dials.file().write_text(text, "utf-8")
            self.assertEqual(dials.Dials().at, [0, 0, 0, 0], text)


if __name__ == "__main__":
    unittest.main()
