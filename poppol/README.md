# PopPol 85 kernels (W4)

The inner loops of the PopPol 85 brain written for OQ-CORE8 and timed on the cycle-exact emulator. Status: **MEASURED** for the matrix products, attention dot products and requantisation; the rest of a token's work (norms, softmax, SiLU, residual adds, sampling) is still an **estimate**, about 20% of a token.

    python3 poppol/test_poppol_kernels.py   # correctness and cycle checks, about 1 s
    python3 poppol/bench.py                 # every matrix of Quick and Deep, tokens per second, about 6 s
    python3 poppol/bench.py --md poppol/RESULTS.md

| File | What |
|---|---|
| `kernels.py` | OWFC generators for the kernels, the multiplier model, run-and-check helpers |
| `bench.py` | runs every matrix shape of the Quick and Deep models and adds up a token |
| `test_poppol_kernels.py` | multiplier model vs DECISIONS section 2, exact sums for every layout, cycle counts |
| `RESULTS.md` | the tables `bench.py` printed (2026-12-06) |

## Results (2026-12-06)
| | Cycles per weight (row loop) | Quick reply token | Deep reply token |
|---|---|---|---|
| ternary, 4 trits per byte, base-3 byte | **5.25** in the group loop, 6.0 with row overhead (48 inputs) | **5.8 to 6.8 tok/s** | **2.6 to 3.0 tok/s** |
| ternary, 2-bit packing + remap (decision 25 as written) | 7.75 (48 inputs) | row loops about 30% slower, a token about 15% slower | |
| int8 with MAC accumulate | **14** per MAC, 15.4 with row overhead | **4.1 to 4.2 tok/s** | **1.7 to 1.8 tok/s** |

Ranges: full context (32 tokens) to half context; prompt tokens skip the vocabulary head and run about 15% faster. A 20-token exchange (8-token prompt, 12-token reply) on ternary Quick is about 2.8 s.

- **Deep clears the 1.5 tokens/s bar** on both kernels: ternary with a wide margin (about 2.7 tok/s, still 2.65 if the estimated glue doubles), int8 + accumulate narrowly (1.7 to 1.8; 1.68 if the glue doubles). RAM is Deep's real limit: 10 KB of K/V plus 4 KB of tables plus about 1.5 KB of buffers is about 15.5 of the 16 KB app RAM.
- The table build (all 81 sums of 4 activations, 16-bit) costs about 1,940 cycles per group of 4 inputs. It pays off for matrices with many rows (QKV, gate+up, the head) and dominates the ones with few rows (O, down). Groups of 3 (27-entry tables, 3 trits per byte) are faster there and need a third of the table RAM; groups of 4 for the 128-wide down projection would need 8 KB of tables, which does not fit beside Quick's 9 KB K/V cache. The "tables within 4 KB" plan in `RESULTS.md` uses k=4 for gate+up and the head and k=3 for QKV, O and down: about +3.9 KB of board ROM for Quick (about 30 KB instead of 26 KB).

## How the kernels work
- **Ternary, base-3 byte.** Each group of 4 weights is one byte whose value is the offset of that weight pattern in the group's table (slot offset + 2 x the base-3 number of the 4 trits). Still 4 trits per byte; 81 of 256 byte values are used. The row loop per group: `ldi_p r5,[p0]+` (byte straight into the table pointer's low half), two loads and `add`/`adc` into a 16-bit sum in r2:r3, plus `ldi r4,#page` when the table page changes: 18 to 21 cycles per 4 weights. The tables are 162 bytes, one per page. With the remap table (2 bits per trit) the byte has to be looked up first: +10 cycles per group.
- **int8 with MAC accumulate.** Per MAC: load weight, store `MUL_A`, load activation, store `MUL_B` (14 cycles; this is the floor on OQ-CORE8). Per row: clear the accumulator, read 3 bytes, store, loop: 69 cycles.
- Both keep r7 (the stack pointer) untouched, so interrupts can stay on. Weights stream through the cartridge window with the code in system ROM (memory-model rule F1). Register pressure is the real constraint: the three pointer pairs use r0 to r5, leaving r6 as the only scratch register.
- **Requant** (16-bit sum to int8: arithmetic shift right by S, saturate) measures about 62 cycles per value at S = 3, about 9 more per extra shift. Around 600 values per Quick layer, so about 10% of a token.
- The multiplier is not in the RTL or emulator yet. `MulEmulator` adds it as DECISIONS section 2 specifies; stores and loads use the emulator's normal MMIO timing.

## Not covered yet
- The glue estimate in `bench.py` (`glue_estimate`, `head_extra`) comes from instruction counts, not runs.
- No trained model: quality of ternary at 108K is still the open question (needs the toy training run).
- int8 without the accumulate mode was not written (paper estimate stays at about 36 to 60 cycles per MAC).
- Bank switching is not modelled: ternary matrices are at most 6 KB (one bank each); the int8 head (24 KB for Quick) needs two banks.
