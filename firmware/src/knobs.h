// Four rotary knobs on an Adafruit 5752 breakout, sharing the touch controller's I2C bus.
#pragma once
#include <Arduino.h>

constexpr int KNOBS = 4;

struct KnobState {
  int turned = 0;     // detents since the last read, clockwise positive
  bool down = false;  // debounced
};

bool knobsPresent();
// Call about every 10 ms, only from the task that reads the touch panel. Looks for the board while
// it is missing. Returns false when there is nothing to read.
bool knobsRead(KnobState out[KNOBS]);

// A pretend knob board behind the same register reads, for testing without the hardware.
void knobsFake(bool on);
void knobsFakeTurn(int i, int detents);
void knobsFakePress(int i, uint32_t ms);
