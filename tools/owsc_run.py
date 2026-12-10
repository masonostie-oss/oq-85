#!/usr/bin/env python3
"""Run an OWSC program the way the OQ 85 really starts: the system ROM boots, then your program runs from board ROM
in OWL's place, so it can use the system ROM's routines (the font, the card, the clock) through `extern fn`.

  python3 tools/owsc_run.py prog.owsc

Your program is compiled for $8100 (up to $BFFF, 16 KB), its automatic arrays from $0E00 (the program RAM a program
gets), and packed as an OWL image, build/run/<name>.owp.  Drag that onto OQ85.exe: it goes in as the board ROM, in
OWL's place (Built-in next to Board ROM brings OWL back).  Used by docs/OWSC_GUIDE.md.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("asm", "lang", "tools"):
    sys.path.insert(0, str(ROOT / _p))
import owfc          # noqa: E402
import owp           # noqa: E402
import owsc          # noqa: E402


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    src = Path(sys.argv[1])
    try:
        text, _ = owsc.compile_program_ex(src.read_text(encoding="utf-8"), base_addr=0x8100, path=src, program=True,
                                          ram_base=0x0E00)
    except owsc.OWSCError as e:
        raise SystemExit(f"{src.name}: {e}")
    code = bytes(owfc.assemble(text, base_addr=0x8100, base_dir=src.parent))
    if len(code) > 0x3F00:
        raise SystemExit(f"{src.name}: {len(code):,} bytes, more than the 16,128 that fit at $8100-$BFFF")
    window = bytes(0x100) + code
    img = owp.build_owp({0: window[:0x2000], 1: window[0x2000:0x4000], 3: b""}, name=src.stem.upper()[:16], entry=0x8100,
                        ptype=2, b_page=1)
    out = ROOT / "build" / "run"
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{src.stem}.owp"
    dest.write_bytes(img)
    print(f"{src.name}: {len(code):,} bytes at $8100 -> {dest.relative_to(ROOT)}")
    print("Drag it onto OQ85.exe (it goes in as the board ROM; Built-in next to Board ROM brings OWL back).")


if __name__ == "__main__":
    main()
