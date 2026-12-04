#!/usr/bin/env python3
"""Compare two OQ 85 traces (RTL vs emulator).  Usage: trace_diff.py rtl_trace.txt emu_trace.txt

Lines are compared in order.  Exit code 0 = identical, 1 = differences (first ones are printed
with the lines before them, and a per-type count of mismatches)."""
import sys
from collections import Counter


def load(path):
    with open(path) as f:
        # Verilator prints hex in lower case, Python in upper case: compare case-insensitively
        return [ln.rstrip("\n").upper() for ln in f if ln.strip()]


def compare(a, b, a_name="RTL", b_name="EMU", context=4, max_report=3):
    """Returns (number_of_diffs, report_text)."""
    out = []
    diffs = 0
    types = Counter()
    n = max(len(a), len(b))
    for i in range(n):
        la = a[i] if i < len(a) else "<end of trace>"
        lb = b[i] if i < len(b) else "<end of trace>"
        if la != lb:
            diffs += 1
            types[(la or "?")[0]] += 1
            if diffs <= max_report:
                out.append(f"--- difference #{diffs} at line {i + 1} ---")
                for j in range(max(0, i - context), i):
                    out.append(f"      {a[j]}")
                out.append(f"  {a_name}: {la}")
                out.append(f"  {b_name}: {lb}")
    if diffs:
        out.append(f"{diffs} differing line(s) of {n}; by first letter: " + ", ".join(f"{k}={v}" for k, v in sorted(types.items())))
    return diffs, "\n".join(out)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    a, b = load(sys.argv[1]), load(sys.argv[2])
    diffs, rep = compare(a, b)
    if diffs:
        print(rep)
        return 1
    print(f"traces identical ({len(a)} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
