# OWSC reference (compiler `lang/owsc.py`, 2026-12-04)

OWSC is the small C-like language that compiles to OWFC assembly. Compile with
`python3 lang/owsc.py prog.owsc --bin -o prog.bin` (or leave off `--bin` for the OWFC text), then run with `python3 emu/oq85_emu.py prog.bin`.
A program is a list of declarations and statements; statements outside functions run first, then `main()` if there is one.

## Types and declarations
| | |
|---|---|
| `let x: u8 = 5;` | variable in zero page (`$30-$7F`); types `u8`, `i8`, `u16` (a `u16` is stored but expressions are 8-bit) |
| `let a: u8[40];` | RAM array, 1 to 256 elements, index is `u8`; placed automatically from `$0200` upward |
| `let a: u8[40] @ $0300;` | RAM array at a fixed address (not in page 0, not in the stack page `$0100-$01FF`, ends below `$8000`) |
| `data t = [1, 2, $FF];` | read-only table in ROM (up to 256 bytes); `t_len` is its length |
| `data s = "text\n";` | the same, from a string (escapes `\n \r \t \0 \\ \"`) |
| `data b = incbin("file.bin");` | the file's bytes, included by the assembler (path relative to the source file) |
| `const K = 3 + 4;` | compile-time constant (expressions are left to right, no precedence) |
| `fn f(a: u8, b: u8) -> u8 { ... }` | function; define it before it is used; **no recursion** (parameters have fixed slots in `$80-$BF`, shared by call chain) |

Arrays and `data` tables are read as `t[i]`; RAM arrays also take `t[i] = v;` and `+= -= &= |= ^=`. There is no bounds check.

## Programs in several files
`include "other.owsc";` on a line of its own pastes that file there. The path is relative to the file that contains the include; each file is pasted once, the first time it is met (so shared files may be included from several places, and cycles stop by themselves); nesting is limited to 16 levels. An error inside an included file is reported as `Line 12 of other.owsc: ...`. An `include` inside a block comment is ignored. Compiling from a string (no file) cannot include.
`python3 lang/owsc.py prog.owsc --bin -o prog.bin --map prog.json` also writes the **symbol map** (global variables with their zero-page addresses, arrays with address and length, data tables, functions) for test harnesses: `tools/ten85_harness.py` finds the engine's arrays this way.

## Statements
`x = e;` `x += e;` (also `-= &= |= ^=`) · `if cond { } else if cond { } else { }` · `while cond { }` · `break;` `continue;` · `return e;` · `mem_write(addr, e);` (page 0, constant address) · `mmio_write(off, e);` (`$80xx`, constant offset) · `asm { ... }`

## Expressions and conditions
- Expressions are 8-bit, evaluated **left to right with no operator precedence**: `a + b << 1` means `(a + b) << 1`. Use parentheses. Operators: `+ - & | ^ << >>`.
- Calls and reads: `f(x, y)`, `t[i]`, `mem_read(addr)` (page 0), `mmio_read(off)` (page `$80`).
- Conditions: `== != < <= > >=` (unsigned), combined with `&&`, `||`, `!` and parentheses. `&&` and `||` **short-circuit**. A bare expression is true when it is not 0. Conditions are only allowed after `if` and `while`.

## asm blocks
`asm { ... }` copies OWFC lines through. Inside, `@name` becomes the address of a variable (`$30`), a RAM array (`$0300`), a `data` table (its label), a constant (its value) or a function; `@name+1` adds an offset (for the high byte of a `u16`, say). Comments are `;` or `//`; braces inside comments are ignored.

## Registers and what the compiler uses
`r4` is the result of every expression, `r5` a scratch, `r0:r1` (p0) the array pointer, `r2:r3` (p1) scratch for calls and long jumps, `r7` the stack pointer (set to `$FF` at start). Temporaries and call arguments go on the stack, so calls nest anywhere in an expression. Keep `r7` untouched in asm; `r0` to `r5` may be overwritten.

## Long jumps
Branches reach only 128 bytes, so the compiler uses the assembler's `jra target` for every jump: a 2-byte branch when the target is in range, otherwise `ldi r2 / ldi r3 / jmp p1` (6 bytes). Use `jra` in hand-written asm too.

## Cost (emulator, 8 MHz)
Constants on the right of `+ - & | ^`, comparisons and shifts compile to single immediate instructions (a shift by a constant is written out). A variable shift count runs a loop. Ten 85's random byte (8 LFSR steps) costs about 2,100 cycles; seeding with the 16-byte warm-up about 33,500 (4.2 ms).

## Zero page
Zero page `$30-$7F` (80 bytes) holds the global variables first, in declaration order, then one shared area for the **locals of functions**. A function's locals sit above the locals of every function that can call it, so a callee never overwrites its caller, and functions that are never active at the same time (siblings) use the same bytes. This follows from the call graph, which the compiler measures in a first pass (a call written in an `asm` block as `@name` counts as a call). The consequences: a local does not keep its value between calls (give it a value when it is declared, or keep state in a global or an array), and the cost is the globals plus the longest chain of calls. The Ten 85 engine now uses 50 of the 80 bytes (23 global, 27 for the deepest chain; it was 67). `--map` lists every function's frame (`zero_page` in the map). Running out gives `out of Zero-Page variable space`. Parameters live in their own area `$80-$BF` (64 bytes) and are planned the same way: a function's parameters sit above the parameters of everything that can call it, and siblings share bytes, so the cost is the longest chain of calls, not the whole program (Ten 85 play mode needs 12 of the 64). A caller's parameters stay intact across any call it makes. Running out gives `out of Zero-Page parameter space`, naming the function. `--map` lists the frames under `param_space`.

## Limits
No multiplication, division or modulo (use shifts and masks); no `u16` arithmetic; no recursion; no forward calls (define before use); at most 256 elements per array; `mem_*` addresses must be constants.
