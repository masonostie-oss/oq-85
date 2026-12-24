# OWOS 85 boot (OWL Nano-8): the system ROM and OWL 85

The boot flow was approved by Mason on 2026-12-06 (decision 40; the design is the "OWOS 85 boot flow v0" doc in the
Claude project). Power-on runs in five stages: **reset and self-test** (the system ROM, this folder), **boot logo**,
**where to go next**, **first-run setup**, then **the launcher**. Stages 2 to 5 are OWL in board ROM: OWL 85 v1
(see "OWL 85 v1" below, decisions 45-47) does them all. The system ROM is the part that must work when everything else
is broken.

## What the system ROM does at power-on
1. Interrupts off, the stack set, sound off, the screen off, the picture chip's tile, map and sprite bases set (the
   reset defaults overlap).
2. **Warm or cold.** If RAM still holds the signature the last hand-off left (`OWL` + `$85` at `$0230`), the reset
   switch was pressed: skip the RAM test. Otherwise test RAM.
3. **RAM test** (cold only), with no stack and no RAM: DMA fill `$55`, check every byte, fill `$AA`, check, then an
   address-line test (a different value at `$0001`, `$0002`, ... `$4000`; `$0000` must keep `$AA`). Then RAM is
   cleared. A failure is **E1**.
4. **The self-test screen:** black, "OQ SYSTEM", and a thin white bar that grows a step at a time.
5. **System ROM checksum:** Fletcher-16 of `$C000-$FFDF` against `$FFF0`. **E2** if it differs.
6. **Chip and mapper:** SYS_ID, SYS_REV and the capability bits are copied to the boot info block; the mapper must
   answer MAP_ID `$01` and keep what is written to a register. **E3** if not.
7. **Clock chip settings:** its battery RAM (registers `$0E-$2D`, 32 bytes, layout in `sysrom/sysram.inc`) is copied
   to `$0210`; valid if it starts with `O`, version 0, and its Fletcher-16 fits. Invalid means OWL runs the setup.
8. **Side card and top card:** present, card header (OWCD, chip `$85`, checksum), and for a program card the
   program header (OWP, chip `$85`, checksum). The results and the entry address go in the boot info block.
9. **Board ROM (OWL):** card header kind 1, program header type 2 (OWL app), at least 2 banks, and bank 0's checksum
   against the image's bank table. If any of that fails: **E4**.
10. **Buttons held at power-on:** Start + Select = System screen (1), B = skip resume (2), A = start the cart (3),
    OWL = safe start (4). Recorded for OWL; the System screen and the rest are OWL's to show.
11. **Hand-off:** the warm signature is written, both slots are put on board ROM bank 0 (slot A page 0, slot B the
    page OWL's header names) and OWL's entry address is jumped to with a fresh stack.

Measured on the emulator and the RTL (identical): **201 ms from power-on to OWL** on a cold boot, 99 ms on a warm one.

## Errors
| Code | Beeps | Screen | Then |
|---|---|---|---|
| E1 | 1 long | the whole screen red (RAM cannot be trusted, so nothing is drawn) | stops |
| E2 | 2 long | SYSTEM ROM CHECKSUM BAD | stops |
| E3 | 3 long | BOARD MAPPER NOT ANSWERING | stops |
| E4 | 1 long, 2 short | BOARD ROM BAD: OWL CANNOT START, then "PRESS A TO PLAY THE GAME CART." or "NO GAME CART FOUND." | A starts the game on the top card, or on a Pocket the one in its slot, the Platform Contract's way |
| E9 | 3 short | MISSING SYSTEM ROUTINE: a program called a jump table entry this ROM does not have | stops |

A long beep is 30 frames (half a second), a short one 8, with 12 frames between, on pulse 1 at 1 kHz. Error screens
are white text on dark red with the system ROM's own font. E5 (a bad card header) is not a system ROM error: OWL
offers Repair, Format or Start without card.

## The boot info block (`$0200-$025F`, OS RAM)
| Address | What |
|---|---|
| `$0201` | flags: [0] cold boot [1] clock settings valid [2] board ROM good [3] side card present [4] top card present [7] warm |
| `$0202-$0203` | PAD_STATE and PAD_STATE2 held at power-on |
| `$0204` | boot option (0 none, 1 System screen, 2 skip resume, 3 start the cart, 4 safe start) |
| `$0205-$0208` | SYS_ID, SYS_REV, SYS_CAPS, SYS_CAPS2 |
| `$0209-$020A` | MAP_ID, mapper STATUS |
| `$020B-$020C` | system ROM version (major, minor; 0.9 keeps contract v2, 0.8 the clipboard, 0.7 the interrupt hook, 0.5 at OWL 85 1.0; also at `$C006`) |
| `$020D` | the Platform Contract version this system ROM keeps: 2 from v0.9 (0 before) |
| `$020E-$020F` | the running program's interrupt handler (`irq_set`, v0.7), low then high; high byte 0 = none |
| `$0210-$022F` | the clock chip's settings |
| `$0230-$0233` | warm signature |
| `$0240-$025F` | one 8-byte record each for board ROM, the side card, the top card and (v0.2) the program `sys_launch` checked last: result bits ([0] present [1] card header [2] program header [3] bank 0; v0.9: [4] needs a newer contract [5] a bigger screen [6] SYS_CAPS bits this chip lacks), kind, entry (2), slot B page, program type, size in banks (2) |

## Jump table (`$C008 + 8n`)
| n | Routine | In | Out |
|---|---|---|---|
| 0 | sys_info | | p2 = `$0200` |
| 1 | fletcher16 | p0 start, p2 end (even length) | r2 sum1, r3 sum2 |
| 2 | puts | p0 text (ends with 0), r4 row, r5 column | text on the boot screen's map |
| 3 | font_load | r4 tile page | 64 glyph tiles (ASCII `$20-$5F`) and the bar tile |
| 4 | sys_error | r4 code | the error screen and beeps; never returns |
| 5 | card_check | r4 source (0 board ROM, 1 side, 2 top) | r4 result bits; its record filled (v0.9: bits 4-6 say whether the program fits, contract section 7) |
| 6 | sys_launch (v0.2) | r4 source (0 board ROM, 1 side, 2 top, 3 device RAM), r5 the program's first bank there | starts it the contract's way (headers checked, program RAM `$0030-$00EF` and `$0E00-$7FFF` cleared, both slots on the source at that base, slot A page 0, slot B the header's page, a fresh stack, the entry called); never returns if it starts; refused: r4 = the result bits (v0.9: also refused when bit 4, 5 or 6 is set: a newer contract, a bigger screen or missing SYS_CAPS bits). A program that returns goes back to OWL's entry |
| 7 | save_place (v0.3) | p0 a 32-byte record in RAM | r4 1 saved, 0 no profile mounted; filed under the card context's key (the app running) |
| 8 | load_place (v0.3) | p0 where to put the 32 bytes | r4 1 found, 0 none (the destination untouched) |
| 9 | diary_log (v0.3) | r4 verb, r5 app, p0 item | r4 1 written, 0 diary paused or no profile; the time from the clock chip |
| 10 | card_io (v0.3) | p0 a CardReq (op, source, bank, offset, RAM address, length) | r4 0; slot B and the write enable put back |
| 11 | sys_exit (v0.4) | none | never returns: sound off, then back to OWL as if the program had returned. Every program leaves when the OWL button is held 20 frames (decision 49) |
| 12-76 | the OWL kit (v0.5; 67-71 the conventions, decision 52; 72-73 put_ext, put_char, decision 53; 74-76 music_play, music_stop, score_submit, decision 54) | arguments in `$F0-$FF` | `owl/sysrom/kit_abi.txt` lists each one and how it is called; `owl/gen/kit.owsc` declares them (decision 50) |
| 77 | call_bank (v0.6) | `$F0` page, `$F1-$F2` address | slot A on that page of the running program (counted from its base), a call to the address, slot A back; the routine called takes nothing in registers |
| 78 | game_save (v0.6) | `$F0` slot, `$F1-$F2` RAM address, `$F3-$F4` length (at most 512) | r4 1 saved, 0 no profile mounted, 2 no room, 3 too long; a kind 3 cart with save memory: save n at n x 512 there; any other program: the profile box (`$1400` on), under its key |
| 79 | game_load (v0.6) | the same | r4 1 found (a cart's save memory always), 0 none (RAM untouched), 2 past a cart's save memory, 3 too long |
| 80 | irq_set (v0.7) | `$F0-$F1` the handler's address, 0 = none | the system ROM's interrupt vector calls it with every register saved and r4 = `SYS_IRQ_CAUSE`, then clears those cause bits; the handler clears its own block's flags and ends with `ret`; `sys_launch` and a program's return clear it and turn interrupts off |
| 81 | clip_put (v0.8) | `$F0-$F1` RAM address, `$F2-$F3` length (at most 8,000) | r4 1 kept, 0 too long; the text goes to the clipboard in device RAM bank 0 ("CLIP", length, text from `$10`), so every app and a power-off share it (decision 82); length 0 empties it |
| 82 | clip_get (v0.8) | `$F0-$F1` RAM address, `$F2-$F3` the most to copy | r4:r5 the bytes copied (0 when empty) |
| 83 | clip_len (v0.8) | none | r4:r5 the clipboard's length |
| 84-127 | not in this ROM yet | | E9 |

Retired by decision 55 (the ROM plan): 24 entries of the kit moved into OWL (`owl/lib/local.owsc`, in the core and in
each page that uses them). Their numbers stay reserved and go to E9: see the `retired` lines in
`owl/sysrom/kit_abi.txt` (guide, go_on, step, done_words, settings_save, fl16, prof_save, ctx_flags, the Tray and diary
helpers, open_entry, print_when, entry_name, prog_name, draw_mark, draw_icon, draw_block, fade_in, slide_in,
icon_name). Games only ever used 11 (sys_exit) and 76 (score_submit).

Entries 7-10 are OWSC (`owl/sysrom/sysext.owsc`, compiled by `tools/build_sysrom.py` as a library at `$D000`, its own
zero page `$0C-$2F` and parameters `$C0-$EF`; the kit's arguments are at `$F0-$FF`); their card layout is `owl/abi/card.owsc` (decision 45). They work on
the profile box OWL mounted: the card context at `$0260` (ok, source, bank, flags, the running app's key).

What a program may call, and the rest of the rules a program lives by, are in `docs/PLATFORM_CONTRACT.md` (v1). Its
list of what is still missing (text input, link play) fills the rest as OWL needs them. Entry numbers never move once v1 ships; the build checks it against `owl/sysrom/kit_abi.txt`.

## The mouse and the clipboard (OWL 85 1.4, decision 82)
A USB mouse on board Rev A (rev 17) or the PC's mouse in OQ85.exe: `$FFEE`/`$FFEF` (contract section 4). The kit's
frame jobs read it every frame into `Mouse` at `$02A0` (on, x, y, col, row, buttons, clicks, moved) and draw the
pointer as sprite 0, in front of everything (OWL's own sprites moved to 8 and up). A left click is A, right B, middle
Start for `pressed()`; menus and lists follow the pointer's row, the launcher, calculator and keyboard its cell. The
clipboard is kit entries 81-83 (above), in device RAM, at most 8,000 bytes; OQ85.exe's Edit menu copies it to and
from Windows.

## Space
The system ROM (v0.7: OWL 85 1.0, game saves (decision 57) and the interrupt hook (decision 62)) has about 3.4 KB free (`python3 tools/build_sysrom.py` prints the budget). The kit
is entered through glue that copies the `$F0` block into each function's own parameters (decision 55). v0.4 had
10,282 free before the kit; v0.2 used 3,672, stage 1 (v0.1) 3,604.

## Files
| File | What |
|---|---|
| `owl/sysrom/sysrom.owfc` | the system ROM |
| `owl/sysrom/sysext.owsc` | its card routines (jump table 7-10), in OWSC |
| `owl/sysrom/sysram.inc` | OS RAM, the boot info block, the clock chip settings layout, the boot screen |
| `owl/sysrom/font.inc` | the font, written by `tools/gen_sysfont.py` (the kit's digits and letters, punctuation added) |
| `owl/test/owl_stub.owfc` | a stand-in OWL for the tests |
| `tools/build_sysrom.py` | builds `build/sysrom.bin` with its checksum |
| `tests/test_boot.py` | every boot path and every error, emulator and RTL |
| `docs/images/boot_selftest.png`, `docs/images/boot_e4.png` | the self-test screen and the E4 screen, from the emulator |

## OWL 85 v1 (stages 2-5, 2026-12-10, decisions 46 and 47)
OWL is a resident **core** (`owl/owl.owsc`, compiled for `$8100`, running in place from board ROM slot A) and
**pages** it maps into slot B (`owl/ov/<page>.owsc`, each an OWSC library for `$A000` starting with `ov_main`). The
core saves its zero page while a page runs; core and pages share only OS RAM (`owl/abi/owl.owsc`: `OwlState` at
`$0300`, the card context, scratch). `tools/build_owl.py` builds them and the 256 KB board ROM (OWL in banks
0-12, banks 13-15 kept for PopPol's Quick brain, decision 51), and Ten 85 as a game cart of its own (`ten85.owp`): Arcade plays the cart that is in.

| Page | File | What |
|---|---|---|
| 0 | `owl/owl.owsc` | the core: start, the launcher (status bar, icons, cursor, PopPol, Y puts an icon in the Tray, Start opens the icon's menu, OWL held opens the Tray, Select asks PopPol), starting programs, the page runner, the launcher's resume record |
| 1 | `owl/gen/owl_tiles.bin` | the art tiles, copied to tile RAM at start |
| 2 | `owl/ov/boot.owsc` | logo and chime, mounting the card, the boot decision, the boot count and diary, reopening the place |
| 3 | `owl/ov/setup.owsc` | first-run setup, device part: PopPol's hello, the buttons, the date and time, the clock style |
| 4 | `owl/ov/profile.owsc` | the profile part: name (keyboard), colour, PopPol on or off |
| 5 | `owl/ov/card.owsc` | a blank card (Format, the first choice when it is empty) and a damaged header (Repair, Format), or Start without card |
| 6 | `owl/ov/system.owsc` | the System screen: about, the clock, the power-on options, reset settings |
| 7 | `owl/ov/drives.owsc` | Drives: a tab per slot, by what is in it (decision 64): a drive (size, free space, its files: open, delete, card info) or a game (name, play); command 2 is card info alone |
| 8 | `owl/ov/settings.owsc` | Settings: this OQ 85 (the system volume, set the date and time, logo, chime, clock, cart at power-on; decision 67), your card (diary), PopPol |
| 9 | `owl/ov/tray.owsc` | the Tray (PopPol's line at the top); command 4 is the launcher's Start menu for an icon (decision 65) |
| 10 | `owl/ov/tests.owsc` | the System screen's tests: buttons, colour bars, sound, memory card check |
| 11 | `owl/ov/ask.owsc` | Ask PopPol |
| 12 | `owl/ov/notebook.owsc` | Notebook: the list of notes (new, open, delete) |
| 13 | `owl/ov/time.owsc` | Time: clock, timer, stopwatch, alarm (the alarm in the clock chip, `$2E-$30`; the kit's frame wait rings it over any app, decision 66) |
| 14 | `owl/ov/util.owsc` | Utilities: calculator (decimals, four places, + - x / %), dice, memory monitor (looks only), the System screen |
| 15 | `owl/ov/noteedit.owsc` | Notebook's editor and the on-screen keyboard (`owl/lib/keyboard.owsc`) |
| 16 | `owl/ov/listen.owsc` | Listen: the three built-in songs (a ROM page of their own, from `owl/songs/*.txt` by `tools/owa.py`) and the card's songs; they play on behind OWL's other apps |
| 17 | `owl/ov/arcade.owsc` | Arcade: the games in the top and side slots and the games installed on the card; best scores, the game's saves; install and remove |
| 18 | `owl/ov/dtools.owsc` | Drives' tools (decision 66): file info, copy, check the card, erase all files, card info |
| 19 | `owl/ov/dname.owsc` | Drives' naming tools: rename a file, rename the card (the keyboard) |
| 20 | `owl/ov/howto.owsc` | How do I...? (from Ask): ten short answers |
| 21 | `owl/ov/notetools.owsc` | Notebook's tools (decision 82): the editor's Start menu (mark, copy, cut, paste, copy the note, word count, delete, undo), Ctrl+C/X/V/A, a new note from the clipboard; the editor's state waits in `NoteState` at `$02C0` while this page runs |
| 22 | `owl/ov/link.owsc` | Drives' link cable (decision 82): send a file to another OQ 85, or receive one (contract section 10) |

Shared code: `owl/lib/ui.owsc` (screen, text, input, card helpers; every page has its own copy, the compiler's
`--prune` leaves out what a page does not use), `owl/lib/clock.owsc`, `owl/lib/tray.owsc`, `owl/lib/cardfmt.owsc`, `owl/lib/files.owsc` (the Files box), `owl/lib/keyboard.owsc`.

**Where to go next** (page 2): back from a program -> the launcher; OWL held -> safe start (the card is left alone);
A held, or "a cart starts at power-on: always", with a cart -> start it, no logo; Start+Select -> the System screen;
no valid device settings -> first-run setup; a game alone in the side slot -> start it after the logo; a blank card ->
Format or Start without card; a damaged header -> Repair, Format or Start without card; no profile -> the profile
part; no card -> the launcher as a guest; else the launcher, reopening the page that was open at power-off (B held
skips that).

**The logo:** the OWL mark, the word OWL and "OSTIE WORKS" on black, fade in, the chime (C5 E5 G5 C6, then a C major
chord), fade out: 2 seconds; any button skips it once setup is done; Settings turns the logo and the chime off.

| File | What |
|---|---|
| `tools/gen_owl_art.py` | the art (mark, word, icons, cursor, PopPol, colour swatches), palette fades and chime, into `owl/gen/` (generated, not committed) |
| `tools/build_owl.py` | the core, the pages, Ten 85 and the board ROM, into `build/owl/` |
| `tests/test_owl.py` | the card routines, setup, every boot decision, the launcher and every page, places across a power-off; RTL = emulator |
| `docs/images/owl_logo.png`, `docs/images/owl_launcher.png` | the logo and the launcher, from the emulator |

Run it: `python3 tools/build_owl.py`, then load `build/owl/board_rom.bin` in OQ85.exe (**Board ROM (OWL): Choose...**)
and power on: first-run setup, as on a new machine.

Try stage 1 alone: `python3 tools/build_sysrom.py`, then
`python3 emu/oq85_emu.py build/sysrom.bin --board station --frames 20 --png boot.png --scale 2` (the test board's
board ROM is not an OWL image, so this one ends on the E4 screen with the beeps; add `--wav boot.wav` to hear them).

## Shelved: OQ-GPU 85 at boot (decision 73, dropped by decision 83; never built)
Kept as history: `$FFEE` is now the board's mouse register (decision 82).
The boot info block gains the card's 4 ID bytes at `$0234-$0237` and its version becomes 1; the boot waits up to about
250 ms for a card to say it is ready; `sys_launch` and `sl_back` each write `$FFEE` (CARD_CTRL) once. Contract section 13.
