#!/usr/bin/env python3
"""Card and .owp formats of the Platform Contract v0 (W6): card header, box table, program header, checksums.

  python3 tools/owp.py check <file.owp|card.img>     print the headers and check every checksum
  python3 tools/owp.py demo <out.owp>                write a small .owp (used by the tests)

Layouts (contract sections "Card header", "Memory cards: the box table", ".owp program format"):

  card header, bytes $00-$3F of the card (page 0's tag, so it costs no window space)
    $00 magic "OWCD"  $04 header version 0  $05 kind (1 ROM program, 2 battery-RAM memory card, 3 ROM + save RAM)
    $06 target chip $85  $07 lowest contract version  $08 size in 16 KB banks (2 bytes)  $0A save RAM banks
    $0B flags ([0] box table, [1] formatted by OWL)  $0C serial (4)  $10 name (16, space padded)  $20 reserved (30)
    $3E Fletcher-16 over $00-$3D
  box table (memory cards), $40-$BF: 8 entries of 16 bytes
    +0 start bank (2)  +2 length in banks (2)  +4 name (8)  +C owner ID (2)  +E flags ([0] WP [1] in use)  +F type
  program header (game carts and .owp files), $80-$FF
    $80 magic "OWP" + format version 0  $84 type  $85 target chip  $86 lowest contract version  $87 lowest resolution
    $88 size in banks (2)  $8A save blocks  $8B flags ([7] better with OQ-GPU 85, decision 73)  $8C needed SYS_CAPS bits (2)  $8E entry address (2)
    $90 author ID (2)  $92 program number (2)  $94 version (3)  $97 slot B page at start  $98 name (16)
    $A8 author name (16)  $B8 icon (page, offset 2)  $BB reserved (61)  $F8 bank checksum table (page, offset 2,
    1 reserved)  $FC body checksum (2)  $FE header checksum over $80-$FD (2)

Multi-byte fields are little-endian.  Picks the contract left open (decision 36, reopenable):
  * Fletcher-16 is (sum2 << 8) | sum1 with both sums mod 255, starting at 0, stored little-endian (sum1 first).
  * The body checksum covers every byte of the image from $0100 to the end (the tag, which holds the headers, is
    left out, so the header checksums can be written last).  The bank table holds one Fletcher-16 per 16 KB bank over
    the same bytes (bank 0 from $0100).
  * A kind 3 card's save RAM banks follow its ROM banks.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

BANK = 0x4000
PAGE = 0x2000
TARGET = 0x85


def fletcher16(data, start: int = 0, end: int | None = None) -> int:
    s1 = s2 = 0
    for b in data[start:end]:
        s1 = (s1 + b) % 255
        s2 = (s2 + s1) % 255
    return (s2 << 8) | s1


def _txt(s: str, n: int) -> bytes:
    return s.encode("ascii")[:n].ljust(n, b" ")


def card_header(kind: int, banks: int, name: str, serial: int = 0, save_banks: int = 0, flags: int = 0,
                contract: int = 0) -> bytes:
    h = bytearray(64)
    h[0:4] = b"OWCD"
    h[4] = 0
    h[5] = kind
    h[6] = TARGET
    h[7] = contract
    struct.pack_into("<H", h, 8, banks)
    h[0x0A] = save_banks
    h[0x0B] = flags
    struct.pack_into("<I", h, 0x0C, serial)
    h[0x10:0x20] = _txt(name, 16)
    struct.pack_into("<H", h, 0x3E, fletcher16(h, 0, 0x3E))
    return bytes(h)


def box_entry(start: int, length: int, name: str, owner: int, flags: int, btype: int) -> bytes:
    e = bytearray(16)
    struct.pack_into("<HH", e, 0, start, length)
    e[4:12] = _txt(name, 8)
    struct.pack_into("<H", e, 0x0C, owner)
    e[0x0E] = flags
    e[0x0F] = btype
    return bytes(e)


def memory_card(banks: int, name: str, serial: int, boxes: list[tuple] | None = None, fill=None) -> bytearray:
    """A formatted battery-RAM memory card (kind 2): header, box table, the rest from fill(offset) or $00."""
    img = bytearray(fill(i) if fill else 0 for i in range(banks * BANK))
    img[0:64] = card_header(2, banks, name, serial, flags=0x03)
    img[0x40:0xC0] = bytes(128)
    for i, b in enumerate(boxes or [(1, banks - 1, "MAIN", 1, 0x02, 1)]):
        img[0x40 + 16 * i:0x50 + 16 * i] = box_entry(*b)
    img[0xC0:0x100] = bytes(64)
    return img


FLAG_GPU85 = 0x80          # program header $8B bit 7: better with OQ-GPU 85 (decision 73)


def program_header(*, ptype: int, banks: int, entry: int, name: str, author: str = "OSTIE WORKS", author_id: int = 1,
                   number: int = 1, version=(0, 1, 0), save_blocks: int = 0, flags: int = 0x01, caps: int = 0,
                   b_page: int = 1, icon=(0, 0), bank_table=(0, 0), contract: int = 0, res: int = 1,
                   gpu85: bool = False) -> bytearray:
    """gpu85: the game is better with an OQ-GPU 85 card in (header $8B bit 7, decision 73); it must still run without."""
    h = bytearray(128)
    h[0:4] = b"OWP\x00"
    h[4] = ptype
    h[5] = TARGET
    h[6] = contract
    h[7] = res
    struct.pack_into("<H", h, 8, banks)
    h[0x0A] = save_blocks
    h[0x0B] = flags | (FLAG_GPU85 if gpu85 else 0)
    struct.pack_into("<HHHH", h, 0x0C, caps, entry, author_id, number)
    h[0x14:0x17] = bytes(version)
    h[0x17] = b_page
    h[0x18:0x28] = _txt(name, 16)
    h[0x28:0x38] = _txt(author, 16)
    h[0x38] = icon[0]
    struct.pack_into("<H", h, 0x39, icon[1])
    h[0x78] = bank_table[0]
    struct.pack_into("<H", h, 0x79, bank_table[1])
    return h


def build_owp(pages: dict[int, bytes], *, name: str, entry: int, ptype: int = 1, save_banks: int = 0, serial: int = 0,
              table_page: int | None = None, **hdr) -> bytearray:
    """An .owp image (= the cart image): pages {n: up to 8 KB}, page 0's first 256 bytes are the tag and are
    overwritten by the headers.  Writes the bank checksum table at the end of the last page, the body checksum, and
    both header checksums."""
    npages = max(pages) + 1
    banks = (npages + 1) // 2
    img = bytearray(b"\xFF" * (banks * BANK))
    for n, data in pages.items():
        img[n * PAGE:n * PAGE + len(data)] = data
    tbl_off = banks * BANK - 2 * banks                    # the table sits in the last bytes of the image
    tp, to = tbl_off // PAGE, tbl_off % PAGE
    kind = 3 if save_banks else 1
    img[0:0x100] = bytes(0x100)
    img[0:64] = card_header(kind, banks, name, serial, save_banks=save_banks)
    ph = program_header(ptype=ptype, banks=banks, entry=entry, name=name, bank_table=(tp, to), **hdr)
    img[0x80:0x100] = ph
    for b in range(banks):
        lo = max(b * BANK, 0x100)
        hi = (b + 1) * BANK if b < banks - 1 else tbl_off
        struct.pack_into("<H", img, tbl_off + 2 * b, fletcher16(img, lo, hi))
    struct.pack_into("<H", img, 0xFC, fletcher16(img, 0x100, None))
    struct.pack_into("<H", img, 0xFE, fletcher16(img, 0x80, 0xFE))
    return img


def check(img: bytes) -> list[str]:
    """Returns a list of problems (empty = good) after checking magic, versions and every checksum."""
    bad = []
    if img[0:4] != b"OWCD": bad.append("card magic")
    if img[6] != TARGET: bad.append("card target chip")
    if struct.unpack_from("<H", img, 0x3E)[0] != fletcher16(img, 0, 0x3E): bad.append("card header checksum")
    banks = struct.unpack_from("<H", img, 8)[0]
    if banks * BANK != len(img) and img[5] != 3: bad.append(f"size {banks} banks vs {len(img)} bytes")
    if img[5] in (1, 3):
        if img[0x80:0x84] != b"OWP\x00": bad.append("program magic")
        if struct.unpack_from("<H", img, 0xFE)[0] != fletcher16(img, 0x80, 0xFE): bad.append("program header checksum")
        if struct.unpack_from("<H", img, 0xFC)[0] != fletcher16(img, 0x100, banks * BANK): bad.append("body checksum")
        tp, to = img[0xF8], struct.unpack_from("<H", img, 0xF9)[0]
        tbl = tp * PAGE + to
        for b in range(banks):
            lo = max(b * BANK, 0x100)
            hi = (b + 1) * BANK if b < banks - 1 else tbl
            if struct.unpack_from("<H", img, tbl + 2 * b)[0] != fletcher16(img, lo, hi): bad.append(f"bank {b} checksum")
    return bad


def describe(img: bytes) -> str:
    kinds = {1: "ROM program card", 2: "memory card", 3: "ROM program with save RAM"}
    out = [f"card: kind {img[5]} ({kinds.get(img[5], '?')}), {struct.unpack_from('<H', img, 8)[0]} banks, "
           f"name {img[0x10:0x20].decode('ascii', 'replace').rstrip()!r}, serial {struct.unpack_from('<I', img, 12)[0]:08X}"]
    if img[5] == 2:
        for i in range(8):
            e = img[0x40 + 16 * i:0x50 + 16 * i]
            if e[0x0E] & 2:
                out.append(f"  box {i}: banks {struct.unpack_from('<H', e, 0)[0]}+{struct.unpack_from('<H', e, 2)[0]} "
                           f"{e[4:12].decode('ascii', 'replace').rstrip()!r} owner {struct.unpack_from('<H', e, 12)[0]} type {e[15]}")
    else:
        out.append(f"program: type {img[0x84]}, {img[0x98:0xA8].decode('ascii', 'replace').rstrip()!r} by "
                   f"{img[0xA8:0xB8].decode('ascii', 'replace').rstrip()!r}, entry ${struct.unpack_from('<H', img, 0x8E)[0]:04X}, "
                   f"slot B page {img[0x97]}, version {img[0x94]}.{img[0x95]}.{img[0x96]}")
    return "\n".join(out)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "check":
        img = Path(sys.argv[2]).read_bytes()
        print(describe(img))
        bad = check(img)
        print("checksums and headers good" if not bad else "PROBLEMS: " + ", ".join(bad))
        sys.exit(1 if bad else 0)
    if len(sys.argv) == 3 and sys.argv[1] == "demo":
        img = build_owp({0: bytes(range(256)) * 32, 1: b"\x11" * PAGE}, name="DEMO", entry=0x8100)
        Path(sys.argv[2]).write_bytes(img)
        print(describe(img))
        return
    print(__doc__)
    sys.exit(2)


if __name__ == "__main__":
    main()
