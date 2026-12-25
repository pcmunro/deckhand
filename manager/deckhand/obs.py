"""OBS Studio, through the WebSocket server that is built into OBS 28 and newer."""
from __future__ import annotations

import base64
import hashlib
import json
import queue
import threading
import time

from websockets.exceptions import ConnectionClosed, InvalidHandshake
from websockets.sync.client import connect

from . import vault

EVENTS = 1 | 4 | 8 | 64  # general, scenes, inputs (mute), outputs (stream, recording, virtual camera)
TOGGLES = {"stream": ("ToggleStream", "streaming"), "record": ("ToggleRecord", "recording"), "cam": ("ToggleVirtualCam", "camera"), "replay": ("SaveReplayBuffer", None)}


class Obs:
    def __init__(self, changed=lambda: None):
        self.changed = changed
        self.settings = {"on": False, "host": "127.0.0.1", "port": 4455, "password": ""}
        self.connected, self.error = False, ""
        self.scenes: list[str] = []
        self.inputs: list[str] = []
        self.state: dict = {}
        self._ws = None
        self._ids = 0
        self._waiting: dict[str, queue.Queue] = {}
        self._wake, self._lock = threading.Event(), threading.Lock()

    def start(self):
        self.settings.update(vault.load("obs"))
        threading.Thread(target=self._run, name="obs", daemon=True).start()

    def configure(self, on: bool, host: str, port: int, password: str | None):
        """`password` None keeps the saved one."""
        s = {"on": bool(on), "host": str(host or "127.0.0.1").strip(), "port": int(port or 4455), "password": self.settings["password"] if password is None else password}
        vault.save("obs", s)
        self.settings, self.error = s, ""
        self._wake.set()
        if self._ws:
            self._ws.close()

    def public(self) -> dict:
        s = self.settings
        return {"on": s["on"], "host": s["host"], "port": s["port"], "hasPassword": bool(s["password"]), "connected": self.connected,
                "error": self.error, "scenes": self.scenes, "inputs": self.inputs}

    # -- the connection -------------------------------------------------------
    def _run(self):
        while True:
            self._wake.clear()
            if self.settings["on"]:
                try:
                    self._session(dict(self.settings))
                except PermissionError as e:
                    self.error = str(e)
                except (OSError, InvalidHandshake, TimeoutError, ConnectionClosed, ValueError, KeyError):
                    self.error = "OBS isn't running, or its WebSocket server is off."
                finally:
                    self.connected, self._ws, self.state = False, None, {}
                    for q in list(self._waiting.values()):
                        q.put(None)
                    self.changed()
            self._wake.wait(4 if self.settings["on"] else None)

    def _session(self, s: dict):
        with connect(f"ws://{s['host']}:{s['port']}", subprotocols=["obswebsocket.json"], open_timeout=3, close_timeout=1, max_size=16 * 1024 * 1024, proxy=None) as ws:
            hello = json.loads(ws.recv(timeout=5))["d"]
            me = {"rpcVersion": 1, "eventSubscriptions": EVENTS}
            if "authentication" in hello:
                if not s["password"]:
                    raise PermissionError("OBS asks for a password. In OBS: Tools > WebSocket Server Settings > Show Connect Info.")
                a = hello["authentication"]
                digest = lambda text: base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
                me["authentication"] = digest(digest(s["password"] + a["salt"]) + a["challenge"])
            ws.send(json.dumps({"op": 1, "d": me}))
            try:
                ok = json.loads(ws.recv(timeout=5))
            except ConnectionClosed as e:
                raise PermissionError("OBS refused the password." if e.rcvd and e.rcvd.code == 4009 else "OBS closed the connection.") from None
            if ok["op"] != 2:
                raise ValueError("unexpected answer")
            self._ws = ws
            threading.Thread(target=self._first_look, daemon=True).start()
            for text in ws:
                m = json.loads(text)
                if m["op"] == 7:
                    q = self._waiting.get(m["d"]["requestId"])
                    if q:
                        q.put(m["d"])
                elif m["op"] == 5:
                    self._event(m["d"]["eventType"], m["d"].get("eventData") or {})

    def _first_look(self):
        try:
            self._read_scenes()
            self._read_inputs()
            get = lambda kind: self.ask(kind).get("outputActive", False)
            state = {"streaming": get("GetStreamStatus"), "recording": get("GetRecordStatus")}
            try:
                state["camera"] = get("GetVirtualCamStatus")
            except ValueError:
                pass  # not installed with every OBS
            self.state.update(state)
            self.error, self.connected = "", True
        except ValueError as e:
            self.error = str(e)
        self.changed()

    def _read_scenes(self):
        d = self.ask("GetSceneList")
        self.scenes = [x["sceneName"] for x in reversed(d["scenes"])]  # OBS sends them bottom to top
        self.state["scene"] = d.get("currentProgramSceneName")

    def _read_inputs(self):
        self.inputs, muted = [], {}
        for x in self.ask("GetInputList")["inputs"]:
            try:
                muted[x["inputName"]] = self.ask("GetInputMute", inputName=x["inputName"])["inputMuted"]
                self.inputs.append(x["inputName"])
            except ValueError:
                pass  # a picture has no sound to mute
        self.state["muted"] = muted

    def _event(self, kind: str, d: dict):
        s = self.state
        if kind == "CurrentProgramSceneChanged":
            s["scene"] = d["sceneName"]
        elif kind == "InputMuteStateChanged":
            s.setdefault("muted", {})[d["inputName"]] = d["inputMuted"]
        elif kind in ("StreamStateChanged", "RecordStateChanged", "VirtualcamStateChanged"):
            s[{"S": "streaming", "R": "recording", "V": "camera"}[kind[0]]] = d["outputActive"]
        elif kind in ("SceneListChanged", "SceneNameChanged", "InputCreated", "InputRemoved", "InputNameChanged", "CurrentSceneCollectionChanged"):
            threading.Thread(target=self._again, args=(self._read_scenes if "Scene" in kind else self._read_inputs,), daemon=True).start()
            return
        else:
            return
        self.changed()

    def _again(self, read):
        try:
            read()
            self.changed()
        except ValueError:
            pass

    def ask(self, kind: str, **data) -> dict:
        ws = self._ws
        if ws is None:
            raise ValueError("OBS isn't connected. " + (self.error or "Set it up under Settings > OBS."))
        with self._lock:
            self._ids += 1
            rid = str(self._ids)
        q = self._waiting[rid] = queue.Queue()
        try:
            ws.send(json.dumps({"op": 6, "d": {"requestType": kind, "requestId": rid, "requestData": data}}))
            r = q.get(timeout=5)
        except (queue.Empty, ConnectionClosed, OSError):
            r = None
        finally:
            self._waiting.pop(rid, None)
        if r is None:
            raise ValueError("OBS didn't answer.")
        if not r["requestStatus"]["result"]:
            raise ValueError("OBS said no: " + (r["requestStatus"].get("comment") or f"code {r['requestStatus'].get('code')}"))
        return r.get("responseData") or {}

    # -- what buttons use --------------------------------------------------------
    def do(self, what: str, name: str = "") -> None:
        if what == "scene":
            self.ask("SetCurrentProgramScene", sceneName=name)
        elif what == "mute":
            self.ask("ToggleInputMute", inputName=name)
        else:
            self.ask(TOGGLES[what][0])

    def is_on(self, what: str, name: str = "") -> bool | None:
        if not self.connected:
            return None
        if what == "scene":
            return self.state.get("scene") == name
        if what == "mute":
            return self.state.get("muted", {}).get(name)
        return self.state.get(TOGGLES[what][1])


client = Obs()
