#!/usr/bin/env python3
"""Build the fast emulator core (emu/fast/oq85core.c) into a shared library next to it:
emu/fast/liboq85core.so on Linux, emu/fast/oq85core.dll on Windows (needs gcc, e.g. MinGW-w64).

  python3 tools/build_fast.py            build for this computer
  python3 tools/build_fast.py --win      cross-build oq85core.dll with x86_64-w64-mingw32-gcc"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "emu" / "fast" / "oq85core.c"


def build(win: bool = False) -> Path:
    if win or os.name == "nt":
        out = SRC.parent / "oq85core.dll"
        cc = "x86_64-w64-mingw32-gcc" if os.name != "nt" else "gcc"
        cmd = [cc, "-O2", "-shared", "-static-libgcc", "-o", str(out), str(SRC), "-lwinmm"]
    else:
        out = SRC.parent / "liboq85core.so"
        cmd = ["gcc", "-O2", "-shared", "-fPIC", "-fvisibility=hidden", "-Wall", "-Wno-unused-function",
               "-o", str(out), str(SRC)]
    subprocess.run(cmd, check=True)
    return out


if __name__ == "__main__":
    p = build("--win" in sys.argv)
    print(f"{p.relative_to(ROOT)}  {p.stat().st_size:,} bytes")
