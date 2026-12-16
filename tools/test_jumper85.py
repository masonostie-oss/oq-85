#!/usr/bin/env python3
"""Check the Jumper 85 greybox cart (build/jumper85/jumper85.owp) the way OWL runs it: on the Station board with the
system ROM, OWL's board ROM and a memory card with a profile, the cart in the top slot.

  * the cart: kind 3, one bank of save memory, checksums good, the code fits the window, the start copy in slot A
  * the level as built: every checkpoint and the door stand on ground; enemies on the map
  * a new save chip: the title says PRESS A; A starts at the level's start (GET READY, then play) and saves the run
  * the feel: standing still on the ground, running right moves the camera and streams new columns into the map
    (the map always matches the level where it shows), a jump leaves the ground and comes back down
  * a bot plays the whole level with the pad (run, jump at gaps, walls, spikes and enemies, wait for sparks): every
    checkpoint is saved on the chip as it is reached, and it reaches the door (LEVEL CLEAR, the save counts the clear)
  * a fall into a pit counts a death, saves it, and puts the tech back at the checkpoint
  * holding the OWL button in the middle of play leaves the game (OWL's launcher); the next start offers CONTINUE at
    the saved checkpoint with the deaths kept
  * the system volume: 0 in Settings turns the game's master volume off, 5 gives the volume it was tuned at
  * a damaged save counts as none
Run: python3 tools/test_jumper85.py      (a few minutes with the fast core)
"""
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("tools", "emu", "asm", "app"):
    sys.path.insert(0, str(ROOT / _p))
import test_owl as TO      # noqa: E402
import build_jumper85      # noqa: E402
import owp                 # noqa: E402
sys.path.insert(0, str(ROOT / "games" / "jumper85"))
import gen_assets as GA    # noqa: E402

fails = 0
PATH, LABELS, COMP = build_jumper85.build()
IMG = PATH.read_bytes()
LEVEL = (ROOT / "games" / "jumper85" / "build" / "level.bin").read_bytes()
COLS = GA.LV_COLS
TCLASS = [1 if i in GA.TCLASS_SOLID else 2 if i in GA.TCLASS_HAZARD else 0 for i in range(256)]
L = GA.build_level()
ST_TITLE, ST_PLAY, ST_DYING, ST_CLEAR, ST_READY = 1, 2, 3, 4, 5
P_UP, P_DOWN, P_LEFT, P_RIGHT, P_A, P_B = 1, 2, 4, 8, 16, 32


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        fails += 1


def var(name):
    return COMP.vars[name].zp_addr, COMP.vars[name].vtype


def arr(name):
    return COMP.arrays[name].base


def record(live=0, cp=0, deaths=0, clears=0, best=0xFFFF, secs=0):
    r = bytearray(32)
    r[0:4] = b"J85\x01"
    r[4], r[5] = live, cp
    struct.pack_into("<H", r, 6, deaths)
    r[8] = clears
    struct.pack_into("<H", r, 9, best)
    struct.pack_into("<H", r, 11, secs)
    r[31] = (0xA5 + sum(r[:31])) & 0xFF
    return r


def tile_class(x, y):
    if y < 0 or y >= 200:
        return 0
    c = x >> 3
    if c >= COLS or x < 0:
        return 1
    return TCLASS[LEVEL[c * 25 + (y >> 3)]]


class Cart:
    def __init__(self, save=None, held_a=True):
        self.rom_len = struct.unpack_from("<H", IMG, 8)[0] * owp.BANK
        ram = bytearray(owp.BANK) if save is None else bytearray(save) + bytearray(owp.BANK - len(save))
        cart = bytearray(IMG[:self.rom_len]) + ram
        spec = TO.board(side=TO.profile_card(), setup=0x07)
        spec.top, spec.top_ram = cart, self.rom_len
        self.b = TO.Box(spec, pad=16 if held_a else 0)
        if held_a:
            self.b.until(lambda b: 0x8100 <= b.e.pc < 0xC000, 300)
            self.b.e.pad_in = 0
        else:
            self.b.until(lambda b: b.in_launcher(4), 120)
            self.b.keys("A")
        self.b.until(lambda b: 0x8100 <= b.e.pc < 0xC000, 200)

    def v(self, name):
        a, t = var(name)
        m = self.b.m
        if t in ("u8", "i8"):
            x = m[a]
            return x - 256 if t == "i8" and x >= 128 else x
        x = m[a] | (m[a + 1] << 8)
        return x - 65536 if t == "i16" and x >= 32768 else x

    def rec(self):
        d = self.b.bd.top.data
        return bytes(d[self.rom_len:self.rom_len + 32])

    def state(self):
        return self.v("state")

    def wait_state(self, s, most=600):
        return self.b.until(lambda b: self.state() == s, most)

    def map_matches(self):
        """Every map column the screen shows holds its level column (rows 0-24)."""
        cam = self.v("cam")
        m = self.b.m
        bad = []
        for c in range(cam >> 3, min(COLS, (cam >> 3) + 51)):
            for r in range(25):
                if m[0x7000 + r * 64 + (c & 63)] != LEVEL[c * 25 + r]:
                    bad.append((c, r))
        return bad

    def foes(self):
        m = self.b.m
        out = []
        fx, fy, fk, fd = arr("fx"), arr("fy"), arr("fk"), arr("fd")
        for i in range(len(L.foes)):
            out.append((m[fx + 2 * i] | (m[fx + 2 * i + 1] << 8), m[fy + i], m[fk + i], m[fd + i]))
        return out


# ---------------------------------------------------------------- the bot
def bot_pad(c: Cart, mem: dict) -> int:
    """One frame of input: run right with B; jump at gaps, walls, spikes and walkers; wait under sparks."""
    px, py, vy, ground = c.v("px"), c.v("py"), c.v("vy"), c.v("ground")
    pad = P_RIGHT | P_B
    if not ground:
        mem["was_a"] = False
        if vy < 0 and mem.get("hold"):         # hold A on the way up (the full jump), let go at the top
            pad |= P_A
        else:
            mem["hold"] = False
        return pad
    feet = py + 14
    front = px + 10
    jump = False
    for d in range(2, 18):                       # a gap close ahead
        if tile_class(front + d, feet) != 1 and tile_class(front + d, feet + 8) != 1:
            jump = d <= 6
            break
    for d in range(0, 14):                       # a wall or a step
        if tile_class(front + d, py + 7) == 1 or tile_class(front + d, py + 12) == 1:
            jump = True
    for d in range(0, 14):                       # spikes
        if tile_class(front + d, feet - 2) == 2:
            jump = True
    ceiling = any(tile_class(x, y) == 1 for x in range(px, px + 24, 4) for y in range(py - 40, py, 4))
    for fx, fy, fk, fd in c.foes():
        if fk == 1 and -4 <= fx - front <= 36 and abs((fy + 16) - feet) < 12:
            if ceiling:
                pad = P_LEFT | P_B          # no room to jump over it here: back off
            else:
                jump = True
        if fk == 2 and -16 <= fx - px <= 110 and mem.get("go") != fx:
            # a spark ahead: stand back about 100 px, and set off when it turns at the bottom of its run (it is
            # back at the top by the time the tech jumps under it... over the gap below it)
            top = [f[1] for f in L.foes if f[0] == fx][0]
            back_ok = px > fx - 100 and tile_class(px - 4, feet) == 1    # room to back off (no pit behind)
            if fd == 1 and fy <= top + 30 and (not back_ok or px <= fx - 90):
                mem["go"] = fx
            else:
                pad = P_LEFT if back_ok else 0
                jump = False
    if jump and pad & P_RIGHT and not mem.get("was_a"):
        pad |= P_A
        mem["hold"] = True
        mem["was_a"] = True
    else:
        mem["was_a"] = False
    return pad


def play_bot(c: Cart, most=12000):
    """Drive the pad until the level is clear (or most frames)."""
    mem = {}
    cps = []
    deaths_at = []
    for f in range(most):
        s = c.state()
        if s == ST_CLEAR:
            return True, cps, deaths_at, f
        if s == ST_PLAY:
            c.b.e.pad_in = bot_pad(c, mem)
        else:
            c.b.e.pad_in = 0
            mem = {}
        before = c.v("cp")
        d0 = c.v("deaths")
        c.b.frames(1)
        if c.v("cp") != before:
            cps.append((c.v("cp"), c.rec()))
        if c.v("deaths") != d0:
            deaths_at.append((c.v("cp"), c.v("px")))
    return False, cps, deaths_at, most


def main():
    TO.check  # noqa: B018  (test_owl's own checks are not run here)
    check("the cart is kind 3 with one bank of save memory, checksums good",
          IMG[5] == 3 and IMG[0x0A] == 1 and not owp.check(IMG), str(owp.check(IMG)))
    check(f"the code fits the window (ends ${LABELS['_code_end']:04X}) and the start copy runs from slot A",
          LABELS["_code_end"] <= 0xC000 and LABELS["jumper_copied"] < 0xA000)
    ok = all(tile_class(x + 4, y) == 1 and tile_class(x + 4, y - 1) == 0 for x, y in L.cps) \
        and tile_class(L.goal[0] + 8, L.goal[1]) == 1
    check("the level: the start, every checkpoint and the door stand on ground with room above", ok)

    # a new chip: the title, a new run
    c = Cart()
    check("a new save chip: the title says PRESS A (no Continue)",
          c.wait_state(ST_TITLE) and c.b.has("PRESS A") and not c.b.has("CONTINUE"), c.b.screen())
    c.b.keys("A")
    check("A: GET READY for level 1, and the new run is saved (no checkpoint yet, no deaths)",
          c.wait_state(ST_READY, 60) and c.b.has("LEVEL 1") and c.rec() == record(live=1), c.rec().hex())
    check("then play starts", c.wait_state(ST_PLAY, 200))
    c.b.frames(10)
    y0 = c.v("py")
    check("standing still: on the ground (feet on the ground's top, y 168)", c.v("ground") == 1 and y0 + 14 == 168,
          f"py {y0} ground {c.v('ground')}")
    check("the map shows the level", not c.map_matches(), str(c.map_matches()[:5]))
    c.b.e.pad_in = P_A
    c.b.frames(3)
    c.b.e.pad_in = 0
    up = c.v("py") < y0 and c.v("ground") == 0
    c.b.frames(60)
    check("A jumps (the tech leaves the ground) and lands again", up and c.v("ground") == 1 and c.v("py") == y0)

    # the bot plays the level
    c = Cart(save=record(live=1, cp=0))
    c.wait_state(ST_TITLE)
    c.b.keys("A")
    done, cps, deaths_at, frames = play_bot(c)
    check(f"a bot plays the whole level with the pad and reaches the door ({frames} frames, "
          f"{len(deaths_at)} deaths)", done, f"deaths at {deaths_at[:12]}, cp {c.v('cp')} px {c.v('px')}")
    check("each checkpoint was saved on the chip as it was reached (1, 2, 3)",
          [n for n, r in cps] == [1, 2, 3] and all(r[4] == 1 and r[5] == n for n, r in cps),
          str([(n, r[:8].hex()) for n, r in cps]))
    if done:
        c.b.until(lambda b: b.has("PRESS A"), 200)
        c.b.frames(35)                          # the screen holds 30 frames before it takes a press
        r = c.rec()
        check("LEVEL CLEAR: the screen says so, and the save counts the clear and the fewest deaths (no run going on)",
              c.b.has("LEVEL CLEAR") and r[4] == 0 and r[8] == 1 and struct.unpack_from("<H", r, 9)[0] == len(deaths_at),
              r.hex() + "\n" + c.b.screen())
        c.b.keys("A")
        check("A: back to the title, CLEARED 1 shown", c.wait_state(ST_TITLE, 100) and c.b.has("CLEARED 1"),
              c.b.screen())

    # a fall: start at checkpoint 1 (just before a gap) and walk into the pit
    c = Cart(save=record(live=1, cp=1, deaths=4))
    c.wait_state(ST_TITLE)
    check("a saved run: the title offers CONTINUE at checkpoint 1 and NEW GAME",
          c.b.has("CONTINUE") and c.b.has("CHECKPOINT 1") and c.b.has("NEW GAME"), c.b.screen())
    c.b.keys("A")
    check("Continue: GET READY at checkpoint 1 with the deaths kept (4)",
          c.wait_state(ST_READY, 60) and c.b.has("CHECKPOINT 1") and c.b.has("DEATHS 4"), c.b.screen())
    c.wait_state(ST_PLAY, 200)
    check("the tech starts at checkpoint 1", abs(c.v("px") - (L.cps[1][0] + 3)) <= 1, str(c.v("px")))
    c.b.e.pad_in = P_LEFT                        # back off the ledge before checkpoint 1? walk right into spikes
    c.b.e.pad_in = P_RIGHT
    died = c.wait_state(ST_DYING, 300)
    r = c.rec()
    check("walking into the spikes after checkpoint 1: a death, saved (5 deaths, still at checkpoint 1)",
          died and r[4] == 1 and r[5] == 1 and struct.unpack_from("<H", r, 6)[0] == 5, r.hex())
    c.b.e.pad_in = 0
    check("then GET READY again at checkpoint 1", c.wait_state(ST_READY, 200) and c.b.has("DEATHS 5"), c.b.screen())

    # the OWL button mid-play
    c = Cart(save=record(live=1, cp=2, deaths=7))
    c.wait_state(ST_TITLE)
    c.b.keys("A")
    c.wait_state(ST_PLAY, 200)
    c.b.e.pad_in = P_RIGHT
    c.b.frames(20)
    c.b.e.pad_in = 0
    c.b.hold_owl(25)
    check("holding the OWL button in the middle of play leaves the game: OWL's launcher",
          c.b.until(lambda b: b.in_launcher(), 120), c.b.screen())
    check("the save still holds the run at checkpoint 2 with 7 deaths", c.rec()[4:8] == bytes([1, 2, 7, 0]),
          c.rec().hex())

    # a damaged save
    bad = record(live=1, cp=2, deaths=7)
    bad[6] ^= 1
    c = Cart(save=bad)
    check("a save whose check byte does not fit counts as none: PRESS A",
          c.wait_state(ST_TITLE) and c.b.has("PRESS A") and not c.b.has("CONTINUE"), c.b.screen())

    # the system volume (the reference emulator shows the sound chip's registers)
    fast, TO.FAST = TO.FAST, False
    for vol, want in ((5, 0xCF), (0, 0x00)):
        c = Cart()
        c.b.m[0x0213] = vol
        c.wait_state(ST_TITLE, 100)
        c.b.keys("A")
        c.wait_state(ST_READY, 60)
        c.b.frames(2)
        got = c.b.e.psg_ctrl[15]
        check(f"system volume {vol}: the game's master volume register is ${want:02X}", got == want, f"${got:02X}")
    TO.FAST = fast

    print("\nALL PASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
