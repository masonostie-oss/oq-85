#!/usr/bin/env python3
"""OWFC (Ostie Works Floor Code) two-pass assembler for OQ-CORE8."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REG_MAP = {f"r{i}": i for i in range(8)}
PTR_MAP = {"p0": 0, "p1": 1, "p2": 2}
COND_MAP = {
    "beq": 0,
    "bne": 1,
    "bcs": 2,
    "bcc": 3,
    "bmi": 4,
    "bpl": 5,
    "bvs": 6,
    "bra": 7,
}
SYS_MAP = {
    "cli": 0,
    "sei": 1,
    "ret": 2,
    "reti": 3,
    "wai": 4,
}

MMIO_CONSTANTS = {
    "PPU_CTRL": 0x8000,
    "PPU_STAT": 0x8001,
    "PPU_SCX": 0x8002,
    "PPU_SCY": 0x8003,
    "PPU_LY": 0x8004,
    "PPU_LYC": 0x8005,
    "PPU_TILE_HI": 0x8006,
    "PPU_MAP_HI": 0x8007,
    "PPU_OAM_HI": 0x8008,
    "PSG_MASTER": 0x8030,
    "PAD_STATE": 0x8040,
    "LINK_DATA": 0x8060,
    "LINK_CTRL": 0x8061,
    "DMA_SRC_L": 0x8070,
    "DMA_SRC_H": 0x8071,
    "DMA_DST_L": 0x8072,
    "DMA_DST_H": 0x8073,
    "DMA_LEN_L": 0x8074,
    "DMA_LEN_H": 0x8075,
    "DMA_CTRL": 0x8076,
}


class AssemblyError(Exception):
    pass


def strip_comment(line: str) -> str:
    in_quote = False
    out: list[str] = []
    for ch in line:
        if ch == '"':
            in_quote = not in_quote
        if ch == ";" and not in_quote:
            break
        out.append(ch)
    return "".join(out).strip()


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
    for ch in op_str:
        if ch == "(":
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


def encode_instruction(mnem: str, ops: list[str], pc: int, labels: dict[str, int], line_no: int) -> int:
    op = mnem.lower()

    if op == "nop":
        return 0x0000

    if op == "ldi":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: ldi expects 'rd, imm8'")
        rd = parse_reg(ops[0], line_no)
        imm = parse_number(ops[1], labels, line_no) & 0xFF
        return (0x01 << 11) | (rd << 8) | imm

    if op == "mov":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: mov expects 'rd, rs'")
        rd = parse_reg(ops[0], line_no)
        rs = parse_reg(ops[1], line_no)
        return (0x02 << 11) | (rd << 8) | (rs << 5)

    if op == "ldz":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: ldz expects 'rd, zp8'")
        rd = parse_reg(ops[0], line_no)
        zp = parse_number(ops[1], labels, line_no) & 0xFF
        return (0x03 << 11) | (rd << 8) | zp

    if op == "stz":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: stz expects 'rd, zp8'")
        rd = parse_reg(ops[0], line_no)
        zp = parse_number(ops[1], labels, line_no) & 0xFF
        return (0x04 << 11) | (rd << 8) | zp

    if op == "ld":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: ld expects 'rd, [ptr + off6]'")
        rd = parse_reg(ops[0], line_no)
        pid, off, post_inc = parse_mem_expr(ops[1], labels, line_no)
        if post_inc:
            raise AssemblyError(f"Line {line_no}: use 'ldi_p' for post-increment loads")
        return (0x05 << 11) | (rd << 8) | (pid << 6) | off

    if op == "st":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: st expects 'rd, [ptr + off6]'")
        rd = parse_reg(ops[0], line_no)
        pid, off, post_inc = parse_mem_expr(ops[1], labels, line_no)
        if post_inc:
            raise AssemblyError(f"Line {line_no}: use 'sti_p' for post-increment stores")
        return (0x06 << 11) | (rd << 8) | (pid << 6) | off

    if op == "ldi_p":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: ldi_p expects 'rd, [ptr]+'")
        rd = parse_reg(ops[0], line_no)
        pid, _, _ = parse_mem_expr(ops[1], labels, line_no)
        return (0x07 << 11) | (rd << 8) | (pid << 6)

    if op == "sti_p":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: sti_p expects 'rd, [ptr]+'")
        rd = parse_reg(ops[0], line_no)
        pid, _, _ = parse_mem_expr(ops[1], labels, line_no)
        return (0x08 << 11) | (rd << 8) | (pid << 6)

    if op == "push":
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: push expects 'rd'")
        rd = parse_reg(ops[0], line_no)
        return (0x09 << 11) | (rd << 8)

    if op == "pop":
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: pop expects 'rd'")
        rd = parse_reg(ops[0], line_no)
        return (0x0A << 11) | (rd << 8)

    alu_reg_ops = {
        "add": 0x0B,
        "adc": 0x0D,
        "sub": 0x0E,
        "sbc": 0x10,
        "cmp": 0x11,
        "and": 0x13,
        "or": 0x15,
        "xor": 0x17,
    }
    if op in alu_reg_ops:
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: {op} expects 'rd, rs'")
        rd = parse_reg(ops[0], line_no)
        rs = parse_reg(ops[1], line_no)
        return (alu_reg_ops[op] << 11) | (rd << 8) | (rs << 5)

    alu_imm_ops = {
        "addi": 0x0C,
        "subi": 0x0F,
        "cmpi": 0x12,
        "andi": 0x14,
        "ori": 0x16,
    }
    if op in alu_imm_ops:
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: {op} expects 'rd, imm8'")
        rd = parse_reg(ops[0], line_no)
        imm = parse_number(ops[1], labels, line_no) & 0xFF
        return (alu_imm_ops[op] << 11) | (rd << 8) | imm

    shift_ops = {
        "shl": 0x18,
        "shr": 0x19,
        "rol": 0x1A,
        "ror": 0x1B,
    }
    if op in shift_ops:
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: {op} expects 'rd'")
        rd = parse_reg(ops[0], line_no)
        return (shift_ops[op] << 11) | (rd << 8)

    if op == "br":
        if len(ops) != 2:
            raise AssemblyError(f"Line {line_no}: br expects 'cond, target'")
        ckey = ops[0].strip().lower()
        if ckey not in COND_MAP:
            raise AssemblyError(f"Line {line_no}: unknown branch condition '{ops[0]}'")
        cond = COND_MAP[ckey]
        target = parse_number(ops[1], labels, line_no)
        rel = target - (pc + 2)
        if not (-128 <= rel <= 127):
            raise AssemblyError(f"Line {line_no}: branch offset {rel} out of range -128..127")
        return (0x1C << 11) | (cond << 8) | (rel & 0xFF)

    if op in COND_MAP:
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: {op} expects 'target'")
        cond = COND_MAP[op]
        target = parse_number(ops[0], labels, line_no)
        rel = target - (pc + 2)
        if not (-128 <= rel <= 127):
            raise AssemblyError(f"Line {line_no}: branch offset {rel} out of range -128..127")
        return (0x1C << 11) | (cond << 8) | (rel & 0xFF)

    if op == "jmp":
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: jmp expects 'p0|p1|p2'")
        pid = parse_ptr(ops[0], line_no)
        return (0x1D << 11) | pid

    if op == "call":
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: call expects 'p0|p1|p2'")
        pid = parse_ptr(ops[0], line_no)
        return (0x1E << 11) | pid

    if op == "sys":
        if len(ops) != 1:
            raise AssemblyError(f"Line {line_no}: sys expects sub-op (cli/sei/ret/reti/wai or 0..4)")
        skey = ops[0].strip().lower()
        sub = SYS_MAP[skey] if skey in SYS_MAP else parse_number(ops[0], labels, line_no)
        return (0x1F << 11) | (sub & 0x07)

    if op in SYS_MAP:
        if ops:
            raise AssemblyError(f"Line {line_no}: '{op}' takes no operands")
        return (0x1F << 11) | SYS_MAP[op]

    raise AssemblyError(f"Line {line_no}: unknown instruction '{mnem}'")


def assemble(source: str, base_addr: int = 0xC000) -> bytes:
    lines = source.splitlines()
    labels: dict[str, int] = {}
    pc = base_addr

    for line_no, raw in enumerate(lines, start=1):
        line = strip_comment(raw)
        if not line:
            continue
        while ":" in line:
            lbl, rest = line.split(":", 1)
            lbl_clean = lbl.strip().lower()
            if not lbl_clean:
                raise AssemblyError(f"Line {line_no}: empty label")
            labels[lbl_clean] = pc
            line = rest.strip()
        if not line:
            continue

        parts = line.split(None, 1)
        mnem = parts[0].lower()
        op_str = parts[1] if len(parts) > 1 else ""
        ops = split_operands(op_str)

        if mnem == ".org":
            if len(ops) != 1:
                raise AssemblyError(f"Line {line_no}: .org expects 1 address")
            pc = parse_number(ops[0], labels, line_no)
        elif mnem == ".byte":
            pc += len(ops)
        elif mnem == ".word":
            pc += 2 * len(ops)
        else:
            pc += 2

    mem_bytes: dict[int, int] = {}
    pc = base_addr

    for line_no, raw in enumerate(lines, start=1):
        line = strip_comment(raw)
        if not line:
            continue
        while ":" in line:
            _, rest = line.split(":", 1)
            line = rest.strip()
        if not line:
            continue

        parts = line.split(None, 1)
        mnem = parts[0].lower()
        op_str = parts[1] if len(parts) > 1 else ""
        ops = split_operands(op_str)

        if mnem == ".org":
            pc = parse_number(ops[0], labels, line_no)
        elif mnem == ".byte":
            for item in ops:
                mem_bytes[pc] = parse_number(item, labels, line_no) & 0xFF
                pc += 1
        elif mnem == ".word":
            for item in ops:
                w = parse_number(item, labels, line_no) & 0xFFFF
                mem_bytes[pc] = w & 0xFF
                mem_bytes[pc + 1] = (w >> 8) & 0xFF
                pc += 2
        else:
            word = encode_instruction(mnem, ops, pc, labels, line_no)
            mem_bytes[pc] = word & 0xFF
            mem_bytes[pc + 1] = (word >> 8) & 0xFF
            pc += 2

    if not mem_bytes:
        return b""

    start = min(mem_bytes)
    end = max(mem_bytes)
    out = bytearray(end - start + 1)
    for addr, val in mem_bytes.items():
        out[addr - start] = val
    return bytes(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble .owfc source into OQ-85 binary")
    parser.add_argument("input", type=Path, help="Input .owfc assembly file")
    parser.add_argument("-o", "--output", type=Path, default=Path("rom.bin"), help="Output binary path")
    parser.add_argument("--base", type=lambda s: int(s, 0), default=0xC000, help="Default origin address")
    args = parser.parse_args()

    src = args.input.read_text(encoding="utf-8")
    binary = assemble(src, base_addr=args.base)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(binary)
    print(f"Assembled {len(binary)} bytes -> {args.output}")


if __name__ == "__main__":
    main()