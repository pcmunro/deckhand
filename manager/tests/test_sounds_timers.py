"""Sound clips and timers. Every sound here is silent.  Run from the manager folder:  python -m unittest discover tests"""
import io, os, struct, sys, tempfile, time, unittest, wave, zipfile
from unittest import mock

os.environ.setdefault("DECKHAND_HOME", tempfile.mkdtemp(prefix="deckhand-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from deckhand import actions, live, profile, server, sounds


def silence(secs, rate=8000):
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(secs * rate))
    return f.getvalue()


def until(f, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.01)
    return False


class SoundClips(unittest.TestCase):
    def setUp(self):
        self.s = sounds.Sounds()
        self.addCleanup(self.s.stop)

    def test_only_real_sounds_are_kept(self):
        a = self.s.add("Größe #1 (final).WAV", silence(.3))
        self.assertEqual(a["name"], "Größe #1 (final)")
        self.assertTrue(sounds.FILE.fullmatch(a["file"]) and (profile.HOME / "sounds" / a["file"]).is_file())
        for name, data, why in (("x.mp3", os.urandom(4000), "can't play"), ("x.exe", silence(.1), "Choose a sound"), ("x.wav", bytes(sounds.LIMIT + 1), "too large")):
            with self.assertRaisesRegex(ValueError, why):
                self.s.add(name, data)

    def test_ends_by_itself_and_tells(self):
        f, told = self.s.add("a.wav", silence(.3))["file"], []
        self.s.changed = lambda: told.append(self.s.playing({f}))
        self.s.play(f)
        self.assertTrue(self.s.playing({f}))
        self.assertTrue(until(lambda: told and not told[-1]), told)
        self.assertEqual(self.s.clips, [])

    def test_pressing_again(self):
        f, g = self.s.add("b.wav", silence(3))["file"], self.s.add("c.wav", silence(4))["file"]
        count = lambda: (self.s.playing({f}), len(self.s.clips))
        self.s.play(f); first = self.s.clips[0]
        self.s.play(f, again="restart"); self.assertEqual(count(), (True, 1)); self.assertIsNot(self.s.clips[0], first)
        self.s.play(f, again="over"); self.assertEqual(count(), (True, 2))
        self.s.play(g); self.assertEqual(count(), (True, 3))
        self.s.play(f, again="stop"); self.assertEqual(count(), (False, 1))
        self.s.stop(); self.assertEqual(count(), (False, 0))
        self.s.play(f, loop=True); self.s.play(f, loop=True); self.assertEqual(count(), (False, 0))

    def test_missing_files(self):
        for f, why in (("", "Choose a sound"), ("..\\..\\x.wav", "Choose a sound"), ("0" * 16 + ".wav", "gone")):
            with self.assertRaisesRegex(ValueError, why):
                self.s.play(f)

    def test_a_backup_brings_its_sounds_and_every_picture(self):
        app = server.App()
        a, b = self.s.add("d.wav", silence(.2))["file"], self.s.add("e.wav", silence(.25))["file"]
        pic = app.add_icon(server.Image.new("RGB", (8, 8), "#123456"))
        p = profile.default()
        p["pages"][0]["buttons"] = {"0": {"tap": [{"type": "sound", "file": a}], "state": {"kind": "clip"}, "on": {"icon": {"kind": "image", "file": pic}}},
                                    "1": {"tap": [], "live": {"kind": "timer", "secs": 5, "alarm": b}}}
        app.store.save(p)
        pack = app.export()
        for f in (f"sounds/{a}", f"sounds/{b}", f"icons/{pic}"):
            (profile.HOME / f).unlink()
        app.import_(pack)
        self.assertTrue(all((profile.HOME / f).is_file() for f in (f"sounds/{a}", f"sounds/{b}", f"icons/{pic}")))
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("profile.json", zipfile.ZipFile(io.BytesIO(pack)).read("profile.json")); z.writestr("sounds/../evil.wav", b"x"); z.writestr("sounds/run.exe", b"x")
        app.import_(bad.getvalue())
        self.assertFalse((profile.HOME / "evil.wav").exists() or (profile.HOME / "sounds" / "run.exe").exists())


class Timers(unittest.TestCase):
    def setUp(self):
        self.app = server.App()
        p = profile.default()
        self.page = p["pages"][0]["id"]
        t = lambda **k: {"label": "", "tap": [{"type": "timer", "do": "toggle"}], "state": {"kind": "timer"}, "on": {"bg": "#00ff00"}, "live": k}
        p["pages"][0]["buttons"] = {"0": t(kind="timer", secs=90, alarm="none"), "1": t(kind="stopwatch"), "2": {"label": "plain", "tap": []}}
        self.app.store.data = profile.clean(p)
        self.lv, self.now = self.app.live, 1000.0
        clock = mock.patch.object(live.time, "monotonic", lambda: self.now); clock.start(); self.addCleanup(clock.stop)

    def look(self, slot):
        at = (self.page, slot)
        return self.lv.look(self.app.store.find(*at), at)

    def shows(self, slot):
        k = self.look(slot)
        return k["value"], k["label"], k["bg"]

    def test_counting_down_pausing_and_ringing(self):
        at, own = (self.page, 0), "#33415c"
        self.assertEqual(self.shows(0), ("1:30", "Timer", own))
        self.lv.clock(at, "toggle"); self.assertEqual(self.shows(0), ("1:30", "Timer", "#00ff00"))
        self.now += .4; self.assertAlmostEqual(self.lv.tick(), .505, 3)
        self.now += .3; self.assertAlmostEqual(self.lv.tick(), .305, 3)  # wakes just as the next second starts
        self.now += .305; self.assertEqual(self.shows(0)[0], "1:29")
        self.lv.clock(at, "toggle"); self.now += 500
        self.assertEqual(self.shows(0), ("1:29", "Paused", own))
        self.lv.clock(at, "toggle"); self.now += 88.9; self.lv.tick(); self.assertEqual(self.shows(0)[0], "0:01")
        self.now += .2; self.lv.tick()
        self.assertTrue(until(lambda: any("time is up" in r["text"] for r in self.app.log)))
        self.assertEqual(self.shows(0), ("0:00", "Time's up", "#c8502b"))
        self.now += .5; self.assertEqual(self.shows(0)[2], own)  # blinks
        self.now += 100; self.lv.tick(); self.assertEqual(self.shows(0)[2], "#c8502b")
        self.lv.clock(at, "toggle"); self.assertEqual(self.shows(0), ("1:30", "Timer", own))

    def test_stopwatch(self):
        at = (self.page, 1)
        self.lv.clock(at, "toggle"); self.now += 59.99; self.assertEqual(self.shows(1)[0], "0:59")
        self.now += 3601; self.assertEqual(self.shows(1)[0], "1:01:00")
        self.lv.clock(at, "reset"); self.assertEqual(self.shows(1)[:2], ("0:00", "Stopwatch"))

    def test_a_timer_rings_on_another_page_and_without_a_board(self):
        self.lv.clock((self.page, 0), "toggle"); self.now += 91
        self.lv.step(); self.lv.tick()
        self.assertTrue(until(lambda: any("time is up" in r["text"] for r in self.app.log)))

    def test_removed_or_changed_buttons_forget_their_timer(self):
        self.lv.clock((self.page, 0), "toggle")
        del self.app.store.data["pages"][0]["buttons"]["0"]
        self.lv.tick(); self.assertEqual(self.lv.clocks, {})
        with self.assertRaisesRegex(ValueError, "doesn't show a timer"):
            self.lv.clock((self.page, 2), "toggle")
        with self.assertRaisesRegex(ValueError, "needs a button"):
            actions.run([{"type": "timer", "do": "toggle"}])

    def test_the_alarm_stops_when_pressed_or_after_a_while(self):
        b = self.app.store.find(self.page, 0); b["live"]["alarm"] = "alarm"
        with mock.patch.object(sounds.board, "alarm") as rings, mock.patch.object(sounds.board, "stop") as stops:
            self.lv.clock((self.page, 0), "toggle"); self.now += 91; self.lv.tick()
            self.assertTrue(until(lambda: rings.called)); stops.assert_not_called()
            self.now += 31; self.lv.tick(); stops.assert_called()
            stops.reset_mock(); self.lv.clock((self.page, 0), "reset"); stops.assert_called_once()

    def test_sounds_and_timers_do_not_wait_for_other_buttons(self):
        snd, hot = {"type": "sound", "do": "stop"}, {"type": "wait", "ms": 1}
        self.assertIs(self.app.queue_for([snd, {"type": "timer"}]), self.app.instant)
        self.assertIs(self.app.queue_for([snd, hot]), self.app.jobs)
        self.assertIs(self.app.queue_for([]), self.app.jobs)

    def test_settings_are_checked(self):
        lv = lambda **k: profile._live({"kind": "timer", **k})
        self.assertEqual([lv(secs=0)["secs"], lv(secs=10 ** 9)["secs"], lv(secs=-5)["secs"], lv(alarm="../x")["alarm"], lv(alarm="none")["alarm"]], [300, 359_999, 1, "alarm", "none"])
        s = profile._steps([{"type": "sound", "file": "../../x.wav", "volume": 900, "again": "zzz"}])[0]
        self.assertEqual((s["file"], s["volume"], s["again"], s["loop"]), ("", 100, "restart", False))
        self.assertEqual(profile.compile_steps([s], [], True), [{"t": "host"}])


if __name__ == "__main__":
    unittest.main()
