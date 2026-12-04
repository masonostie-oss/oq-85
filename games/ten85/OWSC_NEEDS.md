# What OWSC needs before the Ten 85 engine can be written in it (read from lang/owsc.py, 2026-12-04)

**What it has:** `let` (u8, i8, u16), `const`, `fn` with parameters and one return value, `if`/`else`, `while`, `return`, `asm { }` blocks, `mem_read(addr_lo)`, `mem_write`, `mmio_read`, `mmio_write`. Expressions are 8-bit, evaluated left to right with **no precedence**, operators `+ - & | ^ << >>`, conditions `== != < > <= >=`. `//` comments. Variables live in zero page ($30-$7F), parameters in $80-$BF (fixed slots, so **no recursion**), call arguments in $C0-$DF, temporaries in $E0-$EF.

**What Ten 85 needs and OWSC lacks:**
1. **Arrays and RAM above page 0.** `mem_read` and `mem_write` take an 8-bit address, so only page 0 is reachable, and the compiler's own variables fill most of it. The game needs about 300 bytes: 4 mats (flags + cards = 80), draw pile and discard pile (108), log, scores. Proposal: `let draw: u8[54] @ $0300;` with `draw[i]` as an expression and as an assignment target (index is u8, base is a constant 16-bit address). This is a few dozen lines in the compiler (address = base + index through a pointer pair, which the CPU does natively).
2. **`&&`, `||`, `!`** (or, as a fallback, writing nested `if`s). The rules engine has many compound conditions.
3. **`break`** (and ideally `continue`) inside `while`.
4. **Named variables inside `asm { }`** (already a Phase 3 item) so the PRNG step can be a short asm function that reads and writes four state bytes. A 32-bit shift-right with a conditional xor of `$80200003` needs the carry flag, which OWSC's `>>` does not expose.
5. **Constant tables in ROM** (`.incbin` or a `data` declaration, Phase 3) for the tile table, text and sound patterns. Not needed for the rules engine itself, needed for the game.
6. **Calling a function inside an expression more than 8 levels deep**: arguments pass through $C0-$DF, which is fine; the expression temporaries `$E0 + (label_seq % 15)` are reused modulo 15, which can collide in deep expressions. The compiler should allocate temporaries by nesting depth, or the engine must keep expressions shallow. Check with a test before relying on it.
7. **A test harness** that runs a compiled program headless in the emulator and compares RAM against the vectors (the emulator already has `OQ85Emulator`; this is a small Python script).

Plan: do 1, 2, 3 and 4 as one small compiler change with tests in `tools/test_toolchain.py`; keep every existing test and the 25 parity runs green.
