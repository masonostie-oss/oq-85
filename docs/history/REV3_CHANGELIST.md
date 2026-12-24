# OQ 85 REV3 change list

**Status: FROZEN 2026-12-06 (decision 39).** Packages 1, 2 and 3 and the two freeze-audit fixes are built and verified on the RTL and the emulator; any further chip change reopens the freeze. Package 1: R3-0 one screen, R3-1 SYS block. Package 2: R3-7 second pad, R3-2 timer, R3-3 multiplier with MAC accumulate and ACC_SAT, R3-8 sprite edge wrap. Package 3: R3-5 palette banks, R3-6 attribute map, and decision 34 (opt-in hblank LYC, overflow-line register). What was built, the rules as built and the tests: `docs/history/REV3_PACKAGE23_NOTES.md`. R3-4 (SPI) is CANCELLED (decision 1, 2026-12-04). Still open from this list: the SoC map page.

Decided: one screen for the whole family (400x200, 4bpp, 8 MHz), plus sections 1 to 3 of the Phase 2.5 talk.
Parked: standard bank interface, pin plan and shuttle (but see "Pins" below, it came back sooner than planned).

Every change goes through the same loop: RTL, RTL unit test, emulator, parity ROM, full `run_tests.sh`. The mutation run is repeated at the end with new mutations.

## Changes since this list was written (all LOCKED, see `DECISIONS.md`)
- **R3-4 SPI cancelled.** The real-time clock is a bus-attached chip (MC146818 style) behind the board mapper. `SYS_CAPS` bit 4 and `SYS_IRQ_CAUSE` bit 5 are reserved (the spec JSON no longer lists them; `oq_sys.sv` keeps the 6-bit latch with bit 5 unused).
- **R3-3 gains MAC accumulate** (24-bit accumulator; `MUL_CTRL` bits ACC_EN and ACC_CLR; ACC_L/M/H at $80A5-$80A7; `SYS_CAPS` bit 5). Full register table in `DECISIONS.md` section 2.
- **R3-3 gains ACC_SAT (2026-12-06, decision 31):** `MUL_CTRL` bits 7:3 = shift S, `ACC_SAT` $80A8 RO = accumulator >> S saturated to a signed byte. Results may take up to 2 cycles (decision 32).
- **New: `PAD_STATE2` ($8041)** (16-bit pad scan: bit 0 OWL button, bits 1 to 4 L, R, X, Y) and **`PAD_STATE3` ($8042)** (second controller, read in the same scan, on one of the freed SPI pins as a second pad data line).
- Sprite palettes stay shared (decision 3); no second tile layer and no extra sprites in REV3 (decisions 9 and 10).
- **New: R3-8 sprite edge wrap (2026-12-06, decision 33):** sprite X 504-511 and Y 248-255 count as just off the left or top edge, so sprites slide in instead of popping in. Found by the hardware demo.
- **New: decision 34 (2026-12-06, Mason, from the hardware demo):** `PPU_CTRL2` bit 1 LYC_HBLANK (the LYC flag and IRQ at the start of the blank of line LYC, off at reset) and `PPU_OVF_LY` $800D (first line that dropped a sprite this frame, $FF none).
- **New: decision 35 (2026-12-06, my picks):** pad 2's extra byte is readable as `PAD_STATE4` ($8043); the pad scan is 16 bits on both lines (272 cycles); `PPU_ATTR_HI` resets to $00.
- **Freeze audit fixes (2026-12-06, decisions 37 and 38):** the CPU no longer drops an interrupt pulse that arrives on the clock it enters an interrupt (the link in slave mode could); the sprite overflow flag and `PPU_OVF_LY` reset at h 400 of line 224, so line 0's overflow is reported. No gates, no pins. See `docs/history/REV3_FREEZE_AUDIT.md`.
- Pin count after REV3: 52 + 1 = **53 of 56** (`oq_top` has 53 ports since package 2).

## What changes
| # | Change | RTL | Emulator | New parity ROM |
|---|---|---|---|---|
| R3-0 | One screen: remove Pocket mode and the `bin_mode` pin | ppu, psg, top | remove `station_mode` | existing ROMs re-checked (**done**) |
| R3-1 | SYS block: ID, capabilities, native size, IRQ cause latch | new `oq_sys.sv`, top | new | 14_sys (**done**) |
| R3-2 | Timer | new `oq_timer.sv` | new | 15_timer (**done**) |
| R3-3 | 8x8 multiplier with MAC accumulate | new `oq_mul.sv` | new | 16_mul (**done**) |
| ~~R3-4~~ | ~~SPI storage port~~ **cancelled** | | | ~~17_spi~~ |
| R3-5 | Palette banks and sprite palette select | ppu | ppu | 18_palbank (**done**) |
| R3-6 | Tile attribute map (flips, palette bank, priority, 9th tile bit) | ppu | ppu | 19_attrmap (**done**) |
| R3-7 (new) | `PAD_STATE2`, `PAD_STATE3` (and `PAD_STATE4`), second pad data pin | io pad block, top | pad | 09_pad extended (**done**) |
| R3-8 (new) | Sprite edge wrap: X compared modulo 512, Y modulo 256 | ppu | ppu | 07_sprites extended, `demos/hwdemo/edges.owsc` (**done**) |
| D34 (new) | LYC at the start of the blank (opt-in), first overflow line | ppu | ppu | 22_lyc_ovf (**done**) |

## R3-0 One screen
- Spec: delete `video.pocket`, make `video` a single block (400x200, 4bpp, 32 B/tile, 4 B/row, map 64x32, h_total 592, v_total 225, 8 MHz). `spec_version` becomes REV3.
- RTL: `bin_mode` input removed from top, PPU and PSG (PSG enable becomes `ce & psg_tog`, the current Station behaviour, so pitch does not change). The 14 `is_station` branches in the PPU collapse to the Station side. `PPU_CTRL` bits 1:0 stop being a mode field and become reserved (read 0, writes ignored); they are not reused, so old code that wrote them cannot switch anything on.
- Tests: `BIN` parameter removed from the testbenches. The Pocket golden frame test goes. In its place a Station golden frame of a real 4bpp picture (this also closes the open item from Phase 2).
- Emulator: Pocket geometry and 2bpp path removed.
- Parity: 24 ROMs run once instead of twice. Review needed for ROMs 06, 07, 08 and 11, which exercised mode switching or Pocket map widths; ROM 11 found the 10-bit dot counter bug through a mode change, and the 10-bit width stays.

## R3-1 SYS block ($8080-$808F)

| Addr | Name | Access | Meaning |
|---|---|---|---|
| $8080 | SYS_ID | RO | $85 |
| $8081 | SYS_REV | RO | $03 (spec revision; software should test the capability bits, not this) |
| $8082 | SYS_CAPS | RO | bit0 attribute map, 1 sprite palette, 2 timer, 3 multiplier, 4 (was SPI, now reserved), 5 MAC accumulate. Each bit is set in the same package that builds the feature, so it reads $00 today |
| $8083 | SYS_CAPS2 | RO | reserved, reads 0 |
| $8084 | SYS_RES_W | RO | native width in 8-pixel tiles: 50 |
| $8085 | SYS_RES_H | RO | native height in tiles: 25 |
| $8086 | SYS_IRQ_CAUSE | RW1C | bit0 VBlank, 1 LYC, 2 DMA, 3 link, 4 timer, 5 (was SPI, now reserved) |
| $8087-$808F | | | reserved, read 0 |

- Built as `rtl/oq_sys.sv`. The latch samples the four existing sources (VBlank, LYC, DMA done, link done) on every clk. They are one-clk pulses, so a cause bit is already set when the CPU reads in the cycle after the event. Timer input is tied off until that block exists. A clear that lands in the same clk as a new pulse loses to the pulse.
- `SYS_IRQ_CAUSE` is a sticky latch set when a source raises its IRQ. DMA done and link done are one-cycle pulses today, so a handler cannot tell who fired. The CPU still sees one merged IRQ line. Per-block flags are unchanged.
- Reserved decode: $8090-$80FF reads 0 and ignores writes until a block is assigned. Since package 2: timer $8090, multiplier $80A0; the old SPI slot $80B0 stays free; $80B0-$80FF reads 0. `PAD_STATE2/3/4` sit at $8041-$8043 next to `PAD_STATE`.

## R3-2 Timer ($8090-$809F)
- `TIMER_CNT_L/H` $8090/91 RO. `TIMER_RELOAD_L/H` $8092/93 RW.
- `TIMER_CTRL` $8094: bit7 enable, bit6 IRQ enable, bit5 auto-reload (0 = one-shot), bits 1:0 prescale /1, /8, /64, /1024 of the system cycle.
- `TIMER_STAT` $8095 RW1C: bit0 expired.
- Counts down; at zero it sets the flag, raises the IRQ if enabled, then reloads (auto-reload) or stops. Enabling loads the count from reload.
- Example: prescale /64, reload 125 gives a 1 ms tick. Longest period is 65536 x 1024 / 8 MHz = 8.4 s.
- Note (Review F8): a timer-driven music player would jitter LYC raster effects (one maskable IRQ); drive music from a VBlank tick.

## R3-3 Multiplier ($80A0-$80AF)
- `MUL_A` $80A0, `MUL_B` $80A1 RW. `MUL_CTRL` $80A2 bit0 signed, bit1 ACC_EN, bit2 ACC_CLR, bits 7:3 ACC_SAT shift. `MUL_RES_L/H` $80A3/A4 RO. `ACC_L/M/H` $80A5-$80A7 RW. `ACC_SAT` $80A8 RO.
- Results are valid no later than 2 system cycles after the `MUL_B` write (decision 32). The CPU's earliest read or next operand write is 3 cycles after the store, measured with the PopPol kernels, so the block may be pipelined.
- Full rules: `DECISIONS.md` section 2.

## ~~R3-4 SPI storage port ($80B0-$80BF)~~ CANCELLED
Dropped on 2026-12-04: the unified memory-mapped card replaced the storage port, and the clock chip goes behind the mapper. The old design (`SPI_DATA`, `SPI_DIV`, `SPI_CTRL`, `SPI_STAT`, four pins) is not built. No parity ROM 17, no testbench SPI model, no emulator `spi_in`.

## R3-5 Palette banks and sprite palette select
- Palette storage: 4 banks x 16 entries x 6 bits (384 flops, 288 more than now). Four banks of 16 cover all 64 RGB222 colors.
- The existing window $8010-$801F shows the bank selected by `PPU_PAL_BANK` ($800A, bits 1:0). Reset selects bank 0, and all banks reset to the current default palette, so nothing changes for software that ignores banks.
- Sprites: OAM attribute bits 1:0 select the bank (**shared with the background, decision 3**). Bit 2 is tile ID bit 8, so sprites can reach all 512 tiles like the background. Bit 3 stays reserved. Existing software writes 0 in bits 3:0.
- Index 0 stays transparent for sprites; priority rules are unchanged (they test the index, not the color).
- Background color 0 is per bank: a pixel with index 0 shows `pal[bank][0]` of its tile's bank. There is no single global backdrop.

## R3-6 Tile attribute map
- `PPU_ATTR_HI` $800B, same style as `PPU_MAP_HI`. New register `PPU_CTRL2` $800C: bit 0 ATTR_EN (default 0, timing and output identical to today), other bits reserved for later (for example a window layer).
- One attribute byte per tile, same size and layout as the tile map (64x32 = 2 KB): bit7 BG priority over sprites, bit6 Y flip, bit5 X flip, bit3 tile ID bit 8 (512 tiles), bits 1:0 palette bank, bits 4 and 2 reserved.
- Fetch: the PPU makes one memory request per dot and a tile spans 8 dots, so there are 8 slots per tile. Today it uses 5 (map, then 4 tile bytes). With attributes the order must be map, attribute, then the 4 tile bytes, because the flip and tile bit 8 change the tile address. That is 6 of 8 slots but it moves the tile fetch one slot later, so the pixel buffers fill one dot later; the RTL test has to prove they are still ready in time. With ATTR_EN = 0 the old order and timing are kept exactly.
- 512 tiles need 16 KB of tile data space.

## R3-8 Sprite edge wrap
- OAM evaluation keeps a sprite for line L when `(L - y) mod 256 < height` (8 or 16), instead of rejecting a negative difference.
- The compositor draws pixel `dx = (h - x) mod 512` when `dx < 8`, instead of requiring `h >= x`.
- Y 200-240 stays off screen (the hide value is 240). `tests/test_hwdemo.py`'s edge check flips from "shows nothing" to "shows the last 4 columns / rows" when this lands.

## Pins
Before REV3: 53 signals. REV3 removes `bin_mode` (-1): the RTL's `oq_top` has **52** ports today. SPI would have added 4 (to 56); it is cancelled. The second pad data line adds 1: **53 of 56** on wafer.space's default chip-on-board ring (decision 2). A shared data bus (-8) remains a later option; the `halted` debug output could also go (-1). The pin plan still has to be reopened and frozen (roadmap B3). RTL work does not depend on it.

## Not in REV3
Bank interface, pin plan, on-chip RAM, more sprites (8 per line, 32 total stand), window layer, second scroll layer, DMA and audio changes. Cartridge header (minimum resolution) is a software format, in the Platform Contract doc. `DMA_CTRL` bit 0 is stored but unused: documented as reserved, no function (decision 22).

## Order of delivery
1. R3-0 and R3-1 (the clean-up and the SYS block): **done**.
2. R3-7 (`PAD_STATE2/3`), R3-2 (timer), R3-3 (multiplier with accumulate), R3-8 (sprite edge wrap): **done 2026-12-06**.
3. R3-5 and R3-6 (video) and decision 34: **done 2026-12-06**, with docs and the mutation run with new mutations; the SoC map page was rewritten at the freeze (mutations: timer prescale, reload, signed multiply, accumulate, IRQ cause not cleared, attribute flips, tile bit 8, palette bank select, pad byte order).

## Decisions (original list; outcomes)
1. Palette banks: 4 banks x 16 shared by BG and sprites: **decided, shared**.
2. 9th tile ID bit (512 tiles) in the attribute byte: yes.
3. IRQ cause as a sticky latch: yes (built).
4. SPI pins added now: **reversed, SPI cancelled**.
5. ATTR_EN in a new `PPU_CTRL2` register ($800C), `PPU_CTRL` bits 1:0 left reserved: yes.
6b. Background color 0 per bank (no global backdrop): yes.
6c. Sprite tile ID bit 8 in OAM attribute bit 2: yes.
6. Labels: REV3, SYS_ID $85, SYS_REV $03.
