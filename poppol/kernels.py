#!/usr/bin/env python3
"""PopPol 85 inference kernels for OQ-CORE8, generated as OWFC and measured on the cycle-exact emulator.

Three matrix-vector kernels (y = W x, one output per row of W):

  ternary  weights -1/0/+1, packed 4 trits per byte (k = 4; k = 2 or 3 also supported).  The k activations of
           each input group are expanded once into a table of all 3^k signed sums (16-bit entries); a row then
           costs one table read and one 16-bit add per group.  Two packings:
             "base3"  the byte IS the table offset (offset of the group's slot + 2 x base-3 index).  Still 4 trits per
                      byte, no remap table.  This is the recommended layout.
             "remap"  2 bits per trit (DECISIONS item 25 as written): a 256-byte remap table in system ROM turns the
                      byte into the table offset, one extra read per group.
  int8acc  int8 weights and activations on the REV3 multiplier with MAC accumulate (DECISIONS section 2): per MAC one
           weight load, store to MUL_A, one activation load, store to MUL_B; the 24-bit sum is read once per row.
  requant  16-bit sums back to int8 activations: arithmetic shift right by S, saturate.

The multiplier is not in the RTL or emulator yet (REV3 R3-3).  `MulEmulator` adds it to the emulator exactly as
DECISIONS section 2 specifies; the store and load timing is the emulator's normal MMIO timing (no wait states).

Register use: every kernel leaves r7 (SP) alone, so interrupts may stay on while it runs.
Memory model (Review F1): weights are read through the cartridge window ($8100-$BFFF); all code runs from system ROM.
"""

from __future__ import annotations

import random
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("emu", "tools", "asm"):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import oq85_emu as E  # noqa: E402
import owfc  # noqa: E402

# ---------------------------------------------------------------- memory layout used by the measurements
ZP_OH, ZP_OL, ZP_CL, ZP_CH, ZP_XH, ZP_XL = 0x10, 0x11, 0x12, 0x13, 0x14, 0x15
X_ADDR = 0x0200          # activations, int8 (up to 256)
OUT_ADDR = 0x0400        # outputs: 2 bytes per row (ternary) or 3 bytes per row (int8acc)
TBL_BASE = 0x1000        # ternary sum tables, page aligned
CART = 0x8100            # weights stream through the cartridge window
CART_BYTES = 0xC000 - 0x8100
REMAP_PAGE = 0xFE        # remap table in system ROM at $FE00 (the vector is at $FFFE)
MUL = 0x80A0             # MUL_A; +1 MUL_B, +2 MUL_CTRL, +3/+4 MUL_RES, +5..+7 ACC

CLOCK_HZ = 8_000_000


class MulEmulator(E.OQ85Emulator):
    """The emulator plus the REV3 multiplier block of docs/DECISIONS.md section 2.

    `latency`: system cycles after the cycle in which the MUL_B write lands before MUL_RES and ACC show the new
    product (0 = at once).  Used to find how slow the block may be before software can tell (test_poppol_kernels.py).
    ACC_SAT ($80A8, decision 31): the accumulator shifted right by S = MUL_CTRL bits 7:3 (arithmetic; 24 and above
    act as 23) and saturated to a signed byte.
    """

    def __init__(self, latency: int = 0) -> None:
        super().__init__()
        self.latency = latency
        self.mul_a = self.mul_b = self.mul_ctrl = 0
        self.mul_res = 0           # visible values
        self.acc = 0
        self._sh_res = 0           # values with every product written so far
        self._sh_acc = 0
        self._pending: list[tuple[int, int, int]] = []
        self.mul_writes = 0

    def _commit(self, flush: bool = False) -> None:
        while self._pending and (flush or self._pending[0][0] <= self.cyc):
            _, self.mul_res, self.acc = self._pending.pop(0)

    def acc_sat(self) -> int:
        sh = min(self.mul_ctrl >> 3, 23)
        v = (self.acc - (1 << 24) if self.acc & 0x800000 else self.acc) >> sh
        return max(-128, min(127, v)) & 0xFF

    def _mmio_read(self, addr: int) -> int:
        off = addr - MUL
        if 0 <= off <= 0xF:
            self._commit()
            if off == 0: return self.mul_a
            if off == 1: return self.mul_b
            if off == 2: return self.mul_ctrl & 0xFB          # ACC_CLR reads 0
            if off == 3: return self.mul_res & 0xFF
            if off == 4: return (self.mul_res >> 8) & 0xFF
            if 5 <= off <= 7: return (self.acc >> (8 * (off - 5))) & 0xFF
            if off == 8: return self.acc_sat()
            return 0
        return super()._mmio_read(addr)

    def _mmio_write(self, addr: int, v: int) -> None:
        off = addr - MUL
        if 0 <= off <= 0xF:
            if off == 0:
                self.mul_a = v
            elif off == 1:
                self.mul_b = v
                self.mul_writes += 1
                if self.mul_ctrl & 1:
                    a = self.mul_a - 256 if self.mul_a & 0x80 else self.mul_a
                    b = v - 256 if v & 0x80 else v
                else:
                    a, b = self.mul_a, v
                prod = a * b
                self._sh_res = prod & 0xFFFF
                if self.mul_ctrl & 2:
                    self._sh_acc = (self._sh_acc + prod) & 0xFFFFFF
                if self.latency:
                    self._pending.append((self.cyc + self.latency, self._sh_res, self._sh_acc))
                else:
                    self.mul_res, self.acc = self._sh_res, self._sh_acc
            elif off == 2:
                self._commit(flush=True)
                if v & 4:
                    self.acc = self._sh_acc = 0
                self.mul_ctrl = v & 0xFB
            elif 5 <= off <= 7:
                self._commit(flush=True)
                sh = 8 * (off - 5)
                self.acc = self._sh_acc = (self._sh_acc & ~(0xFF << sh) | (v << sh)) & 0xFFFFFF
            return
        super()._mmio_write(addr, v)


# ---------------------------------------------------------------- helpers
def s8(v: int) -> int:
    return v - 256 if v & 0x80 else v


def s16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


def s24(v: int) -> int:
    return v - 0x1000000 if v & 0x800000 else v


def hi(a: int) -> str:
    return f"#${(a >> 8) & 0xFF:02X}"


def lo(a: int) -> str:
    return f"#${a & 0xFF:02X}"


def counter_init(rows: int) -> list[str]:
    """Row counter in zero page: L + 256*H iterations with L = 0 meaning 256."""
    return [f"    ldi r6, #${rows & 0xFF:02X}", f"    stz r6, ${ZP_CL:02X}",
            f"    ldi r6, #${(rows - 1) >> 8:02X}", f"    stz r6, ${ZP_CH:02X}"]


def counter_step(top: str, done: str) -> list[str]:
    return [f"    ldz r6, ${ZP_CL:02X}", "    subi r6, #1", f"    stz r6, ${ZP_CL:02X}",
            f"    beq {done}_chk", f"    jra {top}",
            f"{done}_chk:", f"    ldz r6, ${ZP_CH:02X}", f"    beq {done}", "    subi r6, #1",
            f"    stz r6, ${ZP_CH:02X}", f"    jra {top}", f"{done}:"]


# ---------------------------------------------------------------- ternary
TRIT_CODE = {0: 0, 1: 1, -1: 2}          # base-3 digit for each weight value


@dataclass
class TernaryLayout:
    n_in: int
    k: int = 4

    @property
    def groups(self) -> int:
        return -(-self.n_in // self.k)

    @property
    def slot_bytes(self) -> int:
        return 2 * 3 ** self.k

    @property
    def slots_per_page(self) -> int:
        return 256 // self.slot_bytes

    def slot(self, g: int) -> tuple[int, int]:
        """(page, offset) of group g's table."""
        page = (TBL_BASE >> 8) + g // self.slots_per_page
        return page, (g % self.slots_per_page) * self.slot_bytes

    @property
    def table_ram(self) -> int:
        """RAM the tables take, counting whole pages."""
        return 256 * -(-self.groups // self.slots_per_page)


def pack_ternary_row(row: list[int], lay: TernaryLayout, packing: str) -> bytes:
    out = bytearray()
    for g in range(lay.groups):
        trits = [row[g * lay.k + j] if g * lay.k + j < len(row) else 0 for j in range(lay.k)]
        if packing == "base3":
            e = sum(TRIT_CODE[t] * 3 ** j for j, t in enumerate(trits))
            out.append(lay.slot(g)[1] + 2 * e)
        else:                                            # remap: 2 bits per trit, trit j in bits 2j+1..2j
            out.append(sum(TRIT_CODE[t] << (2 * j) for j, t in enumerate(trits)))
    return bytes(out)


def remap_table() -> bytes:
    t = bytearray(256)
    for b in range(256):
        codes = [(b >> (2 * j)) & 3 for j in range(4)]
        if 3 not in codes:
            t[b] = 2 * sum(c * 3 ** j for j, c in enumerate(codes))
    return bytes(t)


def _build_routine(lay: TernaryLayout, off: int, name: str) -> list[str]:
    """Fill one table slot: in r0 = table page, zp XH:XL = address of the group's first activation.
    Entry e (base-3 digits t_j: 0 -> 0, 1 -> +a_j, 2 -> -a_j) is the 16-bit sum at offset off + 2e."""
    L = [f"{name}:", f"    ldi r1, #{off}", "    ldi r6, #0", "    st r6, [p0+0]", "    st r6, [p0+1]"]
    for j in range(lay.k):
        s = 3 ** j
        u = 1 if s == 1 else 3
        L += [f"    ldz r4, ${ZP_XH:02X}", f"    ldz r5, ${ZP_XL:02X}", f"    ld r4, [p2+{j}]",      # r4 = a_j
              "    ldi r5, #0", "    cmpi r4, #$80", f"    bcc {name}_p{j}", "    ldi r5, #$FF",       # r5 = sign
              f"{name}_p{j}:",
              f"    ldi r1, #{off}", "    mov r2, r0", f"    ldi r3, #{off + 4 * s}",
              f"{name}_l{j}:"]
        for i in range(u):
            a = 2 * s + 2 * i
            L += [f"    ld r6, [p0+{2 * i}]", "    add r6, r4", f"    st r6, [p0+{a}]",
                  f"    ld r6, [p0+{2 * i + 1}]", "    adc r6, r5", f"    st r6, [p0+{a + 1}]",
                  f"    ld r6, [p0+{2 * i}]", "    sub r6, r4", f"    st r6, [p1+{2 * i}]",
                  f"    ld r6, [p0+{2 * i + 1}]", "    sbc r6, r5", f"    st r6, [p1+{2 * i + 1}]"]
        L += [f"    addi r1, #{2 * u}", f"    addi r3, #{2 * u}", f"    cmpi r1, #{off + 2 * s}",
              f"    bne {name}_l{j}"]
    L += ["    ret"]
    return L


def ternary_program(lay: TernaryLayout, rows: int, packing: str = "base3", build_only: bool = False) -> str:
    if packing == "remap" and lay.k != 4:
        raise ValueError("remap packing is defined for k = 4")
    L = [".org $C000", "reset:", "    ldi r7, #$FF"]
    # build every group's table
    for g in range(lay.groups):
        page, off = lay.slot(g)
        xa = X_ADDR + g * lay.k
        L += [f"    ldi r6, {hi(xa)}", f"    stz r6, ${ZP_XH:02X}", f"    ldi r6, {lo(xa)}", f"    stz r6, ${ZP_XL:02X}",
              f"    ldi r0, #${page:02X}", f"    ldi r2, #(build_{off} >> 8)", f"    ldi r3, #(build_{off} & $FF)",
              "    call p1"]
    if build_only:
        L += ["    hlt"]
    else:
        L += [f"    ldi r0, {hi(CART)}", f"    ldi r1, {lo(CART)}",
              f"    ldi r6, {hi(OUT_ADDR)}", f"    stz r6, ${ZP_OH:02X}", f"    ldi r6, {lo(OUT_ADDR)}", f"    stz r6, ${ZP_OL:02X}"]
        L += counter_init(rows)
        L += ["row:"]
        cur_page = None
        for g in range(lay.groups):
            page, _ = lay.slot(g)
            if packing == "remap":
                L += ["    ldi_p r5, [p0]+", f"    ldi r4, #${REMAP_PAGE:02X}", "    ld r5, [p2+0]",
                      f"    ldi r4, #${page:02X}"]
            else:
                if page != cur_page:
                    L += [f"    ldi r4, #${page:02X}"]
                    cur_page = page
                L += ["    ldi_p r5, [p0]+"]
            if g == 0:
                L += ["    ld r2, [p2+0]", "    ld r3, [p2+1]"]
            else:
                L += ["    ld r6, [p2+0]", "    add r2, r6", "    ld r6, [p2+1]", "    adc r3, r6"]
        L += [f"    ldz r4, ${ZP_OH:02X}", f"    ldz r5, ${ZP_OL:02X}", "    sti_p r2, [p2]+", "    sti_p r3, [p2]+",
              f"    stz r4, ${ZP_OH:02X}", f"    stz r5, ${ZP_OL:02X}"]
        L += counter_step("row", "rows_done")
        L += ["    hlt"]
    for off in sorted({lay.slot(g)[1] for g in range(lay.groups)}):
        L += _build_routine(lay, off, f"build_{off}")
    if packing == "remap":
        L += [f".org ${REMAP_PAGE:02X}00", "remap:"]
        t = remap_table()
        L += ["    .byte " + ", ".join(f"${b:02X}" for b in t[i:i + 16]) for i in range(0, 256, 16)]
    L += [".org $FFFE", ".word reset"]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- int8 with MAC accumulate
def int8acc_program(n_in: int, rows: int, sat_shift: int | None = None) -> str:
    """sat_shift None: store the 24-bit sum (3 bytes per row).  Otherwise read ACC_SAT once per row: the int8
    activation for the next layer, shifted by sat_shift and saturated by the multiplier (decision 31)."""
    ctrl = 7 if sat_shift is None else 7 | (sat_shift << 3)
    L = [".org $C000", "reset:", "    ldi r7, #$FF",
         f"    ldi r4, {hi(MUL)}", f"    ldi r5, {lo(MUL)}",                  # p2 = multiplier block
         f"    ldi r0, {hi(CART)}", f"    ldi r1, {lo(CART)}",
         f"    ldi r6, {hi(OUT_ADDR)}", f"    stz r6, ${ZP_OH:02X}", f"    ldi r6, {lo(OUT_ADDR)}", f"    stz r6, ${ZP_OL:02X}"]
    L += counter_init(rows)
    L += ["row:", f"    ldi r6, #{ctrl}", "    st r6, [p2+2]",                  # signed, ACC_EN, ACC_CLR (+ shift)
          f"    ldi r2, {hi(X_ADDR)}", f"    ldi r3, {lo(X_ADDR)}"]
    for _ in range(n_in):
        L += ["    ldi_p r6, [p0]+", "    st r6, [p2+0]", "    ldi_p r6, [p1]+", "    st r6, [p2+1]"]
    reads = (["    ld r6, [p2+5]", "    sti_p r6, [p1]+", "    ld r6, [p2+6]", "    sti_p r6, [p1]+",
              "    ld r6, [p2+7]", "    sti_p r6, [p1]+"] if sat_shift is None else
             ["    ld r6, [p2+8]", "    sti_p r6, [p1]+"])
    L += [f"    ldz r2, ${ZP_OH:02X}", f"    ldz r3, ${ZP_OL:02X}"] + reads + \
         [f"    stz r2, ${ZP_OH:02X}", f"    stz r3, ${ZP_OL:02X}"]
    L += counter_step("row", "rows_done")
    L += ["    hlt", ".org $FFFE", ".word reset"]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- requant
REQ_SRC, REQ_DST = OUT_ADDR, 0x0E00


def requant_program(n: int, shift: int, unroll: int = 2) -> str:
    """Clamp stubs sit just before the loop so the rare out-of-range branch stays a short branch."""
    assert n % unroll == 0
    L = [".org $C000", "reset:", "    ldi r7, #$FF",
         f"    ldi r0, {hi(REQ_SRC)}", f"    ldi r1, {lo(REQ_SRC)}", f"    ldi r2, {hi(REQ_DST)}", f"    ldi r3, {lo(REQ_DST)}"]
    L += counter_init(n // unroll)
    L += ["    bra el"]
    for i in range(unroll):
        L += [f"clamp{i}:", f"    bvs clamp{i}_p", f"    bmi clamp{i}_n",            # hi = $7F plus carry sets V
              f"clamp{i}_p:", "    ldi r4, #$7F", f"    bra store{i}",
              f"clamp{i}_n:", "    ldi r4, #$80", f"    bra store{i}"]
    L += ["el:"]
    for i in range(unroll):
        L += ["    ldi_p r4, [p0]+", "    ldi_p r5, [p0]+"]
        for _ in range(shift):
            L += ["    cmpi r5, #$80", "    ror r5", "    ror r4"]                  # arithmetic shift right
        L += ["    ldi r6, #0", "    addi r4, #$80", "    adc r5, r6",                # in range iff hi + carry == 0
              f"    bne clamp{i}", "    addi r4, #$80",
              f"store{i}:", "    sti_p r4, [p1]+"]
    L += counter_step("el", "req_done")
    L += ["    hlt", ".org $FFFE", ".word reset"]
    return "\n".join(L) + "\n"


def requant_sat_program(n: int, shift: int, unroll: int = 4) -> str:
    """16-bit sums to int8 through ACC_SAT: write lo and hi into ACC_M and ACC_H (the value times 256, so the sign
    comes for free; ACC_L stays 0) and read the byte back with S = shift + 8."""
    assert n % unroll == 0
    L = [".org $C000", "reset:", "    ldi r7, #$FF",
         f"    ldi r4, {hi(MUL)}", f"    ldi r5, {lo(MUL)}",
         f"    ldi r6, #{((shift + 8) << 3) | 1}", "    st r6, [p2+2]", "    ldi r6, #0", "    st r6, [p2+5]",
         f"    ldi r0, {hi(REQ_SRC)}", f"    ldi r1, {lo(REQ_SRC)}", f"    ldi r2, {hi(REQ_DST)}", f"    ldi r3, {lo(REQ_DST)}"]
    L += counter_init(n // unroll)
    L += ["el:"]
    for _ in range(unroll):
        L += ["    ldi_p r6, [p0]+", "    st r6, [p2+6]", "    ldi_p r6, [p0]+", "    st r6, [p2+7]",
              "    ld r6, [p2+8]", "    sti_p r6, [p1]+"]
    L += counter_step("el", "req_done")
    L += ["    hlt", ".org $FFFE", ".word reset"]
    return "\n".join(L) + "\n"


def latency_probe_program() -> str:
    """The tightest sequences software can write: read MUL_RES and ACC right after a MUL_B store, and two MUL_B
    stores back to back.  Results land in zero page $30-$37."""
    return """
.org $C000
reset:
    ldi r4, #$80
    ldi r5, #$A0
    ldi r6, #7
    st r6, [p2+2]
    ldi r6, #5
    st r6, [p2+0]
    ldi r6, #3
    st r6, [p2+1]          ; 15
    ld r0, [p2+3]          ; read the product at once
    ld r1, [p2+5]          ; and the sum
    st r6, [p2+1]          ; back to back: +15
    st r6, [p2+1]          ; +15
    ld r2, [p2+5]          ; 45
    ld r3, [p2+8]          ; ACC_SAT, S = 0: 45
    stz r0, $30
    stz r1, $31
    stz r2, $32
    stz r3, $33
    hlt
.org $FFFE
.word reset
"""


# ---------------------------------------------------------------- running and checking
def assemble(src: str) -> bytes:
    return owfc.assemble(src, base_addr=0xC000, base_dir=ROOT / "asm")


def run_image(image: bytes, ram: dict[int, bytes], cart: bytes = b"", max_cycles: int = 50_000_000,
              latency: int = 0) -> MulEmulator:
    emu = MulEmulator(latency)
    emu.load_rom(image, base_addr=0xC000)
    for addr, data in ram.items():
        emu.mem[addr:addr + len(data)] = data
    if len(cart) > CART_BYTES:
        raise ValueError("weights larger than the cartridge window; split into bank-sized chunks")
    emu.mem[CART:CART + len(cart)] = cart
    emu.run(max_cycles=max_cycles)
    if not emu.halted:
        raise RuntimeError("kernel did not halt")
    return emu


@dataclass
class Result:
    cycles: int            # whole run: setup, table build, rows
    build_cycles: int      # setup + table build (ternary); setup (int8)
    rows: int
    n_in: int
    ok: bool

    @property
    def row_cycles(self) -> int:
        return self.cycles - self.build_cycles

    @property
    def per_weight_rows(self) -> float:
        return self.row_cycles / (self.rows * self.n_in)

    @property
    def per_weight_all(self) -> float:
        return self.cycles / (self.rows * self.n_in)


def to_bytes(vals: list[int]) -> bytes:
    return bytes(v & 0xFF for v in vals)


def run_ternary(n_in: int, rows: int, k: int = 4, packing: str = "base3", seed: int = 1,
                x: list[int] | None = None, w: list[list[int]] | None = None) -> Result:
    rng = random.Random(seed)
    lay = TernaryLayout(n_in, k)
    x = x if x is not None else [rng.randint(-128, 127) for _ in range(n_in)]
    w = w if w is not None else [[rng.choice((-1, 0, 0, 1)) for _ in range(n_in)] for _ in range(rows)]
    xpad = x + [0] * (lay.groups * k - n_in)
    cart = b"".join(pack_ternary_row(r, lay, packing) for r in w)
    ram = {X_ADDR: to_bytes(xpad)}
    b = run_image(assemble(ternary_program(lay, rows, packing, build_only=True)), ram)
    emu = run_image(assemble(ternary_program(lay, rows, packing)), ram, cart)
    ok = True
    for g in range(lay.groups):                             # every table entry
        page, off = lay.slot(g)
        a = xpad[g * k:(g + 1) * k]
        for e in range(3 ** k):
            want = sum((0, 1, -1)[(e // 3 ** j) % 3] * a[j] for j in range(k))
            base = (page << 8) + off + 2 * e
            got = s16(emu.mem[base] | emu.mem[base + 1] << 8)
            ok &= got == want
    for r in range(rows):
        want = sum(wi * xi for wi, xi in zip(w[r], x))
        a = OUT_ADDR + 2 * r
        ok &= s16(emu.mem[a] | emu.mem[a + 1] << 8) == want
    return Result(emu.cyc, b.cyc, rows, n_in, ok)


def run_int8acc(n_in: int, rows: int, seed: int = 1, x: list[int] | None = None,
                w: list[list[int]] | None = None, latency: int = 0, sat_shift: int | None = None) -> Result:
    """Runs in chunks that fit the cartridge window (one bank switch per chunk is not counted: 1 store)."""
    rng = random.Random(seed)
    x = x if x is not None else [rng.randint(-128, 127) for _ in range(n_in)]
    w = w if w is not None else [[rng.randint(-128, 127) for _ in range(n_in)] for _ in range(rows)]
    per_chunk = min(rows, CART_BYTES // n_in, (0x0E00 - OUT_ADDR) // 3)
    total = 0
    ok = True
    r0 = 0
    while r0 < rows:
        n = min(per_chunk, rows - r0)
        emu = run_image(assemble(int8acc_program(n_in, n, sat_shift)), {X_ADDR: to_bytes(x)},
                        b"".join(to_bytes(r) for r in w[r0:r0 + n]), latency=latency)
        total += emu.cyc
        for r in range(n):
            want = sum(wi * xi for wi, xi in zip(w[r0 + r], x))
            if sat_shift is None:
                a = OUT_ADDR + 3 * r
                ok &= s24(emu.mem[a] | emu.mem[a + 1] << 8 | emu.mem[a + 2] << 16) == want
            else:
                ok &= s8(emu.mem[OUT_ADDR + r]) == max(-128, min(127, want >> sat_shift))
        ok &= emu.mul_writes == n * n_in
        r0 += n
    # setup of one run (everything before the first row): one row minus the cost of a row
    c1 = run_image(assemble(int8acc_program(n_in, 1, sat_shift)), {X_ADDR: to_bytes(x)}, to_bytes(w[0])).cyc
    c2 = run_image(assemble(int8acc_program(n_in, 2, sat_shift)), {X_ADDR: to_bytes(x)}, to_bytes(w[0]) * 2).cyc
    setup = c1 - (c2 - c1)
    return Result(total, setup * -(-rows // per_chunk), rows, n_in, ok)


def run_requant_sat(n: int, shift: int, seed: int = 1) -> tuple[int, bool]:
    rng = random.Random(seed)
    vals = [rng.randint(-32768 >> (8 - shift), 32767 >> (8 - shift)) for _ in range(n)]
    vals[0], vals[1] = 32767, -32768
    src = b"".join(bytes((v & 0xFF, (v >> 8) & 0xFF)) for v in vals)
    emu = run_image(assemble(requant_sat_program(n, shift)), {REQ_SRC: src})
    ok = all(s8(emu.mem[REQ_DST + i]) == max(-128, min(127, v >> shift)) for i, v in enumerate(vals))
    return emu.cyc, ok


def probe_latency(latency: int) -> bool:
    emu = run_image(assemble(latency_probe_program()), {}, latency=latency)
    return bytes(emu.mem[0x30:0x34]) == bytes((15, 15, 45, 45))


def run_requant(n: int, shift: int, seed: int = 1) -> tuple[int, bool]:
    rng = random.Random(seed)
    vals = [rng.randint(-32768 >> (8 - shift), 32767 >> (8 - shift)) for _ in range(n)]
    vals[0], vals[1] = 32767, -32768                       # force both clamps
    src = b"".join(bytes((v & 0xFF, (v >> 8) & 0xFF)) for v in vals)
    emu = run_image(assemble(requant_program(n, shift)), {REQ_SRC: src})
    ok = True
    for i, v in enumerate(vals):
        want = max(-128, min(127, v >> shift))
        ok &= s8(emu.mem[REQ_DST + i]) == want
    return emu.cyc, ok
