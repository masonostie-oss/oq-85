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
5. the launcher and its pages with a ready card: the status bar, PopPol, R puts an icon in the Tray, holding OWL opens
   the Tray, Start there saves a bundle, Select asks PopPol, Spaces lists the diary, Settings changes and saves,
   Utilities opens the System screen and its tests, Arcade and Start play the cart and its return lands
   back in the launcher; the place across a power-off (the launcher's cursor, the page that was open, B held skips it)
6. RTL = emulator cycle for cycle: power-on with a ready card (the boot counted on the card, the diary written, the
   launcher's place read), the launcher, A on Arcade, the cart starting
Exit code 0 = all pass."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm"):
    sys.path.insert(0, str(ROOT / _p))
import build_owl      # noqa: E402
import build_sysrom   # noqa: E402
OWLB = build_owl.OWL_BANKS
import oq85_boards as OB  # noqa: E402
import oq85_emu       # noqa: E402
import owfc           # noqa: E402
import owp            # noqa: E402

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
S_LOGO, S_NOTICE, S_LAUNCHER, S_STARTING, S_SETUP, S_SYSTEM, S_SPACES, S_SETTINGS, S_TRAY = range(1, 10)
PG = dict(boot=2, setup=3, profile=4, card=5, system=6, spaces=7, settings=8, tray=9, tests=10, ask=11)
KEYS = dict(U=1, D=2, L=4, R=8, A=16, B=32, SEL=64, ST=128)
K2 = dict(OWL=1, LB=2, RB=4, X=8, Y=16)
LABELS = ["DRIVES", "NOTEBOOK", "UTILITIES", "TIME", "LISTEN", "ARCADE", "SPACES", "SETTINGS"]
FRAME = 133_333
PROFILE_BANK = 1


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


# ---------------------------------------------------------------- boards and cards
def profile_card(name="MASON", flags=0, tray=b"", diary=()) -> bytearray:
    """The test board's memory card (4 banks, PROFILE box at bank 1) with an OWL profile already made."""
    spec = OB.build("station", b"", 0xC000)
    card = bytearray(spec.side)
    b = PROFILE_BANK * owp.BANK
    card[b:b + 0x1000] = bytes(0x1000)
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
        mb = self.m[0x7000:0x7800]
        n = min(n, 50 - col)
        return "".join(chr(t + 0x20) if t < 64 else "#" for t in mb[row * 64 + col:row * 64 + col + n]).rstrip()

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
    free = BROM[(build_owl.FIRST_PAGE + len(build_owl.GROUPS)) * 0x2000:OWLB * owp.BANK - 2 * OWLB]
    check("the free OWL ROM pages are erased ($FF)", all(b == 0xFF for b in free))
    check("page 1 holds the art tiles the core copies at start", BROM[0x2000:0x2000 + 32 * INFO["art_tiles"]] ==
          (ROOT / "owl" / "gen" / "owl_tiles.bin").read_bytes())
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
    img[B + 0x100:B + 0x1000] = bytes(0xF00)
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
    check("Start with a name goes on to the colours", b.has("PICK A COLOUR"))
    b.keys("R R A")
    check("then PopPol on or off", b.has("KEEP POPPOL ON"))
    b.keys("A")
    check("all set, with the name", b.has("ALL SET, OW!"), b.text(4))
    p = b.prof(0, 32)
    check("the profile on the card: OWLP, colour 2, chattiness 1, PopPol on, the name, the card's serial as owner",
          p[0:4] == b"OWLP" and p[6] == 2 and p[7] == 1 and p[5] == 0 and p[8:24] == b"OW".ljust(16) and
          p[0x18:0x1A] == b.side()[0x0C:0x0E], p.hex())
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
    b.keys("A")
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
    b.until(lambda b: b.ow(1) == 0xA5 or b.in_launcher(), 100)
    check("A held with a cart: it starts at once, no logo (the top cart's marks)", b.ow(0) in (D_CART_NOW, D_BACK) and
          b.ow(5) == 0 and b.ow(4) == 3 and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E])

    b = Box(board("pocket", side="cart"))
    b.until(lambda b: b.ow(1) == 0xA5, 100)
    check("a Pocket with only a game in its slot: started after the logo", b.ow(1) == 0xA5 and b.ow(4) == 2)


# ---------------------------------------------------------------- 5. the launcher and its pages
def test_launcher():
    b = Box(board(side=profile_card(diary=[(9, 0, 7, 0, 12, 6, 9, 0)])))
    ok = b.until(lambda b: b.in_launcher(4), 100)
    check("a ready card: straight to the launcher (logo off), name, card, the clock; the eight icons and names in "
          "the settled order; the cursor on Arcade (a cart is in)",
          ok and b.text(1, 0, 11) == " OWL  MASON" and b.text(1, 44) == "09:30" and
          b.text(10).split() == LABELS[:4] and b.text(18).split() == LABELS[4:] and b.ow(2) == 5 and
          b.sprite(0)[:2] == [100, 132], b.text(1))
    check("PopPol stands in the corner (4 sprites) and the hint bar (row 24) says A opens, Y puts in the Tray, Select "
          "asks, Start plays the cart",
          b.sprite(4)[1] == 376 & 255 and b.sprite(4)[3] & 0x10 and
          b.text(24) == " A OPEN  Y TO TRAY  SELECT ASK  START PLAY CART", b.text(24))
    check("the boot is counted on the card and in the diary", b.prof(0x1A)[0] == 1 and b.diary()[0][0] == 1)
    b.keys("RB")
    check("R (a tab button) does nothing in the launcher", bytes(b.prof(0x100, 4)) == bytes(4))
    b.keys("Y")
    check("Y puts the icon under the cursor in the Tray, on the card too", bytes(b.prof(0x100, 4)) ==
          bytes([1, 5, 0, 0]) and b.has("ADDED TO THE TRAY"))
    b.keys("L Y R")
    b.hold_owl()
    check("holding OWL opens the Tray: PopPol's strip (the last thing done) and the two entries",
          b.page() == PG["tray"] and b.has("ARCADE") and b.has("LISTEN") and "LAST:" in b.text(4))
    b.keys("ST")
    check("Start in the Tray opens its menu: a box on the right, the hint bar says A picks, B closes",
          "SAVE AS A BUNDLE" in b.text(4, 29) and "EMPTY THE TRAY" in b.text(5, 29) and
          b.text(24) == " A PICK  B CLOSE", b.text(4))
    b.keys("A")
    check("its Save as a bundle saves the Tray as a bundle (name = date and time, 2 entries) and says so in the launcher",
          b.until(lambda b: b.in_launcher(), 60) and b.prof(0x400, 13) == b"12-06 09:30 \x02" and
          b.has("SAVED AS A BUNDLE"))
    b.keys("SEL")
    check("Select asks PopPol: five questions", b.page() == PG["ask"] and b.has("WHAT WAS I DOING?") and
          b.has("GIVE ME A TIP."))
    b.keys("D D A")
    check("'What's in my Tray?': the two things", b.has("YOUR TRAY HOLDS 2:") and b.has("ARCADE, LISTEN"))
    b.keys("U U A")
    check("'What was I doing?' reads the diary", b.has("AT 12-06 09:30 YOU") and b.has("WORKED ON YOUR TRAY"))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("R A")
    check("Spaces lists the diary, newest first, with dates and words", b.page() == PG["spaces"] and
          b.has("[DIARY]") and "OPENED SPACES" in b.text(6) and b.has("TURNED ON (BOOT 1)") and
          b.has("SCORED 7"))
    b.keys("R")
    check("right: the saved bundles", b.has("[BUNDLES]") and b.has("12-06 09:30   2 THINGS"))
    b.keys("A")
    check("A puts the bundle in the Tray and goes back to the launcher", b.until(lambda b: b.in_launcher(), 60) and
          b.has("THE BUNDLE IS IN THE TRAY NOW"))
    b.hold_owl()
    b.keys("ST D A")
    check("Tray menu, Empty the Tray: the one dialog asks first, No has the cursor",
          b.has("TAKE EVERYTHING OUT OF THE TRAY?") and b.has("YES, EMPTY IT") and b.text(24) == " A PICK  B NO")
    b.keys("A")
    check("No keeps the Tray as it was; the Tray's hint bar is back",
          b.page() == PG["tray"] and bytes(b.prof(0x100, 2)) == bytes([1, 5]) and b.has("ARCADE") and
          b.text(24) == " A OPEN  X TAKE OUT  START MENU  B BACK", b.text(24))
    b.keys("ST D A D A")
    check("Yes empties it, on the card too", b.has("THE TRAY IS EMPTY. PRESS Y ON AN ICON") and
          bytes(b.prof(0x100, 64)) == bytes(64))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("A")
    check("Spaces opens where it was left: the bundles tab", b.until(lambda b: b.page() == PG["spaces"], 30) and
          b.has("[BUNDLES]") and b.text(24) == " A PUT IN THE TRAY  X DELETE  L/R TABS  B DONE", b.text(24))
    b.keys("SEL")
    check("Select in Spaces: PopPol in the corner with the screen's help line", b.has("BUNDLES: A PUTS ONE") and
          b.has("SELECT AGAIN: ASK ME MORE.") and b.sprite(4)[0] == 176)
    b.keys("B")
    check("any other button puts it away", not b.has("BUNDLES: A PUTS ONE") and b.sprite(4)[0] >= 240 and
          b.page() == PG["spaces"])
    b.keys("X")
    check("X asks before it deletes a bundle", b.has("DELETE THIS BUNDLE?") and b.has("YES, DELETE IT"))
    b.keys("A")
    check("No keeps the bundle", b.has("12-06 09:30   2 THINGS") and b.prof(0x400 + 12)[0] == 2)
    b.keys("X D A")
    check("Yes deletes it", b.prof(0x400 + 12)[0] == 0 and not b.has("12-06 09:30   2 THINGS"))
    b.keys("LB")
    check("L or R: the other tab (the diary)", b.has("[DIARY]") and "Y TO TRAY" in b.text(24))
    b.keys("B")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("R A")
    check("Settings: this OQ 85, your card (diary), PopPol (on, chirp, how much it talks)", b.page() == PG["settings"]
          and b.has("LOGO AT POWER-ON") and b.has("CLEAR THE DIARY") and b.has("POPPOL TALKS"))
    b.keys("D D A D D A")
    b.keys("B")
    s = b.rtc()[0x0E:0x2E]
    check("changing the clock style and pausing the diary: the clock chip (checksum good) and the card keep them",
          b.until(lambda b: b.in_launcher(), 60) and s[2] & 8 and struct.unpack_from("<H", s, 30)[0] ==
          owp.fletcher16(s, 0, 30) and b.prof(5)[0] & 1 and b.has("SETTINGS SAVED"))
    n = len(b.diary())
    b.keys("U L A")
    check("Utilities opens the System screen; paused diary: opening it wrote nothing",
          b.page() == PG["system"] and b.has("MEMORY CARD CHECK") and len(b.diary()) == n)
    b.keys("D D D D A")
    check("its memory card check reads the card: header good, the boxes", b.page() == PG["tests"] and
          b.has("HEADER: GOOD") and b.has("PROFILE") and b.has("GAMES"))
    b.keys("B")
    b.until(lambda b: b.page() == PG["system"], 30)
    b.keys("D D D D A")
    b.until(lambda b: b.in_launcher(), 60)
    b.keys("D L A")
    check("A on Arcade plays the game cart that is in (the top cart); it returns and OWL opens the launcher again",
          b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100) and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E])

    b = Box(board(side=profile_card()))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("ST")
    check("Start plays the top cart; its program returns, OWL opens the launcher again (no logo), the cursor still on "
          "Arcade, and the diary says played then back", b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100)
          and b.ow(2) == 5 and b.ow(1) == 0 and list(b.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E] and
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
    check("the Ten 85 cart from Arcade; holding the OWL button leaves it (sys_exit): back in the launcher, no logo",
          started and b.until(lambda b: b.ow(0) == D_BACK and b.in_launcher(), 100) and b.ow(2) == 5)

    spec = board(side=profile_card())
    spec.top = bytearray(spec.top)
    spec.top[0x90] ^= 0xFF                           # the cart's program header: checksum no longer fits
    b = Box(spec)
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("D R A")
    check("a cart whose program header is damaged counts as no cart: Arcade says to put one in, OWL stays",
          b.ow(2) == 5 and b.has("PUT IN A GAME CART TO PLAY.") and b.ow(1) == 0)

    # the place across a power-off
    b = Box(board(side=profile_card()))
    b.until(lambda b: b.in_launcher(4), 100)
    b.keys("R A")
    b.until(lambda b: b.page() == PG["spaces"], 30)
    b.keys("R")
    b2 = power_cycle(b)
    check("power off inside Spaces (bundles list): the next power-on opens Spaces again where it was",
          b2.until(lambda b: b.page() == PG["spaces"] and b.has("[BUNDLES]"), 120) and b2.ow(2) == 6)
    b2.keys("B")
    b2.until(lambda b: b.in_launcher(), 60)
    b3 = power_cycle(b2, pad=0x20)
    b3.until(lambda b: b.in_launcher(4), 120)
    check("B held at power-on: the launcher, not the place (the cursor on Arcade, the cart's icon)",
          b3.in_launcher() and b3.ow(2) == 5 and b3.page() == PG["boot"])

    b = Box(board("pocket", side=profile_card()))
    check("Pocket, memory card, no cart: launcher, cursor on Drives, no Start hint",
          b.until(lambda b: b.in_launcher(4), 100) and b.ow(2) == 0 and "START" not in b.text(24))
    b.keys("D R A")
    check("Arcade with no game cart in: OWL says to put one in, and stays", b.has("PUT IN A GAME CART TO PLAY.")
          and b.in_launcher())


# ---------------------------------------------------------------- 6. RTL = emulator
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
    if not QUICK:
        print("--- 6. RTL = emulator")
        test_rtl()
    print(f"\n{'ALL PASS' if fails == 0 else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
