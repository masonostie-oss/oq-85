#!/usr/bin/env python3
"""OWFC (Ostie Works Floor Code) two-pass assembler for OQ-CORE8 (OQ85-REV2).

Directives: .org  .byte  .word  .equ NAME value  .include "file"  .incbin "file"
            .asciz "TEXT"  (the text's bytes then a 0; \" and \\ inside the quotes)
            .assert_le A, B, "message"  (stop with the message unless A <= B; takes no space; used for placement)
Pseudo-instruction: jra target  (short branch if in range, else a 6-byte long jump through r2:r3)
                    jeq jne jcs jcc jmi jpl target  (a branch that can reach anywhere: the 2-byte branch if in range,
                    else 8 bytes: the opposite branch over a long jump through r2:r3)
All opcode, branch, SYS and MMIO numbers come from spec/oq85_spec.json (via tools/oq85_spec_gen.py).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "tools"))
try:
    import oq85_spec_gen as SPEC  # generated from spec/oq85_spec.json
except ImportError as exc:  # pragma: no cover
    raise SystemExit("owfc: cannot import tools/oq85_spec_gen.py (run: python3 tools/gen_spec.py)") from exc

REG_MAP = {f"r{i}": i for i in range(8)}
PTR_MAP = {"p0": 0, "p1": 1, "p2": 2}        # pid 3 is reserved (reads as $0000) and cannot be written
COND_MAP = {k.lower(): v for k, v in SPEC.BRANCHES.items()}
SYS_MAP = {k.lower(): v for k, v in SPEC.SYS_SUBOPS.items()}
OPC = {k.lower(): v for k, v in SPEC.OPCODES.items()}
MMIO_CONSTANTS = dict(SPEC.MMIO)             # PPU_CTRL, PSG_MASTER, DMA_CTRL, ... all straight from the spec

JCC = {"jeq": ("beq", "bne"), "jne": ("bne", "beq"), "jcs": ("bcs", "bcc"), "jcc": ("bcc", "bcs"),
       "jmi": ("bmi", "bpl"), "jpl": ("bpl", "bmi")}


class AssemblyError(Exception):
    pass


def strip_comment(line: str) -> str:
    """Drop a ';' comment.  A ';' inside "..." or '...' is data, not a comment."""
    quote = ""
    out: list[str] = []
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\" and i + 1 < len(line):
                out.append(ch)
                i += 1
                ch = line[i]
            elif ch == quote:
                quote = ""
        elif ch in ('"', "'"):
            quote = ch
        elif ch == ";":
            break
        out.append(ch)
        i += 1
    return "".join(out).strip()


LABEL_RE = re.compile(r"^\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*:")


def _unwrap_outer_parens(expr: str) -> str:
    s = expr.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        wraps_all = True
        for i, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    wraps_all = False
                    break
                if depth == 0 and i < len(s) - 1:
                    wraps_all = False
                    break
        if wraps_all and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _parse_atom(tok: str, labels: dict[str, int], line_no: int) -> int:
    t = _unwrap_outer_parens(tok)
    if t.startswith("#"):
        t = _unwrap_outer_parens(t[1:])

    low = t.lower()
    if low in labels:
        return labels[low]
    if t in MMIO_CONSTANTS:
        return MMIO_CONSTANTS[t]
    if t.upper() in MMIO_CONSTANTS:
        return MMIO_CONSTANTS[t.upper()]

    neg = False
    if t.startswith("-"):
        neg = True
        t = _unwrap_outer_parens(t[1:])
    elif t.startswith("+"):
        t = _unwrap_outer_parens(t[1:])

    try:
        if len(t) >= 2 and t[0] == "'" and t[-1] == "'":
            inner = t[1:-1]
            escapes = {
                "\\n": 10,
                "\\r": 13,
                "\\t": 9,
                "\\0": 0,
                "\\\\": 92,
                "\\'": 39,
            }
            val = escapes[inner] if inner in escapes else ord(inner)
        elif t.startswith("$"):
            val = int(t[1:], 16)
        elif t.lower().startswith("0x"):
            val = int(t[2:], 16)
        elif t.startswith("%"):
            val = int(t[1:], 2)
        elif t.lower().startswith("0b"):
            val = int(t[2:], 2)
        else:
            val = int(t, 10)
    except (ValueError, TypeError) as exc:
        raise AssemblyError(f"Line {line_no}: invalid number or label '{tok}'") from exc

    return -val if neg else val


def _find_top_level_op(s: str, ops: tuple[str, ...]) -> tuple[int, str] | None:
    """Find rightmost top-level binary operator from ops outside parentheses."""
    depth = 0
    best: tuple[int, str] | None = None
    for idx in range(len(s)):
        ch = s[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            for op in ops:
                if s.startswith(op, idx):
                    if op in ("+", "-") and idx == 0:
                        continue
                    lhs_str = s[:idx].strip()
                    rhs_str = s[idx + len(op) :].strip()
                    if lhs_str and rhs_str:
                        best = (idx, op)
                        break
    return best


def parse_number(token: str, labels: dict[str, int], line_no: int) -> int:
    s = token.strip()
    if s.startswith("#"):
        s = s[1:].strip()
    s = _unwrap_outer_parens(s)

    # Precedence tiers from lowest to highest:
    # 1) |, ^
    # 2) &
    # 3) <<, >>
    # 4) +, -
    precedence_tiers: tuple[tuple[str, ...], ...] = (
        ("|", "^"),
        ("&",),
        ("<<", ">>"),
        ("+", "-"),
    )

    for tier in precedence_tiers:
        found = _find_top_level_op(s, tier)
        if found is not None:
            idx, op = found
            lhs = parse_number(s[:idx], labels, line_no)
            rhs = parse_number(s[idx + len(op) :], labels, line_no)
            if op == "|":
                return lhs | rhs
            if op == "^":
                return lhs ^ rhs
            if op == "&":
                return lhs & rhs
            if op == "<<":
                return lhs << rhs
            if op == ">>":
                return lhs >> rhs
            if op == "+":
                return lhs + rhs
            if op == "-":
                return lhs - rhs

    return _parse_atom(s, labels, line_no)


def parse_reg(token: str, line_no: int) -> int:
    key = token.strip().lower()
    if key not in REG_MAP:
        raise AssemblyError(f"Line {line_no}: expected register r0..r7, got '{token}'")
    return REG_MAP[key]


def parse_ptr(token: str, line_no: int) -> int:
    key = token.strip().lower()
    if key not in PTR_MAP:
        raise AssemblyError(f"Line {line_no}: expected pointer p0..p2, got '{token}'")
    return PTR_MAP[key]


def parse_mem_expr(token: str, labels: dict[str, int], line_no: int) -> tuple[int, int, bool]:
    """Parse '[p0 + 4]' or '[p0]+'. Returns (ptr_id, offset_or_zero, post_inc)."""
    s = token.strip()
    post_inc = False
    if s.endswith("+") and not s.endswith("]"):
        post_inc = True
        s = s[:-1].strip()
    if not (s.startswith("[") and s.endswith("]")):
        raise AssemblyError(f"Line {line_no}: invalid memory operand '{token}'")
    inner = s[1:-1].strip()
    m = re.match(r"^(p[0-2])\s*(?:\+\s*(.+))?$", inner, flags=re.IGNORECASE)
    if not m:
        raise AssemblyError(f"Line {line_no}: invalid pointer expression '{token}'")
    pid = parse_ptr(m.group(1), line_no)
    off = parse_number(m.group(2), labels, line_no) if m.group(2) else 0
    if not (0 <= off <= 63):
        raise AssemblyError(f"Line {line_no}: pointer offset {off} out of range 0..63")
    return pid, off, post_inc


def split_operands(op_str: str) -> list[str]:
    if not op_str.strip():
        return []
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    quote = False
    prev = ""
    for ch in op_str:
        if quote:
            cur.append(ch)
            if ch == '"' and prev != "\\":
                quote = False
            prev = "" if (ch == "\\" and prev == "\\") else ch
            continue
        prev = ch
        if ch == '"':
            quote = True
            cur.append(ch)
        elif ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return parts


def imm8(tok: str, labels: dict[str, int], line_no: int) -> int:
    v = parse_number(tok, labels, line_no)
    if not (-128 <= v <= 255):
        raise AssemblyError(f"Line {line_no}: immediate {v} does not fit in 8 bits (-128..255)")
    return v & 0xFF


def zp8(tok: str, labels: dict[str, int], line_no: int) -> int:
    v = parse_number(tok, labels, line_no)
    if not (0 <= v <= 255):
        raise AssemblyError(f"Line {line_no}: zero-page address {v} out of range 0..255")
    return v


def word(op: str, rd: int = 0, lo: int = 0) -> int:
    return (OPC[op] << 11) | (rd << 8) | (lo & 0xFF)


REG_ALU = ("add", "adc", "sub", "sbc", "cmp", "and", "or", "xor")
IMM_ALU = ("addi", "subi", "cmpi", "andi", "ori")
SHIFTS = ("shl", "shr", "rol", "ror")


def encode_instruction(mnem: str, ops: list[str], pc: int, labels: dict[str, int], line_no: int) -> int:
    op = mnem.lower()
    n = len(ops)

    def need(count: int, usage: str) -> None:
        if n != count:
            raise AssemblyError(f"Line {line_no}: {op} expects '{usage}'")

    if op == "nop":
        need(0, "no operands")
        return word("nop")

    if op == "ldi":
        need(2, "rd, imm8")
        return word("ldi", parse_reg(ops[0], line_no), imm8(ops[1], labels, line_no))

    if op == "mov":
        need(2, "rd, rs")
        return word("mov", parse_reg(ops[0], line_no), parse_reg(ops[1], line_no) << 5)

    if op in ("ldz", "stz"):
        need(2, "rd, zp8")
        return word(op, parse_reg(ops[0], line_no), zp8(ops[1], labels, line_no))

    if op in ("ld", "st"):
        need(2, "rd, [ptr + off6]")
        rd = parse_reg(ops[0], line_no)
        pid, off, post_inc = parse_mem_expr(ops[1], labels, line_no)
        if post_inc:
            raise AssemblyError(f"Line {line_no}: use '{op}i_p' for post-increment")
        return word(op, rd, (pid << 6) | off)

    if op in ("ldi_p", "sti_p"):
        need(2, "rd, [ptr]+")
        rd = parse_reg(ops[0], line_no)
        pid, _, _ = parse_mem_expr(ops[1], labels, line_no)
        if rd in (2 * pid, 2 * pid + 1):
            raise AssemblyError(
                f"Line {line_no}: {op} {ops[0].strip()} uses a half of pointer p{pid} (r{2 * pid}:r{2 * pid + 1}) as the data "
                f"register; the load and the pointer increment would collide. Use another register.")
        return word(op, rd, pid << 6)

    if op in ("push", "pop"):
        need(1, "rd")
        return word(op, parse_reg(ops[0], line_no))

    if op in REG_ALU:
        need(2, "rd, rs")
        return word(op, parse_reg(ops[0], line_no), parse_reg(ops[1], line_no) << 5)

    if op in IMM_ALU:
        need(2, "rd, imm8")
        return word(op, parse_reg(ops[0], line_no), imm8(ops[1], labels, line_no))

    if op in SHIFTS:
        need(1, "rd")
        return word(op, parse_reg(ops[0], line_no))

    if op == "br" or op in COND_MAP:
        if op == "br":
            need(2, "cond, target")
            ckey = ops[0].strip().lower()
            if ckey not in COND_MAP:
                raise AssemblyError(f"Line {line_no}: unknown branch condition '{ops[0]}'")
            cond, target_tok = COND_MAP[ckey], ops[1]
        else:
            need(1, "target")
            cond, target_tok = COND_MAP[op], ops[0]
        rel = parse_number(target_tok, labels, line_no) - (pc + 2)
        if not (-128 <= rel <= 127):
            raise AssemblyError(f"Line {line_no}: branch offset {rel} out of range -128..127")
        return word("br", cond, rel & 0xFF)

    if op in ("jmp", "call"):
        need(1, "p0|p1|p2")
        return word(op, 0, parse_ptr(ops[0], line_no))

    if op == "sys":
        need(1, "sub-op (cli/sei/ret/reti/wai/hlt or 0..5)")
        skey = ops[0].strip().lower()
        sub = SYS_MAP[skey] if skey in SYS_MAP else parse_number(ops[0], labels, line_no)
        if not (0 <= sub <= max(SYS_MAP.values())):
            raise AssemblyError(f"Line {line_no}: sys sub-op {sub} is not defined")
        return word("sys", 0, sub)

    if op in SYS_MAP:
        need(0, "no operands")
        return word("sys", 0, SYS_MAP[op])

    raise AssemblyError(f"Line {line_no}: unknown instruction '{mnem}'")


def expand_includes(source: str, base_dir: Path, depth: int = 0) -> str:
    """Textually expand '.include "file"' lines (paths are relative to the including file)."""
    if depth > 8:
        raise AssemblyError(".include nested too deeply")
    out = []
    for raw in source.splitlines():
        m = re.match(r'^\s*\.include\s+"([^"]+)"\s*(?:;.*)?$', raw)
        if m:
            inc = (base_dir / m.group(1)).resolve()
            if not inc.exists():
                raise AssemblyError(f".include file not found: {m.group(1)}")
            out.append(expand_includes(inc.read_text(encoding="utf-8"), inc.parent, depth + 1))
        else:
            out.append(raw)
    return "\n".join(out)


def split_line(raw: str, line_no: int) -> tuple[list[str], str, list[str]]:
    """Returns (labels, mnemonic, operands) for one source line."""
    line = strip_comment(raw)
    labels: list[str] = []
    while True:
        m = LABEL_RE.match(line)
        if not m:
            break
        labels.append(m.group(1).lower())
        line = line[m.end():].strip()
    if not line:
        return labels, "", []
    parts = line.split(None, 1)
    return labels, parts[0].lower(), split_operands(parts[1] if len(parts) > 1 else "")


def _size_of_line(mnem: str, ops: list[str], line_no: int, long_jra: set[int], base_dir: Path) -> int:
    """Bytes a source line occupies (0 for directives that take no space)."""
    if mnem == ".byte":
        return len(ops)
    if mnem == ".word":
        return 2 * len(ops)
    if mnem == ".incbin":
        return len(_read_incbin(ops, line_no, base_dir))
    if mnem == ".asciz":
        return len(_asciz(ops, line_no))
    if mnem == "jra":
        return 6 if line_no in long_jra else 2
    if mnem in JCC:
        return 8 if line_no in long_jra else 2
    if mnem == ".assert_le":
        return 0
    return 2


def _asciz(ops: list[str], line_no: int) -> bytes:
    if len(ops) != 1 or not (ops[0].startswith('"') and ops[0].endswith('"') and len(ops[0]) >= 2):
        raise AssemblyError(f'Line {line_no}: .asciz expects one quoted text, e.g. .asciz "HELLO"')
    out = bytearray()
    t = ops[0][1:-1]
    i = 0
    while i < len(t):
        ch = t[i]
        if ch == "\\" and i + 1 < len(t):
            i += 1
            ch = t[i]
        if not (32 <= ord(ch) < 127):
            raise AssemblyError(f"Line {line_no}: .asciz text must be printable ASCII")
        out.append(ord(ch))
        i += 1
    return bytes(out) + b"\x00"


def _read_incbin(ops: list[str], line_no: int, base_dir: Path) -> bytes:
    if len(ops) != 1 or not (ops[0].startswith('"') and ops[0].endswith('"') and len(ops[0]) >= 2):
        raise AssemblyError(f'Line {line_no}: .incbin expects a quoted file name, e.g. .incbin "tiles.bin"')
    path = (base_dir / ops[0][1:-1])
    if not path.exists():
        raise AssemblyError(f"Line {line_no}: .incbin file not found: {ops[0][1:-1]}")
    return path.read_bytes()


def assemble(source: str, base_addr: int = 0xC000, base_dir: Path | None = None,
             labels_out: dict | None = None) -> bytes:
    """Two passes.  `jra target` is a jump that is a 2-byte `bra` when the target is within range
    and otherwise 6 bytes (`ldi r2 / ldi r3 / jmp p1`, which uses r2:r3 as scratch).  Which one is
    used is settled by repeating pass 1 until no `jra` changes size (sizes only grow, so it ends)."""
    base_dir = base_dir or Path(".")
    source = expand_includes(source, base_dir)
    lines = source.splitlines()
    parsed = [split_line(raw, n) for n, raw in enumerate(lines, start=1)]
    long_jra: set[int] = set()

    while True:
        # pass 1: addresses and .equ
        labels: dict[str, int] = {}
        line_pc: dict[int, int] = {}
        pc = base_addr
        for line_no, (lbls, mnem, ops) in enumerate(parsed, start=1):
            for name in lbls:
                if name in labels:
                    raise AssemblyError(f"Line {line_no}: label '{name}' defined twice")
                labels[name] = pc
            if not mnem:
                continue
            line_pc[line_no] = pc
            if mnem == ".org":
                if len(ops) != 1:
                    raise AssemblyError(f"Line {line_no}: .org expects 1 address")
                pc = parse_number(ops[0], labels, line_no)
            elif mnem == ".equ":
                parts = (ops[0] if ops else "").split(None, 1) if len(ops) == 1 else []
                if len(ops) == 2:
                    name, expr = ops[0].strip(), ops[1]
                elif len(parts) == 2:
                    name, expr = parts
                else:
                    raise AssemblyError(f"Line {line_no}: .equ expects 'NAME value'")
                if name.lower() in labels:
                    raise AssemblyError(f"Line {line_no}: '{name}' defined twice")
                labels[name.lower()] = parse_number(expr, labels, line_no)
            elif mnem.startswith(".") and mnem not in (".byte", ".word", ".incbin", ".asciz", ".assert_le"):
                raise AssemblyError(f"Line {line_no}: unknown directive '{mnem}'")
            else:
                pc += _size_of_line(mnem, ops, line_no, long_jra, base_dir)
            if pc > 0x10000:
                raise AssemblyError(f"Line {line_no}: program runs past $FFFF")

        grew = False
        for line_no, (_, mnem, ops) in enumerate(parsed, start=1):
            if (mnem == "jra" or mnem in JCC) and line_no not in long_jra:
                if len(ops) != 1:
                    raise AssemblyError(f"Line {line_no}: {mnem} expects 'target'")
                rel = parse_number(ops[0], labels, line_no) - (line_pc[line_no] + 2)
                if not (-128 <= rel <= 127):
                    long_jra.add(line_no)
                    grew = True
        if not grew:
            break

    # pass 2: bytes
    mem_bytes: dict[int, int] = {}

    def put(addr: int, val: int, line_no: int) -> None:
        if addr in mem_bytes:
            raise AssemblyError(f"Line {line_no}: address ${addr:04X} written twice (overlapping .org?)")
        mem_bytes[addr] = val

    def put_word(pc: int, word_: int, line_no: int) -> None:
        put(pc, word_ & 0xFF, line_no)
        put(pc + 1, word_ >> 8, line_no)

    pc = base_addr
    for line_no, (_, mnem, ops) in enumerate(parsed, start=1):
        if not mnem or mnem == ".equ":
            continue
        if mnem == ".org":
            pc = parse_number(ops[0], labels, line_no)
        elif mnem == ".byte":
            for item in ops:
                v = parse_number(item, labels, line_no)
                if not (-128 <= v <= 255):
                    raise AssemblyError(f"Line {line_no}: .byte value {v} out of range")
                put(pc, v & 0xFF, line_no)
                pc += 1
        elif mnem == ".word":
            for item in ops:
                w = parse_number(item, labels, line_no)
                if not (-32768 <= w <= 65535):
                    raise AssemblyError(f"Line {line_no}: .word value {w} out of range")
                w &= 0xFFFF
                put(pc, w & 0xFF, line_no)
                put(pc + 1, w >> 8, line_no)
                pc += 2
        elif mnem == ".assert_le":
            if len(ops) < 2:
                raise AssemblyError(f"Line {line_no}: .assert_le expects A, B and an optional message")
            a, b = parse_number(ops[0], labels, line_no), parse_number(ops[1], labels, line_no)
            if a > b:
                msg = ", ".join(ops[2:]).strip().strip('"') or f"{ops[0]} <= {ops[1]}"
                raise AssemblyError(f"Line {line_no}: {msg} (${a:04X} > ${b:04X})")
        elif mnem == ".asciz":
            for b in _asciz(ops, line_no):
                put(pc, b, line_no)
                pc += 1
        elif mnem == ".incbin":
            for b in _read_incbin(ops, line_no, base_dir):
                put(pc, b, line_no)
                pc += 1
        elif mnem == "jra":
            target = parse_number(ops[0], labels, line_no)
            if line_no in long_jra:
                put_word(pc, encode_instruction("ldi", ["r2", f"#{(target >> 8) & 0xFF}"], pc, labels, line_no), line_no)
                put_word(pc + 2, encode_instruction("ldi", ["r3", f"#{target & 0xFF}"], pc + 2, labels, line_no), line_no)
                put_word(pc + 4, encode_instruction("jmp", ["p1"], pc + 4, labels, line_no), line_no)
                pc += 6
            else:
                put_word(pc, encode_instruction("bra", [ops[0]], pc, labels, line_no), line_no)
                pc += 2
        elif mnem in JCC:
            target = parse_number(ops[0], labels, line_no)
            short, opposite = JCC[mnem]
            if line_no in long_jra:
                put_word(pc, encode_instruction(opposite, [str(pc + 8)], pc, labels, line_no), line_no)
                put_word(pc + 2, encode_instruction("ldi", ["r2", f"#{(target >> 8) & 0xFF}"], pc + 2, labels, line_no), line_no)
                put_word(pc + 4, encode_instruction("ldi", ["r3", f"#{target & 0xFF}"], pc + 4, labels, line_no), line_no)
                put_word(pc + 6, encode_instruction("jmp", ["p1"], pc + 6, labels, line_no), line_no)
                pc += 8
            else:
                put_word(pc, encode_instruction(short, [ops[0]], pc, labels, line_no), line_no)
                pc += 2
        else:
            put_word(pc, encode_instruction(mnem, ops, pc, labels, line_no), line_no)
            pc += 2

    if labels_out is not None:
        labels_out.update(labels)
    if not mem_bytes:
        return b""
    start, end = min(mem_bytes), max(mem_bytes)
    out = bytearray(end - start + 1)
    for addr, val in mem_bytes.items():
        out[addr - start] = val
    return bytes(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble .owfc source into an OQ 85 binary")
    parser.add_argument("input", type=Path, help="Input .owfc assembly file")
    parser.add_argument("-o", "--output", type=Path, default=Path("rom.bin"), help="Output binary path")
    parser.add_argument("--base", type=lambda s: int(s, 0), default=0xC000, help="Default origin address")
    args = parser.parse_args()

    try:
        binary = assemble(args.input.read_text(encoding="utf-8"), base_addr=args.base, base_dir=args.input.parent)
    except AssemblyError as exc:
        raise SystemExit(f"owfc: {exc}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(binary)
    print(f"Assembled {len(binary)} bytes -> {args.output}")


if __name__ == "__main__":
    main()
