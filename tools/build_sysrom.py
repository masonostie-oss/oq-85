#!/usr/bin/env python3
"""Build the OWOS 85 system ROM (owl/sysrom/sysrom.owfc): 16 KB for $C000-$FFFF with the Fletcher-16 of $C000-$FFDF
written at $FFF0 (sum1) and $FFF1 (sum2), which the self-test checks (error E2).

  python3 tools/build_sysrom.py              writes build/sysrom.bin and prints the space used
  python3 tools/build_sysrom.py --owfc       also writes build/sysrom_img.owfc (the image as .byte lines, for parity.py)
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("asm", "tools"):
    sys.path.insert(0, str(ROOT / _p))
import owfc  # noqa: E402
import owp   # noqa: E402

SRC = ROOT / "owl" / "sysrom" / "sysrom.owfc"
OUT = ROOT / "build" / "sysrom.bin"
SUM_AT = 0xFFF0 - 0xC000
CHECKED_END = 0xFFE0 - 0xC000


def build() -> bytes:
    img = bytearray(owfc.assemble(SRC.read_text(), base_addr=0xC000, base_dir=SRC.parent))
    assert len(img) == 0x4000, len(img)
    s = owp.fletcher16(img, 0, CHECKED_END)
    img[SUM_AT] = s & 0xFF
    img[SUM_AT + 1] = s >> 8
    return bytes(img)


def used(img: bytes) -> tuple[int, int]:
    """(bytes of code and data from $C000 up to the last non-zero byte before the fixed tables, fixed tables)."""
    code_end = 0xFF00 - 0xC000
    last = max(i for i in range(code_end) if img[i])
    return last + 1, 0x4000 - code_end


def main():
    img = build()
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(img)
    body, fixed = used(img)
    print(f"wrote {OUT.relative_to(ROOT)}: code, text and font {body:,} bytes from $C000, fixed tables at $FF00 "
          f"({fixed} bytes); {0x4000 - body - fixed:,} of 16,384 bytes free; checksum "
          f"${img[SUM_AT + 1]:02X}{img[SUM_AT]:02X}")


if __name__ == "__main__":
    main()
