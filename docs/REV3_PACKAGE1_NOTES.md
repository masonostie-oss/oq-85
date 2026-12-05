# REV3 package 1: what changed

Done: R3-0 (one screen) and R3-1 (SYS block). Run `bash scripts/run_tests.sh` from the repo root.

Results: strict lint clean; CPU 184 checks (x2); peripherals 51 checks (x2, now includes oq_sys); full chip 34 checks, golden frame 0 of 80,000 pixels differ; PPU dump passes; 25 of 25 RTL-vs-emulator runs identical; 41 of 41 emulator mutations caught.

## R3-0 one screen
- Spec `video` is one flat block (400x200, 4bpp, h_total 592, v_total 225, 8 MHz). `spec_version` is OQ85-REV3.
- `bin_mode` is gone from top, PPU and PSG. PSG enable is `ce & psg_tog`. PPU_CTRL bits 1:0 are reserved (read 0, writes ignored).
- Emulator: no Pocket geometry or 2bpp path, no `--station`. Trace header is `# OQ85 trace v2`.
- Tests: `BIN` removed everywhere; new 4bpp test card with an independent golden render; parity ROMs run once each; mutation list updated (Pocket mutation replaced by 3 Station-path ones).

## R3-1 SYS block ($8080-$808F)
- `rtl/oq_sys.sv`: ID $85, REV $03, CAPS $00 (bits set as features land), CAPS2 $00, RES_W 50, RES_H 25, IRQ_CAUSE (RW1C, sticky, bits: 0 VBlank, 1 LYC, 2 DMA, 3 link, 4 timer, 5 reserved: the SPI port was cancelled).
- The sources are one-clk pulses, so the latch samples every clk; the bit is set before the CPU's read in the next cycle. A clear in the same clk as a pulse loses to the pulse.
- $8087-$80FF read 0 and ignore writes.
- Parity ROM `14_sys` covers readback, writes ignored, polled latch timing, partial clear, clear-while-IRQ-pending and a handler that alternates "clear seen bits" and "clear all".
- Spec has a new `sys` block; generators emit `SYS_*_VAL` to the RTL package and `SYS_*` addresses to `oq85_mmio.inc`.
- 8 new mutations cover the latch, bit mapping, size register, reserved reads and ID writability.

## Known
- The SoC map page still shows REV2; it is updated in package 3.
- Pin count is now about 52 (bin_mode gone); the SPI port is cancelled, the second pad data line (`PAD_STATE3`) takes one pin: 53 of 56 after REV3.
