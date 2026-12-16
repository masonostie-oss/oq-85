#!/usr/bin/env python3
"""OWL's generated art (board ROM): the OWL mark, the word OWL, the eight launcher icons, the cursor corners, PopPol
(2 x 2 sprite tiles, eyes open and shut) and the eight profile colour swatches, as 4-bit tiles that follow the system
ROM's font in the tile table; the palette and its fade steps; the start-up chime.

The system ROM's font_load (jump table 3) puts tiles 0-63 (the font, ASCII $20-$5F, colour 1 on colour 0) and tile 64
(the bar) at the start of the table; this art starts at tile 65.  A tile that is all colour 0 is tile 0 (the space).

  python3 tools/gen_owl_art.py [--png sheet.png]

Writes owl/gen/owl_tiles.bin (the tiles, 32 bytes each; page 1 of the OWL image) and owl/gen/owl_art.owsc (tile ids,
layouts, palette, chime).  Both are generated (not committed); tools/build_owl.py runs this first.

OWL v1's screen text is no longer here: it is OWSC string literals in owl/owl.owsc and owl/ov/<page>.owsc (OWSC 1.0).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "owl" / "gen"
FIRST = 65


def rgb(r, g, b):
    return (r << 4) | (g << 2) | b


# Palette bank 0 (RGB222).  Colour 0 is the backdrop: the logo sets it black, the launcher a dark navy.
PAL = [rgb(0, 0, 0), rgb(3, 3, 3), rgb(3, 3, 1), rgb(1, 1, 1), rgb(2, 2, 2), rgb(3, 1, 0), rgb(1, 2, 3), rgb(3, 0, 0),
       rgb(1, 3, 1), rgb(2, 1, 0), rgb(3, 3, 2), rgb(2, 2, 0), rgb(0, 0, 1), rgb(0, 1, 2), rgb(1, 1, 2), rgb(0, 0, 0)]
BG, WHITE, ACCENT, DGREY, MGREY, ORANGE, LBLUE, RED, GREEN, BROWN, CREAM, DACC, NAVY, BLUE, SLATE = range(15)
LAUNCHER_BG = rgb(0, 0, 1)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = [[BG] * w for _ in range(h)]

    def put(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y][x] = c

    def rect(self, x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.put(x, y, c)

    def frame(self, x0, y0, x1, y1, c):
        for x in range(x0, x1 + 1):
            self.put(x, y0, c)
            self.put(x, y1, c)
        for y in range(y0, y1 + 1):
            self.put(x0, y, c)
            self.put(x1, y, c)

    def disc(self, cx, cy, r, c):
        for y in range(self.h):
            for x in range(self.w):
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r:
                    self.put(x, y, c)

    def ellipse(self, cx, cy, rx, ry, c):
        for y in range(self.h):
            for x in range(self.w):
                if ((x + 0.5 - cx) / rx) ** 2 + ((y + 0.5 - cy) / ry) ** 2 <= 1:
                    self.put(x, y, c)

    def line(self, x0, y0, x1, y1, c, t=1):
        n = max(abs(x1 - x0), abs(y1 - y0), 1) * 2
        for i in range(n + 1):
            x = x0 + (x1 - x0) * i / n
            y = y0 + (y1 - y0) * i / n
            for dy in range(t):
                for dx in range(t):
                    self.put(int(round(x)) + dx, int(round(y)) + dy, c)

    def tri(self, pts, c):
        (ax, ay), (bx, by), (cx, cy) = pts
        for y in range(self.h):
            for x in range(self.w):
                px, py = x + 0.5, y + 0.5
                d1 = (px - bx) * (ay - by) - (ax - bx) * (py - by)
                d2 = (px - cx) * (by - cy) - (bx - cx) * (py - cy)
                d3 = (px - ax) * (cy - ay) - (cx - ax) * (py - ay)
                if not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0)):
                    self.put(x, y, c)


class Tiles:
    def __init__(self):
        self.t: list[tuple] = []
        self.seen: dict[tuple, int] = {}

    def add(self, px) -> int:
        px = tuple(px)
        if not any(px):
            return 0                              # all backdrop: the font's space tile
        if px not in self.seen:
            self.seen[px] = FIRST + len(self.t)
            self.t.append(px)
        return self.seen[px]

    def cut(self, cv: Canvas) -> list[int]:
        ids = []
        for ty in range(cv.h // 8):
            for tx in range(cv.w // 8):
                ids.append(self.add(cv.px[ty * 8 + y][tx * 8 + x] for y in range(8) for x in range(8)))
        return ids

    def bytes(self) -> bytes:
        out = bytearray()
        for px in self.t:
            for i in range(0, 64, 2):
                out.append((px[i] << 4) | px[i + 1])
        return bytes(out)


def owl_mark() -> Canvas:
    """The OWL mark: a round owl face, 48 x 40 pixels (6 x 5 tiles)."""
    c = Canvas(48, 40)
    c.ellipse(24, 22, 21, 17, ACCENT)                     # head
    c.tri([(4, 2), (14, 10), (5, 15)], ACCENT)            # ear tufts
    c.tri([(44, 2), (34, 10), (43, 15)], ACCENT)
    c.ellipse(24, 30, 12, 7, DACC)                        # chest
    for ex in (15, 33):
        c.disc(ex, 19, 9, WHITE)                          # eyes
        c.disc(ex, 19, 9 - 2, CREAM)
        c.disc(ex + 1, 20, 4.5, BG)                       # pupils
        c.disc(ex + 2, 18, 1.5, WHITE)                    # glint
    c.tri([(21, 25), (27, 25), (24, 32)], ORANGE)         # beak
    return c


def wordmark() -> Canvas:
    """OWL in big letters: the system font's glyphs at 3x, 72 x 24 pixels centred in 80 x 24 (10 x 3 tiles)."""
    sys.path.insert(0, str(ROOT / "tools"))
    import gen_sysfont
    font = gen_sysfont.font_bytes()
    c = Canvas(80, 24)
    for i, ch in enumerate("OWL"):
        g = font[(ord(ch) - 0x20) * 8:(ord(ch) - 0x20) * 8 + 8]
        for y in range(8):
            for x in range(8):
                if g[y] & (0x80 >> x):
                    c.rect(4 + i * 24 + x * 3, y * 3, 6 + i * 24 + x * 3, y * 3 + 2, ACCENT)
    return c


def icons() -> list[Canvas]:
    out = []
    # 1 Drives: a memory card with a label and contacts
    c = Canvas(32, 32)
    c.rect(6, 3, 25, 28, MGREY)
    c.tri([(19, 3), (25, 3), (25, 9)], BG)
    c.rect(9, 6, 20, 15, ACCENT)
    c.rect(10, 8, 18, 8, DACC)
    c.rect(10, 11, 16, 11, DACC)
    for x in range(9, 24, 3):
        c.rect(x, 22, x + 1, 27, DACC)
    out.append(c)
    # 2 Notebook: a page with lines and a margin
    c = Canvas(32, 32)
    c.rect(6, 3, 25, 28, CREAM)
    c.tri([(20, 28), (25, 28), (25, 23)], MGREY)
    for y in range(8, 26, 4):
        c.rect(8, y, 23, y, LBLUE)
    c.rect(11, 4, 11, 27, RED)
    out.append(c)
    # 3 Utilities: a calculator
    c = Canvas(32, 32)
    c.rect(7, 2, 24, 29, DGREY)
    c.rect(9, 4, 22, 10, GREEN)
    c.rect(17, 6, 21, 8, DGREY)
    for row in range(4):
        for col in range(3):
            c.rect(9 + col * 5, 13 + row * 4, 12 + col * 5, 15 + row * 4, ORANGE if col == 2 else MGREY)
    out.append(c)
    # 4 Time: a clock face
    c = Canvas(32, 32)
    c.disc(16, 16, 14, WHITE)
    c.disc(16, 16, 12, CREAM)
    for k in range(12):
        a = k * math.pi / 6
        c.put(int(round(16 + 10.5 * math.sin(a) - 0.5)), int(round(16 - 10.5 * math.cos(a) - 0.5)), DGREY)
    c.line(16, 16, 16, 7, DGREY, 2)
    c.line(16, 16, 22, 19, RED, 2)
    c.disc(16.5, 16.5, 2, DGREY)
    out.append(c)
    # 5 Listen: two beamed notes
    c = Canvas(32, 32)
    c.ellipse(10, 24, 5, 4, ACCENT)
    c.ellipse(23, 21, 5, 4, ACCENT)
    c.rect(13, 6, 14, 24, ACCENT)
    c.rect(26, 3, 27, 21, ACCENT)
    c.tri([(13, 6), (27, 3), (27, 7)], ACCENT)
    c.tri([(13, 6), (13, 10), (27, 7)], ACCENT)
    out.append(c)
    # 6 Arcade: a game pad
    c = Canvas(32, 32)
    c.ellipse(16, 17, 15, 9, MGREY)
    c.rect(7, 15, 13, 17, DGREY)
    c.rect(9, 13, 11, 19, DGREY)
    c.disc(21, 18, 2.2, RED)
    c.disc(25, 15, 2.2, RED)
    c.rect(14, 13, 18, 13, DGREY)
    out.append(c)
    # 7 Cart: a game cartridge, ridged top, a label, the contacts at the bottom
    c = Canvas(32, 32)
    c.rect(5, 3, 26, 26, DGREY)
    for x in range(8, 24, 3):
        c.rect(x, 4, x + 1, 6, MGREY)
    c.rect(8, 9, 23, 20, CREAM)
    c.rect(8, 9, 23, 11, RED)
    c.rect(10, 14, 20, 14, DGREY)
    c.rect(10, 17, 17, 17, DGREY)
    c.rect(8, 27, 23, 29, ACCENT)
    for x in range(9, 23, 2):
        c.rect(x, 27, x, 29, DACC)
    out.append(c)
    # 8 Settings: three sliders
    c = Canvas(32, 32)
    for i, k in enumerate((10, 20, 14)):
        y = 7 + i * 9
        c.rect(4, y, 27, y + 1, MGREY)
        c.rect(k - 2, y - 3, k + 2, y + 4, ACCENT)
    out.append(c)
    return out


def corners() -> list[Canvas]:
    """Cursor corners (sprites): top left, top right, bottom left, bottom right."""
    out = []
    for fx, fy in ((0, 0), (1, 0), (0, 1), (1, 1)):
        c = Canvas(8, 8)
        for i in range(6):
            c.put(7 - i if fx else i, 7 if fy else 0, ACCENT)
            c.put(7 if fx else 0, 7 - i if fy else i, ACCENT)
            c.put(6 - i if fx else i + 1, 6 if fy else 1, ACCENT) if i < 3 else None
            c.put(6 if fx else 1, 6 - i if fy else i + 1, ACCENT) if i < 3 else None
        out.append(c)
    return out


# ---- palette fade: four steps, 0 = black, 3 = full; each RGB222 component scaled ----------------------------------
def pointer() -> Canvas:
    """The mouse pointer (decision 82): an arrow, white with a navy edge, its tip at the tile's top left pixel."""
    rows = ["X.......",
            "XX......",
            "XWX.....",
            "XWWX....",
            "XWWWX...",
            "XWWWWX..",
            "XWXXX...",
            "XX......"]
    c = Canvas(8, 8)
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            if ch != ".":
                c.put(x, y, WHITE if ch == "W" else NAVY)
    return c


def fade(v, k):
    return rgb(*(((v >> s) & 3) * k // 3 for s in (4, 2, 0)))


# ---- the start-up chime: C5 E5 G5 C6 on pulse 1, then a C major chord (wave C5, pulse 1 E5, pulse 2 G5) -------------
NOTE = {"C5": 523.25, "E5": 659.26, "G5": 783.99, "C6": 1046.50}


def pulse_period(note):
    return round(500000 / NOTE[note]) - 1


def wave_period(note):
    return round(125000 / NOTE[note]) - 1


def chime() -> list[tuple[int, int, int]]:
    """(frame, PSG register offset from $8000, value), in frame order.  About 1.7 s."""
    ev = [(0, 0x2F, 0x00)]
    tri = [min(i, 31 - i) for i in range(32)]                      # a triangle wave, 4 bits a sample (0-15)
    ev += [(0, 0x30 + i, (tri[2 * i] << 4) | tri[2 * i + 1]) for i in range(16)]
    ev += [(0, 0x23, 0x00), (0, 0x2F, 0xF7)]                       # no sweep; master on, volume 7, pulses + wave
    for n, note in enumerate(("C5", "E5", "G5", "C6")):
        p = pulse_period(note)
        ev += [(n * 8, 0x22, 0xC3), (n * 8, 0x20, p & 0xFF), (n * 8, 0x21, 0xC0 | (p >> 8))]
    p1, p2, w = pulse_period("E5"), pulse_period("G5"), wave_period("C5")
    ev += [(32, 0x22, 0xB5), (32, 0x20, p1 & 0xFF), (32, 0x21, 0xC0 | (p1 >> 8)),
           (32, 0x26, 0xB5), (32, 0x24, p2 & 0xFF), (32, 0x25, 0xC0 | (p2 >> 8)),
           (32, 0x2A, 2), (32, 0x28, w & 0xFF), (32, 0x29, 0x80 | (w >> 8)),
           (80, 0x2A, 3), (92, 0x2A, 0), (104, 0x2F, 0x00)]
    return sorted(ev, key=lambda e: e[0])


# ---- PopPol and the profile colours -----------------------------------------------------------------------------
def poppol(blink: bool = False) -> Canvas:
    """PopPol, OWL's helper (decision 40): a small round bird, 16 x 16 pixels (2 x 2 sprite tiles); blink = eyes shut."""
    c = Canvas(16, 16)
    c.disc(8, 9, 6.5, ACCENT)                             # body: yellow like the OWL mark
    c.tri([(2, 0), (7, 4), (3, 7)], ACCENT)               # tufts
    c.tri([(14, 0), (9, 4), (13, 7)], ACCENT)
    c.ellipse(8, 13, 3.5, 2, DACC)                        # belly, like the mark's chest
    for ex in (5, 11):
        if blink:
            c.rect(ex - 1, 8, ex + 1, 8, BG)
        else:
            c.disc(ex, 8, 2, WHITE)
            c.put(ex, 8, BG)
            c.put(ex, 9, BG)
    c.tri([(7, 10), (9, 10), (8, 12)], ORANGE)            # beak
    c.rect(5, 15, 6, 15, ORANGE)                          # feet
    c.rect(10, 15, 11, 15, ORANGE)
    return c


# the eight profile colours (setup and Settings), as palette entries
PROFILE_COLOURS = [ACCENT, ORANGE, RED, GREEN, LBLUE, BLUE, CREAM, MGREY]


def swatch(col: int) -> Canvas:
    c = Canvas(8, 8)
    c.rect(1, 1, 6, 6, col)
    return c


# ---- text tiles (decision 53): tiles 256 and up ($6000), reached with the attribute map's tile bit 8 ----------------
TEXT_FIRST = 256
LOWER_AT = 0                     # a-z: white on the backdrop, like the system font
KEY_AT = 26                      # A-Z inverted: navy on a yellow key, for button names in the hint bar
KEY_LEFT, KEY_RIGHT = 52, 53     # the key's round ends
BLOCK = 54                       # a solid white block (Time's big digits)
TEXT_TILES = 55


def _px_bytes(px) -> bytes:
    return bytes((px[i] << 4) | px[i + 1] for i in range(0, 64, 2))


def text_tiles() -> bytes:
    sys.path.insert(0, str(ROOT / "tools"))
    import gen_sysfont
    import owl_lower
    font = gen_sysfont.font_bytes()
    out = bytearray()
    for ch in "abcdefghijklmnopqrstuvwxyz":
        r = owl_lower.rows(ch)
        out += _px_bytes([WHITE if r[y] & (0x80 >> x) else BG for y in range(8) for x in range(8)])
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        g = font[(ord(ch) - 0x20) * 8:(ord(ch) - 0x20) * 8 + 8]
        # one pixel in from the left (the glyphs leave column 7 empty), so the letters sit in the middle of the key
        out += _px_bytes([NAVY if x > 0 and g[y] & (0x80 >> (x - 1)) else ACCENT for y in range(8) for x in range(8)])
    left = [ACCENT if x >= 6 and not (x == 6 and y in (0, 7)) else BG for y in range(8) for x in range(8)]
    right = [ACCENT if x <= 1 and not (x == 1 and y in (0, 7)) else BG for y in range(8) for x in range(8)]
    out += _px_bytes(left) + _px_bytes(right)
    out += _px_bytes([WHITE] * 64)
    assert len(out) == TEXT_TILES * 32
    return bytes(out)


def build():
    t = Tiles()
    logo = t.cut(owl_mark())
    word = t.cut(wordmark())
    ic = [t.cut(c) for c in icons()]
    co = [t.cut(c)[0] for c in corners()]
    pp = t.cut(poppol()) + t.cut(poppol(True))
    sw = [t.cut(swatch(c))[0] for c in PROFILE_COLOURS]
    sw.append(t.cut(pointer())[0])          # the pointer rides at the end of sw (one return value fewer to thread)
    n = len(t.t)
    assert FIRST + n <= 256, f"{FIRST + n} tiles: over 256"
    return t, logo, word, ic, co, pp, sw


def owsc_text(t, logo, word, ic, co, pp, sw) -> str:
    def data(name, vals):
        return f"data {name} = [{', '.join(str(v) for v in vals)}];"
    lines = ["// GENERATED by tools/gen_owl_art.py - do not edit.  OWL's art: tile ids, layouts, palette.",
             f"const ART_FIRST = {FIRST};          // first art tile; tiles 0-64 are the system ROM's font and bar",
             f"const ART_TILES = {len(t.t)};",
             f"const ART_BYTES_HI = {(len(t.t) * 32) >> 8};",
             f"const ART_BYTES_LO = {(len(t.t) * 32) & 255};",
             f"const LAUNCHER_BG = {LAUNCHER_BG};",
             "// the text tiles (lower case, button keys) follow the art in page 1; the core copies them to $6000",
             f"const TEXT_BYTES_HI = {(TEXT_TILES * 32) >> 8};",
             f"const TEXT_BYTES_LO = {(TEXT_TILES * 32) & 255};",
             f"const TEXT_SRC = ${0xA000 + len(t.t) * 32:04X};",
             f"const KEY_AT = {KEY_AT};",
             f"const KEY_LEFT = {KEY_LEFT};",
             f"const KEY_RIGHT = {KEY_RIGHT};",
             f"const BLOCK = {BLOCK};",
             data("pal", PAL),
             "// the OWL mark, 6 x 5 tiles, row by row",
             data("logo_t", logo),
             "// the word OWL, 10 x 3 tiles",
             data("word_t", word),
             "// eight icons, 4 x 4 tiles each, in launcher order",
             data("icon_t", [v for i in ic for v in i]),
             f"const CORNER_TL = {co[0]};", f"const CORNER_TR = {co[1]};",
             f"const CORNER_BL = {co[2]};", f"const CORNER_BR = {co[3]};",
             "// palette fade: step k (0 black .. 3 full) is entries 16k .. 16k+15; bg_fade is the launcher's colour 0",
             data("pal_fade", [fade(v, k) for k in range(4) for v in PAL]),
             data("bg_fade", [fade(LAUNCHER_BG, k) for k in range(4)]),
             "// the chime: frame, PSG register (offset from $8000), value; ends with frame 255",
             data("chime", [v for e in chime() for v in e] + [255]),
             "// PopPol: 2 x 2 sprite tiles (top left, top right, bottom left, bottom right), then the same with eyes shut",
             data("poppol_t", pp),
             "// the eight profile colours: a swatch tile each",
             data("swatch_t", sw[:-1]),
             "// the mouse pointer (decision 82): a sprite tile, its tip at the top left",
             f"const PTR_TILE = {sw[-1]};"]
    return "\n".join(lines) + "\n"


def sheet_png(path, t):
    sys.path.insert(0, str(ROOT / "emu"))
    import oq85_emu
    def c888(v):
        return tuple(((v >> s) & 3) * 85 for s in (4, 2, 0))
    cols = 16
    rows = (len(t.t) + cols - 1) // cols
    fb = [(0, 0, 0)] * (cols * 9 * rows * 9)
    for i, px in enumerate(t.t):
        ox, oy = (i % cols) * 9, (i // cols) * 9
        for y in range(8):
            for x in range(8):
                fb[(oy + y) * cols * 9 + ox + x] = c888(PAL[px[y * 8 + x]])
    oq85_emu.save_png(Path(path), cols * 9, rows * 9, fb, 4)


def main():
    t, logo, word, ic, co, pp, sw = build()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "owl_tiles.bin").write_bytes(t.bytes() + text_tiles())
    (OUT / "owl_art.owsc").write_text(owsc_text(t, logo, word, ic, co, pp, sw))
    if "--png" in sys.argv:
        sheet_png(sys.argv[sys.argv.index("--png") + 1], t)
    print(f"owl art: {len(t.t)} tiles ({FIRST}-{FIRST + len(t.t) - 1}), {len(t.t) * 32} bytes -> owl/gen/")


if __name__ == "__main__":
    main()
