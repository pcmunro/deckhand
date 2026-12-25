#include "layout.h"

#include <ArduinoJson.h>
#include <LittleFS.h>
#include <esp_heap_caps.h>
#include <esp_rom_crc.h>
#include <miniz.h>

#include "board.h"

namespace {
constexpr char PATH[] = "/layout.bin", TMP[] = "/layout.tmp";
constexpr size_t MAX_BLOB = 4 * 1024 * 1024;

struct PsramAllocator : ArduinoJson::Allocator {
  void *allocate(size_t n) override { return heap_caps_malloc(n, MALLOC_CAP_SPIRAM); }
  void deallocate(void *p) override { heap_caps_free(p); }
  void *reallocate(void *p, size_t n) override { return heap_caps_realloc(p, n, MALLOC_CAP_SPIRAM); }
} psram;

void readSteps(JsonArrayConst a, std::vector<Step> &out) {
  for (JsonObjectConst o : a) {
    String t = o["t"] | "";
    Step s;
    if (t == "key") {
      s.type = StepType::Key;
      s.mods = o["m"] | 0;
      int i = 0;
      for (JsonVariantConst k : o["k"].as<JsonArrayConst>())
        if (i < 6) s.keys[i++] = k.as<uint8_t>();
    } else if (t == "rep") {
      s.type = StepType::Report;
      s.mods = o["m"] | 0;
      s.code = constrain(o["w"] | 0, 0, 30000);
      int i = 0;
      for (JsonVariantConst k : o["k"].as<JsonArrayConst>())
        if (i < 6) s.keys[i++] = k.as<uint8_t>();
    } else if (t == "media") {
      s.type = StepType::Media;
      s.code = o["c"] | 0;
    } else if (t == "text") {
      s.type = StepType::Text;
      s.text = o["s"] | "";
    } else if (t == "wait") {
      s.type = StepType::Wait;
      s.code = constrain(o["ms"] | 0, 0, 30000);
    } else if (t == "page") {
      s.type = StepType::Page;
      s.rel = o["n"].is<int>();
      s.page = s.rel ? (o["n"] | 0) : (o["p"] | 0);
    } else if (t == "host") {
      s.type = StepType::Host;
    } else {
      continue;
    }
    out.push_back(s);
  }
}

void readKnob(JsonObjectConst o, Knob &k) {
  readSteps(o["left"], k.left);
  readSteps(o["right"], k.right);
  readSteps(o["press"], k.press);
  readSteps(o["hold"], k.hold);
}

bool inflate(const uint8_t *in, size_t inLen, uint8_t *out, size_t outLen) {
  static tinfl_decompressor *d = (tinfl_decompressor *)heap_caps_malloc(sizeof(tinfl_decompressor), MALLOC_CAP_DEFAULT);
  if (!d) return false;
  tinfl_init(d);
  size_t inN = inLen, outN = outLen;
  tinfl_status st = tinfl_decompress(d, in, &inN, out, out, &outN,
                                     TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
  return st == TINFL_STATUS_DONE && outN == outLen;
}
}  // namespace

void Layout::dropPixels(int exceptPage) {
  for (int i = 0; i < (int)pages.size(); i++) {
    if (i == exceptPage) continue;
    for (Tile &t : pages[i].tiles) {
      heap_caps_free(t.px);
      t.px = nullptr;
    }
  }
}

bool Layout::setLook(Tile &t, const uint8_t *packed, size_t len) {
  size_t n = (size_t)t.w * t.h * 2;
  uint16_t *b = t.look ? t.look : (uint16_t *)heap_caps_malloc(n, MALLOC_CAP_SPIRAM);
  if (!b) return false;
  t.look = nullptr;
  if (!inflate(packed, len, (uint8_t *)b, n)) {
    heap_caps_free(b);
    return false;
  }
  t.look = b;
  return true;
}

bool Layout::dropLooks(int onlyPage) {
  bool any = false;
  for (int i = 0; i < (int)pages.size(); i++)
    for (Tile &t : pages[i].tiles)
      if (t.look && (onlyPage < 0 || i == onlyPage)) {
        heap_caps_free(t.look);
        t.look = nullptr;
        any = true;
      }
  return any;
}

int Layout::looks() const {
  int n = 0;
  for (const Page &p : pages)
    for (const Tile &t : p.tiles) n += t.look != nullptr;
  return n;
}

void Layout::clear() {
  dropPixels(-1);
  dropLooks();
  pages.clear();
  knobs.clear();
  heap_caps_free(blob_);
  blob_ = nullptr;
  size_ = 0;
  crc = 0;
}

void Layout::erase() {
  clear();
  LittleFS.remove(PATH);
}

bool Layout::load(uint8_t *blob, size_t size, String &err) {
  uint32_t jsonLen = 0;
  if (size < 8 || memcmp(blob, "DKH1", 4) != 0) return err = "not a layout file", false;
  memcpy(&jsonLen, blob + 4, 4);
  if (jsonLen > size - 8) return err = "layout file is cut short", false;
  JsonDocument doc(&psram);
  DeserializationError e = deserializeJson(doc, (const char *)blob + 8, jsonLen);
  if (e) return err = String("layout JSON: ") + e.c_str(), false;

  uint32_t dataAt = 8 + jsonLen;
  std::vector<Page> next;
  for (JsonObjectConst p : doc["pages"].as<JsonArrayConst>()) {
    Page pg;
    pg.id = p["id"] | "";
    pg.bg = p["bg"] | 0;
    for (JsonObjectConst o : p["tiles"].as<JsonArrayConst>()) {
      Tile t;
      t.x = o["x"] | 0;
      t.y = o["y"] | 0;
      t.w = o["w"] | 0;
      t.h = o["h"] | 0;
      t.slot = o["slot"] | 0;
      t.off = o["off"] | 0u;
      t.len = o["len"] | 0u;
      if (t.w <= 0 || t.h <= 0 || t.x < 0 || t.y < 0 || t.x + t.w > SCREEN_W || t.y + t.h > SCREEN_H)
        return err = "tile outside the screen", false;
      if (t.off > size - dataAt || t.len > size - dataAt - t.off) return err = "tile image out of range", false;
      readSteps(o["tap"], t.tap);
      readSteps(o["hold"], t.hold);
      pg.tiles.push_back(std::move(t));
    }
    for (JsonPairConst kv : p["knobs"].as<JsonObjectConst>()) readKnob(kv.value(), pg.knobs[atoi(kv.key().c_str())]);
    next.push_back(std::move(pg));
  }
  if (next.empty()) return err = "layout has no pages", false;

  clear();
  pages = std::move(next);
  sleepSecs = doc["sleep"] | 0u;
  swipe = doc["swipe"] | true;
  flip = doc["flip"] | false;
  int at = 0;
  for (JsonObjectConst k : doc["knobs"].as<JsonArrayConst>()) readKnob(k, knobs[at++]);
  knobReverse = doc["knobReverse"] | false;
  knobMirror = doc["knobMirror"] | false;
  blob_ = blob;
  size_ = size;
  dataAt_ = dataAt;
  crc = esp_rom_crc32_le(0, blob, size);
  return true;
}

bool Layout::loadFile(String &err) {
  File f = LittleFS.open(PATH, "r");
  if (!f) return err = "no layout stored", false;
  size_t n = f.size();
  uint8_t *b = n && n <= MAX_BLOB ? (uint8_t *)heap_caps_malloc(n, MALLOC_CAP_SPIRAM) : nullptr;
  bool ok = b && f.read(b, n) == n;
  f.close();
  if (!ok) err = "could not read the stored layout";
  if (ok) ok = load(b, n, err);
  if (!ok) heap_caps_free(b);
  return ok;
}

// Written under a temporary name first, so losing power midway keeps the old layout.
bool Layout::saveFile(const uint8_t *blob, size_t size, String &err) {
  File f = LittleFS.open(TMP, "w");
  if (!f) return err = "could not open storage", false;
  size_t done = 0;
  while (done < size) {
    size_t n = min<size_t>(size - done, 4096);
    if (f.write(blob + done, n) != n) break;
    done += n;
  }
  f.close();
  if (done != size) {
    LittleFS.remove(TMP);
    return err = "storage is full", false;
  }
  if (!LittleFS.rename(TMP, PATH)) return err = "could not replace the stored layout", false;
  return true;
}

const uint16_t *Layout::pixels(int page, Tile &t) {
  if (t.look) return t.look;
  if (t.px) return t.px;
  size_t n = (size_t)t.w * t.h * 2;
  uint16_t *b = (uint16_t *)heap_caps_malloc(n, MALLOC_CAP_SPIRAM);
  if (!b) {
    dropPixels(page);
    b = (uint16_t *)heap_caps_malloc(n, MALLOC_CAP_SPIRAM);
  }
  if (!b) return nullptr;
  if (!inflate(blob_ + dataAt_ + t.off, t.len, (uint8_t *)b, n)) {
    heap_caps_free(b);
    return nullptr;
  }
  return t.px = b;
}
