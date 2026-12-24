#!/usr/bin/env python3
"""Puts decision 84 (Platform Contract v2, system ROM 0.9) into docs/DECISIONS.md, in number order among section 1's
decisions, and marks steps 2 and 4 of the finish plan in section 6's Next line.  A decision already there is left as it
is, and so are the others, so it is safe to run twice and in any order with other zips.  Run from the repo root:
python3 tools/apply_contract_v2_records.py"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEC = ROOT / "docs" / "DECISIONS.md"
NEW = [l for l in (ROOT / "docs" / "records" / "contract-v2-decisions.md").read_text().split("\n") if l.strip()]
STEPS = [("2 Ten 85 1.1's final test run and zip (in progress, decision 80)",
          "2 Ten 85 1.1's final test run and zip (**zip delivered**, decision 80)"),
         ("4 Platform Contract v2.", "4 Platform Contract v2 (**done**, decision 84: system ROM 0.9 checks the contract "
          "version, screen and SYS_CAPS at launch).")]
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
for old, new in STEPS:
    lines[nxt] = lines[nxt].replace(old, new)
DEC.write_text("\n".join(lines))
print(f"docs/DECISIONS.md: added decisions {added or 'none (all there)'}; finish plan steps 2 and 4 marked in section 6")
