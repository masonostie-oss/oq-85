# OQ 85 REV2 — Phase 1B decisions and contracts

Status: Phase 1B RTL complete (CPU, PPU, PSG, DMA, link/pad, top). Tests: `bash scripts/run_tests.sh`.

## Clocks
| | Pocket 85 | Station 85 |
|---|---|---|
| system cycle (`ce`) | 4 MHz | 8 MHz |
| subtick clock `clk` (4 per system cycle) | 16 MHz | 32 MHz |
| PSG enable | 4 MHz | 4 MHz (`oq_top` divides `ce` by 2) |
| video | 60.02 Hz | 60.02 Hz |

PSG always runs from a 4 MHz enable so a song sounds identical on both devices.

## Memory bus (oq_top)
One system cycle = 4 subticks.
- sub 0-1: CPU or DMA slot. Address valid from the start of sub 0. Write strobe `mem_we` is a flop, high in sub 1 only. Read data latched at the end of sub 1.
- sub 2-3: PPU slot. Data sampled at the `ce` edge.
- Each access has 2 clk periods: **62.5 ns on Pocket, 31.25 ns on Station**. DECIDED: this is fine. The chip is built with modern fabrication (Tiny Tapeout or similar), so the external memory is whatever fast SRAM/ROM that process and board can handle. It does not need to be 1985-speed parts. Only the architecture (8-bit load/store RISC, tile PPU, 4-channel PSG) is the 1985-style part.
- Open pin-level item: address-hold after the write strobe depends on clock-to-output skew. Settle it in Phase 5.
- MMIO page `$80xx` never reaches the external memory (`mem_en` low, `mem_we` masked). Unmapped MMIO reads return 0.

## Contracts the CPU core requires of the top level (all implemented in oq_top)
1. `bus_we` stays high while the CPU is stalled. The top writes once per assertion and ignores the held strobe. Back-to-back stores (IRQ entry, CALL) are separate writes and all go out.
2. `bus_rdata` is not latched inside the core. The top holds read data steady from sub 2 to the `ce` edge.
3. DMA takes the bus from the first full system cycle after it was started. The start cycle's CPU write is not treated as a DMA write.
4. IRQ sources are one-clk pulses. The CPU latches them on any clk.

## DMA semantics (documented, no RTL change)
- Fill: 1 byte per system cycle. Fill value = `DMA_SRC_L`.
- Copy: 2 system cycles per byte, **forward only**. Overlapping copy with `dst = src+1` smears the first byte. Use non-overlapping ranges.
- `DMA_CTRL` bit 0 is stored but does nothing (reserved). Start = bit 7.
- Length 0 does not start. A running transfer cannot be aborted; writes to its registers are ignored.
- DMA can read and write MMIO space (for example copy a palette table into `$8010`).

## PSG
- Pulse channels: lowest note ~240 Hz at 4 MHz (period 2047). Bass belongs on the wavetable channel (~61 Hz). Accepted for now.
- No length counters. Sounds stop via envelope decay or the channel mask.

## Link port
- Master half-period = 4 system cycles (about 500 kHz on Pocket, 1 MHz on Station).
- Slave (`LINK_CTRL` bit 6 = 0) shifts on the external `link_clk`. A slave must be armed before the master starts. Needs an external pull-down on `link_clk`.
- Transfer = 8 bits MSB first. Both ends receive the other's byte.

## Assembler/compiler rules still to enforce (Phase 2/3)
- `LDI_P Rd,[Pn]` where Rd is a half of Pn: the load wins over the pointer increment. Reject in `owfc.py`.
- pid 3 is reserved (reads as `$0000`). Reject in `owfc.py`.

## Not done yet
- `owfc.py`, `owsc.py`, `oq85_emu.py` still need to be moved onto REV2 (Phase 2 parity).
- Station-format smoke ROM (4bpp tiles) and Station golden frame.
- PPU sprites are covered only by the standalone PPU test, not by the full-chip test.
