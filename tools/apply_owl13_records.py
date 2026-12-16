#!/usr/bin/env python3
"""Puts decisions 66-75 (OWL 85 1.1 to 1.3, Ten 85's finish and the records that came with 1.3) into
docs/DECISIONS.md, each in number order among section 1's decisions, and brings section 6's Next line up to date.
A decision already there is left as it is, and so are later ones (80 and up, from other zips), so it is safe to run
twice and in any order with other zips.  Run from the repo root:  python3 tools/apply_owl13_records.py"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEC = ROOT / "docs" / "DECISIONS.md"
NEW = [l for l in (ROOT / "docs" / "records" / "owl-1-3-decisions.md").read_text().split("\n") if l.strip()]
NEXT = ("**Next (2026-12-16, decision 75):** OWL 85 1.3 (decision 71: full test run, zip), then Ten 85 1.1 (saves "
        "first), the Jumper 85 greybox, Studio85.exe, Royale 85 (decision 68), Bitnoids 85 (decision 74), Combat 85 and "
        "Monster 85. **Hardware:** board Rev A is designed (187 of 197 FPGA pins, an M.2 slot for OQ-GPU 85); the "
        "purchase is on hold; post-route timing and the FPGA pin file are left.")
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
