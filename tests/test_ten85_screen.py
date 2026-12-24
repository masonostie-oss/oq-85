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

# ---- the expected screen, from the independent model (tools/ten85_screen_model.py) --------------
import ten85_screen_model as model
T = model.T
S = gen_snapshot.snapshot()

exp = model.static_map(S)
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
