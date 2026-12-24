#!/usr/bin/env python3
"""Break the OWSC Ten 85 engine on purpose, one change at a time; the frozen vectors must notice every one.

  python3 tools/mutate_ten85.py

Each mutation edits a copy of games/ten85/engine/, runs units + rounds + matches + the special cases through the harness, and must
produce at least one mismatch (or a crash).  A mutation that survives means the vectors do not cover that rule."""
import shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ten85_harness as T

MUTATIONS = [
    ("easy bot reads the piles like the others", "rules.owsc", "    if th == 255 {", "    if th == 254 {"),
    ("bot prefers the discard on a tie", "rules.owsc", "    if vd >= vc {\n        return SRC_DRAW;", "    if vd > vc {\n        return SRC_DRAW;"),
    ("shuffle stops one swap early", "rules.owsc", "    while si > 1 {\n        si -= 1;", "    while si > 2 {\n        si -= 1;"),
    ("error check uses <=", "rules.owsc", "if rng_byte() < th {", "if rng_byte() <= th {"),
    ("a natural card bumps a natural card", "rules.owsc", "if cs[base + fk] >= 12 {\n                t_focus", "if cs[base + fk] >= 1 {\n                t_focus"),
    ("a bumped Queen no longer counts as wild", "rules.owsc", "if cs[base + fk] >= 12 {\n                t_focus", "if cs[base + fk] >= 13 {\n                t_focus"),
    ("complete() accepts an empty slot", "rules.owsc", "if fs[base + cq] != SL_UP {", "if fs[base + cq] == SL_HID {"),
    ("later finishers do not score", "rules.owsc", "                    if t_won != 0 {\n                        rd_win |= 1 << who;\n                    }", "                    if t_won != 0 {\n                        rd_win |= 0;\n                    }"),
    ("match ends at 2 points", "rules.owsc", "        if top >= 3 {", "        if top >= 2 {"),
    ("wild goes to the highest hidden slot", "rules.owsc", "        return h;\n    }\n    let em", "        return 9;\n    }\n    let em"),
    ("bot values a hidden-slot card as 2", "rules.owsc", "    if fs[vk] == SL_HID {\n        return 3;", "    if fs[vk] == SL_HID {\n        return 2;"),
    ("discard is not reshuffled", "rules.owsc", "    dn = sn;\n    sn = 0;\n    shuffle_draw();", "    dn = sn;\n    sn = 0;"),
    ("second joker is a one", "rules.owsc", "    dr[53] = 0;", "    dr[53] = 1;"),
    ("a card left in hand is not discarded on a win", "rules.owsc", "        if nxt != NONE {\n            ds[sn] = nxt;\n            sn += 1;\n        }\n        t_won = 1;", "        t_won = 1;"),
    ("flip takes the highest hidden slot", "rules.owsc", "        fk = first_slot(base, SL_HID);\n        if flip_pick != NONE {", "        fk = 9;\n        if flip_pick != NONE {"),
    ("starter does not advance", "rules.owsc", "        starter += 1;\n        if starter >= np {\n            starter = 0;\n        }\n        deal();", "        deal();"),
    ("void round is not dealt again", "rules.owsc", "        if rd_void != 0 {\n            deal();\n            continue;\n        }", "        if rd_void != 0 {\n            continue;\n        }"),
    ("bot picks among legal sources wrongly", "rules.owsc", "if sn != 0 && idx == 1 {", "if sn != 0 && idx == 2 {"),
    ("LFSR taps: s2 constant changed", "prng.owsc", "s2 ^= $20;", "s2 ^= $40;"),
]

def main():
    survived = []
    T.QUIET = True
    for name, fname, old, new in MUTATIONS:
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(T.ENGINE, d, dirs_exist_ok=True)
            f = Path(d) / fname
            src = f.read_text()
            assert old in src, f"mutation text not found: {name}"
            f.write_text(src.replace(old, new, 1))
            try:
                drv = T.Driver(d)
                bad = sum(fn(drv)[1] for fn in (T.run_units, T.run_rounds, T.run_matches, T.run_special))
            except Exception as exc:        # a compile error or a hang also counts as caught
                bad = 1
        print(("caught    " if bad else "SURVIVED  ") + name + (f"  ({bad} mismatches)" if bad > 1 else ""))
        if not bad:
            survived.append(name)
    print(f"\n{len(MUTATIONS) - len(survived)} of {len(MUTATIONS)} mutations caught" + (f"; survived: {survived}" if survived else ""))
    sys.exit(1 if survived else 0)

if __name__ == "__main__":
    main()
