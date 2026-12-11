# Synthesis and timing (Phase 5)

What these scripts tell you about the OQ-85 chip: whether it synthesizes cleanly, how many gates and flops it is,
how much silicon it takes on an open process (GF180MCU, 7-track 5 V cells), and whether its logic fits the 32 MHz
sub-tick clock.

```
pip install yowasp-yosys            # Yosys 0.40 or newer; apt's 0.33 cannot parse the RTL
sudo apt install yosys              # only for yosys-abc, which timing.py calls directly
scripts/synth/synth.sh --no-pdk     # checks and generic gate count (about 15 s, no download)
scripts/synth/synth.sh              # everything (about 2 minutes; fetches the GF180 cell library once)
python3 tools/test_owl_apps_rtl.py  # OWL apps on the chip RTL, cycle for cycle against the emulator (several minutes)
```

Results land in `build/synth/` (not committed). Set `YOSYS=` or `ABC=` to use other binaries.

| File | What it does |
|---|---|
| `read_rtl.ys` | reads the chip RTL (the list `scripts/run_tests.sh` lints) |
| `check.ys` | Yosys `check -assert`, fails on any latch, generic gate count (`generic_stat.txt`) |
| `get_gf180_lib.sh` | fetches the GF180MCU typical and slow corner cell libraries (pinned revision) and joins each into one `.lib` |
| `map_blocks.ys` | area and flops of each block on GF180 cells, typical corner (`blocks_area.txt`) |
| `synth.sh` | runs all of it; the whole chip is also mapped flat for each corner (`chip_area_*.txt`) |
| `timing_blif.ys`, `timing.py` | cuts every flop open, maps the logic between them with ABC and reports the worst path and each output pin's path per corner (`timing.txt`) |

## Results on the Phase 5 branch (2026-12-10)

* Clean: `check` reports 0 problems, no latches, no multiple drivers. The only warnings are the tri-state on
  `link_clk` (it needs a bidirectional pad) and "replacing memory with registers" (every RAM in the chip is flops).
* 1,843 flops and about 12,300 two-input gates (generic), against the roadmap's rough 880 flops and 7,200 gates.
  1,135 of the flops are memories: palette 384, sprite pixels 256, sprite X 72, sprite bank 16, tile rows 96,
  PSG wave RAM 128, PSG registers 119, CPU registers 64.
* About 0.31 mm² of cells on GF180 (whole chip mapped flat), so roughly 0.45 to 0.5 mm² of core before the pad
  ring. By block (typical corner, µm²): PPU 161,000, PSG 58,000, CPU 40,000, multiplier 23,000, IO and link 13,600,
  DMA 11,500, timer 7,800, top 4,000, interrupt controller 1,200.
* Timing, logic only (no wires, clock tree or pads). Corners: typical 25 °C, slow 125 °C, at a 5 V supply
  (slow = 4.5 V) and at a 3.3 V supply (slow = 3.0 V). The GF180 5 V cell library is characterized at both.

  | ns | 5 V typ | 5 V slow | 3.3 V typ | 3.3 V slow |
  |---|---|---|---|---|
  | worst path anywhere (multiplier, 2 sub-ticks = 62.5 ns) | 13.1 | 24.6 | 19.3 | 39.6 |
  | worst path outside the multiplier (PPU sprite line compare, 1 system cycle = 125 ns) | | | | 37.8 |
  | `mem_addr` pin | 1.8 | 3.4 | 2.7 | 5.5 |
  | `mem_we` pin | 1.0 | 1.9 | 1.5 | 3.1 |
  | `mem_en` pin | 7.1 | 13.5 | 10.7 | 22.2 |
  | memory read data into `m_rdata_q` (loads at the end of sub-tick 1) | 4.5 | 8.5 | 6.8 | 13.8 |
  | colour into the `pix_out` pin flops (every sub-tick; the pins are read in sub-tick 3) | 9.5 | 17.6 | 13.9 | 28.3 |
  | video sync, `pad_clk`, `wr_q`, sub-tick counter flops | ≤ 1.0 | ≤ 1.9 | ≤ 1.5 | ≤ 3.0 |
  | video pins, `pad_clk`, `pwm_out`, `link_tx`, `halted` (straight from flops) | 0.1 | 0.3 | 0.2 | 0.4 |

  At 5 V every path fits one 31.25 ns sub-tick even counted that strictly. At 3.3 V slow, the multiplier and the
  PPU sprite compare take longer than one sub-tick but have two and four, and every path checked that loads on a
  single sub-tick fits. Not yet done: a full static timing run with each multi-cycle path declared
  (OpenSTA with constraints), wire delay after placement, and pads.
* `mem_en` is decoded from the address (is it MMIO, is the PPU address on page $80), so it settles late:
  22 ns into the 62.5 ns memory slot at 3.3 V slow. The board should decode the memory chip select from
  `mem_addr` itself (ready by about 6 ns), or else count the memory's access time from `mem_en` plus the pad and
  board delay, which leaves roughly 30 ns for the memory at 3.3 V.

## At the pins, 3.3 V supply sagging to 3.0 V (slow corner, 125 °C)

Core cells at `ss_125C_3v00`; I/O pads from the GF180MCU I/O library (`gf180mcu_fd_io`, revision 2aeec51) at
`ss_125C_2v97`, the `bi_t` pad at its strongest drive and fast slew, driving 12 pF on the board (about 7 ns;
20 pF adds about 0.6 ns). Flop clock-to-output about 3 ns and setup about 0.5 ns from the `dffrnq` cell.
Still no wire delay or clock tree. Times are from the clock edge that starts the slot.

| | ns |
|---|---|
| `mem_addr` valid at the pin (from the start of sub-tick 0, or 2 for the PPU) | about 15 |
| `mem_we` high at the pin (from the start of sub-tick 1) | about 13 |
| `mem_en` valid at the pin | about 32 |
| read data must be at the `mem_rdata` pins by (input pad 3 ns, two muxes 2 ns, setup) | about 57 |
| memory time left, chip select decoded from `mem_addr` on the board | about 40, less board traces |
| memory time left, chip select from `mem_en` | about 25 |
| worst path anywhere, with clock-to-output and setup (multiplier, has 62.5 ns) | 43 |
| colour into the `pix_out` pin flops, with clock-to-output and setup (one sub-tick, 31.25 ns) | 32 |

So the chip makes 32 MHz at 3.0 V with memory of about 40 ns or faster on an address-decoded select. With a 55 ns
part the memory slot would need about 78 ns, a 39 ns sub-tick, so about 25.6 MHz (about 21 MHz if the select comes
from `mem_en`). The colour path into the video pin flops is about 0.6 ns over one sub-tick at this corner. The
pins are read in sub-tick 3, two sub-ticks later, so a late capture only shows for one sub-tick before it is put
right; loading those flops once per dot instead of every sub-tick would give that logic three sub-ticks.

## What Phase 5 changed in the RTL

* `hsync`, `vsync`, `blank_n` and `pix_out` are registered (`oq_ppu.sv`). The colour came out of the sprite
  comparators and the palette mux straight to the pins and glitched between pixels. All four now change one
  sub-tick after the dot, together, and hold through sub-tick 3 where every sampler reads them; the golden frame,
  the pixel tests and all 34 parity runs are unchanged.
* `pad_clk` is a flop (`oq_io_link.sv`), high for sub-tick 3 of each shifted bit, instead of `ce && clk`, a gated
  clock on a pin. Same rising edge as before; it now falls at the end of sub-tick 3 instead of halfway through.
  `oq_io_link` takes a new input `ce_pre` (sub-tick 2) for it. In `tb_periph`'s CE_DIV=1 mode, where every cycle
  is a system cycle, `pad_clk` stays high for the whole 16-bit scan.
* `import oq85_pkg::*;` moved from inside `oq_core8`, `oq_ppu` and `oq_sys` to the top of each file, because
  Yosys rejects an import inside a module.

These reopen the REV3 freeze (decision 39), at Mason's request on 2026-12-10, as Phase 5 synthesis findings.
