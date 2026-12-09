# OWOS 85 boot (OWL Nano-8): the boot ROM and OWL's thin slice

The boot flow was approved by Mason on 2026-12-06 (decision 40; the design is the "OWOS 85 boot flow v0" doc in the
Claude project). Power-on runs in five stages: **reset and self-test** (the system ROM, this folder), **boot logo**,
**where to go next**, **first-run setup**, then **the launcher**. Stages 2 to 5 are OWL in board ROM; the thin slice (see "Stage 2" below) does the logo, the decision and a bare launcher, and the rest comes in
later overlays. The system ROM is the part that must work when everything else is broken.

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
| `$020B-$020C` | system ROM version (0.2) |
| `$0210-$022F` | the clock chip's settings |
| `$0230-$0233` | warm signature |
| `$0240-$025F` | one 8-byte record each for board ROM, the side card, the top card and (v0.2) the program `sys_launch` checked last: result bits ([0] present [1] card header [2] program header [3] bank 0), kind, entry (2), slot B page, program type, size in banks (2) |

## Jump table (`$C008 + 8n`)
| n | Routine | In | Out |
|---|---|---|---|
| 0 | sys_info | | p2 = `$0200` |
| 1 | fletcher16 | p0 start, p2 end (even length) | r2 sum1, r3 sum2 |
| 2 | puts | p0 text (ends with 0), r4 row, r5 column | text on the boot screen's map |
| 3 | font_load | r4 tile page | 64 glyph tiles (ASCII `$20-$5F`) and the bar tile |
| 4 | sys_error | r4 code | the error screen and beeps; never returns |
| 5 | card_check | r4 source (0 board ROM, 1 side, 2 top) | r4 result bits; its record filled |
| 6 | sys_launch (v0.2) | r4 source (0 board ROM, 1 side, 2 top, 3 device RAM), r5 the program's first bank there | starts it the contract's way (headers checked, program RAM `$0030-$00EF` and `$0E00-$7FFF` cleared, both slots on the source at that base, slot A page 0, slot B the header's page, a fresh stack, the entry called); never returns if it starts; refused: r4 = the result bits. A program that returns goes back to OWL's entry |
| 7-63 | not in this ROM yet | | E9 |

These are a start; the Platform Contract's list (bank interface, card driver, input, sound, text input...) fills the
rest as OWL needs them. Entry numbers never move once v1 ships.

## Space
The system ROM (v0.2) uses 3,672 of its 16,384 bytes (3,416 of code, text, the 512-byte jump table and the 512-byte font, plus 256 bytes of fixed tables at `$FF00`); 12,712 are free. Stage 1 (v0.1) used 3,604.

## Files
| File | What |
|---|---|
| `owl/sysrom/sysrom.owfc` | the system ROM |
| `owl/sysrom/sysram.inc` | OS RAM, the boot info block, the clock chip settings layout, the boot screen |
| `owl/sysrom/font.inc` | the font, written by `tools/gen_sysfont.py` (the kit's digits and letters, punctuation added) |
| `owl/test/owl_stub.owfc` | a stand-in OWL for the tests |
| `tools/build_sysrom.py` | builds `build/sysrom.bin` with its checksum |
| `tools/test_boot.py` | every boot path and every error, emulator and RTL |
| `docs/boot_selftest.png`, `docs/boot_e4.png` | the self-test screen and the E4 screen, from the emulator |

## Stage 2: OWL in board ROM (the thin slice, 2026-12-09)
`owl/owl.owsc` is OWL: OWSC compiled for `$8100`, running in place from board ROM bank 0 (slot A page 0, slot B
page 1), art in page 2 copied to RAM at start. `tools/build_owl.py` builds it, Ten 85 and the board ROM (OWL in banks
0-1, Ten 85 in banks 2-3). What it does, in order (decision 43):
1. **Where to go next:** back from a program -> the launcher; A held with a cart in -> start it, no logo; Start+Select
   -> the System screen (a notice for now); a blank or bad side card -> a notice (repair and format come later); no
   top cart and a game in the side slot (a Pocket with only a game) -> start it after the logo; clock settings not
   valid -> the setup notice; else the launcher.
2. **The logo:** the OWL mark, the word OWL and "OSTIE WORKS" on black, fade in, the chime (C5 E5 G5 C6, then a C
   major chord on pulse 1, pulse 2 and wave), fade out: 2 seconds. Any button skips it once setup is done; the
   settings' logo-off and chime-off flags are honoured.
3. **The launcher:** status bar (OWL, the side card's state, the clock chip's time), eight icons in two rows (Drives,
   Notebook, Utilities, Time / Listen, Arcade, Spaces, Settings), a four-corner cursor, hints. A on Arcade starts Ten
   85 from board ROM through `sys_launch`; Start plays the cart; the other icons say they come in a later stage. A
   program that returns lands back in the launcher on the icon it was started from.

OWL keeps its state at `$0300-$030F` (OS RAM, so a program it starts does not clear it); `tools/test_owl.py` reads it.
Measured on the emulator: power-on to the launcher 2.36 s with the logo, 0.38 s with logo and chime off (RTL =
emulator, `tools/test_owl.py` part 5).

| File | What |
|---|---|
| `owl/owl.owsc` | OWL |
| `tools/gen_owl_art.py` | the art, palette fades, chime and text, into `owl/gen/` (generated, not committed) |
| `tools/build_owl.py` | OWL, Ten 85 and the board ROM, into `build/owl/` |
| `tools/test_owl.py` | the logo, every boot decision, the launcher, Ten 85 and a cart started and returning; RTL = emulator |
| `docs/OWSC_1_0_NOTES.md` | what hurt writing OWL in OWSC |
| `docs/owl_logo.png`, `docs/owl_launcher.png` | the logo and the launcher, from the emulator |

Run it: `python3 tools/build_owl.py`, then
`python3 emu/oq85_emu.py build/owl/sysrom.bin --brom build/owl/board_rom.bin --setup-done --window` (leave out
`--setup-done` to see the setup notice first; the test board's clock chip holds no settings).

Try stage 1 alone: `python3 tools/build_sysrom.py`, then
`python3 emu/oq85_emu.py build/sysrom.bin --board station --frames 20 --png boot.png --scale 2` (the test board's
board ROM is not an OWL image, so this one ends on the E4 screen with the beeps; add `--wav boot.wav` to hear them).
