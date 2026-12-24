#!/usr/bin/env python3
"""Check Ten 85 play mode (games/ten85/ui/play.owsc): you against three bots, played with the pad.

A whole match is played on the emulator with button presses.  The human's choices (where to take a card from, which slot
to flip, where each Queen or King goes, plus a few detours of the ring) are made by this file with a seeded random
generator, so every run is the same.  The host engine plays the same match first (the same bots, the same choices) and
records what the screen must show whenever the program waits for a button.  At every wait the test checks
  1. the game state in RAM (slots, cards, both piles, scores, the random generator) equals the host engine's
  2. the ring (which pile or slot it is on) equals the test's own model of the cursor rules, after every single press
  3. the 64 x 32 tile map equals the independent screen model (tools/ten85_screen_model.py), and at a few waits the whole
     400 x 200 picture equals the picture composed from it
and at the end that the winner banner is shown.  A second test builds the title screen: the seed comes from the time
spent before pressing A, so two different waits must give two different, valid deals.
Run: python3 tests/test_ten85_play.py            (about 1 minute on the fast C core)
     python3 tests/test_ten85_play.py all        (more matches)
     python3 tests/test_ten85_play.py --python   (on the reference emulator, about 20 minutes)
"""
import json
import random
import sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "emu")); sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "games" / "ten85"))
import build_ten85, ten85_screen_model as model  # noqa: E402
import ten85_host as host  # noqa: E402
import emu_core  # noqa: E402
from oq85_emu import rgb222_to_rgb888  # noqa: E402
import gen_art  # noqa: E402

fails = 0
FRAME = 133200
UP, DOWN, LEFT, RIGHT, A, B = 1, 2, 4, 8, 16, 32
LEVELS = ["hard", "easy", "medium", "hard"]          # seat 0 is the human; the engine never asks it
BOT_LEVELS = LEVELS[1:]


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (("  " + detail) if detail and not ok else ""))
    if not ok:
        fails += 1


# ---- the cursor rules, written again here (not read from play.owsc) --------------------------------------------------
def move_source(cur, key, sn, hid):
    """Ring while choosing where to take a card from.  cur = (kind, slot): 0 draw pile, 1 discard pile, 2 slot of your mat."""
    kind, slot = cur
    if key == RIGHT:
        if kind == 0:
            if sn:
                return (1, slot)
            if hid:
                return (2, hid[0])
        elif kind == 1:
            if hid:
                return (2, hid[0])
        else:
            nxt = [k for k in hid if k > slot]
            if nxt:
                return (2, nxt[0])
    elif key == LEFT:
        if kind == 2:
            prv = [k for k in hid if k < slot]
            if prv:
                return (2, prv[-1])
            return (1, slot) if sn else (0, slot)
        if kind == 1:
            return (0, slot)
    elif key == UP:
        if kind == 2 and slot >= 5 and (slot - 5) in hid:
            return (2, slot - 5)
    elif key == DOWN:
        if kind == 2 and slot < 5 and (slot + 5) in hid:
            return (2, slot + 5)
    return cur


def move_wild(cur, key, legal):
    kind, slot = cur
    if key == RIGHT:
        nxt = [k for k in legal if k > slot]
        return (2, nxt[0]) if nxt else cur
    if key == LEFT:
        prv = [k for k in legal if k < slot]
        return (2, prv[-1]) if prv else cur
    if key == UP and slot >= 5 and (slot - 5) in legal:
        return (2, slot - 5)
    if key == DOWN and slot < 5 and (slot + 5) in legal:
        return (2, slot + 5)
    return cur


def path_to(start, target, step):
    """Shortest list of keys that moves the ring from start to target (breadth first over the rules above)."""
    seen = {start: []}
    q = deque([start])
    while q:
        c = q.popleft()
        if c == target:
            return seen[c]
        for key in (RIGHT, LEFT, DOWN, UP):
            n = step(c, key)
            if n not in seen:
                seen[n] = seen[c] + [key]
                q.append(n)
    raise RuntimeError(f"no way from {start} to {target}")


def same_cursor(a, b):
    """The slot only matters while the ring is on the mat."""
    return a[0] == b[0] and (a[0] != 2 or a[1] == b[1])


# ---- the host side: the whole match, with the human's choices, and what the screen must show at each wait --------------
def snap(g, rnd, scores):
    f = [x for row in g.f for x in row]
    c = [255 if x is None else x for row in g.c for x in row]
    return dict(f=f, c=c, scores=list(scores), rnd=rnd, draw=list(g.draw), disc=list(g.disc), rng=g.rng.s)


KIND = {"easy": 0, "medium": 1, "hard": 2, "pad1": 3, "pad2": 4}


def host_script(seed, rs, np=4, seats=None):
    """Plays the match on the host engine; returns the list of waits ("events") with their expected state and the keys to press.
    seats: what plays seats 1 to np-1 ("easy", "medium", "hard", or a person on "pad1" / "pad2"); seat 0 is a person on pad 1.
    With two or more people the table turns to whoever moves (the event's "view")."""
    seats = seats or BOT_LEVELS[:np - 1]
    kinds = [3] + [KIND[x] for x in seats]
    people = sum(1 for k in kinds if k >= 3)
    names = model.seat_names(kinds + [0] * (4 - np), np)
    g = host.Game(np, ["hard"] + [x if KIND[x] < 3 else "hard" for x in seats], seed)
    r = random.Random(rs)
    ev = []
    scores, starter, rnd = [0] * np, 0, 1
    last = [None]
    view = [0]

    def human_turn(p):
        if not g.draw:
            if not g.disc:
                return None
            g.draw, g.disc = g.disc, []
            g.shuffle(g.draw)
        view[0] = p
        pad = 2 if kinds[p] == 4 else 1
        hid = [k for k in range(10) if g.f[p][k] == host.D]
        legal = [0] + ([1] if g.disc else []) + ([2] if hid else [])
        choice = r.choice(legal)
        flipk = r.choice(hid) if choice == 2 else None
        # the ring: a few detours first, then the shortest way to the target
        cur, keys = (0, 0), []
        for _ in range(r.choice([0, 0, 1, 2, 3])):
            key = r.choice([RIGHT, LEFT, UP, DOWN])
            keys.append(key)
            cur = move_source(cur, key, len(g.disc), hid)
        target = (0, 0) if choice == 0 else (1, 0) if choice == 1 else (2, flipk)
        keys += path_to(cur, target, lambda c, k: move_source(c, k, len(g.disc), hid))
        ev.append(dict(kind="source", st=snap(g, rnd, scores), last=last[0], keys=keys, hid=hid, sn=len(g.disc), view=p, pad=pad))
        first = g.draw[-1] if choice == 0 else g.disc[-1] if choice == 1 else g.c[p][flipk]

        def pick(slots):
            if len(slots) == 1:
                return slots[0]
            k = r.choice(slots)
            cur = (2, slots[0])
            ks = []
            for _ in range(r.choice([0, 1, 2])):
                key = r.choice([RIGHT, LEFT, UP, DOWN])
                ks.append(key)
                cur = move_wild(cur, key, slots)
            ks += path_to(cur, (2, k), lambda c, key: move_wild(c, key, slots))
            ev.append(dict(kind="wild", st=snap(g, rnd, scores), hand=g.hand, last=last[0], keys=ks, legal=list(slots), view=p,
                           pad=pad))
            return k
        _, _, won = g.turn(p, choice, pick, flipk)
        last[0] = (first, choice, won, p)
        return won

    def bot_turn(p):
        if not g.draw:
            if not g.disc:
                return None
            g.draw, g.disc = g.disc, []
            g.shuffle(g.draw)
        src = g.bot_source(p)
        first = g.draw[-1] if src == host.SRC_DRAW else g.disc[-1] if src == host.SRC_DISC else g.c[p][g.f[p].index(host.D)]
        _, _, won = g.turn(p, src)
        last[0] = (first, src, won, p)
        return won

    while rnd < 60:
        won_any, void, cyc, finished, wins = False, False, 0, False, 0
        while not finished:
            for u in range(np):
                p = (starter + u) % np
                won = human_turn(p) if kinds[p] >= 3 else bot_turn(p)
                if won is None:
                    void, finished = not won_any, True
                    break
                if won:
                    won_any, wins = True, wins | (1 << p)
            else:
                if won_any:
                    finished = True
                else:
                    cyc += 1
                    if cyc == 255:
                        void, finished = True, True
            if finished:
                break
        if not void:
            scores = [s + ((wins >> k) & 1) for k, s in enumerate(scores)]
            top = max(scores)
            if not (top >= 3 and scores.count(top) == 1):
                ev.append(dict(kind="roundover", st=snap(g, rnd, scores), last=last[0], keys=[], view=view[0], wins=wins,
                               np=np))
            else:                                # the match is over: the round's summary page with the winner on it
                w = scores.index(top)
                you = w == 0 and people == 1     # a win against bots: the first one of this run opens a table color and
                banner = "YOU WIN" if you else names[w] + " WINS"     # gets the FIRST WIN trophy
                end = dict(kind="end", st=snap(g, rnd, scores), last=last[0], banner=banner, view=view[0], names=names,
                           kinds=kinds, wins=wins, np=np, trophy=0 if you else None, new_table=you)
                ev.append(end)
                g.deal()                         # A (a rematch) deals a fresh match with the same random generator running on
                end["after"] = snap(g, 1, [0] * np)
                for x in ev:
                    x["names"] = names
                return ev
            starter = (starter + 1) % np
        g.deal()
        rnd += 1
    raise RuntimeError("match did not end")


# ---- the emulator side -------------------------------------------------------------------------------------------------
class Play:
    def __init__(self, seed, timed=False, np=4, setup=None, seats=None):
        seats = seats or BOT_LEVELS[:np - 1]
        name = f"play_{seed}_{np}" + ("_timed" if timed else "") + ("_setup" if setup else "") + "_" + "".join(x[0] + x[-1] for x in seats)
        self.np = np
        img, mp = build_ten85.build("play", ROOT / "build", name=name, seed=seed, levels=seats, timed=timed, pace=0,
                                    players=np, setup=setup)
        self.sym = json.loads(mp.read_text())
        self.V = self.sym["vars"]
        self.e = emu_core.new()
        self.e.load_rom(img.read_bytes(), base_addr=0xA000)
        self.e.pad_in = 0                        # the chip's default is "everything pressed"

    def var(self, n):
        return self.e.mem[self.V[n]]

    def arr(self, n, k):
        a = self.sym["arrays"][n]["addr"]
        return [self.e.mem[a + i] for i in range(k)]

    def run_to_wait(self, limit=3000):
        for _ in range(limit):
            self.e.run_cycles(20000)
            if self.var("in_wait") == 1 or self.e.halted_wai:
                return True
        return False

    def press(self, key, hold=2, rel=2, pad=1):
        if pad == 2:
            self.e.pad_in3 = key
        else:
            self.e.pad_in = key
        self.e.run_cycles(FRAME * hold)
        self.e.pad_in = self.e.pad_in3 = 0
        self.e.run_cycles(FRAME * rel)

    def state(self):
        dn, sn = self.var("dn"), self.var("sn")
        n = self.np
        return dict(f=self.arr("fs", 10 * n), c=self.arr("cs", 10 * n), draw=self.arr("dr", dn), disc=self.arr("ds", sn),
                    scores=self.arr("scores", n), rnd=self.var("round_no"),
                    rng=sum(self.var(f"s{i}") << (8 * i) for i in range(4)))

    def tile_map(self):
        return [[self.e.mem[0x7000 + r * 64 + c] for c in range(64)] for r in range(32)]

    def frame_ok(self, m):
        self.e.run_cycles(FRAME * 2)
        w, h, frame = self.e.render_frame()
        pal = [rgb222_to_rgb888(v) for v in gen_art.PAL]
        px = model.frame_pixels(m)
        return sum(1 for y in range(200) for x in range(400) if pal[px[y][x]] != frame[y * w + x])


def expected_map(x, cur, np=4, names=None):
    st, k = x["st"], x["kind"]
    ring = None if cur is None else (("pile", cur[0]) if cur[0] < 2 else ("slot", cur[1]))
    common = (st["f"], st["c"], st["scores"], st["rnd"], st["draw"], st["disc"])
    v = x.get("view", 0)
    kw = dict(np=np, view=v, names=names)
    if k == "source":
        return model.play_map(*common, v, ("turn",), ring, **kw)
    if k == "wild":
        return model.play_map(*common, v, ("hand", x["hand"], True), ring, **kw)
    sm = (st["rnd"], names or model.NAMES, st["scores"], st["f"], x["wins"], np)
    if k == "roundover":
        return model.summary_map(*sm)
    return model.summary_map(*sm, banner=x["banner"], new_table=x["new_table"], trophy=x["trophy"])


def diff_cells(a, b):
    return [(r, c) for r in range(32) for c in range(64) if a[r][c] != b[r][c]]


def match_case(seed, rs, np=4, after=A, seats=None):
    """A whole match with np players.  `after` is the button pressed on the end screen: A (rematch) or B (back to setup).
    seats: what plays seats 1 to np-1 (bots by level, or people on "pad1" / "pad2")."""
    seats = seats or BOT_LEVELS[:np - 1]
    label = f"match seed {seed}, choices {rs}, {np} players ({', '.join(seats)}), then {'A' if after == A else 'B'}"
    ev = host_script(seed, rs, np, seats)
    names = ev[0]["names"]
    n_src = sum(1 for x in ev if x["kind"] == "source")
    n_wild = sum(1 for x in ev if x["kind"] == "wild")
    n_keys = sum(len(x.get("keys", [])) + 1 for x in ev if x["kind"] != "end")
    print(f"  {label}: {len(ev)} waits ({n_src} source choices, {n_wild} wild placements, {n_keys} presses)")
    full = {min(i for i, x in enumerate(ev) if x["kind"] == k) for k in ("source", "wild", "roundover") if any(x["kind"] == k for x in ev)}
    pl = Play(seed, np=np, seats=seats)
    bad_state, bad_map, bad_ring, bad_kind, bad_frame = [], [], [], [], []
    for i, x in enumerate(ev):
        if x["kind"] == "end":
            check(f"{label}: the program waits for A or B after the winner banner", pl.run_to_wait(400) and pl.var("wait_kind") == 5)
            got = pl.state()
            bad = [k for k in ("f", "c", "draw", "disc", "scores", "rnd", "rng") if got[k] != x["st"][k]]
            if bad:
                bad_state.append((i, "end", bad))
            d = diff_cells(pl.tile_map(), expected_map(x, None, np, names))
            if d:
                bad_map.append((i, "end", len(d), d[:3]))
            nb = pl.frame_ok(expected_map(x, None, np, names))
            if nb:
                bad_frame.append((i, nb))
            pl.press(after)
            if after == B:
                check(f"{label}: B opens the setup screen", pl.run_to_wait(400) and pl.var("wait_kind") == 6)
                d = diff_cells(pl.tile_map(), model.setup_map(np, [0] + [KIND[z] for z in seats] + [0, 1, 2][np - 1:], 0))
                check(f"{label}: the setup screen is the model's picture", not d, f"{len(d)} cells differ")
                pl.press(A)
            ok = pl.run_to_wait(600) and pl.var("wait_kind") == 1
            check(f"{label}: the new match asks for your first choice", ok)
            got = pl.state()
            want = x["after"]
            bad = [k for k in ("f", "c", "draw", "disc", "scores", "rnd", "rng") if got[k] != want[k]]
            check(f"{label}: the new match is the host engine's next deal, everybody on 0, round 1", not bad, str(bad))
            src = dict(kind="source", st=want)
            d = diff_cells(pl.tile_map(), expected_map(src, (0, 0), np, names))
            check(f"{label}: the new match's table is the model's picture", not d, f"{len(d)} cells differ")
            continue
        if not pl.run_to_wait():
            check(f"{label}: wait {i} ({x['kind']}) reached", False, "the program never asked for a button")
            return
        want_kind = {"source": 1, "wild": 2, "roundover": 3}[x["kind"]]
        if pl.var("wait_kind") != want_kind:
            bad_kind.append((i, x["kind"], pl.var("wait_kind")))
            break
        got = pl.state()
        bad = [k for k in ("f", "c", "draw", "disc", "scores", "rnd", "rng") if got[k] != x["st"][k]]
        if bad:
            bad_state.append((i, x["kind"], bad))
            break
        cur = (0, 0) if x["kind"] == "source" else (2, x["legal"][0]) if x["kind"] == "wild" else None
        for j, key in enumerate(x["keys"] + [None]):
            seen = (pl.var("cur_kind"), pl.var("cur_slot"))
            if cur is not None and not same_cursor(seen, cur):
                bad_ring.append((i, j, seen, cur))
            d = diff_cells(pl.tile_map(), expected_map(x, cur, np, names))
            if d:
                bad_map.append((i, j, len(d), d[:3]))
            if j == 0 and i in full:
                nb = pl.frame_ok(expected_map(x, cur, np, names))
                if nb:
                    bad_frame.append((i, nb))
            if key is None:
                break
            cur = move_source(cur, key, x["sn"], x["hid"]) if x["kind"] == "source" else move_wild(cur, key, x["legal"])
            pl.press(key, pad=x.get("pad", 1))
            if not pl.run_to_wait(200):
                check(f"{label}: wait {i} still waiting after a move", False)
                return
        if x.get("pad", 1) == 2:                 # the other pad does nothing while a pad-2 person chooses
            pl.press(A, pad=1)
            if not pl.run_to_wait(200) or pl.var("wait_kind") != want_kind or (pl.var("cur_kind"), pl.var("cur_slot")) != seen:
                bad_ring.append((i, "pad 1 pressed A on pad 2's turn", pl.var("wait_kind")))
        pl.press(A, pad=x.get("pad", 1))         # take the card / place the wild / go on after ROUND OVER
    check(f"{label}: every wait is the kind the host engine expects", not bad_kind, str(bad_kind[:2]))
    check(f"{label}: game state equals the host engine at every wait", not bad_state, str(bad_state[:2]))
    check(f"{label}: the ring is where the cursor rules say, after every press", not bad_ring, str(bad_ring[:3]))
    check(f"{label}: tile map equals the model's picture at every wait and press", not bad_map, str(bad_map[:3]))
    check(f"{label}: frame equals the composed picture at the checked waits", not bad_frame, str(bad_frame[:3]))
    return ev


def title_case():
    """The title screen and the timed seed: two different waits, two different valid deals; then the setup screen."""
    deals = []
    for wait_frames in (5, 11):
        pl = Play(279, timed=True)
        check(f"title: the program waits for A ({wait_frames} frames)", pl.run_to_wait(200) and pl.var("wait_kind") == 4)
        if wait_frames == 5:
            d = diff_cells(pl.tile_map(), model.title_map())
            check("title: the screen shows the three cards, TEN 85 and PRESS A and nothing else", not d, f"{len(d)} cells differ")
        pl.e.run_cycles(FRAME * wait_frames)
        pl.press(A)
        check("title: pressing A opens the setup screen", pl.run_to_wait(400) and pl.var("wait_kind") == 6)
        if wait_frames == 5:
            d = diff_cells(pl.tile_map(), model.setup_map(4, [0, 0, 1, 2], 0))
            check("setup: the first picture is the model's (4 players, easy / medium / hard)", not d, f"{len(d)} cells differ")
        pl.press(A)
        ok = pl.run_to_wait(400) and pl.var("wait_kind") == 1
        check("title: pressing A on the setup screen starts the game (your first choice is asked)", ok)
        st = pl.state()
        cards = sorted(st["draw"] + st["c"][:40] + st["disc"])
        deck = sorted(host.make_deck())
        check("title: the deal is a whole deck", cards == deck, f"{len(cards)} cards")
        deals.append(st["c"])
    check("title: waiting a different time gives a different deal", deals[0] != deals[1])


def setup_case():
    """The setup screen: every key, with its own small model of the rules (players 2-4, a level per bot, clamped, rows of absent bots gone)."""
    pl = Play(279, np=4, setup=True)
    check("setup: the program starts on the setup screen", pl.run_to_wait(200) and pl.var("wait_kind") == 6)
    np_, lv, sel = 4, [0, 0, 1, 2], 0
    keys = [DOWN, RIGHT, RIGHT, RIGHT, DOWN, DOWN, DOWN, UP, LEFT, UP, UP, UP, LEFT, LEFT, LEFT, DOWN, DOWN, UP,
            RIGHT, RIGHT, RIGHT, LEFT, DOWN, RIGHT]
    bad = []
    for n, key in enumerate(keys):
        if key == UP:
            sel = max(sel - 1, 0)
        elif key == DOWN:
            sel = min(sel + 1, np_ - 1)
        elif key == LEFT:
            if sel == 0:
                np_ = max(np_ - 1, 2)
            else:
                lv[sel] = max(lv[sel] - 1, 0)
        else:
            if sel == 0:
                np_ = min(np_ + 1, 4)
            else:
                lv[sel] = min(lv[sel] + 1, 4)
        sel = min(sel, np_ - 1)
        pl.press(key)
        if not pl.run_to_wait(200) or pl.var("wait_kind") != 6:
            check(f"setup: still on the setup screen after key {n}", False)
            return
        d = diff_cells(pl.tile_map(), model.setup_map(np_, lv, sel))
        if d:
            bad.append((n, key, len(d), d[:3]))
    check("setup: the screen equals the model's picture after every key", not bad, str(bad[:3]))
    check("setup: the program's own state (players, levels) is what the keys should give",
          pl.var("np") == np_ and pl.arr("lvl", 4)[1:] == lv[1:], f"{pl.var('np')} {pl.arr('lvl', 4)} want {np_} {lv}")
    pl.press(A)
    check("setup: A starts the game", pl.run_to_wait(400) and pl.var("wait_kind") == 1)
    thr = pl.arr("thr", 4)
    want = [0] + [(255, 38, 0, 0, 0)[lv[k]] for k in range(1, np_)]
    check("setup: the bots' error chances follow the chosen levels (a person's seat 0)", thr[:np_] == want, f"{thr[:np_]} want {want}")
    check("setup: the seats a person plays are counted (seat 0 and every pad seat)",
          pl.var("people") == 1 + sum(1 for k in range(1, np_) if lv[k] >= 3), str(pl.var("people")))
    check("setup: the engine plays with the chosen number of players", pl.var("np") == np_ and pl.var("scr_np") == np_)
    pl.np = np_
    st = pl.state()
    cards = sorted(st["draw"] + st["c"] + st["disc"])
    check("setup: the deal is whole (every card of the deck is dealt or on the draw pile)", cards == sorted(host.make_deck()), f"{len(cards)} cards")
    x = dict(kind="source", st=dict(st, scores=[0] * np_))
    d = diff_cells(pl.tile_map(), expected_map(x, (0, 0), np_, names=model.seat_names([3] + lv[1:], np_)))
    check(f"setup: the table for {np_} players is the model's picture", not d, f"{len(d)} cells differ")


def main():
    allmode = emu_core.argv()[:1] == ["all"]
    title_case()
    setup_case()
    match_case(279, 1)                    # four players, then A (a rematch)
    match_case(5, 4, np=2, after=B)       # two players, then B (back to setup, then A)
    match_case(11, 6, np=3)               # three players
    match_case(17, 5, np=2, seats=["pad2"])                    # person against person on two pads (decision 60)
    match_case(23, 7, np=3, seats=["pad1", "hard"], after=B)   # two people sharing pad 1 and a bot, then B (setup)
    if allmode:
        match_case(1234, 2)
        match_case(7, 3)
        match_case(21, 8, np=2)
        match_case(33, 9, np=3, after=B)
    print("\nALL PASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
