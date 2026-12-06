#!/usr/bin/env python3
"""PopPol 85 kernel checks (about 10 s, no Verilator):

    python3 poppol/test_poppol_kernels.py

- the multiplier model follows docs/DECISIONS.md section 2 (signed and unsigned products, accumulate, clear, load,
  read-back, 24-bit wrap);
- every ternary layout (k = 2, 3, 4; base-3 and remap packing) builds correct tables and correct sums, at full
  activation range and with input widths that leave a partial group;
- int8 with MAC accumulate gives exact 24-bit sums, including the worst case (128 terms of -128 x -128);
- requant shifts and saturates, in software and through ACC_SAT (decision 31);
- a multiplier up to 3 cycles slow is invisible to software (decision 32);
- the row loops cost what the README says (ternary 18 + 3 per page per group, int8 14 per MAC), independent of data.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kernels as K  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


def mul_model() -> None:
    src = """
.org $C000
reset:
    ldi r4, #$80
    ldi r5, #$A0
    ldi r6, #1              ; signed, no accumulate
    st r6, [p2+2]
    ldi r6, #$80            ; -128
    st r6, [p2+0]
    ldi r6, #$7F            ; 127
    st r6, [p2+1]
    ld r0, [p2+3]
    ld r1, [p2+4]           ; -16256 = $C080
    ldi r6, #0              ; unsigned
    st r6, [p2+2]
    ldi r6, #$FF
    st r6, [p2+0]
    st r6, [p2+1]
    ld r2, [p2+3]
    ld r3, [p2+4]           ; 65025 = $FE01
    ldi r6, #$07            ; signed, accumulate, clear
    st r6, [p2+2]
    ld r6, [p2+2]
    stz r6, $20             ; reads 3: ACC_CLR reads 0
    ldi r6, #$FE            ; -2 x -3 twice = 12
    st r6, [p2+0]
    ldi r6, #$FD
    st r6, [p2+1]
    st r6, [p2+1]
    ld r6, [p2+5]
    stz r6, $21
    ldi r6, #$FF            ; load ACC = $7FFFFF, add 12: wraps to $80000B
    st r6, [p2+5]
    st r6, [p2+6]
    ldi r6, #$7F
    st r6, [p2+7]
    ldi r6, #$FD
    st r6, [p2+1]
    st r6, [p2+1]
    ld r6, [p2+5]
    stz r6, $22
    ld r6, [p2+6]
    stz r6, $23
    ld r6, [p2+7]
    stz r6, $24
    ld r6, [p2+9]
    stz r6, $25             ; reserved reads 0
    ld r6, [p2+8]
    stz r6, $26             ; ACC_SAT of $80000B, S = 0: -128
    hlt
.org $FFFE
.word reset
"""
    e = K.run_image(K.assemble(src), {})
    check(e.r[0] == 0x80 and e.r[1] == 0xC0, "multiplier: signed -128 x 127 = -16256")
    check(e.r[2] == 0x01 and e.r[3] == 0xFE, "multiplier: unsigned 255 x 255 = 65025")
    check(e.mem[0x20] == 3, "multiplier: ACC_CLR reads back 0")
    check(e.mem[0x21] == 12, "multiplier: accumulate two products after clear")
    check(bytes(e.mem[0x22:0x25]) == bytes((0x0B, 0x00, 0x80)), "multiplier: written ACC plus products wraps at 24 bits")
    check(e.mem[0x25] == 0, "multiplier: reserved register $80A9 reads 0")
    check(e.mem[0x26] == 0x80, "multiplier: ACC_SAT saturates a large negative sum to -128")


def ternary() -> None:
    for k in (4, 3, 2):
        for n_in in (48, 13):
            r = K.run_ternary(n_in, 7, k=k, seed=n_in * 10 + k)
            check(r.ok, f"ternary k={k} base3: {n_in} inputs x 7 rows, tables and sums exact")
    r = K.run_ternary(48, 7, k=4, packing="remap", seed=3)
    check(r.ok, "ternary k=4 remap: 48 x 7 exact")
    n = 128                                                   # extremes: every weight +1 / -1, activations at the rails
    x = [127 if i % 2 else -128 for i in range(n)]
    w = [[1] * n, [-1] * n, [1 if v > 0 else -1 for v in x], [-1 if v > 0 else 1 for v in x]]
    r = K.run_ternary(n, 4, k=4, x=x, w=w)
    check(r.ok, "ternary k=4: 128-input rows at full scale (sums to +/-16320) exact")


def int8acc() -> None:
    check(K.run_int8acc(48, 9, seed=5).ok, "int8 + accumulate: 48 x 9 exact")
    n = 128
    r = K.run_int8acc(n, 3, x=[-128] * n, w=[[-128] * n, [127] * n, [0] * n])
    check(r.ok, "int8 + accumulate: 128 terms of -128 x -128 = 2,097,152 fits the 24-bit accumulator")
    r = K.run_int8acc(48, 400, seed=2)
    check(r.ok, "int8 + accumulate: 400 rows (16-bit row counter, two cartridge chunks) exact")


def requant() -> None:
    for s in (0, 3, 6):
        cyc, ok = K.run_requant(32, s, seed=s)
        check(ok, f"requant shift {s}: values and both clamps exact")


def mul_rev3_additions() -> None:
    for lat in (0, 1, 2, 3):
        check(K.probe_latency(lat) and K.run_int8acc(48, 5, latency=lat, seed=lat).ok,
              f"multiplier latency {lat}: the tightest read-after-write and back-to-back sequences still see every product")
    check(not K.probe_latency(4), "multiplier latency 4: software can tell (so the limit is 3; decision 32 specifies 2)")
    for sh in (0, 3, 6):
        cyc, ok = K.run_requant_sat(32, sh, seed=sh)
        check(ok, f"ACC_SAT requant shift {sh}: values and both clamps exact")
    check(K.run_int8acc(48, 20, seed=4, sat_shift=6).ok, "int8 + accumulate with the ACC_SAT read per row: saturated int8 outputs exact")
    cyc, _ = K.run_requant_sat(64, 3)
    check(cyc / 64 < 27, f"ACC_SAT requant: {cyc / 64:.1f} cycles per value")


def costs() -> None:
    a, b = K.run_ternary(48, 10, seed=1), K.run_ternary(48, 10, seed=9)
    c = K.run_ternary(48, 11, seed=1)
    row = c.cycles - a.cycles
    # 12 groups: first 3+4+4+4 (page, weight, two loads), 11 x (3 + 4+4+3+4+3), output store 20, counter 22
    check(row == 15 + 11 * 21 + 20 + 22, f"ternary k=4 row of 48 inputs: {row} cycles (5.25 per weight in the group loop)")
    check(a.row_cycles == b.row_cycles, "ternary row loop: same cycles for different data")
    check(abs(a.build_cycles - b.build_cycles) <= 3 * 48, "ternary table build: data changes it by at most 3 cycles per activation")
    i1, i2 = K.run_int8acc(48, 10, seed=1), K.run_int8acc(48, 10, seed=9)
    i3 = K.run_int8acc(48, 11, seed=1)
    row = i3.cycles - i1.cycles
    check(row == 48 * 14 + 69, f"int8 + accumulate row of 48: {row} cycles (14 per MAC plus 69 per row)")
    check(i1.cycles == i2.cycles, "int8 + accumulate: same cycles for different data")


def main() -> None:
    mul_model()
    ternary()
    int8acc()
    requant()
    mul_rev3_additions()
    costs()
    print()
    print("ALL PASS" if not FAILS else f"FAILED: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    random.seed(0)
    main()
