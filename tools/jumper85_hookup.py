#!/usr/bin/env python3
"""Hook the Jumper 85 greybox into the shared files, without overwriting them (so it works whatever other overlays
were applied before or after it).  Safe to run more than once: each step checks first and does nothing if done.

  python3 tools/jumper85_hookup.py

  1. docs/DECISIONS.md   decision 81 (games/jumper85/DECISION_81.md) goes after the last numbered decision of section 1
  2. scripts/run_tests.sh the Jumper 85 cart test, after the Ten 85 cart test (or before the last line)
  3. tools/test_fast.py  the fast core vs the reference emulator on the Jumper 85 cart, beside the Ten 85 cart's run
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def decisions() -> str:
    p = ROOT / "docs" / "DECISIONS.md"
    s = p.read_text()
    entry = (ROOT / "games" / "jumper85" / "DECISION_81.md").read_text().strip()
    if re.search(r"^81\. \*\*", s, re.M):
        return "decision 81: already there"
    lines = s.split("\n")
    end = next((i for i, ln in enumerate(lines) if ln.startswith("## 2.")), len(lines))
    last = max(i for i, ln in enumerate(lines[:end]) if re.match(r"^\d+\. \*\*", ln))
    lines.insert(last + 1, entry)
    p.write_text("\n".join(lines))
    return f"decision 81: added after line {last + 1}"


RUN = ('echo "--- Jumper 85 greybox cart on the board with OWL (title, saves at checkpoints, Continue, a bot plays the '
       'whole level, a death, OWL button mid-play, volume)"\n'
       'python3 tools/test_jumper85.py | grep -E "FAIL|ALL PASS|FAILED"\n')


def run_tests() -> str:
    p = ROOT / "scripts" / "run_tests.sh"
    s = p.read_text()
    if "test_jumper85.py" in s:
        return "run_tests.sh: already there"
    anchor = "python3 tools/test_ten85_cart.py"
    i = s.find(anchor)
    if i >= 0:
        j = s.index("\n", i) + 1
        s = s[:j] + RUN + s[j:]
    else:
        k = s.rfind('echo "=== ALL SUITES PASSED"')
        s = s[:k] + RUN + s[k:] if k >= 0 else s + RUN
    p.write_text(s)
    return "run_tests.sh: added"


FAST = '''    # the Jumper 85 greybox cart in the top slot, A held at power-on: OWL starts it; A on the title, then running and jumping
    if flt in "cart_jumper85_station" and (ROOT / "tools" / "build_jumper85.py").exists():
        import build_jumper85
        jp, _, _ = build_jumper85.build(ROOT / "build" / "fast_test", name="jumper85_fast")
        seq = [(40 * FRAME, 0), (60 * FRAME, 0x10), (64 * FRAME, 0)]
        seq += [(f, p | 0x08 | 0x20) for f, p in padseq_random(17, nf, start=200, bits=(0x04, 0x10))]
        spec_kw = boot("station", brom, rtc=oq85_boards.rtc_with_settings(0x01), pad=0x10, padseq=seq)
        cart = bytearray(jp.read_bytes())
        spec_kw["spec"].top, spec_kw["spec"].top_ram = cart, len(cart)
        compare("cart_jumper85_station", **spec_kw)
'''


def test_fast() -> str:
    p = ROOT / "tools" / "test_fast.py"
    s = p.read_text()
    if "cart_jumper85_station" in s:
        return "test_fast.py: already there"
    m = re.search(r'^ +compare\("cart_ten85_station".*\n', s, re.M)
    if not m:
        return "test_fast.py: Ten 85 cart run not found, left as it is (the Jumper 85 test still runs on its own)"
    s = s[:m.end()] + FAST + s[m.end():]
    p.write_text(s)
    return "test_fast.py: added"


def main():
    for step in (decisions, run_tests, test_fast):
        print(step())


if __name__ == "__main__":
    sys.exit(main())
