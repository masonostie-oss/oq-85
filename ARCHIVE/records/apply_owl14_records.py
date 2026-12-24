#!/usr/bin/env python3
"""Puts decisions 82 and 83 (OWL 85 1.4, the home computer pass, and the Dec 16 alignment) into docs/DECISIONS.md,
each in number order among section 1's decisions, and brings section 6's Next line up to date.  A decision already
there is left as it is, and so are the others (80 and 81 come from the Ten 85 1.1 and Jumper 85 zips), so it is safe
to run twice and in any order with other zips.  Run from the repo root:  python3 tools/apply_owl14_records.py"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEC = ROOT / "docs" / "DECISIONS.md"
NEW = [l for l in (ROOT / "docs" / "records" / "owl-1-4-decisions.md").read_text().split("\n") if l.strip()]
NEXT = ("**Next (2026-12-16, OQ 85 finish plan, decisions 82-83):** one thing at a time, games paused. Done: OWL 85 1.4 "
        "(decision 82). Then Ten 85 1.1's test run and zip, the records tidy, Platform Contract v2, chip timing, the "
        "board FPGA logic and the Rev A pin file, the Rev A update (M.2 out, a logic analyzer header and FPGA JTAG), "
        "Studio 85.exe part 1, Jumper 85 to M3, Studio 85.exe part 2, the manual and quick-start card, the release "
        "check. **Hardware:** no purchase until much later; no OQ-GPU 85 card (decision 83).")
NUM = re.compile(r"^(\d+)\. ")

lines = DEC.read_text().split("\n")
added = []
for rec in NEW:
    n = int(NUM.match(rec).group(1))
    start = next(i for i, l in enumerate(lines) if l.startswith("## 1."))
    end = next(i for i, l in enumerate(lines) if i > start and l.startswith("## "))
    nums = {i: int(NUM.match(l).group(1)) for i, l in enumerate(lines[start:end], start) if NUM.match(l)}
    if n in nums.values():
        continue
    before = [i for i, v in nums.items() if v < n]
    at = max(before) + 1 if before else end
    lines.insert(at, rec)
    added.append(n)
nxt = next(i for i, l in enumerate(lines) if l.startswith("**Next"))
lines[nxt] = NEXT
DEC.write_text("\n".join(lines))
print(f"docs/DECISIONS.md: added decisions {added or 'none (all there)'}; section 6's Next line brought up to date")
