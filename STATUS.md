# Where things stand

Updated 1 January 2027. Start here when you pick the project up on another computer.

We don't know what PC, games or programs the deck will be used with, so everything has to work on any Windows PC.

## Done

- **The deck is built.** The case is printed in white PETG, the knobs are soldered, and everything is screwed together.
- Firmware 1.2.0 is on the board. The app is finished: `Deckhand.exe`, or `Deckhand-win.zip` for the same app as a folder.
- Fixed on 1 January 2027: the folder version failed on a second PC with "Failed to resolve Python.Runtime.Loader.Initialize", because
  .NET refuses files from a downloaded zip. `Deckhand.exe.config`, next to the exe, allows them. The single `Deckhand.exe` never had this.
- With the real knob board, all four knobs were seen turning left, turning right and pressing. That was before the case was closed.
- New in the app on 30 December: the bottom of the deck's screen shows what each knob does, and the marks on the app's knobs follow the
  real ones, with **Set zero** to line them up. Both work with firmware 1.2.0, so the board needs no update.
  Both are confirmed on the real deck.
- `manager/firmware/firmware.bin` was built again without a user name in it. It differs from the one on the board only in that name, the
  build time and the checksums.
- After assembly, the board still found its touch panel and knobs, and the app connected to it on a second PC.

## Next

1. Leave the deck running for 10 minutes in its closed case, on the USB cable that will stay with it. The screen must not flash. Try
   every knob and a few buttons.
2. Stick on the six rubber feet, if they aren't on yet.

## The flashing screen

On 24 December the board kept losing USB, about twice a minute, with one cable. With other cables it was steady. That cable is now
only used for power. If the screen flashes again, change the cable first, then try a socket on the back of the PC.

The cable to keep with the deck: USB-A to USB-C, carries data, straight plug no bigger than 14 x 9 mm, because the whole plug goes
through the case's side opening.

## Learned while building

- The cable from the Waveshare box is about 10 cm long, not 15. That is enough, but cut off only the pin connectors. They are too
  long to stand up behind the knob board.
- Its colors are red VCC, black GND, yellow SDA and white SCL. `enclosure/cable-wiring.jpg` shows every wire on the real boards.
- The small black sockets at the ends of the knob board melt if the iron touches them. The deck doesn't use them.
- Test the knobs before closing the case. A short line lights up at the bottom of the screen above the knob you turn or press.

## Not tested yet

- Real OBS, Spotify and Discord
- Whether the sounds can be heard

## On another computer

- To use the app, run `Deckhand.exe`, or unzip `Deckhand-win.zip` and run the one inside. Its buttons are saved in `Deckhand` in your user folder, which
  is not in this repo. To take them along, use the app's export and import.
- To change the app or the firmware, see `README.md`. You need Python 3.11 or newer.
- The case is edited in the 3D design linked in `README.md`, not in this folder.
