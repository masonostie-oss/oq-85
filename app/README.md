# OQ 85 for Windows

OQ85.exe is a Station 85 / Pocket 85 on your computer. It runs the same cycle-exact emulator the project tests
against the chip design, so what you see is what the real chip would do.

## Start it
1. Unzip `OQ85-windows.zip` anywhere (Desktop is fine).
2. Double-click **OQ85.exe**.
   * Windows may say "Windows protected your PC" because the program isn't signed. Click **More info**, then
     **Run anyway**. It only asks the first time.
3. Pick **Station 85** or **Pocket 85**, then click **Power on**. You get the OQ System self-test, the OWL logo
   and chime, then OWL. The first time, PopPol walks you through setup (date, time, your
   name and color, and formatting a blank memory card).

## Put in what we send you
| We send you | What to do |
|---|---|
| a game cart (`.owp`) | **Game cart: Choose...**, pick it, then **Power on**. Or drag the file onto OQ85.exe. |
| a board ROM with OWL (`board_rom.bin`) | **Board ROM (OWL): Choose...**, pick it. **Built-in** goes back to the one inside the app. |
| a system ROM (`sysrom.bin`) | **System ROM: Choose...**, pick it. **Built-in** goes back to the one inside the app. |
| a song (`.owa`, or song text like `owl/songs/morning_owl.txt`) | Drag it onto OQ85.exe, or **Memory card: Add a song...** It goes in the memory card's files (OWL needs to have made a profile on the card first); power on and open **Listen** to play it. A song of the same name is replaced. |
| a program image (`.img`) | **Open a program file...** It runs straight on the chip, no OS (like Ten 85 and the hardware demo). |
| a new OQ85.exe | Replace the old one. Your memory card and saves stay where they are. |

Games are not built into OWL: the first time, the app puts **Ten 85** in the cart slot (`Documents\OQ 85\carts\Ten 85.owp`). In OWL, **Arcade** (or Start) plays the cart that is in; **Clear** takes it out.

## Memory cards (the Card menu)
The game window has a **Card** menu, and the start window stays open beside it:
- **Take the card out / Put the card in**: like pulling the card out of the slot. OWL says so; the same card back carries on.
- **Put a note or song on the card**: a `.txt` file becomes a note in Notebook, a `.owa` file a song in Listen. You can
  also drop a `.txt` or `.owa` file onto OQ85.exe: it goes on your memory card.
- **Save my notes as .txt files**: every note on the card goes to `Documents\OQ 85\notes\`.
- **Use another card file...** and **New blank card...** (64, 128 or 256 KB): swap cards while the machine runs.
  A new card asks for your name and color the first time, like a new card in a real OQ 85.
The start window's **New...** button (beside Memory card) makes a blank card too.

The app remembers what you picked last time. **Station 85** and **Pocket 85** are the same machine: the same chip and the
same color screen (400x200, 64 colors on screen at once), and the same two slots: the cart goes in the main slot on
top, the memory card in the side slot (the Pocket's is a mini card slot; decision 67).

## Mouse, clipboard and link cable (OQ85.exe 1.4)
- **The mouse:** on a Station 85 your PC's mouse is the OQ 85's USB mouse. Move it over the game window and OWL shows
  its pointer; left click = A, right click = B, the middle button = Start. **Devices, Unplug the mouse** gives you the
  Windows pointer back (the Pocket starts without one).
- **The clipboard:** **Edit, Copy the OQ 85 clipboard to Windows** and **Edit, Paste Windows text onto the OQ 85
  clipboard** (up to 8,000 characters). In Notebook, Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+A work, or press Start for the menu.
- **Link cable:** **Devices, Link cable: plug in a Station 85** (or a Pocket 85) opens a second OQ 85 in its own window,
  joined to the first by a cable, with its own memory card in `Documents\OQ 85\linked station\` (or `linked pocket`).
  On one: Drives, Start, Link cable..., Receive a file. On the other: pick a file, then Drives, Start, Link cable...,
  Send. The second window's keys and mouse are its own. Closing it pulls the cable out.

## Keys
| Pad | Keyboard |
|---|---|
| D-pad | Arrow keys or W A S D |
| A / B | Z / X (or J / K) |
| Start / Select | Enter (or Space) / Shift |
| L / R | Q / E (or L / R) |
| X / Y | C / V |
| OWL button (hold it in a game to go back to OWL) | O |
| Full screen (Esc, F11 or Alt+Enter goes back) | F11 or Alt+Enter |
| Fast forward | Tab |
| Sound on / off | M |
| Reset switch | F5 |
| Where is it? (debug help: names the OWL function it is in, writes `debug.txt`) | F9 |
| Save a picture | F12 |
| Stop | Esc, or close the window |
| Copy, cut, paste, mark all in Notebook | Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+A |

**Typing:** in a text box (Notebook, names) your keyboard types straight in. While a text box is open, the letter
keys only type (Tab, M and Esc type too, instead of fast forward, mute and stop); the arrows and Enter still work as
the pad.

A **game controller** works too (any Xbox-style XInput pad). The first one is player 1, beside the keyboard, and the second is player 2. On each: D-pad or left stick,
A, B, X, Y, Start, Back = Select, LB/RB = L/R, and either trigger or a click of the right stick = the OWL button.

## Where your things go
`Documents\OQ 85\`: the memory card (`memory_card.owc`, 128 KB; an older 64 KB one grows to 128 KB and keeps everything on it), cart saves (`saves\`), the clock's settings and device RAM
(like the battery in the machine), pictures (`pictures\`), recorded sound (`sound\`), and `debug.txt` (F9, or by
itself when an error screen such as E9 comes up: where the chip was and what OWL was doing).

## Good to know
* **Speed and sound.** It runs at the chip's real speed, 60 frames a second, with live sound. The fast core is a C
  copy of the reference emulator, checked against it cycle for cycle (every instruction, bus write, frame and the
  sound). Tab fast-forwards, M mutes.
* Tick "Also record the sound to a .wav file" to save the sound to `Documents\OQ 85\sound\` when you stop.
* The clock starts from your computer's time.
* If something goes wrong, the details are in `Documents\OQ 85\last_error.txt`.
