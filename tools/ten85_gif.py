#!/usr/bin/env python3
"""Record Ten 85 watch mode (four bots playing a whole match) as an animated GIF, from the emulator.

  python3 tools/ten85_gif.py [out.gif] [--seed N] [--levels hard,hard,medium,easy] [--scale 2]

Needs the Pillow package (pip install pillow); nothing else in the repo does.  The program runs with a short pause
after each turn (5 frames); a picture is kept whenever the tile map has changed and then held still for two frames.
"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "games" / "ten85" / "art"))
import build_ten85  # noqa: E402
from oq85_emu import OQ85Emulator, rgb222_to_rgb888  # noqa: E402
from PIL import Image  # noqa: E402
import gen_art  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(ROOT / "build" / "ten85_watch.gif"))
    ap.add_argument("--seed", type=int, default=279)
    ap.add_argument("--levels", default="hard,hard,medium,easy")
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--max-frames", type=int, default=6000)
    a = ap.parse_args()
    img, mp = build_ten85.build("watch", ROOT / "build", name="watch_gif", seed=a.seed, pause=5,
                                levels=a.levels.split(","))
    e = OQ85Emulator()
    e.load_rom(img.read_bytes(), base_addr=0xA000)
    pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
    flat = [c for rgb in pal for c in rgb] + [0] * (768 - 48)
    index = {v: i for i, v in enumerate(pal)}
    shots, last_kept, prev, still = [], None, None, 0
    while e.frames < a.max_frames:
        e.run(max_cycles=1 << 40, frames=1, stop_on_halt=False)
        cur = bytes(e.mem[0x7000:0x7800])
        still = still + 1 if cur == prev else 0
        prev = cur
        if still >= 2 and cur != last_kept:
            w, h, fb = e.render_frame()
            im = Image.new("P", (w, h))
            im.putpalette(flat)
            im.putdata([index[p] for p in fb])
            if a.scale != 1:
                im = im.resize((w * a.scale, h * a.scale), Image.NEAREST)
            shots.append(im)
            last_kept = cur
        if e.halted_wai and still >= 3:
            break
    durations = [1200] + [450] * (len(shots) - 2) + [4000]
    shots[0].save(a.out, save_all=True, append_images=shots[1:], duration=durations[:len(shots)], loop=0, optimize=True)
    print(f"{a.out}: {len(shots)} pictures, {e.frames} frames of emulated time")


if __name__ == "__main__":
    main()
