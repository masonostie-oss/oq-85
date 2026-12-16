#!/usr/bin/env python3
"""Ten 85 host rules engine: the reference the OWSC engine must match, move for move.

Everything here is deterministic from (players, levels, seed).  Rules: TEN85_RULES.md.
  python3 ten85_host.py stats      # balance numbers
  python3 ten85_host.py vectors    # write vectors/*.json
  python3 ten85_host.py selftest   # check the engine against its own unit cases
"""
import json, sys, copy
from pathlib import Path

JOKER, JACK, QUEEN, KING = 0, 11, 12, 13
D, U, E = 0, 1, 2                     # slot state: face-down, face-up, empty (card in hand)
SRC_DRAW, SRC_DISC, SRC_FLIP = 0, 1, 2
ERR = {"hard": 0, "medium": 38, "easy": 255}   # error chance = value / 256 per decision; 255 = Easy: it just draws (decision 80)
WIN_POINTS = 3

class Rng:
    """32-bit Galois LFSR, polynomial $80200003 (x^32+x^22+x^2+x+1, maximal), shifting right.
    Seed 0 is replaced by $ACE1ACE1.  A byte = 8 shifts, result = low byte of the state.
    After seeding, 16 bytes are discarded (a plain LFSR gives near-identical shuffles for
    neighbouring seeds; the warm-up spreads them).  Seed from timing (frame counter at button
    presses), never from a fixed small number."""
    WARMUP = 16
    def __init__(s, seed):
        s.s = (seed & 0xFFFFFFFF) or 0xACE1ACE1
        for _ in range(Rng.WARMUP): s.r8()
    def r8(s):
        for _ in range(8):
            lsb = s.s & 1; s.s >>= 1
            if lsb: s.s ^= 0x80200003
        return s.s & 0xFF
    def below(s, n):
        """Unbiased 0..n-1.  n <= 1 uses no randomness.  Mask = smallest 2^k-1 >= n-1; retry if >= n."""
        if n <= 1: return 0
        mask = 1
        while mask < n - 1: mask = mask * 2 + 1
        while True:
            x = s.r8() & mask
            if x < n: return x

def make_deck():
    d = []
    for r in range(1, 14): d += [r] * 4
    return d + [JOKER, JOKER]            # 54 cards, canonical order before the shuffle

class Game:
    def __init__(g, n, levels, seed):
        assert 2 <= n <= 4 and len(levels) == n
        g.n, g.levels, g.rng = n, list(levels), Rng(seed)
        g.scores = [0] * n
        g.deal()
    # ---- setup ----
    def shuffle(g, a):
        for i in range(len(a) - 1, 0, -1):
            j = g.rng.below(i + 1); a[i], a[j] = a[j], a[i]
    def deal(g):
        deck = make_deck(); g.shuffle(deck)
        g.f = [[D] * 10 for _ in range(g.n)]
        g.c = [[None] * 10 for _ in range(g.n)]
        for s in range(g.n):
            for k in range(10): g.c[s][k] = deck.pop()
        g.draw, g.disc = deck, []        # top of each pile = last element
    # ---- state helpers ----
    def state(g):
        return {"f": copy.deepcopy(g.f), "c": copy.deepcopy(g.c), "draw": list(g.draw),
                "disc": list(g.disc), "rng": g.rng.s}
    def load(g, st):
        g.f, g.c = copy.deepcopy(st["f"]), copy.deepcopy(st["c"])
        g.draw, g.disc, g.rng.s = list(st["draw"]), list(st["disc"]), st["rng"]
    def complete(g, p): return all(x == U for x in g.f[p])
    # ---- bot ----
    def val(g, p, card):
        if card is None: return -1
        if card in (JOKER, JACK): return 0
        if card in (QUEEN, KING): return 3 if D in g.f[p] else 2
        k = card - 1; f = g.f[p][k]
        if f == D: return 3
        if f == E: return 2
        return 3 if g.c[p][k] in (QUEEN, KING) else 0
    def bot_source(g, p):
        legal = [SRC_DRAW] + ([SRC_DISC] if g.disc else []) + ([SRC_FLIP] if D in g.f[p] else [])
        thr = ERR[g.levels[p]]
        if thr == 255: return SRC_DRAW          # Easy never looks at the tops: it takes the draw pile (no random draw)
        if thr and g.rng.r8() < thr:
            return legal[g.rng.below(len(legal))]
        vd = g.val(p, g.draw[-1]); vc = g.val(p, g.disc[-1]) if g.disc else -1
        if max(vd, vc) == 0 and D in g.f[p]: return SRC_FLIP
        return SRC_DRAW if vd >= vc else SRC_DISC
    # ---- one turn ----
    def place(g, p, k, card):
        was, h = g.f[p][k], g.c[p][k]
        g.c[p][k], g.f[p][k] = card, U
        return h if was == D else None
    def turn(g, p, src=None, pick=None, flip=None):
        """Returns (src, steps, won) or None if the round is void (both piles empty).
        pick(slots) chooses a wild's slot; default is the lowest slot.  flip = which hidden slot a flip lifts out
        (default: the lowest; ignored if that slot is not hidden)."""
        if not g.draw:
            if not g.disc: return None
            g.draw, g.disc = g.disc, []; g.shuffle(g.draw)
        if src is None: src = g.bot_source(p)
        if src == SRC_DRAW: focus = g.draw.pop()
        elif src == SRC_DISC: focus = g.disc.pop()
        else:
            k = g.f[p].index(D) if flip is None or g.f[p][flip] != D else flip
            focus = g.c[p][k]; g.f[p][k], g.c[p][k] = E, None
        steps = 0
        while True:
            g.hand = focus          # the card in hand (for a pick callback and for screens)
            if focus in (JOKER, JACK): g.disc.append(focus); return (src, steps, 0)
            if focus in (QUEEN, KING):
                slots = [k for k in range(10) if g.f[p][k] == D] or [k for k in range(10) if g.f[p][k] == E]
                k = slots[0] if pick is None else pick(slots)
                nxt = g.place(p, k, focus)
            else:
                k = focus - 1
                if g.f[p][k] == U:
                    if g.c[p][k] in (QUEEN, KING):      # bump: take the wild out, put the number in
                        g.c[p][k], focus = focus, g.c[p][k]; continue
                    g.disc.append(focus); return (src, steps, 0)   # duplicate
                nxt = g.place(p, k, focus)
            steps += 1
            if g.complete(p):
                if nxt is not None: g.disc.append(nxt)      # a card still in hand goes to the discard
                return (src, steps, 1)
            if nxt is None: return (src, steps, 0)
            focus = nxt
    # ---- one round, equal turns ----
    def round(g, starter, cap=400):
        log = []; t = 0
        while t < g.n * cap:
            p = (starter + t) % g.n
            r = g.turn(p)
            if r is None: return {"void": True, "log": log, "winners": [], "cycles": t // g.n}
            log.append((p,) + r)
            if r[2]:
                win = [p]
                for u in range(t % g.n + 1, g.n):          # finish the cycle
                    q = (starter + u) % g.n
                    r2 = g.turn(q)
                    if r2 is None: break
                    log.append((q,) + r2)
                    if r2[2]: win.append(q)
                return {"void": False, "log": log, "winners": win, "cycles": t // g.n + 1}
            t += 1
        return {"void": True, "log": log, "winners": [], "cycles": cap}
    # ---- match: first to 3 points, unique leader; starter rotates; void = replay ----
    def match(g, first=0, max_rounds=60):
        rounds = []; r = 0; starter = first
        while len(rounds) < max_rounds:
            res = g.round(starter); rounds.append({"starter": starter, **res})
            if res["void"]: g.deal(); continue
            for w in res["winners"]: g.scores[w] += 1
            top = max(g.scores)
            if top >= WIN_POINTS and g.scores.count(top) == 1:
                return {"rounds": rounds, "scores": list(g.scores), "winner": g.scores.index(top)}
            starter = (starter + 1) % g.n; g.deal()
        return {"rounds": rounds, "scores": list(g.scores), "winner": None}

# ---------------------------------------------------------------- unit cases
def S(f, c, draw=(), disc=(), rng=0xACE1ACE1):
    return {"f": f, "c": c, "draw": list(draw), "disc": list(disc), "rng": rng}
def mat(spec):
    """'D' hidden, 'U' up, 'E' empty; cards as list.  Returns (f, c)."""
    f = [{"D": D, "U": U, "E": E}[x] for x in spec[0]]
    return f, list(spec[1])
def unit_cases():
    cases = []
    def add(name, n, mats, draw, disc, src, pick=None, rng=0xACE1ACE1):
        f = [mat(m)[0] for m in mats]; c = [mat(m)[1] for m in mats]
        cases.append({"name": name, "n": n, "state": S(f, c, draw, disc, rng), "src": src, "pick": pick})
    base_f = "DDDDDDDDDD"; base_c = [1,2,3,4,5,6,7,8,9,10]
    other = ("DDDDDDDDDD", [1,2,3,4,5,6,7,8,9,10])
    add("number into hidden slot chains", 2, [(base_f, [9,1,2,3,4,5,6,7,8,10]), other], [1], [], SRC_DRAW)
    add("number into empty slot ends turn", 2, [("EDDDDDDDDD", [None,2,3,4,5,6,7,8,9,10]), other], [1], [], SRC_DRAW)
    add("duplicate of a natural card is discarded", 2, [("UDDDDDDDDD", [1,2,3,4,5,6,7,8,9,10]), other], [1], [], SRC_DRAW)
    add("number bumps a wild", 2, [("UDDDDDDDDD", [12,2,3,4,5,6,7,8,9,10]), other], [1], [], SRC_DRAW)
    add("jack ends the turn", 2, [(base_f, base_c), other], [JACK], [], SRC_DRAW)
    add("joker ends the turn", 2, [(base_f, base_c), other], [JOKER], [], SRC_DRAW)
    add("wild goes to the lowest hidden slot", 2, [("UDUDDDDDDD", [1,5,3,4,5,6,7,8,9,10]), other], [KING], [], SRC_DRAW)
    add("wild chooses by pick", 2, [("UDUDDDDDDD", [1,11,3,11,5,6,7,8,9,10]), other], [KING], [], SRC_DRAW, pick=3)
    add("wild uses an empty slot when none hidden", 2, [("UUEUUUUUUU", [1,2,None,4,5,6,7,8,9,10]), other], [QUEEN], [], SRC_DRAW)
    add("last card wins", 2, [("UUUUUUUUUD", [1,2,3,4,5,6,7,8,9,10]), other], [10], [], SRC_DRAW)
    add("take the discard", 2, [(base_f, base_c), other], [JACK], [4], SRC_DISC)
    add("flip a hidden card", 2, [(base_f, [3,2,1,4,5,6,7,8,9,10]), other], [JACK], [], SRC_FLIP)
    add("flip chain onto an empty slot", 2, [(base_f, [1,2,3,4,5,6,7,8,9,10]), other], [JACK], [], SRC_FLIP)
    add("empty draw pile reshuffles the discard", 2, [(base_f, base_c), other], [], [1,2,3,JACK,JOKER,6,7], SRC_DRAW, rng=0x12345678)
    add("both piles empty is void", 2, [(base_f, base_c), other], [], [], SRC_DRAW)
    return cases
def run_unit(case):
    g = Game(case["n"], ["hard"] * case["n"], 1); g.load(case["state"])
    pick = None if case["pick"] is None else (lambda slots, k=case["pick"]: k if k in slots else slots[0])
    r = g.turn(0, case["src"], pick)
    return {"result": None if r is None else list(r), "state": g.state()}

# ---------------------------------------------------------------- stats
def stats(n_rounds=20000):
    def rate(levels, seed0, rounds):
        n = len(levels); wins = [0]*n; ties = 0; cyc = 0; ok = 0; bypos = [0]*n; sole = 0
        for i in range(rounds):
            g = Game(n, levels, seed0 + i * 7919); st = i % n
            r = g.round(st)
            if r["void"]: continue
            ok += 1; cyc += r["cycles"]
            if len(r["winners"]) > 1: ties += 1; continue
            w = r["winners"][0]; wins[w] += 1; bypos[(w - st) % n] += 1; sole += 1
        return {"ties%": round(100*ties/ok, 1), "sole wins by seat %": [round(100*x/sole, 1) for x in wins],
                "starter-offset share %": [round(100*x/sole, 1) for x in bypos], "avg cycles": round(cyc/ok, 2)}
    out = {}
    out["hard mirror 1v1"] = rate(["hard"]*2, 1, n_rounds)
    out["hard mirror 4p"] = rate(["hard"]*4, 2, n_rounds//2)
    out["hard vs easy 1v1 (hard = seat 0)"] = rate(["hard","easy"], 3, n_rounds)
    out["hard vs medium 1v1"] = rate(["hard","medium"], 4, n_rounds)
    out["medium vs easy 1v1"] = rate(["medium","easy"], 5, n_rounds)
    return out

def match_stats(m=3000):
    res = {}
    for name, lv in (("hard vs easy", ["hard","easy"]), ("hard vs medium", ["hard","medium"]), ("hard mirror", ["hard","hard"])):
        w = [0, 0]; rounds = 0; none = 0
        for i in range(m):
            g = Game(2, lv, 1000 + i * 31); r = g.match(first=i % 2)
            if r["winner"] is None: none += 1; continue
            w[r["winner"]] += 1; rounds += len(r["rounds"])
        ok = m - none
        res[name] = {"seat0 match win %": round(100*w[0]/ok, 1), "rounds/match": round(rounds/ok, 1), "unfinished": none}
    return res

# ---------------------------------------------------------------- vectors
def make_vectors(outdir):
    outdir.mkdir(exist_ok=True)
    rounds = []; combos = [
        (2, ["hard","hard"]), (2, ["hard","easy"]), (2, ["medium","easy"]), (3, ["hard","medium","easy"]),
        (4, ["hard","hard","hard","hard"]), (4, ["easy","medium","hard","easy"])]
    for ci, (n, lv) in enumerate(combos):
        for k in range(8):
            seed = (0x9E3779B1 * (100 * (ci + 1) + k * 37 + 1)) & 0xFFFFFFFF
            g = Game(n, lv, seed); st0 = g.state(); r = g.round(k % n)
            rounds.append({"n": n, "levels": lv, "seed": seed, "starter": k % n, "start": st0,
                           "log": r["log"], "winners": r["winners"], "cycles": r["cycles"], "void": r["void"], "end": g.state()})
    matches = []
    for n, lv, seed in ((2, ["hard","hard"], 0x1111AAAA), (2, ["hard","easy"], 0x2222BBBB), (3, ["hard","medium","easy"], 0x3333CCCC), (4, ["hard"]*4, 0x4444DDDD)):
        g = Game(n, lv, seed); r = g.match(first=0)
        matches.append({"n": n, "levels": lv, "seed": seed, "scores": r["scores"], "winner": r["winner"],
                        "rounds": [{"starter": x["starter"], "winners": x["winners"], "cycles": x["cycles"], "void": x["void"],
                                    "log": x["log"]} for x in r["rounds"]], "end": g.state()})
    units = []
    for c in unit_cases():
        units.append({**c, "expect": run_unit(c)})
    prng = []
    for sd in (1, 0, 0xACE1ACE1, 0xDEADBEEF, 12345, 0xFFFFFFFF):
        r = Rng(sd); first = [r.r8() for _ in range(32)]
        g = Game(2, ["hard"]*2, 1); g.rng = Rng(sd); a = make_deck(); g.shuffle(a)
        prng.append({"seed": sd, "state_after_seed": Rng(sd).s, "bytes": first, "shuffle_of_canonical_deck": a,
                     "state_after_shuffle": g.rng.s})
    (outdir / "prng.json").write_text(json.dumps(prng, indent=1))
    (outdir / "rounds.json").write_text(json.dumps(rounds, separators=(",", ":")))
    (outdir / "matches.json").write_text(json.dumps(matches, separators=(",", ":")))
    (outdir / "units.json").write_text(json.dumps(units, indent=1))
    return len(rounds), len(matches), len(units)

def selftest():
    bad = 0
    # determinism
    a = Game(4, ["hard"]*4, 5).round(0); b = Game(4, ["hard"]*4, 5).round(0)
    assert a == b, "round not deterministic"
    # conservation: 54 cards always accounted for
    for seed in range(300):
        g = Game(4, ["easy","medium","hard","easy"], seed + 1); r = g.round(seed % 4)
        cards = list(g.draw) + list(g.disc)
        for p in range(g.n):
            cards += [x for x in g.c[p] if x is not None]
        # a card in hand at the end of a won turn does not exist (turn finished), so all 54 are on table
        if sorted(cards) != sorted(make_deck()):
            bad += 1
    print("card conservation failures:", bad)
    # unit expectations written by hand
    u = {c["name"]: run_unit(c) for c in unit_cases()}
    chk = [("number into hidden slot chains", lambda r: r["result"][1] >= 2),
           ("number into empty slot ends turn", lambda r: r["result"] == [SRC_DRAW, 1, 0]),
           ("duplicate of a natural card is discarded", lambda r: r["result"] == [SRC_DRAW, 0, 0] and r["state"]["disc"] == [1]),
           ("number bumps a wild", lambda r: r["state"]["c"][0][0] == 1 and r["state"]["f"][0][0] == U and r["result"][1] >= 1),
           ("jack ends the turn", lambda r: r["result"] == [SRC_DRAW, 0, 0] and r["state"]["disc"] == [JACK]),
           ("wild goes to the lowest hidden slot", lambda r: r["state"]["f"][0][1] == U and r["state"]["c"][0][1] == KING),
           ("wild chooses by pick", lambda r: r["state"]["f"][0][3] == U and r["state"]["c"][0][3] == KING and r["state"]["f"][0][1] == D and r["state"]["disc"] == [JACK]),
           ("last card wins", lambda r: r["result"] == [SRC_DRAW, 1, 1]),
           ("take the discard", lambda r: r["state"]["f"][0][3] == U and r["state"]["disc"] == [4]),
           ("both piles empty is void", lambda r: r["result"] is None)]
    for name, fn in chk:
        ok = fn(u[name]); print(("ok   " if ok else "FAIL ") + name); bad += (not ok)
    print("SELFTEST", "PASSED" if not bad else "FAILED"); return 0 if not bad else 1

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if cmd == "stats":
        for k, v in stats(int(sys.argv[2]) if len(sys.argv) > 2 else 20000).items(): print(f"{k:36}", v)
        for k, v in match_stats().items(): print(f"match {k:30}", v)
    elif cmd == "vectors":
        print("rounds, matches, units:", make_vectors(Path(__file__).parent / "vectors"))
    else: sys.exit(selftest())
