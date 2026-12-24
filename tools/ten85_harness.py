#!/usr/bin/env python3
"""Headless harness: run the Ten 85 rules engine (games/ten85/engine/rules.owsc) on the emulator and compare it,
move for move, with the host engine's frozen vectors (games/ten85/vectors/).

  python3 tools/ten85_harness.py [units] [rounds] [matches] [special]     (default: all four)
  python3 tools/ten85_harness.py fuzz [N]                       N new random rounds (and N/10 matches) made by the host engine now

For every vector a fresh emulator gets the compiled test driver, the starting position poked into RAM, and runs until
the driver halts (wai).  Then the turn log, the winners, the cycle count and the final position (slot states, cards,
both piles, the random generator state) are read back and compared with the vector.  Needs no RTL.
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "asm")); sys.path.insert(0, str(ROOT / "lang"))
import owfc, owsc, oq85_emu  # noqa: E402

ENGINE = ROOT / "games" / "ten85" / "engine"
VECTORS = ROOT / "games" / "ten85" / "vectors"
THR = {"hard": 0, "medium": 38, "easy": 255}
NONE = 255
QUIET = False


def say(*a):
    if not QUIET:
        print(*a)


class Driver:
    """The compiled test driver and its symbol map."""
    def __init__(self, engine_dir=None):
        path = Path(engine_dir or ENGINE) / "ten85_engine_test.owsc"
        text, comp = owsc.compile_program_ex(path.read_text(), path=path)
        self.rom = owfc.assemble(text, base_dir=path.parent)
        self.sym = owsc.symbol_map(comp)["arrays"]

    def addr(self, name):
        return self.sym[name]["addr"]

    def run(self, setup, max_cycles=60_000_000):
        e = oq85_emu.OQ85Emulator()
        e.load_rom(self.rom)
        setup(e)
        used = 0
        while not e.halted_wai and used < max_cycles:
            e.run_cycles(20000)
            used += 20000
        if not e.halted_wai:
            raise RuntimeError("driver did not finish")
        return e


def poke(e, drv, name, values, start=0):
    a = drv.addr(name) + start
    for i, v in enumerate(values):
        e.mem[a + i] = v


def peek(e, drv, name, n, start=0):
    a = drv.addr(name) + start
    return list(e.mem[a:a + n])


def load_position(e, drv, st, n):
    poke(e, drv, "fs", [x for seat in st["f"] for x in seat])
    poke(e, drv, "cs", [NONE if x is None else x for seat in st["c"] for x in seat])
    poke(e, drv, "dr", st["draw"])
    poke(e, drv, "ds", st["disc"])
    inp = drv.addr("inp")
    e.mem[inp + 13], e.mem[inp + 14] = len(st["draw"]), len(st["disc"])
    r = st["rng"]
    for i in range(4):
        e.mem[inp + 9 + i] = (r >> (8 * i)) & 255


def read_position(e, drv, n):
    out = peek(e, drv, "outv", 24)
    dn, sn = out[10], out[11]
    f = peek(e, drv, "fs", 10 * n); c = peek(e, drv, "cs", 10 * n)
    return {"f": [f[s * 10:s * 10 + 10] for s in range(n)],
            "c": [[None if x == NONE else x for x in c[s * 10:s * 10 + 10]] for s in range(n)],
            "draw": peek(e, drv, "dr", dn), "disc": peek(e, drv, "ds", sn),
            "rng": out[12] | out[13] << 8 | out[14] << 16 | out[15] << 24}


def read_log(e, drv, count, start=0):
    a = peek(e, drv, "lga", count, start); b = peek(e, drv, "lgb", count, start)
    return [[x & 3, (x >> 2) & 3, y, (x >> 4) & 1] for x, y in zip(a, b)]


def winners_in_order(mask, starter, n):
    return [s for s in ((starter + u) % n for u in range(n)) if (mask >> s) & 1]


def set_common(e, drv, mode, n, levels, starter=0, src=0, pick=None):
    inp = drv.addr("inp")
    e.mem[inp], e.mem[inp + 1] = mode, n
    for i, lv in enumerate(levels):
        e.mem[inp + 2 + i] = THR[lv]
    e.mem[inp + 6], e.mem[inp + 7] = starter, src
    e.mem[inp + 8] = NONE if pick is None else pick
    e.mem[inp + 15] = NONE


def diff(name, got, want, problems):
    if got != want:
        problems.append(f"{name}: got {got} want {want}")


def run_units(drv):
    bad = 0
    cases = json.loads((VECTORS / "units.json").read_text())
    for case in cases:
        n, st, exp = case["n"], case["state"], case["expect"]

        def setup(e):
            set_common(e, drv, 1, n, case.get("levels", ["hard"] * n), 0, case["src"], case["pick"])
            load_position(e, drv, st, n)
        e = drv.run(setup)
        out = peek(e, drv, "outv", 24)
        problems = []
        want = exp["result"]
        got = None if out[0] == 1 else [out[1], out[2], out[3]]
        diff("result", got, want, problems)
        if want is not None:
            diff("position", read_position(e, drv, n), exp["state"], problems)
        say(("PASS " if not problems else "FAIL ") + "unit: " + case["name"])
        for p in problems:
            say("     " + p[:300])
        bad += bool(problems)
    return len(cases), bad


def run_rounds(drv, cases=None):
    bad = 0
    cases = cases if cases is not None else json.loads((VECTORS / "rounds.json").read_text())
    for i, case in enumerate(cases):
        n, lv = case["n"], case["levels"]

        def setup(e):
            set_common(e, drv, 2, n, lv, case["starter"])
            load_position(e, drv, case["start"], n)
        e = drv.run(setup)
        out = peek(e, drv, "outv", 24)
        problems = []
        diff("log", read_log(e, drv, out[9]), [list(x) for x in case["log"][:255]], problems)
        diff("log overflow flag", bool(out[21]), len(case["log"]) > 255, problems)
        diff("winners", winners_in_order(out[5], case["starter"], n), case["winners"], problems)
        diff("cycles", out[6] | out[20] << 8, case["cycles"], problems)
        diff("void", bool(out[4]), case["void"], problems)
        diff("end position", read_position(e, drv, n), case["end"], problems)
        say(("PASS " if not problems else "FAIL ") + f"round {i + 1:2d}/{len(cases)}: {n} players {lv} seed {case['seed']}, "
            f"{len(case['log'])} turns")
        for p in problems:
            say("     " + p[:400])
        bad += bool(problems)
    return len(cases), bad


def run_matches(drv, cases=None):
    bad = 0
    cases = cases if cases is not None else json.loads((VECTORS / "matches.json").read_text())
    for i, case in enumerate(cases):
        n, lv, seed = case["n"], case["levels"], case["seed"]

        def setup(e):
            set_common(e, drv, 3, n, lv, 0)
            inp = drv.addr("inp")
            if "trim" in case:
                e.mem[inp + 15] = case["trim"]
            for k in range(4):
                e.mem[inp + 9 + k] = (seed >> (8 * k)) & 255
        e = drv.run(setup, max_cycles=400_000_000)
        out = peek(e, drv, "outv", 24)
        problems = []
        diff("scores", out[16:16 + n], case["scores"], problems)
        diff("winner", None if out[7] == NONE else out[7], case["winner"], problems)
        nr = out[8]
        diff("rounds", nr, len(case["rounds"]), problems)
        ends = peek(e, drv, "r_logn", nr); starts = peek(e, drv, "r_start", nr); wins = peek(e, drv, "r_win", nr)
        cycs = peek(e, drv, "r_cyc", nr); voids = peek(e, drv, "r_void", nr)
        prev = 0
        for k in range(min(nr, len(case["rounds"]))):
            want = case["rounds"][k]
            got = {"starter": starts[k], "winners": winners_in_order(wins[k], starts[k], n), "cycles": cycs[k],
                   "void": bool(voids[k]), "log": read_log(e, drv, ends[k] - prev, prev)}
            prev = ends[k]
            diff(f"round {k + 1}", got, {x: (want[x] if x != "log" else [list(t) for t in want[x]]) for x in got}, problems)
        diff("end position", read_position(e, drv, n), case["end"], problems)
        say(("PASS " if not problems else "FAIL ") + f"match {i + 1}/{len(cases)}: {n} players {lv} seed {seed}: "
            f"{len(case['rounds'])} rounds, scores {case['scores']}")
        for p in problems:
            say("     " + p[:500])
        bad += bool(problems)
    return len(cases), bad


def special_cases():
    """Cases the random vectors almost never reach: the bot's error check right at the threshold, and a match whose
    first deal leaves both piles empty (the round is void and must be dealt again)."""
    sys.path.insert(0, str(ROOT / "games" / "ten85"))
    import ten85_host as H
    units = []
    for level, thr in (("medium", 38),):                 # easy (255) draws without a random number
        for target in (thr - 1, thr, thr + 1):
            g = H.Game(2, [level, "hard"], 4242)
            g.disc = [g.draw.pop(), g.draw.pop()]            # three legal sources
            for cand in range(1, 100000):                    # an rng state whose next byte is exactly `target`
                probe = H.Rng(1); probe.s = (cand * 2654435761) & 0xFFFFFFFF; start = probe.s
                if probe.r8() == target:
                    break
            g.rng.s = start
            st = g.state()
            r = g.turn(0)
            units.append({"name": f"{level} bot, error byte {target} against threshold {thr}", "n": 2, "levels": [level, "hard"],
                          "state": st, "src": NONE, "pick": None,
                          "expect": {"result": None if r is None else list(r), "state": g.state()}})
    matches = []
    for n, lv, seed in ((2, ["hard", "hard"], 0x5151AAAA), (4, ["hard", "medium", "easy", "hard"], 0x6262BBBB)):
        g = H.Game(n, lv, seed); g.draw = []                 # first deal: piles empty -> round 1 is void
        r = g.match(first=0)
        assert r["rounds"][0]["void"] and not r["rounds"][1]["void"]
        matches.append({"n": n, "levels": lv, "seed": seed, "trim": 0, "scores": r["scores"], "winner": r["winner"],
                        "rounds": [{"starter": x["starter"], "winners": x["winners"], "cycles": x["cycles"], "void": x["void"],
                                    "log": x["log"]} for x in r["rounds"]], "end": g.state()})
    return units, matches


def run_special(drv):
    units, matches = special_cases()
    # unit-style cases come with their own expectations; reuse the unit runner on them
    bad = 0
    for case in units:
        n = case["n"]; exp = case["expect"]

        def setup(e):
            set_common(e, drv, 1, n, case["levels"], 0, case["src"], case["pick"])
            load_position(e, drv, case["state"], n)
        e = drv.run(setup)
        out = peek(e, drv, "outv", 24)
        problems = []
        diff("result", None if out[0] == 1 else [out[1], out[2], out[3]], exp["result"], problems)
        diff("position", read_position(e, drv, n), exp["state"], problems)
        say(("PASS " if not problems else "FAIL ") + "special: " + case["name"])
        for p in problems:
            say("     " + p[:300])
        bad += bool(problems)
    t, b = run_matches(drv, matches)
    return len(units) + t, bad + b


def fuzz_cases(count):
    """New cases from the host engine: random seats, bot levels, seeds and starters; every third round starts with
    a short draw pile (so the discard is reshuffled mid-round) and some with both piles nearly empty (void rounds)."""
    sys.path.insert(0, str(ROOT / "games" / "ten85"))
    import ten85_host as H
    combos = [(2, ["hard", "hard"]), (2, ["hard", "easy"]), (2, ["medium", "easy"]), (3, ["hard", "medium", "easy"]),
              (4, ["hard"] * 4), (4, ["easy", "medium", "hard", "easy"]), (3, ["easy"] * 3), (4, ["medium"] * 4)]
    rounds = []
    for k in range(count):
        n, lv = combos[k % len(combos)]
        seed = (0x9E3779B1 * (7919 * k + 12345)) & 0xFFFFFFFF
        g = H.Game(n, lv, seed)
        if k % 3 == 1:                       # short draw pile, the rest moved to the discard
            keep = (k // 3) % 6
            cut, g.draw = g.draw[:len(g.draw) - keep], g.draw[len(g.draw) - keep:]
            g.disc = cut
        if k % 11 == 5:                      # both piles nearly empty
            g.draw, g.disc = g.draw[:1], []
        st0 = g.state(); starter = k % n
        r = g.round(starter)
        rounds.append({"n": n, "levels": lv, "seed": seed, "starter": starter, "start": st0, "log": r["log"],
                       "winners": r["winners"], "cycles": r["cycles"], "void": r["void"], "end": g.state()})
    matches = []
    for k in range(max(1, count // 10)):
        n, lv = combos[k % len(combos)]
        seed = (0x85EBCA6B * (104729 * k + 777)) & 0xFFFFFFFF
        g = H.Game(n, lv, seed); first = k % n
        r = g.match(first=first)
        if first != 0:       # the driver always starts a match with seat 0; keep the cases it can run
            continue
        matches.append({"n": n, "levels": lv, "seed": seed, "scores": r["scores"], "winner": r["winner"],
                        "rounds": [{"starter": x["starter"], "winners": x["winners"], "cycles": x["cycles"], "void": x["void"],
                                    "log": x["log"]} for x in r["rounds"]], "end": g.state()})
    return rounds, matches


def main():
    if sys.argv[1:2] == ["fuzz"]:
        count = int(sys.argv[2]) if len(sys.argv) > 2 else 200
        drv = Driver()
        rounds, matches = fuzz_cases(count)
        global QUIET
        QUIET = True
        tr, br = run_rounds(drv, rounds)
        tm, bm = run_matches(drv, matches)
        voids = sum(1 for r in rounds if r["void"])
        print(f"fuzz: {tr} rounds ({voids} void), {tm} matches: {br + bm} mismatches")
        sys.exit(1 if br + bm else 0)
    what = sys.argv[1:] or ["units", "rounds", "matches", "special"]
    drv = Driver()
    total = bad = 0
    for w in what:
        t, b = {"units": run_units, "rounds": run_rounds, "matches": run_matches, "special": run_special}[w](drv)
        total += t; bad += b
    print(f"\n{'ALL ' + str(total) + ' VECTORS MATCH' if not bad else str(bad) + ' of ' + str(total) + ' FAILED'}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
