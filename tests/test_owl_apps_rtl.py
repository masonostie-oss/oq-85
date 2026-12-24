#!/usr/bin/env python3
"""OWL 85 apps on the chip RTL: drives two apps through the emulator, then replays the same pad presses on the
Verilator model of the chip and compares the two cycle by cycle (CPU trace and RAM).
  * Notebook: make a note, type HI, save it to the card (about 40 M cycles)
  * Calc: 7 + 8 = 15, x 1.5 = 22.5 in Utilities (about 54 M cycles)
The boot-to-launcher check in test_owl.py covers the first frames; this one covers real app use.
Takes several minutes, so scripts/run_tests.sh does not run it.
Usage: python3 tools/test_owl_apps_rtl.py [notebook|calc|both]"""
import sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
which = sys.argv[1] if len(sys.argv) > 1 else "both"
sys.argv = [sys.argv[0], "--quick"]
sys.path.insert(0, str(ROOT / "tools"))
import test_owl as T   # builds OWL into build/owl_test on import
import parity

class RecBox(T.Box):
    def __init__(self, spec):
        super().__init__(spec)
        self.seq = []
    def press(self, k, two=False, hold=3, after=12):
        assert not two, "the RTL pad script drives pad 1 only"
        self.seq.append((self.e.cyc, k)); self.e.pad_in = k
        self.frames(hold)
        self.seq.append((self.e.cyc, 0)); self.e.pad_in = 0
        self.frames(after)

def scenario(name, spec_fn, steps):
    global failed
    t0 = time.time()
    b = RecBox(spec_fn())
    b.until(lambda b: b.in_launcher(4), 100)
    checks = steps(b)
    b.frames(2)
    end = b.e.cyc
    print(f"[{name}] emulator scenario: {end/1e6:.1f} M cycles, {len(b.seq)} pad changes, "
          f"checks {sum(ok for _, ok in checks)}/{len(checks)} ({time.time()-t0:.0f} s)", flush=True)
    for c, ok in checks: print(f"   {'ok ' if ok else 'BAD'} {c}")
    if not all(ok for _, ok in checks): failed = True
    print("   screen at the end:\n" + "\n".join("     |" + l for l in b.screen().split("\n")[:25]), flush=True)
    rom = T.OUT / "owl_sys.bin"; rom.write_bytes(T.SYSROM)
    out = []
    t1 = time.time()
    frame = T.OUT / f"owl_{name}_rtl.ppm"
    d, n = parity.run_one(rom, end, 0x00, 1, T.OUT / f"rtl_{name}", quiet=True, emu_out=out, board=spec_fn(),
                          pad_seq=b.seq, frame=frame)
    e = out[0] if out else None
    same_mem = e is not None and bytes(e.mem[0x0000:0x8000]) == bytes(b.m[0x0000:0x8000])
    print(f"[{name}] RTL vs emulator: {d} trace differences over {n:,} lines, {end/1e6:.1f} M cycles "
          f"({time.time()-t1:.0f} s); parity emulator RAM == scenario RAM: {same_mem}; frame {frame}", flush=True)
    if d != 0 or not same_mem: failed = True

def notebook_spec():
    return T.board(side=T.profile_card(banks=8))

def notebook(b):
    r = []
    b.keys("U L A")
    r.append(("Notebook opens: + New note", b.until(lambda b: b.page() == T.PG["notebook"] and b.has("+ NEW NOTE"), 60)))
    b.keys("A"); b.until(lambda b: b.page() == T.PG["noteedit"], 60)
    b.keys("A"); b.keys("D R R R R R A U R R A ST")
    r.append(("typing puts HI in the note", b.has("HI")))
    b.keys("B")
    r.append(("B keeps the note, saved on the card", b.until(lambda b: b.page() == T.PG["notebook"], 60) and b.has("HI") and b"hi" in b.side()))
    return r

def calc_spec():
    return T.board(side=T.profile_card())

def calc(b):
    r = []
    b.keys("U A")                # the launcher starts on Cart: up is Utilities
    ok = b.until(lambda b: b.page() == T.PG["util"], 60)
    r.append(("Utilities opens", ok))
    b.keys(T.calc_path("7+8=*1.5="))
    r.append(("Calc: 7 + 8 = 15, x 1.5 = 22.5", b.page() == T.PG["util"] and b.text(8).strip() == "22.5"))
    return r

failed = False
if which in ("notebook", "both"): scenario("notebook", notebook_spec, notebook)
if which in ("calc", "both"): scenario("calc", calc_spec, calc)
print("FAIL" if failed else "OWL APPS ON RTL: ALL PASS")
sys.exit(1 if failed else 0)
