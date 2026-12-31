"""Macros, on/off buttons, live info and OBS.  Run from the manager folder:  python -m unittest discover tests"""
import base64, hashlib, json, os, sys, tempfile, threading, time, unittest, zlib
from unittest import mock

os.environ.setdefault("DECKHAND_HOME", tempfile.mkdtemp(prefix="deckhand-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from websockets.sync.server import serve

from deckhand import actions, keys, live, obs, profile, recorder, render, vault

A, B, CTRL, ALT, S, ENTER = 0x41, 0x42, 0xA2, 0xA4, 0x53, 0x0D


def until(f, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.01)
    return False


class Macros(unittest.TestCase):
    macro = {"type": "macro", "events": [[0, "ctrl", 1], [40, "c", 1], [30, "c", 0], [20, "ctrl", 0], [500, "a", 1], [100, "a", 0]], "timing": True, "times": 1}

    def record(self, *rows):
        r = recorder.Recorder()
        for vk, down, at, *extended in rows:
            r.take(vk, bool(extended), down, at)
        return r

    def test_recording_ignores_the_keyboard_repeating_itself(self):
        r = self.record((A, True, 1000), (A, True, 1500), (A, True, 1530), (A, False, 1600), (B, True, 1650), (B, False, 1700))
        self.assertEqual(r.result(), [[0, "a", 1], [600, "a", 0], [50, "b", 1], [50, "b", 0]])

    def test_a_key_still_down_at_the_end_is_let_go(self):
        self.assertEqual(self.record((CTRL, True, 0), (A, True, 5)).result(), [[0, "ctrl", 1], [5, "a", 1], [0, "a", 0], [0, "ctrl", 0]])

    def test_the_stop_shortcut_is_left_out(self):
        r = self.record((A, True, 0), (A, False, 50), (CTRL, True, 900), (ALT, True, 950))
        self.assertTrue(r.take(S, False, True, 1000))
        self.assertEqual(r.result(), [[0, "a", 1], [50, "a", 0]])
        self.assertFalse(self.record((CTRL, True, 0)).take(S, False, True, 10))  # Ctrl+S is an ordinary shortcut

    def test_both_enter_keys(self):
        self.assertEqual([e[1] for e in self.record((ENTER, True, 0), (ENTER, True, 1, True)).events], ["enter", "numenter"])

    def test_board_gets_every_key_change(self):
        got = profile.compile_steps([profile._macro(self.macro)], [], True)
        c, a = keys.KEYS["c"][0], keys.KEYS["a"][0]
        self.assertEqual([(s["w"], s["m"], s["k"]) for s in got], [(0, 1, []), (40, 1, [c]), (30, 1, []), (20, 0, []), (500, 0, [a]), (100, 0, [])])

    def test_repeats_and_fast_play(self):
        rows = profile.macro_times({**self.macro, "times": 2, "timing": False})
        self.assertEqual([r[0] for r in rows], [0, 20, 20, 20, 20, 20, 60, 20, 20, 20, 20, 20])
        self.assertEqual(profile.compile_steps([{**self.macro, "times": 90}], [], True), [{"t": "host"}])  # too long for the board

    def test_damaged_macros_are_cleaned(self):
        m = profile._macro({"events": [[5, "a", 1], [5, "nope", 1], "x", [None, "a", 0], [-9, "a", 0], [10 ** 9, "b", 1]], "times": 10 ** 6})
        self.assertEqual((m["events"], m["times"]), ([[5, "a", 1], [0, "a", 0], [30000, "b", 1]], 100))

    def test_playing_can_be_stopped_and_never_leaves_a_key_down(self):
        sent, stop = [], threading.Event()
        with mock.patch.object(actions, "_send", lambda items: sent.extend((vk, bool(f & 2)) for vk, _, f in items)):
            threading.Timer(0.15, stop.set).start()
            t = time.time()
            actions.play_macro([[0, "shift", 1], [10, "a", 1], [9000, "a", 0], [0, "shift", 0]], stop)
        self.assertLess(time.time() - t, 1)
        self.assertEqual(sent, [(0x10, False), (A, False), (A, True), (0x10, True)])

    def test_playing_keeps_time(self):
        at = []
        with mock.patch.object(actions, "_send", lambda items: at.append(time.perf_counter())):
            actions.play_macro([[0, "a", 1]] + [[20, "a", i % 2] for i in range(30)], threading.Event())
        self.assertAlmostEqual(at[30] - at[0], 0.6, delta=0.05)


def button(**kw):
    p = profile.default()
    p["pages"][0]["buttons"] = {"0": {"label": "x", "bg": "#111111", "fg": "#ffffff", "tap": [], **kw}}
    return profile.clean(p)["pages"][0]["buttons"]["0"]


class FakeBoard:
    def __init__(self, page):
        self.connected, self.busy, self.looks, self.info = True, False, (0, 0.0), {"page": page}
        self.got, self.free = {}, True

    def send_look(self, page, slot, packed):
        if not self.free:
            return False
        self.got[(page, slot)] = packed
        return True


class FakeApp:
    def __init__(self, data):
        self.store = mock.Mock(data=data)
        self.dev, self.sync_state, self.listeners, self.emit = FakeBoard(data["pages"][0]["id"]), "done", set(), lambda *a, **k: None


class LiveButtons(unittest.TestCase):
    def make(self, *pages):
        p = profile.default()
        for pg, buttons in zip(p["pages"], pages):
            pg["buttons"] = {str(i): b for i, b in enumerate(buttons)}
        app = FakeApp(profile.clean(p))
        lv = live.Live(app)
        self.know = {}
        lv.senses.ask = lambda *what: self.know.get(what)
        return lv, app.dev, [pg["id"] for pg in p["pages"]]

    def test_settings_survive_and_nonsense_does_not(self):
        b = button(state={"kind": "obs", "what": "scene", "name": "Game"}, on={"label": "On", "bg": "RED", "tap": [{"type": "wait", "ms": 1}]}, live={"kind": "volume", "app": "discord"})
        self.assertEqual((b["state"], b["on"], b["live"]), ({"kind": "obs", "what": "scene", "name": "Game"}, {"label": "On", "tap": [{"type": "wait", "ms": 1}]}, {"kind": "volume", "app": "discord"}))
        b = button(state={"kind": "magic"}, on={"label": "On"}, live={"kind": "horoscope"})
        self.assertFalse({"state", "on", "live"} & set(b))

    def test_steps_for_on_are_left_to_the_app(self):
        tap = [{"type": "hotkey", "keys": "a"}]
        self.assertEqual(profile.compile_button(button(tap=tap, state={"kind": "press"}, on={}), [], True)["tap"][0]["t"], "key")
        self.assertEqual(profile.compile_button(button(tap=tap, state={"kind": "press"}, on={"tap": tap}), [], True)["tap"], [{"t": "host"}])

    def test_only_changes_are_sent(self):
        lv, dev, (one, two) = self.make([{"label": "Mic", "bg": "#111111", "tap": [], "state": {"kind": "mic"}, "on": {"label": "Muted", "bg": "#ff0000"}}, {"label": "plain", "tap": []}])
        lv.step()
        self.assertEqual(dev.got, {(one, 0): b""})  # its stored picture, in case an older look was left there
        dev.got.clear(); lv.step(); self.assertEqual(dev.got, {})
        self.know[("mic",)] = True
        lv.step()
        _, _, w, h = render.grid_rects(5, 3, True)[0]
        want = render.tile({"label": "Muted", "bg": "#ff0000", "fg": "#ffffff"}, w, h, "#0b0e14", profile.ICONS)
        self.assertEqual(zlib.decompress(dev.got[(one, 0)]), render.rgb565(want))
        self.know[("mic",)] = False
        lv.step(); self.assertEqual(dev.got, {(one, 0): b""})

    def test_info_on_other_pages_waits_but_on_off_does_not(self):
        cpu, sw = {"label": "CPU", "tap": [], "live": {"kind": "cpu"}}, {"label": "a", "tap": [], "state": {"kind": "press"}, "on": {"label": "b"}}
        lv, dev, (one, two) = self.make([cpu], [cpu, sw])
        self.know[("cpu",)] = 40
        lv.flipped[(two, 1)] = True
        lv.step(); dev.got.clear(); self.know[("cpu",)] = 41; lv.flipped[(two, 1)] = False
        lv.step(); self.assertEqual(set(dev.got), {(one, 0), (two, 1)})
        dev.got.clear(); dev.info["page"] = two
        lv.step(); self.assertIn((two, 0), dev.got)

    def test_starts_over_when_the_board_lost_its_looks(self):
        lv, dev, (one, _) = self.make([{"label": "CPU", "tap": [], "live": {"kind": "cpu"}}])
        self.know[("cpu",)] = 5
        lv.step(); dev.got.clear()
        dev.looks = (1, time.time() + 1); lv.step(); self.assertEqual(dev.got, {})
        dev.looks = (0, time.time() + 2); lv.step(); self.assertEqual(set(dev.got), {(one, 0)})
        dev.got.clear(); dev.free = False; self.know[("cpu",)] = 6; lv.step(); dev.free = True; lv.step()
        self.assertEqual(set(dev.got), {(one, 0)})  # sent later when the link was taken

    def test_values(self):
        lv, *_ = self.make([])
        look = lambda kind, **k: lv.look({"label": "", "icon": {"kind": "glyph", "code": "E720"}, "live": {"kind": kind, "app": "", **k}}, ("p", 0))
        self.know.update({("volume", ""): (30, False), ("volume", "x"): (30, True), ("gputemp",): 61, ("24h",): True,
                          ("track", ""): {"title": "Song", "artist": "Band", "playing": True, "art": "k"}})
        self.assertEqual([(look("volume")["value"], look("volume")["level"]), look("volume", app="x")["value"], look("volume", app="gone")["value"]], [("30%", 30), "Muted", "—"])
        self.assertEqual((look("gputemp")["value"], look("clock")["value"]), ("61°", time.strftime("%H:%M")))
        self.assertEqual((look("track")["label"], look("track")["icon"]["art"]), ("Song\nBand", "k"))
        self.assertEqual(look("track", app="nothing")["icon"]["kind"], "glyph")

    def test_pressing_an_on_off_button(self):
        from deckhand import server
        app = server.App()
        first, second = [{"type": "wait", "ms": 1}], [{"type": "wait", "ms": 2}]
        b, at = button(tap=first, state={"kind": "press"}, on={"tap": second}), ("p", 0)
        for want in (first, second, first):
            app.pressed(b, at, "tap", False)
            self.assertEqual(app.jobs.get_nowait()[1], want)
        app.running = at
        app.pressed(b, at, "tap", False)
        self.assertTrue(app.halt.is_set() and app.jobs.empty())  # pressed again: stops instead


class FakeObs:
    """Follows obs-websocket's protocol.md: hello, password check, requests and events."""
    password, salt, challenge = "s3cret", "c2FsdA==", "Y2hhbGxlbmdl"

    def __init__(self):
        self.muted, self.scene, self.live, self.clients, self.codes = {"Mic": False}, "Desk", False, [], []
        self.srv = serve(self.talk, "127.0.0.1", 0, subprotocols=["obswebsocket.json"])
        self.port = self.srv.socket.getsockname()[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def event(self, kind, **data):
        for c in self.clients:
            c.send(json.dumps({"op": 5, "d": {"eventType": kind, "eventIntent": 1, "eventData": data}}))

    def talk(self, ws):
        ws.send(json.dumps({"op": 0, "d": {"rpcVersion": 1, "authentication": {"challenge": self.challenge, "salt": self.salt}}}))
        sha = lambda t: base64.b64encode(hashlib.sha256(t.encode()).digest()).decode()
        if json.loads(ws.recv())["d"].get("authentication") != sha(sha(self.password + self.salt) + self.challenge):
            ws.close(4009, "Authentication failed.")
            return
        ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        self.clients.append(ws)
        for text in ws:
            d = json.loads(text)["d"]
            kind, a, ok, out = d["requestType"], d.get("requestData") or {}, True, {}
            if kind == "GetSceneList": out = {"currentProgramSceneName": self.scene, "scenes": [{"sceneName": "Game"}, {"sceneName": "Desk"}]}
            elif kind == "GetInputList": out = {"inputs": [{"inputName": "Mic"}, {"inputName": "Picture"}]}
            elif kind == "GetInputMute" and a["inputName"] in self.muted: out = {"inputMuted": self.muted[a["inputName"]]}
            elif kind in ("GetStreamStatus", "GetRecordStatus"): out = {"outputActive": self.live and "Stream" in kind}
            elif kind == "SetCurrentProgramScene": self.scene = a["sceneName"]; self.event("CurrentProgramSceneChanged", sceneName=self.scene)
            elif kind == "ToggleInputMute": self.muted[a["inputName"]] ^= True; self.event("InputMuteStateChanged", inputName=a["inputName"], inputMuted=self.muted[a["inputName"]])
            elif kind == "ToggleStream": self.live = not self.live; self.event("StreamStateChanged", outputActive=self.live, outputState="x")
            else: ok = False
            ws.send(json.dumps({"op": 7, "d": {"requestType": kind, "requestId": d["requestId"], "requestStatus": {"result": ok, "code": 100 if ok else 604, "comment": "" if ok else "Not possible."}, "responseData": out}}))


class ObsLink(unittest.TestCase):
    def test_everything_a_button_needs(self):
        fake = FakeObs()
        c = obs.Obs()
        c.start()
        c.configure(True, "127.0.0.1", fake.port, "wrong")
        self.assertTrue(until(lambda: "refused" in c.error), c.error)
        c.configure(True, "127.0.0.1", fake.port, "s3cret")
        self.assertTrue(until(lambda: c.connected), c.error)
        self.assertEqual((c.scenes, c.inputs), (["Desk", "Game"], ["Mic"]))
        self.assertEqual([c.is_on("scene", "Desk"), c.is_on("mute", "Mic"), c.is_on("stream"), c.is_on("cam")], [True, False, False, None])
        c.do("scene", "Game"); c.do("mute", "Mic"); c.do("stream")
        self.assertTrue(until(lambda: c.is_on("scene", "Game") and c.is_on("mute", "Mic") and c.is_on("stream")))
        with self.assertRaisesRegex(ValueError, "Not possible"):
            c.do("replay")
        self.assertNotIn("s3cret", json.dumps(c.public()) + vault._file().read_text())
        self.assertEqual(vault.load("obs")["password"], "s3cret")
        fake.clients[-1].close()
        self.assertTrue(until(lambda: not c.connected))
        c.poke = c._wake.set(); self.assertTrue(until(lambda: c.connected))  # comes back by itself
        c.configure(False, "", 0, None)
        self.assertTrue(until(lambda: not c.connected))
        with self.assertRaisesRegex(ValueError, "isn't connected"):
            c.do("stream")


if __name__ == "__main__":
    unittest.main()
