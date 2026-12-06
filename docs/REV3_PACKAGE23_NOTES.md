# REV3 packages 2 and 3: what was built (2026-12-06)

Everything below runs on the RTL and the emulator with identical traces, and the emulator is checked against the
spec by `tools/test_rev3.py`. `SYS_CAPS` now reads **$2F** (bit 0 attribute map, 1 sprite palette, 2 timer,
3 multiplier, 5 MAC accumulate). `oq_top` has **53** ports (the second pad data line).

## Package 2

### R3-7 Second pad and the 16-bit pad scan
| Addr | Name | Meaning |
|---|---|---|
| $8040 | PAD_STATE | pad 1: [7] Start [6] Select [5] B [4] A [3] Right [2] Left [1] Down [0] Up (unchanged) |
| $8041 | PAD_STATE2 | pad 1 extra: [0] OWL button [1] L [2] R [3] X [4] Y, [7:5] spare |
| $8042 | PAD_STATE3 | pad 2, same layout as PAD_STATE |
| $8043 | PAD_STATE4 | pad 2 extra, same layout as PAD_STATE2 (**my pick**, decision 35) |

- One scan every **272 cycles** (256 idle + 16 shifts, was 264): 16 bits, bit 15 first, on `pad_data` and the new
  `pad_data2` pin at once, sharing `pad_clk`. All four bytes change together at the end of the scan.
- An old 8-bit pad still works: PAD_STATE gets its 8 bits; PAD_STATE2 gets whatever the line idles at, so software
  should only trust PAD_STATE2/3/4 on hardware that has the 16-bit pads (the Platform Contract input model).
- Emulator: `pad_in2`, `pad_in3`, `pad_in4`; CLI `--pad2/--pad3/--pad4`; in the window Q/E = L/R, C/V = X/Y, O = OWL.
  Testbench: `+pad2 +pad3 +pad4`; parity ROM header `pad2= pad3= pad4=`.

### R3-2 Timer ($8090-$809F, `rtl/oq_timer.sv`)
As in the change list: `TIMER_CNT_L/H` RO, `TIMER_RELOAD_L/H`, `TIMER_CTRL` ([7] enable [6] IRQ enable [5] auto-reload
[1:0] prescale /1 /8 /64 /1024), `TIMER_STAT` [0] expired (W1C). Rules as built:
- A write that sets enable while stopped loads the counter from RELOAD and clears the prescaler. Rewriting CTRL
  with enable already set changes the other bits without reloading.
- Every prescaled tick decrements; the tick that reaches 0 sets the flag, pulses the IRQ (if bit 6) and reloads
  (auto) or stops with the counter at 0 and enable cleared (one-shot). Period = RELOAD ticks; RELOAD 0 = 65536.
- With /1 the first tick lands in the cycle of the enabling write, so the first expiry is RELOAD cycles after it.
- The IRQ joins the CPU's IRQ line and `SYS_IRQ_CAUSE` bit 4. Like the other sources, the cause bit is set only
  when the IRQ enable bit is on; the expired flag is set either way. A clear that lands with an expiry loses.
- The counter can change between reading L and H: read H, L, H (or stop the timer). No read latch was added.

### R3-3 Multiplier with MAC accumulate and ACC_SAT ($80A0-$80AF, `rtl/oq_mul.sv`)
Exactly `DECISIONS.md` section 2 and decisions 31-32. The product and the add are registered at the system-cycle
edge of the cycle that wrote `MUL_B`, so results are valid in the next cycle (allowed: 2). `poppol/kernels.py`
`MulEmulator` stays as the independent reference; `tools/test_rev3.py` runs parity ROM 16 and 20,000 random register
pokes on both and compares.

### R3-8 Sprite edge wrap
X compares modulo 512 and Y modulo 256 (decision 33). `demos/hwdemo/edges.owsc` now shows the last 4 columns and rows
at the left and top edges, and `tools/hwdemo_model.py` uses the same rule.

## Package 3

### R3-5 Palette banks and sprite palette select
4 banks x 16 x RGB222. `PPU_PAL_BANK` ($800A, bits 1:0) picks the bank seen in the $8010-$801F window; every bank
resets to the default palette. OAM attribute bits 1:0 pick a sprite's bank, bit 2 is tile ID bit 8, bit 3 stays
reserved. Background colour 0 is per bank (no global backdrop); with the background switched off a pixel shows bank
0 colour 0.

### R3-6 Tile attribute map
`PPU_ATTR_HI` ($800B, reset **$00**, my pick: any default overlaps something, boot code sets it) and `PPU_CTRL2`
($800C) bit 0 ATTR_EN. Attribute byte per tile: [7] BG priority over sprites, [6] Y flip, [5] X flip, [3] tile ID
bit 8, [1:0] palette bank; bits 4 and 2 reserved (ignored). With ATTR_EN = 0 the fetch order and timing are exactly
as before. With ATTR_EN = 1 the order is map, attribute, then the 4 tile bytes (subs 0-5 of each 8-dot tile); the
buffers still swap at sub 7, so the pixels are ready in time (the picture checks below scroll by odd amounts in X and
Y, so the first and last columns are covered). A sprite pixel shows over BG colour 0, or over any BG pixel when
neither the sprite's priority bit nor the tile's BG-priority bit is set.

### Decision 34: the two hardware-demo extras (Mason, 2026-12-06: both, opt-in)
- **`PPU_CTRL2` bit 1 LYC_HBLANK.** When set, the LYC flag and IRQ come when h 400 (the start of the blank) of line
  LYC begins, instead of at h 0 of that line. A raster split can then be an interrupt handler that writes inside the
  blank (`22_lyc_ovf` logs 12 handlers, each on line LYC with the hblank bit set). Off at reset: nothing changes.
- **`PPU_OVF_LY` ($800D, RO).** The first line that dropped a sprite this frame, $FF when none; reset with the
  overflow flag at the end of line 224.
- **Known quirk (unchanged, both flags):** sprites for line 0 are evaluated in the blank of line 224, just before the
  overflow flag and `PPU_OVF_LY` are reset, so an overflow on line 0 is never reported. Worth fixing at the freeze
  (reset at the end of line 223 instead); not changed here because nothing asked for it.

## Tests added
| Test | What |
|---|---|
| `sim/tb_periph.sv` | 16-bit two-pad scan (all four bytes, 272-cycle period, one update step), timer (reset values, periods at every prescale, one-shot, RELOAD 0, stop / restart, IRQ width, clear vs expiry), multiplier (2 x 160 products, MAC chains with wrap, ACC load / clear, ACC_SAT at 12 values x 32 shifts); at ce every clock and every 4th: 130 checks |
| parity ROMs | 09_pad (extended: four bytes), 07_sprites (extended: wrap), 15_timer, 16_mul (generated), 18_palbank, 19_attrmap, 22_lyc_ovf (generated); 17 stays unused (was SPI) |
| `tools/test_rev3.py` | the emulator against the spec: multiplier vs MulEmulator, timer periods and logs, pad, the last frames of 18 and 19 against a picture drawn from memory by the spec's rules, decision 34 logs |
| `tools/mutate_emu.py` | 27 new mutations (timer prescale, reload, IRQ, cause bit set / cleared, signed multiply, accumulate, ACC_CLR, ACC_SAT shift and clamp, pad byte order, second pad, sprite wrap, attribute flips, tile bit 8, BG and sprite bank, BG priority, window bank select, LYC_HBLANK, overflow line); 6 old patterns updated to the new code. **Run 2026-12-06: 67 of 67 caught** (the first run found one blind spot, the timer's cause bit after a clear, closed in parity ROM 15, and one equivalent mutation, replaced) |

## Not done here
- The SoC map page (`OQ 85 SoC Map.html`) still shows REV2 with the Pocket/Station split; it needs a rewrite of its
  own, not a patch.
- The cost numbers (flops, gates) are estimates until real synthesis (Phase 5).
