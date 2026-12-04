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

print(f"\n{'ALL TOOLCHAIN TESTS PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
