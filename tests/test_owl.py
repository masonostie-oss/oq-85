#!/usr/bin/env python3
"""OWL 85 v1 (owl/owl.owsc, owl/ov/<page>.owsc, tools/build_owl.py) and the system ROM 0.3 card routines: gate C of
the master plan, "OWL 85 v1 on the emulator and the RTL".

  python3 tools/test_owl.py           (about 12 minutes on the Python emulator; the RTL part needs Verilator)
  python3 tools/test_owl.py --quick   the emulator part only
  (when emu/oq85_fast.py and its built core are there, the emulator part uses it and takes about a minute)

1. the images: board ROM layout (OWL banks 0-7, no games), the .owp headers and checksums, the core fits slot A,
   every page starts with ov_main at $A000 and fits its 8 KB, arrays in OS RAM
2. the system ROM's card routines (jump table 7-10): save_place / load_place by key, the oldest record reused,
   diary_log's ring, card_io, the mapper put back, nothing without a profile
3. first-run setup on a new machine: logo and chime, PopPol's hello, the button check, the date and time, the clock
   style, the profile part (name, colour, PopPol), what lands in the clock chip and on the card, then the launcher
4. the boot decision: a blank card (Format), a damaged header (Repair), no card (guest), Start+Select (System), OWL
   held (safe start), A held with a cart, a Pocket with only a game
5. the launcher and its pages with a ready card: the status bar, PopPol, Y puts an icon in the Tray, holding OWL opens
   the Tray, Start there empties it, Select asks PopPol, Settings changes and saves, Cart and Start play the cart and
   its return lands back in the launcher; the place across a power-off (the launcher's cursor, the page that was
   open, B held skips it)
6. the apps: a note typed in Notebook and kept in the Files box, Drives lists and deletes it after a power-off, Time's
   tabs and alarm (rung by the launcher), Utilities' calculator, dice, monitor and System
7. RTL = emulator cycle for cycle: power-on with a ready card (the boot counted on the card, the diary written, the
   launcher's place read), the launcher, A on Cart, the cart starting
Exit code 0 = all pass."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm", "app"):
    sys.path.insert(0, str(ROOT / _p))
import build_owl      # noqa: E402
import build_sysrom   # noqa: E402
OWLB = build_owl.OWL_BANKS
import oq85_boards as OB  # noqa: E402
import oq85_emu       # noqa: E402
import owfc           # noqa: E402
import owp            # noqa: E402
import owcard         # noqa: E402

QUICK = "--quick" in sys.argv
OUT = ROOT / "build" / "owl_test"
fails = 0

try:
    import oq85_fast
    FAST = oq85_fast.available() and "--python" not in sys.argv
except ImportError:
    FAST = False

INFO = build_owl.build(OUT)
SYSROM = (OUT / "sysrom.bin").read_bytes()
BROM = (OUT / "board_rom.bin").read_bytes()

OW = 0x300
D_BACK, D_CART_NOW, D_SYSTEM, D_SETUP, D_SLOT_GAME, D_GUEST, D_CARD_BLANK, D_CARD_BAD, D_PROFILE, D_LAUNCHER = range(1, 11)
S_LOGO, S_NOTICE, S_LAUNCHER, S_STARTING, S_SETUP, S_SYSTEM, S_DRIVES, S_SETTINGS, S_TRAY = range(1, 10)
PG = dict(boot=2, setup=3, profile=4, card=5, system=6, drives=7, settings=8, tray=9, tests=10, ask=11, notebook=12,
          time=13, util=14, noteedit=15, listen=16, arcade=17, dtools=18, dname=19, howto=20,
          notetools=21, link=22)
KEYS = dict(U=1, D=2, L=4, R=8, A=16, B=32, SEL=64, ST=128)
K2 = dict(OWL=1, LB=2, RB=4, X=8, Y=16)
IDLE = 0x03E5                      # the kit's frame jobs (decision 66): frames, ring, rang, navy, tick, chg
LABELS = ["DRIVES", "NOTEBOOK", "UTILITIES", "TIME", "LISTEN", "ARCADE", "CART", "SETTINGS"]
FRAME = 133_333
PROFILE_BANK = 1


# Utilities' keypad (OWL 1.3), 4 x 5; the cursor starts on 0
CALC_PAD = "cn%/789*456-123+0.<="


def calc_path(text: str, start: int = 16) -> str:
    """The key presses that type `text` on the calculator's keypad (the cursor is put back on 0 at the end)."""
    out, at = [], start
    for ch in text + "0":
        to = CALC_PAD.index(ch)
        r0, c0, r1, c1 = at >> 2, at & 3, to >> 2, to & 3
        out += ["U" if r1 < r0 else "D"] * abs(r1 - r0) + ["L" if c1 < c0 else "R"] * abs(c1 - c0)
        out.append("A")
        at = to
    out.pop()            # the last "0" only walks the cursor home
    return " ".join(out)


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


# ---------------------------------------------------------------- boards and cards
def profile_card(name="MASON", flags=0, tray=b"", diary=(), banks=4) -> bytearray:
    """The test board's memory card (4 banks, PROFILE box at bank 1) with an OWL profile already made.  banks=8: a
    128 KB card with only the profile box (one bank), so OWL makes a Files box in banks 2-7.  banks=0: the card
    OQ85.exe made at first (64 KB, the profile box over all three banks)."""
    if banks == 4:
        card = bytearray(OB.build("station", b"", 0xC000).side)
    elif banks == 0:                                 # OQ85.exe's first cards: 64 KB, one profile box over banks 1-3
        card = owp.memory_card(4, "MEMORY CARD", 0x12345678)
    else:
        card = owp.memory_card(banks, "MASON CARD", 0x12345678, boxes=[(1, 1, "PROFILE", 1, 0x02, 1)])
    b = PROFILE_BANK * owp.BANK
    card[b:b + 0x1480] = bytes(0x1480)           # what setup clears: header to the scores, and the save directory
    h = bytearray(32)
    h[0:4] = b"OWLP"
    h[5], h[6], h[7] = flags, 2, 1
    h[8:24] = name.encode().ljust(16, b" ")
    h[0x18:0x1A] = card[0x0C:0x0E]
    h[0x1C] = len(diary) & 0xFF
    struct.pack_into("<H", h, 0x1D, len(diary))
    card[b:b + 32] = h
    card[b + 0x100:b + 0x100 + len(tray)] = tray
    for i, ev in enumerate(diary):
        card[b + 0x800 + 8 * i:b + 0x808 + 8 * i] = bytes(ev)
    return card


def top_drive() -> bytearray:
    """A 64 KB memory card for the top slot used as a drive (decision 64): a Files box over banks 1-3 with one note,
    SHOPPING (10 bytes in block 5)."""
    card = owp.memory_card(4, "TOP DRIVE", 0x0BADCAFE, boxes=[(1, 3, "FILES", 1, 0x02, 3)])
    d = owp.BANK
    card[d:d + 16] = b"SHOPPING".ljust(16, b" ")
    card[d + 16] = 1                                  # a note
    struct.pack_into("<H", card, d + 18, 10)
    card[d + 20] = 5                                  # its first block
    card[d + 21:d + 25] = bytes([12, 9, 9, 30])
    fat = bytearray([0xFE] * 5 + [0xFF] + [0] * 90 + [0xFE] * 160)
    card[d + 0x800:d + 0x900] = fat
    card[d + 5 * 512:d + 5 * 512 + 10] = b"eggs, milk"
    return card


def board(kind="station", setup=0x07, side=None, brom=None, pins=None):
    spec = OB.build(kind, b"", 0xC000)
    spec.brom = bytearray(BROM if brom is None else brom)
    spec.rtc = OB.rtc_regs() if setup is None else OB.rtc_with_settings(setup)
    if side == "cart":
        spec.side, spec.side_ram = OB.top_cart()
    elif side == "blank":
        spec.side = bytearray(4 * owp.BANK)
    elif side == "none":
        spec.pins &= ~1
    elif side is not None:
        spec.side = bytearray(side)
    if pins is not None:
        spec.pins = pins
    return spec


class Box:
    """One power-on, driven a frame at a time (133,333 cycles): presses, waits, the screen as text."""

    def __init__(self, spec, pad=0, pad2=0):
        if FAST:
            e = oq85_fast.FastEmulator()
        else:
            e = oq85_emu.OQ85Emulator()
        e.pad_in, e.pad_in2 = pad, pad2
        e.load_rom(SYSROM, 0xC000)
        if FAST:
            self.bd = e.attach_board(spec.make())
        else:
            self.bd = spec.make()
            self.bd.attach(e)
        self.e, self.m = e, e.mem

    def frames(self, n=1):
        for _ in range(n):
            if FAST:
                self.e.run(max_cycles=FRAME)
            else:
                self.e.run(max_cycles=FRAME, max_instr=None)

    def until(self, cond, most=600) -> bool:
        for _ in range(most):
            if cond(self):
                return True
            self.frames()
        return cond(self)

    def press(self, k, two=False, hold=3, after=12):
        if two:
            self.e.pad_in2 = k
        else:
            self.e.pad_in = k
        self.frames(hold)
        if two:
            self.e.pad_in2 = 0
        else:
            self.e.pad_in = 0
        self.frames(after)

    def keys(self, seq, after=12):
        for k in seq.split():
            if k in K2:
                self.press(K2[k], True, after=after)
            else:
                self.press(KEYS[k], after=after)

    def hold_owl(self, n=30):
        self.e.pad_in2 = 1
        self.frames(n)
        self.e.pad_in2 = 0
        self.frames(15)

    def ow(self, i):
        return self.m[OW + i]

    def text(self, row, col=0, n=50) -> str:
        """The row as text, in capitals (lower-case tiles too); a button key reads [A], [START]."""
        mb = self.m[0x7000:0x7800]
        ab = self.m[0x6800:0x7000]
        n = min(n, 50 - col)
        out = []
        for i in range(row * 64 + col, row * 64 + col + n):
            t, a = mb[i], ab[i]
            if a & 8:
                out.append(chr(0x41 + t) if t < 26 else chr(0x41 + t - 26) if t < 52 else "[" if t == 52
                           else "]" if t == 53 else "#")
            else:
                out.append(chr(t + 0x20) if t < 64 else "#")
        return "".join(out).rstrip()

    def screen(self) -> str:
        return "\n".join(self.text(r) for r in range(25))

    def has(self, s) -> bool:
        return s.upper() in self.screen()

    def page(self):
        return self.ow(27)

    def in_launcher(self, n=3):
        return self.ow(3) == S_LAUNCHER and self.ow(9) >= n

    def sprite(self, n):
        return list(self.m[0x7800 + 4 * n:0x7804 + 4 * n])

    def side(self) -> bytes:
        return bytes(self.bd.side.data) if FAST else bytes(self.bd.side.data)

    def prof(self, off, n=1) -> bytes:
        b = PROFILE_BANK * owp.BANK + off
        return self.side()[b:b + n]

    def rtc(self) -> bytes:
        return bytes(self.bd.rtc.regs)

    def diary(self) -> list[bytes]:
        head = self.prof(0x1C)[0]
        count = struct.unpack("<H", self.prof(0x1D, 2))[0]
        return [self.prof(0x800 + 8 * ((head - 1 - i) & 255), 8) for i in range(count)]


def power_cycle(b: Box, kind="station", pad=0) -> Box:
    spec = board(kind, setup=None, side=b.side())
    spec.rtc = b.rtc()
    return Box(spec, pad=pad)


# ---------------------------------------------------------------- 1. the images
def test_images():
    check(f"board ROM: {build_owl.BANKS * 16} KB, {build_owl.BANKS} banks", len(BROM) == build_owl.BANKS * owp.BANK)
    owl = BROM[:OWLB * owp.BANK]
    check(f"OWL .owp: {OWLB} banks, type 2 (OWL app), entry $8100, every checksum good",
          owp.check(owl) == [] and owl[0x84] == 2 and struct.unpack_from("<H", owl, 0x8E)[0] == 0x8100
          and struct.unpack_from("<H", owl, 8)[0] == OWLB, str(owp.check(owl)))
    check("no games in board ROM: the banks after OWL are erased ($FF, kept for PopPol's Quick brain)",
          not any(b != 0xFF for b in BROM[OWLB * owp.BANK:]))
    ten = (OUT / "ten85.owp").read_bytes() if (OUT / "ten85.owp").exists() else b""
    check("Ten 85 is a game cart of its own (ten85.owp: type 1, checksums good)",
          len(ten) > 0 and owp.check(ten) == [] and ten[0x84] == 1)
    s = INFO["sizes"]
    check(f"the core fits slot A ($8100-$9FFF): {s['core']:,} bytes, {0x1F00 - s['core']:,} free",
          INFO["code_end"] <= 0xA000)
    wh = INFO["where"]
    bad = [n for n, lab in INFO["pages"].items() if n != "core" and lab.get("ov_main") != wh[n][1]]
    grp = [sum(s[st] for st in g) for g in build_owl.GROUPS]
    check("every page starts with ov_main where the core calls it, two to a ROM page: " +
          ", ".join(f"{n} {s[n]:,} B" for n in build_owl.PAGES.values()),
          not bad and all(g <= 0x2000 for g in grp), str(bad))
    check(f"6 or more OWL ROM pages are free (decision 50): {INFO['free_pages']}", INFO["free_pages"] >= 6)
    free = BROM[(build_owl.FIRST_PAGE + len(build_owl.GROUPS) + 1) * 0x2000:OWLB * owp.BANK - 2 * OWLB]
    check("the free OWL ROM pages (after Listen's songs page) are erased ($FF)", all(b == 0xFF for b in free))
    check("page 1 holds the art tiles the core copies at start", BROM[0x2000:0x2000 + 32 * INFO["art_tiles"]] ==
          (ROOT / "owl" / "gen" / "owl_tiles.bin").read_bytes())
    import re
    qs = [(f.name, m) for f in sorted((ROOT / "owl").rglob("*.owsc"))
          for m in re.findall(r'confirm\("([^"]*)"', f.read_text())]
    long = [q for q in qs if len(q[1]) > 32]
    check(f"every confirm() question fits the dialog box (32 characters at most; {len(qs)} questions)", not long, str(long))
    arr = INFO["arrays"]
    check("the core's own arrays are in OS RAM ($0D40-$0DFF)",
          all(0x0D40 <= a and a + n <= 0x0E00 for k, (a, n) in arr.items() if k not in build_owl.FIXED), str(arr))


# ---------------------------------------------------------------- 2. the system ROM's card routines
def test_card_routines():
    lab = build_sysrom.labels()
    e = oq85_emu.OQ85Emulator()
    e.pad_in = e.pad_in2 = 0
    e.load_rom(SYSROM, 0xC000)
    spec = OB.build("station", b"", 0xC000)
    bd = spec.make()
    bd.attach(e)
    img = bd.side.data
    B = PROFILE_BANK * owp.BANK
    img[B + 0x100:B + 0x1400] = bytes(0x1300)
    img[B + 0x1C:B + 0x20] = bytes(4)

    def call(n, **regs):
        prog = ".org $0400\n" + "".join(f"ldi {r}, #{v}\n" for r, v in regs.items()) + \
            f"ldi r2, #$C0\nldi r3, #{8 + 8 * n}\ncall p1\nhlt\n"
        code = owfc.assemble(prog, base_addr=0x400)
        e.mem[0x400:0x400 + len(code)] = code
        e.pc, e.r[7], e.halted = 0x400, 0xFF, False
        e.run(max_cycles=3_000_000, max_instr=None)
        return e.r[4]

    def ctx(ok=1, flags=1, key=(1, 0, 0x55, 0)):
        e.mem[0x260:0x270] = bytes([ok, 1, PROFILE_BANK, flags, *key]) + bytes(8)

    ctx(ok=0)
    check("save_place with no profile mounted: 0, nothing written", call(7, r0=6, r1=0) == 0 and
          not any(img[B + 0x140:B + 0x180]))
    ctx()
    e.mem[0x600:0x620] = bytes(range(32))
    r1 = call(7, r0=6, r1=0)
    e.mem[0x700:0x720] = bytes(32)
    r2 = call(8, r0=7, r1=0)
    check("save_place then load_place under key (1, $55): 1 and 1, the 32 bytes come back; key, age 1 and the clock "
          "on the card", r1 == 1 and r2 == 1 and bytes(e.mem[0x700:0x720]) == bytes(range(32)) and
          bytes(img[B + 0x140:B + 0x144]) == bytes([1, 0, 0x55, 0]) and img[B + 0x180] == 1 and img[B + 0x1F] == 1)
    ctx(key=(1, 0, 0x56, 0))
    e.mem[0x700:0x720] = bytes([9] * 32)
    check("load_place under a key with no record: 0, the destination untouched", call(8, r0=7, r1=0) == 0 and
          bytes(e.mem[0x700:0x720]) == bytes([9] * 32))
    for k in range(16):
        ctx(key=(2, 0, k, 0))
        e.mem[0x600] = k
        call(7, r0=6, r1=0)
    ctx(key=(3, 0, 0, 0))
    call(7, r0=6, r1=0)
    keys = [bytes(img[B + 0x140 + 4 * i:B + 0x144 + 4 * i]) for i in range(16)]
    check("18 apps on 16 records: each new one takes the oldest (the first two keys are gone, the rest kept)",
          bytes([1, 0, 0x55, 0]) not in keys and bytes([2, 0, 0, 0]) not in keys and bytes([2, 0, 1, 0]) in keys and
          bytes([2, 0, 15, 0]) in keys and bytes([3, 0, 0, 0]) in keys)
    ctx(flags=1)
    r = call(9, r4=3, r5=0x82, r0=0, r1=85)
    check("diary_log: 1; the event (verb, app, item, month, day, hour, minute) at the head, head and count move on",
          r == 1 and bytes(img[B + 0x800:B + 0x808]) == bytes([3, 0x82, 85, 0, 12, 6, 9, 30]) and
          bytes(img[B + 0x1C:B + 0x1F]) == bytes([1, 1, 0]), bytes(img[B + 0x800:B + 0x808]).hex())
    for _ in range(256):
        call(9, r4=1, r5=0, r0=0, r1=1)
    check("the diary is a ring: after 257 events the head is back at 1 and the count stays 256",
          bytes(img[B + 0x1C:B + 0x1F]) == bytes([1, 0, 1]))
    ctx(flags=0)
    check("diary_log while the diary is paused: 0, nothing written", call(9, r4=2, r5=0, r0=0, r1=0) == 0 and
          bytes(img[B + 0x1C:B + 0x1F]) == bytes([1, 0, 1]))
    e.mem[0x500:0x504] = b"WXYZ"
    e.mem[0x680:0x68A] = struct.pack("<BBBBHHH", 1, 1, 2, 0, 0x1FFE, 0x0500, 4)
    r = call(10, r0=6, r1=0x80)
    check("card_io: a write that crosses from page 0 into page 1 of bank 2 lands; the mapper is as it was "
          "(slots on board ROM, page 0 and 1, writes off)", r == 0 and bytes(img[2 * owp.BANK + 0x1FFE:2 * owp.BANK
                                                                                 + 0x2002]) == b"WXYZ"
          and [bd.reg_read(0xFFE0 + i) for i in range(7)] == [0, 0, 0, 0, 0, 1, 0],
          str([bd.reg_read(0xFFE0 + i) for i in range(7)]))
    check("the jump table reaches them: entries 7-10 jump to x_save_place, x_load_place, x_diary_log, x_card_io",
          all(SYSROM[8 + 8 * n:8 + 8 * n + 8] == bytes(owfc.assemble(
              f".org $C000\nldi r2, #{lab[f] >> 8}\nldi r3, #{lab[f] & 255}\njmp p1\nnop"))
              for n, f in ((7, "x_save_place"), (8, "x_load_place"), (9, "x_diary_log"), (10, "x_card_io"))))

    # score_submit (kit entry 76, decision 54): the best six per game, highest first, in the profile box at $1200
    def kit(n, args=b""):
        a = 0xC008 + 8 * n
        e.mem[0xF0:0xF0 + len(args)] = args
        code = owfc.assemble(f".org $7F00\nldi r2, #{a >> 8}\nldi r3, #{a & 255}\ncall p1\nhlt\n", base_addr=0x7F00)
        e.mem[0x7F00:0x7F00 + len(code)] = code     # a game's own RAM (the kit's saves use OWL's scratch)
        e.pc, e.r[7], e.halted = 0x7F00, 0xFF, False
        e.run(max_cycles=3_000_000, max_instr=None)
        return e.r[4]

    ctx(key=(1, 0, 0x77, 0))
    ranks = [kit(76, struct.pack("<H", v)) for v in (300, 500, 100, 500, 50, 50, 50)]
    rec = bytes(img[B + 0x1200:B + 0x1210])
    check("score_submit: places 1, 1, 3, 2, 5, 6, then 0 (not among the best six); the record holds the key and "
          "500 500 300 100 50 50", ranks == [1, 1, 3, 2, 5, 6, 0] and
          rec == bytes([1, 0, 0x77, 0]) + struct.pack("<6H", 500, 500, 300, 100, 50, 50), f"{ranks} {rec.hex()}")
    ctx(key=(1, 0, 0x78, 0))
    r = kit(76, struct.pack("<H", 7))
    check("another game gets the next record", r == 1 and bytes(img[B + 0x1210:B + 0x1216]) == bytes([1, 0, 0x78, 0, 7, 0]))
    ctx(ok=0)
    check("no profile mounted: 0", kit(76, struct.pack("<H", 9)) == 0)

    # game saves (kit entries 78 game_save, 79 game_load): 16 saves of up to 512 bytes in the profile box, $1400 on
    D, S = B + 0x1400, B + 0x1600
    img[D:D + 128] = bytes(128)              # a profile made by OWL's setup starts with an empty save directory
    def save(slot, ram, n):
        return kit(78, struct.pack("<BHH", slot, ram, n))

    def load(slot, ram, n):
        return kit(79, struct.pack("<BHH", slot, ram, n))
    ctx(ok=0)
    check("game_save with no profile mounted: 0, nothing written", save(0, 0x1000, 16) == 0 and not any(img[D:D + 128]))
    ctx(key=(1, 0, 0x90, 0))
    e.mem[0x1000:0x1200] = bytes((i * 7) & 255 for i in range(512))
    r1 = save(0, 0x1000, 512)
    e.mem[0x2000:0x2200] = bytes(512)
    r2 = load(0, 0x2000, 512)
    check("game_save then game_load, 512 bytes: 1 and 1, the bytes come back; the record holds the key and slot + 1, "
          "the data is at $1600", r1 == 1 and r2 == 1 and e.mem[0x2000:0x2200] == e.mem[0x1000:0x1200] and
          bytes(img[D:D + 5]) == bytes([1, 0, 0x90, 0, 1]) and bytes(img[S:S + 512]) == bytes(e.mem[0x1000:0x1200]))
    e.mem[0x2000:0x2010] = bytes([9] * 16)
    check("game_load of a slot never saved: 0, RAM untouched", load(1, 0x2000, 16) == 0 and
          bytes(e.mem[0x2000:0x2010]) == bytes([9] * 16))
    check("a save longer than 512 bytes: 3, nothing written", save(1, 0x1000, 513) == 3 and img[D + 12] == 0)
    e.mem[0x1000:0x1004] = b"NEW!"
    r = save(0, 0x1000, 4)
    check("saving slot 0 again takes the same record (no second one)", r == 1 and bytes(img[S:S + 4]) == b"NEW!" and
          img[D + 8 + 4] == 0)
    ctx(key=(1, 0, 0x91, 0))
    e.mem[0x1000:0x1004] = b"GAM2"
    r1 = save(0, 0x1000, 4)
    e.mem[0x2000:0x2004] = bytes(4)
    r2 = load(0, 0x2000, 4)
    check("another game's slot 0 is its own: the next record, and each game reads back its own",
          r1 == 1 and r2 == 1 and bytes(e.mem[0x2000:0x2004]) == b"GAM2" and
          bytes(img[D + 8:D + 13]) == bytes([1, 0, 0x91, 0, 1]) and bytes(img[S + 512:S + 516]) == b"GAM2")
    ctx(key=(1, 0, 0x90, 0))
    e.mem[0x2000:0x2004] = bytes(4)
    load(0, 0x2000, 4)
    first = bytes(e.mem[0x2000:0x2004])
    for k in range(2, 16):
        save(k, 0x1000, 4)
    full = save(16, 0x1000, 4)
    again = save(0, 0x1000, 4)
    check("16 saves fill the card's records: the 17th gets 2 (no room) and takes nothing from another game; "
          "a save that has a record still works", first == b"NEW!" and full == 2 and again == 1 and
          bytes(img[D + 8:D + 12]) == bytes([1, 0, 0x91, 0]))
    check("the mapper is as it was after the saves (slots on board ROM, page 0 and 1, writes off)",
          [bd.reg_read(0xFFE0 + i) for i in range(7)] == [0, 0, 0, 0, 0, 1, 0])

    # a cart with its own save memory (kind 3; the top test cart has 3 ROM banks and 1 of save RAM): save n at n x 512
    # there, whichever slot it runs from, profile or not; the card's save directory untouched
    top = bd.top.data
    R = 3 * owp.BANK
    dir_before = bytes(img[D:D + 128])
    bd.bus_write(0xFFE0, 2)                  # slot A on the top cart, base 0: "the running program"
    bd.bus_write(0xFFE1, 0)
    ctx(ok=0)
    e.mem[0x1000:0x1100] = bytes((i * 3 + 1) & 255 for i in range(256))
    r1 = save(5, 0x1000, 256)
    e.mem[0x2000:0x2100] = bytes(256)
    r2 = load(5, 0x2000, 256)
    check("a cart with save memory: game_save and game_load use it (save 5 at 5 x 512 after the ROM banks), with no "
          "profile mounted; the card's save directory untouched", r1 == 1 and r2 == 1
          and bytes(top[R + 5 * 512:R + 5 * 512 + 256]) == bytes(e.mem[0x1000:0x1100])
          and e.mem[0x2000:0x2100] == e.mem[0x1000:0x1100] and bytes(img[D:D + 128]) == dir_before, f"{r1} {r2}")
    check("past the end of the cart's save memory (32 saves in one bank): 2, nothing written",
          save(32, 0x1000, 16) == 2 and save(31, 0x1000, 513) == 3)
    check("the mapper is as it was (slot A still on the cart, slot B on board ROM page 1, writes off)",
          [bd.reg_read(0xFFE0 + i) for i in range(7)] == [2, 0, 0, 0, 0, 1, 0])
    bd.bus_write(0xFFE0, 0)

    # call_bank (kit entry 77): slot A on another page of the running program, a call, slot A back
    bd.bus_write(0xFFE0, 1)                  # slot A on the side card, base bank 3, page 0: "the running program"
    bd.bus_write(0xFFE1, 3)
    bd.bus_write(0xFFE2, 0)
    rt = owfc.assemble(".org $8100\nldi r0, #$0E\nldi r1, #$00\nldi r4, #$AB\nst r4, [p0 + 0]\nldi r0, #$FF\n"
                       "ldi r1, #$E2\nld r4, [p0 + 0]\nldi r0, #$0E\nldi r1, #$01\nst r4, [p0 + 0]\nret\n", base_addr=0x8100)
    img[3 * owp.BANK + 0x2100:3 * owp.BANK + 0x2100 + len(rt)] = rt
    bd.refresh()
    e.mem[0x0E00:0x0E02] = bytes(2)
    kit(77, struct.pack("<BH", 1, 0x8100))
    check("call_bank: the routine on page 1 ran (it saw PAGE_A = 1), and slot A is back on page 0",
          bytes(e.mem[0x0E00:0x0E02]) == bytes([0xAB, 1]) and bd.reg_read(0xFFE2) == 0,
          f"{bytes(e.mem[0x0E00:0x0E02]).hex()} page {bd.reg_read(0xFFE2)}")
    bd.bus_write(0xFFE0, 0)
    bd.bus_write(0xFFE1, 0)

    # irq_set (kit entry 80, v0.7): the running program's own interrupt handler, called by the system ROM's vector
    def run_at(prog, cycles):
        code = owfc.assemble(".org $0400\n" + prog, base_addr=0x400)
        e.mem[0x400:0x400 + len(code)] = code
        e.pc, e.r[7], e.halted = 0x400, 0xFF, False
        e.run(max_cycles=cycles, max_instr=None)
    handler = owfc.assemble(".org $0500\nldi r0, #$0E\nldi r1, #$10\nst r4, [p0 + 0]\nld r5, [p0 + 1]\naddi r5, #1\n"
                            "st r5, [p0 + 1]\nldi r0, #$80\nldi r1, #$00\nldi r6, #2\nst r6, [p0 + 1]\nldi r2, #0\n"
                            "ldi r3, #0\nret\n", base_addr=0x500)
    e.mem[0x500:0x500 + len(handler)] = handler
    e.mem[0x0E10:0x0E12] = bytes(2)
    kit(80, struct.pack("<H", 0x0500))
    check("irq_set: the handler's address lands in the boot info block ($020E low, $020F high)",
          bytes(e.mem[0x020E:0x0210]) == bytes([0x00, 0x05]))
    run_at("ldi r0, #$80\nldi r1, #$00\nldi r4, #$C0\nst r4, [p0 + 0]\nldi r2, #$12\nldi r3, #$34\nldi r5, #$56\n"
           "ldi r6, #$78\nsei\nwt:\nwai\nldi r0, #$0E\nldi r1, #$11\nld r4, [p0 + 0]\ncmpi r4, #3\n"
           "bne wt\ncli\nldi r0, #$80\nldi r1, #$00\nldi r4, #0\nst r4, [p0 + 0]\nhlt\n", 2_000_000)
    check("with VBlank interrupts on, the handler runs once a frame with r4 = the cause (bit 0 VBlank); three frames, "
          "then the program goes on", e.halted and e.mem[0x0E11] == 3 and e.mem[0x0E10] & 1 == 1,
          f"halted {e.halted} count {e.mem[0x0E11]} cause {e.mem[0x0E10]:02X}")
    check("the handler's registers are put back: r2, r3, r5 and r6 as the program left them",
          [e.r[2], e.r[3], e.r[5], e.r[6]] == [0x12, 0x34, 0x56, 0x78], str([hex(x) for x in e.r[:8]]))
    kit(80, struct.pack("<H", 0))
    run_at("ldi r0, #$80\nldi r1, #$00\nldi r4, #$C0\nst r4, [p0 + 0]\nsei\nwai\nwai\ncli\nldi r4, #0\n"
           "st r4, [p0 + 0]\nhlt\n", 1_000_000)
    check("irq_set(0) removes it: two more interrupts take the plain stub, the handler is not called",
          e.halted and e.mem[0x020F] == 0 and e.mem[0x0E11] == 3)
    e.mem[0x020E:0x0210] = bytes([0x00, 0x05])
    e.pc, e.r[7], e.halted = 0xC008 + 8 * 11, 0xF0, False        # sys_exit: the program leaves
    e.run(max_cycles=400, max_instr=None)
    check("a program that leaves (sys_exit) loses its handler before OWL starts", e.mem[0x020F] == 0)


# ---------------------------------------------------------------- 3. first-run setup
def test_setup():
    b = Box(board(setup=None))
    saw_logo = b.until(lambda b: b.ow(3) == S_LOGO and b.has("OSTIE WORKS"), 200)
    check("a new machine (no settings in the clock chip): the logo with OSTIE WORKS, the chime, no skipping",
          saw_logo and b.until(lambda b: b.page() == PG["setup"] and b.has("HI! I'M POPPOL"), 300) and b.ow(5) == 120
          and b.ow(6) == 1 and b.ow(0) == D_SETUP)
    check("PopPol says hello: its sprites beside the words",
          b.sprite(4)[0] == 30 and b.sprite(4)[2] == b.sprite(4)[2] and b.sprite(4)[1] == 16)
    b.keys("A")
    check("the button check lists the eight buttons", b.has("SETUP: BUTTONS") and all(
        x.upper() in b.screen() for x in ("UP", "DOWN", "LEFT", "RIGHT", "SELECT", "START")))
    b.keys("U D L R A B SEL")
    still = b.has("SETUP: BUTTONS")
    b.keys("ST")
    b.frames(40)
    check("it goes on only once all eight were pressed", still and b.has("SETUP: DATE AND TIME") and
          b.has("2026-12-06   09:30"))
    b.keys("U R R R D")                  # 2027, hour 08
    b.keys("A")
    r = b.rtc()
    check("the date and time picker sets the clock chip: 2027-12-06 08:30, Monday, seconds 0",
          (r[9], r[8], r[7], r[4], r[2], r[6]) == (27, 12, 6, 8, 30, 2), str((r[9], r[8], r[7], r[4], r[2], r[6])))
    check("then the clock style", b.has("24-HOUR, LIKE 15:30") and b.has("12-HOUR"))
    b.keys("D A")
    r = b.rtc()
    s = r[0x0E:0x2E]
    check("the device settings in battery RAM: 'O', version 0, setup done + 12-hour, volume 5, a good Fletcher-16",
          s[0] == ord("O") and s[1] == 0 and s[2] == 0x09 and s[3] == 5 and
          struct.unpack_from("<H", s, 30)[0] == owp.fletcher16(s, 0, 30), s[:8].hex())
    check("the card has a PROFILE box but no profile: the profile part", b.page() == PG["profile"] and
          b.has("WHAT'S YOUR NAME?") and b.has("[A] B"))
    # O W L: O = row 1 col 4; W = row 2 col 2; L = row 1 col 1
    b.keys("D R R R R A D L L A U L A")
    check("the keyboard types: OWL", b.text(9, 17, 16).startswith("OWL"), b.text(9))
    b.keys("B")
    check("B deletes: OW", b.text(9, 17, 16).startswith("OW_"), b.text(9))
    b.keys("ST")
    check("Start with a name goes on to the colours", b.has("PICK A COLOR"))
    b.keys("R R A")
    check("then PopPol on or off", b.has("KEEP POPPOL ON"))
    b.keys("A")
    check("all set, with the name", b.has("ALL SET, OW!"), b.text(4))
    p = b.prof(0, 32)
    check("the profile on the card: OWLP, colour 2, chattiness 1, PopPol on, the name, the card's serial as owner",
          p[0:4] == b"OWLP" and p[6] == 2 and p[7] == 1 and p[5] == 0 and p[8:24] == b"OW".ljust(16) and
          p[0x18:0x1A] == b.side()[0x0C:0x0E], p.hex())
    check("and an empty save directory (the card held other bytes there before)", not any(b.prof(0x1400, 128)))
    b.keys("A")
    check("then the launcher: the name in the status bar, the clock in 12-hour style",
          b.until(lambda b: b.in_launcher(), 120) and b.text(1, 0, 10) == " OWL  OW" and b.text(1, 44) == "08:30",
          b.text(1))
    d = b.diary()
    check("the diary: setup finished, then boot 1", [x[0] for x in d][:2] == [1, 5] and d[0][2] == 1,
          str([x.hex() for x in d]))


# ---------------------------------------------------------------- 4. the boot decision
def test_decisions():
    b = Box(board(side="blank"))
    check("a blank card: the card page offers Format or Start without card",
          b.until(lambda b: b.page() == PG["card"] and b.has("FORMAT THE CARD"), 100) and b.ow(0) == D_CARD_BLANK)
    b.keys("U A")
    ok = b.until(lambda b: b.page() == PG["profile"] and b.has("WHAT'S YOUR NAME"), 200)
    c = b.side()
    check("Format: OWCD header (kind 2, chip $85, 4 banks found by probing, OWL flags), checksum good, a PROFILE box "
          "at bank 1; then the profile part", ok and c[0:4] == b"OWCD" and c[5] == 2 and c[6] == 0x85 and c[8] == 4
          and c[0x0B] == 3 and struct.unpack_from("<H", c, 0x3E)[0] == owp.fletcher16(c, 0, 0x3E) and
          c[0x40] == 1 and c[0x42] == 1 and c[0x44:0x4C] == b"PROFILE " and c[0x4E] == 2 and c[0x4F] == 1,
          c[:16].hex())

    b = Box(board(side="blank"))
    b.until(lambda b: b.page() == PG["card"] and b.has("FORMAT THE CARD"), 100)
    check("an empty card: Format is the first choice, so A keeps things (decision 67)",
          b.has("THIS MEMORY CARD IS NEW AND EMPTY") and b.text(12, 6, 1) == ">", b.text(12))
    b.keys("D A")
    check("Start without card: the launcher as a guest, saying nothing is kept; the blank card left blank",
          b.until(lambda b: b.in_launcher(), 120) and b.has("NOTHING WILL BE KEPT") and b.text(1, 0, 20) ==
          " OWL  GUEST - CARD N" and not any(b.side()[:64]))

    card = profile_card()
    card[0x10] ^= 1                      # the header's name: its checksum no longer fits
    b = Box(board(side=card))
    check("a damaged card header: Repair, Format or Start without card",
          b.until(lambda b: b.page() == PG["card"] and b.has("REPAIR THE HEADER"), 100) and b.ow(0) == D_CARD_BAD)
    b.keys("A")
    c = b.side()
    check("Repair: the checksum fits again, nothing else changed, and the profile mounts: the launcher",
          b.until(lambda b: b.in_launcher(), 150) and struct.unpack_from("<H", c, 0x3E)[0] == owp.fletcher16(c, 0, 0x3E)
          and c[0x10:0x3E] == bytes(card[0x10:0x3E]) and b.ow(12) == 1 and b.text(1, 0, 11) == " OWL  MASON")

    b = Box(board(side="none"))
    check("no card: the launcher as a guest ('Guest - no card')",
          b.until(lambda b: b.in_launcher(), 100) and b.ow(0) == D_GUEST and b.text(1, 0, 22) == " OWL  GUEST - NO CARD")

    b = Box(board(side=profile_card()), pad=0xC0)
    check("Start+Select held: the System screen first", b.until(lambda b: b.page() == PG["system"] and
                                                                b.has("ABOUT THIS OQ 85"), 100) and b.ow(0) == D_SYSTEM)
    b.e.pad_in = 0
    b.frames(5)
    b.keys("D D D D D D D D A")
    check("its Exit goes on with the boot: the launcher", b.until(lambda b: b.in_launcher(), 100))

    b = Box(board(side=profile_card()), pad2=0x01)
    b.frames(30)
    b.e.pad_in2 = 0
    check("OWL held at power-on (safe start): a guest launcher that says the card is left alone; the card untouched",
          b.until(lambda b: b.in_launcher(), 100) and b.has("SAFE START") and b.ow(12) == 0 and
          b.prof(0x1A)[0] == 0 and b.prof(0x1C)[0] == 0)

    b = Box(board(side=profile_card()), pad=0x10)
    b.until(lambda b: b.m[0x72] == 0x5E or b.in_launcher(), 100)
    check("A held with a cart: it starts at once, no logo (the top cart's marks)", b.ow(0) in (D_CART_NOW, D_BACK) and
          b.ow(5) == 0 and b.ow(4) == 3 and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E])

    b = Box(board("pocket", side="cart", pins=0x01))
    b.until(lambda b: b.ow(1) == 0xA5, 100)
    check("a Pocket with a game in its side slot and its main slot empty: started after the logo", b.ow(1) == 0xA5 and b.ow(4) == 2)


# ---------------------------------------------------------------- 5. the launcher and its pages
def test_launcher():
    b = Box(board(side=profile_card(diary=[(9, 0, 7, 0, 12, 6, 9, 0)])))
    ok = b.until(lambda b: b.in_launcher(4), 100)
    check("a ready card: straight to the launcher (logo off), name, card, the clock; the eight icons and names in "
          "the settled order (the Master Bible's OWL '85 set); the cursor on Cart (a cart is in)",
          ok and b.text(1, 0, 11) == " OWL  MASON" and b.text(1, 44) == "09:30" and
          b.text(10).split() == LABELS[:4] and b.text(18).split() == LABELS[4:] and b.ow(2) == 6, b.text(18))
    check("PopPol stands in the corner (4 sprites); the hint bar (row 24) draws each button as a key: A opens, Y puts "
          "in the Tray, Select asks, Start opens the icon's menu (decision 65)",
          b.sprite(4)[1] == 376 & 255 and b.sprite(4)[3] & 0x10 and
          b.text(24) == " [A] OPEN  [Y] TRAY  [SELECT] ASK  [START] MENU", b.text(24))
    check("text is in lower case where it is written so (the text tiles from 256, attribute map on)",
          b.m[0x7000 + 18 * 64 + b.text(18).index("ISTEN")] == ord("i") - ord("a") and
          b.m[0x6800 + 18 * 64 + b.text(18).index("ISTEN")] == 8)
    check("the boot is counted on the card and in the diary", b.prof(0x1A)[0] == 1 and b.diary()[0][0] == 1)
    b.keys("RB")
    check("R (a tab button) does nothing in the launcher", bytes(b.prof(0x100, 4)) == bytes(4))
    b.keys("Y")
    check("Y puts the icon under the cursor in the Tray, on the card too", bytes(b.prof(0x100, 4)) ==
          bytes([1, 6, 0, 0]) and b.has("ADDED TO THE TRAY"))
    b.keys("L Y R")
    b.hold_owl()
    check("holding OWL opens the Tray: PopPol's strip (the last thing done) and the two entries",
          b.page() == PG["tray"] and b.has("CART") and b.has("ARCADE") and "LAST:" in b.text(4))
    b.keys("B SEL")
    check("Select asks PopPol: five questions", b.page() == PG["ask"] and b.has("WHAT WAS I DOING?") and
          b.has("GIVE ME A TIP."))
    b.keys("D D A")
    check("'What's in my Tray?': the two things", b.has("YOUR TRAY HOLDS 2:") and b.has("CART, ARCADE"))
    b.keys("U U A")
    check("'What was I doing?' reads the diary", b.has("AT 12-06 09:30 YOU") and b.has("WORKED ON YOUR TRAY"))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.hold_owl()
    b.keys("ST")
    check("Start in the Tray opens its menu: a box on the right, the hint bar says A picks, B closes",
          "EMPTY THE TRAY" in b.text(4, 29) and b.text(24) == " [A] PICK  [B] CLOSE", b.text(4))
    b.keys("A")
    check("Empty the Tray: the one dialog asks first, No has the cursor",
          b.has("TAKE EVERYTHING OUT OF THE TRAY?") and b.has("YES, EMPTY IT") and b.text(24) == " [A] PICK  [B] NO")
    b.keys("A")
    check("No keeps the Tray as it was; the Tray's hint bar is back",
          b.page() == PG["tray"] and bytes(b.prof(0x100, 2)) == bytes([1, 6]) and b.has("ARCADE") and
          b.text(24) == " [A] OPEN  [X] TAKE OUT  [START] MENU  [B] BACK", b.text(24))
    b.keys("ST A D A")
    check("Yes empties it, on the card too", b.has("THE TRAY IS EMPTY. PRESS Y ON AN ICON") and
          bytes(b.prof(0x100, 64)) == bytes(64))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("R A")
    check("Settings: this OQ 85, your card (diary), PopPol (on, chirp, how much it talks)", b.page() == PG["settings"]
          and b.has("LOGO AT POWER-ON") and b.has("CLEAR THE DIARY") and b.has("POPPOL TALKS"))
    b.keys("SEL")
    check("Select in Settings: PopPol in the corner with the screen's help line", b.has("UP AND DOWN PICK A LINE") and
          b.has("SELECT AGAIN: ASK ME MORE.") and b.sprite(4)[0] == 176)
    b.keys("B")
    check("any other button puts it away", not b.has("UP AND DOWN PICK A LINE") and b.sprite(4)[0] >= 240 and
          b.page() == PG["settings"])
    check("Settings' first lines (decision 67): Volume (5, a bar of five) and Set the date and time",
          "VOLUME" in b.text(5) and "5" in b.text(5, 44, 3)
          and b.has("SET THE DATE AND TIME") and b.text(24).endswith("[B] SAVE, BACK"), b.text(5) + b.text(24))
    b.keys("R R L")
    check("right and left change the system volume at once: the music's volume follows (6)",
          b.m[0x0320 + 3] == 6 and b.m[0x03F1] == 6 and "6" in b.text(5, 44, 3), b.text(5))
    b.keys("D A")
    check("Set the date and time opens the clock page (Settings saved first)",
          b.until(lambda b: b.page() == PG["system"] and b.has("SETTINGS: DATE AND TIME"), 100)
          and b.has("UP/DOWN: CHANGE") and b.rtc()[0x11] == 6, b.screen())
    b.keys(" ".join(["U"] * 59))
    check("the year goes past 2084 to 1985 (OWL 1.3: the clock chip's 85-99 are 1985-1999)",
          b.has("1985-") and not b.has("2085"), b.screen())
    b.keys("A")
    r = b.rtc()
    import datetime
    d = datetime.date(1900 + r[9], r[8], r[7])
    check("A sets 1985 in the clock chip (year 85) with that day's weekday",
          r[9] == 85 and r[6] == d.isoweekday() % 7 + 1, str((r[9], r[8], r[7], r[6])))
    check("A sets the clock and goes back to Settings, the cursor on the same line",
          b.until(lambda b: b.page() == PG["settings"] and b.has("LOGO AT POWER-ON"), 100))
    b.keys("D D D A D D A")
    b.keys("B")
    s = b.rtc()[0x0E:0x2E]
    check("changing the clock style and pausing the diary: the clock chip (checksum good) and the card keep them; "
          "the volume is in the boot info block for programs",
          b.until(lambda b: b.in_launcher(), 60) and s[2] & 8 and struct.unpack_from("<H", s, 30)[0] ==
          owp.fletcher16(s, 0, 30) and b.prof(5)[0] & 1 and b.has("SETTINGS SAVED") and s[3] == 6
          and b.m[0x0213] == 6, s.hex())
    b.keys("L A")
    check("Cart plays the game cart that is in (the top cart); it returns and OWL opens the launcher again",
          b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100) and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E])

    b = Box(board(side=profile_card()))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("ST")
    check("Start on Cart: the quick actions' menu, Play the cart first, then Add to Tray",
          "PLAY THE CART" in b.text(4) and "ADD TO TRAY" in b.text(5) and b.in_launcher(), b.screen())
    b.keys("A")
    check("Play the cart plays the top cart; its program returns, OWL opens the launcher again (no logo), the cursor still on "
          "Cart, and the diary says played then back", b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100)
          and b.ow(2) == 6 and b.ow(1) == 0 and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E] and
          [x[0] for x in b.diary()[:2]] == [4, 3])

    spec = board(side=profile_card())
    spec.top = bytearray((OUT / "ten85.owp").read_bytes())
    spec.top_ram = len(spec.top)
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("A")
    started = b.until(lambda b: b.ow(1) == 0xA5 and 0x8100 <= b.e.pc < 0xC000, 60)
    b.frames(60)
    b.e.pad_in2 = 1                                  # hold the OWL button
    b.frames(30)
    b.e.pad_in2 = 0
    check("the Ten 85 cart from Cart; holding the OWL button leaves it (sys_exit): back in the launcher, no logo",
          started and b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100) and b.ow(2) == 6)

    spec = board(side=profile_card())
    spec.top = bytearray(spec.top)
    spec.top[0x90] ^= 0xFF                           # the cart's program header: checksum no longer fits
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("D R R A")
    check("a cart whose program header is damaged counts as no cart: Cart says to put one in, OWL stays",
          b.ow(2) == 6 and b.has("PUT IN A GAME CART TO PLAY.") and b.ow(1) == 0)

    spec = board(side=profile_card())
    spec.top = bytearray(spec.top)
    spec.top[0x86] = 3                               # asks for contract v3: newer than system ROM 0.9 keeps (v2)
    struct.pack_into("<H", spec.top, 0xFE, owp.fletcher16(spec.top, 0x80, 0xFE))
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("A")
    check("a cart that needs a newer contract: sys_launch refuses it (contract v2) and the launcher says why; the cart "
          "never ran", b.until(lambda b: b.has("THAT GAME NEEDS A NEWER OQ 85.") and b.in_launcher(), 60)
          and b.ow(4) == 0x80 | 0x17 and b.m[0x70] != 0xC8, b.screen())

    # the place across a power-off
    b = Box(board(side=profile_card()))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("R A")
    b.until(lambda b: b.page() == PG["settings"], 30)
    b.keys("D D D")
    b2 = power_cycle(b)
    check("power off inside Settings: the next power-on opens Settings again (its place kept)",
          b2.until(lambda b: b.page() == PG["settings"], 120) and b2.ow(2) == 7)
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)
    b3 = power_cycle(b2, pad=0x20)
    b3.until(lambda b: b.in_launcher(4), 120)
    check("B held at power-on: the launcher, not the place (the cursor on Cart, the cart's icon)",
          b3.in_launcher() and b3.ow(2) == 6 and b3.page() == PG["boot"])

    b = Box(board("pocket", side=profile_card(), pins=0x01))
    check("Pocket, memory card, no cart: launcher, cursor on Drives, Start is the menu",
          b.until(lambda b: b.in_launcher(4), 100) and b.ow(2) == 0 and b.text(24).endswith("[START] MENU"))
    # the quick actions (decision 65): Start opens a menu for the icon under the cursor
    b.keys("ST")
    check("quick actions, no cart: Drives' menu is Card info, then Add to Tray (no Play the cart)",
          "CARD INFO" in b.text(4) and "ADD TO TRAY" in b.text(5) and not b.has("PLAY THE CART"),
          b.screen())
    b.keys("A")
    check("Card info opens Drives' card info by itself (page 18, Drives' tools)", b.until(lambda b: b.page() == PG["dtools"], 60)
          and b.has("CARD INFO") and b.has("SERIAL"), b.screen())
    b.keys("A")
    check("A closes it: back in the launcher, the cursor still on Drives",
          b.until(lambda b: b.in_launcher(), 60) and b.ow(2) == 0)
    b.keys("L ST")
    check("Time's menu: Alarm on (the alarm is off)", "ALARM ON" in b.text(4), b.screen())
    b.keys("A")
    check("Alarm on turns the alarm on in the clock chip, and the launcher says for when",
          b.until(lambda b: b.in_launcher() and b.has("THE ALARM IS ON FOR"), 60) and b.rtc()[0x30] & 1 == 1)
    b.keys("ST")
    check("Time's menu now offers Alarm off", "ALARM OFF" in b.text(4), b.screen())
    b.keys("A")
    check("Alarm off turns it off", b.until(lambda b: b.in_launcher() and b.has("THE ALARM IS OFF."), 60)
          and b.rtc()[0x30] & 1 == 0)
    b.keys("L L ST")
    check("Notebook's menu: New note", "NEW NOTE" in b.text(4), b.screen())
    b.keys("A")
    check("New note opens the editor on a blank note", b.until(lambda b: b.page() == PG["noteedit"], 60))
    b.keys("B")
    b.until(lambda b: b.in_launcher() or b.page() == PG["notebook"], 120)
    if not b.in_launcher():
        b.keys("B")
        b.until(lambda b: b.in_launcher(), 120)
    b.keys("ST D A")
    check("the menu's last line, Add to Tray, puts the icon in the Tray",
          b.until(lambda b: b.in_launcher() and b.has("ADDED TO THE TRAY"), 60), b.screen())
    b.keys("ST B")
    check("B closes the menu: the launcher again, nothing done", b.until(lambda b: b.in_launcher(), 60)
          and not b.has("ADD TO TRAY"))
    b.keys("R R R")
    check("back to Drives for the checks that follow", b.ow(2) == 0, b.ow(2))
    b.keys("D R R A")
    check("Cart with no game cart in: OWL says to put one in, and stays", b.has("PUT IN A GAME CART TO PLAY.")
          and b.in_launcher())


# ---------------------------------------------------------------- 6. the apps
def test_apps():
    # a real keyboard (board Rev A's KEY registers, decision 67): typed text goes straight into a note
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L A")
    b.until(lambda b: b.page() == PG["notebook"] and b.has("+ NEW NOTE"), 60)
    b.keys("A")
    b.until(lambda b: b.page() == PG["noteedit"], 60)
    b.bd.set_keyboard(True)
    b.frames(2)
    st = b.m[0xFFEA] & 0x13
    for ch in "Dear OWLx":
        b.bd.key_in(ord(ch))
        b.frames(2)
    b.bd.key_in(0x08)                                # backspace takes the x
    b.frames(2)
    b.bd.key_in(0x0D)
    b.frames(2)
    for ch in "2!":
        b.bd.key_in(ord(ch))
        b.frames(2)
    b.frames(60)                                     # the board holds 16 keys; OWL catches up a key a redraw
    check("a keyboard plugged in (KEY_STATUS bit 1), text mode on in the editor (bit 4: letters only type); typing goes "
          "into the note without the on-screen keyboard, backspace and enter too, and the key queue is empty after",
          st == 0x12 and b.has("DEAR OWL") and b.has("2!")
          and not b.has("SHIFT") and b.m[0xFFEA] == 0x12, b.screen())
    b.bd.key_in(0x1B)                                # escape keeps the note, as B does
    ok = b.until(lambda b: b.page() == PG["notebook"], 60)
    check("escape keeps the note: on the card as typed; text mode is off again in the list",
          ok and b"Dear OWL\n2!" in b.side() and b.m[0xFFEA] == 0x02, b.screen())

    # Notebook: a new note typed on the keyboard, kept in the Files box OWL made on a 128 KB card
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L A")
    check("Notebook opens from the launcher: the list with + New note",
          b.until(lambda b: b.page() == PG["notebook"] and b.has("+ NEW NOTE"), 60))
    b.keys("A")
    b.until(lambda b: b.page() == PG["noteedit"], 60)
    b.keys("A")
    b.keys("D R R R R R A U R R A ST")
    check("the editor: A opens the keyboard, typing puts the letters in the note", b.has("HI"))
    b.keys("B")
    check("B keeps the note: back in the list, named from its first line",
          b.until(lambda b: b.page() == PG["notebook"], 60) and b.has("HI") and b"hi" in b.side())
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b2 = power_cycle(b)
    b2.until(lambda b: b.in_launcher(4), 120)
    b2.keys("L A")                                   # the cursor was kept on Notebook
    check("Drives after a power-off: the card's size and free space, the note in the file list",
          b2.until(lambda b: b.page() == PG["drives"], 60) and b2.has("128 KB CARD") and b2.has("KB FREE")
          and b2.has("HI"))
    # Drives' tools (decision 66): Start, then the menu
    b2.keys("ST A")
    check("Start, File info: the note's kind and size",
          b2.until(lambda b: b.has("FILE INFO"), 60) and b2.has("NOTE") and b2.has("2 BYTES"))
    b2.keys("A")
    b2.until(lambda b: b.page() == PG["drives"] and b.has("KB FREE"), 60)
    b2.keys("ST D D A")
    check("Copy file: a copy whose name ends in 2", b2.until(lambda b: b.has("COPIED"), 60))
    b2.keys("A")
    check("both are in the list", b2.until(lambda b: b.page() == PG["drives"] and b.has("HI 2"), 60))
    b2.keys("ST D A")
    b2.until(lambda b: b.page() == PG["dname"], 60)
    b2.keys("X X R A ST")
    check("Rename file: the keyboard, the old name rubbed out, a new one typed, Start keeps it",
          b2.until(lambda b: b.page() == PG["drives"], 60) and b"w               \x01" in b2.side())
    b2.keys("ST D D D A")
    check("Check the card: all is well", b2.until(lambda b: b.has("ALL IS WELL"), 60))
    b2.keys("A")
    b2.until(lambda b: b.page() == PG["drives"], 60)
    b2.keys("ST D D D D D A")
    b2.until(lambda b: b.page() == PG["dname"], 60)
    b2.keys("D A ST")
    hdr = b2.side()[:64]
    check("Rename the card: the header's name and its checksum written",
          b2.until(lambda b: b.page() == PG["drives"], 60) and hdr[0x10:0x1B] == b"MASON CARDa" and
          struct.unpack("<H", hdr[0x3E:0x40])[0] == owp.fletcher16(hdr, 0, 0x3E), hdr[0x10:0x20])
    b2.keys("ST D D D D A D A")
    check("Erase all files (after a yes): the list is empty",
          b2.until(lambda b: b.page() == PG["drives"] and b.has("NO FILES YET"), 60))
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)
    b2.keys("L A")
    b2.until(lambda b: b.page() == PG["notebook"], 60)
    b2.keys("A")
    b2.until(lambda b: b.page() == PG["noteedit"], 60)
    b2.keys("A")
    b2.keys("D R R R R R A U R R A ST B")
    b2.until(lambda b: b.page() == PG["notebook"], 60)
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)
    b2.keys("R A")
    b2.until(lambda b: b.page() == PG["drives"] and b.has("HI"), 60)
    b2.keys("X")
    b2.keys("D A")
    check("X deletes a file after a yes: the list no longer has it", not b2.has("HI") and b2.page() == PG["drives"])
    b2.keys("RB")
    check("R switches to the Top tab: the game in the top slot, its name", b2.has("[TOP]") and b2.has("TOP TEST CART"))
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)

    # Time
    b2.keys("R R R A")
    check("Time opens on the Clock tab, the day and the date under big digits",
          b2.until(lambda b: b.page() == PG["time"], 60) and b2.has("[CLOCK]") and b2.has("2026-"))
    b2.keys("RB")
    check("R: the Timer tab", b2.has("[TIMER]") and b2.has("START/STOP"))
    b2.keys("RB RB")
    b2.keys("A")
    check("the Alarm tab: A turns the alarm on, kept in the clock chip ($30 bit 0)",
          b2.has("[ALARM]") and b2.has("THE ALARM IS ON") and b2.rtc()[0x30] & 1 == 1)
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)

    # Utilities: the calculator with decimals (OWL 1.3)
    b2.keys("L A")
    b2.until(lambda b: b.page() == PG["util"], 60)
    b2.keys(calc_path("7+8="))
    check("Utilities, Calc: 7 + 8 = 15", b2.page() == PG["util"] and b2.text(8).strip() == "15")
    for seq, want in (("c100/7=", "14.2857"), ("c2/3=", "0.6667"), ("c1.5*1.5=", "2.25"), ("c.1+.2=", "0.3"),
                      ("c200+10%=", "220"), ("c50*10%", "5"), ("c25%", "0.25"), ("c8/50%", "16"), ("c3-7.25=", "-4.25"), ("c1.20", "1.20"),
                      ("c12.345<<<<", "12"), ("c99999999*10=", "TOO BIG"), ("c1/0=", "CAN'T DIVIDE BY 0"),
                      ("c99999999.9999+.0001=", "TOO BIG"), ("c12345678*.0001=", "1234.5678"),
                      ("c5n*3=", "-15"), ("c9+-", "9"), ("c6*7=/2=", "21")):
        b2.keys(calc_path(seq))
        check(f"Calc: {seq[1:]} shows {want}", b2.text(8).strip() == want, b2.text(8))
    b2.keys("RB A")
    check("Dice: A rolls two dice and adds them", b2.has("YOU ROLLED"))
    b2.keys("RB")
    check("Monitor: addresses and bytes, looking only", b2.has("[MONITOR]") and b2.text(6).startswith("   0000"))
    b2.keys("RB A")
    check("System: A opens the System screen", b2.until(lambda b: b.page() == PG["system"], 60))

    # the exe's first 64 KB cards: the profile box's spare banks become the Files box
    b = Box(board(side=profile_card(banks=0)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L L A")
    c = b.side()
    check("a full 64 KB card whose profile box has 3 banks: Drives gives the 2 spare banks to a Files box",
          b.until(lambda b: b.page() == PG["drives"], 60) and b.has("64 KB CARD") and b.has("NO FILES YET")
          and c[0x42] == 1 and c[0x50:0x53] == bytes([2, 0, 2]) and c[0x5F] == 3, c[0x40:0x60].hex())

    # the same card grown to 128 KB (OQ85.exe now grows its old 64 KB cards): the new banks join the Files box
    c = bytearray(c) + bytes(4 * owp.BANK)
    c[8:10] = struct.pack("<H", 8)
    c[0x3E:0x40] = struct.pack("<H", owp.fletcher16(c, 0, 0x3E))
    b = Box(board(side=c))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L L A")
    c2 = b.side()
    check("the card grown to 128 KB: Drives gives banks 4-7 to the Files box too (now 6 banks)",
          b.until(lambda b: b.page() == PG["drives"], 60) and b.has("128 KB CARD") and c2[0x52] == 6
          and c2[0x42] == 1, c2[0x40:0x60].hex())

    # Time follows the 12-hour clock setting
    b = Box(board(setup=0x0F, side=profile_card()))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U R A")
    check("Time in 12-hour style: am or pm after the date", b.until(lambda b: b.page() == PG["time"], 60)
          and b.until(lambda b: b.text(18).endswith(" AM") or b.text(18).endswith(" PM"), 120), b.text(18))

    # Listen: a built-in song plays, and goes on playing in the launcher; X stops it
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("L L A")
    check("Listen opens with the three built-in songs", b.until(lambda b: b.page() == PG["listen"], 60)
          and b.has("MORNING OWL") and b.has("NIGHT DRIVE") and b.has("POCKET WALTZ"))
    b.keys("A")
    b.frames(90)
    check("A plays the song: the player is on, its name and time in the panel, the PSG on",
          b.m[0x3F0] == 1 and b.text(5).startswith("    MORNING OWL") and "0:01" in b.text(5)
          and b.e.psg_ctrl[15] & 0x80 if not FAST else b.m[0x3F0] == 1 and b.text(5).startswith("    MORNING OWL"),
          b.text(5))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    f0 = b.m[0x3FC] | b.m[0x3FD] << 8
    b.frames(60)
    f1 = b.m[0x3FC] | b.m[0x3FD] << 8
    check("back in the launcher the song plays on (the system ROM's frame wait plays it)",
          b.m[0x3F0] == 1 and f1 > f0 + 40, f"{f0} {f1}")
    b.keys("A")                                      # the cursor stays on Listen
    b.until(lambda b: b.page() == PG["listen"], 60)
    b.keys("X")
    check("X in Listen stops it", b.m[0x3F0] == 0 and b.has("NOTHING"))
    b.keys("ST")
    check("Start in Listen opens its menu (decision 67): loop or once", b.has("PLAY ON A LOOP") and b.has("PLAY ONCE"),
          b.screen())
    b.keys("D A")
    check("Play once: the loop is off", b.m[0x3F2] == 0 and b.has("LOOP OFF"), b.text(5))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)

    # Arcade: the cart, install it on the card, play the installed copy, remove it
    b.keys("R A")
    check("Arcade: the cart in the slot on the shelf, its maker, no scores yet",
          b.until(lambda b: b.page() == PG["arcade"], 60) and b.has("TOP TEST CART") and b.has("IN THE TOP SLOT")
          and b.has("BY OSTIE WORKS") and b.has("NO SCORES YET"))
    b.keys("ST A D A")
    b.frames(30)
    box = b.side()[0x40:0x80]
    check("Start, Install: the Files box gives its last 3 banks to a program box with the cart's game",
          b.has("INSTALLED") and box[0x12] == 3 and box[0x20:0x23] == bytes([5, 0, 3]) and box[0x2F] == 2
          and b.side()[5 * owp.BANK:8 * owp.BANK] == bytes(b.bd.top.data[0:3 * owp.BANK]) if not FAST else
          b.has("INSTALLED") and box[0x12] == 3 and box[0x20:0x23] == bytes([5, 0, 3]), box.hex())
    b.keys("A")
    check("the shelf: the cart, then the copy on your card", b.has("ON YOUR CARD"))
    b.keys("D A")
    check("A on the installed copy starts it from the memory card (side slot, bank 5); it returns to OWL",
          b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 200) and b.ow(4) == 2
          and bytes(b.m[0x70:0x73]) == bytes([0xC8, 0xE0, 0x5E]))
    b.keys("A")
    b.until(lambda b: b.page() == PG["arcade"], 60)
    b.keys("D X")
    q = b.text(10)
    end = q.find("?")
    bar = [b.m[0x7000 + 9 * 64 + c] for c in range(0, 50)]
    check("the remove question sits inside its box (the box's top bar reaches past the question mark)",
          "REMOVE THIS GAME FROM YOUR CARD?" in q and end > 0 and bar[end] == 64 and bar[end + 1] == 64, f"{q!r} {end}")
    b.keys("D A")
    box = b.side()[0x40:0x80]
    check("X removes it (after a yes): the banks go back to the Files box",
          box[0x12] == 6 and box[0x20:0x30] == bytes(16) and not b.has("ON YOUR CARD"), box.hex())

    # two slots (decision 64): a drive in the top slot shows in Drives with its files; X deletes there
    spec = board(side=profile_card())
    spec.top, spec.top_ram = top_drive(), 0
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("A")
    check("two slots: Drives opens on the Side tab, your card", b.until(lambda b: b.page() == PG["drives"], 60)
          and b.has("[SIDE]") and b.has("MASON CARD"))
    b.keys("RB")
    check("a drive in the top slot: the Top tab shows its name, size, free space and its files",
          b.has("[TOP]") and b.has("TOP DRIVE") and b.has("64 KB CARD") and b.has("45 KB FREE") and b.has("SHOPPING"),
          b.screen())
    b.keys("X D A")
    top = bytes(b.bd.top.data)
    check("X deletes a file on the top drive (after a yes): gone from its directory, its block free again",
          not b.has("SHOPPING") and top[owp.BANK:owp.BANK + 16] == bytes(16) and top[owp.BANK + 0x805] == 0,
          top[owp.BANK:owp.BANK + 16].hex())
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("D R A")
    check("a drive is not a game: Arcade's shelf is empty", b.until(lambda b: b.page() == PG["arcade"], 60)
          and b.has("PUT IN A GAME CART"))

    # a game in each slot: Arcade shows both and plays either; Drives shows the side slot's game
    spec = board(side="cart")
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("L A")
    check("a game in each slot: Arcade's shelf has the top slot's game, then the side slot's",
          b.until(lambda b: b.page() == PG["arcade"], 60) and b.text(5).endswith("IN THE TOP SLOT")
          and b.text(6).endswith("IN THE SIDE SLOT"), b.screen())
    b.keys("D A")
    check("A on the side slot's game starts it from the side slot; it returns to OWL",
          b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 200) and b.ow(4) == 2
          and bytes(b.m[0x70:0x73]) == bytes([0xC8, 0xE0, 0x5E]))
    b.keys("U L A")
    check("Drives: the Side tab shows the game in the side slot", b.until(lambda b: b.page() == PG["drives"], 60)
          and b.has("[SIDE]") and b.has("A GAME:") and b.has("TOP TEST CART"), b.screen())
    b.keys("A")
    check("A on it plays it from the side slot",
          b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 200) and b.ow(4) == 2)

    # the alarm rings on the launcher in its minute
    spec = board(side=profile_card())
    r = bytearray(spec.rtc)
    r[0x2E], r[0x2F], r[0x30] = r[4], r[2], 1
    spec.rtc = bytes(r)
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    check("the alarm set in Time rings on the launcher in its minute", b.until(lambda b: b.has("ALARM! IT IS"), 400))

    # decision 66: the alarm rings over an app too (the kit's frame wait), the screen dims when idle
    spec = board(side=profile_card())
    r = bytearray(spec.rtc)
    r[0x2E], r[0x2F], r[0x30] = r[4], r[2], 1        # this minute: the kit looks every 256 frames, Time is open by then
    spec.rtc = bytes(r)
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("R A")                                    # the cursor is on Cart: R, Settings
    b.until(lambda b: b.page() == PG["settings"], 60)
    check("the alarm rings while an app is open (Settings; not only on the launcher)",
          b.until(lambda b: b.m[IDLE + 2] != 0, 400) and b.page() == PG["settings"] and b.ow(3) != S_LAUNCHER)
    b.m[IDLE] = (10790 & 255)
    b.m[IDLE + 1] = 10790 >> 8
    b.frames(20)
    dim = b.m[IDLE] | b.m[IDLE + 1] << 8
    b.keys("U")
    check("no button for 3 minutes: the screen dims; a press brings it back",
          dim == 10800 and b.m[IDLE] | b.m[IDLE + 1] << 8 < 100, str(dim))

    # How do I...? (Ask, then its sixth line) and a game's saves in Arcade
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    c = bytearray(b.side())
    key = bytes(b.bd.top.data[0x90:0x94])
    P = PROFILE_BANK * owp.BANK
    c[P + 0x1400:P + 0x1408] = key + bytes([2, 0, 0, 0])      # a save record (decision 57): the cart's key, slot 1
    spec = board(side=c)
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("SEL")
    b.until(lambda b: b.page() == PG["ask"], 60)
    b.keys("D D D D D A")
    b.until(lambda b: b.page() == PG["howto"], 60)
    b.keys("A")
    check("Ask, How do I...?: twelve questions; A on the first answers how saves work",
          b.has("HOW DO I USE THE TRAY?") and b.has("HOW DO I TURN THE SOUND DOWN?") and b.has("A GAME SAVES TO ITS CART"))
    b.keys(" ".join(["D"] * 11) + " A")
    check("the last one: Settings' volume (decision 67)", b.has("OPEN SETTINGS: VOLUME"), b.screen())
    b.keys("B")
    check("B goes back to Ask", b.until(lambda b: b.page() == PG["ask"], 60))
    b.hold_owl(5)
    b.press(KEYS["B"])
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("L A")                                    # the cursor is on Cart: L, Arcade
    check("Arcade lists the cart's saves on your card (its save records)",
          b.until(lambda b: b.page() == PG["arcade"], 60) and b.has("SAVES       SLOT 2"), b.screen())
    b.keys("ST D A D A")
    check("Start, Delete its saves (after a yes): the records are freed",
          b.until(lambda b: b.has("SAVES       NONE YET"), 60) and b.prof(0x1400, 8) == bytes(8))

    # tools/owcard.py (OQ85.exe's Card menu): a .txt put on the card from the PC is a note in Notebook; notes come back
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    c = bytearray(b.side())
    tmp = OUT / "from pc.txt"
    tmp.write_bytes(b"hello\r\nworld")
    i, what = owcard.put_path(c, tmp)
    b = Box(board(side=c))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L A")                                  # from Cart: up to Utilities, left to Notebook
    ok = b.until(lambda b: b.page() == PG["notebook"] and b.has("FROM PC"), 60)
    b.keys("D A")
    check("a .txt put on the card by owcard: a note in Notebook, its two lines in the editor",
          ok and what == "note" and b.until(lambda b: b.page() == PG["noteedit"] and b.has("WORLD"), 60), b.screen())
    outs = owcard.export_notes(bytearray(b.side()), OUT / "notes")
    check("owcard exports the notes as .txt files (PC line ends)",
          len(outs) == 1 and outs[0].read_bytes() == b"hello\r\nworld", str(outs))

    # a card taken out and put back while the launcher is up
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.bd.set_pins(0)
    check("the card taken out: the launcher says so and nothing is written to it",
          b.until(lambda b: b.has("THE MEMORY CARD WAS TAKEN OUT"), 30) and b.m[0x260] == 0)
    b.bd.set_pins(1)
    check("the same card back: carry on", b.until(lambda b: b.has("YOUR CARD IS BACK"), 30) and b.m[0x260] == 1)

    # the Files box is checked at every mount: blocks no file holds (a write cut off) are given back
    c = bytearray(b.side())
    fb = None
    for e_ in range(8):
        if c[0x40 + 16 * e_ + 15] == 3:
            fb = c[0x40 + 16 * e_] * owp.BANK
    c[fb + 0x800 + 9] = 0xFF                      # block 9 taken, but no file holds it
    spec = board(side=c)
    b = Box(spec)
    check("power-on with a lost block in the Files box: put right, and the launcher says so",
          b.until(lambda b: b.has("YOUR FILES WERE CHECKED AND PUT RIGHT"), 200) and b.side()[fb + 0x800 + 9] == 0)


def test_song_drop():
    """OQ85.exe's song drop (app/card_files.py, decision 58): what it writes is what OWL writes, and Listen plays it."""
    import card_files as CF
    import owa
    text = (ROOT / "owl" / "songs" / "night_drive.txt").read_text()
    song = owa.compile_song("\n".join("name: Dropped Song" if ln.startswith("name:") else ln for ln in text.splitlines()))
    plain = profile_card(banks=8)                    # a profile, no Files box yet
    mine = CF.add_song(bytes(plain), song)
    at = 2 * owp.BANK

    # the Files box the exe makes is the one OWL makes: open Drives on the same card and compare
    b = Box(board(side=plain))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("U L L A")
    b.until(lambda b: b.page() == PG["drives"], 60)
    c = b.side()
    empty = bytes(v if v == CF.B_NONE else CF.B_FREE for v in mine[at + 0x800:at + 0x900])
    check("a song dropped on OQ85.exe: the exe makes the Files box OWL would (box table, block table)",
          c[0x40:0xC0] == mine[0x40:0xC0] and c[at + 0x800:at + 0x900] == empty and c[0x50:0x53] == bytes([2, 0, 6])
          and c[0x5F] == 3, c[0x40:0x60].hex())
    d = mine[at:at + 32]
    check("the song is file 0 in it: the name from the song, type 2 (song), its size, block 5; the profile untouched",
          d[0:16] == b"Dropped Song    " and d[16] == CF.F_SONG and struct.unpack_from("<H", d, 18)[0] == len(song)
          and d[20] == 5 and mine[at + 0xA00:at + 0xA00 + min(len(song), 512)] == song[:512]
          and mine[:0x40] == bytes(plain[:0x40]) and mine[owp.BANK:2 * owp.BANK] == bytes(plain[owp.BANK:2 * owp.BANK]))

    # Listen lists it after the three built-in songs and plays it
    b = Box(board(side=mine))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("L L A")
    ok = b.until(lambda b: b.page() == PG["listen"], 60) and b.has("DROPPED SONG")
    b.keys("D D D A")
    b.frames(30)
    check("Listen lists the dropped song after the built-in ones, and A plays it",
          ok and b.m[0x3F0] == 1 and b.text(5).startswith("    DROPPED SONG"), b.text(5))

    # into the Files box OWL made: a second drop of the same name replaces the song and frees its old blocks
    def used(img):
        return sum(1 for k in range(5, 192) if img[at + 0x800 + k] != CF.B_FREE)
    two = CF.add_song(c, song)
    again = CF.add_song(two, song)
    check("dropped again: one song of that name, its old blocks freed",
          CF.songs_on(again) == ["Dropped Song"] and used(two) == used(again) == (len(song) + 511) // 512,
          f"{used(two)} {used(again)}")
    try:
        CF.add_song(b"NOT A CARD" * 100, song)
        not_card = False
    except CF.CardError as exc:
        not_card = "not an OQ 85 memory card" in str(exc)
    try:
        CF.add_song(owp.memory_card(8, "BLANK", 1, boxes=[(1, 1, "PROFILE", 1, 0x02, 1)]), song)
        no_profile = False
    except CF.CardError as exc:
        no_profile = "no OWL profile" in str(exc)
    check("refused, with a reason: a card with no OWL profile yet, a file that is not a memory card",
          no_profile and not_card)


# ---------------------------------------------------------------- 8. the home computer pass (OWL 85 1.4, decision 82)
def clip(b) -> bytes:
    """The clipboard as the system ROM keeps it in device RAM: "CLIP", the length, the text from $0010."""
    d = bytes(b.bd.dram[:0x2000])
    if d[:4] != b"CLIP":
        return b""
    n = d[4] | (d[5] << 8)
    return d[0x10:0x10 + n]


def type_text(b, text, ctrl=False):
    if ctrl:
        b.bd.set_mods(False, True)
    for ch in text:
        b.bd.key_in(0x0D if ch == "\n" else ord(ch))
        b.frames(3)
    if ctrl:
        b.bd.set_mods(False, False)
    b.frames(20)


def open_icon(b, i):
    """From the launcher: the cursor right until it is on icon i, then A."""
    if (b.ow(2) ^ i) & 4:
        b.keys("D")
    for _ in range(4):
        if b.ow(2) == i:
            break
        b.keys("R")
    b.keys("A")


def to_notebook(b):
    open_icon(b, 1)
    b.until(lambda b: b.page() == PG["notebook"] and b.has("+ NEW NOTE"), 60)


def click(b, x, y, button=1):
    """The pointer to (x, y), then a click of `button` (1 left, 2 right, 4 middle)."""
    for _ in range(4):                                # the board keeps each counter in -127..127: steps
        s = b.sprite(0)
        mx, my = s[1] | ((s[3] & 0x10) << 4), s[0]
        if (mx, my) == (x, y):
            break
        b.bd.mouse_in(max(-127, min(127, x - mx)), max(-127, min(127, y - my)), 0)
        b.frames(2)
    b.frames(1)
    b.bd.mouse_in(0, 0, button)
    b.frames(2)
    b.bd.mouse_in(0, 0, 0)
    b.frames(4)


def test_home_pass():
    # the clipboard: Ctrl+A, Ctrl+C in a note; Ctrl+V; the tools menu; the Tray shows it; a new note made of it
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    to_notebook(b)
    b.keys("A")
    b.until(lambda b: b.page() == PG["noteedit"], 60)
    b.bd.set_keyboard(True)
    type_text(b, "Milk and eggs\nCall Sam")
    type_text(b, "ac", ctrl=True)
    ok = b.until(lambda b: b.page() == PG["noteedit"] and b.has("COPIED 22 CHARACTERS."), 60)
    check("Notebook: Ctrl+A marks the whole note, Ctrl+C copies it to the clipboard (device RAM: \"CLIP\", the length, "
          "the text), and the editor says so under the note",
          ok and clip(b) == b"Milk and eggs\nCall Sam", repr(clip(b)) + "\n" + b.screen())
    type_text(b, "v", ctrl=True)
    ok = b.until(lambda b: b.has("PASTED 22 CHARACTERS."), 60)
    check("Ctrl+V pastes the clipboard at the cursor", ok and b.screen().count("CALL SAM") == 2, b.screen())
    b.keys("ST")
    check("Start opens Notebook's tools menu: Mark here, Copy, Cut, Paste, Copy the note, Word count, Delete, Undo",
          b.until(lambda b: b.page() == PG["notetools"] and b.has("COPY THE NOTE") and b.has("WORD COUNT"), 60))
    b.keys("D D D D D A")
    check("Word count from the tools menu: the editor shows it under the note",
          b.until(lambda b: b.page() == PG["noteedit"] and b.has("WORDS: 9"), 60), b.screen())
    b.keys("U U ST D A")                              # the cursor onto the first line, Start, Copy
    check("Copy with no mark takes the line the cursor is on, with its line end",
          b.until(lambda b: b.page() == PG["noteedit"] and b.has("COPIED"), 60) and clip(b) == b"Milk and eggs\n",
          repr(clip(b)) + "\n" + b.screen())
    b.keys("B")
    b.until(lambda b: b.page() == PG["notebook"], 60)
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    clip_text = b"Milk and eggs\nCall Sam"
    b.bd.dram[0x10:0x10 + len(clip_text)] = clip_text
    b.bd.dram[4] = len(clip_text)
    b.hold_owl()
    check("the Tray shows the clipboard's first words",
          b.until(lambda b: b.page() == PG["tray"] and b.has("CLIPBOARD: MILK AND EGGS"), 60), b.screen())
    b.keys("ST D A")
    ok = b.until(lambda b: b.page() == PG["noteedit"] and b.has("CALL SAM"), 60)
    b.keys("B")
    ok = ok and b.until(lambda b: b.page() == PG["notebook"], 60)
    check("Tray, Start, New note from the clipboard: a note of it, kept on the card when B leaves",
          ok and b.side().count(b"Milk and eggs\nCall Sam") >= 2, b.screen())
    dram = bytes(b.bd.dram)
    b2 = power_cycle(b)
    b2.bd.dram[:] = dram
    b2.until(lambda b: b.in_launcher(4), 120)
    b2.hold_owl()
    check("after a power-off the clipboard is still there (the board's battery-backed device RAM)",
          b2.until(lambda b: b.page() == PG["tray"] and b.has("CLIPBOARD: MILK AND EGGS"), 60), b2.screen())
    b2.keys("ST D D A")
    check("Tray, Start, Empty the clipboard",
          b2.until(lambda b: b.has("CLIPBOARD: EMPTY"), 60) and clip(b2) == b"", b2.screen())

    # the calculator: Copy the number, then Paste a number after clearing
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    open_icon(b, 2)
    b.until(lambda b: b.page() == PG["util"], 60)
    b.keys(calc_path("12.5*4="))
    b.keys("ST A")
    check("Utilities' calculator: Start, Copy the number puts the answer on the clipboard", clip(b) == b"50",
          repr(clip(b)) + "\n" + b.screen())
    b.keys(calc_path("c"))
    b.bd.dram[0x10:0x16] = b"-3.25x"
    b.bd.dram[0:6] = b"CLIP\x06\x00"
    b.keys("ST D A")
    check("Start, Paste a number types the clipboard's number in (the minus and the point too; the rest stops it)",
          b.until(lambda b: "-3.25" in b.text(8), 30), b.text(8))

    # the mouse: the pointer (sprite 0) moves with it, over an icon moves the cursor, a click opens it, right is B
    b = Box(board(side=profile_card(banks=8)))
    b.until(lambda b: b.in_launcher(4), 100)
    b.bd.set_mouse(True)
    b.frames(2)
    check("a mouse plugged in (MOUSE bit 7): the pointer shows in the middle of the screen as sprite 0, in front",
          b.m[0xFFEE] & 0x80 and b.sprite(0)[0] == 100 and b.sprite(0)[1] == 200 and b.sprite(0)[2] != 0,
          str(b.sprite(0)))
    b.bd.mouse_in(40, -52, 0)                         # to (240, 48): over Utilities
    b.frames(3)
    check("the pointer moves by the mouse's motion, and over an icon the launcher's cursor goes there",
          b.sprite(0)[1] == 240 and b.sprite(0)[0] == 48 and b.ow(2) == 2, f"{b.sprite(0)} cursor {b.ow(2)}")
    for _ in range(2):
        b.bd.mouse_in(-127, -127, 0)
        b.frames(2)
    check("the pointer stays on the screen (0, 0 at the top left)", b.sprite(0)[0] == 0 and b.sprite(0)[1] == 0
          and not b.sprite(0)[3] & 0x10, str(b.sprite(0)))
    click(b, 240, 48)
    check("a left click is A: Utilities opens", b.until(lambda b: b.page() == PG["util"], 60))
    b.frames(10)
    click(b, 13 * 8 + 16, 18 * 8 + 2)                 # the calculator's "1" key (its fourth row, first column)
    check("the pointer over a calculator key picks it; a click presses it", "1" in b.text(8), b.text(8))
    click(b, 13 * 8 + 16, 18 * 8 + 2, 2)
    check("a right click is B: back to the launcher", b.until(lambda b: b.in_launcher(), 60))
    b.hold_owl()
    b.until(lambda b: b.page() == PG["tray"], 60)
    b.keys("ST")
    click(b, 34 * 8, 6 * 8 + 2)                       # the menu's third line (rows 4-6)
    check("in a menu the pointer picks the line it is on (the kit's choose): Empty the clipboard",
          b.until(lambda b: b.has("CLIPBOARD: EMPTY") and b.page() == PG["tray"], 60), b.screen())
    b.bd.set_mouse(False)
    b.frames(2)
    check("the mouse pulled out: the pointer goes", b.sprite(0)[0] >= 200 and b.m[0xFFEE] == 0, str(b.sprite(0)))

    test_link_send()


def linked(a, b, n=1):
    for _ in range(n):
        a.e.run_linked(b.e, frames=1)


def test_link_send():
    if not FAST:
        print("PASS link cable file send: skipped (needs the fast core: python3 tools/build_fast.py)")
        return
    a = Box(board(side=profile_card(banks=8)))
    r = Box(board(side=profile_card(name="SAM", banks=8)))
    for x in (a, r):
        x.until(lambda b: b.in_launcher(4), 100)
    # the sender makes a note of about 2 KB (pasted from the clipboard)
    to_notebook(a)
    a.keys("A")
    a.until(lambda b: b.page() == PG["noteedit"], 60)
    a.bd.set_keyboard(True)
    body = "Shopping list\n" + "".join(f"{i:03d} apples pears\n" for i in range(120))
    a.bd.dram[0x10:0x10 + len(body)] = body.encode()
    a.bd.dram[0:6] = b"CLIP" + bytes([len(body) & 255, len(body) >> 8])
    type_text(a, "v", ctrl=True)
    a.until(lambda b: b.has("PASTED"), 60)
    a.keys("B")
    a.until(lambda b: b.page() == PG["notebook"], 60)
    a.keys("B")
    a.until(lambda b: b.in_launcher(), 60)
    open_icon(a, 0)
    a.until(lambda b: b.page() == PG["drives"] and b.has("SHOPPING LIST"), 60)
    # the receiver waits
    open_icon(r, 0)
    r.until(lambda b: b.page() == PG["drives"], 60)
    r.keys("ST D D D D D D D A")
    ok = r.until(lambda b: b.page() == PG["link"] and b.has("RECEIVE A FILE"), 60)
    r.keys("A")
    ok = ok and r.until(lambda b: b.has("WAITING FOR A FILE"), 30)
    check("Drives, Start, Link cable... on a card with no files: only Receive a file; it waits", ok, r.screen())
    a.keys("ST D D D D D D D A")
    ok = a.until(lambda b: b.page() == PG["link"] and b.has("SEND SHOPPING LIST"), 60)
    check("Drives, Start, Link cable... with a file under the cursor: Send it, or Receive", ok, a.screen())
    a.e.pad_in = 16
    linked(a, r, 3)
    a.e.pad_in = 0
    done, f = False, 0
    for f in range(900):
        linked(a, r, 1)
        if a.has("SENT.") and r.has("GOT SHOPPING LIST"):
            done = True
            break
    check(f"the file goes over the link cable ({len(body):,} bytes in {f} frames): the sender says Sent, the receiver "
          "Got it, and the receiver's card holds the note, every byte", done and body.encode() in r.side(),
          a.screen() + "\n" + r.screen())
    r.keys("A")
    check("the receiver's Drives lists it", r.until(lambda b: b.page() == PG["drives"] and b.has("SHOPPING LIST"), 60))
    # nobody receiving: the sender gives up and says how to receive
    a.keys("A")
    a.until(lambda b: b.page() == PG["drives"], 60)
    a.keys("ST D D D D D D D A")
    a.until(lambda b: b.page() == PG["link"], 60)
    a.keys("A", after=1)
    ok = a.until(lambda b: b.has("NOBODY IS RECEIVING"), 300)
    check("Send with nobody receiving: eight tries, then it says what to do on the other OQ 85", ok, a.screen())


# ---------------------------------------------------------------- 7. RTL = emulator
def test_rtl():
    import parity
    spec = board(side=profile_card())
    probe = Box(board(side=profile_card()))
    probe.until(lambda b: b.in_launcher(4), 100)
    t = probe.e.cyc
    rom = OUT / "owl_sys.bin"
    rom.write_bytes(SYSROM)
    out = []
    cyc = t + 1_800_000
    d, n = parity.run_one(rom, cyc, 0x00, 1, OUT / "rtl", quiet=True, emu_out=out, board=spec,
                          pad_seq=[(t, KEYS["A"]), (t + 300_000, 0)])
    e = out[0] if out else None
    ok = e is not None and list(e.mem[0x70:0x73]) == [0xC8, 0xE0, 0x5E]      # the cart program ran
    check(f"RTL: power-on with a ready card, the launcher ({t / 8000:.0f} ms), A on Arcade, the cart starting: traces "
          f"identical to the emulator ({n:,} lines, {cyc / 1e6:.1f} M cycles)", d == 0 and ok, f"{d} differences")


def main():
    print(f"(emulator: {'the fast C core' if FAST else 'Python'})")
    print("--- 1. the images")
    test_images()
    print("--- 2. the system ROM's card routines")
    test_card_routines()
    print("--- 3. first-run setup")
    test_setup()
    print("--- 4. the boot decision")
    test_decisions()
    print("--- 5. the launcher and its pages")
    test_launcher()
    print("--- 6. the apps")
    test_apps()
    test_song_drop()
    test_home_pass()
    if not QUICK:
        print("--- 7. RTL = emulator")
        test_rtl()
    print(f"\n{'ALL PASS' if fails == 0 else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
