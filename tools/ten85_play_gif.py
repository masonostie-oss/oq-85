#!/usr/bin/env python3
"""Record a scripted stretch of Ten 85 play mode as an animated GIF that plays at the speed of the real chip (60 pictures a
second), to judge the pacing without the slow emulator window.

  python3 tools/ten85_play_gif.py [out.gif] [--seed N] [--pace 100] [--turns 4] [--scale 2]

A scripted player takes the draw pile on every turn of its own (and puts a Queen or King in the first slot offered); the GIF
covers --turns turns in all (yours, then the bots').  Every second emulated frame is kept and shown for 1/30 s (the delays
alternate 30, 30 and 40 ms, which averages exactly that), so the beats play at the real speed.  Needs Pillow.
Takes about a third of a second of computer time per frame: 4 turns at pace 100 are about 700 frames, a few minutes.
"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "games" / "ten85" / "art"))
import build_ten85  # noqa: E402
from oq85_emu import OQ85Emulator, rgb222_to_rgb888  # noqa: E402
from PIL import Image  # noqa: E402
import gen_art  # noqa: E402

P_A = 16


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(ROOT / "build" / "ten85_play_pace.gif"))
    ap.add_argument("--seed", type=int, default=279)
    ap.add_argument("--pace", type=int, default=100)
    ap.add_argument("--turns", type=int, default=4)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--max-frames", type=int, default=3000)
    a = ap.parse_args()
    img, mp = build_ten85.build("play", ROOT / "build", name="play_pace_gif", seed=a.seed, levels=["easy", "medium", "hard"],
                                timed=False, pace=a.pace)
    sym = json.loads(mp.read_text())
    V = sym["vars"]
    e = OQ85Emulator()
    e.load_rom(img.read_bytes(), base_addr=0xA000)
    e.pad_in = 0
    pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
    flat = [c for rgb in pal for c in rgb] + [0] * (768 - 48)
    index = {v: i for i, v in enumerate(pal)}
    shots, held, sources, last_turn_marker, think = [], 0, 0, None, 0
    while e.frames < a.max_frames:
        e.run(max_cycles=1 << 40, frames=1, stop_on_halt=False)
        if held:
            held -= 1
            if not held:
                e.pad_in = 0
        waiting = e.mem[V["in_wait"]] == 1
        kind = e.mem[V["wait_kind"]]
        if waiting and not held:
            if kind in (1, 2):
                think += 1
                if think >= 40:                  # a person takes about two thirds of a second to decide
                    if kind == 1:
                        sources += 1
                        if sources > 1:
                            break                # your second turn begins: the stretch is over
                    e.pad_in = P_A
                    held = 3
                    think = 0
            elif kind == 3:
                break
        if e.frames % 2 == 0:
            w, h, fb = e.render_frame()
            im = Image.new("P", (w, h))
            im.putpalette(flat)
            im.putdata([index[p] for p in fb])
            if a.scale != 1:
                im = im.resize((w * a.scale, h * a.scale), Image.NEAREST)
            shots.append(im)
    n = len(shots)
    durations = [(30, 30, 40)[i % 3] for i in range(n)]
    durations[-1] = 3000
    shots[0].save(a.out, save_all=True, append_images=shots[1:], duration=durations, loop=0, optimize=False)
    print(f"{a.out}: {n} pictures, {e.frames} frames = {e.frames / 60:.1f} s at the speed of the chip")


if __name__ == "__main__":
    main()
