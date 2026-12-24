#!/usr/bin/env python3
"""Ten 85 sound: renders the effects of games/ten85/ui/sound.owsc with the emulator's PSG (the fast C core's when it is built; --python: the reference's) and measures what comes out.
Every note of the table is checked for its pitch, the jingles for the order of their notes, the tick for being noise (not a tone),
and the tests' own build (SND = 0) for never touching the PSG.  Run from the repo root:  python3 tests/test_ten85_sound.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("tools", "asm", "lang", "emu"):
    sys.path.insert(0, str(ROOT / d))
import owsc, owfc, emu_core  # noqa: E402

LIB = (ROOT / "games" / "ten85" / "ui" / "sound.owsc").read_text()
HZ = [261.63, 329.63, 392.00, 440.00, 523.25, 587.33, 659.26, 698.46, 783.99, 1046.50]     # C4 E4 G4 A4 C5 D5 E5 F5 G5 C6
NAMES = ["C4", "E4", "G4", "A4", "C5", "D5", "E5", "F5", "G5", "C6"]
FRAME = 133_200
fails = 0


def check(name, cond):
    global fails
    print(("ok    " if cond else "FAIL  ") + name)
    fails += 0 if cond else 1


def render(calls, cycles, snd=1, jnote=8, record=True):
    src = (f"const SND = {snd};\nconst J_NOTE = {jnote};\nconst OWL_EXIT = 0;\nlet view: u8 = 0;\nstruct Slow {{ mus_on: u8, mus_i: u8, mus_w: u8 }}\nlet q: Slow;\nfn pause(n: u8) {{\n    let pn: u8 = n;\n    let pv: u8 = 0;\n"
           "    while pn != 0 {\n        mmio_write(1, 2);\n        pv = 0;\n        while pv == 0 {\n            pv = mmio_read(1) & 2;\n        }\n        pn -= 1;\n    }\n}\n"
           + LIB + "\nsnd_init();\n" + calls + "\nwhile 1 {\n    asm { wai };\n}\n")
    rom = owfc.assemble(owsc.compile_owsc(src, base_addr=0xC000, path=ROOT / "games" / "ten85" / "ui" / "x.owsc"), base_addr=0xC000, base_dir=ROOT / "asm")
    e = emu_core.new(audio=True, record_audio=record)
    e.load_rom(rom, base_addr=0xC000)
    e.run(max_cycles=cycles, max_instr=None, frames=None, stop_on_halt=False)
    return e


SR = 50_000.0


def freq(samples, t0, t1):
    """pitch in Hz from the rising edges of the (mean-removed) samples between t0 and t1 seconds; None when there are fewer than 3"""
    seg = samples[int(t0 * SR):int(t1 * SR)]
    if len(seg) < 10:
        return None
    mean = sum(seg) / len(seg)
    edges = [i for i in range(1, len(seg)) if seg[i - 1] < mean <= seg[i]]
    if len(edges) < 3:
        return None
    return (len(edges) - 1) * SR / (edges[-1] - edges[0])


# every note: constant volume (envelope speed 0), 50% duty, 0.12 s
for n in range(10):
    e = render(f"note({n}, $F0, 2);", 1_000_000)
    f = freq(e.psg.samples, 0.03, 0.12)
    check(f"note {NAMES[n]}: {f and round(f, 1)} Hz (want {HZ[n]}, within 1.5%)", f is not None and abs(f - HZ[n]) / HZ[n] < 0.015)

# the jingles: the first note is struck right after the setup code, then one every J_NOTE frames
t_note = 8 * FRAME / 8_000_000
for name, want in (("jingle_round", [4, 6, 8]), ("jingle_win", [4, 6, 8, 9]), ("jingle_lose", [2, 1, 0])):
    cyc = int((len(want) * 8 + 4) * FRAME)
    e = render(name + "();", cyc)
    got = []
    for k in range(len(want)):
        f = freq(e.psg.samples, k * t_note + 0.03, k * t_note + 0.10)
        got.append(None if f is None else min(range(10), key=lambda i: abs(HZ[i] - f)))
    check(f"{name}: notes {[NAMES[i] for i in got if i is not None]} (want {[NAMES[i] for i in want]})", got == want)

# the effects that fade out by themselves must really be quiet again a second later
e = render("sfx_place(0);\nsfx_place(1);", 9_000_000)
sm = e.psg.samples
end = sm[int(0.85 * SR):int(1.0 * SR)]
check("sfx_place: the blip has faded out within a second", len(set(end)) == 1)
e = render("sfx_place(0);", 1_000_000)
f0 = freq(e.psg.samples, 0.02, 0.10)
e = render("sfx_place(1);", 1_000_000)
f1 = freq(e.psg.samples, 0.02, 0.10)
check(f"sfx_place: you blip higher ({f0 and round(f0)} Hz) than a bot ({f1 and round(f1)} Hz)", f0 is not None and f1 is not None and f0 > f1)

# the tick is noise: many level changes, no steady pitch, and over by itself
e = render("sfx_flip();", 1_000_000)
seg = e.psg.samples[int(0.0 * SR):int(0.1 * SR)]
mean = sum(seg) / len(seg)
edges = [i for i in range(1, len(seg)) if seg[i - 1] < mean <= seg[i]]
gaps = sorted(b - a for a, b in zip(edges, edges[1:]))
check(f"sfx_flip: noise ({len(edges)} edges, irregular gaps), not a tone", len(edges) > 30 and gaps[-1] > 2 * gaps[len(gaps) // 2])
e = render("sfx_flip();", 9_000_000)
check("sfx_flip: silent again after a second", len(set(e.psg.samples[int(0.85 * SR):int(1.0 * SR)])) == 1)

# the build for the tests (SND = 0) writes nothing to the PSG
e = render("sfx_place(0);\nsfx_flip();\njingle_round();\njingle_win();\njingle_lose();", 3_000_000, snd=0, jnote=0, record=False)
check("SND = 0: all effects together leave every PSG register at zero", all(v == 0 for v in e.psg.ctrl))

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
