#!/usr/bin/env python3
"""Adds decision 80 (games/ten85/DECISION_80.md) to docs/DECISIONS.md in number order in section 1 (before the first
decision numbered above 80, else after the last), whatever other overlays added before it.  Run once from the repository's top folder: python3 games/ten85/add_decision_80.py"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
doc = ROOT / "docs" / "DECISIONS.md"
line = (ROOT / "games" / "ten85" / "DECISION_80.md").read_text().strip()
text = doc.read_text()
if "\n80. **" in text:
    print("decision 80 is already in docs/DECISIONS.md")
else:
    lines = text.split("\n")
    end = next(i for i, x in enumerate(lines) if x.startswith("## 2."))
    nums = [(i, int(lines[i].split(".")[0])) for i in range(end) if lines[i][:1].isdigit() and ". **" in lines[i][:8]]
    later = [i for i, n in nums if n > 80]
    lines.insert(later[0] if later else nums[-1][0] + 1, line)
    doc.write_text("\n".join(lines))
    print("decision 80 added to docs/DECISIONS.md")
