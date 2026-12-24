#!/usr/bin/env python3
"""Ten 85 art generator.

Draws every tile of the Ten 85 table screen into a 256-tile, 4 bits-per-pixel tile table
(the format OQ-PPU reads: 32 bytes per tile, 4 bytes per pixel row, high nibble = left pixel)
and writes the OWSC glue the screen program needs.

  python3 gen_art.py [outdir]     (default: this folder)

Outputs
  tiles.bin           8192 bytes, the tile table (goes in the cart bank, 256-byte aligned; generated, not committed)
  ten85_art.owsc      constants and data tables (tile ids, palette, strings); pulled in by the programs with include
  tilesheet.png       all tiles, 4x, for looking at
Tile ids 0..58 are the font, in ASCII order from the space (id = ASCII - 32), so id 0 is the
blank felt tile and text is "tile = char - 32".
"""
import sys, re
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent.parent / "lang" / "oq85_kit.owsc"

# ---------------------------------------------------------------- palette (RGB222: R<<4 | G<<2 | B)
def rgb(r, g, b): return (r << 4) | (g << 2) | b
PAL = [
    rgb(0, 2, 1),   # 0 felt (also "transparent" for sprites)
    rgb(0, 1, 0),   # 1 felt shadow
    rgb(0, 0, 0),   # 2 black
    rgb(3, 3, 3),   # 3 white
    rgb(3, 3, 2),   # 4 cream
    rgb(3, 1, 0),   # 5 orange (wild ranks)
    rgb(3, 2, 0),   # 6 gold
    rgb(0, 0, 2),   # 7 navy
    rgb(1, 1, 3),   # 8 light blue
    rgb(2, 2, 2),   # 9 grey
    rgb(3, 3, 1),   # 10 bright yellow (cursor)
    rgb(2, 1, 0),   # 11 brown
    rgb(1, 1, 1),   # 12 dark grey
    rgb(3, 0, 0),   # 13 red
    rgb(1, 3, 1),   # 14 pale green
    rgb(0, 1, 1),   # 15 dark teal
]
FELT, SHADOW, BLACK, WHITE, CREAM, ORANGE, GOLD, NAVY, LBLUE, GREY, YELLOW = 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10

# ---------------------------------------------------------------- tile set
class Tiles:
    def __init__(self):
        self.t = []                       # each: tuple of 64 colour indices
        self.seen = {}
    def add(self, px, unique=False):
        px = tuple(px)
        assert len(px) == 64 and all(0 <= v < 16 for v in px)
        if not unique and px in self.seen:
            return self.seen[px]
        self.t.append(px)
        self.seen.setdefault(px, len(self.t) - 1)
        return len(self.t) - 1
    def slice(self, canvas, tx, ty, **kw):
        """canvas: list of rows; take the 8x8 block at tile (tx, ty)."""
        return self.add([canvas[ty * 8 + y][tx * 8 + x] for y in range(8) for x in range(8)], **kw)
    def blob(self):
        out = bytearray()
        for px in self.t:
            for y in range(8):
                for x in range(0, 8, 2):
                    out.append((px[y * 8 + x] << 4) | px[y * 8 + x + 1])
        out += book_bytes()
        assert len(out) <= 8192, f"the book is {len(out) - 32 * len(self.t)} bytes; {8192 - 32 * len(self.t)} fit after the tiles"
        out += bytes(8192 - len(out))
        return bytes(out)

def canvas(w, h, fill=FELT):
    return [[fill] * w for _ in range(h)]

# ---------------------------------------------------------------- fonts
def kit_font():
    """The 36 glyphs (0-9, A-Z) of the starter kit, 8 rows of 7 bits."""
    src = KIT.read_text()
    rows = [[int(b[1:], 2) for b in re.findall(r"%[01]{8}", ln)]
            for ln in src.splitlines() if ln.strip().startswith(".byte") and "%" in ln]
    rows = [r for r in rows if len(r) == 8]
    assert len(rows) == 36, len(rows)
    return {ch: r for ch, r in zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", rows)}

PUNCT = {  # 8x8, '#' = pixel
    "!": ["...##...", "...##...", "...##...", "...##...", "...##...", "........", "...##...", "........"],
    "'": ["...##...", "...##...", "..##....", "........", "........", "........", "........", "........"],
    "(": ["....##..", "...##...", "..##....", "..##....", "..##....", "...##...", "....##..", "........"],
    ")": ["..##....", "...##...", "....##..", "....##..", "....##..", "...##...", "..##....", "........"],
    ",": ["........", "........", "........", "........", "........", "..##....", "..##....", ".##....."],
    "+": ["........", "...##...", "...##...", ".######.", "...##...", "...##...", "........", "........"],
    "-": ["........", "........", "........", ".######.", "........", "........", "........", "........"],
    ".": ["........", "........", "........", "........", "........", "..##....", "..##....", "........"],
    "/": ["......##", ".....##.", "....##..", "...##...", "..##....", ".##.....", "##......", "........"],
    ":": ["........", "..##....", "..##....", "........", "........", "..##....", "..##....", "........"],
    "<": ["....##..", "...##...", "..##....", ".##.....", "..##....", "...##...", "....##..", "........"],
    ">": ["..##....", "...##...", "....##..", ".....##.", "....##..", "...##...", "..##....", "........"],
    "=": ["........", "........", ".######.", "........", ".######.", "........", "........", "........"],
    "?": [".#####..", "##...##.", ".....##.", "...###..", "...##...", "........", "...##...", "........"],
}

# 5x7 rank glyphs for the card faces ('1' and '0' are the narrow forms used to spell 10)
G5 = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    "J": ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "*": ["00100", "10101", "01110", "11111", "01110", "10101", "00100"],   # Joker: a star
}
G1 = ["010", "110", "010", "010", "010", "010", "111"]          # narrow 1 (3 wide)
G0 = ["0110", "1001", "1001", "1001", "1001", "1001", "0110"]   # narrow 0 (4 wide)

RANK_NAMES = ["JOKER", "A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]   # index = card value
RANK_KEY   = ["*",     "A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
def rank_colour(v):
    if v in (12, 13): return ORANGE          # wild
    if v in (0, 11):  return GREY            # dead
    return BLACK

def rank_bitmap(v):
    """List of rows ('0'/'1' strings) for a rank's 5x7 glyph (10 is two narrow digits, 8 wide)."""
    k = RANK_KEY[v]
    if k == "10":
        return [G1[y] + "0" + G0[y] for y in range(7)]
    return G5[k]

# ---------------------------------------------------------------- shapes
def round_rect(c, x0, y0, x1, y1, outline, fill, corners=True):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            edge = x in (x0, x1) or y in (y0, y1)
            c[y][x] = outline if edge else fill
    if corners:
        for (x, y) in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
            c[y][x] = FELT

def shadow(c, x0, y0, x1, y1):
    for y in range(y0 + 1, y1 + 2):
        c[y][x1 + 1] = SHADOW
    for x in range(x0 + 1, x1 + 2):
        c[y1 + 1][x] = SHADOW

def dashed_outline(c, x0, y0, x1, y1):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if (x in (x0, x1) or y in (y0, y1)) and ((x + y) % 4 < 2):
                if (x, y) not in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                    c[y][x] = GREY

def lattice(c, x0, y0, x1, y1):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            c[y][x] = LBLUE if ((x + y) % 8 == 0 or (x - y) % 8 == 0) else NAVY

def blit_bits(c, x0, y0, rows, colour, sx=1, sy=1):
    for j, row in enumerate(rows):
        for i, ch in enumerate(row):
            if ch in "1#":
                for dy in range(sy):
                    for dx in range(sx):
                        c[y0 + j * sy + dy][x0 + i * sx + dx] = colour

# ---------------------------------------------------------------- build
def build():
    T = Tiles()
    font = kit_font()
    # ---- font: ids 0..58 = ASCII 32..90
    for code in range(32, 91):
        ch = chr(code)
        if ch in font:   rows = [format(b, "08b") for b in font[ch]]
        elif ch in PUNCT: rows = [r.replace("#", "1").replace(".", "0") for r in PUNCT[ch]]
        else:            rows = ["00000000"] * 8
        px = [WHITE if rows[y][x] == "1" else FELT for y in range(8) for x in range(8)]
        T.add(px, unique=True)
    assert len(T.t) == 59
    ids = {"FONT_BASE": 0}

    # ---- big card (4x5 tiles): template of 20 ids for face / back / empty
    BW, BH = 32, 40
    def big_base(kind):
        c = canvas(BW, BH)
        if kind == "face":
            round_rect(c, 0, 0, 30, 38, BLACK, WHITE); shadow(c, 0, 0, 30, 38)
        elif kind == "back":
            round_rect(c, 0, 0, 30, 38, BLACK, WHITE); shadow(c, 0, 0, 30, 38)
            lattice(c, 3, 3, 27, 35)
        else:
            dashed_outline(c, 0, 0, 30, 38)
        return c
    big_tpl = {}
    for kind in ("face", "back", "empty"):
        c = big_base(kind)
        big_tpl[kind] = [T.slice(c, tx, ty) for ty in range(5) for tx in range(4)]
    # face glyphs: 6 interior tiles per rank value 0..13 (rows 1..3, cols 1..2)
    big_glyph = []
    for v in range(14):
        c = big_base("face")
        bm = rank_bitmap(v)
        gw = len(bm[0]) * 2
        blit_bits(c, 8 + (16 - gw) // 2, 9, bm, rank_colour(v), 2, 3)
        big_glyph += [T.slice(c, tx, ty) for ty in (1, 2, 3) for tx in (1, 2)]
    # back badges: the slot's rank on a cream label (value 1..10 -> index 0..9), 2 tiles
    big_badge = []
    for v in range(1, 11):
        c = big_base("back")
        for y in range(16, 24):
            for x in range(8, 24):
                c[y][x] = CREAM
        lab = "A" if v == 1 else str(v)
        if v == 10:
            blit_bits(c, 8, 16, [format(b, "08b") for b in font["1"]], BLACK)
            blit_bits(c, 16, 16, [format(b, "08b") for b in font["0"]], BLACK)
        else:
            blit_bits(c, 12, 16, [format(b, "08b") for b in font[lab]], BLACK)
        big_badge += [T.slice(c, tx, 2) for tx in (1, 2)]

    # ---- mini card (2x3 tiles)
    MW, MH = 16, 24
    def mini_base(kind):
        c = canvas(MW, MH)
        if kind == "face":
            round_rect(c, 0, 0, 14, 22, BLACK, WHITE); shadow(c, 0, 0, 14, 22)
        elif kind == "back":
            round_rect(c, 0, 0, 14, 22, BLACK, WHITE); shadow(c, 0, 0, 14, 22)
            lattice(c, 2, 2, 12, 20)
        else:
            dashed_outline(c, 0, 0, 14, 22)
        return c
    mini_tpl = {}
    for kind in ("face", "back", "empty"):
        c = mini_base(kind)
        mini_tpl[kind] = [T.slice(c, tx, ty) for ty in range(3) for tx in range(2)]
    mini_mid = []
    for v in range(14):
        c = mini_base("face")
        bm = rank_bitmap(v)
        gw = len(bm[0])
        blit_bits(c, (16 - gw) // 2, 8, bm, rank_colour(v))
        mini_mid += [T.slice(c, tx, 1) for tx in (0, 1)]

    # ---- cursor ring: 8 tiles that go in the 1-tile gap around a card (corners and edges), 2 px of yellow
    def ring_tile(top=False, bottom=False, left=False, right=False):
        c = canvas(8, 8)
        # the card sits against the side of the tile that faces it; the line is 2 px, 1 px clear of the card
        xs = range(5, 7) if left else range(1, 3)       # card is to the right of a left tile, to the left of a right tile
        ys = range(5, 7) if top else range(1, 3)
        if left or right:
            for y in range(8):
                if (top and y < 5) or (bottom and y > 2):
                    continue
                for x in xs: c[y][x] = YELLOW
        if top or bottom:
            for x in range(8):
                if (left and x < 5) or (right and x > 2):
                    continue
                for y in ys: c[y][x] = YELLOW
        return T.add([c[y][x] for y in range(8) for x in range(8)])
    ring = [ring_tile(top=True, left=True), ring_tile(top=True), ring_tile(top=True, right=True),
            ring_tile(left=True), ring_tile(right=True),
            ring_tile(bottom=True, left=True), ring_tile(bottom=True), ring_tile(bottom=True, right=True)]
    ids["RING"] = ring

    # ---- score pips: a filled gold disc and an empty ring (first to 3 points)
    disc = ["..####..", ".######.", "########", "########", "########", "########", ".######.", "..####.."]
    hole = ["..####..", ".#....#.", "#......#", "#......#", "#......#", "#......#", ".#....#.", "..####.."]
    for name, art, colour in (("T_PIP_ON", disc, GOLD), ("T_PIP_OFF", hole, GREY)):
        ids[name] = T.add([colour if ch == "#" else FELT for row in art for ch in row], unique=True)

    # ---- felt-coloured helper ids
    ids["T_BLANK"] = 0
    assert len(T.t) <= 256, len(T.t)
    return T, ids, big_tpl, big_glyph, big_badge, mini_tpl, mini_mid

# ---------------------------------------------------------------- strings (offset table)
STRINGS = [
    ("YOU", "YOU"), ("BOT1", "BOT 1"), ("BOT2", "BOT 2"), ("BOT3", "BOT 3"),
    ("DRAW", "DRAW"), ("DISC", "DISC"), ("HAND", "IN HAND"), ("ROUND", "ROUND"),
    ("TURN", "YOUR TURN"), ("PLACE", "A PLACE"),
    ("LAST", "LAST"), ("FLIP", "FLIP"), ("FIN", "FINISHED"), ("ROVER", "ROUND OVER"), ("WINS", "WINS"),
    ("TITLE", "TEN 85"), ("PRESSA", "PRESS A"), ("WIN", "YOU WIN"),
    ("PLAYERS", "PLAYERS"), ("EASY", "EASY"), ("MEDIUM", "MEDIUM"), ("HARD", "HARD"),
    ("START", "A START"), ("CHANGE", "ARROWS CHANGE"), ("ENDHINT", "A REMATCH  B SETUP"),
    ("P1", "P1"), ("P2", "P2"), ("P3", "P3"), ("P4", "P4"), ("PAD1", "PAD 1"), ("PAD2", "PAD 2"),
    ("CONT", "CONTINUE"), ("NEWM", "NEW MATCH"), ("WON", "WON"), ("OF", "OF"),
    ("TABLE", "TABLE"), ("GREEN", "GREEN"), ("BLUE", "BLUE"), ("RED", "RED"), ("PURPLE", "PURPLE"),
    ("NEWT", "NEW TABLE IN SETUP"),
]

# Table colors (decision 70: unlocked by matches won against bots, 0 / 1 / 5 / 10): palette entries 0 (felt) and 1 (shadow)
FELTS = [(rgb(0, 2, 1), rgb(0, 1, 0)), (rgb(0, 1, 2), rgb(0, 0, 1)), (rgb(2, 0, 0), rgb(1, 0, 0)), (rgb(1, 0, 2), rgb(1, 0, 1))]
FELT_WINS = [0, 1, 5, 10]

# The book (decision 80): four pages of rules (each ends with "^"), then the trophies' names.  It sits in the tile
# table's unused tail, after the last tile, so it costs no program ROM: the game reads it where the tiles are (the cart
# window at $A000 on the bare chip, the RAM copy at $4000 in the build OWL starts).  Capitals, digits and punctuation.
BOOK_RULES = [
    'HOW TO PLAY',
    '',
    'FILL YOUR TEN SLOTS, ACE TO 10.',
    'THEY ALL START FACE DOWN.',
    '',
    'ON YOUR TURN TAKE ONE CARD: THE DRAW PILE,',
    'THE DISCARD PILE, OR FLIP ONE OF YOUR',
    'HIDDEN SLOTS. BOTH PILE TOPS ARE FACE UP.',
    '',
    'A NUMBER GOES INTO ITS OWN SLOT. THE CARD',
    'IT UNCOVERS GOES NEXT, AND SO ON, UNTIL A',
    'CARD HAS NOWHERE TO GO.',
    '^',
    'WILD AND DEAD CARDS',
    '',
    'QUEENS AND KINGS ARE WILD: THEY GO INTO',
    'ANY HIDDEN SLOT (AN EMPTY ONE IF NONE IS',
    'HIDDEN).',
    '',
    'A NUMBER BUMPS A WILD OUT OF ITS SLOT, AND',
    'THE WILD GOES ON TO ANOTHER.',
    '',
    'JACKS AND JOKERS ARE DEAD, AND SO IS A',
    'NUMBER WHOSE SLOT IS ALREADY FACE UP: IT',
    'GOES ON THE DISCARD PILE AND YOUR TURN ENDS.',
    '^',
    'ROUNDS AND MATCHES',
    '',
    'WHEN SOMEONE FILLS ALL TEN SLOTS, THE',
    'OTHERS STILL PLAY THE REST OF THAT TURN.',
    'EVERYONE WHO FINISHES SCORES A POINT.',
    '',
    'FIRST TO 3 POINTS, ALONE AT THE TOP, WINS.',
    'A TIE AT THE TOP PLAYS ANOTHER ROUND.',
    '',
    'EASY BOTS JUST DRAW. MEDIUM BOTS SLIP NOW',
    'AND THEN. HARD BOTS READ BOTH PILES.',
    '^',
    'BUTTONS',
    '',
    'ARROWS     MOVE THE RING',
    'A          TAKE A CARD, PLACE A WILD',
    'START      THIS MENU',
    'HOLD OWL   BACK TO OWL',
    '',
    'THE MATCH IS SAVED WHEN EACH ROUND BEGINS:',
    'CONTINUE ON THE TITLE PICKS IT UP.',
    '',
    'TWO PADS: SET A SEAT TO PAD 2 IN SETUP.',
    '^',
]
TROPHIES = [
    'FIRST WIN',
    'CLEAN SWEEP: WIN 3 TO 0',
    'BEAT THREE HARD BOTS',
    'WIN AT A FULL TABLE',
    'COMEBACK: WIN FROM 2 DOWN',
    'TEN WINS',
]

def book_bytes():
    """The rules pages and the trophies' names as 0-ended strings (the tile table's tail)."""
    out = bytearray()
    for line in BOOK_RULES + TROPHIES:
        assert all(32 <= ord(ch) < 96 and (ch == " " or ch == "^" or ch in PUNCT or ch.isalnum()) for ch in line), \
            f"a character with no glyph in the font: {line!r}"
        out += line.encode() + b"\0"
    return bytes(out)


def emit_owsc(T, ids, big_tpl, big_glyph, big_badge, mini_tpl, mini_mid):
    L = []
    w = L.append
    w("// GENERATED by games/ten85/art/gen_art.py - do not edit.  Tile ids, palette and strings for the Ten 85 table screen.")
    w(f"// {len(T.t)} of 256 tiles used.  Tile table lives in the cart bank at TILE_HI*256.")
    w("const FONT_BASE = 0;   // tile id of ASCII 32 (space); tile = char - 32")
    assert ids['T_PIP_ON'] == ids['T_PIP_OFF'] - 1, "play.owsc's trophy page draws T_PIP_OFF - have"
    w(f"const T_PIP_ON = {ids['T_PIP_ON']};")
    w(f"const T_PIP_OFF = {ids['T_PIP_OFF']};")
    w(f"const BOOK_AT = {32 * len(T.t)};   // the book's offset in the tile table: rules pages, then the trophies")
    w(f"const TRO_AT = {32 * len(T.t) + sum(len(x) + 1 for x in BOOK_RULES)};   // the trophies' names")
    w("")
    w("data felt_c = [" + ", ".join(str(a) for a, b in FELTS) + "];   // table colors: green, blue, red, purple")
    w("data felt_s = [" + ", ".join(str(b) for a, b in FELTS) + "];")
    w("data felt_w = [" + ", ".join(str(n) for n in FELT_WINS) + "];   // matches won that unlock each")
    w("fn load_palette() {")
    for i, c in enumerate(PAL):
        w(f"    mmio_write(${0x10 + i:02X}, ${c:02X});")
    w("}")
    w("")
    def table(name, vals):
        w(f"data {name} = [" + ", ".join(str(v) for v in vals) + "];")
    # big templates: kind 0 empty, 1 back, 2 face
    table("big_tpl", big_tpl["empty"] + big_tpl["back"] + big_tpl["face"])
    table("big_glyph", big_glyph)       # rank*6 + (row-1)*2 + (col-1)
    table("big_badge", big_badge)       # (rank-1)*2 + (col-1)
    table("mini_tpl", mini_tpl["empty"] + mini_tpl["back"] + mini_tpl["face"])
    table("mini_mid", mini_mid)         # rank*2 + col
    table("ring_t", ids["RING"])        # TL T TR L R BL B BR
    # strings
    off = 0; blob = ""
    for name, s in STRINGS:
        w(f"const S_{name} = {off};")
        w(f"const L_{name} = {len(s)};")
        blob += s; off += len(s)
    assert off <= 256, f"the strings take {off} bytes; offsets are one byte"
    w(f'data str_all = "{blob}";')
    return "\n".join(L) + "\n"

def write_png(path, T, scale=4):
    """Tile sheet as a PNG, written with the standard library only (no imaging package needed)."""
    import zlib, struct
    cols = 16
    rows = (len(T.t) + cols - 1) // cols
    W, H = cols * 8 * scale, rows * 8 * scale
    def c6(v): return bytes((((v >> 4) & 3) * 85, ((v >> 2) & 3) * 85, (v & 3) * 85))
    bg = bytes((40, 40, 40))
    raw = bytearray()
    for y in range(H):
        raw.append(0)
        ty, py = divmod(y // scale, 8)
        for x in range(W):
            tx, px = divmod(x // scale, 8)
            i = ty * cols + tx
            raw += c6(PAL[T.t[i][py * 8 + px]]) if i < len(T.t) else bg
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)

def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    out.mkdir(parents=True, exist_ok=True)
    T, ids, *rest = build()
    (out / "tiles.bin").write_bytes(T.blob())
    (out / "ten85_art.owsc").write_text(emit_owsc(T, ids, *rest))
    write_png(out / "tilesheet.png", T)
    print(f"{len(T.t)} tiles used of 256; tiles.bin {8192} bytes -> {out}")

if __name__ == "__main__":
    main()
