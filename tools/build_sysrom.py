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
EXT = ROOT / "owl" / "sysrom" / "sysext.owsc"      # routines in OWSC (v0.3: the card routines, jump table 7-10)
EXT_AT = 0xE000
EXT_ZP = (0x0C, 0x2F)                                # the OS part of page 0 (the boot code uses $00-$0B)
EXT_PARAMS = (0xF0, 0xFF)
OUT = ROOT / "build" / "sysrom.bin"
SUM_AT = 0xFFF0 - 0xC000
CHECKED_END = 0xFFE0 - 0xC000


def source() -> str:
    """The whole system ROM as OWFC: sysrom.owfc, then sysext.owsc compiled as a library at $E000."""
    sys.path.insert(0, str(ROOT / "lang"))
    import owsc
    ext, _ = owsc.compile_program_ex(EXT.read_text(), base_addr=EXT_AT, path=EXT, program="library", zp=EXT_ZP,
                                     params=EXT_PARAMS)
    return SRC.read_text() + "\n; ==== owl/sysrom/sysext.owsc, compiled by tools/build_sysrom.py ====\n" + ext


def labels() -> dict:
    out: dict = {}
    owfc.assemble(source(), base_addr=0xC000, base_dir=SRC.parent, labels_out=out)
    return out


def build() -> bytes:
    img = bytearray(owfc.assemble(source(), base_addr=0xC000, base_dir=SRC.parent))
    assert len(img) == 0x4000, len(img)
    s = owp.fletcher16(img, 0, CHECKED_END)
    img[SUM_AT] = s & 0xFF
    img[SUM_AT + 1] = s >> 8
    return bytes(img)


def used(img: bytes) -> tuple[int, int]:
    """(bytes of code and data in use below the fixed tables: the hand-written part from $C000 plus the OWSC part from
    $E000, fixed tables)."""
    code_end = 0xFF00 - 0xC000
    ext = EXT_AT - 0xC000
    last = max(i for i in range(ext) if img[i])
    last2 = max([i for i in range(ext, code_end) if img[i]] or [ext - 1])
    return last + 1 + (last2 + 1 - ext), 0x4000 - code_end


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
