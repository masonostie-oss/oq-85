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
Ten 85 1.1 (decision 80): the record is version 2, kept twice (saves 0 and 1, written in turn) with two running sums and
a write number; the newer good copy is used.
  * a power cut during a save: the write is stopped after every byte it changes, and each chip boots to the old match
    or the new one, never to nothing
  * one copy damaged (either one), the write number wrapping round, a write-protected cart (writes refused): the other
    or old copy is used and stays whole
  * a Ten 85 1.0 save (version 1) is carried over, and stays on the chip until a version 2 copy is written
  * a round nobody wins does not count toward Arcade's score or the best win
Run: python3 tests/test_ten85_cart.py      (about 2 minutes with the fast core)
"""
import json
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


def record(np=4, lvl=(3, 0, 1, 2), played=0, won=0, best=0, live=0, scores=(0, 0, 0, 0), rnd=1, done=0, starter=0, felt=0,
           tro=0, back=0, n=1, ver=2):
    """A save record as Ten 85 writes it.  ver 2 (1.1): two running sums over bytes 0-29 at 30 and 31, write number n at
    24, trophies at 13, the comeback flag at 15.  ver 1 (1.0): one sum over bytes 0-30 at 31."""
    r = bytearray(32)
    r[0:4] = b"T85" + bytes([ver])
    r[4] = np
    r[5:9] = bytes(lvl)
    r[9] = felt
    r[10], r[11], r[12] = played, won, best
    r[16] = live
    r[17:21] = bytes(scores)
    r[21], r[22], r[23] = rnd, done, starter
    if ver == 1:
        r[31] = (0xA5 + sum(r[:31])) & 0xFF
        return r
    r[13], r[15], r[24] = tro, back, n
    a, b = 0xA5, 0x5A
    for x in r[:30]:
        a = (a + x) & 0xFF
        b = (b + a) & 0xFF
    r[30], r[31] = a, b
    return r


def good(r) -> bool:
    return len(r) == 32 and r == record_like(r)


def record_like(r):
    """r with its sums made right (so good(r) says whether they were)."""
    x = bytearray(r)
    a, b = 0xA5, 0x5A
    for v in x[:30]:
        a = (a + v) & 0xFF
        b = (b + a) & 0xFF
    x[30], x[31] = a, b
    return x


def chip(s0=None, s1=None) -> bytes:
    """The cart's save memory: save 0 at 0, save 1 at 512 (the kit's layout for a kind 3 cart)."""
    m = bytearray(owp.BANK)
    if s0 is not None:
        m[0:32] = s0
    if s1 is not None:
        m[512:544] = s1
    return bytes(m)


class Cart:
    """One power-on with the Ten 85 cart in a slot; the cart's ROM and its save memory (one bank after the ROM banks)."""

    sym = None

    def __init__(self, image, save=None, slot="top", setup=0x07, held_a=False, wp=False, go=True):
        self.rom_len = struct.unpack_from("<H", image, 8)[0] * owp.BANK
        ram = bytearray(owp.BANK) if save is None else bytearray(save)
        cart = bytearray(image[:self.rom_len]) + ram
        if slot == "top":
            spec = TO.board(side=TO.profile_card(), setup=setup)
            spec.top, spec.top_ram = cart, self.rom_len
            if wp:
                spec.pins |= 8                       # the top cart's write-protect line: every write is refused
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
        if go:
            self.b.until(lambda b: 0x8100 <= b.e.pc < 0xC000, 200)

    def save_ram(self) -> bytes:
        data = self.b.bd.top.data if self.slot == "top" else self.b.bd.side.data
        return bytes(data[self.rom_len:self.rom_len + owp.BANK])

    def copy(self, k) -> bytes:
        return self.save_ram()[k * 512:k * 512 + 32]

    def rec(self) -> bytes:
        """The newer good copy (the one the game uses), else save 0 as it is."""
        a, b = self.copy(0), self.copy(1)
        ga, gb = good(a) and a[3] == 2, good(b) and b[3] == 2
        if gb and (not ga or ((b[24] - a[24]) & 0x80) == 0):
            return b
        return a

    def sv(self) -> bytes:
        """The game's own record in RAM (what it loaded)."""
        a = self.sym["arrays"]["sv"]["addr"]
        return bytes(self.b.m[a:a + 32])

    def corner(self):
        """The colour of the top-left pixel (always felt in Ten 85) as RGB888."""
        w, h, fb = self.b.e.render_frame()
        return fb[0]

    def wait_text(self, s, most=400) -> bool:
        return self.b.until(lambda b: s in b.screen(), most)


def same(r, want) -> bool:
    """r is want apart from the write number (and so the sums), and its sums are right."""
    return good(r) and r[:24] == want[:24] and r[25:30] == want[25:30]


def power_cut_case(img0):
    """A Continue whose round-start save is cut off after every byte it changes.  Save 0 holds the newer copy (write
    number 6), save 1 the older (5), so the write goes to save 1; every cut-off chip must start on one whole record."""
    new0 = record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4, n=6)
    old1 = record(live=1, scores=(1, 1, 0, 1), rnd=4, done=3, starter=0, played=7, won=3, best=4, n=5)
    c = Cart(img0, save=chip(new0, old1))
    c.wait_text("CONTINUE")
    snaps, last = [], c.copy(1)
    c.b.e.pad_in = TO.KEYS["A"]
    steps, quiet = 0, 0
    while steps < 3_000_000:
        c.b.e.run(max_cycles=64, max_instr=1)
        steps += 1
        if steps == 400_000:
            c.b.e.pad_in = 0
        now = c.copy(1)
        if now != last:
            snaps.append(now)
            last, quiet = now, 0
        elif snaps:
            quiet += 1
            if quiet > 20_000:
                break
    final = record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4, n=7)
    check("power cut: the round-start save goes to the older copy (save 1) and ends as the new record (write number 7); "
          "save 0 untouched", snaps and snaps[-1] == final and c.copy(0) == new0, f"{len(snaps)} changes")
    # the copy runs in order, so a cut leaves the first k bytes new and the rest old: every k, and what the run showed
    cuts = [bytes(final[:k] + old1[k:]) for k in range(33)] + snaps
    bad = []
    for k, cut in enumerate(cuts):
        d = Cart(img0, save=chip(new0, cut))
        ok = d.wait_text("CONTINUE") and "WON 3 OF 7" in d.b.screen()
        got = d.sv()
        if not ok or not (got == new0 or got == final):
            bad.append((k, got.hex()))
    check(f"power cut: each of the {len(cuts)} chips (the write cut after 0 to 32 bytes, and as the run left it) starts on "
          "a whole record, the old one or the new one: CONTINUE, WON 3 OF 7", not bad, str(bad[:3]))


def void_round_case(img0):
    """A round that ends with both piles empty (nobody wins it) moves the round on but not the rounds Arcade counts."""
    c = Cart(img0, save=chip(record(live=1, scores=(1, 1, 0, 0), rnd=5, done=4, starter=1, played=2, won=1, best=5)))
    c.wait_text("CONTINUE")
    at = c.sym["addr"]["play_one_round"]
    dn, sn = c.sym["vars"]["dn"], c.sym["vars"]["sn"]
    c.b.e.pad_in = TO.KEYS["A"]
    steps = 0
    while c.b.e.pc not in (at, at + 1) and steps < 3_000_000:      # (the fast core shows pc one on)
        c.b.e.run(max_cycles=64, max_instr=1)
        steps += 1
        if steps == 400_000:
            c.b.e.pad_in = 0
    reached = c.b.e.pc in (at, at + 1)
    c.b.e.pad_in = 0
    c.b.m[dn] = 0                                # both piles empty: the first turn finds nothing to take
    c.b.m[sn] = 0
    ok = c.b.until(lambda b: c.rec()[21] == 6, 300)
    r = c.rec()
    check("a round nobody wins (both piles empty): the next round (6) is saved with the rounds that count still 4, "
          "scores as they were", reached and ok and r[22] == 4 and r[17:21] == bytes((1, 1, 0, 0)), r.hex())


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    norm, _ = build_ten85.build_owl(OUT, name="ten85")
    quick, _ = build_ten85.build_owl(OUT, name="ten85_pace0", pace=0)
    Cart.sym = json.loads((OUT / "ten85_pace0.map.json").read_text())
    img, img0 = norm.read_bytes(), quick.read_bytes()
    check("the cart is kind 3 with one bank of save memory after its ROM banks, checksums good",
          img[5] == 3 and img[0x0A] == 1 and not owp.check(img), str(owp.check(img)))
    check("both builds have the same RAM layout (the tests read the pace 0 build's map)",
          json.loads((OUT / "ten85.map.json").read_text())["arrays"] == Cart.sym["arrays"])

    # a new save chip: the plain title
    c = Cart(img)
    check("a new save chip: the title says PRESS A (no Continue), no stats line, SELECT RULES",
          c.wait_text("PRESS A") and "CONTINUE" not in c.b.screen() and "WON" not in c.b.screen()
          and "SELECT RULES" in c.b.screen(), c.b.screen())
    c.b.keys("A")
    ok = c.wait_text("PLAYERS")
    c.b.keys("A")
    ok = ok and c.wait_text("YOUR TURN", 600)
    check("starting a match writes save 0 on the cart's chip: T85 version 2, 4 players, the seats, a match going on, "
          "round 1, scores 0, write number 1, both sums; save 1 still empty",
          ok and c.copy(0) == record(live=1) and c.copy(1) == bytes(32), c.copy(0).hex())
    check("the button hints under the piles: A TAKE and START MENU", "A TAKE" in c.b.text(22) and "START MENU" in c.b.text(23),
          c.b.screen())
    c.b.keys("ST")
    check("Start opens the menu: RESUME, RULES, TROPHIES, BACK TO OWL", c.wait_text("BACK TO OWL", 60)
          and all(w in c.b.screen() for w in ("RESUME", "RULES", "TROPHIES")), c.b.screen())
    c.b.keys("D A")
    check("RULES opens the book on its first page (HOW TO PLAY, page 1/5)", c.wait_text("HOW TO PLAY", 60)
          and "1/5" in c.b.text(23), c.b.screen())
    c.b.keys("R R R R R")
    check("right turns the pages up to the last: the trophies (page 5/5), none won yet",
          "TROPHIES" in c.b.text(2) and "5/5" in c.b.text(23) and "FIRST WIN" in c.b.screen(), c.b.screen())
    c.b.keys("B")
    check("B closes the book: back on the menu", c.wait_text("RESUME", 60) and "HOW TO PLAY" not in c.b.screen())
    c.b.keys("U A")
    check("RESUME: the table as it was (YOUR TURN, the hints), the save not written again",
          c.wait_text("YOUR TURN", 60) and "START MENU" in c.b.text(23) and c.copy(1) == bytes(32), c.b.screen())
    c.b.keys("A", after=2)                       # take the draw pile's card: the turn plays out (beats, then the bots)
    c.b.frames(10)                               # inside the beats now (the card in hand is held 24 frames)
    still = 0x8100 <= c.b.e.pc < 0xC000 and "IN HAND" in c.b.screen()
    c.b.hold_owl(25)
    check("holding the OWL button while the turn plays out (not waiting for a button) leaves the game: OWL's launcher",
          still and c.b.until(lambda b: b.in_launcher(), 120), c.b.screen())
    c = Cart(img)
    c.wait_text("PRESS A")
    c.b.keys("SEL")
    check("Select on the title opens the rules", c.wait_text("HOW TO PLAY", 60), c.b.screen())
    c.b.keys("B")
    check("B: back to the title", c.wait_text("PRESS A", 60) and "HOW TO PLAY" not in c.b.screen())
    c.b.keys("A")
    c.wait_text("PLAYERS")
    c.b.keys("A")
    c.wait_text("YOUR TURN", 600)
    c.b.keys("ST")
    c.wait_text("BACK TO OWL", 60)
    c.b.keys("D D D A")
    check("BACK TO OWL on the menu leaves the game (the match was saved when the round began)",
          c.b.until(lambda b: b.in_launcher(), 120) and c.rec()[16] == 1, c.b.screen())

    # Continue
    saved = record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4, n=3)
    c = Cart(img, save=chip(saved))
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
    check("the continued match is saved again when the round begins, into the other copy (save 1, write number 4); "
          "save 0 is kept as it was", c.copy(1) == record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1,
                                                         played=7, won=3, best=4, n=4) and c.copy(0) == saved,
          c.copy(1).hex())

    # New match from a saved one, and the players chosen last time
    c = Cart(img, save=chip(record(np=2, lvl=(3, 2, 1, 2), live=1, scores=(1, 2, 0, 0), rnd=4, done=3)))
    c.wait_text("CONTINUE")
    c.b.keys("D A")
    check("New match: the setup screen with the players chosen last time (2 players, BOT 1 HARD)",
          c.wait_text("PLAYERS") and "2" in c.b.text(8, 30) and "HARD" in c.b.text(10), c.b.screen())

    # table colors (decision 70): unlocked by matches won against bots (1 blue, 5 red, 10 purple), chosen in setup
    felt = lambda n: oq85_emu.rgb222_to_rgb888(build_ten85_art.FELTS[n][0])
    c = Cart(img, save=chip(record(won=5, played=9, felt=2)))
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
    check("the color is saved with the match (byte 9 = 1), the table stays blue, and the players' change "
          "(3 players) is kept with it", ok and c.rec()[9] == 1 and c.rec()[4] == 3 and c.corner() == felt(1), c.rec().hex())
    c = Cart(img, save=chip(record(won=0, played=2, felt=3)))
    c.wait_text("PRESS A")
    c.b.keys("A")
    c.wait_text("PLAYERS")
    check("a color that is not unlocked (no wins) falls back to green, and setup has no TABLE row",
          c.corner() == felt(0) and "TABLE" not in c.b.screen(), c.b.screen())

    # damaged copies, and which copy is newer
    bad = record(live=1, played=7, won=3)
    bad[12] ^= 1
    c = Cart(img, save=chip(bad))
    check("a save whose sums do not fit counts as none: PRESS A, no stats",
          c.wait_text("PRESS A") and "CONTINUE" not in c.b.screen() and "WON" not in c.b.screen(), c.b.screen())
    swap = record(live=1, played=7, won=3)
    swap[10], swap[11] = swap[11], swap[10]
    c = Cart(img, save=chip(swap))
    check("two bytes swapped (played and won) are caught too (the second sum)",
          c.wait_text("PRESS A") and "WON" not in c.b.screen(), c.b.screen())
    older = record(live=1, played=6, won=2, n=8)
    c = Cart(img, save=chip(bad, older))
    check("save 0 damaged, save 1 good but older: save 1 is used (WON 2 OF 6)",
          c.wait_text("CONTINUE") and "WON 2 OF 6" in c.b.screen() and c.sv() == older, c.b.screen())
    newer = record(live=1, played=9, won=4, n=9)
    bad1 = bytearray(newer)
    bad1[30] ^= 0x40
    c = Cart(img, save=chip(older, bad1))
    check("save 1 newer but damaged: save 0 is used (WON 2 OF 6)",
          c.wait_text("CONTINUE") and "WON 2 OF 6" in c.b.screen(), c.b.screen())
    c = Cart(img, save=chip(record(live=1, played=9, won=4, n=0), record(live=1, played=6, won=2, n=255)))
    check("the write number wraps round: 0 is newer than 255 (WON 4 OF 9 from save 0)",
          c.wait_text("CONTINUE") and "WON 4 OF 9" in c.b.screen(), c.b.screen())

    # a write-protected cart: every write is refused, the old save stays whole
    keep = record(live=1, scores=(2, 1, 0, 1), rnd=5, done=4, starter=1, played=7, won=3, best=4, n=3)
    c = Cart(img0, save=chip(keep), wp=True)
    c.wait_text("CONTINUE")
    c.b.keys("A")
    ok = c.b.until(lambda b: "YOUR TURN" in b.screen(), 2400)
    for _ in range(6):
        c.b.press(TO.KEYS["A"], hold=2, after=4)
    check("a write-protected cart (writes refused): the game plays on, and the chip still holds the old save, whole, "
          "in save 0 with save 1 empty", ok and c.copy(0) == keep and c.copy(1) == bytes(32), c.save_ram()[:4].hex())

    # Ten 85 1.0's save (version 1)
    v1 = record(live=1, scores=(1, 0, 2, 0), rnd=4, done=3, starter=2, played=5, won=2, best=6, ver=1)
    c = Cart(img, save=chip(v1))
    check("a Ten 85 1.0 save: CONTINUE and WON 2 OF 5 from it", c.wait_text("CONTINUE") and "WON 2 OF 5" in c.b.screen(),
          c.b.screen())
    c.b.keys("A")
    c.b.until(lambda b: "YOUR TURN" in b.screen(), 2400)
    want = record(live=1, scores=(1, 0, 2, 0), rnd=4, done=3, starter=2, played=5, won=2, best=0, n=1)
    check("the 1.0 save carried over: version 2 in save 1 (the best win reset: 1.0 counted rounds nobody won), the "
          "1.0 record still in save 0", c.copy(1) == want and c.copy(0) == v1, c.copy(1).hex())

    power_cut_case(img0)
    void_round_case(img0)

    # a whole match to the end (pace 0): A on every question takes the draw pile and puts wilds in the first slot
    c = Cart(img0, save=chip(record(live=1, scores=(2, 0, 0, 0), rnd=9, done=8, played=7, won=4, best=4)))
    c.wait_text("CONTINUE")
    c.b.keys("A")
    end = ""
    for _ in range(600):
        c.b.press(TO.KEYS["A"], hold=2, after=4)
        s = c.b.screen()
        if "REMATCH" in s:
            end = s
            break
    r = c.rec()
    won = "YOU WIN" in end
    want = record(live=0, scores=tuple(r[17:21]), rnd=r[21], done=r[22], starter=r[23], played=8, won=5 if won else 4,
                  best=min(4, r[22]) if won else 4, tro=r[13], back=r[15])
    check("a whole match to the end: the save says no match is going on and the stats count it, the winner alone at the top with 3 or more (a tie at 3 plays on) (played 8, won "
          + ("5" if won else "4") + ")", bool(end) and same(r, want) and max(r[17:21]) >= 3 and list(r[17:21]).count(max(r[17:21])) == 1, r.hex() + "\n" + end)
    check("the summary page at the end: ROUND n, every player with FINISHED or how many slots to go",
          "ROUND" in end and ("FINISHED" in end) and "BOT 3" in end, end)
    check("the fifth win unlocks red: NEW TABLE IN SETUP (only on a win)", ("NEW TABLE IN SETUP" in end) == won, end)
    check("a win against bots earns FIRST WIN (trophy bit 0), named on the page", (not won) or (r[13] & 1 and
          "NEW TROPHY: FIRST WIN" in end), end)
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
          ok and c.copy(0) == record(live=1), c.copy(0).hex())

    print("\nALL PASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
