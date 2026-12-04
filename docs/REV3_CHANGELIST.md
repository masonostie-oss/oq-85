# OQ 85 REV3 change list

> **Update 2026-12-04:** this list is partly superseded. R3-4 (SPI) is **cancelled**; the clock becomes a bus-attached chip and a second pad line (`PAD_STATE3`) takes one freed pin. The multiplier gains a MAC accumulator. No second tile layer in REV3. See `docs/DECISIONS.md`.


**Status (2026-12-03): package 1 built and verified (R3-0 one screen, R3-1 SYS block). R3-2 to R3-6 not started.**

Decided: one screen for the whole family (400x200, 4bpp, 8 MHz), plus sections 1 to 3 of the Phase 2.5 talk.
Parked: standard bank interface, pin plan and shuttle (but see "Pins" below, it comes back sooner than planned).

Every change goes through the same loop: RTL, RTL unit test, emulator, parity ROM, full `run_tests.sh`. The mutation run is repeated at the end with new mutations.

## What changes

| # | Change | RTL | Emulator | New parity ROM |
|---|---|---|---|---|
| R3-0 | One screen: remove Pocket mode and the `bin_mode` pin | ppu, psg, top | remove `station_mode` | existing ROMs re-checked |
| R3-1 | SYS block: ID, capabilities, native size, IRQ cause latch | new `oq_sys.sv`, top | new | 14_sys |
| R3-2 | Timer | new `oq_timer.sv` | new | 15_timer |
| R3-3 | 8x8 multiplier | new `oq_mul.sv` | new | 16_mul |
| R3-4 | SPI storage port | new `oq_spi.sv`, top (+4 pins) | new, `spi_in` | 17_spi |
| R3-5 | Palette banks and sprite palette select | ppu | ppu | 18_palbank |
| R3-6 | Tile attribute map (flips, palette bank, priority, 9th tile bit) | ppu | ppu | 19_attrmap |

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
| $8082 | SYS_CAPS | RO | bit0 attribute map, 1 sprite palette, 2 timer, 3 multiplier, 4 SPI. Each bit is set in the same package that builds the feature, so it reads $00 today |
| $8083 | SYS_CAPS2 | RO | reserved, reads 0 |
| $8084 | SYS_RES_W | RO | native width in 8-pixel tiles: 50 |
| $8085 | SYS_RES_H | RO | native height in tiles: 25 |
| $8086 | SYS_IRQ_CAUSE | RW1C | bit0 VBlank, 1 LYC, 2 DMA, 3 link, 4 timer, 5 SPI |
| $8087-$808F | | | reserved, read 0 |

- Built as `rtl/oq_sys.sv`. The latch samples the four existing sources (VBlank, LYC, DMA done, link done) on every clk. They are one-clk pulses, so a cause bit is already set when the CPU reads in the cycle after the event. Timer and SPI inputs are tied off until those blocks exist. A clear that lands in the same clk as a new pulse loses to the pulse.
- `SYS_IRQ_CAUSE` is a sticky latch set when a source raises its IRQ. DMA done and link done are one-cycle pulses today, so a handler cannot tell who fired. The CPU still sees one merged IRQ line. Per-block flags are unchanged.
- Reserved decode: $8090-$80FF reads 0 and ignores writes until a block is assigned. Planned: timer $8090, multiplier $80A0, SPI $80B0, $80C0-$80FF free.

## R3-2 Timer ($8090-$809F)
- `TIMER_CNT_L/H` $8090/91 RO. `TIMER_RELOAD_L/H` $8092/93 RW.
- `TIMER_CTRL` $8094: bit7 enable, bit6 IRQ enable, bit5 auto-reload (0 = one-shot), bits 1:0 prescale /1, /8, /64, /1024 of the system cycle.
- `TIMER_STAT` $8095 RW1C: bit0 expired.
- Counts down; at zero it sets the flag, raises the IRQ if enabled, then reloads (auto-reload) or stops. Enabling loads the count from reload.
- Example: prescale /64, reload 125 gives a 1 ms tick. Longest period is 65536 x 1024 / 8 MHz = 8.4 s.

## R3-3 Multiplier ($80A0-$80AF)
- `MUL_A` $80A0, `MUL_B` $80A1 RW. `MUL_CTRL` $80A2 bit0 signed. `MUL_RES_L/H` $80A3/A4 RO.
- Result is registered and valid one system cycle after the last write. Every instruction takes at least 3 cycles, so a read is always ready.

## R3-4 SPI storage port ($80B0-$80BF)
- `SPI_DATA` $80B0: write starts a transfer, read returns the last received byte.
- `SPI_DIV` $80B1: SCK = 8 MHz / (2 x (DIV + 1)). DIV = 9 gives 400 kHz for SD card start-up.
- `SPI_CTRL` $80B2: bit0 chip select asserted (pin low), bit6 IRQ enable.
- `SPI_STAT` $80B3: bit7 busy RO, bit0 done RW1C.
- Mode 0, MSB first. Writes to `SPI_DATA` while busy are ignored (like the link port).
- New pins: `spi_sck`, `spi_mosi`, `spi_miso`, `spi_cs_n`.
- Testbench gets an SPI device model (`+spi=XX` byte shifted out on MISO); the emulator takes `spi_in`.

## R3-5 Palette banks and sprite palette select
- Palette storage: 4 banks x 16 entries x 6 bits (384 flops, 288 more than now). Four banks of 16 cover all 64 RGB222 colors.
- The existing window $8010-$801F shows the bank selected by `PPU_PAL_BANK` ($800A, bits 1:0). Reset selects bank 0, and all banks reset to the current default palette, so nothing changes for software that ignores banks.
- Sprites: OAM attribute bits 1:0 select the bank. Bit 2 is tile ID bit 8, so sprites can reach all 512 tiles like the background. Bit 3 stays reserved. Existing software writes 0 in bits 3:0.
- Index 0 stays transparent for sprites; priority rules are unchanged (they test the index, not the color).
- Background color 0 is per bank: a pixel with index 0 shows `pal[bank][0]` of its tile's bank. There is no single global backdrop.

## R3-6 Tile attribute map
- `PPU_ATTR_HI` $800B, same style as `PPU_MAP_HI`. New register `PPU_CTRL2` $800C: bit 0 ATTR_EN (default 0, timing and output identical to today), other bits reserved for later (for example a window layer).
- One attribute byte per tile, same size and layout as the tile map (64x32 = 2 KB): bit7 BG priority over sprites, bit6 Y flip, bit5 X flip, bit3 tile ID bit 8 (512 tiles), bits 1:0 palette bank, bits 4 and 2 reserved.
- Fetch: the PPU makes one memory request per dot and a tile spans 8 dots, so there are 8 slots per tile. Today it uses 5 (map, then 4 tile bytes). With attributes the order must be map, attribute, then the 4 tile bytes, because the flip and tile bit 8 change the tile address. That is 6 of 8 slots but it moves the tile fetch one slot later, so the pixel buffers fill one dot later; the RTL test has to prove they are still ready in time. With ATTR_EN = 0 the old order and timing are kept exactly.
- 512 tiles need 16 KB of tile data space.

## Pins (comes back sooner than planned)
Today 53 signals. REV3 removes `bin_mode` (-1) and adds 4 SPI pins (+4): 56. That is the whole I/O count of a wafer.space half-width slot, with nothing spare. A shared data bus (-8) brings it to 48. So the parked pin plan has to be reopened before the pins are fixed. RTL work does not depend on it.

Options for the pin plan, noted now so they are not forgotten: the debug output `halted` could go (-1); the SPI port could share the link port's three pins plus one chip select (saves 3 pins, but then link and storage cannot be used at the same time); a shared data bus saves 8.

## Not in REV3
Bank interface, pin plan, on-chip RAM, more sprites, window layer, second scroll layer, DMA and audio changes. Cartridge header (minimum resolution) is a software format, in the Platform Contract doc.

## Order of delivery
1. R3-0 and R3-1 (the clean-up and the SYS block).
2. R3-2 to R3-4 (timer, multiplier, SPI).
3. R3-5 and R3-6 (video), then docs, the SoC map page and the mutation run with new mutations (timer prescale, reload, signed multiply, SPI divider, IRQ cause not cleared, attribute flips, tile bit 8, palette bank select).

## Decisions I need (defaults in bold)
1. Palette banks: **4 banks x 16 shared by BG and sprites**, or separate sets for sprites (twice the flops).
2. 9th tile ID bit (512 tiles) in the attribute byte: **yes**.
3. IRQ cause as a sticky latch: **yes**.
4. SPI pins added now as four ports: **yes**, pin plan reopened afterwards.
5. ATTR_EN in a new `PPU_CTRL2` register ($800C), `PPU_CTRL` bits 1:0 left reserved: **yes**.
6b. Background color 0 per bank (no global backdrop): **yes**.
6c. Sprite tile ID bit 8 in OAM attribute bit 2: **yes**.
6. Labels: **REV3, SYS_ID $85, SYS_REV $03**.
