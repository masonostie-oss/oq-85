#!/usr/bin/env python3
"""OWSC 1.0 language tests: every operator at every width against Python, pointers, strings, structs, big arrays,
for loops, forward calls, extern calls, modules, placement, the compiler options, error messages, and the port check
(every program in the repo means the same under 0.x and 1.0 rules).
Run from the repo root:  python3 tools/test_owsc.py        (about 3 minutes)"""
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("tools", "asm", "lang", "emu"):
    sys.path.insert(0, str(ROOT / d))
import owfc, owsc, oq85_emu  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("ok    " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


OPT = "--opt" in sys.argv          # run every program through the peephole pass too (lang/owsc_opt.py)


def run(src, cycles=4_000_000, path=None, **kw):
    """Compile and run until the program's final `wai` (made a `hlt` here so the run stops there)."""
    if OPT and not kw.get("legacy"):
        kw["opt"] = True
    if path is not None:
        text = owsc.compile_program_ex(src, path=path, **kw)[0]
    else:
        text = owsc.compile_owsc(src, **kw)
    text = text.replace("    wai\n", "    hlt\n")
    e = oq85_emu.OQ85Emulator()
    e.load_rom(owfc.assemble(text))
    e.run(max_cycles=cycles, stop_on_halt=True)
    if not e.halted:
        raise SystemExit("test_owsc: a test program did not finish")
    return e


def word(e, a):
    return e.mem[a] | e.mem[a + 1] << 8


def error_of(src, **kw):
    try:
        owsc.compile_owsc(src, **kw)
    except owsc.OWSCError as exc:
        return str(exc)
    return None


def py_op(op, a, b, bits, signed):
    """What the chip should compute: C-like, wrapping, division toward 0."""
    m = (1 << bits) - 1

    def s(v):
        return v - (1 << bits) if signed and v >> (bits - 1) else v
    A, B = s(a), s(b)
    if op in ("/", "%"):
        if B == 0:
            return None
        q = abs(A) // abs(B) * (1 if (A < 0) == (B < 0) else -1)
        r = q if op == "/" else A - q * B
    elif op == "<<":
        r = A << b if b < bits else 0
    elif op == ">>":
        r = A >> b if b < bits else (-1 if A < 0 else 0)
    elif op in ("<", "<=", ">", ">=", "==", "!="):
        r = int(eval(f"{A} {op} {B}"))
    else:
        r = eval(f"{A} {op} {B}")
    return r & m


# ---- 1. every operator, every type, variables and constants on the right, against Python ----
random.seed(85)
OPS = ("+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>", "<", "<=", ">", ">=", "==", "!=")
for ty, bits, signed in (("u8", 8, False), ("i8", 8, True), ("u16", 16, False), ("i16", 16, True)):
    bad = []
    for op in OPS:
        for const_rhs in (False, True):
            top = 1 << bits
            if op in ("<<", ">>"):
                pairs = [(random.randrange(top), c) for c in (0, 1, 3, bits - 1, bits, 8 if bits == 16 else 2, 9 if bits == 16 else 5)]
            elif const_rhs:
                pairs = [(random.randrange(top), c) for c in (1, 2, 3, 7, 16, 100, top - 1, top >> 1)]
            else:
                pairs = [(random.randrange(top), random.randrange(top)) for _ in range(8)]
                pairs += [(0, 1), (top - 1, 1), (top >> 1, top - 1), (7, 3), (top - 7, 3)]
            sv = (lambda v: v - top if signed and v >> (bits - 1) else v)
            src = f"let a: {ty} = 0;\nlet b: {ty} = 0;\nlet out: {ty}[{len(pairs)}] @ $0300;\n"
            for i, (a, b) in enumerate(pairs):
                if const_rhs:
                    src += f"a = {sv(a)};\nout[{i}] = a {op} {b};\n"
                else:
                    src += f"a = {sv(a)};\nb = {sv(b)};\nout[{i}] = a {op} b;\n"
            e = run(src)
            got = [word(e, 0x300 + 2 * i) if bits == 16 else e.mem[0x300 + i] for i in range(len(pairs))]
            for (a, b), g in zip(pairs, got):
                want = py_op(op, a, b & (top - 1), bits, signed)
                if want is not None and g != want:
                    bad.append(f"{a} {op} {b} = {g}, want {want}{' (const)' if const_rhs else ''}")
    check(f"owsc 1.0: all 16 operators on {ty}, variables and constants, match Python" + (f" (bad: {bad[:3]})" if bad else ""), not bad)

# precedence (Rust/Go order: & ^ | above comparisons) and constants folded the same way
e = run("let x: u8 = 6;\nmem_write($10, 2 + 3 * 4);\nmem_write($11, x & 1 == 0);\nmem_write($12, 1 | 2 ^ 3 & 1);\n"
        "mem_write($13, 1 + 2 << 1 - 1);\nmem_write($14, x - 1 - 2 * 2);\nconst C = 2 + 3 * 4;\nmem_write($15, C);\n"
        "mem_write($16, x > 2 && x < 9 || x == 0);\nmem_write($17, 100 / 7 % 4);\nmem_write($18, -x & $FF);\n")
check("owsc 1.0: precedence: * over +, + over <<, & over ^ over |, bitwise over ==, == over && over ||",
      [e.mem[a] for a in range(0x10, 0x19)] == [14, 1, 1 | (2 ^ (3 & 1)), 3, 1, 14, 1, 2, 250])
check("owsc 1.0: comparisons cannot be chained", "chained" in (error_of("let a: u8 = 1 < 2 < 3;") or ""))

# ---- 2. values: casts, unary, comparisons as values, mixed widths ----
e = run("let a: u8 = 200;\nlet b: u8 = 100;\nlet w: u16 = (a as u16) + b;\nlet t: u16 = a + b;\nlet n: i8 = -5;\n"
        "let wn: i16 = n;\nlet big: u16 = 1000;\nlet lo: u8 = big as u8;\nlet m: u16 = big + a;\n"
        "mem_write($10, w >> 8);\nmem_write($11, t >> 8);\nmem_write($12, wn >> 8);\nmem_write($13, lo);\n"
        "mem_write($14, m >> 8);\nmem_write($15, -n);\nmem_write($16, ~a);\nmem_write($17, !a + !0);\n"
        "mem_write($18, (a > b) + (a == b) * 2);\nlet sx: i16 = n;\nmem_write($19, sx < 0);\n")
check("owsc 1.0: u8 + u8 wraps; cast first for a 16-bit sum; i8 widens with its sign; u16 as u8 keeps the low byte",
      e.mem[0x10] == 1 and e.mem[0x11] == 0 and e.mem[0x12] == 0xFF and e.mem[0x13] == 1000 & 255 and e.mem[0x14] == 1200 >> 8)
check("owsc 1.0: unary - ~ ! and comparisons as values (0 or 1)",
      e.mem[0x15] == 5 and e.mem[0x16] == 55 and e.mem[0x17] == 1 and e.mem[0x18] == 1 and e.mem[0x19] == 1)

# ---- 3. pointers, strings, word and pointer tables, big arrays, peek/poke, fixed addresses ----
e = run('''
data t = [10, 20, 30];
data w: u16 = [1000, 2000, &t];
data msgs: *u8 = ["HI", "THERE"];
let p: *u8 = &t;
let q: *u16 = &w;
mem_write($10, *p + p[2]);
let s: *u8 = msgs[1];
mem_write($11, s[0]);
mem_write($12, s[5]);
let v: u16 = q[1] + w[0];
poke($7100, v);
poke($7101, v >> 8);
p = p + 1;
mem_write($13, *p);
let pp: *u8 = w[2] as *u8;
mem_write($14, pp[1]);
let str: *u8 = "ABC";
mem_write($15, str[2]);
mem_write($16, len(t) + sizeof(u16) * 16);
let big: u16[1000];
let i: u16 = 0;
while i < 1000 { big[i] = i * 3; i += 1; }
let sum: u16 = 0;
for k: u16 in 0..1000 { sum += big[k]; }
poke($7102, sum);
poke($7103, sum >> 8);
mem_write($17, peek(&big[999] as u16 + 1));
let reg: u8 @ $7000;
reg = 77;
reg += 1;
mem_write($18, peek($7000));
let zpv: u8 @ $20;
zpv = 9;
mem_write($19, mem_read($20));
let bp: *u16 = &big[10];
*bp = 4242;
bp[1] += 1;
mem_write($1A, big[10] == 4242 && big[11] == 34);
''', cycles=20_000_000)
check("owsc 1.0: pointers (*p, p[i], p + 1), &table, strings and tables of strings",
      e.mem[0x10] == 40 and e.mem[0x11] == ord("T") and e.mem[0x12] == 0 and e.mem[0x13] == 20 and e.mem[0x15] == ord("C"))
check("owsc 1.0: u16 data tables, addresses in a table, len() and sizeof()",
      word(e, 0x7100) == 3000 and e.mem[0x14] == 20 and e.mem[0x16] == 3 + 32)
check("owsc 1.0: a u16 array of 1,000 elements with a 16-bit index; peek/poke at any address",
      word(e, 0x7102) == (sum(i * 3 for i in range(1000)) & 0xFFFF) and e.mem[0x17] == (999 * 3) >> 8)
check("owsc 1.0: scalars at a fixed address (RAM, zero page); *p = and p[i] += through a u16 pointer",
      e.mem[0x18] == 78 and e.mem[0x19] == 9 and e.mem[0x1A] == 1)

# ---- 4. structs ----
e = run('''
struct Card { rank: u8, suit: u8, score: u16, name: u8[4] }
struct Hand { count: u8, cards: Card[5] }
let c: Card;
let deck: Card[10];
let hand: Hand;
let fixed: Card @ $0600;
c.rank = 7;
c.score = 300;
c.name[2] = 65;
deck[3].rank = 9;
deck[3].score = c.score + 5;
deck[3].name[1] = c.name[2] + 1;
let pc: *Card = &deck[3];
pc.suit = 2;
pc.score += 10;
fixed.rank = 1;
let i: u8 = 3;
deck[i].suit += 3;
hand.cards[i].name[i] = 44;
let ph: *Hand = &hand;
ph.count = ph.cards[3].name[3] + 1;
mem_write($10, deck[3].rank);
mem_write($11, pc.suit);
mem_write($12, pc.score);
mem_write($13, pc.score >> 8);
mem_write($14, deck[3].name[1]);
mem_write($15, sizeof(Card) + sizeof(Hand));
mem_write($16, peek($0600));
mem_write($17, hand.count);
''')
check("owsc 1.0: struct fields, arrays of structs, arrays in structs, pointers to structs, compound assignment",
      e.mem[0x10] == 9 and e.mem[0x11] == 5 and word(e, 0x12) == 315 and e.mem[0x14] == 66 and e.mem[0x17] == 45)
check("owsc 1.0: sizeof(struct) and a struct at a fixed address", e.mem[0x15] == 8 + 41 and e.mem[0x16] == 1)

# ---- 5. for, loop, forward calls, extern ----
e = run('''
let s: u16 = 0;
for i in 0..10 { s += i; }
mem_write($10, s);
let n: u8 = 0;
for j in 0..=255 { n += 1; }
mem_write($11, n);
let k: u16 = 0;
for x: u16 in 250..260 { if x == 255 { continue; } k += 1; }
mem_write($12, k);
let lim: u8 = 5;
let c: u8 = 0;
for y in 0..lim { c += later(y); lim = 2; }
mem_write($13, c);
let z: u8 = 0;
loop { z += 1; if z == 7 { break; } }
mem_write($14, z);
for e2 in 5..2 { mem_write($15, 99); }
for e3 in 5..=4 { mem_write($15, 98); }
mem_write($16, twice(21));
let r: u16 = swap16($1234);
mem_write($17, r);
mem_write($18, r >> 8);
fn later(v: u8) -> u8 { return v * 2; }
extern fn twice(v: u8 in r4) -> u8 @ $E000;
extern fn swap16(v: u16 in p2) -> u16 in p0 @ $E010;
fn helpers() {
    asm {
        .org $E000
        add r4, r4
        ret
        .org $E010
        mov r0, r5          ; p2 is r4 (high) : r5 (low), p0 is r0 (high) : r1 (low)
        mov r1, r4
        ret
    }
}
''')
check("owsc 1.0: for a..b, for a..=255 (256 times), u16 loop variable, continue goes to the next value",
      e.mem[0x10] == 45 and e.mem[0x11] == 0 and e.mem[0x12] == 9)
check("owsc 1.0: the end of a for is read once; forward calls; loop/break; empty ranges run no times",
      e.mem[0x13] == 20 and e.mem[0x14] == 7 and e.mem[0x15] == 0)
check("owsc 1.0: extern fn with register arguments and results (r4, p2 in, p0 out)",
      e.mem[0x16] == 42 and word(e, 0x17) == 0x3412)

# ---- 6. modules ----
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    (d / "kit.owsc").write_text('''
import "util.owsc" as u;
struct Pt { x: u8, y: u8 }
let count: u8 = 0;
data tbl = [5, 6, 7];
const K = 40;
fn bump(p: *Pt) -> u8 { p.x += 1; count += 1; return u.dbl(p.x) + K; }
fn get(i: u8) -> u8 { return tbl[i] + tbl_len; }
fn asmy() -> u8 { asm { ldz r4, @count } }
''')
    (d / "util.owsc").write_text('fn dbl(v: u8) -> u8 { return v * 2; }\nlet count: u8 = 100;\n')
    (d / "main.owsc").write_text('''
import "kit.owsc" as kit;
import "util.owsc" as ut;
let count: u8 = 9;
let p: kit.Pt;
p.x = 1;
mem_write($10, kit.bump(&p));
mem_write($11, kit.count);
mem_write($12, count);
mem_write($13, kit.get(1));
mem_write($14, ut.dbl(4) + ut.count);
mem_write($15, kit.asmy());
mem_write($16, kit.K);
''')
    e = run((d / "main.owsc").read_text(), path=d / "main.owsc")
    check("owsc 1.0 modules: kit.fn(), kit.Struct, kit.CONST, kit.global; each module has its own names",
          e.mem[0x10] == 44 and e.mem[0x11] == 1 and e.mem[0x12] == 9 and e.mem[0x16] == 40)
    check("owsc 1.0 modules: data and _len inside a module, @name in a module's asm, one file imported twice is one module",
          e.mem[0x13] == 9 and e.mem[0x14] == 108 and e.mem[0x15] == 1)
    _, comp = owsc.compile_program_ex((d / "main.owsc").read_text(), path=d / "main.owsc")
    check("owsc 1.0 modules: the symbol map names module functions as kit.bump", "kit.bump" in owsc.symbol_map(comp)["funcs"])
    (d / "bad.owsc").write_text('import "kit.owsc" as kit;\nmem_write($10, kit.nothere(1));\n')
    (d / "bad2.owsc").write_text('let q: u8 = 1;\nimport "bad3.owsc" as b3;\n')
    (d / "bad3.owsc").write_text('fn f() {\n  let z: u8 = nope;\n}\n')
    m1 = m2 = ""
    try:
        owsc.compile_owsc((d / "bad.owsc").read_text(), path=d / "bad.owsc")
    except owsc.OWSCError as exc:
        m1 = str(exc)
    try:
        owsc.compile_owsc((d / "bad2.owsc").read_text(), path=d / "bad2.owsc")
    except owsc.OWSCError as exc:
        m2 = str(exc)
    check(f"owsc 1.0 modules: errors name kit.nothere and the module's own file and line ({m1!r}, {m2!r})",
          "kit.nothere" in m1 and m2.startswith("Line 2 of bad3.owsc"))

# ---- 7. placement, program mode, zero-page areas ----
lb = {}
owfc.assemble(owsc.compile_owsc("fn late() { mem_write($11, 2); }\nfn early() in $C000..$C100 { mem_write($10, 1); }\nearly();\nlate();\n"), labels_out=lb)
check("owsc 1.0: a function with `in lo..hi` is placed first, right after the top-level code", lb["early"] < lb["late"])
try:
    owfc.assemble(owsc.compile_owsc("fn early() in $C000..$C008 { mem_write($10, 1); mem_write($10, 1); }\nearly();\n"))
    msg = ""
except owfc.AssemblyError as exc:
    msg = str(exc)
check("owsc 1.0: a placed function that does not fit stops the build, naming it", "early" in msg)
check("owsc 1.0: program=True leaves out the reset vector (an .owp body)",
      ".word owsc_entry" not in owsc.compile_owsc("mem_write($10, 1);", base_addr=0x8100, program=True))
_, comp = owsc.compile_program_ex("let a: u8 = 1;\nfn f(x: u8) -> u8 { let y: u8 = x; return y; }\nmem_write($10, f(a));",
                                  zp=(0x40, 0x4F), params=(0xC0, 0xCF))
sm = owsc.symbol_map(comp)
check("owsc 1.0: zero-page areas for variables and parameters can be moved",
      sm["vars"]["a"] == 0x40 and sm["param_space"]["frames"]["f"]["base"] == 0xC0 and sm["zero_page"]["frames"]["f"]["base"] == 0x41)
check("owsc 1.0: running out of a moved area is reported", "Zero-Page" in (error_of("let a: u16 = 1;\nlet b: u16 = 2;", zp=(0x40, 0x42)) or ""))

# multiply keeps PopPol's MAC mode: the multiplier's control register is saved and put back
e = run("mmio_write(MUL_CTRL, $0B);\nlet a: u8 = 12;\nlet b: u8 = 11;\nmem_write($10, a * b);\nmem_write($11, mmio_read(MUL_CTRL));\n"
        "let w: u16 = 300;\nlet x: u16 = w * 7;\nmem_write($12, x);\nmem_write($13, x >> 8);")
check("owsc 1.0: * gives plain products even with the multiplier in signed MAC mode, and leaves MUL_CTRL as it was",
      e.mem[0x10] == 132 and e.mem[0x11] == 0x0B and word(e, 0x12) == 2100)

# ---- 8. error messages ----
for src, want in (("let in: u8 = 1;", "reserved word"), ("fn poke() {}", "built-in"), ("data t = [1];\nt[0] = 2;", "read-only"),
                  ("let x: u8 = 1;\nx;", "does nothing"), ("struct S { a: u8 }\nlet s: S;\nlet b: u8 = s;", "cannot be used as a number"),
                  ("let p: *u8 = 0;\nlet q: *u8 = 0;\nlet r: *u8 = p + q;", "two pointers"), ("let a: u8 = nope;", "unknown identifier 'nope'"),
                  ("fn f(a: u8) {}\nf(1, 2);", "expects 1 args"), ("struct S { a: u8 }\nlet s: S;\ns.b = 1;", "has no field 'b'"),
                  ("let x: u8 = 1;\nlet y: u8 = *x;", "needs a pointer"), ("fn f(n: u8) -> u8 { let t: u8 = n; return f(t); }\nf(1);", "calls itself"),
                  ("let a: u8[4];\na = 1;", "whole u8[4]"), ("extern fn g(a: u16) @ $C000;", "which register"), ("const Z = 1 / 0;", "division by zero")):
    msg = error_of(src) or ""
    check(f"owsc 1.0 error: {src.splitlines()[-1]!r} -> {msg!r}", want in msg)

# ---- 9. the port check: every program in the repo means the same under the 0.x rules and the 1.0 rules ----
gen_ok = (ROOT / "owl" / "gen" / "owl_cfg.owsc").exists() and (ROOT / "games" / "ten85" / "ui" / "_play_cfg.owsc").exists()
same, diff, skipped = 0, [], 0
WRITTEN_FOR_1_0 = ("owl/ov/", "owl/lib/", "owl/abi/", "docs/guide/")      # new since the freeze: 1.0 meaning only
for p in sorted(ROOT.rglob("*.owsc")):
    if "build" in p.parts or str(p.relative_to(ROOT)).replace("\\", "/").startswith(WRITTEN_FOR_1_0):
        continue
    src = p.read_text()
    base, rb = (0x8100, 0x0300) if p.name == "owl.owsc" else (0xC000, 0x0200)
    try:
        a = owsc.compile_program_ex(src, base_addr=base, path=p, ram_base=rb, legacy=True, fold=False)[0]
    except owsc.OWSCError:
        skipped += 1                               # a library file that needs its includer, or uses 1.0-only names
        continue
    b = owsc.compile_program_ex(src, base_addr=base, path=p, ram_base=rb, legacy="prec", fold=False)[0]
    if a == b:
        same += 1
    else:
        diff.append(str(p.relative_to(ROOT)))
check(f"owsc port check: {same} programs mean the same with 0.x and 1.0 operator rules ({skipped} library files skipped)"
      + (f"; DIFFERENT: {diff}" if diff else ""), not diff and same >= 6)

# ---- 10. added 2026-12-10 (additive under decision 44): --library, --prune, the beginner's guide ----
lib_src = "fn helper() -> u8 {\n    return 7;\n}\nfn entry() -> u8 in $A000..$BFFF {\n    return helper();\n}\n"
lib_text, _ = owsc.compile_program_ex(lib_src, base_addr=0xA000, program="library")
lib_labels: dict = {}
lib_img = owfc.assemble(lib_text, base_addr=0xA000, labels_out=lib_labels)
check("--library: no start code, no vector; the placed function first, at the base address",
      lib_labels.get("entry") == 0xA000 and "owsc_entry" not in lib_labels and len(lib_img) < 0x100)
check("--library: a top-level statement is an error",
      "no start code" in (error_of("let x: u8 = 1;\nfn f() {\n}\n", program="library") or ""))
pr_src = 'fn used() -> u8 {\n    return 1;\n}\nfn unused() {\n    poke($0300, "NEVER SHOWN"[0]);\n}\nfn main() {\n    poke($0300, used());\n}\n'
full, _ = owsc.compile_program_ex(pr_src)
pruned, pc = owsc.compile_program_ex(pr_src, prune=True)
check("--prune: a function nothing calls and its string are left out; the rest is kept and runs",
      "unused:" in full and "unused:" not in pruned and "used:" in pruned and pc.pruned == ["unused"] and
      len(owfc.assemble(pruned.replace(".org $FFFE", ";").replace(".word owsc_entry", ";"))) <
      len(owfc.assemble(full.replace(".org $FFFE", ";").replace(".word owsc_entry", ";")))
      and run(pr_src, prune=True).mem[0x300] == 1)
guide = sorted((ROOT / "docs" / "guide").glob("*.owsc"))
bad = []
for g in guide:
    try:
        owsc.compile_program_ex(g.read_text(), path=g, base_addr=0x8100 if "words" in g.name else 0xC000,
                                program="words" in g.name)
    except owsc.OWSCError as ex:
        bad.append(f"{g.name}: {ex}")
check(f"the beginner's guide: its {len(guide)} example programs compile (docs/guide/)", len(guide) >= 4 and not bad)

print()
print(f"== {fails} failure(s) ==" if fails else "ALL PASS")
sys.exit(1 if fails else 0)
