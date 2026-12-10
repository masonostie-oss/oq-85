#!/usr/bin/env python3
"""Build the ROMs the desktop app ships with into app/roms/ (used by app/build_windows.py, and by
app/oq85_app.py when run from the repo):

  sysrom.bin       the OQ System ROM (tools/build_owl.py's v0.2 when OWL is in the repo, else tools/build_sysrom.py)
  board_rom.bin    the board ROM with OWL (tools/build_owl.py), when OWL is in the repo
  ten85.owp        Ten 85 as a game cart (the app puts it in the cart slot the first time)
  owl.map.json     the board ROM's symbol map, for the debug help (F9 in a game window)
  ten85_play.img   Ten 85, play mode (tools/build_ten85.py play), runs straight on the chip
  hwdemo.img       the hardware demo (tools/build_hwdemo.py), runs straight on the chip
  roms.json        labels the app shows
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "roms"
BUILD = ROOT / "build" / "app"


def run(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True, cwd=ROOT, stdout=subprocess.DEVNULL)


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    for f in OUT.iterdir():
        f.unlink()
    info = {}
    if (ROOT / "tools" / "build_owl.py").exists():
        run(ROOT / "tools" / "build_owl.py")
        shutil.copy(ROOT / "build" / "owl" / "sysrom.bin", OUT / "sysrom.bin")
        shutil.copy(ROOT / "build" / "owl" / "board_rom.bin", OUT / "board_rom.bin")
        shutil.copy(ROOT / "build" / "owl" / "ten85.owp", OUT / "ten85.owp")      # Ten 85 as a game cart
        shutil.copy(ROOT / "build" / "owl" / "owl.map.json", OUT / "owl.map.json")  # names for the debug help (F9)
        info["owl"] = "OWL (board ROM)"
    else:
        run(ROOT / "tools" / "build_sysrom.py")
        shutil.copy(ROOT / "build" / "sysrom.bin", OUT / "sysrom.bin")
    sysrom = (OUT / "sysrom.bin").read_bytes()
    info["sysrom"] = "OQ System"
    run(ROOT / "tools" / "build_ten85.py", "play", BUILD, "--name", "ten85_play")
    shutil.copy(BUILD / "ten85_play.img", OUT / "ten85_play.img")
    run(ROOT / "tools" / "build_hwdemo.py", BUILD)
    shutil.copy(BUILD / "hwdemo.img", OUT / "hwdemo.img")
    info["built_from"] = git_head()
    (OUT / "roms.json").write_text(json.dumps(info, indent=1))
    for f in sorted(OUT.iterdir()):
        print(f"{f.relative_to(ROOT)}  {f.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
