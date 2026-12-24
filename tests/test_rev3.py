#!/usr/bin/env python3
"""REV3 packages 2 and 3 in the emulator, checked against the spec (docs/history/REV3_CHANGELIST.md, docs/DECISIONS.md).

The RTL is checked against the same rules by sim/tb_periph.sv (unit level) and against this emulator, cycle for cycle,
by the parity ROMs 09, 15 and 16 (tools/parity_suite.py).  This file closes the triangle: emulator against the spec.

  1. multiplier: parity ROM 16_mul run on the emulator and on poppol/kernels.py MulEmulator (the reference model of
     DECISIONS.md section 2, written before the block existed) gives the same RAM; plus 20,000 random register pokes
  2. timer: periods of RELOAD x prescale at every prescale, one-shot stop, RELOAD 0 = 65536, the IRQ and cause bit 4,
     stop / restart; and the logs of parity ROM 15_timer
  3. pad: the 16-bit scan on two lines, all four bytes, and parity ROM 09_pad's log
  4. video (package 3): the last frames of parity ROMs 18_palbank and 19_attrmap equal a picture drawn here from
     memory and registers by the spec's rules (palette banks, attribute map, sprite bank and tile bit 8, R3-8 wrap);
     the palette window and register logs; and 22_lyc_ovf (decision 34: LYC at the start of the blank, PPU_OVF_LY)

Run from the repo root: python3 tests/test_rev3.py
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
    isr = [tuple(m[0x700 + 4 * i:0x704 + 4 * i]) for i in range(10)]
    check("15_timer IRQ: 8 auto-reload interrupts see cause bit 4, the flag and CNT = RELOAD, and clear the cause; one one-shot; then quiet",
          isr[:8] == [(0x10, 1, 5, 0)] * 8 and isr[8] == (0x10, 1, 0, 0) and isr[9] == (0, 0, 0, 0) and m[0x11] == 9,
          f"{isr} count={m[0x11]}")
    check("15_timer: masked IRQs still set the cause latch; clearing another bit keeps bit 4",
          m[0x12] & 0x10 and m[0x13] & 0x10, f"{m[0x12]:02X} {m[0x13]:02X}")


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


# ---------------------------------------------------------------- 4. video
def model_frame(e):
    """The 400 x 200 picture (RGB222) for the PPU state in e, from the spec alone (not the emulator's pipeline)."""
    m = e.mem
    rd = lambda a: 0 if (a & 0xFFFF) >> 8 == 0x80 else m[a & 0xFFFF]
    ctrl = e.ppu_ctrl
    scx, scy = (e.scx_hi << 8) | e.ppu_scx, e.ppu_scy
    tb, mb, ab, ob = e.tile_hi << 8, e.map_hi << 8, e.attr_hi << 8, e.oam_hi << 8
    tall = 16 if ctrl & 0x10 else 8
    oam = [tuple(rd(ob + 4 * i + k) for k in range(4)) for i in range(32)]

    def tpix(t, r, x):
        b = rd(tb + t * 32 + r * 4 + (x >> 1))
        return b >> 4 if x % 2 == 0 else b & 15

    out = []
    for y in range(200):
        keep = [i for i in range(32) if (y - oam[i][0]) & 255 < tall][:8] if ctrl & 8 else []
        by = (y + scy) & 255
        for x in range(400):
            bx = (x + scx) & 511
            cell = (by >> 3) * 64 + (bx >> 3)
            a = rd(ab + cell) if e.attr_en else 0
            fy, fx = by & 7, bx & 7
            if a & 0x40: fy = 7 - fy
            if a & 0x20: fx = 7 - fx
            bg = tpix(rd(mb + cell) | ((a >> 3) & 1) << 8, fy, fx) if ctrl & 4 else 0
            bank, pri = (a & 3, a >> 7) if ctrl & 4 else (0, 0)
            c = e.pals[bank][bg]
            for i in keep:
                sy, sx, t, at = oam[i]
                dx = (x - (sx | (at & 0x10) << 4)) & 511
                if dx >= 8:
                    continue
                row = (y - sy) & 255
                if at & 0x40: row = tall - 1 - row
                if at & 0x20: dx = 7 - dx
                tt = ((t & 0xFE) | (row >> 3)) if tall == 16 else t
                p = tpix(tt | ((at >> 2) & 1) << 8, row & 7, dx)
                if p:
                    if bg == 0 or not (at & 0x80 or pri):
                        c = e.pals[at & 3][p]
                    break
            out.append(c)
    return out


def video():
    for name, cyc in (("18_palbank.owfc", 600_000), ("19_attrmap.owfc", 900_000)):
        e = run_rom(E.OQ85Emulator, name, cyc)
        got, exp = e.frame_fb, model_frame(e)
        bad = sum(1 for a, b in zip(got, exp) if a != b)
        first = next((i for i in range(80000) if got[i] != exp[i]), None)
        check(f"{name}: last frame equals the spec model ({e.frames} frames run)", bad == 0,
              f"{bad} pixels differ, first at x={first % 400} y={first // 400}" if first is not None else "")
        if name.startswith("18"):
            m = e.mem
            dflt = list(E.DEFAULT_PAL)
            check("18_palbank: every bank resets to the default palette (window, bank 0)", list(m[0x200:0x210]) == dflt)
            check("18_palbank: PPU_PAL_BANK keeps bits 1:0", m[0x240] == 3)
            want = [(b * 16 + i * 5 + 3) & 63 for b in range(4) for i in range(16)]
            check("18_palbank: four banks hold separate colours through the window", list(m[0x241:0x281]) == want)
            check("18_palbank: picture uses more than one bank", len({c for c in got}) > 16)
        else:
            check("19_attrmap: reset PAL_BANK 0, ATTR_HI 0, CTRL2 0, OVF_LY $FF; then ATTR_HI $FF, CTRL2 3, OVF_LY read-only",
                  list(e.mem[0x200:0x207]) == [0, 0, 0, 0xFF, 0xFF, 3, 0xFF], e.mem[0x200:0x207].hex())
    # decision 34
    e = run_rom(E.OQ85Emulator, "22_lyc_ovf.owfc", 1_400_000)
    m = e.mem
    check("22_lyc_ovf halts", e.halted)
    pol = [(m[0x201 + 2 * i], m[0x202 + 2 * i]) for i in range(5)]
    check("LYC_HBLANK polled: the flag rises in the blank (STAT bit 6) of line LYC, for LYC 0, 37, 199, 200, 224",
          [ly for ly, _ in pol] == [0, 37, 199, 200, 224] and all(st & 0x44 == 0x44 for _, st in pol), f"{pol}")
    isr = [(m[0x300 + 2 * i], m[0x301 + 2 * i]) for i in range(12)]
    check("LYC_HBLANK interrupt: 12 handlers, each on line LYC and inside the blank",
          [ly for ly, _ in isr] == [12 + 17 * i for i in range(12)] and all(st & 0x40 for _, st in isr), f"{isr}")
    check("bit 1 clear: the flag comes at h 0 again (not in the blank)", m[0x240] == 90 and not m[0x241] & 0x40, f"{m[0x240]} {m[0x241]:02X}")
    check("PPU_OVF_LY: $FF after reset, 30 with 9 sprites on line 30, 80 once line 30 has 8, $FF with no overflow, read-only",
          m[0x200] == 0xFF and m[0x280] == 30 and m[0x281] & 1 and m[0x282] == 80 and m[0x283] == 0xFF and not m[0x284] & 1
          and m[0x285] == 0xFF, m[0x280:0x286].hex())
    check("decision 38: 9 sprites on line 0: PPU_OVF_LY reads 0 and the overflow flag is set",
          m[0x286] == 0 and m[0x287] & 1, m[0x286:0x288].hex())


multiplier()
timer()
pad()
video()
print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
