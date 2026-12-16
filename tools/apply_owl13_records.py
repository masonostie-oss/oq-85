#!/usr/bin/env python3
"""Adds decisions 71-75 (OWL 85 1.3 and the records that came with it) to docs/DECISIONS.md, after decision 70, and
brings section 6's Next line up to date.  Safe to run twice; it leaves any later decisions (80 and up) where they are.
Run from the repo root:  python3 tools/apply_owl13_records.py"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEC = ROOT / "docs" / "DECISIONS.md"
NEW = (ROOT / "docs" / "records" / "owl-1-3-decisions.md").read_text().strip("\n").split("\n")
NEXT = ("**Next (2026-12-16, decision 75):** OWL 85 1.3 (decision 71: full test run, zip), then Ten 85 1.1 (saves "
        "first), the Jumper 85 greybox, Studio85.exe, Royale 85 (decision 68), Bitnoids 85 (decision 74), Combat 85 and "
        "Monster 85. **Hardware:** board Rev A is designed (187 of 197 FPGA pins, an M.2 slot for OQ-GPU 85); the "
        "purchase is on hold; post-route timing and the FPGA pin file are left.")

lines = DEC.read_text().split("\n")
if not any(l.startswith("71. **OWL 85 1.3") for l in lines):
    at = next(i for i, l in enumerate(lines) if l.startswith("70. "))
    lines[at + 1:at + 1] = NEW
nxt = next(i for i, l in enumerate(lines) if l.startswith("**Next"))
lines[nxt] = NEXT
DEC.write_text("\n".join(lines))
print("docs/DECISIONS.md: decisions 71-75 in, section 6 brought up to date")
