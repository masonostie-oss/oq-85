#!/usr/bin/env python3
"""Static timing estimate for the OQ-85 chip with ABC, from the netlist timing_blif.ys writes.

    python3 scripts/synth/timing.py [--abc yosys-abc] [--corners tt_025C_5v00,ss_125C_4v50]

Maps the logic between flops to GF180MCU cells and reports, for each corner:
  * the worst path anywhere in the chip, timed for speed (delay-driven mapping), with its two ends;
  * each output pin's own path (from the flops and input pins that feed it);
  * the logic in front of each flop that loads on a sub-tick rather than once per system cycle.
Corners are GF180MCU 7-track library names: tt_025C_5v00 (typical, 25 C, 5 V), ss_125C_4v50 (slow, 125 C, 4.5 V),
tt_025C_3v30 (typical, 3.3 V) and ss_125C_3v00 (slow, 125 C, 3.0 V, the worst case for a 3.3 V supply).
Logic delay only: no wires, no clock tree, no pads. A sub-tick is 31.25 ns (32 MHz), a system cycle 125 ns.
"""
import argparse, os, re, subprocess, sys

OUT = "build/synth"
PINS = ["mem_addr", "mem_wdata", "mem_we", "mem_en", "hsync", "vsync", "blank_n", "pix_out",
        "pwm_out", "pad_clk", "link_tx", "link_clk_drv", "halted"]
# Flops that load on every sub-tick (or on a sub-tick other than the system-cycle edge), so the logic in front of
# them has one sub-tick (31.25 ns), not a whole system cycle: the memory write strobe and read latch, the sub-tick
# counter, and the registered video and pad-clock pins.
SUBTICK = ["wr_q.d", "m_rdata_q.d", "sub.d", "pix_out.d", "hsync.d", "vsync.d", "blank_n.d", "pad_clk.d"]
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def fix_blif(src, dst, exclude=()):
    """Make Yosys' BLIF readable by ABC: flops that `expose` left in place (ones with a reset) become
    .latch lines, and a pin that is both an input and an output (link_clk, a tri-state) gets its own
    name for the output side."""
    text = open(src).read()
    ins = outs = None
    for line in text.replace("\\\n", " ").splitlines():
        if line.startswith(".inputs"):
            ins = set(line.split()[1:])
        elif line.startswith(".outputs"):
            outs = line.split()[1:]
    both = ins & set(outs)
    out_lines, cur = [], ""
    for raw in text.splitlines():
        cur += raw
        if raw.endswith("\\"):
            cur = cur[:-1] + " "
            continue
        line, cur = cur, ""
        tok = line.split()
        if tok and tok[0] == ".subckt" and tok[1].startswith("$_DFF"):
            pins = dict(t.split("=", 1) for t in tok[2:])
            line = f".latch {pins['D']} {pins['Q']} 0"
        elif tok and tok[0] == ".outputs":
            line = " ".join(t + "_drv" if t in both else t for t in tok if not t.startswith(tuple(exclude)) or t == ".outputs")
        elif tok and tok[0] == ".names" and tok[-1] in both:
            line = " ".join(tok[:-1] + [tok[-1] + "_drv"])
        out_lines.append(line)
    open(dst, "w").write("\n".join(out_lines) + "\n")
    names = {"in": [], "out": [], "lq": [], "ld": []}
    for line in out_lines:
        tok = line.split()
        if not tok:
            continue
        if tok[0] == ".inputs":
            names["in"] = tok[1:]
        elif tok[0] == ".outputs":
            names["out"] = tok[1:]
        elif tok[0] == ".latch":
            names["ld"].append(tok[1]); names["lq"].append(tok[2])
    return names


def abc(exe, cmds):
    r = subprocess.run([exe, "-c", "; ".join(cmds)], capture_output=True, text=True)
    out = ANSI.sub("", r.stdout + r.stderr)
    m = re.findall(r"Delay =\s*([\d.]+) ps", out)
    if r.returncode or not m:
        sys.exit(f"ABC failed:\n{out[-2000:]}")
    se = re.findall(r"Start-point = (\w+)\.\s+End-point = (\w+)\.", out)
    return float(m[-1]) / 1000.0, (se[-1] if se else None)


def endpoint(tag, names):
    kind, idx = re.match(r"(pi|po)(\d+)", tag).groups()
    idx = int(idx)
    lst = names["in"] + names["lq"] if kind == "pi" else names["out"] + names["ld"]
    return lst[idx] if idx < len(lst) else tag


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--abc", default=os.environ.get("ABC", "yosys-abc"))
    ap.add_argument("--corners", default="tt_025C_5v00,ss_125C_4v50")
    ap.add_argument("--exclude", default="", help="comma list of name prefixes whose flops' inputs are left out "
                    "of the worst-path search, e.g. u_mul. to see the worst path outside the multiplier")
    ap.add_argument("--no-pins", action="store_true", help="worst path only")
    a = ap.parse_args()
    blif = f"{OUT}/timing.blif"
    names = fix_blif(f"{OUT}/timing_raw.blif", blif, [e for e in a.exclude.split(",") if e])
    outs = names["out"]
    report = []
    for corner in a.corners.split(","):
        lib = f"{OUT}/lib/gf180_{corner}.lib"
        head = [f"read_lib -w {lib}", f"read_blif {blif}"]
        flow = "strash; ifraig; scorr; dc2; strash; &get -n; &dch -f; &nf -D 1000; &put; buffer; upsize -D 1000; dnsize -D 1000; stime -p"
        worst, se = abc(a.abc, head + [flow])
        ends = f"{endpoint(se[0], names)} -> {endpoint(se[1], names)}" if se else "?"
        report.append(f"[{corner}] worst path {worst:.1f} ns: {ends}")
        groups = [("pin", p) for p in PINS] + [("sub-tick flop", p) for p in SUBTICK]
        for kind, pin in ([] if a.no_pins else groups):
            idx = [i for i, n in enumerate(outs) if re.sub(r"\[\d+\]$", "", n).split(".")[-1 if kind == "pin" else -2:]
                   == pin.split(".")[-1 if kind == "pin" else -2:] and (kind == "pin") == ("." not in n)]
            if not idx:
                report.append(f"[{corner}]   {kind} {pin}: not found"); continue
            n = 1                                   # the first run of adjacent bits (a flop can also be
            while n < len(idx) and idx[n] == idx[0] + n:  # listed again under its hierarchical name)
                n += 1
            lo = idx[0]
            d, _ = abc(a.abc, head + ["strash", f"cone -O {lo} -R {n}", flow.replace("ifraig; scorr; ", "")])
            report.append(f"[{corner}]   {kind + ' ' + pin:<26} {d:5.1f} ns")
    text = "\n".join(report)
    if not a.exclude and not a.no_pins:
        open(f"{OUT}/timing.txt", "w").write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
