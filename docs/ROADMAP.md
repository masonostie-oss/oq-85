# OQ 85 roadmap (as of 2026-12-03)

## Done
| Phase | What | Evidence |
|---|---|---|
| 0 | Spec lock, REV2 (`spec/oq85_spec.json` is the single source of numbers) | generates RTL headers, assembler tables, emulator constants |
| 1A | OQ-PPU RTL | pixel dump tests, golden frame |
| 1B | CPU, PSG, DMA, link/pad, top-level bus | 184 CPU checks (x2 clocking), 23 peripheral checks (x2), full-chip tests on Pocket and Station, strict lint |
| 2 | Emulator, assembler, compiler on REV2; trace parity | 48 of 48 RTL vs emulator runs identical, 29 of 29 mutations caught |
| 2.5a | REV3 package 1: one 400x200 screen (Pocket mode and `bin_mode` pin removed), SYS block at $8080 (ID, caps, native size, IRQ cause latch, reserved decode) | strict lint clean, 51 peripheral checks (x2), 34 full-chip checks with a real 4bpp golden frame (0 of 80,000 pixels differ), 25 of 25 parity runs identical, 41 of 41 mutations caught |
| - | SoC map page | published artifact (still shows REV2, to be updated in package 3) |

## Open decisions (before the spec is frozen for a fab)
1. Hardware additions (REV3): multiplier (easy), per-tile attributes with palette banks and tile flip (medium, biggest value), more sprites (medium). Banking stays a board-level mapper.
2. Pin plan: the chip has about 52 signals now (bin_mode removed), 56 once SPI is added. Tiny Tapeout gives 8 in, 8 out, 8 bidirectional. A shared bidirectional data bus cuts it to about 45.
3. Target shuttle: Tiny Tapeout (130 nm, small, too few pins as designed) or a wafer.space GF180 slot (180 nm, 56 I/O on the half-width slot, 1,000 dies).
4. Memory access budget: 2 bus clocks (about 125 ns Pocket, 62.5 ns Station). Station is the tight one for ROM and SRAM.

## Decisions made in Phase 2.5 (2026-12-03)
- One screen for the whole OQ 85 family: 400x200, 4bpp, 8 MHz, 60 Hz. Pocket and Station run identical software; they differ in body, ports and extras, not resolution. The Pocket 200x100 / 2bpp mode and the compatibility-mode ideas are dropped.
- Aspect ratio is 2:1 for every future device (OQ 90 and the Portal, Slate and Folio lines): only resolution and physical size grow, in whole-number steps (800x400 and up).
- Scaling: up by whole numbers only, never down. Software declares a minimum resolution in the cartridge header. The board scaler handles monitor shape (1080p = 4x, 1440p = 6x, 4K = 9x, black borders); software never sees it.
- Approved for REV3: ID and capability register, reserved MMIO space, IRQ status register (section 1); timer, SPI storage port, 8x8 multiplier (section 2); sprite palette select and a tile attribute map with palette banks and flips (section 3).
- Parked for later: standard bank-switch interface (5), pin plan and shuttle choice (6, including the shared data bus).
- REV3 change list approved and package 1 (R3-0, R3-1) built. Packages 2 (timer, multiplier, SPI) and 3 (palette banks, attribute map) remain. Pin count after REV3 is about 56 (bin_mode out, 4 SPI pins in), so the pin plan must be reopened before pins are fixed.
- Still to write: the Platform Contract doc; earlier plan was the REV3 change list for review, then the "Ostie Platform Contract" doc (memory map, boot, ID register, cartridge header, bank interface).

## Next
| Phase | What |
|---|---|
| 2.5 | REV3 packages 2 and 3 (R3-2 to R3-6), same loop: RTL, tests, emulator, parity ROM, mutation run; then update the SoC map page |
| 3 | owsc comment lexer, named variables in asm{}, .incbin |
| 3.5 | A real demo or small game on both machines (Station 4bpp picture, scrolling, sprites, sound). Independent check that the RTL is not only self-consistent |
| 4 | OWOS Nano-8 and OWL |
| 5 | FPGA prototype with real SRAM, then real synthesis and timing at 16 and 32 MHz, address-hold check, then shuttle |

## Known gaps
- Parity proves emulator = RTL, not that the RTL is the right design. Phase 3.5 covers that.
- Gate count (about 7,200 gates, 880 flops) is a rough Yosys estimate, not a timing-clean synthesis.
- Link slave not covered by parity. No emulator audio. The Station golden frame is now a real 4bpp test card, but still not a real game picture (Phase 3.5).
- Address hold after the write strobe depends on clock-to-output skew (Phase 1B note); settle in Phase 5.
- Guidebooks (SoC, OWFC, OWSC, "for dummies") wait until after Phase 3.
