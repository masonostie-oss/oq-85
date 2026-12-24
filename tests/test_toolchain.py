#!/usr/bin/env python3
"""Toolchain unit tests (no RTL needed): assembler rules, emulator behaviour, owsc end-to-end.
Run from the repo root:  python3 tools/test_toolchain.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("tools", "asm", "lang", "emu"):
    sys.path.insert(0, str(ROOT / d))
import owfc, owsc, oq85_emu  # noqa: E402

fails = 0


def find(name):
    """Locate an example program wherever the repo keeps it."""
    for d in ("examples", "lang", "asm", "."):
        if (ROOT / d / name).exists():
            return ROOT / d / name
    raise SystemExit(f"test_toolchain: cannot find {name} (looked in examples/, lang/, asm/, repo root)")


def check(name, cond):
    global fails
    print(("ok    " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def asm_error(src):
    try:
        owfc.assemble(".org $C000\n" + src)
    except owfc.AssemblyError as e:
        return str(e)
    return None


def run(binary, cycles=20000, pad=0xFF):
    e = oq85_emu.OQ85Emulator()
    e.pad_in = pad
    e.load_rom(binary)
    e.run(max_cycles=cycles, stop_on_halt=False)
    return e


# ---- assembler ----
check("ldi_p into a pointer half is rejected", asm_error("ldi_p r0, [p0]+") is not None)
check("ldi_p into the other half is rejected", asm_error("ldi_p r1, [p0]+") is not None)
check("sti_p with a pointer half is rejected", asm_error("sti_p r3, [p1]+") is not None)
check("ldi_p into a different register is fine", asm_error("ldi_p r4, [p0]+") is None)
check("pid 3 cannot be written (p3)", asm_error("ld r0, [p3 + 1]") is not None)
check("immediate > 255 rejected", asm_error("ldi r0, #256") is not None)
check("negative immediate -128 accepted", asm_error("ldi r0, #-128") is None)
check("zero-page address > 255 rejected", asm_error("stz r0, 256") is not None)
check("branch out of range rejected", asm_error("bra far\n.org $C200\nfar: nop") is not None)
check("hlt encodes SYS 5", owfc.assemble(".org $C000\nhlt") == bytes([0x05, 0xF8]))
check("wai encodes SYS 4", owfc.assemble(".org $C000\nwai") == bytes([0x04, 0xF8]))
check("semicolon char literal survives comment stripping",
      owfc.assemble(".org $C000\nldi r0, #';' ; comment") == bytes([0x3B, 0x08]))
check("colon char literal is not a label", owfc.assemble(".org $C000\nldi r0, #':'") == bytes([0x3A, 0x08]))
check("duplicate label rejected", asm_error("a: nop\na: nop") is not None)
check("overlapping .org rejected", asm_error("nop\n.org $C000\nnop") is not None)
check("PSG_MASTER is $802F (spec)", owfc.MMIO_CONSTANTS["PSG_MASTER"] == 0x802F)
check(".equ works", owfc.assemble(".equ FOO $12\n.org $C000\nldi r0, #FOO") == bytes([0x12, 0x08]))

# ---- emulator ----
hello = owfc.assemble(find("hello_oq85.owfc").read_text())
e = run(hello, 3000)
check("hello_oq85: [$0010] == $0F", e.mem[0x10] == 0x0F)
check("hello_oq85: reaches WAI", e.halted_wai)


def fetch_cycles(src, n_instr):
    """Cycle distance between consecutive instruction fetches, from the emulator trace."""
    import io
    e = oq85_emu.OQ85Emulator()
    e.load_rom(owfc.assemble(src))
    e.trace = io.StringIO()
    e.run(max_cycles=2000, max_instr=n_instr + 1, stop_on_halt=False)
    cyc = [int(l.split()[1]) for l in e.trace.getvalue().splitlines() if l.startswith("F")]
    return [b - a for a, b in zip(cyc, cyc[1:])][:n_instr]


cases = [("nop", 3), ("ldi r0,#1", 3), ("ldz r0,$10", 4), ("stz r0,$10", 3), ("ld r0,[p1 + 0]", 4), ("st r0,[p1 + 0]", 3),
         ("ldi_p r4,[p1]+", 4), ("sti_p r4,[p1]+", 3), ("push r0", 3), ("add r0,r1", 3), ("shl r0", 3), ("cmpi r0,#1", 3),
         ("sei", 3), ("cli", 3)]
for ins, want in cases:
    got = fetch_cycles(".org $C000\nldi r7,#$FF\n" + ins + "\nnop\nhlt", 3)[1]
    check(f"cycles: {ins:18s} = {want}", got == want)
check("cycles: pop = 4", fetch_cycles(".org $C000\nldi r7,#$FE\npop r0\nnop\nhlt", 3)[1] == 4)
check("cycles: taken bne = 3", fetch_cycles(".org $C000\nldi r0,#1\nbne t\nnop\nt: nop\nhlt", 3)[1] == 3)
check("cycles: untaken bne = 3", fetch_cycles(".org $C000\nldi r0,#0\nbne t\nnop\nt: nop\nhlt", 3)[1] == 3)
cs = fetch_cycles(".org $C000\nldi r7,#$FF\nldi r2,#(f>>8)\nldi r3,#(f&$FF)\ncall p1\nnop\nhlt\nf: nop\nret", 6)
check("cycles: call = 4 and ret = 5", cs[3] == 4 and cs[5] == 5)

src = ".org $C000\nldi r0,#1\nldi r1,#2\nldz r2,$10\nhlt\n.org $FFFE\n.word 0"
e = oq85_emu.OQ85Emulator()
e.load_rom(owfc.assemble(src))
e.trace = None
e.run(max_cycles=1000, stop_on_halt=True)
check("HLT stops the machine", e.halted)
check("HLT after ldi, ldi, ldz: stops at cycle 3+3+4+3", e.cyc == 13)

e = run(owfc.assemble(".org $C000\nldi r4,#$7F\naddi r4,#1\nhlt"), 100)
check("ADDI sets V on signed overflow", e.fv == 1 and e.fn == 1 and e.fc == 0)
e = run(owfc.assemble(".org $C000\nldi r4,#$80\ncmpi r4,#1\nhlt"), 100)
check("CMPI sets V on signed overflow", e.fv == 1 and e.fc == 1)
e = run(owfc.assemble(".org $C000\nldi r4,#0\nldi r5,#0\ncmpi r4,#1\nldi r6,#0\nldi r0,#3\nsbc r0,r5\nhlt"), 200)
check("SBC uses the borrow (C=0 -> subtract 1)", e.r[0] == 2 and e.fc == 1)
# ---- owsc end to end ----
text = owsc.compile_owsc(find("counter_demo.owsc").read_text())
e = run(owfc.assemble(text), 40000)
check("counter_demo.owsc: [$0010] == $2F", e.mem[0x10] == 0x2F)
check("counter_demo.owsc: PPU_CTRL == $84", e.ppu_ctrl == 0x84)

for op, a, b, want in (("<", 3, 5, 1), ("<", 5, 3, 0), ("<", 5, 5, 0), (">", 5, 3, 1), (">", 3, 5, 0), (">", 5, 5, 0),
                       (">=", 5, 5, 1), (">=", 3, 5, 0), ("<=", 5, 5, 1), ("<=", 6, 5, 0), ("==", 4, 4, 1), ("!=", 4, 4, 0)):
    prog = f"let a: u8 = {a};\nlet b: u8 = {b};\nlet r: u8 = 0;\nif a {op} b {{ r = 1; }}\nmem_write($10, r);\n"
    e = run(owfc.assemble(owsc.compile_owsc(prog)), 20000)
    check(f"owsc: {a} {op} {b} -> {want}", e.mem[0x10] == want)


# ---- owsc: language features added for Ten 85 ----
import re as _re, tempfile, json


def build(prog, base_dir=None):
    return owfc.assemble(owsc.compile_owsc(prog), base_dir=base_dir)


def orun(prog, cycles=60000, base_dir=None):
    return run(build(prog, base_dir), cycles)


def compile_error(prog):
    try:
        owsc.compile_owsc(prog)
    except owsc.OWSCError as exc:
        return str(exc)
    return None


# subtraction chains are left to right; OWSC 1.0 has operator precedence (+ binds tighter than <<)
e = orun("let a: u8 = 10 - 3 - 2;\nmem_write($10, a);\nconst K = 20 - 3 - 2;\nmem_write($11, K);\nlet b: u8 = 1;\nmem_write($12, b + 2 << 1 - 1);")
check("owsc: 10 - 3 - 2 == 5", e.mem[0x10] == 5)
check("owsc: constant chains are left to right too", e.mem[0x11] == 15)
check("owsc 1.0: 1 + 2 << 1 - 1 == 3 (precedence: (1 + 2) << (1 - 1))", e.mem[0x12] == 3)

# comments
e = orun("/* block\ncomment */ let a: u8 = 7; // line\nmem_write($10, a); /* x */\nasm { nop ; } here }\n ldi r4, #9\n stz r4, $11\n };")
check("owsc: block comments, and braces inside asm comments", e.mem[0x10] == 7 and e.mem[0x11] == 9)
check("owsc: unterminated block comment is an error", compile_error("let a: u8 = 1; /* oops") is not None)

# && || ! with short-circuit, over every combination of a, b, c
formulas = ["a && b", "a || b", "!a", "a && b || c", "a || b && c", "!(a && b)", "!(a || b) && c",
            "(a || b) && (b || c)", "a == 1 && b != 1 || !c", "a < b || b < c", "!(a < b) && c",
            "(a + b) > 1 && !c", "!!a", "a && (b || c) && !(a && c)", "a >= b && b >= c", "a <= b || c > a",
            "(a + b) < 2", "a && (b)", "(a) || (b && c)"]
bad = []
for f in formulas:
    prog = ("let a: u8 = 0;\nlet b: u8 = 0;\nlet c: u8 = 0;\nlet i: u8 = 0;\nlet out: u8[8] @ $0300;\n"
            "while i < 8 {\n a = i & 1;\n b = (i >> 1) & 1;\n c = (i >> 2) & 1;\n out[i] = 0;\n if " + f + " { out[i] = 1; }\n i += 1;\n}\n")
    e = orun(prog, 40000)
    py = _re.sub(r"!(?!=)", " not ", f.replace("&&", " and ").replace("||", " or "))
    want = [int(bool(eval(py, {}, {"a": i & 1, "b": (i >> 1) & 1, "c": (i >> 2) & 1}))) for i in range(8)]
    if list(e.mem[0x300:0x308]) != want:
        bad.append(f)
check(f"owsc: {len(formulas)} condition formulas match Python over all inputs" + (f" (bad: {bad})" if bad else ""), not bad)
e = orun("let n: u8 = 0;\nlet hit: u8 = 0;\nfn bump() -> u8 { n += 1; return 1; }\n"
         "if 0 && bump() { hit = 1; }\nif 1 || bump() { hit += 2; }\nif 1 && bump() { hit += 4; }\nmem_write($10, n);\nmem_write($11, hit);")
check("owsc: && and || short-circuit (the call runs once, not three times)", e.mem[0x10] == 1 and e.mem[0x11] == 6)

# else if, break, continue
e = orun("let x: u8 = 0;\nlet i: u8 = 0;\nwhile i < 4 {\n if i == 0 { x += 1; } else if i == 1 { x += 10; } else if i == 2 { x += 100; } else { x += 2; }\n i += 1;\n}\nmem_write($10, x);")
check("owsc: else if chain", e.mem[0x10] == 113)
e = orun("let i: u8 = 0;\nlet s: u8 = 0;\nwhile i < 20 {\n i += 1;\n if i == 3 { continue; }\n if i > 8 { break; }\n s += i;\n}\nmem_write($10, s);\nmem_write($11, i);")
check("owsc: break and continue", e.mem[0x10] == 33 and e.mem[0x11] == 9)
e = orun("let i: u8 = 0;\nlet n: u8 = 0;\nwhile i < 3 {\n let j: u8 = 0;\n while 1 { j += 1; if j == 4 { break; } n += 1; }\n i += 1;\n}\nmem_write($10, n);")
check("owsc: break leaves only the inner loop", e.mem[0x10] == 9)
check("owsc: break outside a loop is an error", compile_error("break;") is not None)

# arrays in RAM, across a page boundary, compound assignment
e = orun("let buf: u8[40] @ $02E0;\nlet i: u8 = 0;\nlet s: u8 = 0;\nwhile i < 40 { buf[i] = i + 1; i += 1; }\ni = 0;\n"
         "while i < 40 { s += buf[i]; i += 1; }\nmem_write($10, s);\nmem_write($11, buf[39]);\nbuf[5] += 100;\nmem_write($12, buf[5]);\nbuf[5] -= 1;\nmem_write($13, buf[5]);\n"
         "buf[6] = buf[5] ^ 255;\nmem_write($14, buf[6]);", 120000)
check("owsc:   contents", e.mem[0x2E0] == 1 and e.mem[0x2FF] == 32 and e.mem[0x300] == 33 and e.mem[0x307] == 40)
check("owsc:   sum 1..40 mod 256", e.mem[0x10] == (820 & 255) and e.mem[0x11] == 40)
check("owsc:   += and -= and ^ on elements", e.mem[0x12] == 106 and e.mem[0x13] == 105 and e.mem[0x14] == (105 ^ 255))
e = orun("let a: u8[10];\nlet b: u8[300 - 100];\na[3] = 7;\nb[199] = 9;\nmem_write($10, a[3]);\nmem_write($11, b[199]);")
check("owsc: arrays without an address are placed from $0200 and do not overlap",
      e.mem[0x203] == 7 and e.mem[0x20A + 199] == 9 and e.mem[0x10] == 7 and e.mem[0x11] == 9)
check("owsc: array over the stack page is rejected", compile_error("let a: u8[16] @ $01F8;") is not None)
check("owsc: array into MMIO is rejected", compile_error("let a: u8[16] @ $7FF8;") is not None)
check("owsc: overlapping arrays are rejected", compile_error("let a: u8[16] @ $0300;\nlet b: u8[16] @ $0308;") is not None)
check("owsc: array longer than 32768 is rejected (1.0 allows up to 32768, with a 16-bit index)", compile_error("let a: u8[32769];") is not None and compile_error("let a: u8[300];") is None)

# ROM data tables and strings
e = orun('data tbl = [10, 20, 30, $FF];\ndata msg = "AB\\n";\nmem_write($10, tbl[2]);\nmem_write($11, tbl[3]);\nmem_write($12, msg[0] + msg_len);\nmem_write($13, msg[2]);\nlet i: u8 = 3;\nmem_write($14, tbl[i - 3] + tbl_len);')
check("owsc: data tables and strings", e.mem[0x10] == 30 and e.mem[0x11] == 255 and e.mem[0x12] == 65 + 3 and e.mem[0x13] == 10 and e.mem[0x14] == 14)
check("owsc: writing to ROM data is rejected", compile_error("data t = [1,2];\nt[0] = 3;") is not None)
with tempfile.TemporaryDirectory() as d:
    (Path(d) / "blob.bin").write_bytes(bytes([5, 6, 7, 200]))
    e = orun('data blob = incbin("blob.bin");\nmem_write($10, blob[0] + blob[3]);', base_dir=Path(d))
    check("owsc: data from incbin (.incbin in the assembler)", e.mem[0x10] == (5 + 200))

# calls inside expressions nest safely (they corrupted each other before)
e = orun("fn add(a: u8, b: u8) -> u8 { return a + b; }\nfn dbl(x: u8) -> u8 { return x + x; }\n"
         "let r: u8 = add(dbl(3), dbl(add(1, 2)));\nlet q: u8 = 100 + add(dbl(1), 5) + dbl(2);\nmem_write($10, r);\nmem_write($11, q);")
check("owsc: nested calls in arguments (6 + 6 = 12) and in a sum (111)", e.mem[0x10] == 12 and e.mem[0x11] == 111)
e = orun("fn chk(v: u8) -> u8 { if v > 4 && v < 9 { return 1; } return 0; }\nlet a: u8 = 6;\nlet r: u8 = 0;\nif a < chk(a) + 7 && chk(a + 1) == 1 { r = 5; }\nmem_write($10, r);")
check("owsc: a call with its own conditions inside a condition", e.mem[0x10] == 5)

# named variables in asm
e = orun("let x: u8 = 5;\nlet y: u8 = 0;\nlet w: u16 = 0;\nlet tbl: u8[4] @ $0300;\nconst K = 7;\nfn f() {}\n"
         "asm {\n  ldz r4, @x\n  addi r4, #@K\n  stz r4, @y\n  stz r4, @w+1\n  ldi r0, #(@tbl >> 8)\n  ldi r1, #(@tbl & $FF)\n  st r4, [p0 + 2]\n}\n"
         "mem_write($10, y);")
check("owsc: @name in asm (variable, constant, array, +offset)", e.mem[0x10] == 12 and e.mem[0x302] == 12 and e.mem[0x30 + 2 + 1] == 12)
check("owsc: unknown @name in asm is an error", compile_error("asm { ldz r4, @nope }") is not None)

# long jumps: loop bodies larger than a short branch can reach
body = "".join(" s += 1;\n" for _ in range(40))
e = orun("let i: u8 = 0;\nlet s: u8 = 0;\nwhile i < 3 {\n" + body + " if s == 255 { s = 0; } else { i += 1; }\n i += 0;\n}\nmem_write($10, s);", 80000)
check("owsc: a loop body of about 500 bytes (needs long jumps) runs correctly", e.mem[0x10] == 120)
check("assembler: jra in range is a 2-byte branch", len(owfc.assemble(".org $C000\njra t\nnop\nt: hlt\n.org $C100\n.byte 0")) == 0x101 and owfc.assemble(".org $C000\njra t\nnop\nt: nop")[:2] == owfc.assemble(".org $C000\nbra t\nnop\nt: nop")[:2])
big = owfc.assemble(".org $C000\njra t\n" + "nop\n" * 200 + "t: hlt")
check("assembler: jra out of range is ldi, ldi, jmp (6 bytes) to the right place", len(big) == 6 + 400 + 2 and big[0:2] == owfc.assemble(".org $C000\nldi r2, #$C1")[:2] and big[2:4] == owfc.assemble(".org $C000\nldi r3, #$96")[:2])
e = oq85_emu.OQ85Emulator()
e.load_rom(owfc.assemble(".org $C000\nldi r4,#1\njra t\n" + "nop\n" * 200 + "ldi r4,#99\nt: stz r4,$10\nwai\n.org $FFFE\n.word $C000"))
e.run(max_cycles=3000, stop_on_halt=False)
check("assembler: the long jump lands (skips the code in between)", e.mem[0x10] == 1)
with tempfile.TemporaryDirectory() as d:
    (Path(d) / "x.bin").write_bytes(b"\x01\x02\x03")
    check("assembler: .incbin", owfc.assemble('.org $C000\n.incbin "x.bin"\n.byte 4', base_dir=Path(d)) == bytes([1, 2, 3, 4]))
check("assembler: .incbin of a missing file is an error", asm_error('.incbin "nope.bin"') is not None)
check("assembler: .asciz writes the text and a 0; commas, ';' and \\\" stay text",
      owfc.assemble('.org $C000\n.asciz "A, B; \\"C\\""\n.byte 4') == b'A, B; "C"\x00\x04')
check("assembler: .asciz needs one quoted text", asm_error('.asciz HELLO') is not None)
_lb = {}
owfc.assemble(".org $C000\nnop\nhere: nop", labels_out=_lb)
check("assembler: labels_out returns the labels (lower case)", _lb.get("here") == 0xC002)

# constant operands: immediate forms, unrolled shifts, cmpi
xs = [0, 1, 127, 128, 181, 254, 255]
prog = "data xs = [" + ", ".join(map(str, xs)) + "];\nlet out: u8[200] @ $0300;\nlet i: u8 = 0;\nlet x: u8 = 0;\n"
exp, k = [], 0
for c in range(0, 10):
    for op, fn in (("<<", lambda a, c=c: (a << c) & 255), (">>", lambda a, c=c: a >> c)):
        prog += f"i = 0;\nwhile i < {len(xs)} {{ x = xs[i]; out[{k} + i] = x {op} {c}; i += 1; }}\n"
        exp += [fn(a) for a in xs]
        k += len(xs)
        if k + len(xs) > 200:
            break
    if k + 2 * len(xs) > 200:
        break
e = orun(prog, 400000)
check(f"owsc: shifts by the constants 0..{c} (written out) match Python", list(e.mem[0x300:0x300 + len(exp)]) == exp)
prog = "data xs = [" + ", ".join(map(str, xs)) + "];\nlet out: u8[200] @ $0300;\nlet i: u8 = 0;\nlet x: u8 = 0;\n"
exp, k = [], 0
for c in (0, 1, 127, 255):
    for op, fn in (("+", lambda a, c=c: (a + c) & 255), ("-", lambda a, c=c: (a - c) & 255), ("&", lambda a, c=c: a & c),
                   ("|", lambda a, c=c: a | c), ("^", lambda a, c=c: a ^ c)):
        prog += f"i = 0;\nwhile i < {len(xs)} {{ x = xs[i]; out[{k} + i] = x {op} {c}; i += 1; }}\n"
        exp += [fn(a) for a in xs]
        k += len(xs)
e = orun(prog, 400000)
check("owsc: + - & | ^ with constant operands match Python at edge values", list(e.mem[0x300:0x300 + len(exp)]) == exp)
prog = "data xs = [" + ", ".join(map(str, xs)) + "];\nlet out: u8[200] @ $0300;\nlet i: u8 = 0;\nlet x: u8 = 0;\n"
exp, k = [], 0
import operator
for c in (0, 1, 127, 128, 255):
    for op, fn in (("==", operator.eq), ("!=", operator.ne), ("<", operator.lt), ("<=", operator.le), (">", operator.gt), (">=", operator.ge)):
        prog += f"i = 0;\nwhile i < {len(xs)} {{ x = xs[i]; out[{k} + i] = 0; if x {op} {c} {{ out[{k} + i] = 1; }} i += 1; }}\n"
        exp += [int(fn(a, c)) for a in xs]
        k += len(xs)
e = orun(prog, 900000)
check("owsc: all six comparisons against constants (cmpi) match Python at edge values", list(e.mem[0x300:0x300 + len(exp)]) == exp)
e = orun("const N = 5;\nconst LIM = 3;\nfn f(N: u8) -> u8 { return 10 + N; }\nlet a: u8 = 0;\nlet v: u8 = 2;\na = f(7) + N;\nmem_write($10, a);\nif v < LIM + 1 { mem_write($11, 1); }\nif v < LIM - 1 { mem_write($12, 1); }")
check("owsc: a parameter shadows a constant of the same name; constant arithmetic on the right of a comparison",
      e.mem[0x10] == 22 and e.mem[0x11] == 1 and e.mem[0x12] == 0)

# ---- owsc: include and the symbol map ----
import subprocess
with tempfile.TemporaryDirectory() as _d:
    d = Path(_d)
    (d / "sub").mkdir()
    (d / "a.owsc").write_text('include "sub/b.owsc";\nlet av: u8 = 1;\nfn fa() -> u8 { return av + bv; }\n')
    (d / "sub" / "b.owsc").write_text('include "c.owsc";\nlet bv: u8 = 2;\n')       # relative to sub/
    (d / "sub" / "c.owsc").write_text('let cv: u8 = 4;\n')
    (d / "main.owsc").write_text('include "a.owsc";\ninclude "sub/c.owsc";   // already pulled in by b: pasted once\n'
                                 '/* include "nope.owsc"; */\nlet r: u8 = 0;\nr = fa() + cv;\nmem_write($10, r);\n')
    t, comp = owsc.compile_program_ex((d / "main.owsc").read_text(), path=d / "main.owsc")
    e = run(owfc.assemble(t), 30000, pad=0)
    check("owsc include: nested, relative to the including file, 1 + 2 + 4 == 7", e.mem[0x10] == 7)
    check("owsc include: a file reached twice is pasted once (a second copy would be a duplicate-name error)", "cv" in comp.vars)
    sm = owsc.symbol_map(comp)
    check("owsc map: the address listed for a global is where the running program keeps it",
          0x30 <= sm["vars"]["av"] <= 0x7F and e.mem[sm["vars"]["av"]] == 1 and e.mem[sm["vars"]["bv"]] == 2 and e.mem[sm["vars"]["cv"]] == 4)
    (d / "bad.owsc").write_text('let x: u8 = 1;\ninclude "gone.owsc";\n')
    try:
        owsc.compile_owsc((d / "bad.owsc").read_text(), path=d / "bad.owsc"); msg = ""
    except owsc.OWSCError as exc:
        msg = str(exc)
    check("owsc include: a missing file is an error that names the file and line", "bad.owsc line 2" in msg and "gone.owsc" in msg)
    (d / "err.owsc").write_text('let ok: u8 = 1;\nlet bad: u8 = nothere;\n')
    (d / "main2.owsc").write_text('let first: u8 = 1;\ninclude "err.owsc";\n')
    try:
        owsc.compile_owsc((d / "main2.owsc").read_text(), path=d / "main2.owsc"); msg = ""
    except owsc.OWSCError as exc:
        msg = str(exc)
    check("owsc include: an error inside an included file reports that file's own line", msg.startswith("Line 2 of err.owsc"))
    (d / "m3.owsc").write_text('let a: u8 = 1;\nlet bad: u8 = nothere;\n')
    try:
        owsc.compile_owsc((d / "m3.owsc").read_text(), path=d / "m3.owsc"); msg = ""
    except owsc.OWSCError as exc:
        msg = str(exc)
    check("owsc: an error in the main file still reads 'Line N: ...'", msg.startswith("Line 2:"))
    r = subprocess.run([sys.executable, str(ROOT / "lang" / "owsc.py"), str(d / "main.owsc"), "--bin", "-o", str(d / "m.bin"),
                        "--map", str(d / "m.json")], capture_output=True, text=True)
    mp = json.loads((d / "m.json").read_text()) if (d / "m.json").exists() else {}
    check("owsc cli: --map writes the symbol map next to the binary", r.returncode == 0 and "r" in mp.get("vars", {}) and "fa" in mp.get("funcs", []))
    # ram_base: where automatic arrays start (OWL and programs it starts keep them out of $0200-$0DFF, the OS's RAM)
    src = 'let ra: u8[4];\nlet rb: u8[300 - 200];\nlet rf: u8[2] @ $0300;\nra[1] = 7;\nrb[0] = 9;\nmem_write($10, ra[1] + rb[0]);\n'
    t, comp = owsc.compile_program_ex(src, ram_base=0x0E00)
    e = run(owfc.assemble(t), 30000, pad=0)
    check("owsc ram_base: automatic arrays start there ($0E00, then $0E04), fixed ones stay put, and the program runs",
          comp.arrays["ra"].base == 0x0E00 and comp.arrays["rb"].base == 0x0E04 and comp.arrays["rf"].base == 0x0300 and
          e.mem[0x10] == 16 and e.mem[0x0E01] == 7)
    t, comp = owsc.compile_program_ex(src)
    check("owsc ram_base: the default is still $0200", comp.arrays["ra"].base == 0x0200)
    r = subprocess.run([sys.executable, str(ROOT / "lang" / "owsc.py"), str(d / "main.owsc"), "--ram-base", "0x0E00",
                        "--bin", "-o", str(d / "m2.bin")], capture_output=True, text=True)
    check("owsc cli: --ram-base is accepted", r.returncode == 0, )
check("owsc include: from a plain string it asks for a file on disk",
      compile_error('include "x.owsc";\nlet a: u8 = 1;') is not None)

# ---- owsc: locals of functions share zero page (the overlay) ----
def frames(prog):
    text, comp = owsc.compile_program_ex(prog)
    return owsc.symbol_map(comp)["zero_page"], text


# functions that are never active together share bytes; a callee sits above its caller
zp, _ = frames("""
fn f(x: u8) -> u8 { let a: u8 = x; let b: u8 = 1; return a + b; }
fn g(x: u8) -> u8 { let c: u8 = x; let d: u8 = 2; return c + d; }
fn h(x: u8) -> u8 { let e: u8 = f(x); let k: u8 = g(x); return e + k; }
mem_write($10, h(5));
""")
fr = zp["frames"]
check("owsc zp: sibling functions f and g share their frame", fr["f"]["base"] == fr["g"]["base"] == fr["h"]["base"] + fr["h"]["size"])
check("owsc zp: the caller's frame is below its callees", fr["h"]["base"] < fr["f"]["base"] and fr["h"]["size"] == 2)

# a caller's locals survive calls three levels deep
e = orun("""
fn c3(x: u8) -> u8 { let p: u8 = x + 1; let q: u8 = 7; return p + q; }
fn c2(x: u8) -> u8 { let m: u8 = x; let n: u8 = c3(m); return m + n; }
fn c1(x: u8) -> u8 { let a: u8 = x; let b: u8 = 100; let c: u8 = c2(a); return a + b + c; }
mem_write($10, c1(3));
mem_write($11, c1(10));
""")
check("owsc zp: locals of callers survive nested calls", e.mem[0x10] == 3 + 100 + (3 + (4 + 7)) and e.mem[0x11] == 10 + 100 + (10 + (11 + 7)))

# calls inside an expression and as an argument, with locals in both functions
e = orun("""
fn add(x: u8, y: u8) -> u8 { let t: u8 = x; t += y; return t; }
fn twice(x: u8) -> u8 { let s: u8 = x; let r: u8 = add(s, add(s, 1)); return r + s; }
mem_write($10, twice(5) + twice(1));
""")
check("owsc zp: nested calls with locals in an expression", e.mem[0x10] == (5 + 6 + 5) + (1 + 2 + 1))

# a program whose locals would not fit one by one (24 functions x 4 locals = 96 bytes) now compiles and runs
big = "".join(f"fn w{i}(x: u8) -> u8 {{ let a: u8 = x; let b: u8 = a + {i}; let c: u8 = b; let d: u8 = c + 1; return d; }}\n" for i in range(24))
big += "let tot: u8 = 0;\n" + "".join(f"tot += w{i}(1);\n" for i in range(24)) + "mem_write($10, tot);\n"
e = orun(big, 200000)
check("owsc zp: 96 bytes of locals in sibling functions fit", e.mem[0x10] == sum(1 + i + 1 for i in range(24)) & 255)

# a chain of calls that really needs more than the zero page still reports it
chain = "".join(f"fn d{i}(x: u8) -> u8 {{ let a{i}: u8 = x; let b{i}: u8 = x; let c{i}: u8 = x; let e{i}: u8 = x; let f{i}: u8 = x; "
                f"let g{i}: u8 = x; let h{i}: u8 = x; let i{i}: u8 = x; let j{i}: u8 = x; let k{i}: u8 = x; return {'d' + str(i - 1) + '(x)' if i else 'x'}; }}\n"
                for i in range(9))
msg = compile_error(chain + "mem_write($10, d8(1));")
check("owsc zp: a call chain that needs more than the zero page is still an error", msg is not None and "Zero-Page" in msg)

# an @function reference in asm counts as a call: the callee does not overlap the caller's locals
zp, _ = frames("""
fn inner() { let q: u8 = 1; mem_write($10, q); }
fn outer() { let w: u8 = 9; let v: u8 = 8; asm { ldi r2, #(@inner >> 8) \n ldi r3, #(@inner & $FF) \n call p1 } mem_write($11, w + v); }
outer();
""")
fr = zp["frames"]
check("owsc zp: an @function reference in asm is treated as a call", fr["inner"]["base"] >= fr["outer"]["base"] + fr["outer"]["size"])

# the same local name may be used in two functions
check("owsc zp: the same local name in two functions is fine",
      compile_error("fn a() { let t: u8 = 1; mem_write($10, t); }\nfn b() { let t: u8 = 2; mem_write($11, t); }\na();\nb();") is None)


# parameters are shared like locals: one area per call chain, not per program
pe = orun("""
fn leaf(x: u8) -> u8 { return x + 1; }
fn mid(a: u8, b: u8) -> u8 {
    let r: u8 = leaf(a);          // a call while mid's own parameters are live
    return r + b + a;              // a and b must still be intact
}
fn top(p: u8, q: u8, r: u8) -> u8 { return mid(p, q) + r; }
mem_write($10, top(1, 2, 4));      // mid = (1+1) + 2 + 1 = 5, top = 5 + 4 = 9
mem_write($11, mid(10, 20));       // (10+1) + 20 + 10 = 41
mem_write($12, leaf(leaf(leaf(5))));   // nested calls in arguments: 8
mem_write($13, mid(leaf(1), leaf(2)));  // mid(2, 3) = (2+1) + 3 + 2 = 8
""")
check("owsc params: callers keep their parameters across a call, nested calls in arguments work",
      (pe.mem[0x10], pe.mem[0x11], pe.mem[0x12], pe.mem[0x13]) == (9, 41, 8, 8))

src_share = """
fn a1(x: u8, y: u8, z: u8) { mem_write($10, x + y + z); }
fn a2(x: u8, y: u8, z: u8) { mem_write($11, x + y + z); }
fn a3(x: u8, y: u8, z: u8) { mem_write($12, x + y + z); }
a1(1, 2, 3);
a2(4, 5, 6);
a3(7, 8, 9);
"""
comp_sh = owsc.compile_program_ex(src_share)[1]
sm = owsc.symbol_map(comp_sh)["param_space"]
check("owsc params: siblings share the same parameter bytes (3 functions x 3 bytes use 3)", sm["top"] == 0x80 + 3)
pe = orun(src_share)
check("owsc params: ... and each still gets its own arguments", (pe.mem[0x10], pe.mem[0x11], pe.mem[0x12]) == (6, 15, 24))

chain = "fn f0(a: u8, b: u8, c: u8, d: u8) { mem_write($10, a + b + c + d); }\n"
for i in range(1, 6):
    chain += f"fn f{i}(a: u8, b: u8, c: u8, d: u8) {{ f{i-1}(a, b, c, d); }}\n"
chain += "f5(1, 2, 3, 4);\n"
comp_ch = owsc.compile_program_ex(chain)[1]
smc = owsc.symbol_map(comp_ch)["param_space"]
check("owsc params: a chain of calls stacks its parameters (6 functions x 4 bytes = 24)", smc["top"] == 0x80 + 24)
check("owsc params: the chain still computes the right answer", orun(chain).mem[0x10] == 10)

many = "".join(f"fn g{i}(a: u8, b: u8, c: u8, d: u8) {{ mem_write($10, a + b + c + d); }}\n" for i in range(40))
many += "".join(f"g{i}(1, 1, 1, 1);\n" for i in range(40))
check("owsc params: 40 sibling functions with 4 parameters each (160 bytes) now compile", compile_error(many) is None)

deep = "fn d0(a: u8, b: u8, c: u8, d: u8) { mem_write($10, a); }\n"
for i in range(1, 18):
    deep += f"fn d{i}(a: u8, b: u8, c: u8, d: u8) {{ d{i-1}(a, b, c, d); }}\n"
deep += "d17(1, 2, 3, 4);\n"
err = compile_error(deep)
check("owsc params: a call chain that really needs more than 64 bytes is still an error, naming the function",
      err is not None and "parameter space" in err and "'d" in err)

# Ten 85 random numbers (games/ten85/engine/prng.owsc) against the frozen vectors
prng_src = (ROOT / "games" / "ten85" / "engine" / "prng.owsc").read_text()
vectors = json.loads((ROOT / "games" / "ten85" / "vectors" / "prng.json").read_text())
ok_all = True
for v in vectors:
    sd = v["seed"]
    main = (f"let i: u8 = 0;\nlet out: u8[32] @ $0300;\ns0 = {sd & 255};\ns1 = {(sd >> 8) & 255};\ns2 = {(sd >> 16) & 255};\ns3 = {(sd >> 24) & 255};\nrng_seed();\n"
            "mem_write($10, s0);\nmem_write($11, s1);\nmem_write($12, s2);\nmem_write($13, s3);\nwhile i < 32 { out[i] = rng_byte(); i += 1; }\n")
    e = orun(prng_src + main, 700000)
    st = e.mem[0x10] | e.mem[0x11] << 8 | e.mem[0x12] << 16 | e.mem[0x13] << 24
    if st != v["state_after_seed"] or list(e.mem[0x300:0x320]) != v["bytes"]:
        ok_all = False
        print("   prng vector failed for seed", sd)
check(f"ten85: OWSC random numbers match all {len(vectors)} frozen vectors (state after seeding and 32 bytes)", ok_all)

# emulator window: a quick tap must reach the program even if it begins and ends between two emulated frames
from oq85_emu import PadLatch
pl = PadLatch(2)
pl.press(16); pl.release(16)                      # tapped and released before any frame ran
seen = []
for _ in range(4):
    seen.append(pl.pad() & 16); pl.frame_done()
check("window: a tap is seen for exactly 2 emulated frames, then released", seen == [16, 16, 0, 0])
pl = PadLatch(2); pl.press(16)
held_seen = []
for _ in range(5):
    held_seen.append(pl.pad() & 16); pl.frame_done()
pl.release(16)
check("window: a held key stays down while held and is up once released (after its 2 frames)",
      held_seen == [16] * 5 and (pl.pad() & 16) == 0)
pl = PadLatch(2); pl.press(1); pl.press(16); pl.clear()
check("window: reset clears every key", pl.pad() == 0)

# emulator audio and pictures: PSG pitch, silence, WAV and PNG writers
import io, struct, tempfile, zlib
def psg_rom(body):
    src = (".include \"oq85_mmio.inc\"\n.org $C000\nboot:\n    cli\n    ldi r7, #$FF\n    ldi r2, #$80\n    ldi r3, #$20\n" + body + "idle:\n    bra idle\n")
    return owfc.assemble(src, base_addr=0xC000, base_dir=ROOT / "asm")
def psg_run(body, cycles, record=True):
    e = oq85_emu.OQ85Emulator(audio=True, record_audio=record)
    e.load_rom(psg_rom(body), base_addr=0xC000)
    e.run(max_cycles=cycles, max_instr=None, frames=None, stop_on_halt=False)
    return e
tone = ("    ldi r4, #$F3\n    st r4, [p1 + 0]\n    ldi r4, #$F0\n    st r4, [p1 + 2]\n    ldi r4, #$81\n    st r4, [p1 + 1]\n"
        "    ldi r4, #$F1\n    st r4, [p1 + 15]\n")      # period $1F3 = 499, volume 15 constant, duty 0 (1/8) is wrong for a clean count: fixed below
tone = tone.replace("#$81", "#$C1")                           # duty 2 (50%), trigger, period high bits 1
e = psg_run(tone, 800_000)                                   # 0.1 s
sm = e.psg.samples
mean = sum(sm[10:]) / len(sm[10:])
rises = sum(1 for a, b in zip(sm[10:], sm[11:]) if a < mean <= b)
check(f"emulator PSG: pulse period $1F3 makes a 1000 Hz tone ({rises} rising edges in 0.1 s, expect 100)", 98 <= rises <= 102)
e = psg_run("    ldi r4, #$F3\n    st r4, [p1 + 0]\n    ldi r4, #$C1\n    st r4, [p1 + 1]\n    ldi r4, #$70\n    st r4, [p1 + 15]\n", 400_000)
check("emulator PSG: master switch off gives a silent output (no one-bits at all)", e.psg.ones == 0 and set(e.psg.samples) == {0})
e = psg_run(tone, 400_000, record=False)
check("emulator PSG: ticks count is one per two system cycles and the hash is in the trace dump",
      e.psg.ticks == 200_000 and any(l.startswith("E AUD ticks=200000 ") for l in e.final_dump()))
e = oq85_emu.OQ85Emulator()
e.load_rom(psg_rom(tone), base_addr=0xC000)
e.run(max_cycles=100_000, max_instr=None, frames=None, stop_on_halt=False)
check("emulator without audio: the PSG registers are still kept and no audio line is dumped",
      e.psg_ctrl[15] == 0xF1 and not any("AUD" in l for l in e.final_dump()))
with tempfile.TemporaryDirectory() as td:
    wp = Path(td) / "t.wav"
    pk = oq85_emu.save_wav(wp, [0, 100, 0, 100, 0, 100], 50000, 420 * 80)
    w = wp.read_bytes()
    check("save_wav: RIFF header, 16-bit mono 50 kHz, 6 samples of data",
          w[:4] == b"RIFF" and w[8:16] == b"WAVEfmt " and struct.unpack("<HHI", w[20:28]) == (1, 1, 50000) and struct.unpack("<I", w[40:44])[0] == 12 and pk > 0)
    pp = Path(td) / "t.png"
    oq85_emu.save_png(pp, 3, 2, [(255, 0, 0), (0, 255, 0), (0, 0, 255), (1, 2, 3), (4, 5, 6), (7, 8, 9)], scale=2)
    b = pp.read_bytes()
    ok = b[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", b[16:24]) == (6, 4)
    pos, idat = 8, b""
    while pos < len(b):
        n = struct.unpack(">I", b[pos:pos + 4])[0]; tag = b[pos + 4:pos + 8]; body = b[pos + 8:pos + 8 + n]
        ok = ok and (zlib.crc32(tag + body) & 0xFFFFFFFF) == struct.unpack(">I", b[pos + 8 + n:pos + 12 + n])[0]
        if tag == b"IDAT": idat += body
        pos += 12 + n
    rows = zlib.decompress(idat)
    ok = ok and len(rows) == 4 * (1 + 18) and rows[1:7] == bytes([255, 0, 0, 255, 0, 0]) and rows[19 * 3 + 1:19 * 3 + 4] == bytes([1, 2, 3])
    check("save_png: valid signature, chunk CRCs, 2x scale, pixels in the right place", ok)

# the window records the sound of a session and writes it when it closes (a stand-in for tkinter drives it for 3 frames)
import types
class _Fake:
    def __init__(self, *a, **k): self.calls = 0; self.cb = None
    def pack(self, *a, **k): pass
    def title(self, *a): pass
    def bind(self, *a): pass
    def create_image(self, *a, **k): pass
    def itemconfigure(self, *a, **k): pass
    def put(self, *a, **k): pass
    def zoom(self, *a, **k): return self
    def set(self, *a): pass
    def destroy(self): pass
    def after(self, ms, cb):
        self.cb = cb
    def mainloop(self):
        for _ in range(3):
            self.cb()
fake_tk = types.SimpleNamespace(Tk=_Fake, Canvas=_Fake, Label=_Fake, StringVar=_Fake, PhotoImage=_Fake)
_saved_tk = sys.modules.get("tkinter")
sys.modules["tkinter"] = fake_tk
try:
    with tempfile.TemporaryDirectory() as td:
        wp = Path(td) / "w.wav"
        e = oq85_emu.OQ85Emulator(audio=True, record_audio=True)
        e.load_rom(psg_rom(tone), base_addr=0xC000)
        ok_win = oq85_emu.try_show_window(e, psg_rom(tone), 0xC000, 0, wav_path=wp)
        w = wp.read_bytes() if wp.exists() else b""
        check("window: closing it with a recording on writes a .wav of the emulated sound (4 frames = 0.067 s = 3330 samples)",
              ok_win and w[:4] == b"RIFF" and 3300 <= (len(w) - 44) // 2 <= 3360)
finally:
    if _saved_tk is None:
        del sys.modules["tkinter"]
    else:
        sys.modules["tkinter"] = _saved_tk

print(f"\n{'ALL TOOLCHAIN TESTS PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
