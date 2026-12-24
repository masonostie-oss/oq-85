#!/usr/bin/env python3
"""The OWOS 85 boot ROM (owl/sysrom/, stage 1 of owl/BOOT.md): every boot path and every error.

  python3 tests/test_boot.py           (about 2 minutes; the RTL part needs Verilator)
  python3 tests/test_boot.py --quick   the emulator part only (under a minute)

1. the ROM image: font up to date, checksum, the jump table (64 entries of 8 bytes at $C008), the vector, the mapper
   area left 0, the space used
2. a good boot on the Station board, RTL = emulator cycle for cycle: the self-test screen, the boot info block, the
   card records, the hand-off to a stand-in OWL in board ROM, which calls the jump table back; how long it takes
3. the emulator on every other path: Pocket, a Pocket with only a game cart, no card, a blank card, a card with a bad
   header, clock settings valid, the boot options held at power-on, a warm boot, a board ROM that is not an OWL image
4. the errors: E1 (a stuck RAM bit, an address line shorted), E2 (a flipped system ROM byte), E3 (no mapper), E4 (a
   damaged board ROM: with a cart, A starts it; without, it stops), E9 (a program calls a routine this ROM lacks);
   each one's screen text and its beep code, and E2, E3 and E4 also on the RTL
Exit code 0 = all pass."""
from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm"):
    sys.path.insert(0, str(ROOT / _p))
import build_sysrom   # noqa: E402
import oq85_boards as OB  # noqa: E402
import emu_core       # noqa: E402
import oq85_emu       # noqa: E402
import owfc           # noqa: E402
import owp            # noqa: E402

QUICK = "--quick" in sys.argv
WORK = ROOT / "build" / "boot_test"
FRAME = 133_200
BI = 0x200
fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


ROM = build_sysrom.build()
LABELS: dict = {}
LABELS.update(build_sysrom.labels())


# ---------------------------------------------------------------- boards and images
def stub_page(src_text: str | None = None) -> bytes:
    src = ROOT / "owl" / "test" / "owl_stub.owfc"
    text = src_text if src_text is not None else src.read_text()
    return bytes(owfc.assemble(text, base_addr=0x8000, base_dir=src.parent))


def owl_rom(code: bytes | None = None, ptype: int = 2, pages: int = 16) -> bytearray:
    """A board ROM holding an OWL image (.owp, type 2) of 8 banks with the stand-in OWL in page 0."""
    code = stub_page() if code is None else code
    pg = {n: bytes(OB.pattern(0x900 + n, 0x2000)) for n in range(pages)}
    pg[0] = code + pg[0][len(code):]
    return bytearray(owp.build_owp(pg, name="OWL NANO-8", entry=0x8100, ptype=ptype))


def settings(flags=0x01, good=True) -> bytes:
    """The clock chip's 64 registers with valid device settings in $0E-$2D."""
    return OB.rtc_with_settings(flags, good)


def board(kind="station", brom=None, side="card", pins=None, rtc=None):
    spec = OB.build(kind, b"", 0xC000)
    spec.brom = owl_rom() if brom is None else brom
    if side == "cart":
        spec.side, spec.side_ram = OB.top_cart()
    elif side == "blank":
        spec.side = bytearray(4 * 0x4000)
    elif side == "badhdr":
        spec.side[0x20] ^= 0x40              # a reserved byte of the card header: the checksum no longer fits
    if pins is not None:
        spec.pins = pins
    if rtc is not None:
        spec.rtc = rtc
    return spec


class Run:
    """One boot on the emulator, with every PSG register write logged by frame."""

    def __init__(self, spec=None, rom: bytes = ROM, pad=0, pad2=0, ram=None, warm=False, cycles=2_200_000,
                 pad_at=None):
        fast = emu_core.FAST and ram is None     # broken RAM (ram=) can only be put into the reference emulator
        e = emu_core.new() if fast else oq85_emu.OQ85Emulator()
        if ram is not None:
            e.mem = ram(e.mem)
        e.pad_in, e.pad_in2 = pad, pad2
        e.load_rom(rom, 0xC000)
        if warm:
            e.mem[0x230:0x234] = b"OWL\x85"
        if spec is not None:
            if fast:
                e.attach_board(spec.make())
            else:
                spec.make().attach(e)
        self.psg = []
        if fast:
            e.log_writes(0x8020, 0x802F)
        orig = None if fast else e._mmio_write

        def w(addr, v, _o=orig):
            if 0x8020 <= addr <= 0x802F:
                self.psg.append((e.frames, addr, v & 0xFF))
            _o(addr, v)
        if not fast:
            e._mmio_write = w
        self.handoff = None
        end = cycles
        while e.cyc < end and not e.halted:
            if pad_at is not None and e.cyc >= pad_at[0]:
                e.pad_in = pad_at[1]
                pad_at = None
            e.run(max_cycles=2000 if self.handoff is None else end - e.cyc, max_instr=None)
            if self.handoff is None and 0x8100 <= e.pc < 0xC000:
                self.handoff = e.cyc
        if fast:
            self.psg = e.write_log()
        self.e = e
        self.m = e.mem

    def bi(self, off, n=1):
        v = self.m[BI + off:BI + off + n]
        return v[0] if n == 1 else bytes(v)

    def text(self, row, col=0, n=50) -> str:
        return "".join(chr(t + 0x20) if t < 64 else "#" for t in self.m[0x7000 + row * 64 + col:0x7000 + row * 64 + col + n]).rstrip()

    def beeps(self) -> list[int]:
        """Lengths in frames of each tone (pulse 1 started with volume 15)."""
        out, on = [], None
        env = 0
        for f, a, v in self.psg:
            if a == 0x8022:
                env = v
            if a == 0x8021 and v & 0x80:
                if env & 0xF0 and on is None:
                    on = f
                elif not env & 0xF0 and on is not None:
                    out.append(f - on)
                    on = None
        return out


def card(run, src):
    return list(run.m[0x240 + 8 * src:0x248 + 8 * src])


# ---------------------------------------------------------------- 1. the image
def test_image():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "gen_sysfont.py"), "--check"], capture_output=True, text=True)
    check("font.inc is what tools/gen_sysfont.py writes", r.returncode == 0, r.stdout.strip())
    check("the image is 16 KB and $FFF0 holds the Fletcher-16 of $C000-$FFDF",
          len(ROM) == 0x4000 and struct.unpack_from("<H", ROM, 0x3FF0)[0] == owp.fletcher16(ROM, 0, 0x3FE0))
    check("$C000 is a long jump to boot, $C006 the version 0.9",
          ROM[0:6] == bytes(owfc.assemble(f".org $C000\nldi r2, #{LABELS['boot'] >> 8}\nldi r3, #{LABELS['boot'] & 255}\njmp p1"))
          and ROM[6:8] == b"\x00\x09")
    want = {0: None, 1: "fletch", 2: "puts", 3: "font_load", 4: "sys_error", 5: "card_check", 6: "sys_launch",
            7: "x_save_place", 8: "x_load_place", 9: "x_diary_log", 10: "x_card_io", 11: "sys_exit",
            **{n: build_sysrom.kit_target(name) for n, name in build_sysrom.KIT.items()}}
    bad = []
    for n in range(build_sysrom.JT_ENTRIES):
        a = 8 * n + 8
        if n == 0:
            continue
        tgt = LABELS[want.get(n) or "unimpl"]
        exp = bytes(owfc.assemble(f".org $C000\nldi r2, #{tgt >> 8}\nldi r3, #{tgt & 255}\njmp p1\nnop"))
        if ROM[a:a + 8] != exp:
            bad.append(n)
    kit = len(build_sysrom.KIT)
    check(f"jump table: 128 entries of 8 bytes from $C008; 1-11 reach their routines, 12-{11 + kit} the OWL kit's "
          f"entry functions, {12 + kit}-127 reach E9", not bad, str(bad))
    check("the interrupt vector at $FFFE points at irq_stub",
          struct.unpack_from("<H", ROM, 0x3FFE)[0] == LABELS["irq_stub"])
    check("$FFE0-$FFEF (the mapper's registers) are 0 in the ROM, so MAP_ID reads 0 with no mapper",
          ROM[0x3FE0:0x3FF0] == bytes(16))
    b = build_sysrom.budget()
    check("space: each part fits its room (" + build_sysrom.report(b) + ")",
          b["hand"][0] <= b["hand"][1] and b["ext"][0] <= b["ext"][1])
    abi = (ROOT / "owl" / "sysrom" / "kit_abi.txt").read_text()
    check("every OWL kit entry is in owl/sysrom/kit_abi.txt as it is built (a shipped entry never moves)",
          all(x in abi.splitlines() for x in build_sysrom.abi_lines()))


# ---------------------------------------------------------------- 2. a good boot, RTL = emulator
def good_boot_checks(r: Run, label: str):
    check(f"{label}: the stand-in OWL ran from board ROM and came back from the jump table (sys_info gave $0200)",
          list(r.m[0x30:0x33]) == [0x0B, 0x02, 0x00] and r.m[0x34] == 0x5E, " ".join(f"{x:02X}" for x in r.m[0x30:0x35]))
    check(f"{label}: self-test screen: 'OQ SYSTEM', a full bar of 24 tiles, the stub's text",
          r.text(11) == " " * 20 + "OQ SYSTEM" and r.text(13) == " " * 13 + "#" * 24 and
          r.text(16).strip() == "OWL STUB: BOOTED", repr(r.text(13)))


def test_good_boot():
    spec = board("station")
    r = Run(board("station"))
    good_boot_checks(r, "station")
    check("station: flags = cold boot, board ROM good, side and top present; settings invalid (the test clock's RAM "
          "is a pattern), no option, OWL sees the same flags",
          r.bi(1) == 0x1D and r.bi(4) == 0 and r.m[0x33] == 0x1D, f"{r.bi(1):02X}")
    check("station: chip ID $85 rev $03 caps $2F, MAP_ID $01, STATUS $05, ROM version 0.9, contract v2 ($020D)",
          r.bi(5, 4) == b"\x85\x03\x2f\x00" and r.bi(9) == 1 and r.bi(10) == 5 and r.bi(11, 2) == b"\x00\x09"
          and r.bi(13) == 2)
    check("station: board ROM record: present, both headers, bank 0 checksum; kind 1, entry $8100, slot B page 1, "
          "type 2, 8 banks", card(r, 0) == [0x0F, 1, 0x00, 0x81, 1, 2, 8, 0], str(card(r, 0)))
    check("station: side card record: a memory card (kind 2, 4 banks), no program",
          card(r, 1) == [0x03, 2, 0, 0, 0, 0, 4, 0], str(card(r, 1)))
    check("station: top card record: a game with save RAM (kind 3), entry $8100, type 1, 3 banks",
          card(r, 2) == [0x07, 3, 0x00, 0x81, 1, 1, 3, 0], str(card(r, 2)))
    check("station: warm signature left for the next reset", r.bi(0x30, 4) == b"OWL\x85")
    check("station: mapper left as OWL needs it: both slots board ROM base 0, pages 0 and 1, SHADOW off",
          [r.e.board.reg_read(0xFFE0 + i) for i in range(7)] == [0, 0, 0, 0, 0, 1, 0])
    ms = r.handoff / 8000
    check(f"station: power-on to OWL in {r.handoff:,} cycles ({ms:.0f} ms; the design says about 0.2 s)",
          r.handoff is not None and ms < 250)
    check("station: no sound during a good boot", r.beeps() == [] and all(v == 0 for _, a, v in r.psg if a == 0x802F))
    if QUICK:
        return
    import parity
    rom = WORK / "sysrom.bin"
    WORK.mkdir(parents=True, exist_ok=True)
    rom.write_bytes(ROM)
    out = []
    d, n = parity.run_one(rom, 1_750_000, 0x00, 1, WORK, quiet=True, emu_out=out, board=spec)
    check(f"station on the RTL: traces identical to the emulator ({n:,} lines, 1.75 M cycles, the whole boot and "
          f"the hand-off)", d == 0, f"{d} differences")


# ---------------------------------------------------------------- 3. every other path
def test_paths():
    r = Run(board("pocket", pins=0x01))
    good_boot_checks(r, "pocket")
    check("pocket, its main cart slot empty: flags = cold, board ROM good, side present, no top; top record empty",
          r.bi(1) == 0x0D and card(r, 2) == [0] * 8, f"{r.bi(1):02X}")
    r = Run(board("pocket", side="cart", pins=0x01))
    check("pocket with only a game card in its side slot: the side record holds the program (kind 3, entry $8100), "
          "OWL still starts", card(r, 1)[:4] == [0x07, 3, 0x00, 0x81] and r.m[0x30] == 0x0B, str(card(r, 1)))
    r = Run(board("station", pins=0x04))
    check("no side card: flag clear, side record 0, OWL starts", r.bi(1) == 0x15 and card(r, 1) == [0] * 8 and
          r.m[0x30] == 0x0B, f"{r.bi(1):02X}")
    r = Run(board("station", side="blank"))
    check("blank side card: present, no good header (OWL will offer to format it)", card(r, 1)[0] == 0x01, str(card(r, 1)))
    r = Run(board("station", side="badhdr"))
    check("side card with a bad header checksum: present, header refused", card(r, 1)[0] == 0x01, str(card(r, 1)))
    r = Run(board("station", rtc=settings(0x05)))
    check("clock settings valid: flag bit 1 set and the 32 bytes copied to $0210",
          r.bi(1) & 0x02 and r.bi(0x10, 4) == b"O\x00\x05\x05", " ".join(f"{x:02X}" for x in r.bi(0x10, 6)))
    r = Run(board("station", rtc=settings(0x05, good=False)))
    check("clock settings with a bad checksum: flag bit 1 clear", not r.bi(1) & 0x02)
    for pad, pad2, opt, name in ((0xC0, 0, 1, "Start+Select: System screen"), (0x20, 0, 2, "B: skip resume"),
                                 (0x10, 0, 3, "A: start the cart"), (0, 0x01, 4, "OWL: safe start"),
                                 (0xE0, 0, 1, "Start+Select+B: System screen wins"), (0x80, 0, 0, "Start alone: none")):
        r = Run(board("station"), pad=pad, pad2=pad2)
        check(f"boot option {name} -> {opt}, buttons recorded",
              r.bi(4) == opt and r.bi(2) == pad and r.bi(3) == pad2 and r.m[0x30] == 0x0B, f"{r.bi(4)}")
    cold = Run(board("station"))
    r = Run(board("station"), warm=True)
    check(f"warm boot (signature in RAM): no RAM test, flag $80, OWL in {r.handoff:,} cycles "
          f"({r.handoff / 8000:.0f} ms) against {cold.handoff:,} cold",
          r.bi(1) & 0x81 == 0x80 and r.handoff < cold.handoff - 600_000 and r.m[0x30] == 0x0B)
    r = Run(board("station", brom=owl_rom(ptype=1)))
    check("a board ROM holding a game (type 1) is not OWL: E4", r.m[0x00] == 4 and r.text(5, 2, 8) == "ERROR E4")
    r = Run(board("station", brom=owl_rom(pages=2)))
    check("a one-bank board ROM is refused (OWL is at least 2 banks): E4", r.m[0x00] == 4)


# ---------------------------------------------------------------- 5. does the program fit (contract v2, ROM 0.9)
def fit_cart(contract=0, res=1, caps=0) -> bytearray:
    """The top test cart with its program header asking for a contract version, a screen code and SYS_CAPS bits
    (low byte SYS_CAPS, high byte SYS_CAPS2); the header checksum written again."""
    img, _ = OB.top_cart()
    img = bytearray(img)
    img[0x86], img[0x87] = contract, res
    struct.pack_into("<H", img, 0x8C, caps)
    struct.pack_into("<H", img, 0xFE, owp.fletcher16(img, 0x80, 0xFE))
    return img


# a stand-in OWL that calls sys_launch(2, 0) for the top cart and keeps what it returned at $60; once the cart has run
# and returned (sys_launch goes back to OWL's entry), it stops
LAUNCH_STUB = (".org $8000\n.byte 0\n.org $8100\n    ldi r0, #$00\n    ldi r1, #$72\n    ld r6, [p0 + 0]\n"
               "    cmpi r6, #$5E\n    beq done\n    ldi r4, #2\n    ldi r5, #0\n    ldi r2, #$C0\n    ldi r3, #$38\n"
               "    call p1\n    ldi r0, #$00\n    ldi r1, #$60\n    st r4, [p0 + 0]\ndone:\n    hlt\n")


def test_fit():
    brom = owl_rom(stub_page(LAUNCH_STUB))
    for kw, bits, name in ((dict(), None, "contract 0 (every cart so far), screen 1, no caps"),
                           (dict(contract=2, caps=0x2F), None, "contract 2, every caps bit the chip has ($2F)"),
                           (dict(res=0), None, "screen code 0 (read as 400 x 200)"),
                           (dict(contract=3), 0x10, "contract 3 (newer than this ROM)"),
                           (dict(res=2), 0x20, "screen code 2 (bigger than 400 x 200)"),
                           (dict(caps=0x10), 0x40, "SYS_CAPS bit 4 (reserved: the chip lacks it)"),
                           (dict(caps=0x0100), 0x40, "SYS_CAPS2 bit 0 (the chip has none)"),
                           (dict(contract=9, res=3, caps=0x8000), 0x70, "all three")):
        spec = board("station", brom=brom)
        spec.top = fit_cart(**kw)
        r = Run(spec, cycles=3_000_000)
        if bits is None:
            check(f"sys_launch starts a cart asking for {name}: its code runs (marks $70, $72)",
                  r.m[0x70] == 0xC8 and r.m[0x72] == 0x5E, " ".join(f"{x:02X}" for x in r.m[0x70:0x73]))
        else:
            check(f"sys_launch refuses a cart asking for {name}: r4 = headers good + ${bits:02X}, record 3 the same, "
                  f"the cart never ran", r.m[0x60] == 0x07 | bits and card(r, 3)[0] == 0x07 | bits and
                  r.m[0x70] != 0xC8, f"r4 {r.m[0x60]:02X} rec {card(r, 3)[0]:02X}")
    bad = owl_rom()
    bad[0x3000] ^= 0x80
    spec = board("station", brom=bad)
    spec.top = fit_cart(contract=3)
    r = Run(spec, cycles=14_000_000)
    check("E4 with only a cart that needs a newer contract: not offered ('NO GAME CART FOUND.'); its record says why",
          r.text(11, 2) == "NO GAME CART FOUND." and card(r, 2)[0] & 0x76 == 0x16, str(card(r, 2)))


# ---------------------------------------------------------------- 4. errors
class StuckBit(bytearray):
    """RAM with bit 3 of $5A5A stuck at 0."""

    def __setitem__(self, k, v):
        if k == 0x5A5A:
            v &= 0xF7
        super().__setitem__(k, v)


class ShortedA12(bytearray):
    """RAM whose address line A12 is stuck low: $1xxx is $0xxx."""

    @staticmethod
    def _a(k):
        return k & ~0x1000 if isinstance(k, int) and k < 0x8000 else k

    def __getitem__(self, k):
        return super().__getitem__(self._a(k))

    def __setitem__(self, k, v):
        super().__setitem__(self._a(k), v)


def beeps_match(got: list[int], want: list[int]) -> bool:
    """The first tone starts part way through a frame, so it counts one frame short; the others start on a frame."""
    return len(got) == len(want) and got[0] in (want[0] - 1, want[0]) and got[1:] == want[1:]


def err_checks(r: Run, code: int, line1: str, beeps: list[int], label: str, stops: bool = True):
    check(f"{label}: error screen 'OQ SYSTEM', 'ERROR E{code}', '{line1}', the footer; dark red background",
          r.text(2, 2, 9) == "OQ SYSTEM" and r.text(5, 2) == f"ERROR E{code}" and r.text(7, 2) == line1 and
          r.text(23, 2) == "OQ SYSTEM ROM V0.9" and r.e.pals[0][0] == 0x10 and r.e.ppu_ctrl == 0x84,
          f"{r.text(5, 2)!r} {r.text(7, 2)!r}")
    check(f"{label}: beep code {beeps} (frames), then the ROM " + ("stops" if stops else "waits"),
          beeps_match(r.beeps(), beeps) and r.e.halted == stops, str(r.beeps()))


LONG, SHORT = 30, 8


def test_errors():
    for cls, name in ((StuckBit, "a stuck RAM bit at $5A5A"), (ShortedA12, "address line A12 shorted low")):
        r = Run(board("station"), ram=cls, cycles=20_000_000)
        check(f"E1, {name}: red screen (colour 0 red, display on, nothing drawn), one long beep, stop; OWL never ran",
              r.e.pals[0][0] == 0x30 and r.e.ppu_ctrl == 0x80 and beeps_match(r.beeps(), [LONG]) and r.e.halted and
              r.handoff is None, f"{r.beeps()} pal {r.e.pals[0][0]:02X}")
    bad = bytearray(ROM)
    bad[0x2000] ^= 0x01                      # a byte in the middle of the ROM (free space, so the code still runs)
    r = Run(board("station"), rom=bytes(bad), cycles=20_000_000)
    err_checks(r, 2, "SYSTEM ROM CHECKSUM BAD", [LONG, LONG], "E2, one flipped bit in the system ROM")
    r = Run(None, cycles=20_000_000)
    err_checks(r, 3, "BOARD MAPPER NOT ANSWERING", [LONG, LONG, LONG], "E3, no mapper (the plain test board)")
    brom = owl_rom()
    brom[0x3000] ^= 0x80                     # bank 0 body: its checksum fails
    r = Run(board("station", brom=brom), cycles=14_000_000)
    err_checks(r, 4, "BOARD ROM BAD: OWL CANNOT START", [LONG, SHORT, SHORT], "E4, board ROM bank 0 damaged, cart in",
               stops=False)
    check("E4 with a cart: 'PRESS A TO PLAY THE GAME CART.'", r.text(11, 2) == "PRESS A TO PLAY THE GAME CART.")
    r = Run(board("station", brom=brom), cycles=14_000_000, pad_at=(12_500_000, 0x10))
    check("E4, A pressed: the top cart is launched the contract's way and its code runs (marks $70-$72, its slot B "
          "page read)", r.m[0x70] == 0xC8 and r.m[0x72] == 0x5E and r.m[0x71] == OB.top_cart()[0][0x2000],
          " ".join(f"{x:02X}" for x in r.m[0x70:0x73]))
    r = Run(board("pocket", brom=brom, pins=0x01), cycles=20_000_000)
    check("E4 on a Pocket with only a memory card: 'NO GAME CART FOUND.', stops after the beeps",
          r.text(11, 2) == "NO GAME CART FOUND." and r.e.halted and beeps_match(r.beeps(), [LONG, SHORT, SHORT]))
    r = Run(board("pocket", brom=brom, side="cart", pins=0x01), cycles=14_000_000, pad_at=(12_500_000, 0x10))
    check("E4 on a Pocket with a game card in its side slot: A starts the cart from the side slot",
          r.m[0x70] == 0xC8 and r.m[0x72] == 0x5E)
    code = stub_page(".org $8000\n.byte 0\n.org $8100\n    ldi r2, #$C4\n    ldi r3, #$00\n    call p1\n    hlt\n")
    r = Run(board("station", brom=owl_rom(code)), cycles=20_000_000)
    err_checks(r, 9, "MISSING SYSTEM ROUTINE", [SHORT, SHORT, SHORT], "E9, OWL calls jump table entry 127")
    if QUICK:
        return
    import parity
    WORK.mkdir(parents=True, exist_ok=True)
    rom = WORK / "sysrom_e2.bin"
    rom.write_bytes(bytes(bad))
    d, n = parity.run_one(rom, 1_900_000, 0x00, 1, WORK, quiet=True, board=board("station"))
    check(f"E2 on the RTL: identical to the emulator up to the error screen and the first beep ({n:,} lines)", d == 0,
          f"{d} differences")
    rom = WORK / "sysrom_e3.bin"
    rom.write_bytes(ROM)
    d, n = parity.run_one(rom, 1_600_000, 0x00, 1, WORK, quiet=True)
    check(f"E3 on the RTL (no board): identical to the emulator ({n:,} lines)", d == 0, f"{d} differences")
    rom = WORK / "sysrom_e4.bin"
    rom.write_bytes(ROM)
    out = []
    d, n = parity.run_one(rom, 13_000_000, 0x00, 1, WORK, quiet=True, board=board("station", brom=brom),
                          pad_seq=[(0, 0x00), (12_500_000, 0x10)], emu_out=out)
    m = out[0].mem
    check(f"E4 on the RTL: the beeps, A pressed, the cart started; identical to the emulator ({n:,} lines, 13 M "
          f"cycles)", d == 0 and m[0x70] == 0xC8 and m[0x72] == 0x5E, f"{d} differences")


def main():
    print("--- 1. the system ROM image")
    test_image()
    print("--- 2. a good boot on the Station board" + ("" if QUICK else ", RTL = emulator"))
    test_good_boot()
    print("--- 3. the other boot paths (emulator)")
    test_paths()
    print("--- 4. the errors and their beep codes")
    test_errors()
    print("--- 5. does the program fit: contract version, screen, SYS_CAPS (contract v2, system ROM 0.9)")
    test_fit()
    print("ALL PASS" if not fails else f"FAILED: {fails}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
