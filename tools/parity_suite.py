#!/usr/bin/env python3
"""Run every ROM in asm/parity/ on the RTL and on the emulator and diff the traces.

  python3 tools/parity_suite.py [name-filter] [--quick]

A ROM can set its own run length and pad bytes with a comment line:   ; PARITY cycles=600000 pad=A5 pad2=3C pad3=5A pad4=C3
Defaults: 400000 cycles, pad FF, pad2/pad3/pad4 00.  Exit code 0 only if there are zero trace differences.

Platform Contract board (W6, tools/oq85_boards.py) keys, on the same line or more PARITY lines:
  board=station|pocket          run on that board instead of the flat read-only cart
  pages=2:pages/x.owfc,3:...    board ROM page N assembled from a file (at $8000; $8000-$80FF is the page tag)
  pins=05                       card lines at reset;   ev=CYCLE:hh,...  card lines from that cycle on
  ticks=START:EVERY:COUNT       clock-chip ticks"""
import re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import parity  # noqa: E402
import mk_parity_roms  # noqa: E402


def board_of(path: Path, data: bytes, base: int):
    """The BoardSpec a ROM's PARITY lines ask for, or None."""
    kv = {}
    for line in path.read_text().splitlines()[:12]:
        m = re.match(r";\s*PARITY\s+(.*)", line)
        if m:
            kv.update(x.split("=", 1) for x in m.group(1).split())
    if "board" not in kv:
        return None
    import oq85_boards, owfc
    pages = {}
    for item in filter(None, kv.get("pages", "").split(",")):
        n, f = item.split(":")
        src = path.parent / f
        pages[int(n)] = bytes(owfc.assemble(src.read_text(), base_addr=0x8000, base_dir=src.parent))
    seq = []
    for item in filter(None, kv.get("ev", "").split(",")):
        c, v = item.split(":")
        seq.append((int(c), "P", int(v, 16)))
    if "ticks" in kv:
        s0, every, count = (int(x) for x in kv["ticks"].split(":"))
        seq += [(s0 + i * every, "T", 0) for i in range(count)]
    pins = int(kv["pins"], 16) if "pins" in kv else None
    return oq85_boards.build(kv["board"], data, base, pages, pins, seq)


def settings(path: Path):
    cyc, pad = 400_000, 0xFF
    pads = [0, 0, 0]
    for line in path.read_text().splitlines()[:10]:
        m = re.match(r";\s*PARITY\s+(.*)", line)
        if m:
            for kv in m.group(1).split():
                k, v = kv.split("=", 1)
                if k == "cycles": cyc = int(v, 0)
                if k == "pad": pad = int(v, 16)
                if k in ("pad2", "pad3", "pad4"): pads[int(k[3]) - 2] = int(v, 16)
    return cyc, pad, tuple(pads)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    quick = "--quick" in sys.argv
    flt = args[0] if args else ""
    mk_parity_roms.main()          # noise tables, ALU matrix and fuzz ROMs (deterministic)
    roms = sorted(p for p in (ROOT / "asm" / "parity").glob("*.owfc") if flt in p.name)
    work = ROOT / "sim" / "parity_out"
    total = bad = 0
    t0 = time.time()
    for rom in roms:
        cyc, pad, pads = settings(rom)
        if quick:
            cyc = min(cyc, 150_000)
        data, base = parity.to_image(rom, 0xC000)
        d, n = parity.run_one(rom, cyc, pad, 1, work, quiet=True, pads=pads, board=board_of(rom, data, base))
        total += 1
        status = "PASS" if d == 0 else "FAIL"
        if d: bad += 1
        print(f"{status}  {rom.name:34s} {cyc:>8d} cycles  {n:>7d} trace lines")
    print(f"\n{total - bad}/{total} runs with zero trace differences  ({time.time() - t0:.1f} s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
