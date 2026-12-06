#!/usr/bin/env python3
"""Run one ROM on the RTL (Verilator) and on emu/oq85_emu.py, then diff the traces.

  python3 tools/parity.py <rom.owfc|rom.owsc|rom.bin|prog.img> [--cycles N] [--pad 0xFF] [--level 1|2] [--base 0xC000]
                          [--frame out.ppm]

An image may start below $C000: whatever lands in $8100-$BFFF is loaded into the cart window on both sides
(e.g. a Ten 85 build/*.img with --base 0xA000: the tile table in the cart window, the program in system ROM).
--frame also writes the last completed RTL frame (PPM, maxval 3 = raw RGB222).

Run from the repo root.  The RTL model is built once and rebuilt when an RTL file changes.
Exit code 0 = zero differences."""
import argparse, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, os.environ.get("OQ85_EMU_DIR", str(ROOT / "emu")))
sys.path.insert(0, str(ROOT / "asm")); sys.path.insert(0, str(ROOT / "lang"))
import trace_diff  # noqa: E402
import oq85_emu    # noqa: E402

RTL = ["rtl/oq85_pkg.sv", "rtl/oq_core8.sv", "rtl/oq_ppu.sv", "rtl/oq_psg.sv", "rtl/oq_dma.sv",
       "rtl/oq_io_link.sv", "rtl/oq_sys.sv", "rtl/oq_top.sv", "sim/tb_trace.sv"]
VFLAGS = ["--binary", "--timing", "-Wno-fatal", "-Wno-WIDTH", "-Wno-CASEINCOMPLETE", "-Wno-UNUSED", "-Wno-UNOPTFLAT",
          "-Wno-MULTIDRIVEN", "-Wno-BLKSEQ", "-Wno-INITIALDLY", "-Wno-PINMISSING", "-Wno-LATCH", "-Irtl", "-Isim"]


def build() -> Path:
    d = ROOT / "sim" / "obj_trace"
    exe = d / "Vtb_trace"
    newest = max((ROOT / f).stat().st_mtime for f in RTL)
    if not exe.exists() or exe.stat().st_mtime < newest:
        subprocess.run(["rm", "-rf", str(d)])
        r = subprocess.run(["verilator", *VFLAGS, "--top-module", "tb_trace", "-Mdir", str(d), *RTL],
                           cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0 or not exe.exists():
            print(r.stdout[-3000:], r.stderr[-3000:]); sys.exit("verilator build failed")
    return exe


def to_image(path: Path, base: int):
    """Returns (rom_bytes, base) from .owfc / .owsc / .bin."""
    if path.suffix == ".owsc":
        import owsc, owfc
        return owfc.assemble(owsc.compile_owsc(path.read_text(), base_addr=base, path=path), base_addr=base, base_dir=path.parent), base
    if path.suffix == ".owfc":
        import owfc
        return owfc.assemble(path.read_text(), base_addr=base, base_dir=path.parent), base
    if path.suffix == ".hex":
        return bytes(int(x, 16) for x in path.read_text().split()), 0xC000
    return path.read_bytes(), base


def write_hex(data: bytes, base: int, out: Path, lo: int = 0xC000, fill: int = 0x00) -> int:
    """Writes the 16 KB window lo..lo+$3FFF of the image as one hex byte per line; returns how many image bytes landed
    in it.  System ROM ($C000) is filled with 00 like the testbench; the cart window ($8000) with FF (an empty cart)."""
    img = bytearray([fill]) * 0x4000
    n = 0
    for i, b in enumerate(data):
        a = base + i
        if lo <= a < lo + 0x4000 and not (0x8000 <= a < 0x8100):      # $80xx is the MMIO page, never memory
            img[a - lo] = b
            n += 1
    out.write_text("".join(f"{b:02X}\n" for b in img))
    return n


def run_one(rom: Path, cycles: int, pad: int, level: int, workdir: Path, base: int = 0xC000, quiet=False,
            frame: Path | None = None, emu_out: list | None = None):
    """Runs the image on both sides and diffs the traces; returns (differences, trace lines).
    frame: also write the last completed RTL frame there.  emu_out: a list that receives the emulator afterwards.
    The RTL run's own report (frames, where the PPU read from) is kept in <workdir>/<stem>.rtl.log."""
    workdir.mkdir(parents=True, exist_ok=True)
    data, base = to_image(rom, base)
    stem = rom.stem
    hexf, t_rtl, t_emu = workdir / (stem + ".hex"), workdir / (stem + ".rtl.txt"), workdir / (stem + ".emu.txt")
    write_hex(data, base, hexf)
    args = [f"+rom={hexf}", f"+cycles={cycles}", f"+trace={t_rtl}", f"+level={level}", f"+pad={pad:02X}"]
    cartf = workdir / (stem + ".cart.hex")
    if write_hex(data, base, cartf, lo=0x8000, fill=0xFF):
        args.append(f"+cart={cartf}")
    if frame is not None:
        frame = Path(frame).resolve()
        frame.unlink(missing_ok=True)
        args.append(f"+frame={frame}")
    exe = build()
    t_rtl.unlink(missing_ok=True)
    r = subprocess.run([str(exe), *args], cwd=ROOT, capture_output=True, text=True)
    (workdir / (stem + ".rtl.log")).write_text(r.stdout + r.stderr)
    if r.returncode != 0 or not t_rtl.exists():
        print(r.stdout[-2000:], r.stderr[-2000:]); sys.exit("RTL run failed")
    emu = oq85_emu.OQ85Emulator(audio=True)
    emu.pad_in = pad
    emu.load_rom(data, base_addr=base)
    with open(t_emu, "w") as tf:
        emu.trace = tf; emu.trace_level = level; emu.trace_hash_frames = True
        tf.write("# OQ85 trace v2\n")
        emu.run(max_cycles=cycles, stop_on_halt=False)
        for ln in emu.final_dump():
            emu._t(ln)
    if emu_out is not None:
        emu_out.append(emu)
    a, b = trace_diff.load(t_rtl), trace_diff.load(t_emu)
    diffs, rep = trace_diff.compare(a, b)
    if not quiet or diffs:
        print(("PASS" if not diffs else "FAIL"), rom.name, f"cycles={cycles} lines={len(a)}")
        if diffs:
            print(rep)
    return diffs, len(a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rom", type=Path)
    ap.add_argument("--cycles", type=lambda s: int(s, 0), default=20000)
    ap.add_argument("--pad", type=lambda s: int(s, 0), default=0xFF)
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--base", type=lambda s: int(s, 0), default=0xC000)
    ap.add_argument("--work", type=Path, default=ROOT / "sim" / "parity_out")
    ap.add_argument("--frame", type=Path)
    a = ap.parse_args()
    d, _ = run_one(a.rom, a.cycles, a.pad, a.level, a.work, a.base, frame=a.frame)
    sys.exit(1 if d else 0)


if __name__ == "__main__":
    main()
