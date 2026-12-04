#!/usr/bin/env python3
"""Check the Ten 85 table screen: build it, run it on the emulator, and compare against an
independent Python drawing of the same snapshot.

  1. the tile map in RAM ($7000-$77FF) equals the map the Python layout code expects
  2. the OAM entry for the cursor is right and the other sprites are parked off screen
  3. the 400x200 frame the picture chip produced equals a frame composed in Python from the tile
     table, the map, the palette and the cursor sprite (pixel for pixel)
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
    mat(18, 0, 2, 3, 4, None, True); mat(1, 6, 1, 3, 4, None, True); mat(35, 6, 3, 3, 4, None, True)
    mat(13, 14, 0, 5, 6, None, False)
    big(18, 8, FACE, S["draw_top"]); big(23, 8, FACE, S["hand"]); big(28, 8, FACE, S["disc_top"])
    text(18, 7, "DRAW"); text(23, 7, "HAND"); text(28, 7, "DISCARD")
    num(19, 13, S["draw_n"]); num(29, 13, S["disc_n"])
    sc = S["scores"]
    text(11, 0, "BOT 2"); text(11, 2, "PTS"); num(15, 2, sc[2])
    text(1, 4, "BOT 1"); text(7, 4, "PTS"); num(11, 4, sc[1])
    text(35, 4, "BOT 3"); text(41, 4, "PTS"); num(45, 4, sc[3])
    text(1, 15, "YOU"); text(1, 17, "PTS"); num(5, 17, sc[0])
    text(1, 19, "ROUND"); num(7, 19, S["round"]); text(1, 21, "FIRST TO 3"); text(1, 23, "YOUR TURN")
    text(38, 15, "A PLACE"); text(38, 17, "B BACK"); text(1, 1, "TEN 85")
    return m

exp = expected_map()
got = [[emu.mem[0x7000 + r * 64 + c] for c in range(64)] for r in range(32)]
bad = [(r, c, got[r][c], exp[r][c]) for r in range(32) for c in range(64) if got[r][c] != exp[r][c]]
check("tile map in RAM equals the Python layout", not bad, f"{len(bad)} cells differ, first {bad[:3]}")

# ---- sprites -------------------------------------------------------------------------------
k = S["hand"] - 1
r, c = divmod(k, 5)
cx = 116 + 40 * c
want = [152 if r else 104, cx & 0xFF, ids["T_ARROW"], 16 if cx > 255 else 0]
check("cursor sprite entry", [emu.mem[0x7800 + i] for i in range(4)] == want,
      f"{[emu.mem[0x7800 + i] for i in range(4)]} vs {want}")
check("other 31 sprites parked off screen", all(emu.mem[0x7800 + 4 * i] == 0xF0 for i in range(1, 32)))

# ---- the whole frame, composed in Python -----------------------------------------------------
tiles = T.t
pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
fb = [[None] * 400 for _ in range(200)]
for y in range(200):
    for x in range(400):
        t = exp[y // 8][x // 8]
        fb[y][x] = tiles[t][(y % 8) * 8 + (x % 8)]
sx, sy = cx, want[0]
arrow = tiles[ids["T_ARROW"]]
for dy in range(8):
    for dx in range(8):
        v = arrow[dy * 8 + dx]
        if v and sy + dy < 200 and sx + dx < 400:
            fb[sy + dy][sx + dx] = v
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
