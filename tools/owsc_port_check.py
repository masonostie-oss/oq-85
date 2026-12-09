#!/usr/bin/env python3
"""Does an OWSC 0.x program mean the same in OWSC 1.0?

    python3 tools/owsc_port_check.py prog.owsc [more.owsc ...] [--base 0x8100] [--ram-base 0x0300]

Compiles each file twice, under the 0.x operator rules (all arithmetic one rank, left to right) and the 1.0 rules
(docs/OWSC_REFERENCE.md section 5), and names every function whose code differs: those are the places where an
unparenthesised chain such as `a << 1 + b` now means something else.  Add parentheses there to keep the old meaning.
It also says when a file uses a name that 1.0 reserves.  Exit code 0 when every file means the same."""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "lang"), str(ROOT / "asm")]
import owsc  # noqa: E402

LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")


def chunks(text: str) -> dict[str, list[str]]:
    """OWFC text split by function: the top-level code, then each function, then the data."""
    out: dict[str, list[str]] = {"(top level)": []}
    cur = "(top level)"
    for line in text.splitlines():
        m = LABEL.match(line)
        if m and not m.group(1).startswith("__"):
            cur = m.group(1) if m.group(1) != "owsc_entry" else "(top level)"
            out.setdefault(cur, [])
        out[cur].append(line)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--base", type=lambda s: int(s.replace("$", "0x"), 0), default=0xC000)
    ap.add_argument("--ram-base", type=lambda s: int(s.replace("$", "0x"), 0), default=0x0200)
    a = ap.parse_args()
    bad = 0
    for f in a.files:
        src = f.read_text(encoding="utf-8")
        try:
            old = owsc.compile_program_ex(src, base_addr=a.base, path=f, ram_base=a.ram_base, legacy=True, fold=False)[0]
        except owsc.OWSCError as e:
            print(f"{f}: does not compile under the 0.x rules: {e}")
            bad += 1
            continue
        new = owsc.compile_program_ex(src, base_addr=a.base, path=f, ram_base=a.ram_base, legacy="prec", fold=False)[0]
        if old == new:
            print(f"{f}: means the same in OWSC 1.0")
        else:
            co, cn = chunks(old), chunks(new)
            diff = [k for k in co if co.get(k) != cn.get(k)]
            print(f"{f}: CHANGES MEANING in OWSC 1.0 in: {', '.join(owsc._pretty_names(d) for d in diff)}")
            bad += 1
        try:
            owsc.compile_program_ex(src, base_addr=a.base, path=f, ram_base=a.ram_base)
        except owsc.OWSCError as e:
            print(f"{f}: does not compile as OWSC 1.0: {e}")
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
