# OQ 85 hardware demo (W2, roadmap A3)

One program that uses the parts of the chip Ten 85 does not: sprites at their limits, both scroll registers with a
raster split, DMA every frame (also into the palette, inside a horizontal blank), palette cycling and a mid-screen
palette change, all four sound channels and the pad.  It runs on the emulator and on the RTL with identical traces, and
every frame equals an independent model.

![the demo on the RTL](../../docs/images/hwdemo_rtl.png)

## Run it

    python3 tools/build_hwdemo.py                                  # build/hwdemo.img (load at $9800)
    python3 emu/oq85_emu.py build/hwdemo.img --base 0x9800 --window   # window: arrows move the ship, Z = A beeps, X = B flips
    python3 emu/oq85_emu.py build/hwdemo.img --base 0x9800 --frames 520 --wav build/hwdemo.wav --wav-loud   # 8.7 s of the tune
    python3 tests/test_hwdemo.py                                   # the checks below (needs Verilator, about 1 min)

The image is 26 KB: the start map (2 KB, cart `$9800`, slot A of the Platform Contract), the tile table (8 KB, cart
`$A000`, slot B) and the program (16 KB, `$C000`).

## What is on the screen

| Part | How | Hardware it uses |
|---|---|---|
| Status bar (lines 0-23): frame counter, pad bits, OVF, SCX, SCY | drawn unscrolled; the scroll registers are rewritten in the horizontal blank at the end of line 23 (LYC flag, polled) | raster split, `PPU_STAT` hblank bit |
| Playfield (lines 24-199) | scrolls right one pixel a frame round the whole 512-pixel map (9-bit `SCX`), and up and down 0-32 (`SCY`) | both scroll registers, map wrap |
| Rainbow stripe | four palette entries rotate every 4 frames | palette cycling |
| "Under water" below line 152 | seven palette entries replaced by one DMA copy in the blank of line 151; the full palette is copied back in the vertical blank | DMA into MMIO inside a 176-cycle window |
| Nine balls on line 100 | the ninth is one too many and is not drawn; the program reads the overflow flag back and shows it (OVF) | 8 sprites per line, overflow flag |
| Sixteen bouncing balls | over the full 400-pixel width; where they cross line 100 they lose too | 9-bit sprite X (`x_hi`), per-line limit |
| Four flags, top right | one tile with no flip, x flip, y flip, both | sprite flips |
| Two ghosts | behind the background: seen in the dark windows (colour 0), hidden by the bricks | sprite priority bit |
| The ship | arrows move it, B flips it, A plays a rising sweep | pad, pulse 1 sweep |
| Tune | lead on pulse 2, bass on the wave channel (our own wave shape in wave RAM), drums on noise | all four PSG channels, envelopes, sweep |
| Tiles | the PPU reads them straight from the cart window | cart fetch |

Every frame: one DMA copy of a shadow sprite table from RAM (`$7A00`) to OAM (`$7800`), one of the palette from RAM to
`$8010`, one of the water palette in line 151.  The start map comes from the cart in one 2 KB DMA copy.

## What `tests/test_hwdemo.py` checks

48 frames with a scripted pad (right, down through the row while pressing A and B, then up-left and A), run on the
RTL (`sim/tb_trace.sv` with the new `+padseq` and `+framedir`) and on the emulator:

1. traces identical cycle for cycle (2 million lines: every instruction, every bus write including DMA, a hash of
   every frame and of the audio output, the final state)
2. every whole frame the RTL put out equals the emulator's, pixel for pixel (47 frames)
3. frames 6-47 equal `tools/hwdemo_model.py`, a model written from the program's intent and the spec's sprite rules
4. the 9th ball on the row line is found and not drawn; OVF shows 1
5. every scroll and palette write with the display on lands in a blank; the split in line 23, the water in line 151
6. three DMA transfers a frame, and the 2 KB start map copied from the cart
7. the PSG writes of every music step and both A presses equal the model's; all four channels on; audio not silent
8. the PPU fetched from the cart window
9. the starter kit demo (`lang/kit_demo.owsc`) on the RTL: font unpacked to RAM tiles, text, a pad-driven sprite
10. sprites at the four screen edges (`edges.owsc`), see finding 1

Measured: the line 23 split writes land at h 425-448 and the water palette DMA at h 462-483 (the blank is h 400-575).
The row line has up to 11 sprites in range; 8 are drawn.

## Findings for REV3 (decided by Mason 2026-12-06: finding 1 = R3-8, decision 33; findings 2 and 3 = decision 34, both opt-in; all built in REV3 packages 2 and 3)

1. **Sprites cannot slide in from the left or top edge.** X is 9 bits and Y 8 bits, but the PPU compares without
   wrapping (`h_cnt >= spr_x`, and a negative `next_ly - y` is rejected), so x = 504-511 or y = 248-255 shows nothing
   instead of the sprite's right or bottom part. A sprite pops in at those edges; the right and bottom edges clip
   properly (measured on the RTL, `edges.owsc`). Fix: compare modulo 512 for X and modulo 256 for Y. It removes a
   comparator rather than adding one; the emulator changes the same way. The "hide" Y stays 240 (Ten 85 and the kit
   already use it); parity ROM 07 has one sprite at y 255 that would then show its last 7 rows. **Built** (package 2): the edge check now expects the wrap.
2. **Raster splits cost a busy loop.** The LYC flag and interrupt come at the start of the line (h 0), but writes must
   land in the blank (h 400-575), so a split means polling for 400 cycles and then working inside 176. Proposal: raise
   the LYC flag at the start of the blank of line LYC (h 400) instead, or add an hblank option, so a split can be an
   interrupt handler. **Built as an opt-in:** `PPU_CTRL2` bit 1 (LYC_HBLANK), decision 34; off at reset. Only parity ROMs 01, 06 and 14 use LYC today (06 writes the scroll from the LYC interrupt, so its writes land early in the line; parity compares RTL and emulator live, so no stored results would change).
3. **The sprite limit has time to spare.** OAM evaluation needs at most 24 + 8 x 8 = 88 of the 176 blank cycles; time
   would allow about 20 sprites a line, so 8 is an area choice, as `ROADMAP.md` already says. The data supports
   keeping 8. A cheap extra worth weighing: latch the line number of the first overflow (8 flops) so a program can
   rotate sprite order only where needed. **Built:** `PPU_OVF_LY` ($800D), decision 34.
4. **Sprites share the background palette.** The water change below line 152 also recoloured the balls' white
   highlights. More evidence for the sprite palette already on the package 2 list; no change to the list.
5. **RAM layout (Platform Contract, paper).** The default map (`$7000-$77FF`) and OAM (`$7800`) leave little room
   for a shadow sprite table; my first try put it at `$7600` inside the map. The contract's RAM map should name
   places for the map, OAM, a shadow OAM and a palette copy.
6. **OWSC (toolchain, not REV3).** A 9-bit X with only 8-bit arithmetic needs a low byte, a high byte and a carry test
   at every move; a 16-bit add and compare, or a carry test, would shorten the demo's movement code by about half.
