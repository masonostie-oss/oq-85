#!/usr/bin/env python3
"""The hardware demo (demos/hwdemo/) on the RTL, on the emulator and in an independent model.

One run of 48 video frames with a scripted pad (the ship moves right, down through the row of balls, beeps, flips,
then up and left), on the Verilator model of the whole chip (sim/tb_trace.sv: +cart, +padseq, +framedir) and on the
emulator, both fed the same image and the same pad bytes on the same cycles.  Checks:

  1. the traces are identical, cycle by cycle (every instruction, every bus write including DMA, a hash of every frame
     and of the PSG's audio output, the final state)
  2. every frame the RTL put out equals the emulator's, pixel for pixel
  3. every frame from the sixth on equals the picture of tools/hwdemo_model.py, which knows only the art, the program's
     intent and the spec's sprite rules (8 per line in table order, priority, flips, 9-bit X), with the raster split
     (status bar unscrolled, playfield scrolled) and the water palette from line 152
  4. the sprite limit: on the row line 9 sprites are found and the 9th is not drawn; the overflow flag the program
     shows (OVF) is 1; per-line statistics are printed
  5. raster timing: every scroll and palette write lands in a vertical blank or in a horizontal blank (h 400-575), the
     playfield scroll in the blank of line 23 and the water palette in the blank of line 151
  6. DMA: three transfers a frame (sprite table, palette, water palette) plus the start map from the cart
  7. sound: the PSG writes of every music step and every A press equal the model's, all four channels are switched
     on and the audio output is not silent
  8. the PPU fetched tiles from the cart window
  9. the starter kit (lang/oq85_kit.owsc) demo, lang/kit_demo.owsc: font unpacked into RAM tiles, text, a sprite moved
     by the pad; RTL equals the emulator and the text shows
 10. sprites at the four screen edges (demos/hwdemo/edges.owsc) on the RTL: the right and bottom edges clip, and since
     REV3 R3-8 (decision 33) a sprite at X 504-511 or Y 248-255 shows its last columns or rows at the left or top edge

Writes build/hwdemo_rtl_fNNNN.png for a few frames.  Run from the repo root: python3 tools/test_hwdemo.py (about 2 min)
"""
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools"))
import parity          # noqa: E402
import build_hwdemo    # noqa: E402
import hwdemo_model as M   # noqa: E402
from oq85_emu import save_png, rgb222_to_rgb888   # noqa: E402

FRAME, LINE = 133_200, 592
N_FRAMES = 48
fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        fails += 1


# pad script: (from video frame, byte).  The byte goes up at line 100 of that frame, far from the program's read.
P = M
PAD_SCRIPT = [(0, 0), (4, P.PAD_RIGHT), (12, P.PAD_DOWN), (14, P.PAD_DOWN | P.PAD_A), (15, P.PAD_DOWN),
              (20, P.PAD_DOWN | P.PAD_B), (21, P.PAD_DOWN), (34, P.PAD_LEFT | P.PAD_UP), (40, P.PAD_A), (41, 0)]


def pad_for_frame(f):
    """The pad byte the program reads during video frame f (it reads near line 24; changes go up at line 100)."""
    v = 0
    for g, b in PAD_SCRIPT:
        if g < f:
            v = b
    return v


def read_ppm3(path):
    raw = path.read_bytes()
    m = re.match(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s", raw)
    body = raw[m.end():]
    return [(body[i] << 4) | (body[i + 1] << 2) | body[i + 2] for i in range(0, len(body), 3)]


def main():
    img, mp = build_hwdemo.build(ROOT / "build")
    work = ROOT / "sim" / "parity_out"
    fdir = work / "hwdemo_frames"
    seq = [(g * FRAME + 100 * LINE, b) for g, b in PAD_SCRIPT]
    emu_frames, emus = {}, []
    cycles = N_FRAMES * FRAME + 1_000
    diffs, lines = parity.run_one(img, cycles, 0x00, 1, work, base=build_hwdemo.BASE, quiet=True, pad_seq=seq,
                                  frame_dir=fdir, emu_frames=emu_frames, emu_out=emus)
    check(f"RTL trace equals the emulator trace ({lines} lines, {cycles} cycles, scripted pad)", diffs == 0,
          f"{diffs} lines differ")
    trace = (work / "hwdemo.rtl.txt").read_text().splitlines()

    # 2. RTL frames vs emulator frames
    rtl = {}
    for f in sorted(fdir.glob("f*.ppm")):
        rtl[int(f.stem[1:])] = read_ppm3(f)
    check(f"the RTL put out {N_FRAMES} frames", sorted(rtl) == list(range(N_FRAMES)), f"{sorted(rtl)[:3]}..{len(rtl)}")
    whole = [int(ln.split()[1]) for ln in trace if ln.startswith("P ") and ln.split()[2] == "80000"]
    bad = [n for n in whole if rtl.get(n) != emu_frames.get(n)]
    check(f"all {len(whole)} whole RTL frames (display on) equal the emulator's, pixel for pixel",
          len(whole) >= N_FRAMES - 2 and not bad, f"frames {bad[:8]}")

    # 3. the model.  The frame that shows frame counter n is video frame n + c; find c on the first compared frame.
    first = 6
    best = None
    for c in range(1, 6):
        d, prev_ovf = M.Demo(), 0
        for n in range(1, first - c + 1):
            prev_ovf = int(M.overflow(d.oam()))
            d.step(pad_for_frame(n - 1 + c))
        if M.picture(d, prev_ovf) == rtl[first]:
            best = c
            break
    check("the model finds the frame that starts the main loop", best is not None)
    if best is None:
        return
    c = best
    print(f"     video frame F shows main-loop frame F - {c}")
    d, prev_ovf = M.Demo(), 0
    states = {}
    for n in range(1, N_FRAMES - c):
        prev_ovf = int(M.overflow(d.oam()))
        d.step(pad_for_frame(n - 1 + c))
        states[n + c] = (d.fr, d.sx, d.sy, d.sflip, d.pad, d.sfx, prev_ovf)
        if n + c >= first:
            want = M.picture(d, prev_ovf)
            got = rtl.get(n + c)
            diff = [i for i in range(80000) if got is None or got[i] != want[i]]
            if diff:
                check(f"frame {n + c} (counter {n}) equals the model", False,
                      f"{len(diff)} pixels differ, first at x={diff[0] % 400} y={diff[0] // 400}")
                save_png(ROOT / "build" / f"hwdemo_model_f{n + c:04d}.png", 400, 200, [rgb222_to_rgb888(p) for p in want], scale=2)
                save_png(ROOT / "build" / f"hwdemo_rtl_f{n + c:04d}.png", 400, 200, [rgb222_to_rgb888(p) for p in got], scale=2)
                break
    else:
        check(f"frames {first}-{N_FRAMES - 1} equal the independent model, pixel for pixel", True)
    for f in (8, 26, 33, N_FRAMES - 1):
        save_png(ROOT / "build" / f"hwdemo_rtl_f{f:04d}.png", 400, 200, [rgb222_to_rgb888(p) for p in rtl[f]], scale=2)

    # the pad really steered the ship
    fr, sx, sy, sflip, pad, sfx, _ = states[33]
    check("the pad moved the ship right 16 and down, and flipped it", sx == M.A.SHIP_X0 + 16 and sy >= M.A.ROW_Y and sflip,
          f"x={sx} y={sy} flip={sflip}")

    # 4. sprite limit
    oam = d.oam()
    keep, over = M.line_sprites(oam, M.A.ROW_Y)
    row9 = 7 + M.A.ROW_N - 1
    check("on the row line the 9th row ball is found but not kept", over and row9 not in keep, f"{keep}")
    f_last = rtl[N_FRAMES - 1]
    x9 = M.A.ROW_X0 + M.A.ROW_DX * (M.A.ROW_N - 1) + 3
    ball = {M.A.BASE_PAL[M.A.MAGENTA], M.A.BASE_PAL[M.A.GOLD]}
    check("the RTL frame has no ball pixel where the 9th row ball would be", f_last[(M.A.ROW_Y + 4) * 400 + x9] not in ball)
    cnt = [len([i for i, s in enumerate(oam) if 0 <= y - s[0] < 8]) for y in range(200)]
    print(f"     last frame: sprites found per line max {max(cnt)}, lines with more than 8: {sum(1 for n in cnt if n > 8)}")
    check("the status bar shows OVF 1 (overflow flag read back by the program)", states[N_FRAMES - 1][6] == 1)

    # 5. raster timing of scroll and palette writes
    ws = [ln.split() for ln in trace if ln.startswith("W ")]
    ws = [(int(w[1]), int(w[2], 16), int(w[3], 16)) for w in ws]
    on = min(cy for cy, a, v in ws if a == 0x8000 and v & 0x80)          # the display goes on; before that, no rule
    raster = [(cy, a, v) for cy, a, v in ws if cy > on and (a in (0x8002, 0x8003, 0x8009) or 0x8010 <= a <= 0x801F)]
    late = []
    split23, water151 = set(), set()
    for cy, a, v in raster:
        pos = cy % FRAME
        ly, h = pos // LINE, pos % LINE
        if ly < 200 and not (400 <= h < 576):
            late.append((cy // FRAME, ly, h, hex(a)))
        if ly == 23 and a == 0x8002:
            split23.add(cy // FRAME)
        if ly == 151 and a == 0x8010:
            water151.add(cy // FRAME)
    check(f"all {len(raster)} scroll and palette writes with the display on land in a blank", not late, f"{late[:4]}")
    want_frames = set(range(c + 1, N_FRAMES))
    check("the playfield scroll is written in the blank of line 23, every frame", want_frames <= split23,
          f"missing {sorted(want_frames - split23)[:5]}")
    check("the water palette is written in the blank of line 151, every frame", want_frames <= water151,
          f"missing {sorted(want_frames - water151)[:5]}")
    hs = sorted(cy % LINE for cy, a, v in raster if (cy % FRAME) // LINE == 23)
    if hs:
        print(f"     line 23 split writes at h {hs[0]}-{hs[-1]} (blank is h 400-575)")
    hs = sorted(cy % LINE for cy, a, v in raster if (cy % FRAME) // LINE == 151)
    if hs:
        print(f"     line 151 water palette writes at h {hs[0]}-{hs[-1]}")

    # 6. DMA starts per frame
    starts = [(cy, v) for cy, a, v in ws if a == 0x8076 and v & 0x80]
    per = {}
    for cy, v in starts:
        per[cy // FRAME] = per.get(cy // FRAME, 0) + 1
    steady = [per.get(f, 0) for f in range(c + 2, N_FRAMES - 1)]
    check("DMA: three transfers every frame in the main loop", steady and all(n == 3 for n in steady), f"{steady}")
    big = [cy for cy, a, v in ws if 0x7000 <= a < 0x7800][:2048]
    check("DMA: the start map was copied from the cart into RAM (2048 bytes)", len(big) == 2048)

    # 7. sound
    psg = [(cy, a - 0x8000, v) for cy, a, v in ws if 0x8020 <= a <= 0x803F]
    bad = []
    nsteps = npress = 0
    for f in range(c + 1, N_FRAMES - 1):
        fr_after = f - c + 1                        # the step run during frame f set the counter to this
        lo, hi = f * FRAME, (f + 1) * FRAME
        logic = [(r, v) for cy, r, v in psg if lo + 24 * LINE <= cy < lo + 152 * LINE]
        vbl = [(r, v) for cy, r, v in psg if lo + 152 * LINE <= cy < hi]
        st = states.get(f + 1)
        want_logic = M.sfx_writes(2, 0) if st and st[5] else []
        npress += bool(want_logic)
        if logic != want_logic:
            bad.append(("sfx", f, logic, want_logic))
        if vbl != M.music_writes(fr_after):
            bad.append(("music", f, vbl, M.music_writes(fr_after)))
        nsteps += bool(M.music_writes(fr_after))
    check(f"PSG writes equal the model: {nsteps} music steps and {npress} A presses", not bad and npress == 2, f"{bad[:2]}")
    master = [v for cy, r, v in psg if r == 0x2F]
    check("all four channels switched on (PSG_MASTER bits 3-0)", master and master[-1] & 0x8F == 0x8F, f"{master}")
    aud = [ln for ln in trace if ln.startswith("E AUD")][0]
    m = re.search(r"ticks=(\d+) ones=(\d+)", aud)
    ticks, ones = int(m.group(1)), int(m.group(2))
    check("the audio output is not silent", 0 < ones < ticks, aud)
    used = {r for cy, r, v in psg}
    check("pulse 1, pulse 2, wave (and wave RAM) and noise all written",
          {0x21, 0x25, 0x29, 0x2D} <= used and any(0x30 <= r <= 0x3F for r in used))

    # 8. tiles from the cart window
    log = (work / "hwdemo.rtl.log").read_text()
    m = re.search(r"cart=(\d+) rom=(\d+) ram=(\d+)", log)
    check("the PPU fetched from the cart window", m and int(m.group(1)) > 0, log[-300:])
    if m:
        print(f"     PPU slot addresses: cart window {m.group(1)}, RAM {m.group(3)}, system ROM {m.group(2)}")


def edges():
    work = ROOT / "sim" / "parity_out"
    fp = work / "edges_rtl.ppm"
    diffs, _ = parity.run_one(ROOT / "demos" / "hwdemo" / "edges.owsc", 4 * FRAME + 1_000, 0x00, 1, work, quiet=True, frame=fp)
    check("edges: RTL trace equals the emulator trace", diffs == 0)
    fb = read_ppm3(fp)
    bg = fb[10 * 400 + 10]
    right = all(fb[60 * 400 + x] != bg for x in range(396, 400))
    bottom = all(fb[y * 400 + 140] != bg for y in range(196, 200))
    left = all(fb[50 * 400 + x] != bg for x in range(4)) and fb[50 * 400 + 4] == bg
    top = all(fb[y * 400 + 100] != bg for y in range(4)) and fb[4 * 400 + 100] == bg
    check("edges: a sprite at x 396 / y 196 shows its first 4 columns / rows (right and bottom edges clip)", right and bottom)
    check("edges: a sprite at x 508 / y 252 shows its last 4 columns / rows at x 0-3 / lines 0-3 (R3-8 wrap)", left and top)


def kit():
    work = ROOT / "sim" / "parity_out"
    fp = work / "kit_rtl.ppm"
    seq = [(0, 0x00), (2 * FRAME, 0x09)]               # from frame 2: up + right
    diffs, _ = parity.run_one(ROOT / "lang" / "kit_demo.owsc", 6 * FRAME + 1_000, 0x00, 1, work, quiet=True, frame=fp,
                              pad_seq=seq)
    check("kit demo: RTL trace equals the emulator trace", diffs == 0)
    fb = read_ppm3(fp)
    text = sum(1 for y in range(16, 24) for x in range(128, 264) if fb[y * 400 + x] == 0x3C)   # yellow (3,3,0)
    gold = [i for i in range(80000) if fb[i] == 0x38]                                         # colour 10: the square
    check("kit demo: the title text is drawn in the font's colour", text > 200, f"{text} pixels")
    check("kit demo: the pad moved the square up and right", gold and min(i % 400 for i in gold) > 192
          and min(i // 400 for i in gold) < 96, f"{(min(i % 400 for i in gold), min(i // 400 for i in gold)) if gold else None}")


main()
kit()
edges()
print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
