#!/usr/bin/env python3
"""Build the hardware demo image.

  python3 tools/build_hwdemo.py [outdir]        (default build/)

Regenerates the art (demos/hwdemo/gen_art.py), compiles demos/hwdemo/hwdemo.owsc and writes <outdir>/hwdemo.img:
the 2 KB start map (cart $9800-$9FFF, slot A), the 8 KB tile table (cart $A000-$BFFF, slot B) and the 16 KB program
($C000-$FFFF), 26 KB in all, loaded at $9800:
    python3 emu/oq85_emu.py build/hwdemo.img --base 0x9800 --window               (window: arrows, Z = A, X = B)
    python3 emu/oq85_emu.py build/hwdemo.img --base 0x9800 --frames 600 --wav build/hwdemo.wav   (10 s of sound)
"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "demos" / "hwdemo"
BASE = 0x9800


def build(out=ROOT / "build", name="hwdemo"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(D / "gen_art.py"), str(D)], check=True)
    prog, mp = out / f"{name}_prog.bin", out / f"{name}.map.json"
    subprocess.run([sys.executable, str(ROOT / "lang" / "owsc.py"), str(D / "hwdemo.owsc"), "--bin", "-o", str(prog),
                    "--map", str(mp)], check=True, stdout=subprocess.DEVNULL)
    m, t, p = (D / "map.bin").read_bytes(), (D / "tiles.bin").read_bytes(), prog.read_bytes()
    assert len(m) == 0x800 and len(t) == 0x2000 and len(p) == 0x4000
    img = out / f"{name}.img"
    img.write_bytes(m + t + p)
    return img, mp


if __name__ == "__main__":
    img, _ = build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build")
    print(f"{img}: map 2048 + tiles 8192 + program 16384 bytes (load at $9800)")
    print(f"play it in a window:  python3 emu/oq85_emu.py {img.relative_to(ROOT) if img.is_relative_to(ROOT) else img} --base 0x9800 --window")
