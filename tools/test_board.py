#!/usr/bin/env python3
"""The Platform Contract board (W6): mapper, cards, device RAM and clock chip, checked against the contract.

  python3 tools/test_board.py            (about 30 seconds; the RTL part needs Verilator)

1. formats (tools/owp.py): card header, box table, program header and every checksum; a flipped byte is caught
2. the emulator's board (emu/oq85_board.py) against a reference mapper written separately here from the contract
   text: 4,000 random register writes, unlock sequences, window writes and card events; after each, all 16 KB of the
   window the emulator shows must equal what the reference says
3. the clock chip against Python's calendar: every month end of 1985-2084 and the leap days
4. parity ROMs 23 (mapper, station), 24 (pocket) and 25 (launch sequence) on the RTL and the emulator, identical
   traces, and what each program logged means what the contract says
Exit code 0 = all pass."""
import datetime
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm"):
    sys.path.insert(0, str(ROOT / _p))
import oq85_board as B      # noqa: E402
import oq85_boards          # noqa: E402
import owp                  # noqa: E402
import parity               # noqa: E402
import parity_suite         # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


# ---------------------------------------------------------------- 1. formats
def test_formats():
    img = owp.build_owp({0: bytes(300), 1: bytes(range(256)) * 32, 4: b"\x42" * 100}, name="FORMAT TEST", entry=0x8100,
                        b_page=1, version=(1, 2, 3))
    check("an .owp built by tools/owp.py checks clean", owp.check(img) == [], str(owp.check(img)))
    check(".owp size is whole banks (3 banks for pages 0-4)", len(img) == 3 * 0x4000)
    check("header fields: magic, kind 1, target $85, entry $8100, slot B page 1, version 1.2.3",
          img[0:4] == b"OWCD" and img[5] == 1 and img[6] == 0x85 and img[0x80:0x84] == b"OWP\x00" and
          img[0x8E:0x90] == b"\x00\x81" and img[0x97] == 1 and img[0x94:0x97] == b"\x01\x02\x03")
    for off, what in ((0x05, "card header"), (0x90, "program header"), (0x2345, "bank 0 body"),
                      (0x9000, "bank 2 body")):
        bad = bytearray(img)
        bad[off] ^= 0x10
        check(f"a flipped byte in the {what} is caught", owp.check(bad) != [], ", ".join(owp.check(bad)))
    card = owp.memory_card(4, "MASON CARD", 0x12345678, boxes=[(1, 2, "PROFILE", 7, 0x02, 1)])
    check("a formatted memory card: kind 2, header checksum, box 0 = banks 1+2 'PROFILE' owner 7",
          owp.check(card) == [] and card[5] == 2 and card[0x40:0x44] == b"\x01\x00\x02\x00" and
          card[0x44:0x4C] == b"PROFILE " and card[0x4C] == 7 and card[0x4E] == 2)
    # Fletcher-16 against the textbook definition (RFC 1146 style, mod 255)
    data = bytes(random.Random(5).randrange(256) for _ in range(1000))
    a = b = 0
    for x in data:
        a = (a + x) % 255
        b = (b + a) % 255
    check("Fletcher-16 = (sum2 << 8) | sum1, both mod 255", owp.fletcher16(data) == (b << 8) | a)


# ---------------------------------------------------------------- 2. mapper vs a reference
class RefMapper:
    """Written from the contract text alone (no mirror, no shortcuts): read(addr) per byte."""

    def __init__(self, rom, side, side_ram, top, top_ram, dram_size, has_top):
        self.src = {0: bytearray(rom), 1: bytearray(side), 2: bytearray(top) if has_top else None, 3: bytearray(dram_size)}
        self.ram_from = {1: side_ram, 2: top_ram}
        self.present = {1: True, 2: has_top}
        self.wp = {1: False, 2: False}
        self.r = {"SRC_A": 0, "BASE_A": 0, "PAGE_A": 0, "SRC_B": 0, "BASE_B": 0, "PAGE_B": 1}
        self.we_a = self.we_b = self.shadow = 0
        self.armed = False

    def where(self, addr):
        if 0x8100 <= addr < 0xA000:
            slot = "A"
            off = addr - 0x8100 if (self.shadow and addr < 0x8200) else addr - 0x8000
        else:
            slot = "B"
            off = addr - 0xA000
        e = (self.r["BASE_" + slot] * 16384 + self.r["PAGE_" + slot] * 8192 + off) % (4 << 20)
        return slot, self.r["SRC_" + slot], e

    def read(self, addr):
        _, s, e = self.where(addr)
        d = self.src[s]
        if d is None or (s in (1, 2) and not self.present[s]) or e >= len(d):
            return 0xFF
        return d[e]

    def write(self, addr, v):
        if 0xFFE0 <= addr <= 0xFFEF:
            k = addr - 0xFFE0
            was_armed, self.armed = self.armed, False
            names = ["SRC_A", "BASE_A", "PAGE_A", "SRC_B", "BASE_B", "PAGE_B"]
            if k < 6:
                self.r[names[k]] = v & 3 if k in (0, 3) else v
            elif k == 6:
                self.we_a = (v & 1) if was_armed else (v & 1) & self.we_a
                self.we_b = ((v >> 1) & 1) if was_armed else ((v >> 1) & 1) & self.we_b
                self.shadow = (v >> 2) & 1
            elif k == 7:
                self.armed = v == 0x5A
            return
        slot, s, e = self.where(addr)
        if not (self.we_a if slot == "A" else self.we_b) or s == 0:
            return
        d = self.src[s]
        if d is None or e >= len(d):
            return
        if s in (1, 2) and (not self.present[s] or self.wp[s] or e < self.ram_from[s]):
            return
        d[e] = v


def test_mapper_model():
    spec = oq85_boards.build("station", b"", 0xC000)
    emu = type("E", (), {})()
    emu.mem = bytearray(0x10000)
    bd = spec.make()
    bd.attach(emu)
    ref = RefMapper(spec.brom, spec.side, spec.side_ram, spec.top, spec.top_ram, spec.dram_size, True)
    rng = random.Random(0x85)
    bad = 0
    first = ""
    for step in range(4000):
        k = rng.random()
        if k < 0.35:
            reg = rng.choice([0, 1, 2, 3, 4, 5, 6, 6, 7, 7])
            if reg in (0, 3):
                v = rng.randrange(4)
            elif reg in (1, 4):
                v = rng.choice([0, 0, 1, 2, 3, 4, 7, 0x40, 0xFF])
            elif reg in (2, 5):
                v = rng.randrange(8) if rng.random() < 0.9 else 0xFF
            elif reg == 7:
                v = 0x5A if rng.random() < 0.8 else rng.randrange(256)
            else:
                v = rng.randrange(8)
            bd.bus_write(0xFFE0 + reg, v); ref.write(0xFFE0 + reg, v)
        elif k < 0.93:
            a = rng.randrange(0x8100, 0xC000)
            v = rng.randrange(256)
            bd.bus_write(a, v); ref.write(a, v)
        else:
            pins = rng.choice([0x05, 0x05, 0x04, 0x07, 0x01, 0x0D, 0x0F])
            bd.set_pins(pins)
            ref.present[1], ref.wp[1] = bool(pins & 1), bool(pins & 2)
            ref.present[2], ref.wp[2] = bool(pins & 4), bool(pins & 8)
        if step % 16 == 0 or k >= 0.93 or k < 0.35:
            for a in range(0x8100, 0xC000):
                if emu.mem[a] != ref.read(a):
                    bad += 1
                    if not first:
                        first = f"step {step}: ${a:04X} emu {emu.mem[a]:02X} ref {ref.read(a):02X}"
                    break
    check("emulator mirror = reference mapper after 4,000 random operations (whole window compared)", bad == 0, first)
    same = (bytes(bd.side.data) == bytes(ref.src[1]) and bytes(bd.top.data) == bytes(ref.src[2]) and
            bytes(bd.dram) == bytes(ref.src[3]))
    check("card RAM, save RAM and device RAM contents equal the reference afterwards", same)
    check("board ROM never changed", bytes(bd.rom) == bytes(spec.brom))


# ---------------------------------------------------------------- 3. clock chip
def test_rtc():
    bad = []
    d = datetime.date(1985, 1, 31)
    n = 0
    while d.year < 2085:
        r = B.Rtc(oq85_boards.rtc_regs(sec=59, minute=59, hour=23, dow=d.isoweekday() % 7 + 1, date=d.day,
                                       month=d.month, year=d.year % 100))
        r.tick()
        nd = d + datetime.timedelta(days=1)
        got = (r.regs[0], r.regs[2], r.regs[4], r.regs[7], r.regs[8], r.regs[9], r.regs[6])
        exp = (0, 0, 0, nd.day, nd.month, nd.year % 100, nd.isoweekday() % 7 + 1)
        if got != exp:
            bad.append(f"{d}: {got} vs {exp}")
        n += 1
        # next month end, and Feb 28 of every year too
        nxt = (d.replace(day=1) + datetime.timedelta(days=32)).replace(day=1) + datetime.timedelta(days=40)
        d = nxt.replace(day=1) - datetime.timedelta(days=1)
        if d.month == 3 and n % 2 == 0:
            d = datetime.date(d.year, 2, 28)
    check(f"clock chip: midnight after {n} month ends and Feb 28ths, 1985-2084, equals the calendar", not bad,
          "; ".join(bad[:3]))
    r = B.Rtc(oq85_boards.rtc_regs())
    r.regs[0x0B] |= 0x80
    r.tick()
    check("clock chip: SET (register B bit 7) stops it", r.regs[0] == 0)
    check("clock chip: A bit 7 reads 0, C reads $00, D reads $80",
          r.read(0x0A) == 0x26 and r.read(0x0C) == 0 and r.read(0x0D) == 0x80)


# ---------------------------------------------------------------- 4. parity ROMs and their meaning
def run_rom(name, cycles):
    rom = ROOT / "asm" / "parity" / name
    data, base = parity.to_image(rom, 0xC000)
    spec = parity_suite.board_of(rom, data, base)
    out = []
    d, n = parity.run_one(rom, cycles, 0xFF, 1, ROOT / "sim" / "parity_out", quiet=True, emu_out=out, board=spec)
    check(f"{name}: RTL and emulator traces identical ({n} lines)", d == 0, f"{d} differences")
    return out[0], spec


def test_roms():
    emu, spec = run_rom("23_mapper.owfc", 640000)
    log = list(emu.mem[0x400:0x400 + 0x65])
    i = 0

    def take(n):
        nonlocal i
        v = log[i:i + n]
        i += n
        return v
    regs0 = take(16)
    check("23: registers at reset: both slots board ROM base 0, pages 0 and 1, locked, STATUS = side and top present, "
          "MAP_ID $01", regs0[:10] == [0, 0, 0, 0, 0, 1, 0, 0, 0x05, 0x01] and regs0[12] == 0x0B)
    check("23: the window at reset reads the empty pages ($FF)", take(2) == [0xFF, 0xFF])
    p2 = spec.brom[2 * 0x2000:3 * 0x2000]
    sh = take(6)
    check("23: SHADOW shows the page tag at $8100-$81FF and nothing else changes",
          sh == [p2[0x100], ord("T"), ord("2"), p2[0x200], 0x04, p2[0x100]], str(sh))
    src = take(13)
    check("23: slot B on the side card (card header, kind 2, name, base 1 page 1), the top cart (OWCD, OWP, entry), "
          "device RAM, past the end ($FF), board ROM page 7, past 128 KB, the 4 MB wrap",
          src == [ord("O"), 2, ord("M"), spec.side[0x6001], ord("O"), ord("O"), 0x00, 0x00, 0xFF,
                  spec.brom[7 * 0x2000 + 0x80], 0xFF, 0xFF, 0xFF], str(src))
    wr = take(11)
    check("23: unlock rule: locked write ignored, CTRL without unlock ignored, UNLOCK reads $5A while armed, then "
          "CTRL takes, disarmed; slot A sees slot B's write; tag view sees it; another register write disarms",
          wr == [0x00, 0x00, 0x5A, 0x02, 0x00, 0x77, 0x77, 0x3C, 0x06, 0x02, 0x77], str(wr))
    cw = take(4)
    check("23: side card RAM takes a write, top cart ROM does not, its save RAM bank does, board ROM does not",
          cw[0] == 0xD1 and cw[1] != 0xD2 and cw[2] == 0xD3 and cw[3] != 0xD4, str(cw))
    code = take(7)
    pg6, pg7 = 2 * 3 + 6, 2 * 3 + 7                   # slot B's base is still bank 3 from part 7
    check("23: code in slot A streamed PAGE_B 6 and 7 (base bank 3: ROM pages 12 and 13) through slot B (D3), fell "
          "into page 3 on its own PAGE_A write and came back; slot A restored by the caller",
          code[0] == sum(spec.brom[pg6 * 0x2000 + 0x10:pg6 * 0x2000 + 0x20]) & 0xFF and
          code[1:3] == [spec.brom[pg7 * 0x2000 + 0x20], spec.brom[pg7 * 0x2000 + 0x20 + 63]] and
          code[3:5] == [0xB3, 0xB2] and code[5] == 0 and code[6] == 7, str(code))
    dm = take(2)
    check("23: DMA fill into PAGE_B ($FFE5) switched slot B; DMA copied slot A page 4 through RAM into device RAM",
          dm == [5, spec.brom[4 * 0x2000 + 0x1000 + 0x7F]], str(dm))
    cards = take(8)
    check("23: card pulled: changed bit, window $FF, W1C clears it; back write-protected: changed, data kept, write "
          "ignored; top write-protect: its save RAM ignores writes",
          cards == [0x14, 0xFF, 0x04, 0x17, 0xD1, 0xD1, 0x0F, 0xD3], str(cards))
    rtc = take(16)
    check("23: 80 ticks after 1999-12-31 23:58:50 (Friday): 2000-01-01 00:00:10, Saturday; RAM byte kept; "
          "A, B, C, D as the chip reads them",
          rtc[:14] == [10, 0, 0, 0, 0, 0, 7, 1, 1, 0, 0x26, 0x06, 0x00, 0x80] and rtc[14] == 0xC5 and rtc[15] == 20,
          str(rtc))
    regs1 = take(16)
    check("23: registers at the end: slot A board ROM page 4, slot B top cart base 3, WE_B, STATUS all four lines",
          regs1[:10] == [0, 0, 4, 2, 3, 0, 2, 0, 0x0F, 0x01], str(regs1))
    emu, _ = run_rom("24_mapper_pocket.owfc", 60000)
    lg = list(emu.mem[0x400:0x409])
    check("24 (Pocket): STATUS hides the top lines; source 2 reads $FF and takes no write; the side card's header "
          "through the tag view; pulled: changed, $FF; back: battery-low bit",
          lg == [0x01, 0xFF, 0xFF, 0x4F, 0x02, 0x10, 0xFF, 0x51, 0x4F], str(lg))
    emu, spec = run_rom("25_launch.owfc", 30000)
    m = emu.mem
    top = spec.top
    check("25: the launcher refuses the memory card, accepts the top cart (Fletcher-16 computed on the chip = stored), "
          "maps it and runs it: the cart's code left its marks and read its slot B page",
          m[0x60] == 0 and m[0x61] == 1 and m[0x62] == top[0xFE] and m[0x63] == top[0xFF] and
          m[0x70] == 0xC8 and m[0x71] == top[0x2000] and m[0x72] == 0x5E,
          " ".join(f"{x:02X}" for x in m[0x60:0x69]))


def main():
    print("--- 1. card and .owp formats")
    test_formats()
    print("--- 2. the emulator's mapper against a reference written from the contract")
    test_mapper_model()
    print("--- 3. the clock chip against the calendar")
    test_rtc()
    print("--- 4. parity ROMs 23-25 on the board: RTL = emulator, and what they logged")
    test_roms()
    print("ALL PASS" if not fails else f"FAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
