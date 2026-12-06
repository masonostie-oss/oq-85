#!/usr/bin/env python3
"""Measure the PopPol 85 kernels on the cycle-exact emulator and turn them into tokens per second.

    python3 poppol/bench.py            # prints the tables (about 1 minute)
    python3 poppol/bench.py --md FILE  # also writes them as Markdown

Every matrix of the Quick and Deep models is run once at its real shape (rows x inputs) with random data and the
result is checked against Python.  The row loops have no data-dependent branches; the table build spends 3 more
cycles per negative activation (a few hundred cycles per token at most).  So one layer is measured and multiplied by
the layer count.

Measured: matrix-vector products (ternary table kernel, int8 with MAC accumulate), attention dot products (int8 with
MAC accumulate, at full context), requantisation per element.  Estimated (labelled): the rest of the glue (norms,
softmax, SiLU, residual adds, sampling), see GLUE below.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kernels as K  # noqa: E402


@dataclass
class Model:
    name: str
    layers: int
    d: int
    qkv: int            # rows of the fused Q, K, V matrix
    ff: int             # feed-forward width (gated: gate and up are both ff rows)
    vocab: int
    ctx: int
    heads: int
    head_dim: int
    kv_width: int       # K (and V) width per layer, for the cache size
    matrices: list[tuple[str, int, int]] = field(default_factory=list)   # (name, n_in, rows) per layer

    def __post_init__(self) -> None:
        self.matrices = [("qkv", self.d, self.qkv), ("o", self.d, self.d),
                         ("gate+up", self.d, 2 * self.ff), ("down", self.ff, self.d)]

    @property
    def params(self) -> int:
        return self.layers * sum(n * r for _, n, r in self.matrices) + self.vocab * self.d

    @property
    def kv_bytes(self) -> int:
        return self.layers * 2 * self.ctx * self.kv_width


QUICK = Model("Quick", layers=3, d=48, qkv=144, ff=128, vocab=512, ctx=32, heads=2, head_dim=24, kv_width=48)
# Deep: 5 layers, width 64, two 32-wide query heads sharing one 32-wide K/V head (so the cache is 10 KB at 32 tokens,
# as POPPOL85_OQ85_FIT.md assumes), feed-forward 176.  About 263K parameters.
DEEP = Model("Deep", layers=5, d=64, qkv=128, ff=176, vocab=512, ctx=32, heads=2, head_dim=32, kv_width=32)

REQ_SHIFT = 3


def glue_estimate(m: Model, req: float, t: int) -> int:
    """Per-layer work besides the matrix products and attention dot products.  `req` is the MEASURED requant cost
    per element; the other per-element costs are my estimates from instruction counts (not run)."""
    resid = 20                   # 16-bit residual add per element
    silu_mul = 35                # SiLU table read plus one multiply on the multiplier
    norm = 2 * (m.d * 14 + 250 + m.d * 30)      # two RMS norms: sum of squares, 1/sqrt table, scale
    softmax = m.heads * (t * 65 + 300)          # max, exp table, sum, one reciprocal, scale
    requant = req * (m.qkv + 2 * m.ff + m.ff + m.heads * t + m.d)   # q k v, gate and up, gated h, scores, attn out
    return int(norm + softmax + requant + silu_mul * m.ff + resid * 2 * m.d)


def head_extra(m: Model) -> int:
    return m.vocab * 15 + 400    # pick the next token over 16-bit logits, embedding copy (estimate)


def measure_ternary(n_in: int, rows: int, ks=(4, 3, 2)) -> dict[int, K.Result]:
    out = {}
    for k in ks:
        r = K.run_ternary(n_in, rows, k=k)
        assert r.ok, (n_in, rows, k)
        out[k] = r
    return out


def measure_attention(m: Model, t: int) -> tuple[int, bool]:
    s = K.run_int8acc(m.head_dim, t)           # scores: one head's q against t keys
    v = K.run_int8acc(t, m.head_dim)           # values: V stored transposed, one row per output dim
    return m.heads * (s.cycles + v.cycles), s.ok and v.ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", type=Path, default=None)
    args = ap.parse_args()
    out: list[str] = []

    def p(line: str = "") -> None:
        print(line)
        out.append(line)

    req_cyc, ok = K.run_requant(64, REQ_SHIFT)
    assert ok
    req = req_cyc / 64
    sat_cyc, ok2 = K.run_requant_sat(64, REQ_SHIFT)
    assert ok2
    req_sat = sat_cyc / 64
    # the remap packing (DECISIONS 25 as written) against the base-3 packing, one shape
    rb = K.run_ternary(48, 144, 4, "base3")
    rr = K.run_ternary(48, 144, 4, "remap")
    assert rb.ok and rr.ok

    p("## Kernel cost, measured")
    p()
    p("| Kernel | Shape (inputs x rows) | Cycles per weight in the rows | Including table build and setup | Checked |")
    p("|---|---|---|---|---|")
    p(f"| ternary, 4 trits per byte, base-3 byte (no remap) | 48 x 144 | {rb.per_weight_rows:.2f} | {rb.per_weight_all:.2f} | {rb.ok} |")
    p(f"| ternary, 4 trits per byte, 2-bit packing + remap table | 48 x 144 | {rr.per_weight_rows:.2f} | {rr.per_weight_all:.2f} | {rr.ok} |")
    i8 = K.run_int8acc(48, 144)
    p(f"| int8, MAC accumulate | 48 x 144 | {i8.per_weight_rows:.2f} | {i8.per_weight_all:.2f} | {i8.ok} |")
    p(f"| requant 16-bit to int8, shift {REQ_SHIFT}, saturate, in software | 64 values | {req:.1f} per value | | {ok} |")
    p(f"| requant through ACC_SAT (decision 31) | 64 values | {req_sat:.1f} per value | | {ok2} |")
    p()
    p(f"Table build (ternary, per group of inputs): k=4 (81 entries) {(rb.build_cycles) / 12:.0f} cycles, "
      f"shared by every row that reads the same input.")
    p()

    summary = []
    for m in (QUICK, DEEP):
        p(f"## {m.name}: {m.layers} layers, width {m.d}, feed-forward {m.ff}, vocabulary {m.vocab}, "
          f"context {m.ctx}; {m.params:,} weights")
        p()
        p("| Matrix (per layer) | Inputs x rows | ternary k=4: cycles / table RAM | k=3 | k=2 | int8 + accumulate |")
        p("|---|---|---|---|---|---|")
        tern_best = tern_k4 = i8_layer = 0
        ram_k4 = ram_best = 0
        best_pick = []
        for name, n_in, rows in m.matrices:
            t = measure_ternary(n_in, rows)
            i = K.run_int8acc(n_in, rows)
            assert i.ok
            lay = {k: K.TernaryLayout(n_in, k) for k in t}
            cells = [f"{t[k].cycles:,} / {lay[k].table_ram / 1024:.1f} KB" for k in (4, 3, 2)]
            p(f"| {name} | {n_in} x {rows} | " + " | ".join(cells) + f" | {i.cycles:,} |")
            tern_k4 += t[4].cycles
            ram_k4 = max(ram_k4, lay[4].table_ram)
            # best that keeps tables within 4 KB
            fits = [k for k in t if lay[k].table_ram <= 4096]
            kb = min(fits, key=lambda k: t[k].cycles)
            best_pick.append(f"{name} k={kb}")
            tern_best += t[kb].cycles
            ram_best = max(ram_best, lay[kb].table_ram)
            i8_layer += i.cycles
        th = measure_ternary(m.d, m.vocab, ks=(4,))[4]
        ih = K.run_int8acc(m.d, m.vocab)
        assert ih.ok
        p(f"| head (once per reply token) | {m.d} x {m.vocab} | {th.cycles:,} / {K.TernaryLayout(m.d, 4).table_ram / 1024:.1f} KB | | | {ih.cycles:,} |")
        p()
        att_full, aok = measure_attention(m, m.ctx)
        att_half, aok2 = measure_attention(m, m.ctx // 2)
        assert aok and aok2
        glue_full = glue_estimate(m, req, m.ctx)
        glue_half = glue_estimate(m, req, m.ctx // 2)
        sat_full = glue_estimate(m, req_sat, m.ctx)
        sat_half = glue_estimate(m, req_sat, m.ctx // 2)
        p(f"Attention dot products per layer (measured, int8 + accumulate): {att_full:,} cycles at {m.ctx} tokens of context, "
          f"{att_half:,} at {m.ctx // 2}. Other per-layer work (estimate, requant measured at {req:.0f} cycles per value): "
          f"{glue_full:,} at {m.ctx}, {glue_half:,} at {m.ctx // 2}. Head extras (estimate): {head_extra(m):,}.")
        p()
        p(f"RAM: K/V cache {m.kv_bytes / 1024:.1f} KB; ternary tables, largest matrix: {ram_k4 / 1024:.1f} KB with k=4 everywhere, "
          f"{ram_best / 1024:.1f} KB with the RAM-fitting pick ({', '.join(best_pick)}).")
        p()
        p("| Plan | Reply token, context full | Reply token, context half | Prompt token (no head), context half |")
        p("|---|---|---|---|")
        plans = [("ternary, k=4 everywhere (RAM ignored)", tern_k4, th.cycles, False),
                 ("ternary, tables within 4 KB", tern_best, th.cycles, False),
                 ("int8 + accumulate", i8_layer, ih.cycles, False),
                 ("**chosen:** ternary, tables within 4 KB, requant through ACC_SAT", tern_best, th.cycles, True),
                 ("int8 + accumulate, requant through ACC_SAT", i8_layer, ih.cycles, True)]
        for label, layer_mm, head_mm, sat in plans:
            gf, gh = (sat_full, sat_half) if sat else (glue_full, glue_half)

            def tok(att: int, glue: int, head: bool) -> int:
                return m.layers * (layer_mm + att + glue) + ((head_mm + head_extra(m)) if head else 0)
            full = tok(att_full, gf, True)
            half = tok(att_half, gh, True)
            prompt = tok(att_half, gh, False)
            cells = [f"{c:,} cycles = **{K.CLOCK_HZ / c:.2f} tok/s**" for c in (full, half, prompt)]
            p(f"| {label} | " + " | ".join(cells) + " |")
            summary.append((m.name, label, K.CLOCK_HZ / full, K.CLOCK_HZ / half))
        p()
        p(f"Matrix share of a reply token (ternary within 4 KB, half context): "
          f"{(m.layers * tern_best + th.cycles) / (m.layers * (tern_best + att_half + glue_half) + th.cycles + head_extra(m)) * 100:.0f}%.")
        p()

    if args.md:
        args.md.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
