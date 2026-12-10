# OWSC 1.0 reference (compiler `lang/owsc.py`, 2026-12-09; `--library`, `--prune` and `--opt` added 2026-12-10)

New to OWSC? Start with the beginner's guide, `docs/OWSC_GUIDE.md`.

OWSC (Ostie Works Script Code) is the small language that compiles to OWFC assembly for the OQ 85. **Version 1.0
froze the grammar on 2026-12-09 (decision 44, master plan gate B):** from here on, a program that compiles keeps
compiling and keeps its meaning. New things may still be added (new statements, built-ins, types), but nothing in
this page changes meaning or goes away. The full grammar is in section 12.

Compile with `python3 lang/owsc.py prog.owsc --bin -o prog.bin` (leave out `--bin` to see the OWFC text) and run with
`python3 emu/oq85_emu.py prog.bin`. A program is a list of declarations and statements: statements outside functions
run first, in order, then `main()` if there is one.

## 1. A first look
```
struct Ball { x: u16, y: u8, dx: i8 }
let balls: Ball[8];
data names: *u8 = ["RED", "BLUE"];

fn move(b: *Ball) {
    b.x = b.x + b.dx;              // a u16 plus an i8: 16-bit, signed
    if b.x > 390 { b.dx = -b.dx; }
}

fn main() {
    for i in 0..8 {
        balls[i].x = (i as u16) * 48;
        balls[i].dx = 2;
    }
    loop { for i in 0..8 { move(&balls[i]); } }
}
```

## 2. Types
| Type | Size | What |
|---|---|---|
| `u8` `i8` | 1 byte | 0..255, -128..127 |
| `u16` `i16` | 2 bytes | 0..65,535, -32,768..32,767 (low byte first) |
| `*T` | 2 bytes | the address of a T (`*u8`, `*u16`, `*Card`, `**u8`) |
| `struct Name { ... }` | sum of its fields | fields at fixed offsets, in the order written, no padding |
| `T[N]` | N x size of T | an array; N from 1 to 32,768 |

Numbers are written `42`, `$2A`, `0x2A`, `%101010`, `0b101010` or `'A'`. A plain number has no type of its own: it
takes the width of what it is used with, and is 16-bit when it does not fit in 8 bits.

## 3. Declarations
| | |
|---|---|
| `let x: u8 = 5;` | a variable in zero page. Outside functions it is a global; inside, a local (see section 10) |
| `let x: u16 @ $40;` | a variable at a fixed zero-page address |
| `let r: u8 @ $8010;` | a variable at any fixed address: RAM, an MMIO register, the mapper (reads and writes go there) |
| `let a: u8[40];` `let w: u16[1000];` | an array in RAM, placed automatically from `$0200` (or `--ram-base`) |
| `let a: u8[40] @ $0300;` | an array at a fixed address (not page 0, not the stack page `$0100-$01FF`, not across `$8000`) |
| `let c: Card;` `let deck: Card[54];` `let bi: BootInfo @ $0200;` | a struct, or an array of them, in RAM |
| `struct Card { rank: u8, suit: u8, name: u8[8], next: *Card }` | a struct type; fields may be arrays, structs and pointers |
| `data t = [1, 2, $FF];` | a read-only table of bytes in ROM; `t_len` is its length |
| `data s = "text\n";` | the same, from a string (escapes `\n \r \t \0 \\ \" \' \xHH`; no 0 is added) |
| `data b = incbin("file.bin");` | the file's bytes (path relative to the source file); `b_len` is its size |
| `data w: u16 = [1000, &t, &f];` | a table of 16-bit values: numbers, `&name` addresses |
| `data msg: *u8 = ["HELLO", "BYE"];` | a table of pointers; each string gets its own 0-ended copy in ROM |
| `const K = 3 * 4 + 1;` | a compile-time constant (any expression of numbers and constants) |
| `fn f(a: u8, p: *Card) -> u16 { ... }` | a function. Parameters and results are numbers or pointers (pass a struct by `*`) |
| `fn f() in $8100..$A000 { ... }` | a function that must sit in that address range: placed first, checked when assembled |
| `extern fn sys_launch(src: u8 in r4, base: u8 in r5) -> u8 @ $C038;` | a routine at a fixed address taking its arguments in registers (section 8) |
| `include "other.owsc";` | paste a file here (section 9) |
| `import "kit.owsc" as kit;` | a module: its names are reached as `kit.name` (section 9) |

Functions may be called before they are written (forward calls), and struct types used before their `struct` line.
Variables, tables and constants must be declared before use. Names are letters, digits and `_`; these words are
reserved: `let fn data const struct extern import include if else while for in loop break continue return asm as
peek poke sizeof`.

## 4. Statements
- `x = e;` and `x op= e;` for `+ - * / % & | ^ << >>`. The left side is a variable, `a[i]`, `s.field`, `p.field`,
  `*p` or `p[i]`. A whole array or struct cannot be assigned.
- `if c { } else if c { } else { }` · `while c { }` · `loop { }` (until `break`)
- `for i in a..b { }` runs i = a, a+1, ..., b-1; `for i in a..=b { }` includes b (so `for i in 0..=255` runs 256
  times). The end is worked out once, before the first round. If `i` is not declared yet, the loop declares it: `u8`,
  or `u16` when either end needs 16 bits; write `for i: u16 in ...` to choose. `continue` goes on to the next value.
- `break;` `continue;` (innermost loop) · `return;` `return e;` (outside functions it stops the program)
- `f(x);` a call; `poke(addr, v);` `mem_write(a, v);` `mmio_write(off, v);` (below)
- `asm { ... }` (section 7)

## 5. Expressions
Operators, from tightest to loosest. Operators on one line have the same rank and work left to right.

| Rank | Operators | Notes |
|---|---|---|
| 1 | `f(x)` `a[i]` `s.field` | calls, indexing, fields (through a pointer too: `p.field`) |
| 2 | `-x` `~x` `!x` `&x` `*p` | negate, bitwise not, logical not (0 or 1), address of, the value at |
| 3 | `x as T` | convert: `as u8` keeps the low byte, `as u16` widens (an `i8` keeps its sign), `as *T` makes a pointer |
| 4 | `*` `/` `%` | multiply, divide, remainder |
| 5 | `+` `-` | |
| 6 | `<<` `>>` | `>>` of a signed value keeps the sign |
| 7 | `&` | bitwise and |
| 8 | `^` | bitwise exclusive or |
| 9 | `\|` | bitwise or |
| 10 | `==` `!=` `<` `<=` `>` `>=` | 1 when true, 0 when false; cannot be chained (`a < b < c` is an error) |
| 11 | `&&` | and, stops early |
| 12 | `\|\|` | or, stops early |

This is C's order with one change, the same as Rust, Go and Python: `& ^ |` bind tighter than comparisons, so
`x & 1 == 0` means `(x & 1) == 0` (decision 44). Use parentheses whenever it helps the reader.

**Widths and signs.** An operation works at the width of its wider operand: `u8 + u8` is 8-bit and wraps
(`200 + 100` is 44), `u8 + u16` is 16-bit. Cast first for a 16-bit result: `(a as u16) + b`. An operation is signed
when either operand is a signed variable or value (`i8`, `i16`); that changes `< <= > >=`, `/`, `%` and `>>`. Storing
a 16-bit value in an 8-bit place keeps the low byte.

**Pointers.** `&x` is the address of a variable, array, element, field, table or function; `"text"` is the address of
a 0-ended string in ROM. `*p` and `p[i]` read and write through a pointer (`p[i]` is `*(p + i)`); `p + n` moves by n
elements (n x the size of what it points to); `p - q` is the number of elements between them. `p.field` reaches a
field through a pointer to a struct.

**Built-ins.** `peek(addr)` reads a byte anywhere; `poke(addr, v)` writes one. `sizeof(T)` is the size of a type;
`len(a)` the number of elements of an array or table. Kept from 0.x: `mem_read(a)` / `mem_write(a, v)` (page 0; the
write takes a constant address) and `mmio_read(off)` / `mmio_write(off, v)` (`$80xx`). The MMIO register names
(`PPU_CTRL`, `MUL_A`, ...) are constants.

**Conditions** after `if` / `while` are any expression: 0 is false, anything else true.

## 6. What it costs
Constants on the right of `+ - & | ^`, comparisons and shifts become single immediate instructions (shifts by a
constant are written out). `*` uses the hardware multiplier (about 55 cycles for 8-bit, 85 for 16-bit, including the
call); multiplying or dividing an unsigned value by a power of two is a shift. `/` and `%` are a short routine (about
220 cycles 8-bit, 640 16-bit, 700 signed 16-bit; measured on the emulator at 8 MHz). Multiply, divide and modulo routines are added to the program only when it uses them. `*` saves the
multiplier's control register and puts it back, so it works while a program uses the MAC accumulator (PopPol), but
an interrupt handler must not use `*` while the main program does.

## 7. asm blocks
`asm { ... }` copies OWFC lines through. Inside, `@name` becomes the address of a variable (`$30`), an array or struct
in RAM (`$0300`), a table (its label), a function or extern, the value of a constant, or the size of a struct;
`@name+1` adds an offset (the high byte of a `u16`, say). Comments are `;` or `//`.
**Registers:** an 8-bit value is in `r4`; a 16-bit one in `r4` (low) and `r5` (high). `r0:r1` (p0) is the address
register, `r2:r3` (p1) holds the right side of 16-bit operations and is used by calls and long jumps, `r6` is kept by
the library routines, `r7` is the stack pointer. Keep `r7` and `r6` as they were; `r0` to `r5` may be changed.
A function's result is returned in `r4` (or `r4:r5`). Every jump uses `jra` (a short branch when in range, else a
6-byte long jump through `r2:r3`): use it in hand-written asm too.

## 8. Calling the system ROM: extern
`extern fn name(a: T in REG, ...) -> T in REG @ ADDRESS;` declares a routine that takes its arguments in registers.
An 8-bit argument goes in `r0`..`r6` (the first two default to `r4` and `r5`); a 16-bit one in `p0` (r0 high, r1 low),
`p1` (r2:r3), `p2` (r4 high, r5 low) or `r4` (r4 low, r5 high). The result is in `r4` (or `r4:r5`) unless another
register is named. OWL uses it for the jump table (`owl/BOOT.md`):
```
extern fn font_load(page: u8 in r4) @ $C020;
extern fn sys_launch(src: u8 in r4, base: u8 in r5) -> u8 @ $C038;
```

## 9. Programs in several files
`include "other.owsc";` on a line of its own pastes that file there (every name is shared). Paths are relative to the
including file; each file is pasted once, the first time it is met; nesting stops at 16 levels; errors name the file
and its own line (`Line 12 of other.owsc: ...`).

`import "kit.owsc" as kit;` on a line of its own brings in a **module**: everything the file declares at its top level
(functions, globals, tables, constants, structs, externs) is reached from the importing file as `kit.name`
(`kit.draw(3)`, `let p: kit.Point;`, `kit.MAX`), so two modules can both have a `count` or an `init`. Inside the
module, names are written plainly; `@name` in its asm works too. A file imported twice (even under two names) is
one module. A module's top-level statements run at the start of the program, in import order. The symbol map and
error messages write module names as `kit.draw`.

## 10. Zero page, locals and recursion
Zero page `$30-$7F` holds the globals first, in declaration order, then one shared area for the locals of
functions: a function's locals sit above the locals of every function that can call it, so functions that are never
active at the same time share bytes, and the cost is the globals plus the longest chain of calls. Parameters work
the same way in `$80-$BF`. So a local does not keep its value between calls, and **a function cannot call itself,
directly or through others** (the compiler says so). `--map` lists every frame. Both areas can be moved for OS code:
`--zp $30-$7F` and `--params $80-$BF` (or `zp=` and `params=` in `compile_program_ex`).

## 11. Compiler options
| | |
|---|---|
| `--bin -o out.bin` | assemble to a binary (otherwise print OWFC) |
| `--base $8100` | where the code starts (default `$C000`) |
| `--ram-base $0E00` | where automatic arrays start (default `$0200`; programs OWL starts use `$0E00`, OWL `$0300`) |
| `--program` | leave out the reset vector at `$FFFE`: the body of an `.owp` program |
| `--library` | no start code and no vector: functions only, entered by their labels; placed functions (`fn f() in lo..hi`) come first, so one placed function starts at the base address. Top-level statements, a global's `= value` included, are an error (give globals their values in a function). OWL's pages and the system ROM's card routines are libraries |
| `--prune` | leave out every function nothing reaches (from the start code, `main` and the placed functions), and the strings and data tables only those used; a program can include a big shared file and pay only for what it calls. OWL builds with it |
| `--opt` | the peephole pass (`lang/owsc_opt.py`): the same behaviour in less code (OWL: about 16% smaller). It removes loads of values a register already holds, push/pop pairs, the stack trip of call arguments, and branches over jumps (using OWFC's `jeq jne jcs jcc jmi jpl`, which reach anywhere). OWL builds with it |
| `--zp LO-HI`, `--params LO-HI` | the zero-page areas (above) |
| `--map map.json` | the symbol map: variables and their types, arrays with address, length and size, tables, structs with field offsets, functions, frames |

## 12. The grammar (frozen)
```
program    = { decl | stmt } ;
decl       = "const" NAME "=" expr ";"
           | "data" NAME [ ":" type ] "=" ( "[" [ expr { "," expr } [ "," ] ] "]" | STRING | "incbin" "(" STRING ")" ) ";"
           | "struct" NAME "{" { NAME ":" type [ "[" expr "]" ] ( "," | ";" ) } "}"
           | "extern" "fn" NAME "(" [ eparam { "," eparam } ] ")" [ "->" type [ "in" REG ] ] "@" expr ";"
           | "fn" NAME "(" [ NAME ":" type { "," NAME ":" type } ] ")" [ "->" type ] [ "in" expr ".." expr ] block
           | "include" STRING ";" | "import" STRING "as" NAME ";" ;          (each alone on its line)
eparam     = NAME ":" type [ "in" REG ] ;
type       = "u8" | "i8" | "u16" | "i16" | "*" type | NAME | NAME "." NAME ;
stmt       = "let" NAME ":" type [ "[" expr "]" ] [ "@" expr ] [ "=" expr ] ";"
           | "if" expr block { "else" "if" expr block } [ "else" block ]
           | "while" expr block | "loop" block
           | "for" NAME [ ":" type ] "in" expr ( ".." | "..=" ) expr block
           | "break" ";" | "continue" ";" | "return" [ expr ] ";"
           | "asm" "{" ASM-TEXT "}"
           | place ( "=" | "+=" | "-=" | "*=" | "/=" | "%=" | "&=" | "|=" | "^=" | "<<=" | ">>=" ) expr ";"
           | call ";" ;
block      = "{" { stmt } "}" ;
expr       = binary expression over `unary`, with the ranks of section 5 ;
unary      = { "-" | "~" | "!" | "&" | "*" } postfix { "as" type } ;
postfix    = primary { "[" expr "]" | "." NAME } ;
primary    = NUMBER | CHAR | STRING | NAME | NAME "." NAME | call | "(" expr ")"
           | "sizeof" "(" type ")" | "len" "(" NAME ")" ;
call       = NAME [ "." NAME ] "(" [ expr { "," expr } ] ")" ;
```
Comments are `// ...` and `/* ... */`. Semicolons after `let`, `break`, `return` and calls may be left out (0.x
allowed it), but write them.

## 13. Coming from OWSC 0.x
Every 0.x program in the repo compiles with 1.0 and means the same (`tools/test_owsc.py` checks it: the "port check"
compiles each one under the 0.x rules and the 1.0 rules and compares). What changed:
- **Operator order.** 0.x read `+ - & | ^ << >>` left to right with no ranks; 1.0 uses section 5. Only a chain that
  mixes operators without parentheses can change meaning (`a + b << 1` stays `(a + b) << 1`, but `a << 1 + b` becomes
  `a << (1 + b)`). `python3 tools/owsc_port_check.py file.owsc` names every function whose meaning changes.
- **`u16` is really 16-bit** (in 0.x it was stored as two bytes but computed with 8 bits).
- **`i8` is signed** in comparisons, `/`, `%` and `>>`.
- **New reserved words** (section 3): a variable or function called `in`, `for`, `loop`, `as`, `peek`, `poke`,
  `sizeof`, `struct`, `extern` or `import` must be renamed (OWL's `peek`/`poke` helpers became the built-ins).
- Arrays may be longer than 256 elements; a comparison is a value (`ok = a == b;`).
