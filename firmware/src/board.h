// Hardware layer: display, backlight, touch.
#pragma once
#include <Adafruit_GFX.h>
#include <Arduino.h>

#define FW_VERSION "1.2.0"

constexpr int SCREEN_W = 800;
constexpr int SCREEN_H = 480;

constexpr uint16_t rgb(uint8_t r, uint8_t g, uint8_t b) {
  return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3);
}

// Draws straight into the picture on the display, or into the next one while a Frame exists. `flip` turns the picture 180 degrees.
class Screen : public Adafruit_GFX {
 public:
  Screen() : Adafruit_GFX(SCREEN_W, SCREEN_H) {}
  uint16_t *fb = nullptr;
  bool flip = false;

  void drawPixel(int16_t x, int16_t y, uint16_t c) override;
  void fillRect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t c) override;
  void fillScreen(uint16_t c) override { fillRect(0, 0, SCREEN_W, SCREEN_H, c); }
  void drawFastHLine(int16_t x, int16_t y, int16_t w, uint16_t c) override { fillRect(x, y, w, 1, c); }
  void drawFastVLine(int16_t x, int16_t y, int16_t h, uint16_t c) override { fillRect(x, y, 1, h, c); }
  void blit(int x, int y, int w, int h, const uint16_t *px);
  // The tile shrunk to `percent` about its center and darkened, over `bg`.
  void blitPressed(int x, int y, int w, int h, const uint16_t *px, uint16_t bg, int percent = 92);
  void centered(const char *text, int cy, const GFXfont *font, uint16_t color);
};

extern Screen screen;

// While one exists, drawing goes to a hidden picture, which must be drawn in full.
// At its end the display changes to that picture in one step, so nobody sees it being drawn.
struct Frame {
  Frame();
  ~Frame();
};

bool boardBegin();            // false if the display could not start
void backlight(bool on);
void displayHealth(uint32_t &shown, uint32_t &bad);  // pictures sent, and those cut short
void displayResync();         // call after flash writes, which can shift the picture
bool touchRead(int &x, int &y);  // current finger state, in screen coordinates
String i2cScan();
bool touchPresent();
