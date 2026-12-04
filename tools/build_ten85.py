#!/usr/bin/env python3
"""Build a Ten 85 program image.

  python3 tools/build_ten85.py table [outdir]

Regenerates the art, joins the OWSC sources (no include in OWSC yet), compiles, and writes
  <outdir>/table.img   tile table at $A000 followed by the program at $C000, to run with:
                       python3 emu/oq85_emu.py table.img --base 0xA000 --frames 3 --bmp table.bmp
"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
T = ROOT / "games" / "ten85"

def run(*a):
    subprocess.run([sys.executable, *map(str, a)], check=True)

def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "table"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "build"
    out.mkdir(parents=True, exist_ok=True)
    if what != "table":
        raise SystemExit("usage: build_ten85.py table [outdir]")
    run(T / "art" / "gen_art.py", T / "art")
    run(T / "art" / "gen_snapshot.py")
    src = "\n".join((T / "art" / n).read_text() for n in ("ten85_art.owsc", "ten85_snap.owsc")) \
        + "\n" + (T / "ui" / "table.owsc").read_text()
    joined = T / "ui" / "_table_joined.owsc"          # next to the tiles so incbin paths work if used
    joined.write_text(src)
    prog = out / "table_prog.bin"
    run(ROOT / "lang" / "owsc.py", joined, "--bin", "-o", prog)
    tiles = (T / "art" / "tiles.bin").read_bytes()
    rom = prog.read_bytes()
    assert len(tiles) == 0x2000
    (out / "table.img").write_bytes(tiles + rom)
    print(f"table.img: tiles {len(tiles)} + program {len(rom)} bytes (load at $A000)")

if __name__ == "__main__":
    main()
