#include "knobs.h"

#include <Wire.h>

namespace {
// The breakout runs Adafruit's "seesaw" firmware: write a two-byte register, wait, read big-endian data.
constexpr uint8_t ADDR = 0x49;
constexpr uint16_t PRODUCT = 5752, READ_WAIT_US = 250;
constexpr uint8_t STATUS = 0x00, STATUS_VERSION = 0x02;
constexpr uint8_t GPIO = 0x01, GPIO_DIRCLR = 0x03, GPIO_READ = 0x04, GPIO_SET = 0x05, GPIO_PULLENSET = 0x0B;
constexpr uint8_t ENCODER = 0x11, ENCODER_POSITION = 0x30;
constexpr uint8_t SWITCH_PIN[KNOBS] = {12, 14, 17, 9};
constexpr uint32_t SWITCHES = 1ul << 12 | 1ul << 14 | 1ul << 17 | 1ul << 9;
constexpr uint32_t LOOK_EVERY_MS = 2000;
constexpr int JUMP = 40;  // more detents than a hand can turn between reads: the breakout restarted

struct {
  bool on = false;
  int32_t pos[KNOBS] = {0};
  uint32_t until[KNOBS] = {0};
  uint32_t pulled = 0;  // switches read as pressed until their pull-ups are on, like the real one
} pretend;

bool found = false;
int misses = 0;
uint32_t lookedAt = 0, lastPins = SWITCHES, pins = SWITCHES;
int32_t last[KNOBS];

bool readReg(uint8_t base, uint8_t reg, uint32_t &v) {
  if (pretend.on) {
    v = 0;
    if (base == STATUS && reg == STATUS_VERSION) v = (uint32_t)PRODUCT << 16;
    if (base == ENCODER && (reg & 0xF0) == ENCODER_POSITION) v = pretend.pos[reg & 3];
    if (base == GPIO && reg == GPIO_READ) {
      v = pretend.pulled;
      for (int i = 0; i < KNOBS; i++)
        if (pretend.until[i] && (int32_t)(pretend.until[i] - millis()) > 0) v &= ~(1ul << SWITCH_PIN[i]);
    }
    return true;
  }
  Wire.beginTransmission(ADDR);
  Wire.write(base);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  delayMicroseconds(READ_WAIT_US);
  if (Wire.requestFrom((int)ADDR, 4) != 4) return false;
  v = 0;
  for (int i = 0; i < 4; i++) v = v << 8 | (uint8_t)Wire.read();
  return true;
}

bool writeReg(uint8_t base, uint8_t reg, uint32_t v) {
  if (pretend.on) {
    if (base == GPIO && reg == GPIO_PULLENSET) pretend.pulled = v;
    return true;
  }
  Wire.beginTransmission(ADDR);
  Wire.write(base);
  Wire.write(reg);
  for (int s = 24; s >= 0; s -= 8) Wire.write((uint8_t)(v >> s));
  return Wire.endTransmission() == 0;
}

bool start() {
  if (!pretend.on) {  // an empty write is the quietest way to ask if anything is there
    Wire.beginTransmission(ADDR);
    if (Wire.endTransmission() != 0) return false;
  }
  uint32_t v = 0;
  if (!readReg(STATUS, STATUS_VERSION, v) || v >> 16 != PRODUCT) return false;
  if (!writeReg(GPIO, GPIO_DIRCLR, SWITCHES) || !writeReg(GPIO, GPIO_PULLENSET, SWITCHES) ||
      !writeReg(GPIO, GPIO_SET, SWITCHES))
    return false;
  for (int i = 0; i < KNOBS; i++) {
    if (!readReg(ENCODER, ENCODER_POSITION + i, v)) return false;
    last[i] = (int32_t)v;
  }
  lastPins = pins = SWITCHES;
  misses = 0;
  return true;
}
}  // namespace

bool knobsPresent() { return found; }

bool knobsRead(KnobState out[KNOBS]) {
  if (!found) {
    if (lookedAt && millis() - lookedAt < LOOK_EVERY_MS) return false;
    lookedAt = millis() | 1;
    return found = start();
  }
  // Read everything before using any of it, so one bad read can't invent a turn or a press.
  uint32_t v[KNOBS], now = 0;
  bool good = readReg(GPIO, GPIO_READ, now);
  for (int i = 0; good && i < KNOBS; i++) good = readReg(ENCODER, ENCODER_POSITION + i, v[i]);
  if (!good) {
    if (++misses >= 5) found = false;
    return false;
  }
  if (misses >= 2) return found = start(), false;  // it may have lost power: set it up again
  misses = 0;
  for (int i = 0; i < KNOBS; i++) {
    int32_t d = (int32_t)(v[i] - (uint32_t)last[i]);
    if (abs(d) > JUMP) return found = start(), false;
  }
  now &= SWITCHES;
  uint32_t steady = ~(now ^ lastPins);  // a switch counts once two reads in a row agree
  pins = (pins & ~steady) | (now & steady);
  lastPins = now;
  for (int i = 0; i < KNOBS; i++) {
    out[i].turned = (int32_t)(v[i] - (uint32_t)last[i]);
    out[i].down = !(pins & 1ul << SWITCH_PIN[i]);
    last[i] = (int32_t)v[i];
  }
  return true;
}

void knobsFake(bool on) {
  if (on == pretend.on) return;
  pretend = {};
  pretend.on = on;
  found = false;
  lookedAt = 0;
}
void knobsFakeTurn(int i, int detents) { pretend.pos[i] += detents; }
void knobsFakePress(int i, uint32_t ms) { pretend.until[i] = (millis() + ms) | 1; }
