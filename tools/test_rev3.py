#!/usr/bin/env python3
"""REV3 packages 2 and 3 in the emulator, checked against the spec (docs/REV3_CHANGELIST.md, docs/DECISIONS.md).

The RTL is checked against the same rules by sim/tb_periph.sv (unit level) and against this emulator, cycle for cycle,
by the parity ROMs 09, 15 and 16 (tools/parity_suite.py).  This file closes the triangle: emulator against the spec.

  1. multiplier: parity ROM 16_mul run on the emulator and on poppol/kernels.py MulEmulator (the reference model of
     DECISIONS.md section 2, written before the block existed) gives the same RAM; plus 20,000 random register pokes
  2. timer: periods of RELOAD x prescale at every prescale, one-shot stop, RELOAD 0 = 65536, the IRQ and cause bit 4,
     stop / restart; and the logs of parity ROM 15_timer
  3. pad: the 16-bit scan on two lines, all four bytes, and parity ROM 09_pad's log

Run from the repo root: python3 tools/test_rev3.py
"""
import random, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in ("tools", "emu", "asm", "lang", "poppol"):
    sys.path.insert(0, str(ROOT / p))
import oq85_emu as E      # noqa: E402
import parity             # noqa: E402
import kernels            # noqa: E402  (poppol/kernels.py: MulEmulator)
import mk_parity_roms     # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   {info}"))
    if not ok:
        fails += 1


def run_rom(cls, name, cycles, **pads):
    data, base = parity.to_image(ROOT / "asm" / "parity" / name, 0xC000)
    e = cls()
    for k, v in pads.items():
        setattr(e, k, v)
    e.load_rom(data, base)
    e.run(max_cycles=cycles, stop_on_halt=True)
    return e


# ---------------------------------------------------------------- 1. multiplier
def multiplier():
    mk_parity_roms.main()
    a = run_rom(E.OQ85Emulator, "16_mul.owfc", 40_000)
    b = run_rom(kernels.MulEmulator, "16_mul.owfc", 40_000)
    check("16_mul halts", a.halted, f"pc={a.pc:04X}")
    check("16_mul: emulator RAM equals MulEmulator RAM", a.mem[:0x8000] == b.mem[:0x8000])
    # spot checks straight from the spec
    log = a.mem[0x0200:0x0210]
    check("multiplier resets to 0 and reserved reads 0", all(x == 0 for x in log), log.hex())
    V = [0x00, 0x01, 0x02, 0x7F, 0x80, 0x81, 0xFE, 0xFF, 0x55, 0xAA]
    s8 = lambda v: v - 256 if v & 0x80 else v
    bad = 0
    i = 0x0210
    for sg in (0, 1):
        for x in V:
            for y in V:
                p = (s8(x) * s8(y) if sg else x * y) & 0xFFFF
                if a.mem[i] | (a.mem[i + 1] << 8) != p:
                    bad += 1
                i += 2
    check("16_mul: 200 products equal the spec (unsigned, signed)", bad == 0, f"{bad} wrong")

    # random pokes: the emulator block against MulEmulator through the CPU-view helpers
    rng = random.Random(85)
    x, y = E.OQ85Emulator(), kernels.MulEmulator()
    bad = 0
    for n in range(20_000):
        off = rng.choice([0, 1, 1, 1, 2, 5, 6, 7])
        v = rng.randrange(256)
        if off == 2 and rng.random() < 0.7:
            v &= 0xFB
        x.write_mem(0x80A0 + off, v)
        y.write_mem(0x80A0 + off, v)
        k = rng.randrange(16)
        if x.read_mem(0x80A0 + k) != y.read_mem(0x80A0 + k):
            bad += 1
    check("20,000 random multiplier pokes: emulator equals MulEmulator", bad == 0, f"{bad} differences")


# ---------------------------------------------------------------- 2. timer
def poke(e, a, v):
    e.write_mem(a, v)


def timer_expiries(e, ncyc):
    """Cycles (counted from now) at which the expired flag rises, clearing it after each."""
    out = []
    for c in range(ncyc):
        e.cycle()
        if e.read_mem(0x8095) & 1:
            out.append(c)
            poke(e, 0x8095, 1)
    return out


def timer():
    for psc, div in ((0, 1), (1, 8), (2, 64), (3, 1024)):
        e = E.OQ85Emulator()
        reload = 7 if div < 1024 else 3
        poke(e, 0x8092, reload); poke(e, 0x8093, 0)
        poke(e, 0x8094, 0xA0 | psc)
        ex = timer_expiries(e, reload * div * 4 + 10)
        gaps = {b - a for a, b in zip(ex, ex[1:])}
        check(f"timer auto-reload /{div}: period RELOAD x {div} = {reload * div}", gaps == {reload * div} and len(ex) >= 3,
              f"expiries {ex[:5]}")
        check(f"timer /{div}: first expiry RELOAD x {div} after enabling", ex and ex[0] == reload * div - 1,
              f"first at {ex[:1]}")
    e = E.OQ85Emulator()
    poke(e, 0x8092, 0); poke(e, 0x8093, 0); poke(e, 0x8094, 0x80)
    ex = timer_expiries(e, 70_000)
    check("timer one-shot RELOAD 0 = 65536 ticks, once", ex == [65535], f"{ex[:3]}")
    check("one-shot clears enable and leaves the counter at 0",
          e.read_mem(0x8094) == 0 and e.read_mem(0x8090) == 0 and e.read_mem(0x8091) == 0)
    # IRQ and cause bit 4
    e = E.OQ85Emulator()
    poke(e, 0x8092, 5); poke(e, 0x8094, 0xE0)
    for _ in range(5):
        e.cycle()
    check("timer IRQ sets SYS_IRQ_CAUSE bit 4 and the CPU's pending IRQ", e.irq_cause & 0x10 and e.irq_pending)
    e = E.OQ85Emulator()
    poke(e, 0x8092, 5); poke(e, 0x8094, 0xA0)
    for _ in range(20):
        e.cycle()
    check("no IRQ and no cause bit without the IRQ enable bit (the flag still sets)",
          not e.irq_pending and not e.irq_cause & 0x10 and e.tmr_expired)
    # stop keeps the counter, enabling reloads it, rewriting with enable set does not
    e = E.OQ85Emulator()
    poke(e, 0x8092, 0x00); poke(e, 0x8093, 0x02); poke(e, 0x8094, 0x80)
    for _ in range(10):
        e.cycle()
    c1 = e.read_mem(0x8090) | e.read_mem(0x8091) << 8
    poke(e, 0x8094, 0x00)
    for _ in range(10):
        e.cycle()
    c2 = e.read_mem(0x8090) | e.read_mem(0x8091) << 8
    poke(e, 0x8094, 0x80)
    c3 = e.read_mem(0x8090) | e.read_mem(0x8091) << 8
    for _ in range(5):
        e.cycle()
    poke(e, 0x8094, 0xA0)
    c4 = e.read_mem(0x8090) | e.read_mem(0x8091) << 8
    check("stop holds the count, enable reloads, re-enable does not", (c1, c2, c3, c4) == (0x200 - 10, 0x200 - 10, 0x200, 0x200 - 5),
          f"{c1:X} {c2:X} {c3:X} {c4:X}")

    # parity ROM 15's logs
    t = run_rom(E.OQ85Emulator, "15_timer.owfc", 700_000)
    m = t.mem
    check("15_timer halts", t.halted, f"pc={t.pc:04X}")
    check("15_timer: reset values 0, CNT not writable, reload reads back",
          all(x == 0 for x in m[0x200:0x210]) and list(m[0x210:0x216]) == [0, 0, 0x34, 0x12, 0, 0]
          and all(x == 0 for x in m[0x216:0x220]))
    c = list(m[0x300:0x340])
    k = c.index(0) if 0 in c else -1                      # first log byte after the CNT samples: CTRL (0)
    samples = c[:k]
    check("15_timer one-shot: falling samples, then CTRL 0, CNT 0, flag kept by a 0 write, cleared by W1C",
          samples == sorted(samples, reverse=True) and samples[0] <= 40 and c[k:k + 5] == [0, 0, 0, 1, 0], f"{c[:12]}")
    polls = m[0x600] << 8 | m[0x601]
    check("15_timer RELOAD 0: about 65536 cycles of 16-cycle polls, CNT_H $FF at the start",
          4080 <= polls <= 4100 and m[0x602] == 0xFF, f"polls={polls} hi={m[0x602]:02X}")
    isr = [tuple(m[0x700 + 3 * i:0x703 + 3 * i]) for i in range(10)]
    check("15_timer IRQ: 8 auto-reload interrupts see cause bit 4, the flag and CNT = RELOAD; one one-shot; then quiet",
          isr[:8] == [(0x10, 1, 5)] * 8 and isr[8] == (0x10, 1, 0) and isr[9] == (0, 0, 0) and m[0x11] == 9,
          f"{isr} count={m[0x11]}")
    check("15_timer: masked IRQs still set the cause latch", m[0x12] & 0x10, f"{m[0x12]:02X}")


# ---------------------------------------------------------------- 3. pad
def pad():
    e = E.OQ85Emulator()
    e.pad_in, e.pad_in2, e.pad_in3, e.pad_in4 = 0xA5, 0x3C, 0x5A, 0xC3
    seen = set()
    for _ in range(1000):
        e.cycle()
        seen.add((e.pad_state, e.pad_state2, e.pad_state3, e.pad_state4))
    check("pad: one scan fills all four bytes at once", seen == {(0, 0, 0, 0), (0xA5, 0x3C, 0x5A, 0xC3)}, f"{seen}")
    starts = []
    for c in range(1200):
        b = e.pad_bit_cnt
        e.cycle()
        if b == 0 and e.pad_bit_cnt == 16:
            starts.append(c)
    check("pad: a scan every 272 cycles (256 idle + 16 shifts)", {b - a for a, b in zip(starts, starts[1:])} == {272}, f"{starts}")
    r = run_rom(E.OQ85Emulator, "09_pad.owfc", 200_000, pad_in=0xA5, pad_in2=0x3C, pad_in3=0x5A, pad_in4=0xC3)
    log = r.mem[0x0400:0x0400 + 5 * 300]
    rows = {tuple(log[i:i + 5]) for i in range(0, len(log), 5)}
    check("09_pad log: reads of $8040-$8044 give 0 before the first scan, then A5 3C 5A C3 00",
          rows <= {(0, 0, 0, 0, 0), (0xA5, 0x3C, 0x5A, 0xC3, 0)} and (0xA5, 0x3C, 0x5A, 0xC3, 0) in rows, f"{sorted(rows)[:4]}")


multiplier()
timer()
pad()
print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
