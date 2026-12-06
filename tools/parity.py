#!/usr/bin/env python3
"""Run one ROM on the RTL (Verilator) and on emu/oq85_emu.py, then diff the traces.

  python3 tools/parity.py <rom.owfc|rom.owsc|rom.bin|prog.img> [--cycles N] [--pad 0xFF] [--level 1|2] [--base 0xC000]
                          [--frame out.ppm] [--padseq pad.txt] [--framedir DIR] [--board station|pocket]

An image may start below $C000: whatever lands in $8100-$BFFF is loaded into the cart window on both sides
(e.g. a Ten 85 build/*.img with --base 0xA000: the tile table in the cart window, the program in system ROM).
--frame also writes the last completed RTL frame (PPM, maxval 3 = raw RGB222); --framedir writes every RTL frame there
(DIR/fNNNN.ppm).  --padseq is a scripted pad: lines "cycle byte" (decimal cycle, hex byte); from that system cycle on the
pad hardware presents the byte, on both sides (sim/tb_trace.sv +padseq, the emulator's pad_in), so play-mode programs can
be run on the RTL.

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
       "rtl/oq_io_link.sv", "rtl/oq_sys.sv", "rtl/oq_timer.sv", "rtl/oq_mul.sv", "rtl/oq_top.sv",
       "rtl/board/oq_mapper.sv", "rtl/board/oq_rtc.sv", "sim/tb_trace.sv"]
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


def read_padseq(path: Path) -> list[tuple[int, int]]:
    """'cycle byte' lines (decimal, hex; # comments) -> [(cycle, byte)], cycles rising."""
    out = []
    for ln in Path(path).read_text().splitlines():
        ln = ln.split("#")[0].split()
        if ln:
            out.append((int(ln[0]), int(ln[1], 16) & 0xFF))
    assert all(a[0] <= b[0] for a, b in zip(out, out[1:])), "pad sequence cycles must rise"
    return out


def run_one(rom: Path, cycles: int, pad: int, level: int, workdir: Path, base: int = 0xC000, quiet=False,
            frame: Path | None = None, emu_out: list | None = None, pad_seq: list | None = None,
            frame_dir: Path | None = None, emu_frames: dict | None = None, pads: tuple = (0, 0, 0),
            board=None):
    """Runs the image on both sides and diffs the traces; returns (differences, trace lines).
    frame: also write the last completed RTL frame there.  emu_out: a list that receives the emulator afterwards.
    pad_seq: [(cycle, byte)], the scripted pad (on both sides).  frame_dir: the RTL writes every frame there (fNNNN.ppm).
    emu_frames: a dict that receives {frame number: the emulator's 80,000 RGB222 pixels} for every completed frame.
    pads: the bytes for PAD_STATE2, PAD_STATE3 and PAD_STATE4 (REV3 16-bit scan, second pad line), on both sides.
    board: a tools/oq85_boards.BoardSpec: the Platform Contract board (mapper, cards, device RAM, clock chip) on both
    sides instead of the flat read-only cart; its card-line changes and clock ticks run at their cycles.
    The RTL run's own report (frames, where the PPU read from) is kept in <workdir>/<stem>.rtl.log."""
    workdir.mkdir(parents=True, exist_ok=True)
    data, base = to_image(rom, base)
    stem = rom.stem
    hexf, t_rtl, t_emu = workdir / (stem + ".hex"), workdir / (stem + ".rtl.txt"), workdir / (stem + ".emu.txt")
    write_hex(data, base, hexf)
    args = [f"+rom={hexf}", f"+cycles={cycles}", f"+trace={t_rtl}", f"+level={level}", f"+pad={pad:02X}",
            f"+pad2={pads[0]:02X}", f"+pad3={pads[1]:02X}", f"+pad4={pads[2]:02X}"]
    cartf = workdir / (stem + ".cart.hex")
    if board is not None:
        args += board.plusargs(workdir, stem)
    elif write_hex(data, base, cartf, lo=0x8000, fill=0xFF):
        args.append(f"+cart={cartf}")
    if frame is not None:
        frame = Path(frame).resolve()
        frame.unlink(missing_ok=True)
        args.append(f"+frame={frame}")
    if pad_seq:
        pf = workdir / (stem + ".padseq.txt")
        pf.write_text("".join(f"{c} {v:02X}\n" for c, v in pad_seq))
        args.append(f"+padseq={pf.resolve()}")
    if frame_dir is not None:
        frame_dir = Path(frame_dir).resolve()
        frame_dir.mkdir(parents=True, exist_ok=True)
        for old in frame_dir.glob("f*.ppm"):
            old.unlink()
        args.append(f"+framedir={frame_dir}")
    exe = build()
    t_rtl.unlink(missing_ok=True)
    r = subprocess.run([str(exe), *args], cwd=ROOT, capture_output=True, text=True)
    (workdir / (stem + ".rtl.log")).write_text(r.stdout + r.stderr)
    if r.returncode != 0 or not t_rtl.exists():
        print(r.stdout[-2000:], r.stderr[-2000:]); sys.exit("RTL run failed")
    emu = oq85_emu.OQ85Emulator(audio=True)
    emu.pad_in = pad
    emu.pad_in2, emu.pad_in3, emu.pad_in4 = pads
    emu.load_rom(data, base_addr=base)
    events = [(c, 0, v) for c, v in (pad_seq or [])]
    if board is not None:
        bd = board.make()
        bd.attach(emu)
        events += [(c, 1 if k == "P" else 2, v) for c, k, v in board.seq]
    events.sort(key=lambda e: e[0])
    with open(t_emu, "w") as tf:
        emu.trace = tf; emu.trace_level = level; emu.trace_hash_frames = True
        tf.write("# OQ85 trace v2\n")
        while emu.cyc < cycles:
            while events and events[0][0] <= emu.cyc:       # from cycle N on: set before cycle N runs
                _, kind, v = events.pop(0)
                if kind == 0:
                    emu.pad_in = v
                elif kind == 1:
                    emu.board.set_pins(v)
                else:
                    emu.board.rtc_tick()
            stop = min(cycles, events[0][0]) if events else cycles
            if emu_frames is None:
                emu.run(max_cycles=stop - emu.cyc, stop_on_halt=False)
            else:                                           # frame by frame, keeping each finished frame
                while emu.cyc < stop:
                    n = emu.frames
                    emu.run(max_cycles=stop - emu.cyc, frames=1, stop_on_halt=False)
                    if emu.frames > n:
                        emu_frames[n] = list(emu.frame_fb)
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
    ap.add_argument("--framedir", type=Path)
    ap.add_argument("--padseq", type=Path)
    ap.add_argument("--board", choices=("station", "pocket"), help="run on the Platform Contract board (W6)")
    a = ap.parse_args()
    board = None
    if a.board:
        import oq85_boards
        data, base = to_image(a.rom, a.base)
        board = oq85_boards.build(a.board, data, base)
    d, _ = run_one(a.rom, a.cycles, a.pad, a.level, a.work, a.base, frame=a.frame, frame_dir=a.framedir,
                   pad_seq=read_padseq(a.padseq) if a.padseq else None, board=board)
    sys.exit(1 if d else 0)


if __name__ == "__main__":
    main()
