#include "board.h"

#include <Wire.h>
#include <esp_heap_caps.h>
#include <esp_lcd_panel_ops.h>
#include <esp_lcd_panel_rgb.h>

Screen screen;

// ---- CH422G I/O expander: its I2C "addresses" are really registers ----
namespace {
constexpr uint8_t CH422G_MODE = 0x24, CH422G_OUT = 0x38;
constexpr uint8_t EX_TP_RST = 1 << 1, EX_BACKLIGHT = 1 << 2, EX_LCD_RST = 1 << 3, EX_SD_CS = 1 << 4;
// EXIO5 stays low: that routes GPIO19/20 to the USB port instead of CAN.
uint8_t exState = 0;

void exWrite(uint8_t reg, uint8_t v) {
  Wire.beginTransmission(reg);
  Wire.write(v);
  Wire.endTransmission();
}
void exSet(uint8_t mask, bool on) {
  exState = on ? (exState | mask) : (exState & ~mask);
  exWrite(CH422G_OUT, exState);
}

constexpr int PIN_SDA = 8, PIN_SCL = 9, PIN_TP_INT = 4;
esp_lcd_panel_handle_t panel = nullptr;
uint16_t *buffers[2] = {};  // one is on the display while the next picture is drawn in the other
uint8_t gtAddr = 0;

bool gtRead(uint16_t reg, uint8_t *buf, size_t n) {
  Wire.beginTransmission(gtAddr);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)gtAddr, (int)n) != (int)n) return false;
  for (size_t i = 0; i < n; i++) buf[i] = Wire.read();
  return true;
}
void gtWrite(uint16_t reg, uint8_t v) {
  Wire.beginTransmission(gtAddr);
  Wire.write(reg >> 8);
  Wire.write(reg & 0xFF);
  Wire.write(v);
  Wire.endTransmission();
}

// Counts pictures that the panel did not get in full, so a flicker can be measured. Read by `diag`.
volatile uint32_t refreshes = 0, filled = 0, broken = 0;
SemaphoreHandle_t frameDone = nullptr;
bool onVsync(esp_lcd_panel_handle_t, const esp_lcd_rgb_panel_event_data_t *, void *) {
  static uint32_t last = 0;
  refreshes = refreshes + 1;
  if (filled == last) broken = broken + 1;
  last = filled;
  return false;
}
bool onFrameDone(esp_lcd_panel_handle_t, const esp_lcd_rgb_panel_event_data_t *, void *) {
  filled = filled + 1;
  BaseType_t woken = pdFALSE;
  xSemaphoreGiveFromISR(frameDone, &woken);
  return woken == pdTRUE;
}

bool panelBegin() {
  esp_lcd_rgb_panel_config_t c = {};
  c.clk_src = LCD_CLK_SRC_DEFAULT;
  c.timings.pclk_hz = 16000000;
  c.timings.h_res = SCREEN_W;
  c.timings.v_res = SCREEN_H;
  c.timings.hsync_pulse_width = 4;
  c.timings.hsync_back_porch = 8;
  c.timings.hsync_front_porch = 8;
  c.timings.vsync_pulse_width = 4;
  c.timings.vsync_back_porch = 8;
  c.timings.vsync_front_porch = 8;
  c.timings.flags.pclk_active_neg = 1;
  c.data_width = 16;
  c.in_color_format = LCD_COLOR_FMT_RGB565;
  c.out_color_format = LCD_COLOR_FMT_RGB565;
  c.num_fbs = 2;
  c.bounce_buffer_size_px = SCREEN_W * 20;
  c.hsync_gpio_num = GPIO_NUM_46;
  c.vsync_gpio_num = GPIO_NUM_3;
  c.de_gpio_num = GPIO_NUM_5;
  c.pclk_gpio_num = GPIO_NUM_7;
  c.disp_gpio_num = GPIO_NUM_NC;
  const int data[16] = {14, 38, 18, 17, 10,       // B3-B7
                        39, 0,  45, 48, 47, 21,   // G2-G7
                        1,  2,  42, 41, 40};      // R3-R7
  for (int i = 0; i < 16; i++) c.data_gpio_nums[i] = (gpio_num_t)data[i];
  c.flags.fb_in_psram = 1;
  if (esp_lcd_new_rgb_panel(&c, &panel) != ESP_OK) return false;
  frameDone = xSemaphoreCreateBinary();
  esp_lcd_rgb_panel_event_callbacks_t cb = {};
  cb.on_vsync = onVsync;
  cb.on_frame_buf_complete = onFrameDone;
  if (esp_lcd_rgb_panel_register_event_callbacks(panel, &cb, nullptr) != ESP_OK) return false;
  if (esp_lcd_panel_reset(panel) != ESP_OK || esp_lcd_panel_init(panel) != ESP_OK) return false;
  if (esp_lcd_rgb_panel_get_frame_buffer(panel, 2, (void **)&buffers[0], (void **)&buffers[1]) != ESP_OK) return false;
  screen.fb = buffers[0];
  return true;
}
}  // namespace

bool boardBegin() {
  Wire.begin(PIN_SDA, PIN_SCL, 400000);
  exWrite(CH422G_MODE, 0x01);  // all pins push-pull outputs
  // Backlight stays off until the first picture is drawn. INT low during reset selects touch address 0x5D.
  pinMode(PIN_TP_INT, OUTPUT);
  digitalWrite(PIN_TP_INT, LOW);
  exState = EX_SD_CS;
  exWrite(CH422G_OUT, exState);
  delay(20);
  exSet(EX_TP_RST | EX_LCD_RST, true);
  delay(60);
  pinMode(PIN_TP_INT, INPUT);
  delay(60);
  for (uint8_t a : {0x5D, 0x14}) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      gtAddr = a;
      break;
    }
  }
  if (!panelBegin()) return false;
  screen.fillScreen(0);
  return true;
}

void backlight(bool on) { exSet(EX_BACKLIGHT, on); }

void displayHealth(uint32_t &shown, uint32_t &bad) {
  shown = refreshes;
  bad = broken;
}

void displayResync() {
  if (panel) esp_lcd_rgb_panel_restart(panel);
}

bool touchPresent() { return gtAddr != 0; }

bool touchRead(int &x, int &y) {
  static bool down = false;
  static int lx = 0, ly = 0;
  uint8_t st = 0;
  if (gtAddr && gtRead(0x814E, &st, 1) && (st & 0x80)) {
    uint8_t p[4];
    if ((st & 0x0F) > 0 && gtRead(0x8150, p, 4)) {
      lx = constrain(p[0] | (p[1] << 8), 0, SCREEN_W - 1);
      ly = constrain(p[2] | (p[3] << 8), 0, SCREEN_H - 1);
      down = true;
    } else {
      down = false;
    }
    gtWrite(0x814E, 0);
  }
  x = screen.flip ? SCREEN_W - 1 - lx : lx;
  y = screen.flip ? SCREEN_H - 1 - ly : ly;
  return down;
}

String i2cScan() {
  String s;
  for (int a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      char b[6];
      snprintf(b, sizeof b, "%s%02X", s.length() ? " " : "", a);
      s += b;
    }
  }
  return s;
}

// ---- Drawing ----
// The display reads its picture from the same memory that drawing copies to and from. Copying at full
// speed starves it, and it loses about two pictures per page change. With 20 us per row it loses none.
static void breathe(size_t bytes) {
  constexpr size_t ROW = SCREEN_W * 2;
  constexpr int PAUSE_US = 60;
  static size_t copied = 0;
  for (copied += bytes; copied >= ROW; copied -= ROW) delayMicroseconds(PAUSE_US);
}

Frame::Frame() {
  if (panel) screen.fb = screen.fb == buffers[0] ? buffers[1] : buffers[0];
}

Frame::~Frame() {
  if (!panel) return;
  esp_lcd_panel_draw_bitmap(panel, 0, 0, SCREEN_W, SCREEN_H, screen.fb);
  // The display changes over between two pictures. Until then, the old buffer is still being read.
  xSemaphoreTake(frameDone, 0);
  xSemaphoreTake(frameDone, pdMS_TO_TICKS(100));
}

void Screen::drawPixel(int16_t x, int16_t y, uint16_t c) {
  if (x < 0 || y < 0 || x >= SCREEN_W || y >= SCREEN_H || !fb) return;
  int i = y * SCREEN_W + x;
  fb[flip ? SCREEN_W * SCREEN_H - 1 - i : i] = c;
}

void Screen::fillRect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t c) {
  int x0 = max<int>(x, 0), y0 = max<int>(y, 0);
  int x1 = min<int>(x + w, SCREEN_W), y1 = min<int>(y + h, SCREEN_H);
  if (!fb || x1 <= x0) return;
  for (int yy = y0; yy < y1; yy++) {
    int i = yy * SCREEN_W + x0;
    uint16_t *p = fb + (flip ? SCREEN_W * SCREEN_H - i - (x1 - x0) : i);
    for (int n = x1 - x0; n; n--) *p++ = c;
    breathe((x1 - x0) * 2);
  }
}

void Screen::blit(int x, int y, int w, int h, const uint16_t *px) {
  if (!fb || x < 0 || y < 0 || x + w > SCREEN_W || y + h > SCREEN_H) return;
  for (int yy = 0; yy < h; yy++) {
    int i = (y + yy) * SCREEN_W + x;
    const uint16_t *s = px + yy * w;
    if (!flip) {
      memcpy(fb + i, s, w * 2);
    } else {
      uint16_t *d = fb + SCREEN_W * SCREEN_H - 1 - i;
      for (int n = w; n; n--) *d-- = *s++;
    }
    breathe(w * 2);
  }
}

void Screen::blitPressed(int x, int y, int w, int h, const uint16_t *px, uint16_t bg, int percent) {
  int nw = w * percent / 100, nh = h * percent / 100;
  int ox = (w - nw) / 2, oy = (h - nh) / 2;
  fillRect(x, y, w, oy, bg);
  fillRect(x, y + oy + nh, w, h - oy - nh, bg);
  fillRect(x, y + oy, ox, nh, bg);
  fillRect(x + ox + nw, y + oy, w - ox - nw, nh, bg);
  for (int yy = 0; yy < nh; yy++) {
    const uint16_t *s = px + (yy * h / nh) * w;
    for (int xx = 0; xx < nw; xx++) {
      uint16_t c = s[xx * w / nw];
      c -= (c >> 2) & 0x39E7;  // 75% brightness
      drawPixel(x + ox + xx, y + oy + yy, c);
    }
    breathe(nw * 2);
  }
}

void Screen::centered(const char *text, int cy, const GFXfont *font, uint16_t color) {
  int16_t bx, by;
  uint16_t bw, bh;
  setFont(font);
  setTextWrap(false);
  setTextColor(color);
  getTextBounds(text, 0, 0, &bx, &by, &bw, &bh);
  setCursor((SCREEN_W - bw) / 2 - bx, cy - bh / 2 - by);
  print(text);
}
