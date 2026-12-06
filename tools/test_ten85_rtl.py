#!/usr/bin/env python3
"""The Ten 85 table picture on the RTL: the first real program drawn by the chip itself.

Two cases, both built by tools/build_ten85.py as an image of the 8 KB tile table for the cart window at $A000 followed
by the 16 KB program for $C000, and loaded into the Verilator model of the whole chip (sim/tb_trace.sv, +cart and
+rom) and into the emulator:
  table   the static table screen, 4 video frames
  watch   watch mode, seed 279: the OWSC rules engine and four bots play 20 turns, then the program halts
          (about 2.4 million cycles, 18 frames)
  play    play mode, you against three bots, with a scripted pad (sim/tb_trace.sv +padseq): A and RIGHT presses over
          40 frames; checks 1 and 4, that every frame equals the emulator's, and that your presses turned cards over
For each, it checks:

  1. the RTL and emulator traces are identical, cycle by cycle (every instruction, every bus write, a hash of every
     frame's 80,000 pixels, and the final state of CPU, RAM, PPU, palette, DMA, I/O, PSG and audio)
  2. once the program has switched the display on, the RTL puts out whole 400 x 200 frames, and the picture holds
     still (the last two frames have the same pixel hash)
  3. the PPU really fetched from the cart window ($8100-$BFFF), not only from RAM or system ROM
  4. the last frame the RTL put out on pix_out equals the emulator's frame, pixel for pixel
  5. the same frame equals a picture composed in Python from the tile table, the expected tile map and the palette
     (tools/ten85_screen_model.py; for watch mode fed by the host engine games/ten85/ten85_host.py), independent of
     both the RTL and the emulator

Writes build/table_rtl.png and build/watch_rtl_279_20_rtl.png (the RTL frames, 2x) so you can look at them.
Run from the repo root: python3 tools/test_ten85_rtl.py      (needs Verilator; about 40 s)
"""
import re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "games" / "ten85" / "art")); sys.path.insert(0, str(ROOT / "games" / "ten85"))
import parity  # noqa: E402
from oq85_emu import save_png, rgb222_to_rgb888  # noqa: E402

fails = 0
def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        fails += 1


def read_ppm3(path: Path):
    """400x200 P6 with maxval 3 (written by tb_trace +frame) -> list of 6-bit RGB222 values."""
    raw = path.read_bytes()
    m = re.match(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s", raw)
    w, h, mx = int(m.group(1)), int(m.group(2)), int(m.group(3))
    assert (w, h, mx) == (400, 200, 3), (w, h, mx)
    body = raw[m.end():]
    assert len(body) == w * h * 3, len(body)
    return [(body[i] << 4) | (body[i + 1] << 2) | body[i + 2] for i in range(0, len(body), 3)]


FRAME = 133_200                       # system cycles in one video frame


def rtl_case(label, img, cycles, frames, want_pixels):
    """Runs img on the RTL and the emulator for `cycles`, then checks 1-5 above. want_pixels(): the independent picture
    as a list of 80,000 RGB222 values."""
    work = ROOT / "sim" / "parity_out"
    stem = img.stem
    frame_path = work / f"{stem}_rtl.ppm"
    emus = []
    diffs, lines = parity.run_one(img, cycles, 0xFF, 1, work, base=0xA000, quiet=True, frame=frame_path, emu_out=emus)
    emu = emus[0]
    check(f"{label}: RTL trace equals the emulator trace ({lines} lines, {cycles} cycles)", diffs == 0, f"{diffs} lines differ")

    log = (work / f"{stem}.rtl.log").read_text()
    m = re.search(r"info: frames=(\d+) ppu_slot_addr cart=(\d+) rom=(\d+) ram=(\d+)", log)
    check(f"{label}: the RTL run reported its statistics", m is not None, log[-500:])
    plines = [ln.split() for ln in (work / f"{stem}.rtl.txt").read_text().splitlines() if ln.startswith("P ")]
    counts = [int(p[2]) for p in plines]
    check(f"{label}: the RTL put out {frames} frames", len(plines) == frames, f"{len(plines)}")
    check(f"{label}: the last two frames are whole (400 x 200) and identical",
          len(plines) >= 2 and counts[-1] == counts[-2] == 80000 and plines[-1][3] == plines[-2][3], f"{counts[-4:]}")
    if m:
        _, cart, rom, ram = map(int, m.groups())
        check(f"{label}: the PPU fetched from the cart window", cart > 0, f"cart={cart} rom={rom} ram={ram}")
        print(f"     PPU slot addresses: cart window {cart}, RAM {ram}, system ROM {rom}; visible pixels per frame {counts[:3]}...")

    check(f"{label}: the RTL wrote its last frame", frame_path.exists())
    if not frame_path.exists():
        return
    rtl = read_ppm3(frame_path)
    save_png(ROOT / "build" / f"{stem}_rtl.png", 400, 200, [rgb222_to_rgb888(p) for p in rtl], scale=2)

    check(f"{label}: the emulator also finished {frames} frames", emu.frames == frames, f"emu.frames={emu.frames}")
    ef = emu.frame_fb
    bad = [i for i in range(80000) if rtl[i] != ef[i]]
    check(f"{label}: RTL frame equals the emulator frame, pixel for pixel", not bad,
          f"{len(bad)} of 80000 differ, first at x={bad[0] % 400 if bad else 0} y={bad[0] // 400 if bad else 0}")

    want = want_pixels()
    bad = [i for i in range(80000) if rtl[i] != want[i]]
    check(f"{label}: RTL frame equals the independent Python picture", not bad,
          f"{len(bad)} pixels differ, first at x={bad[0] % 400 if bad else 0} y={bad[0] // 400 if bad else 0}")
    check(f"{label}: the frame shows more than 4 colours", len(set(rtl)) > 4, f"{len(set(rtl))} colours")


def picture(tmap):
    import gen_art
    import ten85_screen_model as model
    tiles = model.T.t
    return [gen_art.PAL[tiles[tmap[y // 8][x // 8]][(y % 8) * 8 + (x % 8)]] & 0x3F for y in range(200) for x in range(400)]


def case_table():
    """The static table screen: the snapshot hand drawn once."""
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_ten85.py"), "table", str(ROOT / "build")], check=True,
                   stdout=subprocess.DEVNULL)
    import gen_snapshot
    import ten85_screen_model as model
    rtl_case("table", ROOT / "build" / "table.img", 4 * FRAME + 1_000, 4,
             lambda: picture(model.static_map(gen_snapshot.snapshot())))


def case_watch(seed=279, turns=20):
    """Watch mode: the OWSC rules engine and four bots play `turns` turns on the screen, then the program halts.
    The RTL runs until 2 whole frames after the halt; its picture must equal the screen model fed by the host engine."""
    import build_ten85
    from oq85_emu import OQ85Emulator
    img, _ = build_ten85.build("watch", ROOT / "build", name=f"watch_rtl_{seed}_{turns}", seed=seed, pause=0,
                               stop_turns=turns)
    e = OQ85Emulator()                                  # find when the program halts (WAI with interrupts off)
    e.load_rom(img.read_bytes(), base_addr=0xA000)
    while not e.halted_wai and e.cyc < 50_000_000:
        e.run_cycles(20_000)
    check(f"watch {turns} turns: the program halts", e.halted_wai)
    frames = e.frames + 3                               # finish the frame being drawn, then two more whole frames
    cycles = frames * FRAME + 1_000
    import test_ten85_watch as tw
    import ten85_screen_model as model
    def want():
        x = tw.host_play(seed, turns)
        return picture(model.live_map(x["f"], x["c"], x["scores"], x["rnd"], x["draw"], x["disc"], x["last"], x["banner"], x["over"]))
    rtl_case(f"watch {turns} turns", img, cycles, frames, want)


def case_play(seed=279, frames=40):
    """Play mode on the RTL: the pad presses go to both sides on the same cycles (the scripted pad, W2)."""
    import build_ten85, json
    img, mp = build_ten85.build("play", ROOT / "build", name=f"play_rtl_{seed}", seed=seed, levels=("easy", "medium", "hard"),
                                timed=False, pace=0, players=4)
    A, RIGHT = 16, 8
    script = [(0, 0)]
    for k, key in enumerate([A, A, RIGHT, A, A, A, RIGHT, A, A]):
        script += [(3 + 4 * k, key), (5 + 4 * k, 0)]
    seq = [(f * FRAME + 100 * 592, b) for f, b in script]
    work = ROOT / "sim" / "parity_out"
    fdir = work / "play_rtl_frames"
    emus, ef = [], {}
    diffs, lines = parity.run_one(img, frames * FRAME + 1_000, 0x00, 1, work, base=0xA000, quiet=True, pad_seq=seq,
                                  frame_dir=fdir, emu_frames=ef, emu_out=emus)
    check(f"play: RTL trace equals the emulator trace with {len(script) - 1} pad changes ({lines} lines)", diffs == 0,
          f"{diffs} lines differ")
    rtl = {int(f.stem[1:]): read_ppm3(f) for f in fdir.glob("f*.ppm")}
    whole = [int(ln.split()[1]) for ln in (work / f"{img.stem}.rtl.txt").read_text().splitlines()
             if ln.startswith("P ") and ln.split()[2] == "80000"]
    bad = [n for n in whole if rtl.get(n) != ef.get(n)]
    check(f"play: all {len(whole)} whole frames (display on) equal the emulator's, pixel for pixel",
          len(whole) >= frames - 5 and not bad, f"{bad[:5]}")
    sym = json.loads(mp.read_text())
    fs = sym["arrays"]["fs"]["addr"]
    up = sum(1 for i in range(10) if emus[0].mem[fs + i] == 1)
    check("play: your presses turned cards over on your mat (the pad reached the program)", up > 0, f"{up} face up")
    save_png(ROOT / "build" / "play_rtl.png", 400, 200, [rgb222_to_rgb888(p) for p in rtl[frames - 1]], scale=2)


case_table()
case_watch()
case_play()

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
