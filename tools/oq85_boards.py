#!/usr/bin/env python3
"""Test boards for the Platform Contract mapper (W6): one description feeds both the emulator (emu/oq85_board.py)
and the RTL testbench (sim/tb_trace.sv +board).

  station   board ROM 128 KB, side slot: a 64 KB formatted memory card, top slot: a 64 KB game cart with one bank of
            save RAM (kind 3), 32 KB device RAM, the clock set to Sunday 2026-12-06 09:30:00
  pocket    the same without the top slot

Board ROM pages 0 and 1 hold whatever the program image puts in $8100-$9FFF and $A000-$BFFF, so at reset (slot A =
page 0, slot B = page 1) the window shows exactly what the flat test cart showed.  Other pages: a fixed pattern, or
code from a parity ROM's `pages=N:file` header (a file assembled at $8000: bytes $8000-$80FF are the page tag)."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "emu", ROOT / "tools", ROOT / "asm"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import oq85_board as B  # noqa: E402
import owp  # noqa: E402

PAGE = 0x2000


def pattern(seed: int, n: int) -> bytearray:
    """Deterministic filler: no two pages alike, no long runs."""
    out = bytearray(n)
    x = (seed * 0x9E3779B1 + 0x7F4A7C15) & 0xFFFFFFFF
    for i in range(n):
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        out[i] = x & 0xFF
    return out


def rtc_regs(sec=0, minute=30, hour=9, dow=1, date=6, month=12, year=26) -> bytes:
    r = bytearray(64)
    r[0], r[2], r[4], r[6], r[7], r[8], r[9] = sec, minute, hour, dow, date, month, year
    r[0x0A] = 0x26              # crystal divider bits as a real chip would hold them (stored only)
    r[0x0B] = 0x06              # binary, 24-hour
    for i in range(14, 64):
        r[i] = (i * 29) & 0xFF
    return bytes(r)


def rtc_with_settings(flags: int = 0x01, good: bool = True, **time) -> bytes:
    """The clock chip's 64 registers with valid device settings in battery RAM $0E-$2D (layout in
    owl/sysrom/sysram.inc): 'O', version 0, flags ([0] setup done [1] logo off [2] chime off [3] 12-hour clock),
    volume 5, accent $3D, the Fletcher-16.  good=False spoils the checksum."""
    r = bytearray(rtc_regs(**time))
    s = bytearray(32)
    s[0], s[1], s[2], s[3], s[5] = ord("O"), 0, flags, 5, 0x3D
    c = owp.fletcher16(s, 0, 30)
    s[30], s[31] = c & 0xFF, c >> 8
    if not good:
        s[7] ^= 1
    r[0x0E:0x2E] = s
    return bytes(r)


# Board facts the models don't simulate yet (decision 75, Mason 2026-12-12): data for the bible and the board files.
REV_A = dict(fpga_pins_used=187, fpga_pins=197, buttons=13, button_chip="RP2040",
             logic_analyzer_header=False,   # dropped: debug through an M.2 breakout card
             m2_slot="2242 E-key, for OQ-GPU 85 (decision 73)")
POCKET85_POWER = dict(cells="2 x AA NiMH", regulator="TPS63802 buck-boost", switch="push-button on/off",
                      low_battery_warning=True)


@dataclass
class BoardSpec:
    brom: bytearray
    side: bytearray | None
    side_ram: int
    top: bytearray | None
    top_ram: int
    has_top: bool
    dram_size: int
    rtc: bytes
    pins: int
    seq: list = field(default_factory=list)          # [(cycle, "P", pins) | (cycle, "T", 0)], cycles rising

    def make(self) -> B.Board:
        """A fresh emulator board (copies of every image)."""
        side = B.Card(self.side, self.side_ram, wp=bool(self.pins & 2), present=bool(self.pins & 1)) if self.side else None
        top = B.Card(self.top, self.top_ram, wp=bool(self.pins & 8), present=bool(self.pins & 4)) if self.top else None
        return B.Board(self.brom, side, top, self.has_top, self.dram_size, B.Rtc(self.rtc), batt_low=bool(self.pins & 16))

    def plusargs(self, workdir: Path, stem: str) -> list[str]:
        def hexf(name, data):
            p = workdir / f"{stem}.{name}.hex"
            p.write_text("".join(f"{b:02X}\n" for b in data))
            return str(p)
        args = ["+board", f"+has_top={int(self.has_top)}", f"+pins={self.pins:02X}",
                f"+brom={hexf('brom', self.brom)}", f"+brom_size={len(self.brom)}",
                f"+dram_size={self.dram_size}", f"+rtc={hexf('rtc', self.rtc)}"]
        if self.side:
            args += [f"+side={hexf('side', self.side)}", f"+side_size={len(self.side)}", f"+side_ram={self.side_ram}"]
        if self.top and self.has_top:
            args += [f"+top={hexf('top', self.top)}", f"+top_size={len(self.top)}", f"+top_ram={self.top_ram}"]
        if self.seq:
            p = workdir / f"{stem}.boardseq.txt"
            p.write_text("".join(f"{c} {k} {v:02X}\n" for c, k, v in self.seq))
            args.append(f"+boardseq={p}")
        return args


def top_cart() -> tuple[bytearray, int]:
    """A 64 KB game cart: an .owp of 3 ROM banks (page 0: asm/parity/pages/topcart_prog.owfc, entry $8100; the other
    pages a pattern) plus 1 bank of save RAM after them (kind 3)."""
    import owfc
    src = ROOT / "asm" / "parity" / "pages" / "topcart_prog.owfc"
    code = bytes(owfc.assemble(src.read_text(), base_addr=0x8000, base_dir=src.parent))
    pages = {n: bytes(pattern(0x700 + n, PAGE)) for n in range(6)}
    pages[0] = code + bytes(pattern(0x700, PAGE)[len(code):])
    img = owp.build_owp(pages, name="TOP TEST CART", entry=0x8100, save_banks=1, serial=0x0A0B0C0D)
    ram = len(img)
    img += pattern(0x7FF, 0x4000)
    return img, ram


def build(kind: str, image: bytes, base: int, pages: dict[int, bytes] | None = None,
          pins: int | None = None, seq: list | None = None) -> BoardSpec:
    brom = bytearray()
    for n in range(16):
        brom += pattern(0x100 + n, PAGE)
    pg01 = bytearray(b"\xFF" * (2 * PAGE))
    for i, b in enumerate(image):
        a = base + i
        if 0x8100 <= a < 0xC000:
            pg01[a - 0x8000] = b
    brom[0:2 * PAGE] = pg01
    for n, data in (pages or {}).items():
        brom[n * PAGE:n * PAGE + len(data)] = data
    side = owp.memory_card(4, "MASON CARD", 0x12345678,
                           boxes=[(1, 2, "PROFILE", 1, 0x02, 1), (3, 1, "GAMES", 1, 0x02, 2)],
                           fill=lambda i: (i * 7 + (i >> 8) * 3) & 0xFF)
    top, top_ram = top_cart()
    # Station 85 and Pocket 85 have the same two slots (decision 67, Mason: "the pocket should get a main cart slot and
    # probably a mini side one"): the top slot is the main cart slot, the side slot takes the mini memory card.
    # has_top=False stays for the old one-slot Pocket's tests only (kind "pocket1").
    has_top = kind != "pocket1"
    if pins is None:
        pins = 0x05 if has_top else 0x01
    return BoardSpec(brom=brom, side=side, side_ram=0, top=top, top_ram=top_ram, has_top=has_top,
                     dram_size=0x8000, rtc=rtc_regs(), pins=pins, seq=sorted(seq or []))
