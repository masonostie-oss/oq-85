#!/usr/bin/env python3
"""Jumper 85 greybox: the art, the test level and the music, made from this file.

  python3 games/jumper85/gen_assets.py [outdir]      (default: games/jumper85/build)

Outputs (generated, not committed)
  tiles.bin            8192 bytes: 256 tiles, 4 bits a pixel (32 bytes a tile, high nibble = left pixel)
  level.bin            the level, column by column: LV_COLS columns of 25 tile ids (8,000 bytes)
  _jumper_art.owsc     constants and tables the game includes: palette, tile ids, the tile classes, things in the
                       level (enemies, checkpoints, the goal), the music
  tilesheet.png        all tiles, 4x
  level.png            the whole level at 1x, with the enemies, checkpoints and the start marked

Tile ids 0-63 are the font in ASCII order from the space (tile = char - 32), so tile 0 is the empty sky and
text on the screen reads straight back as ASCII (the tests read the screen that way).

The level is drawn on a grid of 16 x 16 blocks: 160 blocks wide, 12 high.  Block row r covers tile rows 1 + 2r and
2 + 2r; tile row 0 is always sky.  The ground's top is block row 10 (tile row 21, y = 168).
"""
from __future__ import annotations

import re
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent / "lang" / "oq85_kit.owsc"

# ---------------------------------------------------------------- palette (RGB222)
def rgb(r, g, b): return (r << 4) | (g << 2) | b
PAL = [
    rgb(0, 1, 2),   # 0 sky (and see-through for sprites)
    rgb(0, 0, 0),   # 1 black (outlines)
    rgb(1, 1, 1),   # 2 dark grey
    rgb(2, 2, 2),   # 3 grey
    rgb(3, 3, 3),   # 4 white (text, the lab coat)
    rgb(3, 2, 1),   # 5 skin
    rgb(2, 1, 0),   # 6 brown (hair, shoes)
    rgb(0, 1, 3),   # 7 blue (trousers)
    rgb(3, 0, 0),   # 8 red (enemies, spikes' tips)
    rgb(3, 2, 0),   # 9 orange
    rgb(3, 3, 0),   # 10 yellow (sparks, a reached flag's star)
    rgb(0, 3, 0),   # 11 green (a reached checkpoint)
    rgb(0, 2, 0),   # 12 dark green
    rgb(0, 3, 3),   # 13 cyan (the door's light)
    rgb(1, 1, 2),   # 14 slate (far wall)
    rgb(2, 2, 3),   # 15 light slate
]
SKY, BLACK, DGREY, GREY, WHITE, SKIN, BROWN, BLUE, RED, ORANGE, YELLOW, GREEN, DGREEN, CYAN, SLATE, LSLATE = range(16)

# ---------------------------------------------------------------- tiles
class Tiles:
    def __init__(self):
        self.t: list[tuple] = []
        self.ids: dict[str, int] = {}

    def at(self, n: int, px, name: str | None = None):
        while len(self.t) < n:
            self.t.append(tuple([0] * 64))
        px = tuple(px)
        assert len(px) == 64 and all(0 <= v < 16 for v in px)
        if len(self.t) == n:
            self.t.append(px)
        else:
            self.t[n] = px
        if name:
            self.ids[name] = n
        return n

    def blob(self) -> bytes:
        out = bytearray()
        for px in self.t:
            for y in range(8):
                for x in range(0, 8, 2):
                    out.append((px[y * 8 + x] << 4) | px[y * 8 + x + 1])
        out += bytes(32 * (256 - len(self.t)))
        assert len(out) == 8192
        return bytes(out)


def grid(rows: list[str], key: dict[str, int]) -> list[list[int]]:
    return [[key[ch] for ch in row] for row in rows]


def cut(g: list[list[int]], tx: int, ty: int) -> list[int]:
    return [g[ty * 8 + y][tx * 8 + x] for y in range(8) for x in range(8)]


def kit_font() -> dict[str, list[int]]:
    src = KIT.read_text()
    rows = [[int(b[1:], 2) for b in re.findall(r"%[01]{8}", ln)]
            for ln in src.splitlines() if ln.strip().startswith(".byte") and "%" in ln]
    rows = [r for r in rows if len(r) == 8]
    assert len(rows) == 36
    return dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", rows))


PUNCT = {
    "!": ["...##...", "...##...", "...##...", "...##...", "...##...", "........", "...##...", "........"],
    "-": ["........", "........", "........", ".######.", "........", "........", "........", "........"],
    ".": ["........", "........", "........", "........", "........", "..##....", "..##....", "........"],
    ":": ["........", "..##....", "..##....", "........", "........", "..##....", "..##....", "........"],
    ">": ["..##....", "...##...", "....##..", ".....##.", "....##..", "...##...", "..##....", "........"],
    "/": ["......##", ".....##.", "....##..", "...##...", "..##....", ".##.....", "##......", "........"],
    "'": ["...##...", "...##...", "..##....", "........", "........", "........", "........", "........"],
}


def glyph_px(rows8: list[int], fg: int, bg: int) -> list[int]:
    return [fg if (rows8[y] >> (7 - x)) & 1 else bg for y in range(8) for x in range(8)]


# Block art, 16 x 16, one character a pixel.
K = {".": SKY, "k": BLACK, "d": DGREY, "g": GREY, "w": WHITE, "s": SKIN, "b": BROWN, "u": BLUE, "r": RED,
     "o": ORANGE, "y": YELLOW, "G": GREEN, "D": DGREEN, "c": CYAN, "l": SLATE, "L": LSLATE}

GROUND_TOP = [
    "wwwwwwwwwwwwwwww",
    "gggggggggggggggg",
    "gggggggggggggggg",
    "ddgggggggdgggggg",
    "gggggggggggggggg",
    "ggggdggggggggdgg",
    "gggggggggggggggg",
    "dddddddddddddddd",
    "gggggggdgggggggg",
    "gggggggggggggggg",
    "ggdggggggggggggg",
    "gggggggggggdgggg",
    "gggggggggggggggg",
    "ggggggdggggggggg",
    "gggggggggggggggg",
    "dddddddddddddddd",
]
GROUND_FILL = ["gggggggggggggggg" if y % 8 != 7 else "dddddddddddddddd" for y in range(16)]
GROUND_FILL = [r if y not in (3, 11) else "ggggdgggggggggdg" for y, r in enumerate(GROUND_FILL)]
CRATE = [
    "kkkkkkkkkkkkkkkk",
    "kwwwwwwwwwwwwwgk",
    "kwggggggggggggdk",
    "kwgdggggggggdgdk",
    "kwggdggggggdggdk",
    "kwgggdggggdgggdk",
    "kwggggdggdggggdk",
    "kwgggggddgggggdk",
    "kwgggggddgggggdk",
    "kwggggdggdggggdk",
    "kwgggdggggdgggdk",
    "kwggdggggggdggdk",
    "kwgdggggggggdgdk",
    "kwggggggggggggdk",
    "kgdddddddddddddk",
    "kkkkkkkkkkkkkkkk",
]
SPIKES = [   # the bottom half of a block cell (the top half is sky)
    "...w.......w....",
    "...w.......w....",
    "..wgd.....wgd...",
    "..wgd.....wgd...",
    ".wggdd...wggdd..",
    ".wggdd...wggdd..",
    "wgggddd.wgggddd.",
    "dddddddddddddddd",
]
DOOR = [     # 16 x 32, sits on the ground (not solid)
    "....kkkkkkkk....",
    "..kkddddddddkk..",
    ".kddggggggggddk.",
    ".kdggggggggggdk.",
    "kdgg.cccccc.ggdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.ccccccyc.gdk",
    "kdg.ccccccyc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdg.cccccccc.gdk",
    "kdgggggggggggddk",
    "kkkkkkkkkkkkkkkk",
]
WALL_FAR = [   # far-wall panel behind the play (not solid), 16 x 16
    "llllllllllllllll",
    "lLLLLLLLLLLLLLLl",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lL............Ll",
    "lLLLLLLLLLLLLLLl",
    "llllllllllllllll",
]

# Sprites, 16 x 16 (two 8 x 16 sprites side by side).  The lab tech faces right; the game flips it for left.
TECH_STAND = [
    "................",
    ".....bbbbb......",
    "....bbbbbbb.....",
    "....bsssssk.....",
    "....ssskssk.....",
    ".....sssss......",
    "....wwwwwww.....",
    "...wwwwwwwww....",
    "...ws.www.sw....",
    "...ws.www.sw....",
    "....swwwwws.....",
    "....wwwwwww.....",
    ".....uu.uu......",
    ".....uu.uu......",
    ".....uu.uu......",
    "....bbb.bbb.....",
]
TECH_RUN1 = [
    "................",
    ".....bbbbb......",
    "....bbbbbbb.....",
    "....bsssssk.....",
    "....ssskssk.....",
    ".....sssss......",
    "....wwwwwww.....",
    "...wwwwwwwwws...",
    "..sw.wwwww......",
    "....wwwwwww.....",
    "....wwwwwww.....",
    "....uuu.uuu.....",
    "...uuu...uuu....",
    "..uuu.....uu....",
    ".bbb......bbb...",
    "................",
]
TECH_RUN2 = [
    "................",
    "................",
    ".....bbbbb......",
    "....bbbbbbb.....",
    "....bsssssk.....",
    "....ssskssk.....",
    ".....sssss......",
    "....wwwwwww.....",
    "...wwwwwwwww....",
    "...ws.www.sw....",
    "....swwwwws.....",
    "....wwwwwww.....",
    ".....uuuuu......",
    "......uuu.......",
    "......uu........",
    ".....bbbb.......",
]
TECH_JUMP = [
    "..........s.....",
    ".....bbbbbs.....",
    "....bbbbbbw.....",
    "....bssssskw....",
    "....ssskssk.....",
    ".....sssss......",
    "....wwwwwww.....",
    "..swwwwwwww.....",
    "....wwwwwww.....",
    "....wwwwwww.....",
    "....wwwwwww.....",
    "....uuu.uuu.....",
    "...uuu...uuu....",
    "...bb.....uu....",
    "..........bb....",
    "................",
]
TECH_HURT = [
    "................",
    "...s.bbbbb.s....",
    "...wbbbbbbbw....",
    "...wbsssssw.....",
    "....skssksw.....",
    ".....skkks......",
    "....wwwwwww.....",
    "...wwwwwwwww....",
    "....wwwwwww.....",
    "....wwwwwww.....",
    "....wwwwwww.....",
    "....uuu.uuu.....",
    "....uu...uu.....",
    "....uu...uu.....",
    "...bbb...bbb....",
    "................",
]
WALKER1 = [   # a runaway floor-sweeper bot
    "................",
    "................",
    "......kkkk......",
    ".....kyyyyk.....",
    "....kddddddk....",
    "...kddddddddk...",
    "..krrrrrrrrrrk..",
    "..krwwkrrwwkrk..",
    "..krwwkrrwwkrk..",
    "..krrrrrrrrrrk..",
    "..kddddddddddk..",
    "..kggggggggggk..",
    "...kkkkkkkkkk...",
    "..kdk..kk..kdk..",
    "..kkk......kkk..",
    "................",
]
WALKER2 = [
    "................",
    "................",
    "......kkkk......",
    ".....kooook.....",
    "....kddddddk....",
    "...kddddddddk...",
    "..krrrrrrrrrrk..",
    "..krrwwkrwwkrk..",
    "..krrwwkrwwkrk..",
    "..krrrrrrrrrrk..",
    "..kddddddddddk..",
    "..kggggggggggk..",
    "...kkkkkkkkkk...",
    "...kdk.kk.kdk...",
    "...kkk....kkk...",
    "................",
]
WALKER_FLAT = [
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "..kkkkkkkkkkkk..",
    ".krrwwkrrwwkrrk.",
    ".kddddddddddddk.",
    ".kkkkkkkkkkkkkk.",
    "................",
]
SPARK1 = [   # a loose spark from the overloaded machine (can't be stomped)
    "................",
    ".......y........",
    ".......y....y...",
    "...y...yy..y....",
    "....y.yyyyy.....",
    ".....yyooyy.....",
    "....yyowwoyy....",
    "..yyyowwwwoyyy..",
    "....yyowwoyy....",
    ".....yyooyy.....",
    "....y.yyyyy.y...",
    "...y...yy...y...",
    ".......y.....y..",
    ".......y........",
    "................",
    "................",
]
SPARK2 = [
    "................",
    "....y.......y...",
    ".....y.....y....",
    "......y.y.y.....",
    "......yyyyy.....",
    ".....yyooyy.....",
    "..y.yyowwoyy.y..",
    "...yyowwwwoyy...",
    "..y.yyowwoyy.y..",
    ".....yyooyy.....",
    "......yyyyy.....",
    ".....y.y.y.y....",
    "....y...y...y...",
    "...y....y....y..",
    "................",
    "................",
]


def flag_art(cloth: str, star: str) -> list[str]:
    """8 x 32: a pole with its flag; 'c' is the cloth's colour."""
    rows = [
        "kk......",
        "kwcccc..",
        "kwccccc.",
        "kwcc" + star + "ccc",
        "kwccccc.",
        "kwcccc..",
        "kw......",
    ] + ["kw......"] * 22 + ["kkkk....", "kddk....", "kkkk...."]
    return [r.replace("c", cloth) for r in rows]


def build_tiles():
    T = Tiles()
    font = kit_font()
    for code in range(32, 96):
        ch = chr(code)
        if ch in font:
            px = glyph_px(font[ch], WHITE, SKY)
        elif ch in PUNCT:
            px = [WHITE if c == "#" else SKY for row in PUNCT[ch] for c in row]
        else:
            px = [SKY] * 64
        T.at(code - 32, px)

    def block(name: str, first: int, art: list[str]):
        g = grid(art, K)
        for i, (tx, ty) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
            T.at(first + i, cut(g, tx, ty), f"{name}{i}")

    # 64-95 solid
    block("GT", 64, GROUND_TOP)
    block("GF", 68, GROUND_FILL)
    block("CR", 72, CRATE)
    # 96-99 hazards: spikes (two tiles side by side, the bottom half of a block cell)
    g = grid(SPIKES, K)
    T.at(96, cut(g, 0, 0), "SP0")
    T.at(97, cut(g, 1, 0), "SP1")
    # 100-127 scenery (not solid): the door (2 x 4 tiles), the far wall panel (2 x 2)
    g = grid(DOOR, K)
    for ty in range(4):
        for tx in range(2):
            T.at(100 + ty * 2 + tx, cut(g, tx, ty), f"DR{ty * 2 + tx}")
    block("WF", 108, WALL_FAR)

    # 128-255 sprites, in 8 x 16 pairs: a 16 x 16 picture is four tiles: left column (top, bottom), right column
    def sprite16(name: str, first: int, art: list[str]):
        g = grid(art, K)
        T.at(first + 0, cut(g, 0, 0))
        T.at(first + 1, cut(g, 0, 1))
        T.at(first + 2, cut(g, 1, 0))
        T.at(first + 3, cut(g, 1, 1))
        T.ids[name] = first

    for i, art in enumerate((TECH_STAND, TECH_RUN1, TECH_RUN2, TECH_JUMP, TECH_HURT)):
        sprite16(["P_STAND", "P_RUN1", "P_RUN2", "P_JUMP", "P_HURT"][i], 128 + 4 * i, art)
    sprite16("E_WALK1", 148, WALKER1)
    sprite16("E_WALK2", 152, WALKER2)
    sprite16("E_FLAT", 156, WALKER_FLAT)
    sprite16("E_SPARK1", 160, SPARK1)
    sprite16("E_SPARK2", 164, SPARK2)
    for n, (cloth, star) in enumerate(((GREY, "g"), (GREEN, "y"))):
        key = dict(K)
        key["c"] = cloth
        key["S"] = YELLOW if star == "y" else cloth
        art = flag_art("c", "S")
        g = grid(art, key)
        base = 168 + 4 * n
        for q in range(4):
            T.at(base + q, cut(g, 0, q))
        T.ids["F_OFF" if n == 0 else "F_ON"] = base
    # HUD digits for sprites: glyph on top, empty below (8 x 16 mode shows a pair)
    for d in range(10):
        T.at(176 + 2 * d, glyph_px(font[str(d)], WHITE, SKY))
        T.at(177 + 2 * d, [SKY] * 64)
    T.ids["H_DIGIT"] = 176
    skull = ["..####..", ".######.", "##.##.##", "##.##.##", ".######.", "..#..#..", "..####..", "........"]
    T.at(196, [WHITE if c == "#" else SKY for row in skull for c in row], "H_SKULL")
    T.at(197, [SKY] * 64)
    cpf = ["##......", "#####...", "#######.", "#####...", "##......", "#.......", "#.......", "#......."]
    T.at(198, [WHITE if c == "#" else SKY for row in cpf for c in row], "H_FLAG")
    T.at(199, [SKY] * 64)
    return T


# ---------------------------------------------------------------- the test level
BW, BH = 160, 12           # blocks
LV_COLS = BW * 2           # tile columns
ROWS = 25
GROUND = 10                # block row of the ground's top


class Level:
    def __init__(self):
        self.b = [["." for _ in range(BW)] for _ in range(BH)]
        self.foes: list[tuple[int, int, int]] = []     # (x px, y px, kind 1 walker / 2 spark)
        self.cps: list[tuple[int, int]] = []           # (x px, feet y px): 0 the start, then checkpoints
        self.goal = (0, 0)
        self.wall: set[tuple[int, int]] = set()

    def fill(self, c0, c1, r0, r1, ch):
        for c in range(c0, c1 + 1):
            for r in range(r0, r1 + 1):
                self.b[r][c] = ch

    def ground(self, c0, c1, top=GROUND):
        self.fill(c0, c1, top, BH - 1, "#")

    def gap(self, c0, c1):
        self.fill(c0, c1, 0, BH - 1, ".")

    def crates(self, c0, c1, r):
        self.fill(c0, c1, r, r, "B")

    def spikes(self, c0, c1, r=GROUND - 1):
        self.fill(c0, c1, r, r, "^")

    def walker(self, c, r=GROUND - 1):
        self.foes.append((c * 16, 8 + r * 16, 1))

    def spark(self, c, r):
        self.foes.append((c * 16, 8 + r * 16, 2))

    def checkpoint(self, c, r=GROUND):
        self.cps.append((c * 16, 8 + r * 16))

    def tiles(self) -> list[list[int]]:
        """[column][row] tile ids."""
        cols = [[0] * ROWS for _ in range(LV_COLS)]
        for r in range(BH):
            for c in range(BW):
                ch = self.b[r][c]
                ty, tx = 1 + 2 * r, 2 * c
                if ch == "#":
                    top = r == 0 or self.b[r - 1][c] != "#"
                    base = 64 if top else 68
                    q = [base, base + 1, base + 2, base + 3]
                elif ch == "B":
                    q = [72, 73, 74, 75]
                elif ch == "^":
                    q = [0, 0, 96, 97]
                elif (c, r) in self.wall:
                    q = [108, 109, 110, 111]
                else:
                    continue
                cols[tx][ty], cols[tx + 1][ty], cols[tx][ty + 1], cols[tx + 1][ty + 1] = q
        gx, gy = self.goal          # the door: 2 x 4 tiles with its bottom on the ground
        c0, r0 = gx // 8, gy // 8 - 4
        for ty in range(4):
            for tx in range(2):
                cols[c0 + tx][r0 + ty] = 100 + ty * 2 + tx
        return cols


def build_level() -> Level:
    L = Level()
    L.ground(0, BW - 1)
    for c in range(0, BW, 6):              # the lab's far wall, every few blocks (scenery only)
        for r in (3, 4):
            L.wall.add((c, r))
            L.wall.add((c + 1, r))
    L.checkpoint(2)                        # the start
    # -- part 1: learn to run and jump
    L.crates(10, 10, 9)
    L.crates(14, 15, 8)
    L.walker(19)
    L.gap(23, 24)                          # a 2-block gap (a walking jump)
    L.crates(28, 30, 7)
    L.walker(33)
    L.ground(36, 38, 8)                    # a step up and down
    L.ground(39, 40, 9)
    L.checkpoint(44)                       # checkpoint 1
    # -- part 2: spikes and crates
    L.spikes(48, 49)
    L.ground(52, 55, 9)                    # a raised floor with a bot on it
    L.walker(54, 8)
    L.spikes(57, 58)
    L.gap(61, 63)                          # 3 blocks: run for it
    L.crates(66, 66, 9)
    L.crates(67, 67, 8)
    L.crates(68, 68, 7)
    L.gap(69, 71)
    L.walker(76)
    L.checkpoint(82)                       # checkpoint 2
    # -- part 3: sparks over the pits
    L.gap(86, 88)
    L.spark(87, 4)
    L.crates(91, 92, 8)
    L.gap(94, 96)
    L.spark(95, 3)
    L.spikes(99, 100)
    L.ground(102, 104, 9)
    L.spark(106, 3)
    L.gap(105, 107)
    L.checkpoint(114)                      # checkpoint 3
    # -- part 4: the run to the door
    L.crates(118, 119, 8)
    L.gap(121, 123)                        # 3 blocks after a raised step
    L.walker(127)
    L.walker(130)
    L.spikes(133, 134)
    L.ground(137, 137, 9)
    L.ground(138, 138, 8)
    L.ground(139, 142, 7)                  # a high floor, then a drop over a pit with a spark above it
    L.gap(143, 145)
    L.spark(144, 1)
    L.walker(151)
    L.goal = (154 * 16, 8 + GROUND * 16)    # the door's left edge and the ground's top
    L.fill(BW - 2, BW - 1, 0, GROUND - 1, "B")   # the end wall
    return L


TCLASS_SOLID = set(range(64, 96))
TCLASS_HAZARD = {96, 97}


# ---------------------------------------------------------------- music (original): A minor, 32 steps of 8 frames
NOTES = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}


def freq(name: str) -> float:
    n, o = name[:-1], int(name[-1])
    return 440.0 * 2 ** ((NOTES[n] - 9 + 12 * (o - 4)) / 12)


LEAD = ("A4 . C5 E5 . D5 C5 . E5 . G5 . E5 D5 C5 . "
        "D5 . F5 A5 . G5 F5 . E5 . C5 . D5 . B4 .").split()
BASS = ("A2 . A2 . E3 . A2 . C3 . C3 . G2 . G2 . "
        "D3 . D3 . F2 . F2 . E2 . E2 . G#2 . E3 .").split()
DRUM = [1, 0, 2, 0, 1, 1, 2, 0] * 4         # 1 kick, 2 snare


def pulse_period(f): return round(500000 / f) - 1
def wave_period(f): return round(125000 / f) - 1


# sound effects on pulse 1: (period, frames) steps
SFX = {
    "JUMP": [("A4", 2), ("C5", 2), ("E5", 2), ("A5", 3)],
    "STOMP": [("E5", 2), ("C5", 2), ("G4", 3)],
    "HURT": [("E5", 4), ("D#5", 4), ("D5", 4), ("C#5", 6), ("C5", 10)],
    "CHECK": [("C5", 4), ("E5", 4), ("G5", 4), ("C6", 10)],
    "CLEAR": [("C5", 6), ("E5", 6), ("G5", 6), ("C6", 6), ("G5", 6), ("C6", 20)],
}


# ---------------------------------------------------------------- output
STRINGS = {}


def emit_owsc(T: Tiles, L: Level) -> str:
    out = []
    w = out.append
    w("// GENERATED by games/jumper85/gen_assets.py - do not edit.  Jumper 85 greybox: art, level, music.")
    w(f"// {len(T.t)} of 256 tiles used.")
    w("fn load_palette() {")
    for i, c in enumerate(PAL):
        w(f"    mmio_write(${0x10 + i:02X}, ${c:02X});")
    w("}")
    for k, v in sorted(T.ids.items(), key=lambda kv: kv[1]):
        if not re.match(r"^[A-Z]{2}\d$", k):
            w(f"const T_{k} = {v};")
    tcls = [1 if i in TCLASS_SOLID else 2 if i in TCLASS_HAZARD else 0 for i in range(256)]
    w("data tclass = [" + ", ".join(map(str, tcls)) + "];   // 0 empty, 1 solid, 2 hurts")
    w(f"const LV_COLS = {LV_COLS};")
    w(f"const LV_PX = {LV_COLS * 8};")
    w(f"const CAM_MAX = {LV_COLS * 8 - 400};")
    w(f"const N_FOES = {len(L.foes)};")
    w("data foe_x: u16 = [" + ", ".join(str(f[0]) for f in L.foes) + "];")
    w("data foe_y = [" + ", ".join(str(f[1]) for f in L.foes) + "];")
    w("data foe_k = [" + ", ".join(str(f[2]) for f in L.foes) + "];   // 1 walker, 2 spark")
    w(f"const N_CP = {len(L.cps)};      // 0 the start, then the checkpoints")
    w("data cp_x: u16 = [" + ", ".join(str(c[0]) for c in L.cps) + "];")
    w("data cp_y = [" + ", ".join(str(c[1]) for c in L.cps) + "];   // the ground's top under each")
    w(f"const GOAL_X = {L.goal[0]};")
    w(f"const GOAL_Y = {L.goal[1]};")
    # music
    def tbl(name, vals):
        w(f"data {name} = [" + ", ".join(str(v) for v in vals) + "];")
    lp = [0 if n == "." else pulse_period(freq(n)) for n in LEAD]
    bp = [0 if n == "." else wave_period(freq(n)) for n in BASS]
    tbl("m_lead_lo", [p & 255 for p in lp])
    tbl("m_lead_hi", [p >> 8 for p in lp])
    tbl("m_bass_lo", [p & 255 for p in bp])
    tbl("m_bass_hi", [p >> 8 for p in bp])
    tbl("m_drum", DRUM)
    # sound effects: one table of (lo, hi, frames) steps, each effect ended by frames 0
    flat, starts = [], {}
    for name, steps in SFX.items():
        starts[name] = len(flat) // 3
        for note, fr in steps:
            p = pulse_period(freq(note))
            flat += [p & 255, p >> 8, fr]
        flat += [0, 0, 0]
    tbl("sfx_tab", flat)
    for name, s in starts.items():
        w(f"const SFX_{name} = {s * 3};")
    return "\n".join(out) + "\n"


def write_png(path: Path, w: int, h: int, pix) -> None:
    def c6(v): return bytes((((v >> 4) & 3) * 85, ((v >> 2) & 3) * 85, (v & 3) * 85))
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += c6(pix(x, y))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "build"
    out.mkdir(parents=True, exist_ok=True)
    T = build_tiles()
    L = build_level()
    cols = L.tiles()
    lv = bytes(t for col in cols for t in col)
    assert len(lv) == LV_COLS * ROWS <= 8188
    (out / "tiles.bin").write_bytes(T.blob())
    (out / "level.bin").write_bytes(lv)
    (out / "_jumper_art.owsc").write_text(emit_owsc(T, L))
    # pictures for people
    sc = 4
    write_png(out / "tilesheet.png", 16 * 8 * sc, 16 * 8 * sc,
              lambda x, y: PAL[T.t[(y // sc // 8) * 16 + x // sc // 8][((y // sc) % 8) * 8 + (x // sc) % 8]]
              if (y // sc // 8) * 16 + x // sc // 8 < len(T.t) else 0)
    marks = {}
    for fx, fy, k in L.foes:
        for dy in range(16):
            for dx in range(16):
                marks[(fx + dx, fy + dy)] = RED if k == 1 else YELLOW
    for i, (cx, cy) in enumerate(L.cps):
        for dy in range(32):
            marks[(cx, cy - 32 + dy)] = GREEN if i else BLUE
            marks[(cx + 1, cy - 32 + dy)] = GREEN if i else BLUE
    write_png(out / "level.png", LV_COLS * 8, ROWS * 8,
              lambda x, y: marks.get((x, y), PAL[T.t[cols[x // 8][y // 8]][(y % 8) * 8 + x % 8]]))
    print(f"{len(T.t)} tiles of 256, level {LV_COLS} x {ROWS} ({len(lv)} bytes), {len(L.foes)} enemies, "
          f"{len(L.cps) - 1} checkpoints -> {out}")


if __name__ == "__main__":
    main()
