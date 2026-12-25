# Where things stand

Updated 25 December 2026. Start here when you pick the project up on another computer.

This is a gift, and we don't know what PC, games or programs it will be used with. Everything has to work on any Windows PC.

## Done

- Firmware 1.2.0 is on the board. The app is finished: `Deckhand-win.zip`.
- The shell and one screen bracket were printed on 24 December in white PETG. On the camera they looked clean.

## Next

1. Take the shell, the bracket and the thin test line off the printer bed.
2. Before printing the rest, set the screen in the shell's opening to check that it fits.
3. Print `enclosure/Deckhand-base-and-knob-panel-WHITE.gcode.3mf`: 2 h 25 min, 64 g, white PETG Basic, textured PEI plate,
   no supports. It holds the base, the knob panel and the other three brackets.
4. Solder the knobs and put the case together. The steps are in `README.md`.
5. Leave the deck running for 10 minutes on the cable that goes in the gift box. The screen must not flash.

## The flashing screen

On 24 December the board kept losing USB, about twice a minute, with one cable. With another cable it was steady for 8 minutes
while the same app kept running. The two cables were in different PC sockets, so it is either that cable or that socket (perhaps
a front one). To find out, try the old cable in a socket on the back of the PC.

The cable for the gift: USB-A to USB-C, carries data, straight plug no bigger than 14 x 9 mm, because the whole plug goes through
the case's side opening.

## Not tested yet

- Real OBS, Spotify and Discord
- Whether the sounds can be heard
- Real knobs (only pretend ones so far)
- Whether anything fits the printed case

## On another computer

- To use the app, unzip `Deckhand-win.zip` and run `Deckhand.exe`. Its buttons are saved in `Deckhand` in your user folder, which
  is not in this repo. To take them along, use the app's export and import.
- To change the app or the firmware, see `README.md`. You need Python 3.11 or newer.
- The case is edited in the 3D design linked in `README.md`, not in this folder.
