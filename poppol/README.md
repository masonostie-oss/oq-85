# PopPol 85 kernels (W4)

The inner loops of the PopPol 85 brain written for OQ-CORE8 and timed on the cycle-exact emulator. Status: **MEASURED** for the matrix products, attention dot products and requantisation (in software and through `ACC_SAT`); the rest of a token's work (norms, softmax, SiLU, residual adds, sampling) is still an **estimate**, about 20% of a token.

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
| **chosen:** ternary, base-3 byte, tables within 4 KB, requant through ACC_SAT | **5.25** in the group loop, 6.0 with row overhead (48 inputs) | **6.7 to 7.2 tok/s** | **2.9 to 3.1 tok/s** |
| same, requant in software (no ACC_SAT) | | 6.3 to 6.8 | 2.8 to 3.0 |
| ternary, 2-bit packing + remap (withdrawn) | 7.75 (48 inputs) | row loops about 30% slower, a token about 15% slower | |
| int8 with MAC accumulate (fallback) | **14** per MAC, 15.4 with row overhead | 4.2 to 4.4 | 1.8 to 1.9 |

Ranges: full context (32 tokens) to half context; prompt tokens skip the vocabulary head and run about 15% faster. A 20-token exchange (8-token prompt, 12-token reply) on the chosen Quick plan is about 2.6 s.

- **Deep clears the 1.5 tokens/s bar** on both kernels: ternary with a wide margin, int8 + accumulate narrowly. RAM is Deep's real limit: 10 KB of K/V plus 4 KB of tables plus about 1.5 KB of buffers is about 15.5 of the 16 KB app RAM.
- **Decisions taken from these numbers (2026-12-06, `docs/DECISIONS.md`):** 25 base-3 byte instead of the remap table; 30 groups of 4 for gate+up and the head, groups of 3 for QKV, O and down (tables within 4 KB, Quick brain about 30 KB of board ROM instead of 26 KB); 31 `ACC_SAT` joins the REV3 multiplier; 32 multiplier results may take up to 2 cycles (software cannot tell up to 3).
- The table build (all 81 sums of 4 activations, 16-bit) costs about 1,940 cycles per group of 4 inputs. It pays off for matrices with many rows and dominates the ones with few rows, which is why those use groups of 3.

## How the kernels work
- **Ternary, base-3 byte.** Each group of 4 weights is one byte whose value is the offset of that weight pattern in the group's table (slot offset + 2 x the base-3 number of the 4 trits). Still 4 trits per byte; 81 of 256 byte values are used. The row loop per group: `ldi_p r5,[p0]+` (byte straight into the table pointer's low half), two loads and `add`/`adc` into a 16-bit sum in r2:r3, plus `ldi r4,#page` when the table page changes: 18 to 21 cycles per 4 weights. The tables are 162 bytes, one per page. With the remap table (2 bits per trit) the byte has to be looked up first: +10 cycles per group.
- **int8 with MAC accumulate.** Per MAC: load weight, store `MUL_A`, load activation, store `MUL_B` (14 cycles; this is the floor on OQ-CORE8). Per row: clear the accumulator, read 3 bytes, store, loop: 69 cycles.
- Both keep r7 (the stack pointer) untouched, so interrupts can stay on. Weights stream through the cartridge window with the code in system ROM (memory-model rule F1). Register pressure is the real constraint: the three pointer pairs use r0 to r5, leaving r6 as the only scratch register.
- **Requant** (16-bit sum to int8: arithmetic shift right by S, saturate) measures about 62 cycles per value in software at S = 3 (about 9 more per extra shift), about 26 through `ACC_SAT` (write the sum into ACC_M/ACC_H, read one byte), and a single read at the end of an int8 row. Around 600 values per Quick layer.
- The multiplier is not in the RTL or emulator yet. `MulEmulator` adds it as DECISIONS section 2 specifies, including `ACC_SAT` and an optional result latency; stores and loads use the emulator's normal MMIO timing.

## Not covered yet
- The glue estimate in `bench.py` (`glue_estimate`, `head_extra`) comes from instruction counts, not runs.
- No trained model: quality of ternary at 108K is still the open question (needs the toy training run).
- int8 without the accumulate mode was not written (paper estimate stays at about 36 to 60 cycles per MAC).
- Bank switching is not modelled: ternary matrices are at most 6 KB (one bank each); the int8 head (24 KB for Quick) needs two banks.
