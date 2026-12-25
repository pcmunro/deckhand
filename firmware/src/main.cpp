// Deckhand: a touch macro pad. The PC app draws the buttons; this firmware shows them,
// sends keystrokes over USB, and tells the PC app about anything it can't do alone.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <FS.h>
#include <Fonts/FreeSans12pt7b.h>
#include <Fonts/FreeSansBold24pt7b.h>
#include <LittleFS.h>
#include <USB.h>
#include <USBCDC.h>
#include <USBHIDConsumerControl.h>
#include <USBHIDKeyboard.h>
#include <Update.h>
#include <esp_heap_caps.h>
#include <esp_rom_crc.h>

#include "board.h"
#include "knobs.h"
#include "layout.h"

constexpr uint32_t UART_BAUD = 921600;
constexpr size_t CHUNK = 4096;
constexpr int BAR_Y = 464;  // page dots live below the tiles
constexpr uint32_t HOLD_MS = 500, HOST_TIMEOUT_MS = 6000;
constexpr int SWIPE_PX = 90;
const uint16_t C_BG = rgb(11, 14, 20), C_TEXT = rgb(236, 239, 244), C_DIM = rgb(130, 140, 155),
               C_ACCENT = rgb(255, 122, 69), C_ERR = rgb(255, 80, 80);

USBCDC UsbSerial;
USBHID Hid;
USBHIDKeyboard Keyboard;
USBHIDConsumerControl Media;
Layout layout;

int curPage = 0;
String keepPage;  // the page to come back to when a new layout is loaded
bool asleep = false;
uint32_t lastActivity = 0;

struct {
  bool down = false, swallow = false, swiping = false, used = false;
  int x0, y0, x, y, tile = -1;  // tile: an index into the page the finger landed on
  uint32_t since;
} touch;

// ---- Serial link: JSON lines both ways, plus raw bytes after a "data" command ----
struct Link {
  Stream *io;
  const char *name;
  char line[1024];
  size_t n = 0;
  bool overflow = false;
  // Pending raw chunk
  bool look = false;  // it is part of a new look for one button, not of a transfer
  size_t want = 0, got = 0, off = 0;
  uint32_t crc = 0, id = 0, rawSince = 0;
  Link(Stream *s, const char *nm) : io(s), name(nm) {}
};
Link links[] = {{&Serial, "uart"}, {&UsbSerial, "usb"}};
Link *host = nullptr;
uint32_t lastHost = 0;
bool hostShown = false;
uint8_t *chunk = nullptr;

struct Transfer {
  enum { None, LayoutFile, Firmware } kind = None;
  size_t size = 0, done = 0;
  uint32_t crc = 0, run = 0, last = 0, started = 0;
  bool shown = false;  // progress is on screen: always for firmware, for layouts only when slow
  uint8_t *buf = nullptr;
  Link *from = nullptr;
} xfer;

bool hostAlive() { return host && millis() - lastHost < HOST_TIMEOUT_MS; }

// For testing without a USB cable: what would be typed is written down instead.
struct Typed { uint32_t at; uint8_t mods, keys[6]; uint16_t code; };
constexpr int TYPED_MAX = 120;
volatile bool fakeKeys = false;
Typed typed[TYPED_MAX];
volatile int typedCount = 0;

bool usbReady() { return fakeKeys || Hid.ready(); }

void send(Link *l, JsonDocument &d) {
  if (!l) return;
  String s;
  serializeJson(d, s);
  s += '\n';
  l->io->write((const uint8_t *)s.c_str(), s.length());
}
void reply(Link *l, uint32_t id, const String &err = "") {
  JsonDocument d;
  d["id"] = id;
  d["ok"] = err.isEmpty();
  if (!err.isEmpty()) d["err"] = err;
  send(l, d);
}

// ---- Screens ----
void drawBar() {
  if (layout.pages.empty()) return;
  uint16_t bg = layout.pages[curPage].bg;
  screen.fillRect(0, BAR_Y, SCREEN_W, SCREEN_H - BAR_Y, bg);
  int n = layout.pages.size();
  if (n > 1 && n <= 30)
    for (int i = 0; i < n; i++)
      screen.fillCircle(SCREEN_W / 2 - (n - 1) * 9 + i * 18, BAR_Y + 7, i == curPage ? 4 : 2, i == curPage ? C_TEXT : C_DIM);
  hostShown = hostAlive();
  if (!hostShown) screen.fillCircle(SCREEN_W - 14, BAR_Y + 7, 3, C_ERR);
}

void drawTile(int i, bool pressed = false) {
  Page &p = layout.pages[curPage];
  Tile &t = p.tiles[i];
  const uint16_t *px = layout.pixels(curPage, t);
  if (!px) screen.fillRect(t.x, t.y, t.w, t.h, C_DIM);
  else if (pressed) screen.blitPressed(t.x, t.y, t.w, t.h, px, p.bg);
  else screen.blit(t.x, t.y, t.w, t.h, px);
}

void drawSplash() {
  Frame frame;
  screen.fillScreen(C_BG);
  for (int r = 0; r < 2; r++)
    for (int c = 0; c < 3; c++)
      screen.fillRoundRect(346 + c * 38, 118 + r * 38, 32, 32, 7, (r == 0 && c == 2) ? C_ACCENT : rgb(45, 53, 68));
  screen.centered("Deckhand", 240, &FreeSansBold24pt7b, C_TEXT);
  screen.centered("Open the Deckhand app on your PC to set up buttons", 300, &FreeSans12pt7b, C_DIM);
  screen.centered("Firmware " FW_VERSION, 440, &FreeSans12pt7b, rgb(70, 78, 92));
}

void drawPage() {
  if (layout.pages.empty()) return drawSplash();
  curPage = constrain(curPage, 0, (int)layout.pages.size() - 1);
  Page &p = layout.pages[curPage];
  for (Tile &t : p.tiles) layout.pixels(curPage, t);  // decode first, so the page appears at once
  Frame frame;
  screen.fillRect(0, 0, SCREEN_W, BAR_Y, p.bg);
  for (int i = 0; i < (int)p.tiles.size(); i++) drawTile(i);
  drawBar();
}

void drawProgress(const char *title, size_t done, size_t total, bool first) {
  if (first) {
    Frame frame;
    screen.fillScreen(C_BG);
    screen.centered(title, 200, &FreeSansBold24pt7b, C_TEXT);
    screen.centered("Keep the board plugged in", 330, &FreeSans12pt7b, C_DIM);
    screen.fillRoundRect(200, 260, 400, 14, 7, rgb(45, 53, 68));
  }
  int w = total ? (int)(400.0f * done / total) : 0;
  if (w >= 14) screen.fillRoundRect(200, 260, w, 14, 7, C_ACCENT);
}

void setAsleep(bool s) {
  if (!s) lastActivity = millis();
  if (s == asleep) return;
  asleep = s;
  backlight(!s);
}

void goPage(int p, bool tell = true) {
  int n = layout.pages.size();
  if (!n) return;
  p = (p % n + n) % n;
  if (p != curPage) {
    curPage = p;
    touch.swallow = true;  // a finger still down belongs to the page that is gone
    drawPage();
  }
  if (tell && hostAlive()) {
    JsonDocument d;
    d["evt"] = "page";
    d["page"] = layout.pages[curPage].id;
    send(host, d);
  }
}

// ---- Typing ----
// Keystrokes run in their own task, so a long macro never holds up the screen, the knobs or the PC link.
struct Job {
  std::vector<Step> steps;
  int times;
  bool quick;
  int owner;
};
QueueHandle_t jobs;
volatile int typingFor = -1;  // the button whose steps are running now
volatile bool stopTyping = false;

void holdKeys(uint8_t mods, const uint8_t *keys, uint16_t media = 0) {
  if (fakeKeys) {
    if (typedCount >= TYPED_MAX) return;
    Typed &t = typed[typedCount];
    t.at = millis();
    t.mods = mods;
    memcpy(t.keys, keys, 6);
    t.code = media;
    typedCount = typedCount + 1;
    return;
  }
  KeyReport r = {};
  r.modifiers = mods;
  memcpy(r.keys, keys, 6);
  Keyboard.sendReport(&r);
}

const uint8_t NO_KEYS[6] = {0};

void rest(uint32_t ms) {
  for (const uint32_t from = millis(); !stopTyping && millis() - from < ms;) delay(min<uint32_t>(10, ms - (millis() - from)));
}

// `quick` is for knobs, where a slow keystroke would lag behind the hand.
void runStep(const Step &s, bool quick) {
  const int downMs = quick ? 8 : 25, upMs = quick ? 6 : 15;
  switch (s.type) {
    case StepType::Key:
      holdKeys(s.mods, s.keys);
      delay(downMs);
      holdKeys(0, NO_KEYS);
      delay(upMs);
      break;
    case StepType::Report:
      rest(s.code);
      if (!stopTyping) holdKeys(s.mods, s.keys);
      break;
    case StepType::Media:
      if (fakeKeys) {
        holdKeys(0, NO_KEYS, s.code);
      } else {
        Media.press(s.code);
        delay(downMs);
        Media.release();
      }
      delay(upMs);
      break;
    case StepType::Text:
      if (!fakeKeys) Keyboard.print(s.text);
      break;
    case StepType::Wait:
      rest(s.code);
      break;
    default:
      break;
  }
}

void typist(void *) {
  for (Job *j;;) {
    if (xQueueReceive(jobs, &j, portMAX_DELAY) != pdTRUE) continue;
    stopTyping = false;
    typingFor = j->owner;
    bool held = false;
    for (int i = 0; i < j->times && !stopTyping; i++)
      for (const Step &s : j->steps) {
        if (stopTyping) break;
        held |= s.type == StepType::Report;
        runStep(s, j->quick);
      }
    if (held) holdKeys(0, NO_KEYS);  // a macro never leaves a key down
    typingFor = -1;
    delete j;
  }
}

// ---- Actions ----

// Runs `steps` here or hands them to the PC app by sending it `d`. Calls `cannot` if neither can do them.
// `steps` is a copy, because a page step can change what the caller was looking at.
template <class F>
void perform(const std::vector<Step> steps, JsonDocument &d, int times, bool quick, int owner, F cannot) {
  bool any = false, needHost = false;
  for (const Step &s : steps) {
    if (s.type == StepType::Page) continue;
    any = true;
    if (s.type == StepType::Host) needHost = true;
  }
  bool here = any && !needHost && usbReady();
  if (hostAlive()) {
    d["page"] = layout.pages[curPage].id;
    d["done"] = here || !any;  // false: the PC app has to do it
    send(host, d);
  } else if (any && !here) {
    cannot();
  }
  if (here) {
    Job *j = new Job{steps, times, quick, owner};
    if (xQueueSend(jobs, &j, 0) != pdTRUE) delete j;
  }
  for (const Step &s : steps)
    if (s.type == StepType::Page) goPage(s.rel ? curPage + s.page * times : s.page);
}

void fire(int tileIdx, bool hold) {
  Tile &t = layout.pages[curPage].tiles[tileIdx];
  const int owner = curPage * 100 + t.slot;
  if (typingFor == owner) {  // pressing a button again stops the macro it started
    stopTyping = true;
    return;
  }
  JsonDocument d;
  d["evt"] = "press";
  d["slot"] = t.slot;
  d["kind"] = hold ? "hold" : "tap";
  perform(hold ? t.hold : t.tap, d, 1, false, owner, [&] {
    for (int k = 0; k < 4; k++) screen.drawRoundRect(t.x + k, t.y + k, t.w - 2 * k, t.h - 2 * k, 14, C_ERR);
    delay(350);
    drawTile(tileIdx);
  });
}

// ---- Touch ----
struct {
  int x = 0, y = 0, x2 = 0, y2 = 0;
  uint32_t from = 0, until = 0;
} fake;  // "tap" command: a finger simulated over the link, for testing

int tileAt(int x, int y) {
  if (layout.pages.empty()) return -1;
  auto &ts = layout.pages[curPage].tiles;
  for (int i = 0; i < (int)ts.size(); i++)
    if (x >= ts[i].x && x < ts[i].x + ts[i].w && y >= ts[i].y && y < ts[i].y + ts[i].h) return i;
  return -1;
}

void touchLoop() {
  int x = 0, y = 0;
  bool d = touchRead(x, y);
  if (!d && fake.until && (int32_t)(fake.until - millis()) > 0) {
    d = true;
    float f = (float)(millis() - fake.from) / (fake.until - fake.from);
    x = fake.x + (fake.x2 - fake.x) * f;
    y = fake.y + (fake.y2 - fake.y) * f;
  }
  if (xfer.kind != Transfer::None) {
    touch.down = d;
    touch.swallow = true;  // a finger already down when a transfer ends does nothing
    return;
  }

  if (d && !touch.down) {
    touch.down = true;
    touch.swiping = touch.used = false;
    touch.x0 = touch.x = x;
    touch.y0 = touch.y = y;
    touch.since = millis();
    touch.swallow = asleep;  // the touch that wakes the screen does nothing else
    touch.tile = -1;
    setAsleep(false);
    if (!touch.swallow && (touch.tile = tileAt(x, y)) >= 0) drawTile(touch.tile, true);
    return;
  }
  if (d) {
    lastActivity = millis();
    touch.x = x;
    touch.y = y;
    if (touch.swallow || touch.used) return;
    if (!touch.swiping && (abs(x - touch.x0) > 40 || abs(y - touch.y0) > 40)) {
      touch.swiping = true;
      if (touch.tile >= 0) drawTile(touch.tile);
    }
    if (!touch.swiping && touch.tile >= 0 && millis() - touch.since >= HOLD_MS &&
        !layout.pages[curPage].tiles[touch.tile].hold.empty()) {
      touch.used = true;
      drawTile(touch.tile);
      fire(touch.tile, true);
    }
    return;
  }
  if (!touch.down) return;
  touch.down = false;
  if (touch.swallow || touch.used) return;
  int dx = touch.x - touch.x0;
  if (touch.swiping) {
    if (layout.swipe && layout.pages.size() > 1 && abs(dx) > SWIPE_PX && abs(dx) > 2 * abs(touch.y - touch.y0))
      goPage(curPage + (dx < 0 ? 1 : -1));
  } else if (touch.tile >= 0) {
    drawTile(touch.tile);
    fire(touch.tile, false);
  }
}

// ---- Knobs ----
constexpr int MAX_TURN = 15;  // more than this at once means the board was busy: don't overshoot
struct {
  bool down = false, used = false;
  uint32_t since = 0, markUntil = 0;
} knobs[KNOBS];

// A short line at the bottom of the screen, above the knob being used.
void markKnob(int i, uint16_t color, uint32_t ms) {
  screen.fillRect(SCREEN_W / 2 + (2 * i - (KNOBS - 1)) * 80 - 28, SCREEN_H - 4, 56, 4, color);
  knobs[i].markUntil = ms ? (millis() + ms) | 1 : 0;
}

const Knob &knobSetup(int i) {
  static const Knob none;
  const std::map<int, Knob> &here = layout.pages[curPage].knobs, &all = layout.knobs;
  auto own = here.find(i);
  if (own != here.end()) return own->second;
  auto usual = all.find(i);
  return usual != all.end() ? usual->second : none;
}

void fireKnob(int i, const char *kind, std::vector<Step> Knob::*which, int times = 1) {
  const Knob &k = knobSetup(i);
  for (const Step &s : k.*which)
    if (s.type == StepType::Wait) times = 1;
  JsonDocument d;
  d["evt"] = "knob";
  d["knob"] = i;
  d["kind"] = kind;
  d["n"] = times;
  bool ok = true;
  perform(k.*which, d, times, true, -2, [&] { ok = false; });
  markKnob(i, ok ? C_ACCENT : C_ERR, ok ? 200 : 500);
}

void knobLoop() {
  KnobState now[KNOBS];
  if (!knobsRead(now)) return;
  bool idle = xfer.kind == Transfer::None && !layout.pages.empty();
  for (int n = 0; n < KNOBS; n++) {
    const int i = layout.knobMirror != layout.flip ? KNOBS - 1 - n : n;
    auto &k = knobs[i];
    const bool down = now[n].down, fresh = down && !k.down, up = !down && k.down;
    k.down = down;
    if (!idle) {
      k.used = true;  // a press that began during a transfer does nothing
      continue;
    }
    // Unlike a touch, a knob acts even while the screen is off: you can feel which one it is.
    if (fresh || now[n].turned) setAsleep(false);
    if (fresh) {
      k.since = millis();
      if ((k.used = knobSetup(i).hold.empty())) fireKnob(i, "press", &Knob::press);
    } else if (down && !k.used && millis() - k.since >= HOLD_MS) {
      k.used = true;
      fireKnob(i, "hold", &Knob::hold);
    } else if (up && !k.used) {
      fireKnob(i, "press", &Knob::press);
    }
    // Pressing often nudges the knob, so turns don't count while it is down.
    int turned = down ? 0 : layout.knobReverse ? -now[n].turned : now[n].turned;
    if (turned) fireKnob(i, turned > 0 ? "right" : "left", turned > 0 ? &Knob::right : &Knob::left, min(abs(turned), MAX_TURN));
  }
}

// ---- Transfers ----
void showKeptPage() {
  curPage = 0;
  for (int i = 0; i < (int)layout.pages.size(); i++)
    if (layout.pages[i].id == keepPage) curPage = i;
  screen.flip = layout.flip;
}

void reloadLayout() {
  String err;
  if (layout.pages.empty() && layout.loadFile(err)) showKeptPage();
}

void endTransfer() {
  if (xfer.kind == Transfer::Firmware && Update.isRunning()) Update.abort();
  heap_caps_free(xfer.buf);
  xfer = Transfer();
  reloadLayout();
}

void showProgress() {
  bool fw = xfer.kind == Transfer::Firmware;
  if (!xfer.shown && !fw && millis() - xfer.started < 1200) return;
  drawProgress(fw ? "Updating firmware" : "Loading buttons", xfer.done, xfer.size, !xfer.shown);
  xfer.shown = true;
}

String beginTransfer(Link *l, const String &kind, size_t size, uint32_t crc) {
  if (xfer.kind != Transfer::None) endTransfer();
  if (!size) return "nothing to send";
  if (kind == "layout") {
    if (size > 4 * 1024 * 1024) return "layout is larger than 4 MB";
    keepPage = layout.pages.empty() ? "" : layout.pages[curPage].id;
    // Two large layouts don't fit in memory together. Drop drawn tiles first, then the old layout:
    // it is still in storage, and endTransfer() loads it again if this one fails.
    for (int tries = 0; !(xfer.buf = (uint8_t *)heap_caps_malloc(size, MALLOC_CAP_SPIRAM)); tries++) {
      if (tries == 0) layout.dropPixels(-1), layout.dropLooks();
      else if (tries == 1) layout.clear();
      else break;
    }
    if (!xfer.buf) {
      reloadLayout();
      return "not enough memory for this layout";
    }
    xfer.kind = Transfer::LayoutFile;
  } else if (kind == "firmware") {
    if (!Update.begin(size, U_FLASH)) return String("update: ") + Update.errorString();
    xfer.kind = Transfer::Firmware;
  } else {
    return "unknown transfer";
  }
  xfer.size = size;
  xfer.crc = crc;
  xfer.from = l;
  xfer.last = xfer.started = millis();
  if (touch.down && touch.tile >= 0 && !layout.pages.empty()) drawTile(touch.tile);
  touch.swallow = true;
  setAsleep(false);
  showProgress();
  return "";
}

String takeChunk(Link *l, const uint8_t *p, size_t len, size_t off) {
  if (xfer.kind == Transfer::None || xfer.from != l) return "no transfer running";
  if (off + len == xfer.done) return "";  // a retry of a chunk already stored
  if (off != xfer.done || len > xfer.size - xfer.done) return "chunk out of order";
  if (xfer.kind == Transfer::LayoutFile) {
    memcpy(xfer.buf + off, p, len);
  } else {
    if (off == 0 && p[0] != 0xE9) return "this is not an ESP32 firmware file";
    if (Update.write((uint8_t *)p, len) != len) return String("update: ") + Update.errorString();
  }
  xfer.run = esp_rom_crc32_le(xfer.run, p, len);
  xfer.done += len;
  xfer.last = millis();
  showProgress();
  return "";
}

// ---- Live looks: a new picture for one button, kept until the PC app changes it or goes away ----
struct {
  String page;
  int slot = 0;
  size_t size = 0, done = 0;
  uint8_t *buf = nullptr;
} look;

Tile *findTile(const String &page, int slot, int &p, int &i) {
  for (p = 0; p < (int)layout.pages.size(); p++)
    if (layout.pages[p].id == page)
      for (i = 0; i < (int)layout.pages[p].tiles.size(); i++)
        if (layout.pages[p].tiles[i].slot == slot) return &layout.pages[p].tiles[i];
  return nullptr;
}

void redrawTile(int page, int i) {
  if (page != curPage || xfer.kind != Transfer::None) return;
  drawTile(i, touch.down && !touch.swallow && !touch.swiping && !touch.used && touch.tile == i);
}

String startLook(const String &page, int slot, size_t size) {
  heap_caps_free(look.buf);
  look.buf = nullptr;
  if (size > 512 * 1024) return "picture is too large";
  look.page = page;
  look.slot = slot;
  look.size = size;
  look.done = 0;
  look.buf = (uint8_t *)heap_caps_malloc(size, MALLOC_CAP_SPIRAM);
  return look.buf ? "" : "not enough memory";
}

String takeLook(const uint8_t *p, size_t len, size_t off) {
  if (!look.buf || xfer.kind != Transfer::None) return "no picture expected";
  if (off + len == look.done) return "";  // a retry of a chunk already stored
  if (off != look.done || len > look.size - look.done) return "chunk out of order";
  memcpy(look.buf + off, p, len);
  look.done += len;
  if (look.done < look.size) return "";
  int page, i;
  Tile *t = findTile(look.page, look.slot, page, i);
  bool ok = t && layout.setLook(*t, look.buf, look.size);
  heap_caps_free(look.buf);
  look.buf = nullptr;
  if (!t) return "no such button";
  redrawTile(page, i);
  return ok ? "" : "the picture is damaged";
}

String finishTransfer() {
  if (xfer.kind == Transfer::None) return "no transfer running";
  if (xfer.done != xfer.size) return "transfer is incomplete";
  if (xfer.run != xfer.crc) return "checksum mismatch";
  if (xfer.kind == Transfer::Firmware) return Update.end(true) ? "" : String("update: ") + Update.errorString();
  String err;
  if (!layout.load(xfer.buf, xfer.size, err)) return err;
  const uint8_t *blob = xfer.buf;
  xfer.buf = nullptr;  // the layout owns it now
  showKeptPage();
  layout.saveFile(blob, xfer.size, err);
  displayResync();
  return err;
}

void sendScreenshot(Link *l, uint32_t id) {
  // Run-length coded: pairs of (count, RGB565 color).
  auto walk = [&](auto &&emit) {
    const uint16_t *f = screen.fb;
    const size_t n = SCREEN_W * SCREEN_H;
    for (size_t i = 0; i < n;) {
      size_t at = screen.flip ? n - 1 - i : i;
      uint16_t c = f[at], run = 1;
      while (i + run < n && run < 65535 && f[screen.flip ? n - 1 - i - run : i + run] == c) run++;
      emit(run, c);
      i += run;
    }
  };
  uint32_t pairs = 0;
  walk([&](uint16_t, uint16_t) { pairs++; });
  JsonDocument d;
  d["id"] = id;
  d["ok"] = true;
  d["raw"] = pairs * 4;
  send(l, d);
  uint16_t buf[256];
  size_t n = 0;
  walk([&](uint16_t run, uint16_t c) {
    buf[n++] = run;
    buf[n++] = c;
    if (n == 256) {
      l->io->write((uint8_t *)buf, n * 2);
      n = 0;
    }
  });
  if (n) l->io->write((uint8_t *)buf, n * 2);
}

void hello(Link *l, uint32_t id) {
  JsonDocument d;
  d["id"] = id;
  d["ok"] = true;
  d["app"] = "deckhand";
  d["proto"] = 1;
  d["fw"] = FW_VERSION;
  d["link"] = l->name;
  d["usbKeys"] = usbReady();
  d["touch"] = touchPresent();
  d["knobs"] = knobsPresent();
  d["layout"] = layout.crc;
  d["pages"] = layout.pages.size();
  d["page"] = layout.pages.empty() ? "" : layout.pages[curPage].id;
  d["psram"] = ESP.getFreePsram();
  d["heap"] = ESP.getFreeHeap();
  d["mac"] = String((uint32_t)(ESP.getEfuseMac() >> 24), HEX);
  send(l, d);
}

void expect(Link *l, uint32_t id, size_t len, size_t off, uint32_t crc) {
  l->id = id;
  l->want = len;
  l->got = 0;
  l->off = off;
  l->crc = crc;
  l->rawSince = millis();
}

void command(Link *l, const char *text) {
  JsonDocument q;
  if (deserializeJson(q, text)) return;  // noise on the line
  const String cmd = q["cmd"] | "";
  uint32_t id = q["id"] | 0u;
  host = l;
  lastHost = millis();
  if (cmd == "ping") {
    JsonDocument d;
    d["id"] = id;
    d["ok"] = true;
    d["usbKeys"] = usbReady();
    d["knobs"] = knobsPresent();
    d["looks"] = layout.looks();
    send(l, d);
  } else if (cmd == "hello") {
    hello(l, id);
  } else if (cmd == "begin") {
    reply(l, id, beginTransfer(l, q["kind"] | "", q["size"] | 0u, q["crc"] | 0u));
  } else if (cmd == "data") {
    size_t len = q["len"] | 0u;
    if (!len || len > CHUNK) return reply(l, id, "bad chunk size");
    l->look = false;
    expect(l, id, len, q["off"] | 0u, q["crc"] | 0u);
  } else if (cmd == "look") {  // the first piece names the button and the full size, all others only their place
    size_t len = q["len"] | 0u;
    if (q["size"].is<unsigned>()) {
      if (!len) {  // nothing to show: back to the stored picture
        int page, i;
        Tile *t = findTile(q["page"] | "", q["slot"] | 0, page, i);
        if (t && t->look) {
          heap_caps_free(t->look);
          t->look = nullptr;
          redrawTile(page, i);
        }
        return reply(l, id, t ? "" : "no such button");
      }
      String err = xfer.kind != Transfer::None ? "busy" : startLook(q["page"] | "", q["slot"] | 0, q["size"]);
      if (!err.isEmpty()) look.size = 0;  // its bytes follow all the same and are thrown away
    }
    if (!len || len > CHUNK) return reply(l, id, "bad chunk size");
    l->look = true;
    expect(l, id, len, q["off"] | 0u, q["crc"] | 0u);
  } else if (cmd == "end") {
    bool fw = xfer.kind == Transfer::Firmware;
    String err = finishTransfer();
    reply(l, id, err);
    if (fw && err.isEmpty()) {
      Serial.flush();
      delay(300);
      ESP.restart();
    }
    endTransfer();
    drawPage();
  } else if (cmd == "abort") {
    endTransfer();
    drawPage();
    reply(l, id);
  } else if (cmd == "page") {
    String want = q["page"] | "";
    String err = "no such page";
    for (int i = 0; i < (int)layout.pages.size(); i++)
      if (layout.pages[i].id == want) {
        goPage(i, false);
        err = "";
        break;
      }
    reply(l, id, err);
  } else if (cmd == "shot") {
    sendScreenshot(l, id);
  } else if (cmd == "tap") {
    fake.x = q["x"] | 0;
    fake.y = q["y"] | 0;
    fake.x2 = q["x2"] | fake.x;
    fake.y2 = q["y2"] | fake.y;
    fake.from = millis();
    fake.until = fake.from + max(20, q["ms"] | 80);
    reply(l, id);
  } else if (cmd == "knob") {  // a pretend knob board, for testing: switch it on, then turn or press
    int i = q["i"] | 0;
    if (i < 0 || i >= KNOBS) return reply(l, id, "no such knob");
    if (q["fake"].is<bool>()) knobsFake(q["fake"]);
    if (q["turn"].is<int>()) knobsFakeTurn(i, q["turn"]);
    if (q["ms"].is<int>()) knobsFakePress(i, max(30, q["ms"].as<int>()));
    reply(l, id);
  } else if (cmd == "keys") {  // {"fake":true} starts writing down keystrokes; without it, the list so far
    if (q["fake"].is<bool>()) {
      typedCount = 0;
      fakeKeys = q["fake"].as<bool>();
    }
    JsonDocument d;
    d["id"] = id;
    d["ok"] = true;
    d["running"] = typingFor;
    JsonArray a = d["typed"].to<JsonArray>();
    for (int i = 0; i < typedCount; i++) {
      JsonArray r = a.add<JsonArray>();
      r.add(typed[i].at - typed[0].at);
      r.add(typed[i].mods);
      for (uint8_t k : typed[i].keys)
        if (k) r.add(k);
      if (typed[i].code) r.add(typed[i].code);
    }
    send(l, d);
  } else if (cmd == "sleep") {
    setAsleep(q["on"] | true);
    reply(l, id);
  } else if (cmd == "erase") {
    touch.swallow = true;
    layout.erase();
    curPage = 0;
    screen.flip = false;
    drawPage();
    displayResync();
    reply(l, id);
  } else if (cmd == "diag") {
    JsonDocument d;
    d["id"] = id;
    d["ok"] = true;
    d["i2c"] = i2cScan();
    d["fs"] = LittleFS.totalBytes();
    d["fsUsed"] = LittleFS.usedBytes();
    d["psram"] = ESP.getFreePsram();
    d["heap"] = ESP.getFreeHeap();
    d["up"] = millis();
    uint32_t shown, bad;
    displayHealth(shown, bad);
    d["frames"] = shown;
    d["badFrames"] = bad;
    send(l, d);
  } else if (cmd == "reboot") {
    reply(l, id);
    delay(200);
    ESP.restart();
  } else {
    reply(l, id, "unknown command");
  }
}

void linkLoop(Link &l) {
  while (l.io->available() > 0) {
    if (l.want) {
      int r = l.io->readBytes((char *)chunk + l.got, min<size_t>(l.want - l.got, l.io->available()));
      if (r <= 0) break;
      l.got += r;
      l.rawSince = millis();
      if (l.got == l.want) {
        size_t len = l.want;
        l.want = 0;
        lastHost = millis();
        reply(&l, l.id, esp_rom_crc32_le(0, chunk, len) != l.crc ? String("bad checksum")
                         : l.look ? takeLook(chunk, len, l.off) : takeChunk(&l, chunk, len, l.off));
      }
      continue;
    }
    char c = l.io->read();
    if (c == '\n') {
      l.line[l.n] = 0;
      if (l.n && !l.overflow && l.line[0] == '{') command(&l, l.line);
      l.n = 0;
      l.overflow = false;
    } else if (c != '\r') {
      if (l.n < sizeof(l.line) - 1) l.line[l.n++] = c;
      else l.overflow = true;
    }
  }
  if (l.want && millis() - l.rawSince > 1500) {
    l.want = 0;
    reply(&l, l.id, "timed out");
  }
}

void setup() {
  Serial.setRxBufferSize(8192);
  Serial.setTxBufferSize(4096);
  Serial.begin(UART_BAUD);
  Serial.setRxFIFOFull(32);  // the default leaves 90 us before bytes are lost, less than the display needs
  chunk = (uint8_t *)heap_caps_malloc(CHUNK, MALLOC_CAP_INTERNAL);

  // Started from core 0, so refreshing the display never delays serial data, which is handled on core 1.
  static bool display = false;
  static TaskHandle_t caller = xTaskGetCurrentTaskHandle();
  xTaskCreatePinnedToCore([](void *) { display = boardBegin(); xTaskNotifyGive(caller); vTaskDelete(nullptr); },
                          "board", 8192, nullptr, 5, nullptr, 0);
  ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
  if (!display) Serial.println("display failed to start");

  jobs = xQueueCreate(24, sizeof(Job *));
  xTaskCreatePinnedToCore(typist, "typist", 6144, nullptr, 2, nullptr, 1);
  Keyboard.begin();
  Media.begin();
  UsbSerial.setRxBufferSize(8192);
  UsbSerial.setTxTimeoutMs(100);
  UsbSerial.enableReboot(false);
  UsbSerial.begin();
  USB.productName("Deckhand");
  USB.manufacturerName("Deckhand");
  USB.begin();

  String err;
  if (LittleFS.begin(true) && layout.loadFile(err)) screen.flip = layout.flip;
  drawPage();
  displayResync();
  delay(50);
  backlight(true);
  lastActivity = millis();
  Serial.println("{\"evt\":\"ready\",\"fw\":\"" FW_VERSION "\"}");
}

void loop() {
  for (Link &l : links) linkLoop(l);
  static uint32_t lastTouch = 0;
  if (millis() - lastTouch >= 8) {
    lastTouch = millis();
    touchLoop();
  }
  static uint32_t lastKnobs = 0;
  if (millis() - lastKnobs >= (xfer.kind == Transfer::None ? 10 : 200)) {
    lastKnobs = millis();
    knobLoop();
  }
  for (int i = 0; i < KNOBS; i++)
    if (knobs[i].markUntil && (int32_t)(millis() - knobs[i].markUntil) >= 0) {
      if (xfer.kind == Transfer::None && !layout.pages.empty()) markKnob(i, layout.pages[curPage].bg, 0);
      else knobs[i].markUntil = 0;
    }
  if (xfer.kind != Transfer::None && millis() - xfer.last > 8000) {
    endTransfer();
    drawPage();
  }
  if (xfer.kind == Transfer::None && hostShown != hostAlive()) {
    // Without the PC app a clock or a mute button would show something that is no longer true.
    if (!hostAlive() && layout.dropLooks()) drawPage();
    else drawBar();
  }
  if (layout.sleepSecs && !asleep && !touch.down && xfer.kind == Transfer::None &&
      millis() - lastActivity > layout.sleepSecs * 1000)
    setAsleep(true);
  delay(1);
}
