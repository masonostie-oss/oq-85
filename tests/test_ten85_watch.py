#!/usr/bin/env python3
"""Check Ten 85 watch mode (games/ten85/ui/watch.owsc): four bots playing on the table screen.

For each case the program is built with a seed and a stop point (after N turns, after N rounds, or the whole match),
run on the emulator until it halts, and then
  1. the game state in RAM (slots, cards, both piles, the random generator) equals the host engine's state at the same
     point, which this file steps by itself turn by turn (a separate re-implementation of the round and match flow)
  2. the tile map in RAM equals the map the independent screen model (tools/ten85_screen_model.py) draws for that state
  3. the 400 x 200 picture the chip produced equals the picture composed from that map (pixel for pixel)
Run: python3 tests/test_ten85_watch.py          (about 2 minutes)
     python3 tests/test_ten85_watch.py all      (more seeds and stop points, about 6 minutes)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "games" / "ten85"))
import build_ten85, ten85_screen_model as model  # noqa: E402
import ten85_host as host  # noqa: E402
import emu_core  # noqa: E402
from oq85_emu import rgb222_to_rgb888  # noqa: E402
import gen_art  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        fails += 1


LEVELS = ["hard", "hard", "medium", "easy"]


# ---- the host side: the same flow as watch.owsc, one turn at a time ----------------------------
def host_turn(g, p):
    """One turn on the host engine; returns (first card, source, finished) or None if both piles are empty."""
    if not g.draw:
        if not g.disc:
            return None
        g.draw, g.disc = g.disc, []
        g.shuffle(g.draw)
    src = g.bot_source(p)
    first = g.draw[-1] if src == host.SRC_DRAW else g.disc[-1] if src == host.SRC_DISC else g.c[p][g.f[p].index(host.D)]
    _, _, won = g.turn(p, src)
    return first, src, won


def snapshot(g, rnd, scores, last=None, banner=None, over=False):
    f = [x for row in g.f for x in row]
    c = [255 if x is None else x for row in g.c for x in row]
    return dict(f=f, c=c, scores=list(scores), rnd=rnd, draw=list(g.draw), disc=list(g.disc), last=last, banner=banner,
                over=over, rng=g.rng.s)


def host_play(seed, stop_turns=0, stop_rounds=0):
    g = host.Game(4, LEVELS, seed)
    scores, starter, rnd, turns, rounds = [0] * 4, 0, 1, 0, 0
    while rnd < 60:
        won_any, void, cyc, finished, wins = False, False, 0, False, 0
        while not finished:
            for u in range(4):
                p = (starter + u) % 4
                r = host_turn(g, p)
                if r is None:
                    void, finished = not won_any, True
                    break
                first, src, won = r
                if won:
                    won_any, wins = True, wins | (1 << p)
                turns += 1
                if stop_turns and turns == stop_turns:
                    return snapshot(g, rnd, scores, (first, src, won, p))
            else:
                if won_any:
                    finished = True
                else:
                    cyc += 1
                    if cyc == 255:
                        void, finished = True, True
            if finished:
                break
        rounds += 1
        if not void:
            scores = [s + ((wins >> k) & 1) for k, s in enumerate(scores)]
            top = max(scores)
            if top >= 3 and scores.count(top) == 1:
                w = scores.index(top)
                return snapshot(g, rnd, scores, (first, src, won, p), banner=model.NAMES[w] + " WINS", over=False)
            starter = (starter + 1) % 4
        g.deal()
        rnd += 1
        if stop_rounds and rounds == stop_rounds:
            return snapshot(g, rnd, scores)
    raise RuntimeError("match did not end")


# ---- the emulator side ---------------------------------------------------------------------
def run_watch(seed, stop_turns=0, stop_rounds=0):
    name = f"watch_{seed}_{stop_turns}_{stop_rounds}"
    img, mp = build_ten85.build("watch", ROOT / "build", name=name, seed=seed, pause=0, stop_turns=stop_turns,
                                stop_rounds=stop_rounds, levels=LEVELS)
    import json
    sym = json.loads(mp.read_text())
    e = emu_core.new()
    e.load_rom(img.read_bytes(), base_addr=0xA000)
    used = 0
    while not e.halted_wai and used < 400_000_000:
        e.run_cycles(100000)
        used += 100000
    if not e.halted_wai:
        raise RuntimeError("watch program did not halt")
    e.run(max_cycles=1 << 40, frames=2, stop_on_halt=False)       # let the chip finish a complete picture
    return e, sym


def run_watch_paced(seed, stop_turns, pause):
    img, mp = build_ten85.build("watch", ROOT / "build", name="watch_paced", seed=seed, pause=pause, stop_turns=stop_turns,
                                levels=LEVELS)
    e = emu_core.new()
    e.load_rom(img.read_bytes(), base_addr=0xA000)
    used = 0
    while not e.halted_wai and used < 400_000_000:
        e.run_cycles(100000)
        used += 100000
    return e, mp


def arr(e, sym, n, k):
    a = sym["arrays"][n]["addr"]
    return [e.mem[a + i] for i in range(k)]


def case(seed, stop_turns=0, stop_rounds=0, label=""):
    what = label or f"seed {seed}, " + (f"after {stop_turns} turns" if stop_turns else f"after {stop_rounds} rounds" if stop_rounds else "whole match")
    exp = host_play(seed, stop_turns, stop_rounds)
    e, sym = run_watch(seed, stop_turns, stop_rounds)
    dn, sn = e.mem[sym["vars"]["dn"]], e.mem[sym["vars"]["sn"]]
    st = dict(f=arr(e, sym, "fs", 40), c=arr(e, sym, "cs", 40), draw=arr(e, sym, "dr", dn), disc=arr(e, sym, "ds", sn),
              scores=arr(e, sym, "scores", 4), rnd=e.mem[sym["vars"]["round_no"]],
              rng=sum(e.mem[sym["vars"][f"s{i}"]] << (8 * i) for i in range(4)))
    # slots of an empty slot hold 255 on both sides; compare everything the game owns
    bad = [k for k in ("f", "c", "draw", "disc", "scores", "rnd", "rng") if st[k] != exp[k]]
    check(f"{what}: game state equals the host engine", not bad, f"differs in {bad}")
    m = model.live_map(exp["f"], exp["c"], exp["scores"], exp["rnd"], exp["draw"], exp["disc"], exp["last"], exp["banner"], exp["over"])
    got = [[e.mem[0x7000 + r * 64 + c] for c in range(64)] for r in range(32)]
    diff = [(r, c) for r in range(32) for c in range(64) if got[r][c] != m[r][c]]
    check(f"{what}: tile map equals the model's picture", not diff, f"{len(diff)} cells differ, first {diff[:4]}")
    w, h, frame = e.render_frame()
    pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
    px = model.frame_pixels(m)
    nbad = sum(1 for y in range(200) for x in range(400) if pal[px[y][x]] != frame[y * w + x])
    check(f"{what}: frame equals the composed picture", nbad == 0, f"{nbad} pixels differ")
    if st["rnd"] != exp["rnd"] or bad:
        return
    return exp


def main():
    allmode = emu_core.argv()[:1] == ["all"]
    case(279, stop_turns=1)
    case(279, stop_turns=20)
    case(1234, stop_turns=37)
    case(279, stop_rounds=2)
    exp = case(279)
    check("the match ended with a winner banner", exp is not None and exp["banner"] is not None)
    e, _ = run_watch_paced(279, 5, 2)
    check("with a pause the program waits for the picture chip (5 turns x 2 frames)", e.frames >= 8, f"only {e.frames} frames")
    check("display, background and sprites are on, tiles come from the cart window", e.ppu_ctrl == 0x8C and e.tile_hi == 0xA0)
    if allmode:
        for seed, t in ((99999, 9), (7, 64), (4242, 150)):
            case(seed, stop_turns=t)
        case(7, stop_rounds=1)
        case(1234, stop_rounds=3)
        for seed in (7, 31337):
            case(seed)
    print("\nALL PASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
