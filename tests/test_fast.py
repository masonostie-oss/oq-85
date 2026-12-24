#!/usr/bin/env python3
"""The fast core (emu/fast/oq85core.c through emu/oq85_fast.py) against the reference emulator (emu/oq85_emu.py):
both run the same program with the same pad presses, card lines and clock ticks and write a trace (every instruction
fetch with all registers and flags, every interrupt, every bus write, a hash of every frame's pixels; with --level 2
also one line per system cycle with the CPU state, bus, flags and the picture chip's position), then a final dump of
the whole chip (RAM, every register, the sound chip's output hash, the board, cards and clock).  The traces must be
identical, line for line.  The reference emulator is the one parity-tested against the RTL, so equal traces mean
the fast core matches the RTL too.

  python3 tools/build_fast.py && python3 tests/test_fast.py [--quick] [name-filter]

Runs: every parity ROM in asm/parity/ (with its PARITY settings, per-cycle traces), the boot ROM on both boards
(OWL in board ROM, first-run notice, the launcher with setup done, E4 without OWL, the System screen buttons, the
Ten 85 game cart started from the top slot),
Ten 85 and the hardware demo with scripted buttons, and the recorded sound samples.  About 10 minutes
(the reference emulator is the slow part)."""
from __future__ import annotations

import filecmp
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in ("emu", "tools", "asm", "lang"):
    sys.path.insert(0, str(ROOT / _p))
import oq85_emu      # noqa: E402
import oq85_fast     # noqa: E402
import oq85_boards   # noqa: E402
import parity        # noqa: E402
import parity_suite  # noqa: E402
import trace_diff    # noqa: E402

WORK = ROOT / "build" / "fast_test"
FRAME = 133_200
FAIL: list[str] = []


def run(backend: str, data: bytes, base: int, cycles: int, trace: Path, level: int = 1, pad: int = 0xFF,
        pads=(0, 0, 0), spec=None, padseq=None, record=False, mouse=None):
    """One run with the parity harness's event rules (an event at cycle N is applied before cycle N runs)."""
    if backend == "py":
        e = oq85_emu.OQ85Emulator(audio=True, record_audio=record)
    else:
        e = oq85_fast.FastEmulator(audio=True, record_audio=record)
    e.pad_in = pad
    e.pad_in2, e.pad_in3, e.pad_in4 = pads
    e.load_rom(data, base_addr=base)
    events = [(c, 0, v) for c, v in (padseq or [])]
    if spec is not None:
        bd = spec.make()
        if backend == "py":
            bd.attach(e)
        else:
            e.attach_board(bd)
        events += [(c, 1 if k == "P" else 2, v) for c, k, v in spec.seq]
    if mouse is not None:                     # a USB mouse plugged in (decision 82): (cycle, dx, dy, buttons) reports
        e.board.set_mouse(True)
        events += [(c, 3, (dx, dy, bt)) for c, dx, dy, bt in mouse]
    events.sort(key=lambda x: x[0])
    if backend == "py":
        tf = open(trace, "w")
        e.trace, e.trace_level, e.trace_hash_frames = tf, level, True
        tf.write("# OQ85 trace v2\n")
    else:
        e.trace_open(trace, level, True)
    while e.cyc < cycles:
        while events and events[0][0] <= e.cyc:
            _, kind, v = events.pop(0)
            if kind == 0:
                e.pad_in = v & 0xFF
                e.pad_in2 = (v >> 8) & 0xFF
            elif kind == 1:
                e.board.set_pins(v)
            elif kind == 3:
                e.board.mouse_in(*v)
            else:
                e.board.rtc_tick()
        stop = min(cycles, events[0][0]) if events else cycles
        e.run(max_cycles=stop - e.cyc, stop_on_halt=False)
    if backend == "py":
        for ln in e.final_dump():
            e._t(ln)
        tf.close()
    else:
        e.trace_close(True)
    return e


def compare(name: str, **kw) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    a, b = WORK / f"{name}.py.txt", WORK / f"{name}.c.txt"
    t0 = time.time()
    run("py", trace=a, **kw)
    t1 = time.time()
    run("c", trace=b, **kw)
    t2 = time.time()
    same = filecmp.cmp(a, b, shallow=False)
    lines = sum(1 for _ in open(a))
    msg = f"{name:40s} {kw['cycles']:>10,d} cycles {lines:>9,d} lines  python {t1 - t0:6.1f} s  C {t2 - t1:5.2f} s"
    if same:
        print("PASS  " + msg)
        a.unlink(); b.unlink()
    else:
        FAIL.append(name)
        print("FAIL  " + msg)
        d, rep = trace_diff.compare(trace_diff.load(a), trace_diff.load(b), "PY", "C")
        print(rep)


def padseq_random(seed: int, frames: int, start: int = 30, bits=(0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80)):
    """Button presses: one button held for 2-6 frames, then 3-20 frames of nothing."""
    rnd = random.Random(seed)
    out, f = [], start
    while f < frames:
        out.append((f * FRAME + rnd.randrange(FRAME), rnd.choice(bits)))
        f += rnd.randrange(2, 7)
        out.append((f * FRAME + rnd.randrange(FRAME), 0))
        f += rnd.randrange(3, 21)
    return out


def main():
    quick = "--quick" in sys.argv
    flt = ([a for a in sys.argv[1:] if not a.startswith("--")] or [""])[0]
    if not oq85_fast.available():
        sys.exit(f"fast core not built: {oq85_fast.load_error()}  (python3 tools/build_fast.py)")
    t0 = time.time()

    # 1. parity ROMs, per-cycle traces
    import mk_parity_roms
    mk_parity_roms.main()
    for rom in sorted((ROOT / "asm" / "parity").glob("*.owfc")):
        if flt not in rom.name:
            continue
        cyc, pad, pads = parity_suite.settings(rom)
        if quick:
            cyc = min(cyc, 150_000)
        data, base = parity.to_image(rom, 0xC000)
        spec = parity_suite.board_of(rom, data, base)
        compare("parity_" + rom.stem, data=data, base=base, cycles=cyc, level=2, pad=pad, pads=pads, spec=spec)

    # 2. the boot ROM and OWL
    owl_dir = ROOT / "build" / "owl"
    if (ROOT / "tools" / "build_owl.py").exists():
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "tools" / "build_owl.py")], check=True, stdout=subprocess.DEVNULL)
    sysrom = (owl_dir / "sysrom.bin").read_bytes()
    brom = (owl_dir / "board_rom.bin").read_bytes()
    nf = 60 if quick else 260

    def boot(kind, brom_img=None, rtc=None, padseq=None, pad=0, ticks=True, frames=nf):
        spec = oq85_boards.build(kind, sysrom, 0xC000)
        if brom_img is not None:
            spec.brom = bytearray(brom_img)
        if rtc is not None:
            spec.rtc = rtc
        if ticks:
            spec.seq = sorted(spec.seq + [(s * 60 * FRAME + 777, "T", 0) for s in range(1, frames // 60 + 1)])
        return dict(data=sysrom, base=0xC000, cycles=frames * FRAME, spec=spec, pad=pad, padseq=padseq)

    # first-run notice, then A pressed, both boards
    a_press = [(200 * FRAME, 0x10), (206 * FRAME, 0x00)]
    for kind in ("station", "pocket"):
        name = f"owl_first_run_{kind}"
        if flt in name:
            compare(name, **boot(kind, brom, padseq=a_press))
    # setup done: the launcher, moving around it and starting Ten 85 from Arcade (whatever the buttons do, both must agree)
    if flt in "owl_launcher_station":
        seq = padseq_random(7, nf, start=40, bits=(0x01, 0x02, 0x04, 0x08, 0x10, 0x20))
        compare("owl_launcher_station", **boot("station", brom, rtc=oq85_boards.rtc_with_settings(0x01), padseq=seq))
    # the same with a mouse (decision 82): the pointer moved around, clicks (both models of the board must agree)
    if flt in "owl_mouse_station":
        rnd = random.Random(11)
        ms = []
        for f in range(40, nf, 3):
            ms.append((f * FRAME + rnd.randrange(FRAME), rnd.randrange(-60, 61), rnd.randrange(-40, 41),
                       rnd.choice((0, 0, 0, 0, 1, 2))))
        kw = boot("station", brom, rtc=oq85_boards.rtc_with_settings(0x01))
        compare("owl_mouse_station", mouse=ms, **kw)
    # no OWL in board ROM: E4, A starts the cart
    if flt in "e4_station":
        compare("e4_station", **boot("station", None, padseq=[(150 * FRAME, 0x10), (160 * FRAME, 0)], frames=min(nf, 200)))
    # the game cart OWL ships (build/owl/ten85.owp) in the top slot, A held at power-on: OWL starts it, then pad presses
    if flt in "cart_ten85_station" and (owl_dir / "ten85.owp").exists():
        spec_kw = boot("station", brom, rtc=oq85_boards.rtc_with_settings(0x01), pad=0x10,
                       padseq=[(40 * FRAME, 0)] + padseq_random(13, nf, start=120, bits=(0x01, 0x02, 0x04, 0x08, 0x10)))
        cart = bytearray((owl_dir / "ten85.owp").read_bytes())
        spec_kw["spec"].top, spec_kw["spec"].top_ram = cart, len(cart)
        compare("cart_ten85_station", **spec_kw)
    # Start + Select held at power-on: the System screen request
    if flt in "owl_system_screen_pocket":
        compare("owl_system_screen_pocket", **boot("pocket", brom, pad=0xC0, padseq=[(30 * FRAME, 0)], frames=min(nf, 120)))

    # 3. programs straight on the chip, scripted buttons
    import build_ten85, build_hwdemo
    out = ROOT / "build" / "fast_test"
    ten, _ = build_ten85.build("play", out, name="ten85_fast")
    hw, _ = build_hwdemo.build(out, name="hwdemo_fast")
    nf2 = 60 if quick else 300
    if flt in "ten85_play":
        compare("ten85_play", data=ten.read_bytes(), base=0xA000, cycles=nf2 * FRAME, pad=0,
                padseq=padseq_random(11, nf2))
    if flt in "hwdemo":
        compare("hwdemo", data=hw.read_bytes(), base=0x9800, cycles=nf2 * FRAME, pad=0, padseq=padseq_random(5, nf2))

    # 4. recorded sound: the sample sums the .wav and the live output are made from
    if flt in "sound_samples":
        n = 30 if quick else 120
        kw = dict(data=hw.read_bytes(), base=0x9800, cycles=n * FRAME, pad=0, record=True)
        a = run("py", trace=WORK / "snd.py.txt", **kw).psg.samples
        b = run("c", trace=WORK / "snd.c.txt", **kw).psg.samples
        ok = a == b and len(a) > 0 and any(a)
        print(f"{'PASS' if ok else 'FAIL'}  sound samples: {len(a):,} python, {len(b):,} C, equal={a == b}")
        if not ok:
            FAIL.append("sound_samples")
        else:
            (WORK / "snd.py.txt").unlink(); (WORK / "snd.c.txt").unlink()

    # 4b. two machines on a link cable (decision 82): the contract's protocol pair, Python lockstep vs C run_linked
    if "link" in flt or not flt:
        import link2
        L = ROOT / "asm" / "link"
        imgs = [parity.to_image(L / f, 0xC000) for f in ("l2_proto_host.owfc", "l2_proto_dev.owfc")]
        cyc = 250_000
        pa, pb = WORK / "link.a.py.txt", WORK / "link.b.py.txt"
        WORK.mkdir(parents=True, exist_ok=True)
        link2.run_emu(imgs[0], imgs[1], cyc, (0xFF, 0x5A), [pa, pb])
        es = []
        for i, (data, base) in enumerate(imgs):
            e = oq85_fast.FastEmulator(audio=True)
            e.pad_in = (0xFF, 0x5A)[i]
            e.pad_in2 = e.pad_in3 = e.pad_in4 = 0
            e.load_rom(data, base)
            e.trace_open(WORK / f"link.{'ab'[i]}.c.txt", 1, True)
            es.append(e)
        es[0].run_linked(es[1], frames=-1, max_cycles=cyc)
        same = True
        for i, e in enumerate(es):
            e.trace_close(True)
            ta, tc = WORK / f"link.{'ab'[i]}.py.txt", WORK / f"link.{'ab'[i]}.c.txt"
            keep = lambda ln: not ln.startswith(("#", "E ")) or ln.startswith(link2.E_KEEP)   # link2 keeps these E lines
            la = [ln for ln in open(ta) if keep(ln)]
            lc = [ln for ln in open(tc) if keep(ln)]
            d = la != lc
            rep = "".join(x for x in __import__("difflib").unified_diff(la, lc, "PY", "C", n=1))[:3000]
            if d:
                same = False
                print(rep)
        print(f"{'PASS' if same else 'FAIL'}  link cable: two chips in lockstep (l2_proto host and Pocket), Python vs C")
        if not same:
            FAIL.append("link")

    # 5. speed
    e = oq85_fast.FastEmulator(audio=True)
    e.pad_in = 0
    e.load_rom(hw.read_bytes(), 0x9800)
    t = time.time()
    for _ in range(300):
        e.run_frame()
    fps = 300 / (time.time() - t)
    print(f"{'PASS' if fps > 70 else 'FAIL'}  speed: {fps:.0f} frames a second with sound on (the chip: 60)")
    if fps <= 70:
        FAIL.append("speed")

    print(f"\n{'ALL PASS' if not FAIL else 'FAILED: ' + ', '.join(FAIL)}  ({time.time() - t0:.0f} s)")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
