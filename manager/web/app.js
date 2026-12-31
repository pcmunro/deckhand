"use strict";
const TOKEN = new URLSearchParams(location.search).get("t") || "";
const $ = (id) => document.getElementById(id);
const clone = (x) => JSON.parse(JSON.stringify(x));

/** h("button.main", {onclick}, "text", child...) */
function h(tag, props, ...kids) {
  const [name, ...cls] = tag.split(".");
  const el = document.createElement(name);
  if (cls.length) el.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el[k] = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}

async function api(path, body, raw) {
  const opt = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) {
    opt.method = "POST";
    opt.body = raw ? body : JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch("/api/" + path, opt);
  } catch {
    throw new Error("Deckhand isn't running any more. Start it again.");
  }
  const type = r.headers.get("Content-Type") || "";
  if (!r.ok) throw new Error(type.includes("json") ? (await r.json()).error : "Something went wrong.");
  return type.includes("json") ? r.json() : r.blob();
}

let S, P;               // app state, profile
let page = 0, slot = null, knob = null, side = "off", iconTab = null, iconQuery = "", clip = null;  // side: which look of an on/off button is being edited
const undoStack = [], redoStack = [];
const cur = () => P.pages[page];
/** What a knob does on the page being shown, and that page's own version of it, if any. */
const ownKnob = () => cur().knobs?.[knob];
const theKnob = () => (knob === null ? null : ownKnob() || P.knobs[knob]);
const spot = () => (slot !== null ? "b" + slot : "k" + knob);  // names what is being edited, for undo
const btn = () => (slot === null ? null : cur().buttons[slot]);

let toastTimer;
function toast(text) {
  const t = $("toast");
  t.textContent = text;
  // An open dialog covers everything else, so lift the message above it.
  if (!t.popover) t.popover = "manual";
  t.showPopover();
  t.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.classList.remove("on"); t.hidePopover(); }, 4500);
}
const guard = (f) => async (...a) => { try { return await f(...a); } catch (e) { toast(e.message); } };

/* ---- Editing, saving, undo ---- */
let saveTimer, lastKey = "", lastAt = 0;
/** Applies a change. Quick repeats with the same `key` (typing, dragging a slider) undo as one. */
function edit(fn, key = "") {
  const before = JSON.stringify(P);
  fn();
  if (JSON.stringify(P) === before) return;
  if (!key || key !== lastKey || Date.now() - lastAt > 1500) undoStack.push(before);
  lastKey = key; lastAt = Date.now();
  if (undoStack.length > 100) undoStack.shift();
  redoStack.length = 0;
  save();
}
function save() {
  drawPages(); drawDeck(); drawHistory();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(guard(flush), 250);
}
async function flush() { clearTimeout(saveTimer); saveTimer = null; await api("profile", P); }
function travel(from, to) {
  if (!from.length) return;
  to.push(JSON.stringify(P));
  P = JSON.parse(from.pop());
  page = Math.min(page, P.pages.length - 1);
  lastKey = "";
  save(); drawInspector();
}
function drawHistory() { $("undo").disabled = !undoStack.length; $("redo").disabled = !redoStack.length; }

/* ---- Pages ---- */
const newId = () => "p" + Math.random().toString(36).slice(2, 10);
function drawPages() {
  const live = S.device.info?.page;
  $("pages").replaceChildren(...P.pages.map((p, i) => {
    const li = h("li", { className: i === page ? "on" : "", draggable: true },
      h("button.name", { onclick: () => pickPage(i), title: p.name }, p.name),
      p.id === live && h("span.live", { title: "On the board now" }));
    li.ondragstart = (e) => { e.dataTransfer.setData("page", i); e.dataTransfer.effectAllowed = "move"; };
    li.ondragover = (e) => { if ([...e.dataTransfer.types].some((t) => t === "page" || t === "slot")) { e.preventDefault(); li.classList.add("over"); } };
    li.ondragleave = () => li.classList.remove("over");
    li.ondrop = (e) => {
      e.preventDefault();
      const from = e.dataTransfer.getData("page"), s = e.dataTransfer.getData("slot");
      if (from !== "" && +from !== i) {
        const open = cur().id;
        edit(() => P.pages.splice(i, 0, ...P.pages.splice(+from, 1)));
        page = P.pages.findIndex((x) => x.id === open);
        drawPages(); drawDeck();
      } else if (s !== "" && i !== page) {
        const free = slots().find((n) => !p.buttons[n]);
        if (free === undefined) return toast(`${p.name} is full.`);
        edit(() => { p.buttons[free] = cur().buttons[s]; delete cur().buttons[s]; });
        slot = knob = null; drawInspector(); toast(`Moved to ${p.name}.`);
      }
    };
    return li;
  }));
}
function pickPage(i, tell = true) {
  page = i; slot = knob = null;
  drawPages(); drawDeck(); drawInspector();
  if (tell && S.device.connected && !saveTimer) api("page", { page: cur().id }).catch(() => {});
}
$("addpage").onclick = () => {
  if (P.pages.length >= 30) return toast("30 pages is the most the board can hold.");
  edit(() => P.pages.push({ id: newId(), name: `Page ${P.pages.length + 1}`, apps: [], buttons: {} }));
  pickPage(P.pages.length - 1, false);
};

/* ---- The deck ---- */
const slots = () => [...Array(P.grid.cols * P.grid.rows).keys()];
const pics = new Map();
function picture({ label, icon, bg, fg, value, level, single }) {
  return drawn({ button: { label, icon, bg, fg, value, level, single }, grid: P.grid, names: P.settings.knobNames, background: P.settings.background });
}
function drawn(what) {
  const key = JSON.stringify(what);
  if (!pics.has(key)) {
    if (pics.size > 300) { for (const u of pics.values()) u.then((x) => setTimeout(() => URL.revokeObjectURL(x), 5000)); pics.clear(); }
    pics.set(key, api("tile", what)
      .then((x) => URL.createObjectURL(x)).catch(() => (pics.delete(key), "")));
  }
  return pics.get(key);
}
function rects() {  // same arithmetic as render.grid_rects
  const { cols, rows } = P.grid, w = Math.floor((776 - (cols - 1) * 12) / cols), hh = Math.floor((448 - (P.settings.knobNames ? 30 : 0) - (rows - 1) * 12) / rows);
  const x0 = Math.floor((800 - cols * w - (cols - 1) * 12) / 2);
  return slots().map((i) => [x0 + (i % cols) * (w + 12), 12 + Math.floor(i / cols) * (hh + 12), w, hh]);
}
/** What to draw for a button: as it is now on the board, or the look being edited. */
function lookOf(b, i) {
  const now = S.looks?.[cur().id + ":" + i];
  if (i !== slot) return now || b;
  const edited = side === "on" && b.state ? { ...b, ...b.on } : b;
  return now && b.live ? b.live.kind === "track" ? now : { ...edited, value: now.value, level: now.level, label: edited.label || now.label } : edited;
}
let shown = [];
function drawDeck() {
  const box = $("screen"), rs = rects();
  box.style.background = P.settings.background;
  const shape = JSON.stringify([P.grid, P.settings.knobNames]);
  if (box.childElementCount !== rs.length || box.dataset.shape !== shape) {
    box.dataset.shape = shape;
    shown = [];
    box.replaceChildren(...rs.map(([x, y, w, hh], i) => slotEl(i, { left: x / 8 + "%", top: y / 4.8 + "%", width: w / 8 + "%", height: hh / 4.8 + "%" })));
  }
  [...box.children].forEach((el, i) => {
    const b = cur().buttons[i];
    el.classList.toggle("on", i === slot);
    el.classList.toggle("empty", !b);
    el.setAttribute("aria-label", b ? b.label || `Button ${i + 1}` : `Empty slot ${i + 1}`);
    el.draggable = !!b;
    if (!b) { shown[i] = null; el.textContent = "+"; return; }
    const want = picture(lookOf(b, i));
    if (shown[i] === want) return;
    shown[i] = want;
    want.then((url) => {
      if (shown[i] !== want) return;  // changed again meanwhile
      if (el.firstElementChild) el.firstElementChild.src = url;
      else el.replaceChildren(h("img", { src: url, alt: "" }));
    });
  });
  $("dots").replaceChildren(...(P.pages.length > 1 ? P.pages.map((_, i) => h("i", { className: i === page ? "on" : "" })) : []));
  drawKnobs();
  $("hint").textContent = knob !== null ? ownKnob() ? "This knob does something else on this page only." : "Knobs do the same on every page, unless you change one for a page." : btn() ? "Drag to move. Ctrl+C and Ctrl+V copy a button." : "Choose a button or knob to change it, or an empty slot to add a button.";
}
function slotEl(i, style) {
  const el = h("button.slot", { style, onclick: () => pickSlot(i) });
  el.ondragstart = (e) => { e.dataTransfer.setData("slot", i); e.dataTransfer.effectAllowed = "move"; };
  el.ondragover = (e) => { if ([...e.dataTransfer.types].includes("slot")) { e.preventDefault(); el.classList.add("over"); } };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = (e) => {
    e.preventDefault(); el.classList.remove("over");
    const from = e.dataTransfer.getData("slot");
    if (from === "" || +from === i) return;
    edit(() => {
      const bs = cur().buttons, a = bs[from], b = bs[i];
      bs[i] = a;
      if (b) bs[from] = b; else delete bs[from];
    });
    slot = i; knob = null; drawDeck(); drawInspector();
  };
  return el;
}
function pickSlot(i) {
  slot = i; knob = null; iconTab = null; iconQuery = ""; side = "off";
  if (!btn()) edit(() => { cur().buttons[i] = { label: "", bg: "#33415c", fg: "#ffffff", tap: [] }; });
  drawDeck(); drawInspector();
}
const CLICKS = 24;            // in a full turn of a knob
const spin = [0, 0, 0, 0];    // where each mark points, in clicks from straight up; never wrapped, so it doesn't whirl back past the top
/** Points the marks where the app last saw the real ones. */
function setDials(at) {
  at?.forEach((want, i) => { spin[i] += ((want - spin[i]) % CLICKS + CLICKS * 1.5) % CLICKS - CLICKS / 2; });
  [...$("knobs").children].forEach((el, i) => el.firstElementChild.style.setProperty("--at", spin[i]));
}
const setZero = (i) => guard(async () => { setDials((await api("knobzero", { knob: i })).dials); toast(i === undefined ? "All four marks now point straight up." : `Knob ${i + 1}'s mark now points straight up.`); });
function drawKnobs() {
  const box = $("knobs");
  if (!box.childElementCount) box.append(...P.knobs.map((_, i) => h("button.knob", { onclick: () => pickKnob(i) }, h("i"), h("span"))));
  [...box.children].forEach((el, i) => {
    const own = cur().knobs?.[i], name = (own || P.knobs[i]).label || `Knob ${i + 1}`;
    el.className = "knob" + (i === knob ? " on" : "") + (own ? " own" : "");
    el.lastElementChild.textContent = name;
    el.title = own ? "Only on this page" : "";
    el.setAttribute("aria-label", `Knob ${i + 1}: ${name}${own ? ", only on this page" : ""}`);
  });
  drawNames();
}
/** The strip on the board's screen that says what each knob does; the same places as render.name_rects. */
function drawNames() {
  const box = $("names");
  if (!box.childElementCount) box.append(...P.knobs.map((_, i) => h("button.plate", { tabIndex: -1, "aria-hidden": "true", onclick: () => pickKnob(i), style: { left: (85 + i * 160) / 8 + "%", top: 437 / 4.8 + "%", width: 150 / 8 + "%", height: 26 / 4.8 + "%" } }, h("img", { alt: "" }))));
  [...box.children].forEach((el, i) => {
    const name = (cur().knobs?.[i] || P.knobs[i]).label.trim();
    el.hidden = !P.settings.knobNames || !name;
    el.classList.toggle("on", i === knob);
    if (el.hidden || el.dataset.name === name + P.settings.background) return;
    el.dataset.name = name + P.settings.background;
    const want = el.dataset.name;
    drawn({ name, background: P.settings.background }).then((url) => { if (el.dataset.name === want) el.firstElementChild.src = url; });
  });
}
function pickKnob(i) { slot = null; knob = i; drawDeck(); drawInspector(); }
function turnKnob(i, kind, at) {
  const el = $("knobs").children[i];
  if (kind === "left" || kind === "right") setDials(at);
  else if (el) {
    el.classList.add("pressed");
    setTimeout(() => el.classList.remove("pressed"), 180);
  }
}
function removeButton() {
  if (!btn()) return;
  edit(() => delete cur().buttons[slot]);
  slot = knob = null; drawDeck(); drawInspector();
}
function flash(pageId, i) {
  if (cur().id !== pageId) return;
  const el = $("screen").children[i];
  el?.classList.add("pressed");
  setTimeout(() => el?.classList.remove("pressed"), 180);
}

/* ---- Inspector ---- */
const COLORS = ["#33415c", "#1f6f8b", "#2e7d5b", "#8a6a1f", "#c8502b", "#8c2f39", "#6b3fa0", "#4b5563", "#15181e", "#e8e4dc"];
const EMOJI = [..."😀😂😍😎🤔😴🥳👍👎👏🙏💪🔥✨⭐❤💙💚🎉🎵🎧🎤🎬🎮🎲🏆📷📅📌📎📝📚💡🔔🔒🔑⏰☕🍕🍺🌙🌧🌍🚀🚗🏠🛒💰💻📱🤖👻🐶🐱"];
function drawInspector() {
  const b = btn(), box = $("inspector"), at = box.scrollTop;
  box.replaceChildren(...(b ? buttonPanel(b) : knob !== null ? knobPanel(theKnob()) : pagePanel()));
  box.scrollTop = at;
}
function pagePanel() {
  const p = cur();
  const apps = h("input", { value: p.apps.join(", "), placeholder: "chrome.exe, code.exe" });
  const setApps = (v) => edit(() => { p.apps = [...new Set(v.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean))]; });
  apps.onchange = () => setApps(apps.value);
  return [
    h("div.block", {}, h("h2", {}, "Page"),
      h("label.f", {}, h("span", {}, "Name"), h("input", { value: p.name, maxLength: 40, oninput: (e) => edit(() => { p.name = e.target.value || "Page"; }, "pname" + p.id) })),
      h("label.f", {}, h("span", {}, "Show this page when these programs are in front"), apps),
      h("button", { onclick: guard(async () => {
        const { exe } = await api("foreground", {});
        if (!exe) return toast("Click into the program first, then come back here.");
        setApps(p.apps.concat(exe).join(",")); drawInspector();
      }) }, "Add the program I just used")),
    h("div.block", {}, h("div.row", {},
      h("button", { onclick: () => {
        const c = clone(p); c.id = newId(); c.name = (p.name + " copy").slice(0, 40); c.apps = [];
        edit(() => P.pages.splice(page + 1, 0, c)); pickPage(page + 1, false);
      } }, "Duplicate page"),
      h("button.danger", { disabled: P.pages.length < 2, onclick: () => {
        const name = p.name;
        edit(() => P.pages.splice(page, 1));
        pickPage(Math.max(0, page - 1), false); toast(`${name} deleted. Ctrl+Z brings it back.`);
      } }, "Delete page"))),
  ];
}
const does = (type, k, v) => [{ type, [k]: v }], combo = (v) => does("hotkey", "keys", v), media = (v) => does("media", "key", v);
const PRESETS = {
  Volume: () => [media("voldown"), media("volup"), media("mute")],
  Tracks: () => [media("prev"), media("next"), media("playpause")],
  Zoom: () => [combo("ctrl+-"), combo("ctrl+="), combo("ctrl+0")],
  Pages: () => [does("page", "page", "prev"), does("page", "page", "next"), does("page", "page", P.pages[0].id)],
  "Undo and redo": () => [combo("ctrl+z"), combo("ctrl+y"), combo("ctrl+s")],
  Tabs: () => [combo("ctrl+shift+tab"), combo("ctrl+tab"), combo("ctrl+t")],
  "Discord's volume": () => ["down", "up", "mute"].map((how) => [{ type: "volume", app: "discord", how, by: 5 }]),
  "Spotify's volume": () => ["down", "up", "mute"].map((how) => [{ type: "volume", app: "spotify", how, by: 5 }]),
  "Skip in a video": () => [combo("left"), combo("right"), combo("space")],
  Scroll: () => [combo("up"), combo("down"), combo("home")],
  Desktops: () => [combo("ctrl+win+left"), combo("ctrl+win+right"), combo("win+tab")],
};
function knobPanel(k) {
  const own = !!ownKnob(), info = S.device.info, again = () => { drawDeck(); drawInspector(); };
  const part = (title, when) => h("div.block", {}, h("div.row", { style: { marginBottom: "8px" } }, h("h2", { style: { flex: 1, margin: 0 } }, title), k[when]?.length ? testButton(k, when) : null), steps(k, when));
  return [
    h("div.block", {}, h("h2", {}, `Knob ${knob + 1}`),
      info && !info.knobs && h("p.soft", { style: { marginBottom: "12px" } }, info.knobs === undefined ? "To use knobs, update the board's firmware under Board." : "The board doesn't see any knobs yet. You can set them up now anyway."),
      h("label.f", {}, h("span", {}, "Name"), h("input", { value: k.label, maxLength: 40, oninput: (e) => edit(() => { k.label = e.target.value; }, "kname" + knob) })),
      h("label.f", {}, h("span", {}, "Set it up for"), h("select", { onchange: (e) => {
        const [left, right, press] = PRESETS[e.target.value]();
        edit(() => Object.assign(k, { label: e.target.value, left, right, press }));
        again();
      } }, h("option", { value: "" }, "Choose…"), Object.keys(PRESETS).map((x) => h("option", { value: x }, x)))),
      check(`Different on the page ${cur().name}`, own, (on) => {
        edit(() => { if (on) (cur().knobs ||= {})[knob] = clone(k); else delete cur().knobs[knob]; });
        again();
      }),
      h("div.row", { style: { marginTop: "12px" } }, h("button", { onclick: setZero(knob) }, "Set zero"),
        h("span.soft", { style: { flex: 1 } }, "Point the real knob's mark straight up first. The mark here then follows it."))),
    part("Turn left", "left"), part("Turn right", "right"), part("Press", "press"), part("Press and hold", "hold"),
  ];
}
/* Ready-made buttons: each fills in an empty one. */
const g = (code) => ({ kind: "glyph", code });
const READY = {
  "Live info": {
    Clock: { bg: "#33415c", live: { kind: "clock" } },
    Date: { bg: "#1f6f8b", live: { kind: "date" } },
    "Processor load": { label: "CPU", bg: "#2e7d5b", live: { kind: "cpu" } },
    "Memory use": { label: "Memory", bg: "#6b3fa0", live: { kind: "memory" } },
    "Graphics load": { label: "Graphics", bg: "#8a6a1f", live: { kind: "gpu" } },
    "Graphics temperature": { label: "GPU temp", bg: "#8c2f39", live: { kind: "gputemp" } },
  },
  "Sound and music": {
    "Microphone on or off": { label: "Mic on", icon: g("E720"), bg: "#2e7d5b", tap: [{ type: "mic", do: "toggle" }], state: { kind: "mic" }, on: { label: "Mic muted", icon: g("F781"), bg: "#8c2f39" } },
    "Volume, press to mute": { label: "Volume", bg: "#33415c", live: { kind: "volume" }, tap: [{ type: "volume", app: "", how: "mute" }] },
    "Song that is playing": { label: "Nothing playing", icon: g("E8D6"), bg: "#33415c", live: { kind: "track" }, tap: [{ type: "media", key: "playpause" }] },
    "Play and pause": { label: "Play", icon: g("E768"), bg: "#c8502b", tap: [{ type: "media", key: "playpause" }], state: { kind: "playing" }, on: { label: "Pause", icon: g("E769"), bg: "#2e7d5b" } },
  },
  "Sound clips": {
    "Play a sound": { label: "Sound", icon: g("E767"), bg: "#6b3fa0", tap: [{ type: "sound", do: "play", file: "", name: "", volume: 100, again: "restart", loop: false }], state: { kind: "clip" }, on: { bg: "#2e7d5b" } },
    "Stop all sounds": { label: "Stop sounds", icon: g("E71A"), bg: "#8c2f39", tap: [{ type: "sound", do: "stop" }] },
  },
  Timers: {
    "Countdown timer": { bg: "#33415c", live: { kind: "timer", secs: 300, alarm: "alarm" }, tap: [{ type: "timer", do: "toggle" }], hold: [{ type: "timer", do: "reset" }], state: { kind: "timer" }, on: { bg: "#2e7d5b" } },
    Stopwatch: { bg: "#33415c", live: { kind: "stopwatch" }, tap: [{ type: "timer", do: "toggle" }], hold: [{ type: "timer", do: "reset" }], state: { kind: "timer" }, on: { bg: "#2e7d5b" } },
  },
  Spotify: {
    "Song on Spotify": { label: "Spotify", icon: g("E8D6"), bg: "#2e7d5b", live: { kind: "track", app: "spotify" }, tap: [{ type: "player", app: "spotify", do: "playpause" }] },
    "Next song on Spotify": { label: "Next", icon: g("E893"), bg: "#2e7d5b", tap: [{ type: "player", app: "spotify", do: "next" }] },
    "Spotify's volume": { label: "Spotify", bg: "#2e7d5b", live: { kind: "volume", app: "spotify" }, tap: [{ type: "volume", app: "spotify", how: "mute" }] },
  },
  Discord: {
    "Mute in Discord": { label: "Mute", icon: g("E720"), bg: "#2e7d5b", tap: [{ type: "hotkey", keys: "ctrl+shift+alt+m" }], state: { kind: "press" }, on: { label: "Muted", icon: g("F781"), bg: "#8c2f39" },
      tip: "One step in Discord: Settings > Keybinds > Add a Keybind > Toggle Mute, click Record Keybind, then press this button on the board." },
    "Deafen in Discord": { label: "Deafen", icon: g("E7F6"), bg: "#2e7d5b", tap: [{ type: "hotkey", keys: "ctrl+shift+alt+d" }], state: { kind: "press" }, on: { label: "Deafened", bg: "#8c2f39" },
      tip: "One step in Discord: Settings > Keybinds > Add a Keybind > Toggle Deafen, click Record Keybind, then press this button on the board." },
    "Discord's volume": { label: "Discord", bg: "#33415c", live: { kind: "volume", app: "discord" }, tap: [{ type: "volume", app: "discord", how: "mute" }] },
  },
  OBS: {
    "Start or stop the stream": { label: "Go live", icon: g("E714"), bg: "#33415c", tap: [{ type: "obs", what: "stream" }], state: { kind: "obs", what: "stream" }, on: { label: "Live", bg: "#8c2f39" } },
    "Start or stop recording": { label: "Record", icon: g("E7C8"), bg: "#33415c", tap: [{ type: "obs", what: "record" }], state: { kind: "obs", what: "record" }, on: { label: "Recording", bg: "#8c2f39" } },
    "Switch to a scene": { label: "Scene", icon: g("E7F4"), bg: "#33415c", tap: [{ type: "obs", what: "scene", name: "" }], state: { kind: "obs", what: "scene", name: "" }, on: { bg: "#2e7d5b" } },
    "Mute a source": { label: "Mic on", icon: g("E720"), bg: "#2e7d5b", tap: [{ type: "obs", what: "mute", name: "" }], state: { kind: "obs", what: "mute", name: "" }, on: { label: "Mic muted", icon: g("F781"), bg: "#8c2f39" } },
    "Save the replay": { label: "Save replay", icon: g("E74E"), bg: "#6b3fa0", tap: [{ type: "obs", what: "replay" }] },
  },
};
function readyMade() {
  return h("div.block", {}, h("h2", {}, "Start with a ready-made button"), h("select", { "aria-label": "Ready-made button", onchange: (e) => {
    const [group, name] = e.target.value.split("|"), { tip, ...made } = clone(READY[group][name]);
    edit(() => { cur().buttons[slot] = { label: "", fg: "#ffffff", tap: [], ...made }; });
    drawInspector();
    if (group === "OBS" && !S.obs.on) toast("Connect OBS first, under Settings > OBS.");
    if (tip) note(tip);
  } }, h("option", { value: "" }, "Choose…"), Object.entries(READY).map(([group, all]) => h("optgroup", { label: group }, Object.keys(all).map((n) => h("option", { value: `${group}|${n}` }, n))))));
}
const note = (text) => dialog("One more step", h("p", {}, text));

const SHOWS = { "": "Nothing live", clock: "The time", date: "The date", cpu: "Processor load", memory: "Memory use", gpu: "Graphics card load", gputemp: "Graphics card temperature (NVIDIA)", volume: "Volume", track: "Song that is playing", timer: "Countdown timer", stopwatch: "Stopwatch" };
const WHEN = { "": "It always looks the same", press: "Each time it is pressed", mic: "While the microphone is muted", sound: "While sound is muted", playing: "While music plays", clip: "While its own sound plays", timer: "While its timer runs", app: "While a program runs",
  "obs:stream": "While OBS streams", "obs:record": "While OBS records", "obs:scene": "While an OBS scene is shown", "obs:mute": "While an OBS source is muted", "obs:cam": "While OBS's virtual camera is on" };
/** A text field that also offers `names` to choose from. */
function nameField(label, value, names, put, placeholder = "") {
  const id = "names" + (nameField.n = (nameField.n || 0) + 1);
  return h("label.f", {}, h("span", {}, label), h("input", { value: value || "", list: id, placeholder, spellcheck: false, onchange: (e) => put(e.target.value.trim()) }), h("datalist", { id }, names.map((n) => h("option", { value: n }))));
}
let sounds = [];
const appField = (label, value, put) => { api("sounds").then((x) => { sounds = x.map((n) => n.replace(/\.exe$/, "")); }).catch(() => {}); return nameField(label, value, [...new Set(["discord", "spotify", ...sounds])], put, "Everything"); };
const obsName = (what, value, put) => (what === "scene" || what === "mute") && nameField(what === "scene" ? "Scene" : "Source", value, what === "scene" ? S.obs.scenes : S.obs.inputs, put, S.obs.connected ? "Choose one" : "Its name in OBS");
const timed = (lv) => lv?.kind === "timer" || lv?.kind === "stopwatch";
/** Chooses what a button shows. A timer also gets the steps that work it. */
function showLive(b, kind) {
  if (kind) b.live = { kind, ...(kind === "timer" ? { secs: 300, alarm: "alarm" } : {}) }; else delete b.live;
  if (timed(b.live)) {
    if (!b.tap.length) b.tap = [{ type: "timer", do: "toggle" }];
    if (!b.hold?.length) b.hold = [{ type: "timer", do: "reset" }];
  } else {
    b.tap = b.tap.filter((s) => s.type !== "timer");
    if (b.hold) { b.hold = b.hold.filter((s) => s.type !== "timer"); if (!b.hold.length) delete b.hold; }
    if (b.state?.kind === "timer") { delete b.state; delete b.on; side = "off"; }
  }
}
function timerFields(lv) {
  const part = (name, size, max) => {
    const at = Math.floor(lv.secs / size) % (max + 1);
    return [h("input", { type: "number", min: 0, max, value: at, "aria-label": name, onchange: (e) => {
      const now = Math.max(0, Math.min(max, Math.round(+e.target.value) || 0));
      edit(() => { lv.secs = Math.max(1, lv.secs + (now - at) * size); });
      drawInspector();
    } }), name];
  };
  const own = !["alarm", "none"].includes(lv.alarm), upload = soundPicker((f) => { edit(() => { lv.alarm = f.file; lv.name = f.name; }); drawInspector(); });
  return [h("div.row", { style: { marginBottom: "12px" } }, part("h", 3600, 99), part("min", 60, 59), part("s", 1, 59)),
    upload.input,
    h("label.f", {}, h("span", {}, "When the time is up"), h("select", { onchange: (e) => {
      if (e.target.value === "own") { e.target.value = own ? "own" : lv.alarm; return upload.open(); }
      edit(() => { lv.alarm = e.target.value; delete lv.name; }); drawInspector();
    } }, [["alarm", "Play an alarm"], ["none", "Only blink"], ...(own ? [["now", `Play ${lv.name || "my sound"}`]] : []), ["own", own ? "Choose another sound…" : "Play my own sound…"]]
      .map(([v, t]) => h("option", { value: v, selected: v === (own ? "now" : lv.alarm) }, t))))];
}
/** A hidden file field for sounds, and a way to open it. `then` gets the stored file and its name. */
function soundPicker(then) {
  const input = h("input", { type: "file", accept: "audio/*,.mp3,.wav,.m4a,.flac,.ogg,.opus,.wma,.aac", hidden: true, onchange: guard(async () => {
    const f = input.files[0];
    if (f) then(await api("sound?name=" + encodeURIComponent(f.name), await f.arrayBuffer(), true));
  }) });
  return { input, open: () => input.click() };
}
function soundFields(b, s, id, choose) {
  if (s.do === "stop") return [choose("do", { play: "Play a sound", stop: "Stop all sounds" }, "What to do")];
  const pick = soundPicker((f) => {
    edit(() => { Object.assign(s, f); if (slot !== null && ["", "Sound"].includes(b.label || "")) b.label = f.name.slice(0, 40); });
    drawInspector();
  });
  return [choose("do", { play: "Play a sound", stop: "Stop all sounds" }, "What to do"), pick.input,
    s.file && h("p", { style: { overflowWrap: "anywhere" } }, s.name || "My sound"),
    h("button.wide", { onclick: pick.open }, s.file ? "Choose another sound" : "Choose a sound"),
    h("label.f", { style: { marginBottom: 0 } }, h("span", {}, "Volume"), h("input", { type: "range", min: 0, max: 100, step: 5, value: s.volume, oninput: (e) => edit(() => { s.volume = +e.target.value; }, id + "vol") })),
    !s.loop && h("label.f", { style: { marginBottom: 0 } }, h("span", {}, "If pressed while it plays"), choose("again", { restart: "Start it again", stop: "Stop it", over: "Play it on top" }, "If pressed while it plays")),
    check("Repeat until pressed again", s.loop, (v) => { edit(() => { s.loop = v; }); drawInspector(); })];
}
function livePart(b) {
  const lv = b.live || {}, st = b.state || {}, sel = st.kind === "obs" ? "obs:" + st.what : st.kind || "";
  const pick = (from, value, on) => h("select", { onchange: (e) => { on(e.target.value); drawInspector(); drawDeck(); } }, Object.entries(from).map(([v, t]) => h("option", { value: v, selected: v === value }, t)));
  return h("div.block", {}, h("h2", {}, "Changes by itself"),
    h("label.f", {}, h("span", {}, "Shows"), pick(SHOWS, lv.kind || "", (v) => edit(() => showLive(b, v)))),
    lv.kind === "timer" && timerFields(lv),
    timed(lv) && h("p.soft", { style: { marginBottom: "12px" } }, "A press starts or pauses it. Holding it goes back to the start."),
    (lv.kind === "volume" || lv.kind === "track") && appField("Of this program", lv.app, (v) => edit(() => { lv.app = v; })),
    h("label.f", {}, h("span", {}, "Switches to its “on” look"), pick(WHEN, sel, (v) => {
      const [kind, what] = v.split(":");
      edit(() => { if (v) { b.state = { kind, ...(what ? { what } : {}) }; b.on ||= { bg: "#2e7d5b" }; } else { delete b.state; delete b.on; } });
      side = v ? "on" : "off";
    })),
    st.kind === "app" && nameField("Program", st.name, [], (v) => edit(() => { st.name = v; }), "discord.exe"),
    (st.kind === "playing" || st.kind === "sound") && appField("Of this program", st.name, (v) => edit(() => { st.name = v; })),
    st.kind === "obs" && obsName(st.what, st.name, (v) => edit(() => { st.name = v; })));
}
function buttonPanel(base) {
  const redraw = drawInspector, two = !!base.state, on = two && side === "on";
  const b = on ? (base.on ||= {}) : base, blank = !base.label && !base.icon && !base.tap.length && !base.live && !two;
  const flip = (to, text) => h("button", { className: side === to ? "on" : "", onclick: () => { side = to; iconTab = null; drawDeck(); redraw(); } }, text);
  const part = (title, when, hint) => h("div.block", {}, h("div.row", { style: { marginBottom: "8px" } }, h("h2", { style: { flex: 1, margin: 0 } }, title), when === "tap" || b[when]?.length ? testButton(b, when) : null), hint && h("p.soft", { style: { marginBottom: "8px" } }, hint), steps(b, when));
  return [
    blank && readyMade(),
    two && h("div.tabs", { style: { marginBottom: "14px" } }, flip("off", "When off"), flip("on", "When on")),
    h("div.block", {},
      h("label.f", {}, h("span", {}, "Label"), h("textarea", { rows: 2, value: b.label || "", placeholder: on ? base.label : "", maxLength: 80, id: "label", oninput: (e) => edit(() => { b.label = e.target.value; }, "label" + slot + side) })),
      h("div.row", {}, h("span.soft", { style: { width: "80px" } }, "Color"), swatches(b, "bg")),
      h("div.row", { style: { marginTop: "8px" } }, h("span.soft", { style: { width: "80px" } }, "Text and icon"),
        h("input", { type: "color", value: b.fg || base.fg, "aria-label": "Text and icon color", oninput: (e) => edit(() => { b.fg = e.target.value; }, "fg" + slot) }))),
    h("div.block", {}, h("h2", {}, "Icon"), on && !b.icon && h("p.soft", { style: { marginBottom: "8px" } }, "Same as when off, until you choose another."), iconPicker(b, redraw)),
    part(on ? "When tapped while on" : "When tapped", "tap", on && !b.tap?.length ? "Does the same as when off, unless you add something here." : ""),
    !on && part("When held", "hold"),
    livePart(base),
    h("div.block", {}, h("button.danger.wide", { onclick: removeButton }, "Remove button")),
  ].filter(Boolean);
}
function swatches(b, k) {
  const box = h("div.swatches", { style: { flex: 1 } });
  const custom = h("input", { type: "color", value: b[k] || cur().buttons[slot][k], "aria-label": "Any color", oninput: (e) => { edit(() => { b[k] = e.target.value; }, k + slot); mark(); } });
  const mark = () => [...box.children].forEach((c) => c.classList.toggle("on", c.dataset.c === b[k]));
  box.append(...COLORS.map((c) => h("button", { style: { background: c }, "data-c": c, "aria-label": c, onclick: () => { edit(() => { b[k] = c; }); custom.value = c; mark(); } })), custom);
  mark();
  return box;
}
function testButton(b, when) {
  return h("button", { title: "Runs on this PC now", disabled: !b[when]?.some((s) => s.type !== "page"), onclick: guard(async () => { await flush(); await api("test", { steps: b[when], ...(slot !== null ? { at: [cur().id, slot] } : {}) }); toast("Ran without errors."); }) }, "Test");
}
function iconPicker(b, redraw) {
  const kind = iconTab || b.icon?.kind || "glyph", ic = b.icon || {};
  const set = (icon) => { edit(() => { if (icon) b.icon = { ...icon, ...(ic.scale ? { scale: ic.scale } : {}) }; else delete b.icon; }); redraw(); };
  const tab = (k, text) => h("button", { className: kind === k ? "on" : "", onclick: () => { iconTab = k; redraw(); } }, text);
  const out = [h("div.tabs", {}, tab("glyph", "Icons"), tab("emoji", "Emoji"), tab("image", "Picture"), tab("app", "Program"))];
  if (kind === "glyph") {
    const grid = h("div.icons");
    const fill = () => {
      const q = iconQuery.trim().toLowerCase();
      grid.replaceChildren(...S.glyphs.filter(([, n]) => !q || q.split(/\s+/).every((w) => n.includes(w))).map(([code, n]) =>
        h("button.glyph", { title: n, "aria-label": n, className: "glyph" + (ic.kind === "glyph" && ic.code === code ? " on" : ""), onclick: () => set({ kind: "glyph", code }) }, String.fromCharCode(parseInt(code, 16)))));
    };
    fill();
    out.push(h("input", { type: "search", placeholder: "Search icons", value: iconQuery, oninput: (e) => { iconQuery = e.target.value; fill(); } }), grid);
  } else if (kind === "emoji") {
    out.push(h("input", { placeholder: "Type or paste an emoji (Win + .)", value: ic.kind === "emoji" ? ic.text : "", onchange: (e) => e.target.value.trim() && set({ kind: "emoji", text: e.target.value.trim() }) }),
      h("div.icons", {}, EMOJI.map((e) => h("button", { className: ic.text === e ? "on" : "", onclick: () => set({ kind: "emoji", text: e }) }, e))));
  } else if (kind === "image") {
    const file = h("input", { type: "file", accept: "image/*,.ico", hidden: true, onchange: guard(async () => {
      if (!file.files[0]) return;
      const { file: f } = await api("icon", await file.files[0].arrayBuffer(), true);
      set({ kind: "image", file: f, cover: ic.cover || false });
    }) });
    out.push(file, h("button.wide", { onclick: () => file.click() }, "Choose a picture"));
    if (ic.kind === "image") out.push(h("label.c", { style: { marginTop: "10px" } }, h("input", { type: "checkbox", checked: !!ic.cover, onchange: (e) => { edit(() => { ic.cover = e.target.checked; }); } }), "Fill the whole button"));
  } else {
    out.push(h("p.soft", { style: { marginBottom: "8px" } }, "Use the icon of a program or game."), h("button.wide", { onclick: () => chooseApp(guard(async (a) => {
      const { file, cover } = await api("appicon", { target: a.icon || a.target });
      set({ kind: "image", file, cover });
    })) }, "Choose a program"));
  }
  if (b.icon) out.push(h("label.f", { style: { margin: "10px 0 0" } }, h("span", {}, "Icon size"),
    h("input", { type: "range", min: .5, max: 1.6, step: .05, value: ic.scale || 1, oninput: (e) => edit(() => { ic.scale = +e.target.value; }, "scale" + slot) })),
    h("button", { style: { marginTop: "8px" }, onclick: () => set(null) }, "No icon"));
  return h("div", {}, out);
}

/* ---- Steps ---- */
const KINDS = { open: "Open app, file or link", hotkey: "Press keys", macro: "Recorded macro", text: "Type text", media: "Media key", sound: "Play a sound", timer: "Timer", volume: "Change volume", mic: "Microphone", player: "Control a player", obs: "OBS", command: "Run a command", page: "Go to page", wait: "Wait" };
const FRESH = { macro: { events: [], timing: true, times: 1 }, sound: { do: "play", file: "", name: "", volume: 100, again: "restart", loop: false }, timer: { do: "toggle" }, volume: { app: "", how: "up", by: 5 }, mic: { do: "toggle" }, player: { app: "spotify", do: "playpause" }, obs: { what: "scene", name: "" }, open: { target: "", args: "" }, hotkey: { keys: "" }, media: { key: "playpause" }, text: { text: "" }, command: { command: "", shell: "powershell", window: false }, page: { page: "next" }, wait: { ms: 500 } };
function steps(b, when) {
  const list = b[when] || [];
  const add = h("select", { "aria-label": "Add a step", onchange: (e) => {
    const type = e.target.value;
    edit(() => { (b[when] ||= []).push({ type, ...clone(FRESH[type]) }); });
    drawInspector();
  } }, h("option", { value: "" }, list.length ? "Then also…" : "Choose what happens…"), Object.entries(KINDS).filter(([k]) => k !== "timer" || slot !== null).map(([k, v]) => h("option", { value: k }, v)));
  return h("div", {}, list.map((s, i) => stepCard(b, when, s, i)), add);
}
function stepCard(b, when, s, i) {
  const list = b[when], id = when + spot() + (slot !== null ? side : "") + "-" + i;
  const choose = (k, from, label) => h("select", { "aria-label": label, onchange: (e) => { edit(() => { s[k] = e.target.value; }); drawInspector(); } }, Object.entries(from).map(([v, t]) => h("option", { value: v, selected: v === s[k] }, t)));
  const move = (d) => { edit(() => list.splice(i + d, 0, ...list.splice(i, 1))); drawInspector(); };
  const put = (k) => (e) => edit(() => { s[k] = e.target.type === "checkbox" ? e.target.checked : e.target.value; }, id + k);
  return h("div.step", {},
    h("div.row", {}, h("h3", { style: { flex: 1 } }, KINDS[s.type]),
      i > 0 && h("button.quiet.glyph", { onclick: () => move(-1), "aria-label": "Move up", title: "Move up" }, "\uE74A"),
      i < list.length - 1 && h("button.quiet.glyph", { onclick: () => move(1), "aria-label": "Move down", title: "Move down" }, "\uE74B"),
      h("button.quiet.glyph", { "aria-label": "Remove step", title: "Remove step", onclick: () => { edit(() => { list.splice(i, 1); if (when === "hold" && !list.length) delete b.hold; }); drawInspector(); } }, "\uE711")),
    ...({
      open: () => openFields(b, s, put),
      hotkey: () => [hotkeyField(s, id)],
      macro: () => macroFields(s, id),
      sound: () => soundFields(b, s, id, choose).filter(Boolean),
      timer: () => [choose("do", { toggle: "Start or pause", reset: "Back to the start" }, "What to do"), !timed(btn()?.live) && h("p.soft", {}, "This button shows no timer yet. Choose one below, under Changes by itself.")].filter(Boolean),
      volume: () => [appField("Of this program", s.app, (v) => edit(() => { s.app = v; })),
        h("div.row", {}, choose("how", { up: "Louder", down: "Quieter", set: "Set to", mute: "Mute or unmute" }, "What to do"),
          s.how !== "mute" && h("input", { type: "number", min: 0, max: 100, value: s.by, "aria-label": "Percent", style: { maxWidth: "76px" }, oninput: (e) => edit(() => { s.by = Math.max(0, Math.min(100, +e.target.value || 0)); }, id + "by") }), s.how !== "mute" && "%")],
      mic: () => [choose("do", { toggle: "Mute or unmute", mute: "Mute", unmute: "Unmute" }, "What to do"), h("p.soft", {}, "Mutes it in Windows, so for every program at once.")],
      player: () => [appField("Player", s.app, (v) => edit(() => { s.app = v; })), choose("do", { playpause: "Play or pause", next: "Next", prev: "Previous" }, "What to do")],
      obs: () => [choose("what", { scene: "Switch to a scene", stream: "Start or stop the stream", record: "Start or stop recording", mute: "Mute or unmute a source", cam: "Virtual camera on or off", replay: "Save the replay" }, "What to do"),
        obsName(s.what, s.name, (v) => edit(() => { s.name = v; if (b.state?.kind === "obs" && b.state.what === s.what && !b.state.name) b.state.name = v; if (["Scene", ""].includes(b.label) && s.what === "scene") b.label = v; }) || drawInspector()),
        !S.obs.connected && h("p.soft", {}, "OBS isn't connected. Set it up under Settings > OBS.")].filter(Boolean),
      media: () => [h("select", { onchange: put("key"), "aria-label": "Media key" }, Object.entries(S.media).map(([k, v]) => h("option", { value: k, selected: k === s.key }, v)))],
      text: () => [h("textarea", { rows: 3, value: s.text, oninput: put("text"), "aria-label": "Text to type" }), h("p.soft", {}, "Don't store passwords here: they are saved as plain text.")],
      command: () => [h("textarea", { rows: 2, value: s.command, spellcheck: false, style: { fontFamily: "Consolas, monospace" }, oninput: put("command"), "aria-label": "Command" }),
        h("select", { onchange: put("shell"), "aria-label": "Runs in" }, [["powershell", "PowerShell"], ["cmd", "Command Prompt"]].map(([v, t]) => h("option", { value: v, selected: v === s.shell }, t))),
        h("label.c", { style: { marginBottom: 0 } }, h("input", { type: "checkbox", checked: s.window, onchange: put("window") }), "Show its window")],
      page: () => [h("select", { onchange: put("page"), "aria-label": "Page" }, [["next", "Next page"], ["prev", "Previous page"], ...P.pages.map((p) => [p.id, p.name])].map(([v, t]) => h("option", { value: v, selected: v === s.page }, t)))],
      wait: () => [h("label.row", {}, h("input", { type: "number", min: 0, max: 30000, step: 100, value: s.ms, oninput: (e) => edit(() => { s.ms = Math.max(0, Math.min(30000, Math.round(+e.target.value || 0))); }, id + "ms") }), "milliseconds")],
    }[s.type] || (() => []))());
}
function openFields(b, s, put) {
  const target = h("input", { value: s.target, placeholder: "https://… or C:\\…", spellcheck: false, oninput: put("target"), "aria-label": "App, file or link" });
  const openThis = async (a) => {  // an empty button also gets the name and icon
    let icon = null;
    if (slot !== null && !b.icon) try { icon = { kind: "image", ...await api("appicon", { target: a.icon || a.target }) }; } catch { /* some have no icon */ }
    edit(() => { s.target = a.target; if (!b.label) b.label = a.name; if (icon) b.icon = icon; });
    drawInspector();
  };
  const browse = (kind) => guard(async () => { const { path } = await api("pick", { kind }); if (path) await openThis({ name: path.split("\\").filter(Boolean).pop().replace(/\.(exe|lnk|url|bat|cmd)$/i, ""), target: path }); });
  return [target,
    h("div.row", {},
      h("button", { onclick: () => chooseApp(async (a) => {
        await openThis(a);
      }) }, "Programs"),
      S.desktop && h("button", { onclick: browse("file") }, "File"),
      S.desktop && h("button", { onclick: browse("folder") }, "Folder")),
    h("input", { value: s.args || "", placeholder: "Extra arguments (optional)", spellcheck: false, oninput: put("args"), "aria-label": "Extra arguments" })];
}
/* A macro: keys recorded in any program, with their timing. */
let recording = null;  // called with each update while a recording runs
const deaf = (e) => { e.preventDefault(); e.stopPropagation(); };  // keys being recorded must not also press things in this window
function told(events) {
  const held = new Set(), out = [], MODS = ["ctrl", "shift", "alt", "win"];
  for (const [, k, down] of events) {
    if (!down) held.delete(k);
    else if (MODS.includes(k)) held.add(k);
    else out.push([...MODS.filter((m) => held.has(m)), k].map(pretty).join("+"));
  }
  return out.length ? out.slice(0, 40).join("  ") + (out.length > 40 ? "  …" : "") : [...new Set(events.map((e) => pretty(e[1])))].join("+");
}
function macroFields(s, id) {
  const secs = s.events.reduce((t, e) => t + e[0], 0) / 1000, keys = s.events.filter((e) => e[2]).length;
  const go = h("button.wide", { onclick: guard(async () => {
    if (recording) return finish();
    await api("record", { do: "start" });
    window.addEventListener("keydown", deaf, true); window.addEventListener("keyup", deaf, true);
    recording = (e) => { if (e.on) go.textContent = `Stop recording (${Math.ceil(e.events / 2)} keys)`; else finish(); };
    go.classList.add("rec"); go.textContent = "Stop recording"; tip.textContent = "Press the keys now, in any program. To stop from there, press Ctrl+Alt+S.";
  }) }, s.events.length ? "Record again" : "Record");
  const tip = h("p.soft", {}, "Records every key you press, in every program, until you stop. Don't type passwords.");
  const finish = async () => {
    recording = null;
    window.removeEventListener("keydown", deaf, true); window.removeEventListener("keyup", deaf, true);
    const { events } = await api("record", { do: "stop" });
    if (events.length) edit(() => { s.events = events; }); else toast("No keys were pressed.");
    drawInspector();
  };
  return [go, tip,
    s.events.length > 0 && h("p", { style: { overflowWrap: "anywhere" } }, told(s.events)),
    s.events.length > 0 && h("p.soft", {}, `${keys} key${keys === 1 ? "" : "s"}, ${secs.toFixed(1)} seconds`),
    s.events.length > 0 && check("Keep the pauses as recorded", s.timing, (v) => edit(() => { s.timing = v; })),
    s.events.length > 0 && h("label.row", {}, "Play it", h("input", { type: "number", min: 1, max: 100, value: s.times, style: { maxWidth: "76px" }, oninput: (e) => edit(() => { s.times = Math.max(1, Math.min(100, Math.round(+e.target.value) || 1)); }, id + "times") }), "times"),
    s.events.length > 0 && h("p.soft", {}, "Press the button again to stop it early.")].filter(Boolean);
}
const CODES = { Enter: "enter", Escape: "esc", Backspace: "backspace", Tab: "tab", Space: "space", Minus: "-", Equal: "=", BracketLeft: "[", BracketRight: "]", Backslash: "\\", Semicolon: ";", Quote: "'", Backquote: "`", Comma: ",", Period: ".", Slash: "/", CapsLock: "capslock", PrintScreen: "printscreen", ScrollLock: "scrolllock", Pause: "pause", Insert: "insert", Home: "home", PageUp: "pageup", Delete: "delete", End: "end", PageDown: "pagedown", ArrowRight: "right", ArrowLeft: "left", ArrowDown: "down", ArrowUp: "up", NumLock: "numlock", NumpadDivide: "num/", NumpadMultiply: "num*", NumpadSubtract: "num-", NumpadAdd: "numplus", NumpadEnter: "numenter", NumpadDecimal: "num.", ContextMenu: "menu" };
function codeName(c) {
  let m;
  if ((m = /^Key([A-Z])$/.exec(c)) || (m = /^Digit(\d)$/.exec(c))) return m[1].toLowerCase();
  if ((m = /^Numpad(\d)$/.exec(c))) return "num" + m[1];
  if (/^F\d+$/.test(c)) return c.toLowerCase();
  return CODES[c];
}
const pretty = (k) => ({ numplus: "Num +", numenter: "Num Enter" }[k] || (k.length === 1 ? k.toUpperCase() : k[0].toUpperCase() + k.slice(1)));
function hotkeyField(s, id) {
  const MODS = ["ctrl", "shift", "alt", "win"];
  const parts = s.keys.split("+").filter(Boolean);
  let mods = new Set(parts.filter((x) => MODS.includes(x))), key = parts.filter((x) => !MODS.includes(x)).join("+");
  const store = () => { edit(() => { s.keys = [...MODS.filter((m) => mods.has(m)), ...(key ? [key] : [])].join("+"); }, id); draw(); };
  const box = h("div"), rec = h("button.wide", { style: { marginTop: "8px" } }, "Record keys");
  const sel = h("select", { "aria-label": "Key", onchange: (e) => { key = e.target.value; store(); } },
    h("option", { value: "" }, "Choose a key"), key.includes("+") && h("option", { value: key }, key), S.keys.map((k) => h("option", { value: k }, pretty(k))));
  const bs = MODS.map((m) => h("button", { onclick: () => { mods.has(m) ? mods.delete(m) : mods.add(m); store(); } }, pretty(m)));
  const draw = () => { bs.forEach((x, i) => { x.classList.toggle("on", mods.has(MODS[i])); x.setAttribute("aria-pressed", mods.has(MODS[i])); }); sel.value = key; };
  let on = false;
  const stop = () => { on = false; rec.classList.remove("rec"); rec.textContent = "Record keys"; };
  rec.onclick = () => { on = true; rec.classList.add("rec"); rec.textContent = "Press the keys now…"; };
  rec.onblur = stop;
  rec.onkeydown = (e) => {
    if (!on) return;
    e.preventDefault(); e.stopPropagation();
    const name = codeName(e.code);
    if (!name) return;
    mods = new Set(MODS.filter((m) => e[{ ctrl: "ctrlKey", shift: "shiftKey", alt: "altKey", win: "metaKey" }[m]]));
    key = name; store(); stop();
  };
  rec.onkeyup = (e) => { if (on) e.preventDefault(); };
  box.append(h("div.mods", {}, bs), h("div", { style: { marginTop: "8px" } }, sel), rec);
  draw();
  return box;
}

/* ---- Dialogs ---- */
function dialog(title, body) {
  const d = $("dialog");
  d.replaceChildren(h("div.top", {}, h("h2", {}, title), h("button.quiet.glyph", { onclick: () => d.close(), "aria-label": "Close" }, "\uE711")), h("div.body", {}, body));
  d.onclose = null;
  if (!d.open) d.showModal();
  return d;
}
let programs;
const chooseApp = guard(async (then) => {
  const list = h("div.list", {}, h("p.soft", {}, "Looking for programs…"));
  const find = h("input", { type: "search", placeholder: "Search programs", oninput: () => fill() });
  const d = dialog("Choose a program", [find, list]);
  find.focus();
  const fill = () => {
    if (!programs) return;
    const q = find.value.trim().toLowerCase(), hit = programs.filter((a) => a.name.toLowerCase().includes(q)).slice(0, 200);
    list.replaceChildren(...(hit.length ? hit.map((a) => h("button", { onclick: () => { d.close(); then(a); } }, a.name)) : [h("p.soft", {}, "Nothing by that name. To open something that isn't listed, close this and choose File.")]));
  };
  fill();
  programs = await api("apps");  // again each time: something may have been installed since
  if (d.open && list.isConnected) fill();
});
const check = (text, on, fn) => h("label.c", {}, h("input", { type: "checkbox", checked: on, onchange: (e) => fn(e.target.checked) }), text);
$("opensettings").onclick = () => {
  const st = P.settings, set = (k) => (v) => { edit(() => { st[k] = v; }); drawStatus(); };
  const file = h("input", { type: "file", accept: ".deckhand,.zip", hidden: true, onchange: guard(async () => {
    if (!file.files[0]) return;
    const before = JSON.stringify(P);
    P = await api("import", await file.files[0].arrayBuffer(), true);
    undoStack.push(before); redoStack.length = 0;
    $("dialog").close(); page = 0; slot = knob = null; pickPage(0, false); drawHistory(); toast("Backup loaded. Ctrl+Z goes back.");
  }) });
  dialog("Settings", [
    h("div.block", {}, h("h2", {}, "Screen"),
      h("label.f", {}, h("span", {}, "Buttons per page"), h("select", { onchange: (e) => {
        const [cols, rows] = e.target.value.split("x").map(Number), old = P.grid;
        // Keep each button in the same row and column where it still fits.
        const lost = P.pages.some((p) => Object.keys(p.buttons).some((k) => k % old.cols >= cols || Math.floor(k / old.cols) >= rows));
        edit(() => {
          for (const p of P.pages) {
            const next = {}, spill = [];
            for (const [k, b] of Object.entries(p.buttons)) {
              const c = k % old.cols, r = Math.floor(k / old.cols);
              if (c < cols && r < rows) next[r * cols + c] = b; else spill.push(b);
            }
            for (let n = 0; n < cols * rows && spill.length; n++) if (!next[n]) next[n] = spill.shift();
            p.buttons = next;
          }
          P.grid = { cols, rows };
        });
        slot = knob = null; drawDeck(); drawInspector();
        if (lost) toast("Buttons that no longer fit were moved or removed. Ctrl+Z undoes this.");
      } }, S.grids.map(([c, r]) => h("option", { value: `${c}x${r}`, selected: c === P.grid.cols && r === P.grid.rows }, `${c * r} (${c} × ${r})`)))),
      h("label.f", {}, h("span", {}, "Turn the screen off after"), h("select", { onchange: (e) => set("sleepMinutes")(+e.target.value) },
        [...new Set([0, 1, 5, 15, 30, 60, 120, st.sleepMinutes])].map((m) => h("option", { value: m, selected: m === st.sleepMinutes }, m === 0 ? "Never" : m < 60 ? `${m} minute${m > 1 ? "s" : ""}` : `${m / 60} hour${m > 60 ? "s" : ""}`)))),
      h("label.f", {}, h("span", {}, "Background"), h("input", { type: "color", value: st.background, oninput: (e) => edit(() => { st.background = e.target.value; }, "back") })),
      check("Swipe to change pages", st.swipe, set("swipe")),
      check("Turn the picture upside down (cable on the other side)", st.flip, set("flip"))),
    h("div.block", {}, h("h2", {}, "Knobs"),
      check("Show what the knobs do along the bottom of the screen", st.knobNames, (on) => { set("knobNames")(on); drawDeck(); }),
      check("Turning works backwards: swap left and right", st.knobReverse, set("knobReverse")),
      check("The wrong knob reacts: count from the other end", st.knobMirror, set("knobMirror")),
      h("div.row", { style: { marginTop: "10px" } }, h("button", { onclick: setZero() }, "Set zero for all"),
        h("span.soft", { style: { flex: 1 } }, "Point the marks on all four real knobs straight up first."))),
    obsBlock(),
    h("div.block", {}, h("h2", {}, "App"),
      check("Send changes to the board right away", st.autoSync, set("autoSync")),
      check("Switch pages to match the program in front", st.autoPages, set("autoPages")),
      check("Start with Windows", S.autostart, guard(async (v) => { S.autostart = (await api("autostart", { on: v })).on; }))),
    h("div.block", {}, h("h2", {}, "Backup"), file,
      h("div.row", {},
        h("button", { onclick: guard(async () => {
          await flush();
          if (S.desktop) { const { path } = await api("saveexport", {}); if (path) toast("Saved to " + path); return; }
          const a = h("a", { href: URL.createObjectURL(await api("export")), download: "buttons.deckhand" }); a.click();
        }) }, "Save a backup"),
        h("button", { onclick: () => file.click() }, "Load a backup"),
        h("button", { onclick: guard(() => api("openhome", {})) }, "Open data folder"))),
  ]);
};
function obsBlock() {
  const o = S.obs, say = () => (S.obs.connected ? "Connected." : S.obs.on ? S.obs.error || "Connecting…" : "Lets buttons switch scenes, stream and record. In OBS, open Tools > WebSocket Server Settings, tick Enable, and copy the password from Show Connect Info.");
  const msg = h("p.soft", { id: "obsstate", style: { marginBottom: "10px" } }, say()), pass = h("input", { type: "password", placeholder: o.hasPassword ? "Saved" : "Password from OBS", autocomplete: "off", "aria-label": "OBS password" });
  const port = h("input", { type: "number", value: o.port, "aria-label": "Port", style: { maxWidth: "90px" } });
  obsBlock.draw = () => { msg.textContent = say(); };
  const set = (on) => guard(async () => { S.obs = await api("obs", { on, host: o.host, port: +port.value, password: pass.value || (o.hasPassword ? null : "") }); pass.value = ""; msg.textContent = on ? "Connecting…" : "Off."; });
  return h("div.block", {}, h("h2", {}, "OBS"), msg, h("div.row", {}, pass, port, h("button", { onclick: set(true) }, "Connect"), h("button", { onclick: set(false) }, "Turn off")));
}
let bar;
$("opendevice").onclick = () => {
  const d = S.device, i = d.info, shot = h("img.shot", { hidden: true, alt: "What the board shows now" });
  const file = h("input", { type: "file", accept: ".bin", hidden: true, onchange: async () => file.files[0] && run("file", await file.files[0].arrayBuffer()) });
  bar = h("progress", { max: 1, value: 0, hidden: true });
  const msg = h("p.soft", { style: { marginTop: "8px" } });
  const buttons = [];
  const run = async (how, data) => {
    buttons.forEach((x) => { x.disabled = true; });
    bar.hidden = false; bar.value = 0; msg.textContent = "Keep the board plugged in…";
    try { await api("flash?how=" + how, data || new ArrayBuffer(0), true); msg.textContent = "Done. The board is restarting."; }
    catch (e) { msg.textContent = e.message; }
    bar.hidden = true;
    buttons.forEach((x) => { x.disabled = false; });
  };
  const same = i && i.fw === d.bundled;
  buttons.push(
    h("button", { className: same ? "" : "main", disabled: !i || !d.bundled, onclick: () => run("bundled") }, same ? "Send again" : `Update to ${d.bundled}`),
    h("button", { disabled: !i, onclick: () => file.click() }, "Send a file"),
    h("button", { disabled: !d.uart.length, onclick: () => run("install") }, "Full install"));
  dialog("Board", [
    h("div.block", {}, h("h2", {}, "Connection"), h("p", {}, i ? `Connected on ${d.port}, through the ${i.link === "usb" ? "USB" : "UART"} port.` : d.error || "Looking for the board…"),
      i && h("p.soft", {}, i.usbKeys ? "Shortcuts are typed by the board itself, so they work even when this app is closed."
        : "Shortcuts are typed by this app. To let the board type them itself, use the USB-C port marked USB.")),
    h("div.block", {}, h("h2", {}, "Firmware"), h("p", {}, i ? `The board has ${i.fw}. This app includes ${d.bundled || "none"}.` : `This app includes ${d.bundled || "no firmware"}.`),
      h("div.row", { style: { margin: "10px 0" } }, buttons), file, bar, msg,
      h("p.soft", {}, "Full install is for a new or stuck board. It needs the UART port, and your buttons are sent again afterwards.")),
    i && h("div.block", {}, h("h2", {}, "Knobs"), h("p", {}, i.knobs ? "Connected." : i.knobs === undefined ? "Update the firmware to use knobs."
      : "None found. The knob board plugs into the socket marked I2C. Its wires go VCC to VIN, GND to –, SDA to D and SCL to C.")),
    h("div.block", {}, h("h2", {}, "Screen"), h("div.row", {},
      h("button", { disabled: !i, onclick: guard(async () => { shot.src = URL.createObjectURL(await api("shot")); shot.hidden = false; }) }, "Show what's on the board"),
      h("button", { disabled: !i, onclick: guard(() => api("sync", {}).then(() => toast("The board is up to date."))) }, "Send buttons now")), shot),
  ]);
};
function logRow(r) { return h("div", {}, h("span.soft", {}, r.at), h("span", { className: r.bad ? "bad" : "" }, r.text)); }
$("openlog").onclick = () => dialog("Activity", h("div.log", { id: "log" }, S.log.length ? S.log.map(logRow).reverse() : h("p.soft", {}, "Button presses and errors show up here.")));

/* ---- Status and live events ---- */
let sending = null;
function drawStatus() {
  const d = S.device, el = $("status");
  el.className = d.connected ? "on" : "";
  const state = { sending: sending === null ? "sending buttons" : `sending buttons, ${Math.round(sending * 100)}%`, failed: "buttons not sent", done: "up to date", idle: "" }[d.sync];
  el.textContent = d.connected ? `Board connected${state ? ", " + state : ""}` : d.error || "Looking for the board…";
  el.title = el.textContent;
  $("send").hidden = !d.connected || (P.settings.autoSync && d.sync !== "failed");
}
$("send").onclick = guard(async () => { await flush(); await api("sync", {}); });
$("undo").onclick = () => travel(undoStack, redoStack);
$("redo").onclick = () => travel(redoStack, undoStack);
function listen() {
  const es = new EventSource("/api/events?t=" + encodeURIComponent(TOKEN));
  es.onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.kind === "device") { const had = S.device.info?.knobs; S.device = e.device; if (e.device.sync !== "sending") sending = null; drawStatus(); drawPages();
      if (knob !== null && had !== e.device.info?.knobs && !$("inspector").contains(document.activeElement)) drawInspector(); }
    else if (e.kind === "progress") { if (e.what === "layout") { sending = e.value; drawStatus(); } else if (bar) bar.value = e.value; }
    else if (e.kind === "press") flash(e.page, e.slot);
    else if (e.kind === "looks") { S.looks = e.looks; if (!document.hidden) drawDeck(); }
    else if (e.kind === "obs") { S.obs = e.obs; obsBlock.draw?.(); }
    else if (e.kind === "record") recording?.(e);
    else if (e.kind === "knob") turnKnob(e.knob, e.turn, e.dials);
    else if (e.kind === "dials") setDials(e.dials);
    else if (e.kind === "page") {
      if (S.device.info) S.device.info.page = e.page;
      const i = P.pages.findIndex((p) => p.id === e.page);
      if (i >= 0 && i !== page && slot === null && knob === null && !$("dialog").open) pickPage(i, false); else drawPages();
    } else if (e.kind === "log") { S.log.push(e.row); if (S.log.length > 100) S.log.shift(); $("log")?.prepend(logRow(e.row)); if (e.row.bad) toast(e.row.text); }
  };
  es.onerror = () => { S.device = { ...S.device, connected: false, info: null, error: "Deckhand isn't running. Start it again." }; drawStatus(); };
  es.onopen = async () => { try { const now = await api("state"); S.device = now.device; S.looks = now.looks; S.obs = now.obs; drawStatus(); drawPages(); drawDeck(); setDials(now.dials); } catch { /* retried by the browser */ } };
}
document.onvisibilitychange = () => { if (P && !document.hidden) drawDeck(); };
document.onkeydown = (e) => {
  if (e.target.matches("input, textarea, select") || $("dialog").open) return;
  const k = e.key.toLowerCase();
  if (e.ctrlKey && k === "z" && !e.shiftKey) travel(undoStack, redoStack);
  else if (e.ctrlKey && (k === "y" || (k === "z" && e.shiftKey))) travel(redoStack, undoStack);
  else if (e.ctrlKey && k === "c" && btn()) { clip = clone(btn()); toast("Button copied."); }
  else if (e.ctrlKey && k === "v" && clip) {
    const to = slot !== null && !btn()?.label && !btn()?.icon ? slot : slots().find((n) => !cur().buttons[n]);
    if (to === undefined) return toast("This page is full.");
    edit(() => { cur().buttons[to] = clone(clip); }); slot = to; knob = null; drawDeck(); drawInspector();
  } else if (k === "delete") removeButton();
  else if (k === "escape") { slot = knob = null; drawDeck(); drawInspector(); }
  else return;
  e.preventDefault();
};
$("stage").onclick = (e) => { if (e.target === $("stage")) { slot = knob = null; drawDeck(); drawInspector(); } };
window.onbeforeunload = () => { if (saveTimer) navigator.sendBeacon("/api/profile?t=" + encodeURIComponent(TOKEN), JSON.stringify(P)); };

(async () => {
  try { S = await api("state"); } catch (e) { document.body.replaceChildren(h("p", { style: { padding: "40px" } }, e.message)); return; }
  P = S.profile;
  if (S.notice) { $("notice").textContent = S.notice; $("notice").hidden = false; }
  page = Math.max(0, P.pages.findIndex((p) => p.id === S.device.info?.page));
  drawPages(); drawDeck(); drawInspector(); drawStatus(); drawHistory(); listen();
})();
