#!/usr/bin/env python3
"""Check the Ten 85 table screen: build it, run it on the emulator, and compare against an
independent Python drawing of the same snapshot.

  1. the tile map in RAM ($7000-$77FF) equals the map the Python layout code expects
  2. no sprite is showing (the cursor is a ring of tiles; all 32 sprites are parked off screen)
  3. the 400x200 frame the picture chip produced equals a frame composed in Python from the tile
     table, the map and the palette (pixel for pixel)
  4. the tile table the program saw really came from the cart window (the PPU read it from $A000)
Run: python3 tools/test_ten85_screen.py
"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "games" / "ten85" / "art")); sys.path.insert(0, str(ROOT / "games" / "ten85"))
import gen_art, gen_snapshot
from oq85_emu import OQ85Emulator, rgb222_to_rgb888

fails = 0
def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok: fails += 1

# ---- build and run -------------------------------------------------------------------------
out = ROOT / "build"
subprocess.run([sys.executable, str(ROOT / "tools" / "build_ten85.py"), "table", str(out)], check=True,
               stdout=subprocess.DEVNULL)
emu = OQ85Emulator()
emu.load_rom((out / "table.img").read_bytes(), base_addr=0xA000)
emu.run(max_cycles=1 << 40, frames=4)
w, h, frame = emu.render_frame()

# ---- the expected screen, from the art generator's own tables ------------------------------
T, ids, big_tpl, big_glyph, big_badge, mini_tpl, mini_mid = gen_art.build()
S = gen_snapshot.snapshot()
EMPTY, BACK, FACE = 0, 1, 2

def expected_map():
    m = [[0] * 64 for _ in range(32)]
    def big(col, row, kind, rank):
        for y in range(5):
            for x in range(4):
                if kind == FACE:
                    t = big_glyph[rank * 6 + (y - 1) * 2 + (x - 1)] if 1 <= y <= 3 and 1 <= x <= 2 else big_tpl["face"][y * 4 + x]
                elif kind == BACK:
                    t = big_badge[(rank - 1) * 2 + (x - 1)] if y == 2 and 1 <= x <= 2 else big_tpl["back"][y * 4 + x]
                else:
                    t = big_tpl["empty"][y * 4 + x]
                m[row + y][col + x] = t
    def mini(col, row, kind, rank):
        for y in range(3):
            for x in range(2):
                if kind == FACE:
                    t = mini_mid[rank * 2 + x] if y == 1 else mini_tpl["face"][y * 2 + x]
                else:
                    t = mini_tpl["back" if kind == BACK else "empty"][y * 2 + x]
                m[row + y][col + x] = t
    def mat(col0, row0, seat, cell_w, cell_h, drawer, mini_cards):
        for s in range(10):
            col = col0 + (s % 5) * cell_w; row = row0 + (s // 5) * cell_h
            state, card = S["f"][seat * 10 + s], S["c"][seat * 10 + s]
            if mini_cards:
                mini(col, row, [BACK, FACE, EMPTY][state], card if state == 1 else 0)
            else:
                big(col, row, [BACK, FACE, EMPTY][state], card if state == 1 else s + 1)
    def text(col, row, s):
        for i, ch in enumerate(s):
            m[row][col + i] = ord(ch) - 32
    def num(col, row, n):
        if n >= 10:
            m[row][col], m[row][col + 1] = n // 10 + 16, n % 10 + 16
        else:
            m[row][col], m[row][col + 1] = n + 16, 0
    def pips(col, row, n):
        for i in range(3):
            m[row][col + i] = ids["T_PIP_ON"] if i < min(n, 3) else ids["T_PIP_OFF"]
    def ring(k):
        r, c = divmod(k, 5)
        cx, cy = 13 + 5 * c, 13 + 6 * r
        R = ids["RING"]
        m[cy - 1][cx - 1], m[cy - 1][cx + 4], m[cy + 5][cx - 1], m[cy + 5][cx + 4] = R[0], R[2], R[5], R[7]
        for i in range(4):
            m[cy - 1][cx + i], m[cy + 5][cx + i] = R[1], R[6]
        for i in range(5):
            m[cy + i][cx - 1], m[cy + i][cx + 4] = R[3], R[4]
    sc = S["scores"]
    for col, seat, name in ((1, 1, "BOT 1"), (18, 2, "BOT 2"), (35, 3, "BOT 3")):
        text(col, 1, name); pips(col + 6, 1, sc[seat]); mat(col, 2, seat, 3, 4, None, True)
    text(13, 10, "YOU"); pips(17, 10, sc[0]); text(28, 10, "YOUR TURN"); text(41, 10, "ROUND"); num(47, 10, S["round"])
    mat(13, 13, 0, 5, 6, None, False)
    big(1, 13, FACE, S["draw_top"]); text(1, 19, "DRAW"); num(2, 20, S["draw_n"])
    big(7, 13, FACE, S["disc_top"]); text(7, 19, "DISC"); num(8, 20, S["disc_n"])
    big(41, 13, FACE, S["hand"]); text(41, 19, "IN HAND"); text(41, 22, "A PLACE")
    ring(S["hand"] - 1)
    return m

exp = expected_map()
got = [[emu.mem[0x7000 + r * 64 + c] for c in range(64)] for r in range(32)]
bad = [(r, c, got[r][c], exp[r][c]) for r in range(32) for c in range(64) if got[r][c] != exp[r][c]]
check("tile map in RAM equals the Python layout", not bad, f"{len(bad)} cells differ, first {bad[:3]}")

# ---- sprites -------------------------------------------------------------------------------
check("all 32 sprites parked off screen", all(emu.mem[0x7800 + 4 * i] == 0xF0 for i in range(32)))

# ---- the whole frame, composed in Python -----------------------------------------------------
tiles = T.t
pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
fb = [[None] * 400 for _ in range(200)]
for y in range(200):
    for x in range(400):
        t = exp[y // 8][x // 8]
        fb[y][x] = tiles[t][(y % 8) * 8 + (x % 8)]
mismatch = 0; first = None
for y in range(200):
    for x in range(400):
        if pal[fb[y][x]] != frame[y * w + x]:
            mismatch += 1
            first = first or (x, y)
check("frame equals the Python-composed picture", mismatch == 0, f"{mismatch} pixels differ, first at {first}")

# ---- registers: the tile table was read from the cart window, not RAM --------------------------
check("PPU_TILE_HI points into the cart window", emu.tile_hi == 0xA0 and 0x81 <= emu.tile_hi < 0xC0)
check("tile table bytes at $A000 are the generated ones", bytes(emu.mem[0xA000:0xC000]) == T.blob())
check("display, background and sprites enabled", emu.ppu_ctrl == 0x8C)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
