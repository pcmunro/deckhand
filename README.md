# Deckhand

A 15-button touch deck on a Waveshare ESP32-S3-Touch-LCD-4.3, with a Windows app to manage it.

| Folder | What it is |
| --- | --- |
| `Deckhand.exe` | The finished app in one file. Download it and run it; nothing to unzip or install. |
| `Deckhand-win.zip` | The same app as a folder, which opens faster. Unzip it anywhere, keep its files together, and run `Deckhand.exe`. |
| `manager/` | The app's source (Python, with an HTML interface in `web/`). |
| `firmware/` | The board's source (PlatformIO, Arduino framework). |
| `backup/` | The board's original flash contents. |

`STATUS.md` says what is done and what comes next.

The enclosure is a separate 3D design: <https://claude.ai/artifact/VCfK4az9xWLxpk6zb1QP8t> Print files are in `enclosure/`.

## Install the app

For a 64-bit PC with Windows 10 or 11.

1. Open [`Deckhand.exe`](Deckhand.exe) above and click the download button (**Download raw file**).
2. Move the file to where it will stay, such as `Documents`. It's the whole app, so there is no installer.
3. Double-click it. If Windows says it protected your PC, choose **More info**, then **Run anyway**. It says this because the file isn't
   signed. The first start can take about 10 seconds.
4. Connect the deck with a USB data cable, using its port marked **USB**. The top of the window should say **Board connected**.
5. To have it ready whenever you use the PC, open **Settings** and tick **Start with Windows**. If you move the file later, untick this and
   tick it again.

**Your buttons:** the deck shows the buttons saved on the PC it's connected to, so a new PC replaces the ones on it. To take yours along,
choose **Settings > Save a backup** on the old PC before you connect the deck to the new one, then **Settings > Load a backup** there.

**To update:** right-click Deckhand's icon near the clock and choose **Quit**, then replace the old file with the new one. Your buttons stay.

**To remove it:** untick **Start with Windows**, quit Deckhand, and delete the file. Your buttons are in the `Deckhand` folder in your user
folder; delete that too if you don't want them.

| Problem | What to do |
|---|---|
| "Failed to resolve Python.Runtime.Loader.Initialize" | You have an older `Deckhand-win.zip`. Use `Deckhand.exe`, or download the zip again and delete the old folder. |
| The window stays empty or looks broken | Install Microsoft's [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). Windows 11 already has it. |
| The app keeps looking for the board | Try another cable, since some only carry power, or another USB port on the PC. |
| Nothing happens when you open it | Give it about 10 seconds, since the first start is slow. |

A board that has never had Deckhand on it needs its firmware first: connect the port marked **UART** and choose **Board > Full install**.
This replaces what's on the board.

## Enclosure

About 139 x 131 x 69 mm, screen tilted 30 degrees. Print in PETG with 0.2 mm layers and no supports:

| Part | File | Side on the bed | Walls | Infill |
|---|---|---|---|---|
| Shell | `Deckhand-shell-LIGHT.3mf` | Sloped face | 3 | 20% |
| Base | `Deckhand-base-and-knob-panel-DARK.3mf` | Underside | 4 | 30% |
| Knob panel | same file | Front face | 4 | 100% |
| 4 screen brackets | 3 in the dark file, 1 in the light file; they don't show | Side with the wider screw holes | 4 | 100% |

Print `Deckhand-fit-test.3mf` first, in the same PETG (about 6 g). It has the name, three holes for the heat-set nuts, one encoder hole and
one screen bracket, all in the real sizes. If a nut, a screw or an encoder doesn't fit there, it won't fit in the case either.

The `.gcode.3mf` files are the same two plates (`WHITE` is the base and knob panel in white), already sliced for a Bambu Lab P2S with a 0.4 mm nozzle, Bambu PETG Basic and the
textured PEI plate (shell 2 h 47 min, 88 g; base and knob panel 2 h 25 min, 64 g). For another printer or filament, slice the plain `.3mf` files.

`enclosure/stl/` holds the same parts as STL files, which carry no settings.

Hardware:

| Part | Quantity | Where |
|---|---|---|
| M2 heat-set nut, 4 mm long, 3.2 mm across | 8 | Melted into the shell |
| M2 x 12 flat-head screw | 4 | Base to shell |
| M2 x 8 flat-head screw | 4 | Screen brackets to shell |
| M2.5 x 10 flat-head screw | 4 | Screen brackets to the board. **Not longer: a longer one can press on the display from behind** |
| Stick-on rubber foot, 10 mm across, 3 mm high | 6 | Under the base |
| Firm adhesive foam, 1.5 mm thick, cut to a 5 mm dot | 4 | On the base's four short posts, under the knob board |

**To put it together, follow `enclosure/Deckhand-assembly-guide.pdf`:** 15 steps with a picture each. The same steps play on the 3D model, on the
**Build it** tab of the design linked above.

`enclosure/exploded-view.png` shows the order of the parts, and `enclosure/how-it-fastens.png` shows the screws, brackets and posts.

Press the knobs onto the encoders before the knob panel goes into the shell, and support the encoders from behind while you do it.

## Everyday use

Run `Deckhand.exe`. Edits reach the board about a second after you make them. Closing the window leaves
Deckhand in the tray, where it keeps running the buttons that need the PC. Your buttons are saved in
`Deckhand` in your user folder.

- **USB port:** the board types shortcuts and media keys itself, even with the app closed. Best for daily use.
- **UART port:** works too, but the app has to be running for every button.
- A red dot at the bottom right of the board's screen means the app isn't connected.
- **Games and programs:** choose **Open app, file or link > Programs**. The list has everything in the Start menu, desktop
  shortcuts, and installed Steam, Epic, GOG and Ubisoft games. The button gets the program's name and icon, or the game's
  cover if its icon is too small to look sharp. Anything else can be picked with **File**, and **Picture** takes any image.

## What a button can do

An empty button offers **ready-made buttons** to start from. Everything below can also be set by hand and combined.

- **Macros:** choose **Recorded macro**, press **Record**, and press the keys in any program. Ctrl+Alt+S stops the recording
  from there. The pauses are kept, or skipped if you prefer, and it can repeat. Pressing the button again stops a running macro.
- **On/off buttons:** give a button a second look, and other actions if needed, for while it is on. It can switch with each press, or follow
  the microphone, the sound, the music, a running program or OBS.
- **Live info:** time, date, processor, memory and graphics load, graphics card temperature (NVIDIA only), volume, and the
  song that is playing with its cover.
- **Sounds:** plays an MP3, WAV, M4A, FLAC, OGG or WMA file of up to 20 MB. Choose what a second press does (start again, stop, or
  play on top), or let it repeat. **Stop all sounds** silences everything. Deckhand keeps its own copy of each sound, and backups
  include them. Sounds play on this PC's normal output, so people in a voice chat don't hear them.
- **Timers:** a countdown or a stopwatch. A press starts or pauses it, holding goes back to the start. When the time is up, the button
  blinks and an alarm or your own sound plays for up to 30 seconds, or until you press it. Quitting Deckhand resets running timers.
- **Spotify and other players:** play, pause, skip and show the song in one chosen player. No account needed.
- **Discord:** its volume works at once. For mute and deafen, add a keybind once in Discord under **Settings > Keybinds**; the
  ready-made button says how. Its look follows your presses, not Discord itself, because Discord shares that only with approved
  partners. **Microphone on or off** mutes the microphone for every program and always shows the real state.
- **OBS 28 or newer:** connect it once under **Settings > OBS**, with the password from OBS's **Tools > WebSocket Server
  Settings**. Buttons can then switch scenes, stream, record, mute a source and save replays. The password is encrypted for your
  Windows account and is not part of backups.

Live info, on/off looks, sounds, timers and these connections need the app to be running. Without it, a button shows its plain look.

## Knobs

Four optional knobs, set up under the screen picture in the app. Each can do something for turning left, turning right,
pressing and holding, on every page or on one page only.

| Part | Quantity |
| --- | --- |
| Adafruit 5752, I2C Quad Rotary Encoder Breakout | 1 |
| Bourns PEC11R-4215F-S0024 encoder | 4 |
| MECCANIXITY 15 x 17 mm knob for a 6 mm D-type shaft (sold in packs of 5), or the printed knobs in the enclosure design | 4 |

Other knobs should fit if they are 16 mm across or less and made for a 6 mm D shaft, or have a plain 6 mm hole with a set screw.

Solder the encoders to the breakout, and the four wires of the cable to the row of pads beside "NeoRotary 4". **Go by the names,
not the wire colors, and unplug the board first:** swapping power and ground can damage both boards. The breakout prints its names
short and in another order, so the last two wires cross.

| Board socket marked I2C, in order | Printed on the breakout | Color in the Waveshare cable |
| --- | --- | --- |
| VCC | VIN | Red |
| GND | – | Black |
| SDA | D | Yellow |
| SCL | C | White |

`enclosure/cable-wiring.jpg` shows this on the real boards. Plug the cable into the board first, without power, and check that red sits
at VCC. Then cut off only its pin connectors: the cable is about 10 cm long and needs at least 9 cm. Keep the iron off the two small
black sockets on the breakout, because they melt easily.

The board finds the knobs within two seconds; **Board** in the app says whether it did. A line lights up at the bottom of the
screen above a knob when it is used, red if nothing could act on it. If turning works backwards or the wrong knob reacts,
there is a switch for each under **Settings > Knobs**.

The bottom of the screen shows each knob's name right above it, and changes with the page. No firmware update is needed for that.
**Settings > Knobs** can turn it off, which makes the buttons a little taller.

The marks on the knobs in the app follow the real ones. To line them up, point a real knob's mark straight up, choose that knob in the
app and press **Set zero**, or use **Settings > Knobs > Set zero for all**. The app remembers the places, but it can't see a knob that is
turned while the app is closed or the deck is unplugged. Then just set zero again.

## Changing the app

```powershell
cd manager
python -m pip install -r requirements.txt
python deckhand.pyw                       # run from source
python -m unittest discover tests         # quick tests, no board needed
python tests\board_check.py               # full check on the board; quit Deckhand first
python tests\board_features.py            # the same for macros, on/off buttons and live info
python tests\board_timers.py              # timers, stopwatch and sound buttons
python tests\board_usb.py                 # real typing, with the board on the port marked USB
.\build_app.ps1                           # make manager\dist\Deckhand\Deckhand.exe (zip this folder)
.\build_app.ps1 -OneFile                  # make the single file manager\dist\Deckhand.exe
```

Keep the project in a short path such as `C:\Projects\Deckhand`: the build makes long file names.

## Changing the firmware

Edit `firmware/src`, raise `FW_VERSION` in `board.h`, then:

```powershell
.\firmware\build.ps1
```

That builds it and copies it into the app's source. Run the app and choose **Board > Update**. A copy that is already
packaged can use **Board > Send a file** with `manager\firmware\firmware.bin` instead.

- `board.cpp`: display, backlight, touch
- `knobs.cpp`: reading the knob board
- `layout.cpp`: loading and storing the buttons
- `main.cpp`: drawing, touches, knobs, typing, and the serial link

## If the board stops responding

Connect the port marked UART and choose **Board > Full install**. If it can't connect, hold BOOT, tap RESET,
release BOOT and try again.

To put Waveshare's original demo back, quit Deckhand and run:

```powershell
python -m esptool --port COM5 --baud 921600 write-flash 0 backup\factory-flash-16MB.bin
```

## How the two talk

JSON lines at 921600 baud over either port, for example `{"id":1,"cmd":"hello"}`. The app draws every button and sends
one file: `DKH1`, the JSON length, the JSON, then zlib-compressed RGB565 pictures. The board never receives
commands or file paths: for anything beyond keys and page changes it reports the press, and the app looks up what to do.
