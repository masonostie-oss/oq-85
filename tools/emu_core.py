#!/usr/bin/env python3
"""Which emulator a test runs on: the fast C core (emu/oq85_fast.py) when it is built (python3 tools/build_fast.py), the
reference emulator (emu/oq85_emu.py) when it is not or when the test is started with --python.

The tests that check a program (Ten 85, the boot ROM) get their machine here.  The tests that check the machine itself
(tests/test_fast.py, the RTL parity runs, tests/test_rev3.py, tests/test_toolchain.py) keep using the reference by name."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu"))
import oq85_emu      # noqa: E402
import oq85_fast     # noqa: E402

FAST = oq85_fast.available() and "--python" not in sys.argv
NAME = "the fast C core" if FAST else "the reference emulator (Python)"


def argv() -> list[str]:
    """The test's own arguments, without --python."""
    return [a for a in sys.argv[1:] if a != "--python"]


def new(audio: bool = False, record_audio: bool = False):
    return (oq85_fast.FastEmulator if FAST else oq85_emu.OQ85Emulator)(audio=audio, record_audio=record_audio)
