#!/usr/bin/env python3
"""Hardware demo art and tables.

  python3 gen_art.py [outdir]      (default: this folder)

Writes
  tiles.bin            8192 bytes: 256 tiles, 4 bits per pixel (32 bytes a tile, high nibble = left pixel).
                       Goes in the cart window at $A000 (slot B of the Platform Contract); the PPU reads it there.
  map.bin              2048 bytes: the 64 x 32 tile map the demo starts from.  Goes in the cart at $9800 (slot A);
                       the program copies it to RAM ($7000) with one DMA copy and then writes the live text into it.
  _hwdemo_art.owsc     constants and data tables for demos/hwdemo/hwdemo.owsc (generated, not committed)
  tilesheet.png        the tiles, 4x, for looking at
The same module is imported by tools/hwdemo_model.py, the independent picture and sound model.
"""
import re, sys, zlib, struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent / "lang" / "oq85_kit.owsc"

def rgb(r, g, b): return (r << 4) | (g << 2) | b

# ---------------------------------------------------------------- palettes (RGB222)
BASE_PAL = [
    rgb(0, 0, 1),   # 0 night sky (and "nothing" for sprites and for the priority test)
    rgb(3, 3, 3),   # 1 white
    rgb(2, 2, 2),   # 2 grey
    rgb(1, 1, 1),   # 3 dark grey (mortar)
    rgb(2, 0, 0),   # 4 brick dark
    rgb(3, 1, 0),   # 5 brick
    rgb(0, 2, 0),   # 6 green
    rgb(1, 3, 1),   # 7 light green
    rgb(3, 0, 0),   # 8  \
    rgb(3, 3, 0),   # 9   | the rainbow stripe: these four rotate every 4 frames (palette cycling)
    rgb(0, 3, 0),   # 10  |
    rgb(0, 2, 3),   # 11 /
    rgb(3, 2, 0),   # 12 gold
    rgb(3, 0, 3),   # 13 magenta
    rgb(1, 2, 3),   # 14 sky blue
    rgb(0, 0, 0),   # 15 black
]
# entries 0-6 from line 152 down: "under water" (one DMA copy into the palette during the blank of line 151)
WATER_PAL = [rgb(0, 1, 2), rgb(2, 3, 3), rgb(1, 2, 3), rgb(0, 0, 2), rgb(1, 0, 2), rgb(2, 1, 3), rgb(0, 1, 3)]
SKY, WHITE, GREY, DGREY, BRICK_D, BRICK, GREEN, LGREEN, C0, C1, C2, C3, GOLD, MAGENTA, SKYBLUE, BLACK = range(16)

# ---------------------------------------------------------------- layout (shared with the program and the model)
STATUS_LINES = 24          # lines 0-23: the status bar, scroll 0,0; from line 24 the scrolled playfield
WATER_LINE = 152           # palette entries 0-6 change from this line
ROW_Y = 100                # nine balls on this line: the ninth is one too many
ROW_X0, ROW_DX, ROW_N = 40, 24, 9
FLIP_Y, FLIP_X = 3, [344, 356, 368, 380]     # four copies of one tile: plain, x flip, y flip, both (X > 255: x_hi)
GHOST_Y = [118, 126]       # two sprites behind the background (colour 0 shows them, anything else hides them)
SHIP_X0, SHIP_Y0 = 24, 60
X_MAX, Y_MIN, Y_MAX = 392, 24, 192
N_BOUNCE = 16
MUSIC_EVERY = 8            # frames per music step

# text cells (col, row) the program fills in
TXT_FRAME = (36, 0)        # 4 hex digits
TXT_PAD = (5, 1)           # 8 binary digits, bit 7 first
TXT_OVF = (19, 1)
TXT_SCX = (26, 1)          # 3 hex digits
TXT_SCY = (35, 1)          # 2 hex digits

# ---------------------------------------------------------------- tiles
class Tiles:
    def __init__(self):
        self.t = [tuple([0] * 64)]       # tile 0: blank (colour 0)
    def put(self, idx, px):
        px = tuple(px)
        assert len(px) == 64 and all(0 <= v < 16 for v in px)
        while len(self.t) <= idx:
            self.t.append(tuple([0] * 64))
        self.t[idx] = px
        return idx
    def blob(self):
        out = bytearray()
        for i in range(256):
            px = self.t[i] if i < len(self.t) else (0,) * 64
            for y in range(8):
                for x in range(0, 8, 2):
                    out.append((px[y * 8 + x] << 4) | px[y * 8 + x + 1])
        return bytes(out)


def pic(rows, colours):
    """8 strings of 8 chars -> 64 colour indices; colours maps a char to a colour ('.' = 0)."""
    assert len(rows) == 8 and all(len(r) == 8 for r in rows), rows
    return [colours.get(ch, 0) if ch != "." else 0 for r in rows for ch in r]


def kit_font():
    rows = [[int(b[1:], 2) for b in re.findall(r"%[01]{8}", ln)]
            for ln in KIT.read_text().splitlines() if ln.strip().startswith(".byte") and "%" in ln]
    assert len(rows) == 36
    return dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", rows))

PUNCT = {
    ":": ["........", "..##....", "..##....", "........", "........", "..##....", "..##....", "........"],
    "-": ["........", "........", "........", ".######.", "........", "........", "........", "........"],
    "/": ["......##", ".....##.", "....##..", "...##...", "..##....", ".##.....", "##......", "........"],
    ".": ["........", "........", "........", "........", "........", "..##....", "..##....", "........"],
}

# tile ids beyond the font (font = ASCII 32-90 at ids 0-58, id = char - 32)
T_SEP, T_STAR, T_STAR2, T_RAINBOW, T_BRICK, T_BRICK2, T_GRASS, T_CHECK_A, T_CHECK_B, T_MARK = range(64, 74)
S_SHIP, S_BALL_M, S_BALL_G, S_BALL_S, S_FLIP, S_GHOST = range(96, 102)


def build_tiles():
    T = Tiles()
    font = kit_font()
    for code in range(32, 91):
        ch = chr(code)
        if ch in font:
            px = [WHITE if (font[ch][y] >> (7 - x)) & 1 else SKY for y in range(8) for x in range(8)]
        elif ch in PUNCT:
            px = pic(PUNCT[ch], {"#": WHITE})
        else:
            px = [SKY] * 64
        T.put(code - 32, px)
    T.put(T_SEP, pic(["........"] * 6 + ["########", "........"], {"#": GREY}))
    T.put(T_STAR, pic(["........", "........", "...#....", "..###...", "...#....", "........", "........", "........"], {"#": WHITE}))
    T.put(T_STAR2, pic(["........", "......#.", "........", "........", "........", "........", ".#......", "........"], {"#": SKYBLUE}))
    # rainbow stripe: diagonal bands of the four cycling colours
    T.put(T_RAINBOW, [C0 + ((x + y) // 2) % 4 for y in range(8) for x in range(8)])
    T.put(T_BRICK, pic(["bbbbbbbm", "BBBBBBBm", "BBBBBBBm", "mmmmmmmm",
                        "bbbmbbbb", "BBBmBBBB", "BBBmBBBB", "mmmmmmmm"], {"b": BRICK, "B": BRICK_D, "m": DGREY}))
    T.put(T_BRICK2, pic(["bbbbbbbm", "BBBBBBBm", "BBBBBBBm", "mmmmmmmm",
                         "bbbmbbbb", "BBBmBBBB", "BBBmBGBB", "mmmmmmmm"], {"b": BRICK, "B": BRICK_D, "m": DGREY, "G": GREEN}))
    T.put(T_GRASS, pic([".l...l..", ".l.l.ll.", "llllllll", "gggggggg",
                        "glgggggl", "gggggggg", "ggglgggg", "gggggggg"], {"l": LGREEN, "g": GREEN}))
    T.put(T_CHECK_A, [GREEN if ((x // 4) + (y // 4)) % 2 == 0 else LGREEN for y in range(8) for x in range(8)])
    T.put(T_CHECK_B, [LGREEN if ((x // 4) + (y // 4)) % 2 == 0 else GREEN for y in range(8) for x in range(8)])
    T.put(T_MARK, pic(["#.......", "#.......", "#.......", "#.......", "#.......", "#.......", "#.......", "#......."], {"#": GREY}))
    # sprites (colour 0 = see-through)
    T.put(S_SHIP, pic(["..g.....", "..gg....", "wwggg...", "wwgggmm.", "wwgggmm.", "wwggg...", "..gg....", "..g....."],
                      {"g": GOLD, "w": WHITE, "m": MAGENTA}))
    ball = ["..cccc..", ".cwccccc"[:8], "cwwccccc", "cwcccccc", "cccccccc", "cccccccc", ".cccccc.", "..cccc.."]
    ball[1] = ".cwcccc."
    for t, c in ((S_BALL_M, MAGENTA), (S_BALL_G, GOLD), (S_BALL_S, SKYBLUE)):
        T.put(t, pic(ball, {"c": c, "w": WHITE}))
    # flip test: an asymmetric shape (a flag on a pole, a foot to the right)
    T.put(S_FLIP, pic(["gggg....", "gggggg..", "gggg....", "g.......", "g.......", "g.......", "g.......", "gwww...."],
                      {"g": GOLD, "w": WHITE}))
    T.put(S_GHOST, pic(["..wwww..", ".wwwwww.", "wwkwwkww", "wwkwwkww", "wwwwwwww", "wwwwwwww", "wwwwwwww", "w.ww.ww."],
                       {"w": WHITE, "k": BLACK}))
    return T


# ---------------------------------------------------------------- the starting tile map
def text(m, col, row, s):
    for i, ch in enumerate(s):
        m[row][col + i] = ord(ch) - 32


def build_map():
    m = [[0] * 64 for _ in range(32)]
    text(m, 1, 0, "OQ 85 HARDWARE DEMO")
    text(m, 30, 0, "FRAME")
    text(m, 1, 1, "PAD")
    text(m, 15, 1, "OVF")
    text(m, 22, 1, "SCX")
    text(m, 31, 1, "SCY")
    for c in range(64):
        m[2][c] = T_SEP
    seed = 0x2B
    for r in range(3, 13):                       # sky with stars
        for c in range(64):
            seed = (seed * 37 + 11) & 0xFF
            m[r][c] = T_STAR if seed < 10 else (T_STAR2 if seed < 22 else 0)
    for c in range(0, 64, 8):                    # column numbers: the scroll wraps at 512 pixels = 64 columns
        text(m, c, 7, "%02X" % c)
        m[8][c] = T_MARK
    text(m, 20, 10, "SCROLL 512 X 256")
    for c in range(64):
        m[13][c] = T_RAINBOW
    for r in range(14, 21):                      # brick wall with windows (colour 0: the ghosts show through)
        for c in range(64):
            window = (c % 8) in (2, 3, 4, 5) and 15 <= r <= 19
            m[r][c] = 0 if window else (T_BRICK2 if (c * 7 + r * 3) % 11 == 0 else T_BRICK)
    for c in range(64):
        m[21][c] = T_GRASS
    for r in range(22, 32):
        for c in range(64):
            m[r][c] = T_CHECK_A if (c + r) % 2 == 0 else T_CHECK_B
    text(m, 6, 24, "ROW OF 9: THE 9TH IS ONE TOO MANY")
    text(m, 6, 26, "ARROWS MOVE THE SHIP  A BEEP  B FLIP")
    return m


# ---------------------------------------------------------------- moving things: starting values
def bouncers():
    """16 balls: x (0-392), y (24-192), speeds, directions (bit 0 left, bit 1 up), tile."""
    out = []
    s = 0x5D
    for i in range(N_BOUNCE):
        s = (s * 73 + 29) & 0xFFFF
        x = 8 + (s >> 3) % 380
        s = (s * 73 + 29) & 0xFFFF
        y = Y_MIN + (s >> 4) % (Y_MAX - Y_MIN)
        dx = 1 + i % 3
        dy = 1 + (i >> 1) % 2
        d = i & 3
        out.append(dict(x=x, y=y, dx=dx, dy=dy, d=d, t=(S_BALL_M, S_BALL_G, S_BALL_S)[i % 3]))
    return out


# ---------------------------------------------------------------- music: 32 steps, one every 8 frames
def pulse_period(hz): return round(500000 / hz) - 1
def wave_period(hz): return round(125000 / hz) - 1
NOTE = {"A2": 110.0, "C3": 130.81, "D3": 146.83, "E3": 164.81, "G3": 196.0, "A3": 220.0,
        "C4": 261.63, "D4": 293.66, "E4": 329.63, "G4": 392.0, "A4": 440.0, "C5": 523.25, "D5": 587.33, "E5": 659.26}
LEAD = "A4 . C5 . E5 . D5 C5 A4 . G4 . A4 . . . C5 . D5 . E5 . G4 . A4 . E4 . A4 . . .".split()
BASS = "A2 . A2 . A2 . A2 . G3 . G3 . A2 . A2 . C3 . C3 . D3 . D3 . E3 . E3 . A2 . A2 .".split()
DRUM = [1, 0, 3, 0, 2, 0, 3, 0] * 4            # 1 kick, 2 snare, 3 hat
DRUM[30] = 2
LEAD_ENV, BASS_VOL = 0xB2, 1                    # pulse 2: volume 11 fading at speed 2; wave at full volume
DRUM_SET = {1: (0x48, 0xF1), 2: (0x14, 0xC2), 3: (0x82, 0x61)}   # (noise rate, envelope)
WAVE = [8, 10, 12, 14, 15, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0, 0, 1, 2, 3, 4, 5, 6, 7, 7, 8, 8]

def music_tables():
    lead = [pulse_period(NOTE[n]) if n != "." else 0 for n in LEAD]
    bass = [wave_period(NOTE[n]) if n != "." else 0 for n in BASS]
    return lead, bass, DRUM


# ---------------------------------------------------------------- output
def emit_owsc(path):
    b = bouncers()
    lead, bass, drum = music_tables()
    L = ["// GENERATED by demos/hwdemo/gen_art.py - do not edit.", ""]
    def const(n, v): L.append(f"const {n} = {v};")
    for n in ("T_SEP T_STAR T_STAR2 T_RAINBOW T_BRICK T_BRICK2 T_GRASS T_CHECK_A T_CHECK_B T_MARK "
              "S_SHIP S_BALL_M S_BALL_G S_BALL_S S_FLIP S_GHOST").split():
        const(n, globals()[n])
    for n in ("ROW_Y ROW_X0 ROW_DX ROW_N FLIP_Y SHIP_X0 SHIP_Y0 N_BOUNCE").split():
        const(n, globals()[n])
    const("GHOST_Y0", GHOST_Y[0]); const("GHOST_Y1", GHOST_Y[1])
    const("X_MAX_LO", X_MAX - 256); const("Y_MIN", Y_MIN); const("Y_MAX", Y_MAX)
    const("LEAD_ENV", LEAD_ENV); const("BASS_VOL", BASS_VOL)
    for n, (c, r) in (("FRAME", TXT_FRAME), ("PAD", TXT_PAD), ("OVF", TXT_OVF), ("SCX", TXT_SCX), ("SCY", TXT_SCY)):
        const(f"TX_{n}", c); const(f"TY_{n}", r)
    def data(n, vals):
        assert len(vals) <= 256 and all(0 <= v < 256 for v in vals), n
        L.append(f"data {n} = [{', '.join(str(v) for v in vals)}];")
    data("base_pal", BASE_PAL)
    data("water_pal", WATER_PAL)
    data("wave_tab", [(WAVE[i] << 4) | WAVE[i + 1] for i in range(0, 32, 2)])
    data("b_xlo", [x["x"] & 255 for x in b]); data("b_xhi", [x["x"] >> 8 for x in b])
    data("b_y", [x["y"] for x in b]); data("b_dx", [x["dx"] for x in b]); data("b_dy", [x["dy"] for x in b])
    data("b_d", [x["d"] for x in b]); data("b_t", [x["t"] for x in b])
    data("flip_x", [x & 255 for x in FLIP_X])
    data("m_lead_lo", [p & 255 for p in lead]); data("m_lead_hi", [p >> 8 for p in lead])
    data("m_bass_lo", [p & 255 for p in bass]); data("m_bass_hi", [p >> 8 for p in bass])
    data("m_drum", drum)
    data("d_rate", [0] + [DRUM_SET[k][0] for k in (1, 2, 3)]); data("d_env", [0] + [DRUM_SET[k][1] for k in (1, 2, 3)])
    path.write_text("\n".join(L) + "\n")


def write_png(path, T, scale=4):
    cols, rows = 16, 16
    w, h = cols * 8 * scale, rows * 8 * scale
    def c8(v): return bytes((((v >> 4) & 3) * 85, ((v >> 2) & 3) * 85, (v & 3) * 85))
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        ty, py = divmod(y // scale, 8)
        for x in range(w):
            tx, px = divmod(x // scale, 8)
            i = ty * cols + tx
            t = T.t[i] if i < len(T.t) else (0,) * 64
            raw += c8(BASE_PAL[t[py * 8 + px]])
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    out.mkdir(parents=True, exist_ok=True)
    T = build_tiles()
    (out / "tiles.bin").write_bytes(T.blob())
    (out / "map.bin").write_bytes(bytes(v for row in build_map() for v in row))
    emit_owsc(out / "_hwdemo_art.owsc")
    write_png(out / "tilesheet.png", T)


if __name__ == "__main__":
    main()
