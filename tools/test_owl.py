#!/usr/bin/env python3
"""OWL in board ROM, the thin slice (owl/owl.owsc, tools/build_owl.py): gate A of the master plan, "the board boots past
E4 into the launcher, on the emulator and the RTL".

  python3 tools/test_owl.py           (about 8 minutes; the RTL part needs Verilator)
  python3 tools/test_owl.py --quick   the emulator part only

1. the images: board ROM layout (OWL banks 0-1, Ten 85 banks 2-3), both .owp files' headers and checksums, OWL fits
   its window and copies its art from slot A, the system ROM's sys_launch (jump table 6)
2. the logo and chime (setup done): the mark, the word, OSTIE WORKS, the fade, the four chime notes then the chord, two
   seconds; a button skips it; settings can turn the logo and the chime off
3. the boot decision: setup not done, a bad side card, Start+Select held, A held with a cart, a Pocket with only a game
4. the launcher: status bar (card, clock), eight icons in the settled order with their names, the cursor, moving it,
   an icon that comes later, Arcade starts Ten 85 from board ROM, Start plays the cart and its return lands back in the
   launcher on the same icon, a program the system ROM refuses
5. RTL = emulator cycle for cycle: power-on, the launcher, A on Arcade, Ten 85 starting
Exit code 0 = all pass."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm"):
    sys.path.insert(0, str(ROOT / _p))
import build_owl      # noqa: E402
import oq85_boards as OB  # noqa: E402
import oq85_emu       # noqa: E402
import owfc           # noqa: E402
import owp            # noqa: E402

QUICK = "--quick" in sys.argv
OUT = ROOT / "build" / "owl_test"
fails = 0

INFO = build_owl.build(OUT)
SYSROM = (OUT / "sysrom.bin").read_bytes()
BROM = (OUT / "board_rom.bin").read_bytes()
L = INFO["labels"]

OW = 0x300
D_BACK, D_CART_NOW, D_SYSTEM, D_CARD_BAD, D_SLOT_GAME, D_SETUP, D_LAUNCHER = range(1, 8)
P_UP, P_DOWN, P_LEFT, P_RIGHT, P_A, P_B, P_SELECT, P_START = (1 << i for i in range(8))
LABELS = ["DRIVES", "NOTEBOOK", "UTILITIES", "TIME", "LISTEN", "ARCADE", "SPACES", "SETTINGS"]
ICON_COL, ICON_ROW = [5, 17, 29, 41], [5, 13]


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        fails += 1


def board(kind="station", setup=None, side=None, brom=None):
    spec = OB.build(kind, b"", 0xC000)
    spec.brom = bytearray(BROM if brom is None else brom)
    if setup is not None:
        spec.rtc = OB.rtc_with_settings(setup)
    if side == "cart":
        spec.side, spec.side_ram = OB.top_cart()
    elif side == "blank":
        spec.side = bytearray(4 * 0x4000)
    return spec


class Run:
    """One power-on on the emulator, with the PSG writes logged by frame.  pads = [(cycle, PAD_STATE)].  Stops at
    `until(run)` (checked every `poll` cycles, 20,000 by default) or after `cycles`."""

    def __init__(self, spec, pad=0, pads=(), cycles=8_000_000, until=None, snap=None, poll=20_000):
        e = oq85_emu.OQ85Emulator()
        e.pad_in, e.pad_in2 = pad, 0
        e.load_rom(SYSROM, 0xC000)
        spec.make().attach(e)
        self.psg = []
        orig = e._mmio_write

        def w(addr, v, _o=orig):
            if 0x8020 <= addr <= 0x803F:
                self.psg.append((e.frames, addr, v & 0xFF))
            _o(addr, v)
        e._mmio_write = w
        self.e, self.m = e, e.mem
        self.handoff = None
        self.snaps = {}
        pads = list(pads)
        while e.cyc < cycles and not e.halted:
            e.run(max_cycles=poll, max_instr=None)
            while pads and e.cyc >= pads[0][0]:
                e.pad_in = pads.pop(0)[1]
            if self.handoff is None and 0x8100 <= e.pc < 0xC000:
                self.handoff = e.cyc
            if snap is not None:
                for k, f in snap.items():
                    if k not in self.snaps and self.handoff is not None and f(self):
                        self.snaps[k] = (bytes(e.mem[0x7000:0x7800]), list(e.pals[0]), e.cyc)
            if until is not None and self.handoff is not None and until(self):
                break

    def ow(self, i):
        return self.m[OW + i]

    def text(self, row, col=0, n=50, mapb=None) -> str:
        mb = self.m[0x7000:0x7800] if mapb is None else mapb
        return "".join(chr(t + 0x20) if t < 64 else "#" for t in mb[row * 64 + col:row * 64 + col + n]).rstrip()

    def in_launcher(self, frames=2):
        return self.ow(3) == 3 and self.ow(9) >= frames

    def sprite(self, n):
        return list(self.m[0x7800 + 4 * n:0x7804 + 4 * n])


# ---------------------------------------------------------------- 1. the images
def test_images():
    check("board ROM: 128 KB, 8 banks", len(BROM) == 8 * owp.BANK)
    owl = BROM[:2 * owp.BANK]
    ten = BROM[2 * owp.BANK:4 * owp.BANK]
    for name, img, ptype, n in (("OWL", owl, 2, "OWL"), ("Ten 85", ten, 1, "TEN 85")):
        cs = owp.fletcher16(img, 0, 0x3E)
        hs = owp.fletcher16(img, 0x80, 0xFE)
        body = owp.fletcher16(img, 0x100, len(img))
        check(f"{name} .owp in board ROM: card header OWCD and program header OWP with good checksums, type {ptype}, "
              f"entry $8100, slot B page 1, body checksum good, name {n!r}",
              img[0:4] == b"OWCD" and img[0x80:0x83] == b"OWP" and struct.unpack_from("<H", img, 0x3E)[0] == cs and
              struct.unpack_from("<H", img, 0xFE)[0] == hs and img[0x84] == ptype and
              struct.unpack_from("<H", img, 0x8E)[0] == 0x8100 and img[0x97] == 1 and
              struct.unpack_from("<H", img, 0xFC)[0] == body and img[0x98:0xA8].rstrip(b" ") == n.encode(),
              f"type {img[0x84]}")
    check("the rest of board ROM is $FF", all(b == 0xFF for b in BROM[4 * owp.BANK:]))
    end = INFO["code_end"]
    check(f"OWL fits its window: code $8100-${end - 1:04X} ({end - 0x8100:,} bytes, {0xC000 - end:,} free), the art "
          f"copy ends in slot A (${L['owl_art_in_ram']:04X})", end <= 0xC000 and L["owl_art_in_ram"] < 0xA000)
    check(f"OWL's art: {INFO['art_tiles']} tiles in page 2, tiles 65-{64 + INFO['art_tiles']} (font and bar are 0-64)",
          65 + INFO["art_tiles"] <= 256)
    tiles = (ROOT / "owl" / "gen" / "owl_tiles.bin").read_bytes()
    check("page 2 of OWL holds the art tiles", owl[0x4000:0x4000 + len(tiles)] == tiles)
    lbl = {}
    import build_sysrom
    owfc.assemble(build_sysrom.SRC.read_text(), base_addr=0xC000, base_dir=build_sysrom.SRC.parent, labels_out=lbl)
    exp = bytes(owfc.assemble(f".org $C000\nldi r2, #{lbl['sys_launch'] >> 8}\nldi r3, #{lbl['sys_launch'] & 255}\njmp p1"))
    check("system ROM v0.2: jump table entry 6 ($C038) is sys_launch", SYSROM[0x38:0x3E] == exp and SYSROM[6:8] == b"\x00\x02")
    for n, (lo, ln) in INFO["arrays"].items():
        if n not in ("bi", "oam"):
            check(f"OWL array {n} (${lo:04X}, {ln} bytes) is in OS RAM $0300-$0DFF", 0x300 <= lo and lo + ln <= 0xE00)


# ---------------------------------------------------------------- 2. logo and chime
def test_logo():
    snap = {"logo": lambda r: r.ow(3) == 1 and r.e.frames > 60}
    r = Run(board(setup=0x01), cycles=24_000_000, until=lambda r: r.in_launcher(), snap=snap)
    mb, pal, _ = r.snaps.get("logo", (bytes(0x800), [0] * 16, 0))
    mark = list(mb[4 * 64 + 22:4 * 64 + 28])
    check("logo: the OWL mark (rows 4-8), the word OWL (rows 11-13), 'OSTIE WORKS' centred on row 17, black backdrop, "
          "full palette", r.text(17, mapb=mb).strip() == "OSTIE WORKS" and any(t >= 65 for t in mark) and
          any(t >= 65 for t in mb[11 * 64 + 20:11 * 64 + 30]) and pal[0] == 0 and pal[1] == 0x3F,
          r.text(17, mapb=mb).strip())
    check("logo: shown its full 120 frames (2 s) when no button is pressed", r.ow(5) == 120, str(r.ow(5)))
    notes = [v for f, a, v in r.psg if a == 0x8020]
    check("chime: pulse 1 plays C5 E5 G5 C6 (periods $3BB $2F5 $27D $1DD), then the chord E5 (pulse 1), G5 (pulse 2), "
          "C5 (wave)", notes[:5] == [0xBB, 0xF5, 0x7D, 0xDD, 0xF5] and
          any(a == 0x8024 and v == 0x7D for f, a, v in r.psg) and any(a == 0x8028 for f, a, v in r.psg) and
          r.ow(6) == 1, " ".join(f"{v:02X}" for v in notes[:5]))
    tri = [min(i, 31 - i) for i in range(32)]
    wave = [v for f, a, v in r.psg if 0x8030 <= a <= 0x803F][:16]
    check("chime: the wave channel gets a triangle", wave == [(tri[2 * i] << 4) | tri[2 * i + 1] for i in range(16)])
    master = [v for f, a, v in r.psg if a == 0x802F]
    check("chime: sound off at the end (the last master write is 0)", master and master[-1] == 0)
    ms = (r.e.cyc - r.handoff) / 8000
    check(f"setup done, a card, a cart: logo then the launcher, {ms:.0f} ms after the hand-off (power-on to launcher "
          f"{r.e.cyc / 8000:.0f} ms)", r.ow(0) == D_LAUNCHER and r.in_launcher() and 1900 < ms < 2600)
    launcher_checks(r, "station")

    h = r.handoff or 1_700_000
    r = Run(board(setup=0x01), pads=[(h + 4_000_000, P_B), (h + 4_400_000, 0)], cycles=24_000_000,
            until=lambda r: r.in_launcher())
    check(f"a button skips the logo once setup is done (B at about frame 30: logo shown {r.ow(5)} frames)",
          25 <= r.ow(5) < 40 and r.in_launcher())
    r = Run(board(setup=0x07), cycles=5_000_000, until=lambda r: r.in_launcher())
    check(f"settings 'logo off' and 'chime off': straight to the launcher ({(r.e.cyc - r.handoff) / 8000:.0f} ms after "
          f"the hand-off), no sound at all", r.in_launcher() and r.ow(5) == 0 and r.ow(6) == 0 and
          not any(a != 0x802F and f > 0 for f, a, v in r.psg if a < 0x8030))
    r = Run(board(setup=0x05), cycles=24_000_000, until=lambda r: r.in_launcher())
    check("setting 'chime off' alone: the logo runs its 120 frames in silence", r.ow(5) == 120 and r.ow(6) == 0 and
          not any(a == 0x8021 for f, a, v in r.psg))


def launcher_checks(r: Run, label: str):
    check(f"{label} launcher: status bar 'OWL', 'CARD READY', the clock chip's time 09:30; lines under it and above "
          f"the hints", r.text(1, 0, 20).strip() == "OWL    CARD READY" and r.text(1, 44, 5) == "09:30" and
          set(r.m[0x7000 + 2 * 64:0x7000 + 2 * 64 + 50]) == {64}, repr(r.text(1)))
    labels = []
    for i, name in enumerate(LABELS):
        c, row = ICON_COL[i & 3], ICON_ROW[i >> 2]
        labels.append(r.text(row + 5, c + 2 - len(name) // 2, len(name)))
    check(f"{label} launcher: eight icons in the settled order, names under them: " + ", ".join(LABELS),
          labels == LABELS and all(r.m[0x7000 + (ICON_ROW[i >> 2] + 1) * 64 + ICON_COL[i & 3] + 1] >= 65 for i in range(8)),
          str(labels))
    check(f"{label} launcher: hints 'ARROWS: MOVE    A: OPEN' and, with a cart in, 'START: PLAY THE CART'",
          r.text(23, 1, 23) == "ARROWS: MOVE    A: OPEN" and r.text(23, 29, 20) == "START: PLAY THE CART")
    check(f"{label} launcher: the cursor (4 corner sprites) on Arcade, where a cart puts it; display, background and "
          f"sprites on; navy backdrop", r.ow(2) == 5 and r.sprite(0)[:2] == [100, 132] and r.sprite(3)[:2] == [132, 164]
          and r.e.ppu_ctrl == 0x8C and r.e.pals[0][0] == 0x01, f"{r.sprite(0)} {r.e.ppu_ctrl:02X}")


# ---------------------------------------------------------------- 3. the boot decision
def on_notice(r: Run) -> bool:
    return r.ow(3) == 2 and r.text(18).strip() == "PRESS A TO GO ON."


def test_decisions():
    r = Run(board(), cycles=24_000_000, until=on_notice)
    check("clock settings not valid (every test board): logo, then the notice 'FIRST-RUN SETUP COMES IN A LATER STAGE.'"
          " and 'PRESS A TO GO ON.'", r.ow(0) == D_SETUP and r.text(11).strip() == "FIRST-RUN SETUP COMES IN A LATER STAGE."
          and r.text(18).strip() == "PRESS A TO GO ON." and r.ow(5) == 120, r.text(11).strip())
    c = r.e.cyc
    # A goes down a little after the notice is seen (by then OWL has read the pad once, as a person would be later still)
    r = Run(board(), pads=[(c + 100_000, P_A), (c + 500_000, 0)], cycles=c + 3_000_000, until=lambda r: r.in_launcher())
    check("A on the notice goes on to the launcher (the A still held there opens nothing)",
          r.in_launcher() and r.ow(8) == 255 and r.ow(3) == 3)
    r = Run(board(side="blank", setup=0x07), cycles=5_000_000, until=on_notice)
    check("a blank side card: notice 'THE CARD IS BLANK OR ITS HEADER IS BAD.' / 'REPAIR AND FORMAT COME IN A LATER "
          "STAGE.'", r.ow(0) == D_CARD_BAD and r.text(11).strip() == "THE CARD IS BLANK OR ITS HEADER IS BAD." and
          r.text(13).strip() == "REPAIR AND FORMAT COME IN A LATER STAGE.")
    r = Run(board(setup=0x07), pad=P_START | P_SELECT, cycles=5_000_000, until=on_notice)
    check("Start+Select held at power-on: notice 'THE SYSTEM SCREEN COMES IN A LATER STAGE.'",
          r.ow(0) == D_SYSTEM and r.text(11).strip() == "THE SYSTEM SCREEN COMES IN A LATER STAGE.")
    # polled finely: the test cart returns at once and OWL then records its next decision within a few thousand cycles
    r = Run(board(setup=0x01), pad=P_A, cycles=4_000_000, until=lambda r: r.m[0x72] == 0x5E or r.in_launcher(), poll=1_000)
    check("A held at power-on with a cart in: the cart starts at once, no logo (its marks $70-$72 = C8 E0 5E)",
          r.ow(0) == D_CART_NOW and r.ow(5) == 0 and list(r.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E],
          " ".join(f"{x:02X}" for x in r.m[0x70:0x73]))
    r = Run(board("pocket", side="cart", setup=0x01), cycles=24_000_000, until=lambda r: r.m[0x72] == 0x5E)
    check("a Pocket with only a game in its slot: logo, then the game starts (its marks)",
          r.ow(0) == D_SLOT_GAME and r.ow(5) == 120 and list(r.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E])


# ---------------------------------------------------------------- 4. the launcher
def test_launcher():
    base = Run(board(setup=0x07), cycles=5_000_000, until=lambda r: r.in_launcher(4))
    t = base.e.cyc
    step = 600_000                  # a press is held 2.25 frames (the pad is scanned once a frame), then 2.25 off

    def presses(*keys):
        out, c = [], t
        for k in keys:
            out += [(c, k), (c + step // 2, 0)]
            c += step
        return out, c

    seq, end = presses(P_RIGHT, P_DOWN, P_A)
    r = Run(board(setup=0x07), pads=seq, cycles=end + 400_000)
    check("Right from Arcade moves to Spaces, Down to Utilities; the cursor follows (sprite 0 at x 228, y 36)",
          r.ow(2) == 2 and r.sprite(0)[:2] == [36, 228], f"cursor {r.ow(2)} sprite {r.sprite(0)}")
    check("A on Utilities: 'UTILITIES COMES IN A LATER STAGE.' on row 20",
          r.text(20).strip() == "UTILITIES COMES IN A LATER STAGE.", r.text(20).strip())
    seq, end = presses(P_LEFT, P_LEFT, P_UP, P_LEFT, P_LEFT)
    r = Run(board(setup=0x07), pads=seq, cycles=end + 200_000)
    check("Left wraps within a row (Arcade, Listen, Settings), Up switches rows (Time), Left twice: Notebook",
          r.ow(2) == 1, str(r.ow(2)))
    seq, end = presses(P_A)
    r = Run(board(setup=0x07), pads=seq, cycles=end + 3_000_000, until=lambda r: r.e.board.reg_read(0xFFE1) == 2
            and r.e.cyc > end + 1_500_000)
    tiles = (ROOT / "games" / "ten85" / "art" / "tiles.bin").read_bytes()
    regs = [r.e.board.reg_read(0xFFE0 + i) for i in range(7)]
    check("A on Arcade: Ten 85 starts from board ROM bank 2 (both slots base 2, slot B page 1), copies its tiles to "
          "$4000 and runs", regs == [0, 2, 0, 0, 2, 1, 0] and bytes(r.m[0x4000:0x6000]) == tiles and
          0x8100 <= r.e.pc < 0xC000 and r.ow(1) == 0xA5 and r.ow(4) == 1, f"{regs} pc ${r.e.pc:04X}")
    seq, end = presses(P_START)
    r = Run(board(setup=0x07), pads=seq, cycles=end + 3_000_000, until=lambda r: r.ow(0) == D_BACK and r.in_launcher())
    check("Start plays the top cart (its marks $70-$72 = C8 E0 5E); its program returns, the system ROM goes back to "
          "OWL, which opens the launcher again with no logo, the cursor still on Arcade and the mark cleared",
          r.ow(0) == D_BACK and r.in_launcher() and r.ow(2) == 5 and r.ow(1) == 0 and r.ow(4) == 3 and
          list(r.m[0x70:0x73]) == [0xC8, 0xE0, 0x5E], f"{list(r.m[0x300:0x30A])}")
    bad = bytearray(BROM)
    bad[2 * owp.BANK + 0x90] ^= 0xFF                 # Ten 85's program header: checksum no longer fits
    seq, end = presses(P_A)
    r = Run(board(setup=0x07, brom=bad), pads=seq, cycles=end + 600_000)
    check("A on Arcade when Ten 85's header is damaged: the system ROM refuses, OWL stays and says 'THAT PROGRAM "
          "CANNOT START.'", r.ow(4) & 0x80 and r.text(20).strip() == "THAT PROGRAM CANNOT START." and r.ow(3) == 4
          and r.ow(1) == 0 and 0x8100 <= r.e.pc < 0xC000, f"{r.ow(4):02X} {r.text(20).strip()!r}")
    r = Run(board("pocket", setup=0x07), cycles=5_000_000, until=lambda r: r.in_launcher(4))
    check("Pocket, memory card, no cart: launcher with the cursor on Drives and no Start hint",
          r.ow(2) == 0 and r.text(23, 29, 20) == "" and r.text(1, 0, 20).strip() == "OWL    CARD READY")


# ---------------------------------------------------------------- 5. RTL = emulator
def test_rtl():
    import parity
    spec = board(setup=0x07)
    probe = Run(board(setup=0x07), cycles=5_000_000, until=lambda r: r.in_launcher(4))
    t = probe.e.cyc
    rom = OUT / "owl_sys.bin"
    rom.write_bytes(SYSROM)
    out = []
    cyc = t + 1_800_000
    d, n = parity.run_one(rom, cyc, 0x00, 1, OUT / "rtl", quiet=True, emu_out=out, board=spec,
                          pad_seq=[(t, P_A), (t + 300_000, 0)])
    e = out[0] if out else None
    ok = e is not None and e.board.reg_read(0xFFE1) == 2 and e.mem[0x303] == 4
    check(f"RTL: power-on, OWL's launcher ({t / 8000:.0f} ms), A on Arcade, Ten 85 starting: traces identical to the "
          f"emulator ({n:,} lines, {cyc / 1e6:.1f} M cycles)", d == 0 and ok, f"{d} differences")


def main():
    print("--- 1. the images")
    test_images()
    print("--- 2. the logo and the chime")
    test_logo()
    print("--- 3. the boot decision")
    test_decisions()
    print("--- 4. the launcher")
    test_launcher()
    if not QUICK:
        print("--- 5. RTL = emulator")
        test_rtl()
    print(f"\n{'ALL PASS' if fails == 0 else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
