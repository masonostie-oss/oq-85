#!/usr/bin/env python3
"""Adds decision 80 (games/ten85/DECISION_80.md) to docs/DECISIONS.md after the last numbered decision of section 1,
whatever other overlays added before it.  Run once from the repository's top folder: python3 games/ten85/add_decision_80.py"""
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
    last = max(i for i in range(end) if lines[i][:1].isdigit() and ". **" in lines[i][:8])
    lines.insert(last + 1, line)
    doc.write_text("\n".join(lines))
    print("decision 80 added to docs/DECISIONS.md")
