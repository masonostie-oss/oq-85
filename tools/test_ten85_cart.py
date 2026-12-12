#!/usr/bin/env python3
"""Check the Ten 85 game cart (build/owl/ten85.owp) the way OWL runs it: on the Station board, with the system ROM, OWL's
board ROM and a memory card with a profile, the cart in the top slot (decisions 60 and 69).

  * the cart is kind 3 with one bank of save memory (the save chip); a new chip gives the plain title (PRESS A)
  * starting a match writes save 0 on the chip: "T85", the players, a match going on, round 1
  * holding the OWL button leaves the game during a turn that is not waiting for a button (the frame wait watches it)
  * the next start offers CONTINUE and NEW MATCH; Continue brings the saved scores, round and players back
  * WON n OF m from the stats; a damaged save counts as none
  * a whole match played to the end (pace 0 build): the save says no match is going on, the stats count it
  * the system volume: 0 in Settings turns the game's master volume off, 5 gives the volume it was tuned at
  * the same cart in the side slot, with no memory card: the save still goes to the cart's own chip
Run: python3 tools/test_ten85_cart.py      (about 2 minutes with the fast core)
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm", "app"):
    sys.path.insert(0, str(ROOT / _p))
import test_owl as TO      # noqa: E402  (builds OWL and the system ROM into build/owl_test)
import build_ten85         # noqa: E402
import oq85_emu            # noqa: E402
sys.path.insert(0, str(ROOT / "games" / "ten85" / "art"))
import gen_art as build_ten85_art   # noqa: E402  (FELTS: the table colors)
import owp                 # noqa: E402

fails = 0
OUT = ROOT / "build" / "ten85_cart_test"


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        fails += 1


def record(np=4, lvl=(3, 0, 1, 2), played=0, won=0, best=0, live=0, scores=(0, 0, 0, 0), rnd=1, done=0, starter=0, felt=0):
    r = bytearray(32)
    r[0:4] = b"T85\x01"
    r[4] = np
    r[5:9] = bytes(lvl)
    r[9] = felt
    r[10], r[11], r[12] = played, won, best
    r[16] = live
    r[17:21] = bytes(scores)
    r[21], r[22], r[23] = rnd, done, starter
    r[31] = (0xA5 + sum(r[:31])) & 0xFF
    return r


class Cart:
    """One power-on with the Ten 85 cart in a slot; the cart's ROM and its save memory (one bank after the ROM banks)."""

    def __init__(self, image, save=None, slot="top", setup=0x07, held_a=False):
        self.rom_len = struct.unpack_from("<H", image, 8)[0] * owp.BANK
        ram = bytearray(owp.BANK) if save is None else bytearray(save)
        cart = bytearray(image[:self.rom_len]) + ram
        if slot == "top":
            spec = TO.board(side=TO.profile_card(), setup=setup)
            spec.top, spec.top_ram = cart, self.rom_len
        else:
            spec = TO.board(side=bytes(cart), setup=setup, pins=0x01)    # the main slot empty: OWL starts the side game
            spec.side_ram = self.rom_len
        self.b = TO.Box(spec, pad=16 if held_a else 0)
        self.slot = slot
        if held_a:                                   # A held at power-on: OWL starts the cart straight away (no logo)
            self.b.until(lambda b: 0x8100 <= b.e.pc < 0xC000, 300)
            self.b.e.pad_in = 0
        elif slot == "top":
            self.b.until(lambda b: b.in_launcher(4), 120)
            self.b.keys("A")                     # the cursor starts on Cart: play the top cart
        self.b.until(lambda b: 0x8100 <= b.e.pc < 0xC000, 200)

    def save_ram(self) -> bytes:
        data = self.b.bd.top.data if self.slot == "top" else self.b.bd.side.data
        return bytes(data[self.rom_len:self.rom_len + owp.BANK])

    def rec(self) -> bytes:
        return self.save_ram()[:32]

    def corner(self):
        """The colour of the top-left pixel (always felt in Ten 85) as RGB888."""
        w, h, fb = self.b.e.render_frame()
        return fb[0]

    def wait_text(self, s, most=400) -> bool:
        return self.b.until(lambda b: s in b.screen(), most)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    norm, _ = build_ten85.build_owl(OUT, name="ten85")
    quick, _ = build_ten85.build_owl(OUT, name="ten85_pace0", pace=0)
    img, img0 = norm.read_bytes(), quick.read_bytes()
    check("the cart is kind 3 with one bank of save memory after its ROM banks, checksums good",
          img[5] == 3 and img[0x0A] == 1 and not owp.check(img), str(owp.check(img)))

    # a new save chip: the plain title
    c = Cart(img)
    check("a new save chip: the title says PRESS A (no Continue), no stats line",
          c.wait_text("PRESS A") and "CONTINUE" not in c.b.screen() and "WON" not in c.b.screen(), c.b.screen())
    c.b.keys("A")
    ok = c.wait_text("PLAYERS")
    c.b.keys("A")
    ok = ok and c.wait_text("YOUR TURN", 600)
    r = c.rec()
    check("starting a match writes save 0 on the cart's chip: T85, 4 players, the seats, a match going on, round 1, "
          "scores 0, its check byte", ok and r == record(live=1), r.hex())
    c.b.keys("A", after=2)                       # take the draw pile's card: the turn plays out (beats, then the bots)
    c.b.frames(10)                               # inside the beats now (the card in hand is held 24 frames)
    still = 0x8100 <= c.b.e.pc < 0xC000 and "IN HAND" in c.b.screen()
    c.b.hold_owl(25)
    check("holding the OWL button while the turn plays out (not waiting for a button) leaves the game: OWL's launcher",
          still and c.b.until(lambda b: b.in_launcher(), 120), c.b.screen())

    # Continue
    c = Cart(img, save=record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4)
             + bytes(owp.BANK - 32))
    check("a saved match: the title offers CONTINUE and NEW MATCH, the > on CONTINUE, and WON 3 OF 7",
          c.wait_text("CONTINUE") and "NEW MATCH" in c.b.screen() and c.b.text(13, 19, 1) == ">"
          and "WON 3 OF 7" in c.b.screen(), c.b.screen())
    c.b.keys("D")
    check("down moves the > to NEW MATCH, up back to CONTINUE", c.b.text(15, 19, 1) == ">" and c.b.text(13, 19, 1) != ">")
    c.b.keys("U A")
    ok = c.b.until(lambda b: "ROUND 5" in b.screen(), 300)
    check("Continue: the table at round 5 with the saved scores (pips: 2, 1, 0, 1), no setup screen",
          ok and "PLAYERS" not in c.b.screen(), c.b.screen())
    c.b.until(lambda b: "YOUR TURN" in b.screen(), 2400)
    r = c.rec()
    check("the continued match is saved again when the round begins (round 5, the same scores and starter, stats kept)",
          r == record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4), r.hex())

    # New match from a saved one, and the players chosen last time
    c = Cart(img, save=record(np=2, lvl=(3, 2, 1, 2), live=1, scores=(1, 2, 0, 0), rnd=4, done=3) + bytes(owp.BANK - 32))
    c.wait_text("CONTINUE")
    c.b.keys("D A")
    check("New match: the setup screen with the players chosen last time (2 players, BOT 1 HARD)",
          c.wait_text("PLAYERS") and "2" in c.b.text(8, 30) and "HARD" in c.b.text(10), c.b.screen())

    # table colors (decision 70): unlocked by matches won against bots (1 blue, 5 red, 10 purple), chosen in setup
    felt = lambda n: oq85_emu.rgb222_to_rgb888(build_ten85_art.FELTS[n][0])
    c = Cart(img, save=record(won=5, played=9, felt=2) + bytes(owp.BANK - 32))
    c.wait_text("PRESS A")
    check("a saved table color: the title is on it (red, unlocked by 5 wins)", c.corner() == felt(2), str(c.corner()))
    c.b.keys("A")
    c.wait_text("PLAYERS")
    check("setup shows TABLE RED on its own row once a second color is unlocked", "TABLE" in c.b.text(16)
          and "RED" in c.b.text(16), c.b.screen())
    c.b.keys("D D D D R")
    check("down past the last seat reaches TABLE; right stops at the last color unlocked (red, purple needs 10)",
          c.b.text(16, 15, 1) == ">" and "RED" in c.b.text(16) and c.corner() == felt(2), c.b.screen())
    c.b.keys("L")
    check("left: BLUE, and the felt turns blue at once", "BLUE" in c.b.text(16) and c.corner() == felt(1), c.b.screen())
    c.b.keys("U U U U L A")
    ok = c.wait_text("YOUR TURN", 600)
    check("the color is saved with the match (save 0 byte 9 = 1), the table stays blue, and the players' change "
          "(3 players) is kept with it", ok and c.rec()[9] == 1 and c.rec()[4] == 3 and c.corner() == felt(1), c.rec().hex())
    c = Cart(img, save=record(won=0, played=2, felt=3) + bytes(owp.BANK - 32))
    c.wait_text("PRESS A")
    c.b.keys("A")
    c.wait_text("PLAYERS")
    check("a color that is not unlocked (no wins) falls back to green, and setup has no TABLE row",
          c.corner() == felt(0) and "TABLE" not in c.b.screen(), c.b.screen())

    # a damaged save
    bad = record(live=1, played=7, won=3)
    bad[12] ^= 1
    c = Cart(img, save=bad + bytes(owp.BANK - 32))
    check("a save whose check byte does not fit counts as none: PRESS A, no stats",
          c.wait_text("PRESS A") and "CONTINUE" not in c.b.screen() and "WON" not in c.b.screen(), c.b.screen())

    # a whole match to the end (pace 0): A on every question takes the draw pile and puts wilds in the first slot
    c = Cart(img0, save=record(live=1, scores=(2, 0, 0, 0), rnd=9, done=8, played=7, won=4, best=4)
             + bytes(owp.BANK - 32))
    c.wait_text("CONTINUE")
    c.b.keys("A")
    end = ""
    for _ in range(400):
        c.b.press(TO.KEYS["A"], hold=2, after=4)
        s = c.b.screen()
        if "REMATCH" in s:
            end = s
            break
    r = c.rec()
    won = "YOU WIN" in end
    want = record(live=0, scores=tuple(r[17:21]), rnd=r[21], done=r[22], starter=r[23], played=8, won=5 if won else 4,
                  best=min(4, r[22]) if won else 4)
    check("a whole match to the end: the save says no match is going on and the stats count it (played 8, won "
          + ("5" if won else "4") + ")", bool(end) and r == want and max(r[17:21]) == 3, r.hex() + "\n" + end)
    check("the fifth win unlocks red: NEW TABLE IN SETUP under the mat (only on a win)",
          ("NEW TABLE IN SETUP" in end) == won, end)
    c.b.keys("A")
    ok = c.b.until(lambda b: c.rec()[16] == 1, 200)
    check("A on the end screen (a rematch) saves the new match at round 1, scores 0, the stats kept",
          ok and c.rec()[21] == 1 and c.rec()[17:21] == bytes(4) and c.rec()[10] == 8, c.rec().hex())
    check("the new match's table has nothing left from the end screen (no NEW TABLE line)",
          c.b.until(lambda b: "ROUND 1" in b.screen(), 100) and "NEW TABLE" not in c.b.screen(), c.b.screen())

    # the system volume, read from the reference emulator's sound chip (the fast core does not show its registers)
    fast, TO.FAST = TO.FAST, False
    for vol, want in ((5, 0xCF), (7, 0xEF), (0, 0x00)):
        c = Cart(img, held_a=True)
        c.b.m[0x0213] = vol                     # the boot info block's copy of Settings' volume (decision 67)
        c.wait_text("PRESS A")
        c.b.keys("A")
        c.wait_text("PLAYERS")
        c.b.keys("A")
        c.b.frames(3)
        got = c.b.e.psg_ctrl[15]
        check(f"system volume {vol}: the game's master volume register is ${want:02X}", got == want, f"${got:02X}")
    TO.FAST = fast

    # the side slot with no memory card: the save still goes to the cart's own chip
    c = Cart(img, slot="side")
    ok = c.wait_text("PRESS A", 600)
    c.b.keys("A")
    c.wait_text("PLAYERS")
    c.b.keys("A")
    ok = ok and c.wait_text("YOUR TURN", 600)
    check("the cart in the side slot (no memory card, no profile): it starts, and save 0 is on its own chip",
          ok and c.rec() == record(live=1), c.rec().hex())

    print("\nALL PASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
