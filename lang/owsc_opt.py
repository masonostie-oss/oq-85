"""OWSC's peephole pass (owsc --opt): makes the OWFC text the compiler wrote smaller without changing what it does.

The compiler writes simple, regular code: every expression goes through r4 (and r5), operands are saved with
push/pop, every address is loaded fresh, every `if` is a branch over a jump.  This pass removes the waste that
leaves, within the rules of the chip (OQ-CORE8):

1. a load whose value the register already holds: `ldi rN, #v` again, or `ldz rN, $a` right after `stz rN, $a`;
2. `push rA ... pop rB` around code that leaves rB alone becomes `mov rB, rA` at the push (no stack traffic);
3. `b<cond> skip / jra far / skip:` becomes the long-branch pseudo-instruction `j<not cond> far` (2 bytes when in
   reach, else 8), and a `jra` to the very next line goes;

A change is made only when the flags it would change (Z and N; the removed instructions never set C or V) are set
again before anything reads them, on every path the pass can follow; otherwise the line stays.  Lines it does not
understand (inline asm with other instructions, data, directives) are left alone and end what it knows.
"""

from __future__ import annotations

import re

LABEL_RE = re.compile(r"^\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*:\s*(;.*)?$")
INV = {"beq": "jne", "bne": "jeq", "bcs": "jcc", "bcc": "jcs", "bmi": "jpl", "bpl": "jmi"}
ZN_READ = {"beq", "bne", "bmi", "bpl", "jeq", "jne", "jmi", "jpl"}
OTHER_BRANCH = {"bcs", "bcc", "bvs", "jcs", "jcc", "jvs", "bra"}
PAIRS = {"p0": ("r0", "r1"), "p1": ("r2", "r3"), "p2": ("r4", "r5")}
ALU2 = {"add", "adc", "sub", "sbc", "and", "or", "xor"}
ALUI = {"addi", "subi", "andi", "ori"}
SHIFT = {"shl", "shr", "rol", "ror"}


def parse(line: str):
    """(kind, mnem, ops): kind 'label', 'ins', 'blank' or 'other'."""
    s = line.split(";", 1)[0].strip() if '"' not in line and "'" not in line else None
    if s is None:
        return ("other", "", [])
    if not s:
        return ("blank", "", [])
    if LABEL_RE.match(line):
        return ("label", LABEL_RE.match(line).group(1), [])
    if s.startswith("."):
        return ("other", s.split()[0], [])
    parts = s.split(None, 1)
    ops = [o.strip() for o in parts[1].split(",")] if len(parts) > 1 else []
    return ("ins", parts[0].lower(), ops)


def regs_in(op: str) -> set[str]:
    out = set()
    for t in re.findall(r"\b([rp][0-7])\b", op):
        if t in PAIRS:
            out |= set(PAIRS[t])
        elif t[0] == "r":
            out.add(t)
    return out


def effects(m: str, ops: list[str]):
    """(reads, writes, sets Z/N) for a plain instruction, or None if it is not one this pass knows."""
    try:
        if m == "nop":
            return set(), set(), False
        if m == "ldi":
            return set(), {ops[0]}, True
        if m == "mov":
            return {ops[1]}, {ops[0]}, True
        if m == "ldz":
            return set(), {ops[0]}, True
        if m == "stz":
            return {ops[0]}, set(), False
        if m == "ld":
            return regs_in(ops[1]), {ops[0]}, True
        if m == "st":
            return {ops[0]} | regs_in(ops[1]), set(), False
        if m == "ldi_p":
            p = regs_in(ops[1])
            return p, {ops[0]} | p, True
        if m == "sti_p":
            p = regs_in(ops[1])
            return {ops[0]} | p, p, False
        if m in ALU2:
            return {ops[0], ops[1]}, {ops[0]}, True
        if m in ALUI or m in SHIFT:
            return {ops[0]}, {ops[0]}, True
        if m == "cmp":
            return {ops[0], ops[1]}, set(), True
        if m == "cmpi":
            return {ops[0]}, set(), True
        if m == "push":
            return {ops[0], "r7"}, {"r7"}, False
        if m == "pop":
            return {"r7"}, {ops[0], "r7"}, True
    except IndexError:
        return None
    return None


class Peephole:
    def __init__(self, lines: list[str]):
        self.lines = lines

    # ---- liveness: is `res` (a register name, or "ZN" for the Z and N flags) read on some path from line i on
    # before it is written again?  Unknown lines, calls (registers) and returns count as reads.
    def live(self, i: int, res: str = "ZN", depth: int = 0, seen=None) -> bool:
        seen = set() if seen is None else seen
        if depth > 6 or i in seen:
            return depth > 6
        seen.add(i)
        P = self.parsed
        while i < len(P):
            k, m, ops = P[i]
            if k == "blank" or k == "label":
                i += 1
                continue
            if k != "ins":
                return True
            if m in ZN_READ or m in OTHER_BRANCH:
                if res == "ZN" and m in ZN_READ:
                    return True
                t = self.label_at.get(ops[0]) if ops else None
                if t is None or self.live(t, res, depth + 1, seen):
                    return True
                if m == "bra":
                    return False
                i += 1
                continue
            if m == "jra":
                t = self.label_at.get(ops[0]) if ops else None
                return t is None or self.live(t, res, depth + 1, seen)
            if m == "call":
                return res != "ZN"
            e = effects(m, ops)
            if e is None:
                return True
            if res == "ZN":
                if e[2]:
                    return False
            else:
                if res in e[0]:
                    return True
                if res in e[1]:
                    return False
            i += 1
        return True

    def zn_live(self, i: int) -> bool:
        return self.live(i, "ZN")

    def index(self):
        self.parsed = [parse(ln) for ln in self.lines]
        self.label_at = {m: i for i, (k, m, _) in enumerate(self.parsed) if k == "label"}

    # ---- 1. loads of what a register already holds
    def known_values(self) -> bool:
        self.index()
        known: dict[str, tuple] = {}
        drop = set()
        for i, (k, m, ops) in enumerate(self.parsed):
            if k == "blank":
                continue
            if k != "ins":
                known.clear()
                continue
            e = effects(m, ops)
            if e is None:
                known.clear()
                continue
            reads, writes, _ = e
            val = None
            if m == "ldi":
                val = ("imm", ops[1].replace(" ", ""))
            elif m == "ldz":
                val = ("zp", ops[1].replace(" ", ""))
            if val is not None and known.get(ops[0]) == val and not self.zn_live(i + 1):
                drop.add(i)
                continue
            if m == "stz":
                a = ("zp", ops[1].replace(" ", ""))
                for r in [r for r, v in known.items() if v == a]:
                    del known[r]
                if ops[0] in known and known[ops[0]][0] == "zp":
                    pass
                known[ops[0]] = a if ops[0] not in known or known[ops[0]][0] != "imm" else known[ops[0]]
                continue
            if m in ("st", "sti_p"):
                for r in [r for r, v in known.items() if v[0] == "zp"]:
                    del known[r]
            if m == "mov" and ops[1] in known:
                for w in writes:
                    known.pop(w, None)
                known[ops[0]] = known[ops[1]]
                continue
            for w in writes:
                known.pop(w, None)
            if val is not None:
                known[ops[0]] = val
        if drop:
            self.lines = [ln for i, ln in enumerate(self.lines) if i not in drop]
        return bool(drop)

    # ---- 2. push/pop pairs into a move
    def push_pop(self) -> bool:
        self.index()
        P = self.parsed
        for i, (k, m, ops) in enumerate(P):
            if k != "ins" or m != "push":
                continue
            ra = ops[0]
            j = i + 1
            ok = False
            touched: set[str] = set()
            written: set[str] = set()
            while j < len(P) and j < i + 12:
                kj, mj, oj = P[j]
                if kj == "blank":
                    j += 1
                    continue
                if kj != "ins":
                    break
                if mj == "pop":
                    ok = True
                    break
                e = effects(mj, oj)
                if e is None:
                    break
                touched |= e[0] | e[1]
                written |= e[1]
                j += 1
            if not ok or "r7" in touched:
                continue
            rb = P[j][2][0]
            if rb in touched or self.zn_live(j + 1):
                continue
            if rb == ra:
                if ra in written:
                    continue
                new = None
            else:
                new = f"    mov {rb}, {ra}"
            out = self.lines[:i] + ([new] if new else []) + self.lines[i + 1:j] + self.lines[j + 1:]
            self.lines = out
            return True
        return False

    def window(self, i: int, stop: str, limit: int = 40):
        """From line i+1, plain instructions up to the first `stop` mnemonic: (index of it, reads, writes) or None.
        Labels, branches, calls, stack use and anything unknown end the window (None)."""
        P = self.parsed
        reads: set[str] = set()
        writes: set[str] = set()
        zp: set[str] = set()
        stores = False
        j = i + 1
        while j < len(P) and j < i + limit:
            k, m, ops = P[j]
            if k == "blank":
                j += 1
                continue
            if k != "ins":
                return None
            if m == stop:
                return j, reads, writes, zp, stores
            e = effects(m, ops)
            if e is None or "r7" in e[0] | e[1]:
                return None
            if m in ("ldz", "stz"):
                zp.add(ops[1].replace(" ", ""))
            if m in ("st", "sti_p"):
                stores = True
            reads |= e[0]
            writes |= e[1]
            j += 1
        return None

    # ---- 4. an argument pushed, then popped into its parameter: store it straight away
    #   push r4 / X / pop r4 / stz r4, $p   ->   stz r4, $p / X     (X leaves $p alone, r4 and Z/N dead after)
    def sink_stores(self) -> bool:
        self.index()
        P = self.parsed
        for i, (k, m, ops) in enumerate(P):
            if k != "ins" or m != "push":
                continue
            w = self.window(i, "pop")
            if w is None:
                continue
            j, reads, writes, zp, stores = w
            ra, rb = ops[0], P[j][2][0]
            n = j + 1
            while n < len(P) and P[n][0] == "blank":
                n += 1
            if n >= len(P) or P[n][0] != "ins" or P[n][1] != "stz" or P[n][2][0] != rb:
                continue
            addr = P[n][2][1].replace(" ", "")
            if addr in zp or stores or self.live(n + 1, rb) or self.zn_live(n + 1):
                continue
            if rb != ra and rb in reads | writes:
                continue
            new = f"    stz {ra}, {P[n][2][1]}"
            self.lines = self.lines[:i] + [new] + self.lines[i + 1:j] + self.lines[j + 1:n] + self.lines[n + 1:]
            return True
        return False

    # ---- 5. a commutative operation on a saved left side: keep it in a free register instead of the stack
    #   push r4 / X / mov r5, r4 / pop r4 / OP r4, r5          ->  mov r3, r4 / X / OP r4, r3
    #   push r4 / push r5 / X / mov r3, r4 / mov r2, r5 / pop r5 / pop r4 / add r4, r3 / adc r5, r2
    #                                                          ->  mov r3, r4 / mov r2, r5 / X / add r4, r3 / adc r5, r2
    def commute(self) -> bool:
        self.index()
        P = self.parsed
        L = self.lines

        def ins(j):
            while j < len(P) and P[j][0] == "blank":
                j += 1
            return j, (P[j] if j < len(P) else ("", "", []))

        for i, (k, m, ops) in enumerate(P):
            if k != "ins" or m != "push" or ops[0] != "r4":
                continue
            j1, n1 = ins(i + 1)
            if n1[1] == "push" and n1[2][0] == "r5":                       # 16-bit add
                w = self.window(j1, "mov", 60)
                if w is None:
                    continue
                a, reads, writes, _, _ = w
                seq = []
                j = a
                for _ in range(6):
                    j, n = ins(j)
                    seq.append((j, n))
                    j += 1
                shape = [(n[1], n[2]) for _, n in seq]
                want = [("mov", ["r3", "r4"]), ("mov", ["r2", "r5"]), ("pop", ["r5"]), ("pop", ["r4"]),
                        ("add", ["r4", "r3"]), ("adc", ["r5", "r2"])]
                if shape != want or {"r2", "r3"} & (reads | writes):
                    continue
                last = seq[-1][0]
                if self.live(last + 1, "r2") or self.live(last + 1, "r3"):
                    continue
                body = [L[x] for x in range(j1 + 1, a)]
                self.lines = L[:i] + ["    mov r3, r4", "    mov r2, r5"] + body + [L[seq[4][0]], L[seq[5][0]]] + L[last + 1:]
                return True
            w = self.window(i, "mov", 60)
            if w is None:
                continue
            a, reads, writes, _, _ = w
            if P[a][2] != ["r5", "r4"]:
                continue
            jp, np_ = ins(a + 1)
            jo, no = ins(jp + 1)
            if not (np_[1] == "pop" and np_[2] == ["r4"] and no[1] in ("add", "and", "or", "xor") and no[2] == ["r4", "r5"]):
                continue
            if "r3" in reads | writes or self.live(jo + 1, "r3") or self.live(jo + 1, "r5"):
                continue
            body = [L[x] for x in range(i + 1, a)]
            self.lines = L[:i] + ["    mov r3, r4"] + body + [f"    {no[1]} r4, r3"] + L[jo + 1:]
            return True
        return False

    # ---- 3. branch over a jump
    def branches(self) -> bool:
        self.index()
        P = self.parsed
        drop = set()
        repl = {}
        for i, (k, m, ops) in enumerate(P):
            if k != "ins":
                continue
            if m == "jra" and ops:
                j = i + 1
                while j < len(P) and P[j][0] == "blank":
                    j += 1
                labels = set()
                while j < len(P) and P[j][0] == "label":
                    labels.add(P[j][1])
                    j += 1
                if ops[0] in labels:
                    drop.add(i)
                continue
            if m in INV and ops and i + 2 < len(P):
                k1, m1, o1 = P[i + 1]
                k2, m2, _ = P[i + 2]
                if k1 == "ins" and m1 == "jra" and k2 == "label" and m2 == ops[0]:
                    repl[i] = f"    {INV[m]} {o1[0]}"
                    drop.add(i + 1)
        if not drop and not repl:
            return False
        self.lines = [repl.get(i, ln) for i, ln in enumerate(self.lines) if i not in drop]
        return True

    def run(self) -> list[str]:
        self.lines = list(self.lines)
        for _ in range(50):
            changed = self.branches()
            while self.push_pop():
                changed = True
            while self.sink_stores():
                changed = True
            while self.commute():
                changed = True
            changed |= self.known_values()
            if not changed:
                break
        return self.lines


def optimize(text: str) -> str:
    return "\n".join(Peephole(text.split("\n")).run())
