#!/usr/bin/env python3
"""Independent model of the hardware demo (demos/hwdemo/hwdemo.owsc): what it should draw and play, frame by frame.

Written from the program's intent and the chip spec, not from the emulator or the RTL:
  Demo        the demo's state step by step (ship, bouncing balls, ghosts, scroll, palette cycling, music step)
  picture()   composes the 400 x 200 frame from the tile table, the map, the sprite table and the per-line scroll and
              palette, with the sprite rules of the spec: 8 per line, the first 8 in table order; the lowest-numbered
              sprite with a pixel that is not colour 0 wins; a sprite with attr bit 7 shows only where the background
              is colour 0; x/y flips; X is 9 bits (attr bit 4)
  music_writes() / sfx_writes()  the PSG writes each step should make
Used by tools/test_hwdemo.py.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "demos" / "hwdemo"))
import gen_art as A  # noqa: E402

PAD_UP, PAD_DOWN, PAD_LEFT, PAD_RIGHT, PAD_A, PAD_B = 1, 2, 4, 8, 16, 32
TILES = A.build_tiles().t
MAP0 = A.build_map()
LEAD, BASS, DRUM = A.music_tables()


class Demo:
    """The demo's state.  step(pad) is one pass of the main loop's game logic; after it the state is what the next
    frame shows (its status bar shows frame = self.fr)."""

    def __init__(self):
        self.fr = 0
        self.scx, self.scy = 0, 0
        self.pad = self.prev = 0
        self.sx, self.sy, self.sflip = A.SHIP_X0, A.SHIP_Y0, 0
        self.g = [0, 200]
        self.balls = [dict(b) for b in A.bouncers()]
        self.pal = list(A.BASE_PAL)
        self.sfx = False                  # A was newly pressed in the last step
        self._ship(); self._ghosts(); self._bounce()        # the start code calls each once

    # the parts of a step
    def _ship(self):
        pressed = self.pad & ~self.prev & 0xFF
        if self.pad & PAD_RIGHT and self.sx < A.X_MAX:
            self.sx += 2
        if self.pad & PAD_LEFT and self.sx >= 2:
            self.sx -= 2
        if self.pad & PAD_UP and self.sy >= A.Y_MIN + 2:
            self.sy -= 2
        if self.pad & PAD_DOWN and self.sy <= A.Y_MAX - 2:
            self.sy += 2
        if pressed & PAD_B:
            self.sflip ^= 0x20
        self.sfx = bool(pressed & PAD_A)

    def _bounce(self):
        for b in self.balls:
            if not b["d"] & 1:
                b["x"] += b["dx"]
                if b["x"] >= A.X_MAX:
                    b["x"], b["d"] = A.X_MAX, b["d"] | 1
            elif b["x"] < b["dx"]:
                b["x"], b["d"] = 0, b["d"] & ~1
            else:
                b["x"] -= b["dx"]
            if not b["d"] & 2:
                b["y"] += b["dy"]
                if b["y"] >= A.Y_MAX:
                    b["y"], b["d"] = A.Y_MAX, b["d"] | 2
            elif b["y"] < A.Y_MIN + b["dy"]:
                b["y"], b["d"] = A.Y_MIN, b["d"] & ~2
            else:
                b["y"] -= b["dy"]

    def _ghosts(self):
        self.g = [(x + 1) % 400 for x in self.g]

    def step(self, pad):
        self.fr += 1
        self.prev, self.pad = self.pad, pad
        self._ship(); self._bounce(); self._ghosts()
        if self.fr % 4 == 0:
            self.pal[8:12] = self.pal[9:12] + self.pal[8:9]
        self.scx = (self.scx + 1) % 512
        t = self.fr & 63
        self.scy = 64 - t if t >= 32 else t

    def oam(self):
        """The 32 sprites as (y, x, tile, attr) with x 9 bits; attr bit 4 is folded into x."""
        s = [(240, 0, 0, 0)] * 32
        s[0] = (self.sy, self.sx, A.S_SHIP, self.sflip)
        for i in range(4):
            s[1 + i] = (A.FLIP_Y, A.FLIP_X[i], A.S_FLIP, i << 5)
        for i in range(2):
            s[5 + i] = (A.GHOST_Y[i], self.g[i], A.S_GHOST, 0x80)
        for i in range(A.ROW_N):
            s[7 + i] = (A.ROW_Y, A.ROW_X0 + A.ROW_DX * i, A.S_BALL_M + (i & 1), 0)
        for i, b in enumerate(self.balls):
            s[16 + i] = (b["y"], b["x"], b["t"], 0)
        return s


def line_sprites(oam, y):
    """The sprites the PPU keeps for line y (first 8 in table order) and whether a 9th was found."""
    hits = [i for i, (sy, _, _, _) in enumerate(oam) if (y - sy) & 255 < 8]          # REV3 R3-8: Y wraps at 256
    return hits[:8], len(hits) > 8


def overflow(oam):
    return any(line_sprites(oam, y)[1] for y in range(200))


def status_map(d: Demo, ovf_prev: int):
    """The tile map as the frame showing state d has it: the start map plus the live text."""
    m = [row[:] for row in MAP0]
    def put(c, r, ch): m[r][c] = ord(ch) - 32
    def puts(c, r, s):
        for i, ch in enumerate(s): put(c + i, r, ch)
    puts(*A.TXT_FRAME, "%04X" % d.fr)
    puts(*A.TXT_PAD, format(d.pad, "08b"))
    puts(*A.TXT_OVF, str(ovf_prev))
    puts(*A.TXT_SCX, "%03X" % d.scx)
    puts(*A.TXT_SCY, "%02X" % d.scy)
    return m


def picture(d: Demo, ovf_prev: int):
    """The frame (80,000 RGB222 values) for state d; ovf_prev = the overflow flag of the frame before it."""
    m = status_map(d, ovf_prev)
    oam = d.oam()
    pal_top = d.pal
    pal_water = A.WATER_PAL + d.pal[7:]
    out = []
    for y in range(200):
        sx, sy = (0, 0) if y < A.STATUS_LINES else (d.scx, d.scy)
        pal = pal_water if y >= A.WATER_LINE else pal_top
        keep, _ = line_sprites(oam, y)
        by = (y + sy) & 255
        row = m[(by >> 3) & 31]
        for x in range(400):
            bx = (x + sx) & 511
            bg = TILES[row[(bx >> 3) & 63]][(by & 7) * 8 + (bx & 7)]
            c = bg
            for i in keep:
                oy, ox, t, at = oam[i]
                dx = (x - ox) & 511                                             # REV3 R3-8: X wraps at 512
                if dx < 8:
                    py = (y - oy) & 255
                    if at & 0x40: py = 7 - py
                    if at & 0x20: dx = 7 - dx
                    p = TILES[t][py * 8 + dx]
                    if p:
                        if not (at & 0x80 and bg):
                            c = p
                        break
            out.append(pal[c])
    return out


def music_writes(fr):
    """PSG writes (register offset from $8000, value) of the music call made after the step that set frame = fr."""
    if fr & 7:
        return []
    k = (fr >> 3) & 31
    w = []
    if LEAD[k]:
        w += [(0x26, A.LEAD_ENV), (0x24, LEAD[k] & 255), (0x25, 0xC0 | LEAD[k] >> 8)]
    if BASS[k]:
        w += [(0x28, BASS[k] & 255), (0x29, 0x80 | BASS[k] >> 8), (0x2A, A.BASS_VOL)]
    else:
        w += [(0x2A, 0)]
    if DRUM[k]:
        rate, env = A.DRUM_SET[DRUM[k]]
        w += [(0x2B, rate), (0x2C, env), (0x2D, 0x80)]
    return w


def sfx_writes(per_hi, per_lo):
    return [(0x22, 0xF3), (0x23, 0x1B), (0x20, per_lo), (0x21, 0xC0 | per_hi)]
