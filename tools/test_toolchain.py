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


# expressions are left to right (they were right to left before)
e = orun("let a: u8 = 10 - 3 - 2;\nmem_write($10, a);\nconst K = 20 - 3 - 2;\nmem_write($11, K);\nlet b: u8 = 1;\nmem_write($12, b + 2 << 1 - 1);")
check("owsc: 10 - 3 - 2 == 5", e.mem[0x10] == 5)
check("owsc: constant chains are left to right too", e.mem[0x11] == 15)
check("owsc: 1 + 2 << 1 - 1 == 5 (no precedence: ((1 + 2) << 1) - 1)", e.mem[0x12] == 5)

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
check("owsc: array longer than 256 is rejected", compile_error("let a: u8[257];") is not None)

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

# Ten 85 random numbers (games/ten85/engine/prng.owsc) against the frozen vectors
prng_src = (ROOT / "games" / "ten85" / "engine" / "prng.owsc").read_text()
vectors = json.loads((ROOT / "games" / "ten85" / "vectors" / "prng.json").read_text())
ok_all = True
for v in vectors:
    sd = v["seed"]
    main = (f"let i: u8 = 0;\nlet out: u8[32] @ $0300;\nrng_seed({sd & 255}, {(sd >> 8) & 255}, {(sd >> 16) & 255}, {(sd >> 24) & 255});\n"
            "mem_write($10, s0);\nmem_write($11, s1);\nmem_write($12, s2);\nmem_write($13, s3);\nwhile i < 32 { out[i] = rng_byte(); i += 1; }\n")
    e = orun(prng_src + main, 700000)
    st = e.mem[0x10] | e.mem[0x11] << 8 | e.mem[0x12] << 16 | e.mem[0x13] << 24
    if st != v["state_after_seed"] or list(e.mem[0x300:0x320]) != v["bytes"]:
        ok_all = False
        print("   prng vector failed for seed", sd)
check(f"ten85: OWSC random numbers match all {len(vectors)} frozen vectors (state after seeding and 32 bytes)", ok_all)

print(f"\n{'ALL TOOLCHAIN TESTS PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
