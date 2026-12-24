"""An independent Python model of the Ten 85 table screen: given a game state it builds the 64 x 32 tile map the
OWSC programs should have drawn (games/ten85/ui/table.owsc and watch.owsc), and composes the 400 x 200 picture from
the tile table and palette.  It shares nothing with the OWSC code except the tile art (art/gen_art.py), so a
matching screen means the OWSC drawing code does what this model says.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "games" / "ten85" / "art"))
import gen_art  # noqa: E402

T, IDS, BIG_TPL, BIG_GLYPH, BIG_BADGE, MINI_TPL, MINI_MID = gen_art.build()
EMPTY, BACK, FACE = 0, 1, 2
NAMES = ["YOU", "BOT 1", "BOT 2", "BOT 3"]
NAME_COL, NAME_ROW, PIP_COL = [13, 1, 18, 35], [10, 1, 1, 1], [17, 7, 24, 41]
MINI_COL = [None, 1, 18, 35]


class Screen:
    def __init__(self):
        self.m = [[0] * 64 for _ in range(32)]

    def big(self, col, row, kind, rank):
        for y in range(5):
            for x in range(4):
                if kind == FACE:
                    t = BIG_GLYPH[rank * 6 + (y - 1) * 2 + (x - 1)] if 1 <= y <= 3 and 1 <= x <= 2 else BIG_TPL["face"][y * 4 + x]
                elif kind == BACK:
                    t = BIG_BADGE[(rank - 1) * 2 + (x - 1)] if (y == 2 and 1 <= x <= 2 and rank != 0) else BIG_TPL["back"][y * 4 + x]
                else:
                    t = BIG_TPL["empty"][y * 4 + x]
                self.m[row + y][col + x] = t

    def mini(self, col, row, kind, rank):
        for y in range(3):
            for x in range(2):
                if kind == FACE:
                    t = MINI_MID[rank * 2 + x] if y == 1 else MINI_TPL["face"][y * 2 + x]
                else:
                    t = MINI_TPL["back" if kind == BACK else "empty"][y * 2 + x]
                self.m[row + y][col + x] = t

    def mat(self, col0, row0, seat, f, c, big):
        for s in range(10):
            kind = [BACK, FACE, EMPTY][f[seat * 10 + s]]
            card = c[seat * 10 + s]
            if big:
                self.big(col0 + (s % 5) * 5, row0 + (s // 5) * 6, kind, card if kind == FACE else s + 1)
            else:
                self.mini(col0 + (s % 5) * 3, row0 + (s // 5) * 4, kind, card if kind == FACE else 0)

    def text(self, col, row, s):
        for i, ch in enumerate(s):
            self.m[row][col + i] = ord(ch) - 32

    def num(self, col, row, n):
        if n >= 10:
            self.m[row][col], self.m[row][col + 1] = n // 10 + 16, n % 10 + 16
        else:
            self.m[row][col], self.m[row][col + 1] = n + 16, 0

    def pips(self, col, row, n):
        for i in range(3):
            self.m[row][col + i] = IDS["T_PIP_ON"] if i < min(n, 3) else IDS["T_PIP_OFF"]

    def ring_at(self, cx, cy):
        """The gold ring round a 4 x 5 card whose top-left tile is (cx, cy)."""
        R = IDS["RING"]
        self.m[cy - 1][cx - 1], self.m[cy - 1][cx + 4], self.m[cy + 5][cx - 1], self.m[cy + 5][cx + 4] = R[0], R[2], R[5], R[7]
        for i in range(4):
            self.m[cy - 1][cx + i], self.m[cy + 5][cx + i] = R[1], R[6]
        for i in range(5):
            self.m[cy + i][cx - 1], self.m[cy + i][cx + 4] = R[3], R[4]

    def ring(self, k):
        r, c = divmod(k, 5)
        self.ring_at(13 + 5 * c, 13 + 6 * r)

    def blank(self, col, row, w, h):
        for y in range(h):
            for x in range(w):
                self.m[row + y][col + x] = 0


def static_map(S):
    """The first picture (games/ten85/art/gen_snapshot.py state S)."""
    s = Screen()
    sc = S["scores"]
    for seat in (1, 2, 3):
        s.text(NAME_COL[seat], 1, NAMES[seat]); s.pips(PIP_COL[seat], 1, sc[seat])
        s.mat(MINI_COL[seat], 2, seat, S["f"], S["c"], False)
    s.text(13, 10, "YOU"); s.pips(17, 10, sc[0]); s.text(28, 10, "YOUR TURN"); s.text(41, 10, "ROUND"); s.num(47, 10, S["round"])
    s.mat(13, 13, 0, S["f"], S["c"], True)
    s.big(1, 13, FACE, S["draw_top"]); s.text(1, 19, "DRAW"); s.num(2, 20, S["draw_n"])
    s.big(7, 13, FACE, S["disc_top"]); s.text(7, 19, "DISC"); s.num(8, 20, S["disc_n"])
    s.big(41, 13, FACE, S["hand"]); s.text(41, 19, "IN HAND"); s.text(41, 22, "A PLACE")
    s.ring(S["hand"] - 1)
    return s.m


def live_map(f, c, scores, rnd, draw, disc, last=None, banner=None, over=False):
    """Watch mode.  f, c: 40 slots (c uses 255 for no card).  last = (first card, source 0/1/2, finished, mover) or None
    right after a deal; banner = text for the middle of the caption row (the match winner); over = 'ROUND OVER'."""
    s = Screen()
    for seat in range(4):
        s.text(NAME_COL[seat], NAME_ROW[seat], NAMES[seat]); s.pips(PIP_COL[seat], NAME_ROW[seat], scores[seat])
        if seat == 0:
            s.mat(13, 13, 0, f, c, True)
        else:
            s.mat(MINI_COL[seat], 2, seat, f, c, False)
    s.text(41, 10, "ROUND"); s.num(47, 10, rnd)
    s.big(1, 13, BACK if draw else EMPTY, 0); s.text(1, 19, "DRAW"); s.num(2, 20, len(draw))
    s.big(7, 13, FACE if disc else EMPTY, disc[-1] if disc else 0); s.text(7, 19, "DISC"); s.num(8, 20, len(disc))
    if last is not None:
        first, src, won, mover = last
        s.text(41, 12, "LAST"); s.big(41, 13, FACE, first)
        s.text(41, 19, ["DRAW", "DISC", "FLIP"][src])
        if won:
            s.text(41, 21, "FINISHED")
        s.m[NAME_ROW[mover]][NAME_COL[mover] - 1] = ord(">") - 32
    if over:
        s.text(28, 10, "ROUND OVER")
    if banner:
        s.blank(28, 10, 12, 1); s.text(28, 10, banner)
    return s.m


def screen_pos(seat, np, view=0):
    """Where a seat sits: 0 the big mat, 1 left, 2 middle, 3 right, counted round the table from the seat shown big (view;
    0 unless two or more people play).  Four players: k places on at k; three: left and right; two: the middle."""
    rel = (seat - view) % np
    if rel == 0:
        return 0
    if np == 2:
        return 2
    if np == 3:
        return 1 if rel == 1 else 3
    return rel


def seat_names(kinds, np):
    """Each seat's name.  kinds[k]: 0-2 a bot's level, 3 or 4 a person (pad 1 or 2).  One person: YOU and BOT n; two or
    more: the people are P1-P4 (by seat), the bots keep BOT n."""
    people = sum(1 for k in range(np) if kinds[k] >= 3)
    if people <= 1:
        return list(NAMES)
    return [f"P{k + 1}" if k < np and kinds[k] >= 3 else NAMES[k] for k in range(4)]


def play_map(f, c, scores, rnd, draw, disc, mover, panel, ring=None, caption=None, hint=False, np=4, end=False, view=0,
             names=None):
    """Play mode (games/ten85/ui/play.owsc).  The draw pile shows its top card (rules: both tops face up).
    panel: ("turn",) = YOUR TURN | ("hand", card, ask) = IN HAND with the card, and A PLACE if ask | ("last", first, src, won)
    ring: ("pile", 0 draw / 1 discard) or ("slot", k) or None.  caption: text in the caption row (ROUND OVER, a winner);
    hint: PRESS A under it; end: A REMATCH  B SETUP on the row under it (match over).  mover: the seat that has the > marker.
    np: players at the table (2 to 4); only those seats are drawn.  view: the seat whose mat is big; names: seat_names()."""
    names = names or NAMES
    s = Screen()
    for seat in range(np):
        p = screen_pos(seat, np, view)
        s.text(NAME_COL[p], NAME_ROW[p], names[seat]); s.pips(PIP_COL[p], NAME_ROW[p], scores[seat])
        if seat == view:
            s.mat(13, 13, seat, f, c, True)
        else:
            s.mat(MINI_COL[p], 2, seat, f, c, False)
    s.text(41, 10, "ROUND"); s.num(47, 10, rnd)
    s.big(1, 13, FACE if draw else EMPTY, draw[-1] if draw else 0); s.text(1, 19, "DRAW"); s.num(2, 20, len(draw))
    s.big(7, 13, FACE if disc else EMPTY, disc[-1] if disc else 0); s.text(7, 19, "DISC"); s.num(8, 20, len(disc))
    if panel[0] == "turn":
        s.text(41, 12, "YOUR TURN")
        s.text(1, 22, "A TAKE"); s.text(1, 23, "START MENU")          # the button hints (Ten 85 1.1)
    elif panel[0] == "hand":
        s.text(41, 12, "IN HAND"); s.big(41, 13, FACE, panel[1])
        if panel[2]:
            s.text(41, 22, "A PLACE")
            s.text(1, 22, "A PLACE"); s.text(1, 23, "START MENU")
    else:
        _, first, src, won = panel
        s.text(41, 12, "LAST"); s.big(41, 13, FACE, first); s.text(41, 19, ["DRAW", "DISC", "FLIP"][src])
        if won:
            s.text(41, 21, "FINISHED")
    p = screen_pos(mover, np, view)
    s.m[NAME_ROW[p]][NAME_COL[p] - 1] = ord(">") - 32
    if ring is not None:
        if ring[0] == "pile":
            s.ring_at(1 if ring[1] == 0 else 7, 13)
        else:
            s.ring(ring[1])
    if caption:
        s.text(28, 10, caption)
    if hint:
        s.text(28, 12, "PRESS A")
    if end:
        s.text(22, 12, "A REMATCH  B SETUP")
    return s.m


def title_map(cont=None, won=None):
    """The title screen: three cards (10, 8, 5), TEN 85, PRESS A and SELECT RULES (the book).  cont: a saved match, so CONTINUE and NEW MATCH with
    the > on CONTINUE (True) or NEW MATCH (False).  won: (won, played) from the save, shown as WON n OF m."""
    s = Screen()
    for col, rank in ((18, 10), (23, 8), (28, 5)):
        s.big(col, 3, FACE, rank)
    s.text(22, 10, "TEN 85")
    if cont is None:
        s.text(21, 13, "PRESS A")
    else:
        s.text(21, 13, "CONTINUE"); s.text(21, 15, "NEW MATCH")
        s.m[13 if cont else 15][19] = ord(">") - 32
    if won:
        s.text(19, 19, "WON " + str(won[0]) + " OF " + str(won[1]))
    s.text(19, 22, "SELECT RULES")
    return s.m


TROPHIES = gen_art.TROPHIES


def summary_map(rnd, names, scores, f, wins, np, banner=None, new_table=False, trophy=None):
    """The page after a round that scored (Ten 85 1.1): ROUND n, then each player's name, points, and FINISHED or how many
    of their ten slots are not face up yet.  banner None: PRESS A (the next round); else the match is over: the banner
    (YOU WIN / name WINS), A REMATCH  B SETUP, and for a win against bots NEW TROPHY: name (trophy = its number) and
    NEW TABLE IN SETUP when a table color opened."""
    s = Screen()
    s.text(21, 2, "ROUND"); s.num(27, 2, rnd)
    for k in range(np):
        row = 6 + 2 * k
        s.text(12, row, names[k]); s.pips(20, row, scores[k])
        if (wins >> k) & 1:
            s.text(25, row, "FINISHED")
        else:
            n = sum(1 for x in f[k * 10:k * 10 + 10] if x != 1)
            s.num(25, row, n); s.text(27 if n >= 10 else 26, row, " TO GO")
    if banner is None:
        s.text(21, 18, "PRESS A")
    else:
        s.text(20, 15, banner)
        s.text(16, 18, "A REMATCH  B SETUP")
        if trophy is not None:
            s.text(10, 21, "NEW TROPHY: " + TROPHIES[trophy])
        if new_table:
            s.text(16, 23, "NEW TABLE IN SETUP")
    return s.m


LEVEL_WORDS = ["EASY", "MEDIUM", "HARD", "PAD 1", "PAD 2"]


def setup_map(np, lv, sel):
    """The setup screen.  lv[k] is what plays seat k (0 easy, 1 medium, 2 hard, 3 a person on pad 1, 4 on pad 2; seat 0 is
    always a person on pad 1); sel the row the > is on (0 players, 1-3 the other seats)."""
    s = Screen()
    names = seat_names([3] + list(lv[1:]), np)
    s.text(22, 3, "TEN 85"); s.text(21, 18, "A START"); s.text(18, 20, "ARROWS CHANGE")
    for r in range(np):
        row = 8 + 2 * r
        if r == sel:
            s.m[row][15] = ord(">") - 32
        if r == 0:
            s.text(17, row, "PLAYERS"); s.num(32, row, np)
        else:
            s.text(17, row, names[r]); s.text(32, row, LEVEL_WORDS[lv[r]])
    return s.m


def frame_pixels(m):
    """The 400 x 200 picture as palette indices, from a tile map."""
    return [[T.t[m[y // 8][x // 8]][(y % 8) * 8 + (x % 8)] for x in range(400)] for y in range(200)]
