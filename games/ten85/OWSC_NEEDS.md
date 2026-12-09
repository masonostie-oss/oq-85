# What OWSC needed for the Ten 85 engine, and what is done (2026-12-04)

Everything on the original list is done and tested (`tools/test_toolchain.py`); see `docs/OWSC_REFERENCE.md`.

| # | Need | Result |
|---|---|---|
| 1 | Arrays and RAM above page 0 | `let a: u8[N] @ $0300;`, auto-placed from `$0200`, 8-bit index, read and assign, compound assign |
| 2 | `&&` `||` `!` | with grouping and short-circuit, in `if` and `while` |
| 3 | `break` (and `continue`) | done, plus `else if` |
| 4 | Named variables in `asm { }` | `@name` for variables, arrays, constants, data and functions, `@name+1` |
| 5 | Constant tables in ROM | `data t = [..]`, `data s = "text"`, `data b = incbin("file")`; assembler `.incbin` |
| 6 | Temporaries that collide in deep expressions | fixed by moving temporaries and call arguments to the stack; nested calls in arguments and conditions now work |
| 7 | Headless test harness | **done 2026-12-04**: `tools/ten85_harness.py` pokes a position into emulator RAM, runs the engine to halt and compares the log, winners and final position with `vectors/`; compiler `--map` gives it the array addresses |
| 8 | `include` | **done 2026-12-04**: `include "file";`, relative, once-only, file and line in errors |
| 9 | **Zero-page locals overlay** | **done 2026-12-04**: locals live in a shared area above the globals; a function sits above all its callers, siblings share bytes. Engine: 67 -> 50 of 80 bytes; the table screen needs 10, so both fit one program (about 51 of 80) |
| 10 | `u16` and multiply | **done in OWSC 1.0 (2026-12-09, decision 44)**; not needed by the engine so far (all counts fit in 8 bits; the only 16-bit thing, the 400-cycle round limit, is two bytes by hand) |
| 11 | **Parameter slots were not shared** | **done 2026-12-05** (found 2026-12-04 while building play mode, where every parameter had its own slot and play mode used 63 of 64 bytes): parameters now sit in `$80-$BF` planned like locals, each function above its callers' parameters, siblings sharing; play mode uses 12. `--map` lists them under `param_space`. The engine's globals-instead-of-arguments workarounds were left in place |

Also found and fixed while doing this: `a - b - c` was evaluated right to left; branches reach only 128 bytes, so every loop body over about 60 instructions failed to assemble (now `jra`, a short or long jump); the old tokenizer rejected any `.` or odd character inside an `asm` block, including in comments.

First program written in the new OWSC: `games/ten85/engine/prng.owsc` (32-bit LFSR, seeding with warm-up, unbiased `rng_below`), matching all 6 frozen vectors.
