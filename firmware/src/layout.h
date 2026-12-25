// The button layout: one binary file made by the Deckhand app.
//   "DKH1" | u32 JSON length | JSON | tile images (zlib-compressed RGB565)
#pragma once
#include <Arduino.h>

#include <map>
#include <vector>

enum class StepType : uint8_t { Key, Report, Media, Text, Wait, Page, Host };

struct Step {
  StepType type;
  uint8_t mods = 0;       // Key, Report: HID modifier bits
  uint8_t keys[6] = {0};  // Key, Report: HID usage codes. A Key is let go at once; a Report lasts until the next one
  uint16_t code = 0;      // Media: consumer usage code. Wait: milliseconds. Report: milliseconds to wait first
  int16_t page = 0;       // Page: index, or a relative move when `rel`
  bool rel = false;
  String text;            // Text
};

struct Tile {
  int16_t x, y, w, h;
  uint16_t slot;
  uint32_t off, len;
  std::vector<Step> tap, hold;
  uint16_t *px = nullptr;    // decoded on first use
  uint16_t *look = nullptr;  // what the PC app wants shown instead, such as a clock's time
};

struct Knob {
  std::vector<Step> left, right, press, hold;
};

struct Page {
  String id;
  uint16_t bg = 0;
  std::vector<Tile> tiles;
  std::map<int, Knob> knobs;  // only the knobs that differ on this page
};

struct Layout {
  std::vector<Page> pages;
  uint32_t sleepSecs = 0;  // 0 = never
  bool swipe = true;
  bool flip = false;
  std::map<int, Knob> knobs;  // by position, 0 is the leftmost
  bool knobReverse = false;   // clockwise counts as left
  bool knobMirror = false;    // the knob board is mounted the other way round
  uint32_t crc = 0;

  bool load(uint8_t *blob, size_t size, String &err);  // takes ownership of blob on success
  bool loadFile(String &err);
  bool saveFile(const uint8_t *blob, size_t size, String &err);
  void clear();
  void erase();
  const uint16_t *pixels(int page, Tile &t);
  void dropPixels(int exceptPage);
  bool setLook(Tile &t, const uint8_t *packed, size_t len);  // false if damaged or out of memory
  bool dropLooks(int onlyPage = -1);                         // back to the stored pictures; true if any changed
  int looks() const;

 private:
  uint8_t *blob_ = nullptr;
  uint32_t dataAt_ = 0;
  size_t size_ = 0;
};
