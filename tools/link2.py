#!/usr/bin/env python3
"""Two OQ 85s on one link cable (W6, roadmap A7): RTL (sim/tb_link2.sv) against two emulators in lockstep.

  python3 tools/link2.py <host.owfc> <device.owfc> [--cycles N] [--pad-a FF] [--pad-b FF]

Chip A and chip B run their own ROMs; link_tx of each goes to link_rx of the other and link_clk is shared (pulled
down).  Each chip's trace (every instruction, interrupt, bus write, frame hash and the final state) must be
identical on the RTL and on its emulator.

The emulators are joined the way the RTL is: before cycle N each chip sees the other's pins as they were after edge
N-1 (oq85_emu.OQ85Emulator.link_pins / link_rx_in / link_clk_in).  In the RTL the slave's synchroniser makes it act
in sub 2 of cycle N on a clock edge the master made at edge N-1; the CPU cannot see the difference, because its
reads latch at the end of sub 1 and the link interrupt is captured at the ce edge.

run() also returns the byte log: for every transfer chip A started as master, (cycle, byte sent, byte received),
which tools/test_link.py checks against the Platform Contract's frame format."""
import argparse, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, os.environ.get("OQ85_EMU_DIR", str(ROOT / "emu")))
sys.path.insert(0, str(ROOT / "asm")); sys.path.insert(0, str(ROOT / "lang"))
import trace_diff  # noqa: E402
import oq85_emu    # noqa: E402
import parity      # noqa: E402

FILES = parity.RTL[:-3] + ["sim/tb_link2.sv"]       # the chip, no board, the two-chip bench
E_KEEP = ("E CPU", "E RAM", "E IO ", "E SYS", "E TMR", "E AUD")


def build() -> Path:
    d = ROOT / "sim" / "obj_link2"
    exe = d / "Vtb_link2"
    newest = max((ROOT / f).stat().st_mtime for f in FILES)
    if not exe.exists() or exe.stat().st_mtime < newest:
        subprocess.run(["rm", "-rf", str(d)])
        r = subprocess.run(["verilator", *parity.VFLAGS, "--top-module", "tb_link2", "-Mdir", str(d), *FILES],
                           cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0 or not exe.exists():
            print(r.stdout[-3000:], r.stderr[-3000:]); sys.exit("verilator build failed")
    return exe


def wire(a: oq85_emu.OQ85Emulator, b: oq85_emu.OQ85Emulator) -> None:
    """Present each chip's pins (after the last edge) to the other, for the coming cycle."""
    ta, ca = a.link_pins()
    tb, cb = b.link_pins()
    clk = ca if ca is not None else (cb if cb is not None else 0)
    a.link_rx_in, b.link_rx_in = tb, ta
    a.link_clk_in = b.link_clk_in = clk


def run_emu(img_a, img_b, cycles, pads=(0xFF, 0xFF), trace_paths=None):
    emus = []
    files = []
    for i, (data, base) in enumerate((img_a, img_b)):
        e = oq85_emu.OQ85Emulator(audio=True)
        e.pad_in = pads[i]
        e.pad_in2 = e.pad_in3 = e.pad_in4 = 0
        e.load_rom(data, base_addr=base)
        if trace_paths:
            tf = open(trace_paths[i], "w")
            tf.write(f"# OQ85 trace v2 (link node {i})\n")
            e.trace = tf; e.trace_level = 1; e.trace_hash_frames = True
            files.append(tf)
        emus.append(e)
    a, b = emus
    log = []
    busy = 0
    sent = 0
    for _ in range(cycles):
        wire(a, b)
        a.cycle()
        b.cycle()
        nb = a.link_busy and (a.link_cfg & 0x40)
        if nb and not busy:
            sent = a.link_tx_reg
        if busy and not a.link_busy:
            log.append((a.cyc, sent, a.link_rx_reg))
        busy = nb
    for e, tf in zip(emus, files):
        for ln in e.final_dump():
            if ln.startswith(E_KEEP):
                e._t(ln)
        tf.close()
    return emus, log


def run(rom_a: Path, rom_b: Path, cycles: int, workdir: Path, pads=(0xFF, 0xFF), quiet=False):
    """Returns (differences A, differences B, byte log, emulators)."""
    workdir.mkdir(parents=True, exist_ok=True)
    imgs = [parity.to_image(r, 0xC000) for r in (rom_a, rom_b)]
    args = [f"+cycles={cycles}"]
    traces = []
    for tag, r, (data, base), pad in zip("ab", (rom_a, rom_b), imgs, pads):
        hx = workdir / f"{r.stem}.{tag}.hex"
        parity.write_hex(data, base, hx)
        args += [f"+{tag}_rom={hx}", f"+{tag}_pad={pad:02X}"]
        cx = workdir / f"{r.stem}.{tag}.cart.hex"
        if parity.write_hex(data, base, cx, lo=0x8000, fill=0xFF):
            args.append(f"+{tag}_cart={cx}")
        t_rtl, t_emu = workdir / f"{r.stem}.{tag}.rtl.txt", workdir / f"{r.stem}.{tag}.emu.txt"
        t_rtl.unlink(missing_ok=True)
        args.append(f"+{tag}_trace={t_rtl}")
        traces.append((t_rtl, t_emu))
    exe = build()
    res = subprocess.run([str(exe), *args], cwd=ROOT, capture_output=True, text=True)
    if res.returncode != 0 or not all(t.exists() for t, _ in traces):
        print(res.stdout[-2000:], res.stderr[-2000:]); sys.exit("RTL run failed")
    emus, log = run_emu(imgs[0], imgs[1], cycles, pads, [t for _, t in traces])
    out = []
    for tag, (t_rtl, t_emu) in zip("AB", traces):
        d, rep = trace_diff.compare(trace_diff.load(t_rtl), trace_diff.load(t_emu))
        if not quiet or d:
            print(("PASS" if not d else "FAIL"), f"chip {tag}", t_rtl.name.split(".")[0], f"{len(trace_diff.load(t_rtl))} lines")
            if d:
                print(rep)
        out.append(d)
    return out[0], out[1], log, emus


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("host", type=Path)
    ap.add_argument("device", type=Path)
    ap.add_argument("--cycles", type=lambda s: int(s, 0), default=100000)
    ap.add_argument("--pad-a", type=lambda s: int(s, 16), default=0xFF)
    ap.add_argument("--pad-b", type=lambda s: int(s, 16), default=0xFF)
    a = ap.parse_args()
    da, db, log, _ = run(a.host, a.device, a.cycles, ROOT / "sim" / "parity_out", (a.pad_a, a.pad_b))
    print(f"{len(log)} bytes moved by chip A as master")
    sys.exit(1 if da or db else 0)


if __name__ == "__main__":
    main()
