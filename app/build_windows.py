#!/usr/bin/env python3
"""Package the desktop app as one double-clickable Windows program, dist/OQ85.exe (run this on Windows; the
GitHub workflow .github/workflows/windows-app.yml does it on a Windows runner and uploads the zip).

  python app/build_roms.py          the ROMs it ships with (app/roms/)
  python app/build_windows.py       PyInstaller -> build/dist/OQ85.exe, then build/dist/OQ85-windows.zip with the read-me

Needs: pip install pyinstaller, and gcc (MinGW-w64 on Windows) for the fast core
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
DIST = ROOT / "build" / "dist"


def main():
    if not (APP / "roms" / "sysrom.bin").exists():
        subprocess.run([sys.executable, str(APP / "build_roms.py")], check=True)
    sys.path.insert(0, str(ROOT / "tools"))
    import build_fast
    lib = build_fast.build()                       # the C core next to emu/oq85_fast.py
    sep = ";" if os.name == "nt" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
           "--name", "OQ85", "--distpath", str(DIST), "--workpath", str(ROOT / "build" / "pyinstaller"),
           "--specpath", str(ROOT / "build" / "pyinstaller"),
           "--paths", str(ROOT / "emu"), "--paths", str(ROOT / "tools"), "--paths", str(ROOT / "asm"),
           "--hidden-import", "oq85_spec_gen", "--hidden-import", "oq85_fast", "--hidden-import", "owa", "--hidden-import", "gamepad",
           "--add-binary", f"{lib}{sep}.",
           "--add-data", f"{APP / 'roms'}{sep}roms"]
    icon = APP / "oq85.ico"
    if icon.exists():
        cmd += ["--icon", str(icon)]
    cmd.append(str(APP / "oq85_app.py"))
    subprocess.run(cmd, check=True)
    exe = DIST / ("OQ85.exe" if os.name == "nt" else "OQ85")
    z = DIST / "OQ85-windows.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        f.write(exe, exe.name)
        f.write(APP / "README.md", "READ ME.md")
    print(f"{exe}  {exe.stat().st_size:,} bytes\n{z}  {z.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
