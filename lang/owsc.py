#!/usr/bin/env python3
"""OWSC (Ostie Works Script Code) compiler lowering to OWFC (and optional .bin).

Language summary (details: docs/OWSC_REFERENCE.md)
  let x: u8 = expr;            variables live in zero page ($30-$7F); u8, i8, u16 (u16 is stored but 8-bit in expressions)
  let a: u8[N];  let a: u8[N] @ $0300;   RAM array, N <= 256, index is u8; auto placed from $0200 up, or at a fixed address
  data t = [1, 2, $FF];  data s = "text";  data b = incbin("file.bin");     read-only tables in ROM, read with t[i]
  const C = expr;  fn f(a: u8, b: u8) -> u8 { ... }  (no recursion: parameters have fixed slots, shared by call chain)
  if / else if / else, while, break, continue, return, asm { ... } with @name for variables, arrays, constants, functions
  conditions: == != < <= > >=, && || !, parentheses; && and || short-circuit
  expressions are 8-bit, left to right, no operator precedence: + - & | ^ << >>   (use parentheses)
  mem_read(a) mem_write(a, v)  page 0;   mmio_read(a) mmio_write(a, v)  page $80
  include "other.owsc";        on a line of its own: pastes that file here (path relative to the including file, each file once)
Code generation: expression temporaries and call arguments go on the CPU stack (push/pop), so calls inside
expressions nest safely.  r4 is the accumulator, r5 a scratch, r0:r1 the array pointer, r2:r3 scratch (also used by
long jumps and calls).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR / "asm") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "asm"))

try:
    from owfc import MMIO_CONSTANTS, assemble as assemble_owfc  # type: ignore
except Exception:
    MMIO_CONSTANTS = {}
    assemble_owfc = None


class OWSCError(Exception):
    pass


TOKEN_SPEC = [
    ("BLOCKCOMMENT", r"/\*[\s\S]*?\*/"),
    ("COMMENT", r"//[^\n]*"),
    ("WS", r"[ \t\r\n]+"),
    ("STRING", r'"[^"\n]*"'),
    ("ARROW", r"->"),
    ("LE", r"<="),
    ("GE", r">="),
    ("EQ", r"=="),
    ("NE", r"!="),
    ("ANDAND", r"&&"),
    ("OROR", r"\|\|"),
    ("PLUSEQ", r"\+="),
    ("MINUSEQ", r"-="),
    ("ANDEQ", r"&="),
    ("OREQ", r"\|="),
    ("XOREQ", r"\^="),
    ("SHL", r"<<"),
    ("SHR", r">>"),
    ("CHAR", r"'([^'\\]|\\.)'"),
    ("HEX_DOLLAR", r"#?\$[0-9A-Fa-f]+"),
    ("HEX_0X", r"#?0[xX][0-9A-Fa-f]+"),
    ("BIN_PCT", r"#?%[01]+"),
    ("BIN_0B", r"#?0[bB][01]+"),
    ("NUM", r"#?[0-9]+"),
    ("IDENT", r"[A-Za-z_][A-Za-z0-9_]*"),
    ("PUNCT", r"[\{\}\(\)\[\],:;+\-*/%&|^~<>!=#@]"),
]

MASTER_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKEN_SPEC))

EXPR_OPS = ("+", "-", "&", "|", "^", "<<", ">>")
CMP_OPS = ("==", "!=", "<", "<=", ">", ">=")
INV_BRANCH = {"beq": "bne", "bne": "beq", "bcc": "bcs", "bcs": "bcc"}


class Token:
    def __init__(self, kind: str, value: str, line: int, start: int = 0, end: int = 0) -> None:
        self.kind = kind
        self.value = value
        self.line = line
        self.start = start
        self.end = end

    def __repr__(self) -> str:
        return f"Token({self.kind}, {self.value!r}, line={self.line})"


def scan_asm_block(src: str, start: int, line: int) -> int:
    """`start` is the index just after the opening brace of an asm block; returns the index of the matching
    closing brace.  Braces inside comments (`;` `//` `/* */`) and character literals do not count."""
    depth = 1
    i = start
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "'":
            i += 4 if (i + 1 < n and src[i + 1] == "\\") else 3
            continue
        if ch == ";" or src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                break
            i = j + 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise OWSCError(f"Line {line}: unterminated asm {{ ... }} block")


def strip_asm_comment(line: str) -> str:
    """Remove a `;` or `//` comment from one asm line, leaving character literals such as ';' alone."""
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "'":
            i += 4 if (i + 1 < n and line[i + 1] == "\\") else 3
            continue
        if ch == ";" or line.startswith("//", i):
            return line[:i]
        i += 1
    return line


def tokenize(src: str) -> list[Token]:
    tokens: list[Token] = []
    line = 1
    pos = 0
    after_asm = False
    while pos < len(src):
        m = MASTER_RE.match(src, pos)
        if not m:
            snippet = src[pos : pos + 24].replace("\n", "\\n")
            raise OWSCError(f"Line {line}: unexpected character near '{snippet}'")
        kind = m.lastgroup or ""
        text = m.group(0)
        start, end = m.start(), m.end()
        if src.startswith("/*", pos) and kind != "BLOCKCOMMENT":
            raise OWSCError(f"Line {line}: unterminated /* comment")
        if kind in ("WS", "COMMENT", "BLOCKCOMMENT"):
            line += text.count("\n")
            pos = end
            continue
        if after_asm:
            after_asm = False
            if text == "{":
                close = scan_asm_block(src, end, line)
                raw = src[end:close]
                tokens.append(Token("ASMRAW", raw, line, end, close + 1))
                line += raw.count("\n")
                pos = close + 1
                continue
        if kind == "IDENT" and text == "asm":
            after_asm = True
        tokens.append(Token(kind, text, line, start, end))
        pos = end
    return tokens


class VarInfo:
    def __init__(self, name: str, vtype: str, zp_addr: int, is_param: bool = False) -> None:
        self.name = name
        self.vtype = vtype  # "u8", "i8", "u16"
        self.zp_addr = zp_addr
        self.is_param = is_param


class ArrInfo:
    """A RAM array (fixed base address) or a read-only ROM table (`data`, addressed through a label)."""

    def __init__(self, name: str, length: int, base: int | None, label: str | None = None) -> None:
        self.name = name
        self.length = length
        self.base = base      # RAM address, or None for ROM data
        self.label = label    # assembler label for ROM data

    @property
    def is_data(self) -> bool:
        return self.base is None


class FnInfo:
    def __init__(self, name: str, params: list[tuple[str, str, VarInfo]], ret_type: str | None) -> None:
        self.name = name
        self.params = params
        self.ret_type = ret_type


ARRAY_POOL_START = 0x0200      # auto-placed arrays start here (page 1 is the stack)
ARRAY_LIMIT = 0x8000           # arrays must end below the MMIO page


class Compiler:
    def __init__(self, source: str, tokens: list[Token], base_addr: int = 0xC000,
                 frame_plan: tuple | None = None) -> None:
        self.source = source
        self.tokens = tokens
        self.pos = 0
        self.base_addr = base_addr
        self.consts: dict[str, int] = dict(MMIO_CONSTANTS)
        self.vars: dict[str, VarInfo] = {}
        self.arrays: dict[str, ArrInfo] = {}
        self.next_zp = 0x30       # $0030-$007F for non-param OWSC variables
        self.next_array = ARRAY_POOL_START
        self.funcs: dict[str, FnInfo] = {}
        self.lines: list[str] = []
        self.data_lines: list[str] = []
        self.loop_stack: list[tuple[str, str]] = []   # (continue label, break label)
        self.label_seq = 0
        self.current_fn: FnInfo | None = None
        # Locals of functions live in a shared zero-page area after the globals: a function's frame starts above
        # the frames of everything that can call it, so functions that are never active together share bytes.
        # Pass 1 (frame_plan is None) only measures; pass 2 gets (start of the locals area, frame base per function).
        self.planned = frame_plan is not None
        self.locals_start, self.frame_base = (frame_plan[0], frame_plan[1]) if frame_plan else (0x30, {})
        # Parameters work the same way in their own area $0080-$00BF: a function's parameters sit above the
        # parameters of everything that can call it, and functions never active together share bytes.
        self.param_base: dict[str, int] = frame_plan[2] if frame_plan and len(frame_plan) > 2 else {}
        self.fn_psize: dict[str, int] = {}                # bytes of parameters per function
        self.param_fn = ""                                # function whose header is being read
        self.param_off = 0
        self.fn_size: dict[str, int] = {}                 # bytes of locals per function
        self.fn_calls: dict[str, set[str]] = {}           # direct calls per function (asm @name counts as a call)
        self.local_off = 0

    # ---- token helpers ----
    def peek(self, offset: int = 0) -> Token | None:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else None

    def consume(self, expected_kind: str | None = None, expected_val: str | None = None) -> Token:
        tok = self.peek()
        if tok is None:
            raise OWSCError("Unexpected end of file")
        if expected_kind and tok.kind != expected_kind:
            raise OWSCError(f"Line {tok.line}: expected {expected_kind}, got {tok.value!r}")
        if expected_val and tok.value != expected_val:
            raise OWSCError(f"Line {tok.line}: expected {expected_val!r}, got {tok.value!r}")
        self.pos += 1
        return tok

    def match(self, kind: str | None = None, val: str | None = None) -> Token | None:
        tok = self.peek()
        if tok is None:
            return None
        if kind and tok.kind != kind:
            return None
        if val and tok.value != val:
            return None
        self.pos += 1
        return tok

    def new_label(self, prefix: str) -> str:
        self.label_seq += 1
        return f"__owsc_{prefix}_{self.label_seq}"

    def emit(self, s: str) -> None:
        self.lines.append(s)

    # ---- jumps (all unconditional jumps use `jra`: short when in range, long otherwise) ----
    def jump_unless(self, cond_mnem: str, target_label: str) -> None:
        """Jump to target_label when the condition `cond_mnem` does NOT hold."""
        skip_lbl = self.new_label("skip")
        self.emit(f"    {cond_mnem} {skip_lbl}")
        self.emit(f"    jra {target_label}")
        self.emit(f"{skip_lbl}:")

    def jump_when(self, cond_mnem: str, target_label: str) -> None:
        self.jump_unless(INV_BRANCH[cond_mnem], target_label)

    emit_far_branch = jump_unless   # old name

    # ---- variables and arrays ----
    def check_free_name(self, name: str, line: int) -> None:
        if name in self.arrays or name in self.funcs or (name in self.vars and not self.vars[name].is_param):
            raise OWSCError(f"Line {line}: duplicate name '{name}'")

    def alloc_var(self, name: str, vtype: str, line: int, is_param: bool = False) -> VarInfo:
        size = 2 if vtype == "u16" else 1
        if is_param:
            addr = 0x80 + self.param_base.get(self.param_fn, 0) + self.param_off
            if self.planned and addr + size > 0xC0:
                raise OWSCError(f"Line {line}: out of Zero-Page parameter space ($0080-$00BF): function "
                                f"'{self.param_fn}' sits above the parameters of its callers and needs more than is left")
            self.param_off += size
            info = VarInfo(name, vtype, addr, is_param=True)
            self.vars[name] = info
            return info

        self.check_free_name(name, line)
        if self.current_fn is not None:               # a local: lives in the shared frame area
            fname = self.current_fn.name
            addr = self.locals_start + self.frame_base.get(fname, 0) + self.local_off
            if self.planned and addr + size > 0x80:
                raise OWSCError(f"Line {line}: out of Zero-Page variable space ($0030-$007F): globals take "
                                f"${self.locals_start - 0x30:02X} bytes and the deepest chain of calls needs more locals "
                                f"than fit (function '{fname}')")
            self.local_off += size
            self.fn_size[fname] = self.local_off
            info = VarInfo(name, vtype, addr, is_param=False)
            self.vars[name] = info
            return info
        if self.next_zp + size > 0x80:
            raise OWSCError(f"Line {line}: out of Zero-Page variable space ($0030-$007F)")
        info = VarInfo(name, vtype, self.next_zp, is_param=False)
        self.next_zp += size
        self.vars[name] = info
        return info

    def alloc_array(self, name: str, length: int, addr: int | None, line: int) -> ArrInfo:
        self.check_free_name(name, line)
        if not 1 <= length <= 256:
            raise OWSCError(f"Line {line}: array '{name}' length {length} must be 1..256 (the index is 8-bit)")
        if addr is None:
            addr = self.next_array
        if addr < 0x0100:
            raise OWSCError(f"Line {line}: array '{name}' at ${addr:04X} is in page 0 (use scalar variables there)")
        if addr < 0x0200 and addr + length > 0x0100:
            raise OWSCError(f"Line {line}: array '{name}' at ${addr:04X} overlaps the stack page ($0100-$01FF)")
        if addr + length > ARRAY_LIMIT:
            raise OWSCError(f"Line {line}: array '{name}' (${addr:04X} + {length}) runs past $7FFF")
        for other in self.arrays.values():
            if not other.is_data and addr < other.base + other.length and other.base < addr + length:
                raise OWSCError(f"Line {line}: array '{name}' overlaps array '{other.name}'")
        self.next_array = max(self.next_array, addr + length)
        info = ArrInfo(name, length, addr)
        self.arrays[name] = info
        return info

    # ---- constants ----
    def parse_int_literal(self, tok: Token) -> int:
        v = tok.value.lstrip("#")
        if v.startswith("$"):
            return int(v[1:], 16)
        if v.lower().startswith("0x"):
            return int(v[2:], 16)
        if v.startswith("%"):
            return int(v[1:], 2)
        if v.lower().startswith("0b"):
            return int(v[2:], 2)
        if v.startswith("'") and v.endswith("'"):
            inner = v[1:-1]
            escapes = {"\\n": 10, "\\r": 13, "\\t": 9, "\\0": 0, "\\\\": 92, "\\'": 39}
            if inner in escapes:
                return escapes[inner]
            if len(inner) == 1:
                return ord(inner)
            raise OWSCError(f"Line {tok.line}: invalid char literal {v}")
        return int(v, 10)

    def eval_const_primary(self) -> int:
        tok = self.consume()
        if tok.kind in ("NUM", "HEX_DOLLAR", "HEX_0X", "BIN_PCT", "BIN_0B", "CHAR"):
            return self.parse_int_literal(tok)
        if tok.kind == "IDENT":
            if tok.value not in self.consts:
                raise OWSCError(f"Line {tok.line}: unknown constant '{tok.value}'")
            return self.consts[tok.value]
        if tok.value == "(":
            val = self.eval_const_expr()
            self.consume("PUNCT", ")")
            return val
        raise OWSCError(f"Line {tok.line}: invalid constant expression at '{tok.value}'")

    def eval_const_expr(self) -> int:
        """Left to right, no precedence (same rule as run-time expressions)."""
        val = self.eval_const_primary()
        while (op_tok := self.peek()) is not None and op_tok.value in EXPR_OPS:
            self.consume()
            rhs = self.eval_const_primary()
            if op_tok.value == "+":
                val += rhs
            elif op_tok.value == "-":
                val -= rhs
            elif op_tok.value == "&":
                val &= rhs
            elif op_tok.value == "|":
                val |= rhs
            elif op_tok.value == "^":
                val ^= rhs
            elif op_tok.value == "<<":
                val <<= rhs
            elif op_tok.value == ">>":
                val >>= rhs
        return val

    def load_imm16_into_p(self, val: int, ptr_reg_hi: str, ptr_reg_lo: str) -> None:
        hi = (val >> 8) & 0xFF
        lo = val & 0xFF
        self.emit(f"    ldi {ptr_reg_hi}, #${hi:02X}")
        self.emit(f"    ldi {ptr_reg_lo}, #${lo:02X}")

    # ---- expressions ----
    def emit_array_addr(self, arr: ArrInfo, idx_reg: str) -> None:
        """Leave the address of arr[idx_reg] in p0 (r0:r1).  Uses r3 as a zero when a carry is possible."""
        if not arr.is_data:
            hi, lo = arr.base >> 8, arr.base & 0xFF
            if lo + arr.length <= 256:               # the whole array sits in one page: no carry
                if lo == 0:
                    self.emit(f"    mov r1, {idx_reg}")
                    self.emit(f"    ldi r0, #${hi:02X}")
                else:
                    self.emit(f"    ldi r0, #${hi:02X}")
                    self.emit(f"    ldi r1, #${lo:02X}")
                    self.emit(f"    add r1, {idx_reg}")
                return
            self.emit(f"    ldi r0, #${hi:02X}")
            self.emit("    ldi r3, #0")
            self.emit(f"    ldi r1, #${lo:02X}")
        else:
            self.emit(f"    ldi r0, #({arr.label} >> 8)")
            self.emit("    ldi r3, #0")
            self.emit(f"    ldi r1, #({arr.label} & $FF)")
        self.emit(f"    add r1, {idx_reg}")
        self.emit("    adc r0, r3")

    def const_operand_value(self) -> int | None:
        """If the next token is a plain constant (literal, or a `const` name that is not shadowed by a variable,
        array or call), return its value without consuming it."""
        tok = self.peek()
        if tok is None:
            return None
        if tok.kind in ("NUM", "HEX_DOLLAR", "HEX_0X", "BIN_PCT", "BIN_0B", "CHAR"):
            return self.parse_int_literal(tok)
        if tok.kind == "IDENT" and tok.value in self.consts and tok.value not in self.vars \
                and tok.value not in self.arrays:
            after = self.peek(1)
            if after is None or after.value != "(":
                return self.consts[tok.value]
        return None

    def compile_expr_u8_into_r4(self) -> None:
        """expr := primary (op primary)*   evaluated left to right, no precedence."""
        self.compile_primary()
        while (op_tok := self.peek()) is not None and op_tok.value in EXPR_OPS:
            op = self.consume().value
            cval = self.const_operand_value()
            if cval is not None:                       # constant right operand: no push/pop, immediate forms
                self.consume()
                v = cval & 0xFF
                if op == "+":
                    self.emit(f"    addi r4, #${v:02X}")
                elif op == "-":
                    self.emit(f"    subi r4, #${v:02X}")
                elif op == "&":
                    self.emit(f"    andi r4, #${v:02X}")
                elif op == "|":
                    self.emit(f"    ori r4, #${v:02X}")
                elif op == "^":
                    self.emit(f"    ldi r5, #${v:02X}")
                    self.emit("    xor r4, r5")
                else:                                  # shift by a constant: written out, no loop
                    if cval >= 8:
                        self.emit("    ldi r4, #0")
                    else:
                        for _ in range(cval):
                            self.emit("    shl r4" if op == "<<" else "    shr r4")
                continue
            self.emit("    push r4")
            self.compile_primary()
            self.emit("    mov r5, r4")
            self.emit("    pop r4")

            if op == "+":
                self.emit("    add r4, r5")
            elif op == "-":
                self.emit("    sub r4, r5")
            elif op == "&":
                self.emit("    and r4, r5")
            elif op == "|":
                self.emit("    or r4, r5")
            elif op == "^":
                self.emit("    xor r4, r5")
            elif op in ("<<", ">>"):
                tag = "shl" if op == "<<" else "shr"
                lbl_lp = self.new_label(tag)
                lbl_dn = self.new_label(tag + "_done")
                self.emit(f"{lbl_lp}:")
                self.emit("    cmpi r5, #0")
                self.emit(f"    beq {lbl_dn}")
                self.emit(f"    {tag} r4")
                self.emit("    subi r5, #1")
                self.emit(f"    bra {lbl_lp}")
                self.emit(f"{lbl_dn}:")

    def compile_primary(self) -> None:
        tok = self.peek()
        if tok is None:
            raise OWSCError("Expected expression")

        if tok.value == "(" and tok.kind == "PUNCT":
            self.consume("PUNCT", "(")
            self.compile_expr_u8_into_r4()
            self.consume("PUNCT", ")")
        elif tok.kind in ("NUM", "HEX_DOLLAR", "HEX_0X", "BIN_PCT", "BIN_0B", "CHAR"):
            self.consume()
            val = self.parse_int_literal(tok) & 0xFF
            self.emit(f"    ldi r4, #${val:02X}")
        elif tok.kind == "IDENT":
            ident = self.consume("IDENT")
            name = ident.value
            if name in self.vars:
                self.emit(f"    ldz r4, ${self.vars[name].zp_addr:02X}")
            elif name in self.arrays:
                arr = self.arrays[name]
                self.consume("PUNCT", "[")
                self.compile_expr_u8_into_r4()
                self.consume("PUNCT", "]")
                self.emit_array_addr(arr, "r4")
                self.emit("    ld r4, [p0 + 0]")
            elif name in self.consts and not (self.peek() and self.peek().value == "("):
                self.emit(f"    ldi r4, #${self.consts[name] & 0xFF:02X}")
            elif self.match("PUNCT", "("):
                self.compile_call(ident)
            else:
                raise OWSCError(f"Line {ident.line}: unknown identifier '{name}'")
        else:
            raise OWSCError(f"Line {tok.line}: unexpected token '{tok.value}' in expression")

    def compile_call(self, ident: Token) -> None:
        """The opening parenthesis is already consumed.  Arguments are evaluated left to right onto the
        stack, then moved into the callee's parameter slots, so a call inside an argument cannot clobber
        an earlier argument."""
        name = ident.value
        if name in ("mmio_read", "mem_read"):
            self.compile_expr_u8_into_r4()
            self.consume("PUNCT", ")")
            self.emit("    mov r1, r4")
            self.emit(f"    ldi r0, #${0x80 if name == 'mmio_read' else 0x00:02X}")
            self.emit("    ld r4, [p0 + 0]")
            return
        if name not in self.funcs:
            raise OWSCError(f"Line {ident.line}: unknown function '{name}'")
        fn_info = self.funcs[name]
        if self.current_fn is not None:
            self.fn_calls.setdefault(self.current_fn.name, set()).add(name)
        nargs = 0
        if not self.match("PUNCT", ")"):
            while True:
                self.compile_expr_u8_into_r4()
                self.emit("    push r4")
                nargs += 1
                if self.match("PUNCT", ")"):
                    break
                self.consume("PUNCT", ",")
        if nargs != len(fn_info.params):
            raise OWSCError(f"Line {ident.line}: '{name}' expects {len(fn_info.params)} args")
        for idx in reversed(range(nargs)):
            self.emit("    pop r4")
            self.emit(f"    stz r4, ${fn_info.params[idx][2].zp_addr:02X}")
        self.emit(f"    ldi r2, #({name} >> 8)")
        self.emit(f"    ldi r3, #({name} & $FF)")
        self.emit("    call p1")

    # ---- conditions ----
    # parse_cond_* build a small tree; leaves already hold their compiled code.  emit_cond then lays the tree
    # out with jumps.  `&&` and `||` short-circuit.
    def paren_is_cond(self) -> bool:
        """At '(' : is this a grouped condition (contains && || ! or a comparison directly inside)?"""
        depth = 0
        i = self.pos
        while i < len(self.tokens):
            t = self.tokens[i]
            if t.kind == "STRING" or t.kind == "ASMRAW":
                pass
            elif t.value == "(":
                depth += 1
            elif t.value == ")":
                depth -= 1
                if depth == 0:
                    return False
            elif depth == 1 and t.value in ("&&", "||", "!") + CMP_OPS:
                return True
            i += 1
        raise OWSCError("Unbalanced parentheses in condition")

    def parse_cond_or(self):
        node = self.parse_cond_and()
        while self.match("OROR"):
            node = ("or", node, self.parse_cond_and())
        return node

    def parse_cond_and(self):
        node = self.parse_cond_not()
        while self.match("ANDAND"):
            node = ("and", node, self.parse_cond_not())
        return node

    def parse_cond_not(self):
        if self.match("PUNCT", "!"):
            return ("not", self.parse_cond_not())
        tok = self.peek()
        if tok is not None and tok.value == "(" and self.paren_is_cond():
            self.consume("PUNCT", "(")
            node = self.parse_cond_or()
            self.consume("PUNCT", ")")
            return node
        return self.parse_cond_leaf()

    def parse_cond_leaf(self):
        saved = self.lines
        self.lines = []
        self.compile_expr_u8_into_r4()
        nxt = self.peek()
        if nxt is not None and nxt.value in CMP_OPS:
            op = self.consume().value
            cval = self.const_operand_value()
            after = self.peek(1)
            if cval is not None and (after is None or after.value not in EXPR_OPS):
                self.consume()
                self.emit(f"    cmpi r4, #${cval & 0xFF:02X}")
            else:
                self.emit("    push r4")
                self.compile_expr_u8_into_r4()
                self.emit("    mov r5, r4")
                self.emit("    pop r4")
                self.emit("    cmp r4, r5")
        else:
            op = "nz"
            self.emit("    cmpi r4, #0")
        code = self.lines
        self.lines = saved
        return ("leaf", code, op)

    def jump_if_false(self, op: str, label: str) -> None:
        if op in ("==", "!=", "<", ">=", "nz"):
            true_br = {"==": "beq", "!=": "bne", "<": "bcc", ">=": "bcs", "nz": "bne"}[op]
            self.jump_unless(true_br, label)
        elif op == ">":          # true when C=1 and Z=0
            self.jump_unless("bcs", label)
            self.jump_unless("bne", label)
        elif op == "<=":         # false only when C=1 and Z=0
            ok = self.new_label("le_ok")
            self.emit(f"    bcc {ok}")
            self.emit(f"    beq {ok}")
            self.emit(f"    jra {label}")
            self.emit(f"{ok}:")

    def jump_if_true(self, op: str, label: str) -> None:
        if op in ("==", "!=", "<", ">=", "nz"):
            true_br = {"==": "beq", "!=": "bne", "<": "bcc", ">=": "bcs", "nz": "bne"}[op]
            self.jump_when(true_br, label)
        elif op == ">":          # true when C=1 and Z=0
            no = self.new_label("gt_no")
            self.emit(f"    bcc {no}")
            self.emit(f"    beq {no}")
            self.emit(f"    jra {label}")
            self.emit(f"{no}:")
        elif op == "<=":         # true when C=0 or Z=1
            self.jump_when("bcc", label)
            self.jump_when("beq", label)

    def emit_cond(self, node, true_t: str | None, false_t: str | None) -> None:
        """Lay out a condition tree.  A target of None means "fall through" for that outcome."""
        kind = node[0]
        if kind == "leaf":
            self.lines.extend(node[1])
            op = node[2]
            if true_t is None:
                self.jump_if_false(op, false_t)
            elif false_t is None:
                self.jump_if_true(op, true_t)
            else:
                self.jump_if_true(op, true_t)
                self.emit(f"    jra {false_t}")
        elif kind == "not":
            self.emit_cond(node[1], false_t, true_t)
        elif kind == "and":
            if false_t is not None:
                self.emit_cond(node[1], None, false_t)
                self.emit_cond(node[2], true_t, false_t)
            else:
                skip = self.new_label("and_f")
                self.emit_cond(node[1], None, skip)
                self.emit_cond(node[2], true_t, None)
                self.emit(f"{skip}:")
        elif kind == "or":
            if true_t is not None:
                self.emit_cond(node[1], true_t, None)
                self.emit_cond(node[2], true_t, false_t)
            else:
                skip = self.new_label("or_t")
                self.emit_cond(node[1], skip, None)
                self.emit_cond(node[2], None, false_t)
                self.emit(f"{skip}:")

    def compile_condition_jump_if_false(self, false_label: str) -> None:
        node = self.parse_cond_or()
        self.emit_cond(node, None, false_label)

    # ---- asm blocks ----
    def subst_asm_names(self, code: str, line: int) -> str:
        def repl(m: re.Match) -> str:
            name, plus = m.group(1), int(m.group(2) or 0)
            if name in self.vars:
                return f"${self.vars[name].zp_addr + plus:02X}"
            if name in self.arrays:
                arr = self.arrays[name]
                return f"${arr.base + plus:04X}" if not arr.is_data else (f"{arr.label}+{plus}" if plus else arr.label)
            if name in self.consts:
                return f"${self.consts[name] + plus:X}"
            if name in self.funcs:
                if self.current_fn is not None:
                    self.fn_calls.setdefault(self.current_fn.name, set()).add(name)
                return f"{name}+{plus}" if plus else name
            raise OWSCError(f"Line {line}: unknown name '@{name}' in asm block")

        return re.sub(r"@([A-Za-z_][A-Za-z0-9_]*)(?:\+(\d+))?", repl, code)

    def asm_lines(self, asm_tok: Token) -> list[str]:
        out_lines: list[str] = []
        for raw_line in asm_tok.value.splitlines():
            code_part = strip_asm_comment(raw_line).strip()
            if code_part:
                out_lines.append(f"    {self.subst_asm_names(code_part, asm_tok.line)}")
        return out_lines

    # ---- statements ----
    def parse_block(self) -> None:
        self.consume("PUNCT", "{")
        while (tok := self.peek()) is not None and tok.value != "}":
            self.parse_statement()
        self.consume("PUNCT", "}")

    def parse_statement(self) -> None:
        tok = self.peek()
        if tok is None:
            raise OWSCError("Unexpected end of file in statement")

        if tok.kind == "IDENT" and tok.value == "let":
            self.consume("IDENT", "let")
            name_tok = self.consume("IDENT")
            self.consume("PUNCT", ":")
            type_tok = self.consume("IDENT")
            if type_tok.value not in ("u8", "i8", "u16"):
                raise OWSCError(f"Line {type_tok.line}: unsupported type '{type_tok.value}'")
            if self.match("PUNCT", "["):
                if type_tok.value == "u16":
                    raise OWSCError(f"Line {type_tok.line}: arrays of u16 are not supported")
                length = self.eval_const_expr()
                self.consume("PUNCT", "]")
                addr = self.eval_const_expr() if self.match("PUNCT", "@") else None
                self.alloc_array(name_tok.value, length, addr, name_tok.line)
                self.match("PUNCT", ";")
                return
            vinfo = self.alloc_var(name_tok.value, type_tok.value, name_tok.line)
            if self.match("PUNCT", "="):
                self.compile_expr_u8_into_r4()
                self.emit(f"    stz r4, ${vinfo.zp_addr:02X}")
            self.match("PUNCT", ";")
            return

        if tok.kind == "IDENT" and tok.value == "asm":
            self.consume("IDENT", "asm")
            raw = self.consume("ASMRAW")
            self.lines.extend(self.asm_lines(raw))
            self.match("PUNCT", ";")
            return

        if tok.kind == "IDENT" and tok.value == "if":
            self.consume("IDENT", "if")
            lbl_else = self.new_label("else")
            lbl_end = self.new_label("endif")
            self.compile_condition_jump_if_false(lbl_else)
            self.parse_block()
            if self.match("IDENT", "else"):
                self.emit(f"    jra {lbl_end}")
                self.emit(f"{lbl_else}:")
                nxt = self.peek()
                if nxt is not None and nxt.kind == "IDENT" and nxt.value == "if":
                    self.parse_statement()            # else if
                else:
                    self.parse_block()
                self.emit(f"{lbl_end}:")
            else:
                self.emit(f"{lbl_else}:")
            return

        if tok.kind == "IDENT" and tok.value == "while":
            self.consume("IDENT", "while")
            lbl_top = self.new_label("while")
            lbl_exit = self.new_label("endwhile")
            self.emit(f"{lbl_top}:")
            self.compile_condition_jump_if_false(lbl_exit)
            self.loop_stack.append((lbl_top, lbl_exit))
            self.parse_block()
            self.loop_stack.pop()
            self.emit(f"    jra {lbl_top}")
            self.emit(f"{lbl_exit}:")
            return

        if tok.kind == "IDENT" and tok.value in ("break", "continue"):
            self.consume("IDENT")
            if not self.loop_stack:
                raise OWSCError(f"Line {tok.line}: '{tok.value}' outside a while loop")
            cont_lbl, brk_lbl = self.loop_stack[-1]
            self.match("PUNCT", ";")
            self.emit(f"    jra {brk_lbl if tok.value == 'break' else cont_lbl}")
            return

        if tok.kind == "IDENT" and tok.value == "return":
            self.consume("IDENT", "return")
            if self.peek() and self.peek().value not in ("}", ";"):
                self.compile_expr_u8_into_r4()
            self.match("PUNCT", ";")
            self.emit("    ret" if self.current_fn is not None else "    wai")
            return

        if tok.kind == "IDENT" and tok.value in ("mmio_write", "mem_write") and self.peek(1) and self.peek(1).value == "(":
            fn_name = self.consume("IDENT").value
            self.consume("PUNCT", "(")
            addr_val = self.eval_const_expr()
            self.consume("PUNCT", ",")
            self.compile_expr_u8_into_r4()
            self.consume("PUNCT", ")")
            self.match("PUNCT", ";")
            if fn_name == "mmio_write":
                self.load_imm16_into_p(0x8000 | (addr_val & 0xFF), "r0", "r1")
            else:
                self.load_imm16_into_p(addr_val & 0xFFFF, "r0", "r1")
            self.emit("    st r4, [p0 + 0]")
            return

        assign_ops = ("=", "+=", "-=", "&=", "|=", "^=")

        if tok.kind == "IDENT" and tok.value in self.arrays and self.peek(1) and self.peek(1).value == "[":
            arr = self.arrays[self.consume("IDENT").value]
            if arr.is_data:
                raise OWSCError(f"Line {tok.line}: '{arr.name}' is read-only ROM data")
            self.consume("PUNCT", "[")
            self.compile_expr_u8_into_r4()
            self.consume("PUNCT", "]")
            op_tok = self.peek()
            if op_tok is None or op_tok.value not in assign_ops:
                raise OWSCError(f"Line {tok.line}: expected an assignment after '{arr.name}[...]'")
            op = self.consume().value
            self.emit("    push r4")                    # index
            self.compile_expr_u8_into_r4()              # value in r4
            self.match("PUNCT", ";")
            self.emit("    pop r5")                     # index
            self.emit_array_addr(arr, "r5")
            if op == "=":
                self.emit("    st r4, [p0 + 0]")
            else:
                self.emit("    mov r2, r4")
                self.emit("    ld r4, [p0 + 0]")
                self.emit({"+=": "    add r4, r2", "-=": "    sub r4, r2", "&=": "    and r4, r2",
                           "|=": "    or r4, r2", "^=": "    xor r4, r2"}[op])
                self.emit("    st r4, [p0 + 0]")
            return

        if tok.kind == "IDENT" and tok.value in self.vars and self.peek(1) and self.peek(1).value in assign_ops:
            vinfo = self.vars[self.consume("IDENT").value]
            op = self.consume().value
            self.compile_expr_u8_into_r4()
            self.match("PUNCT", ";")
            if op == "=":
                self.emit(f"    stz r4, ${vinfo.zp_addr:02X}")
            else:
                self.emit("    mov r5, r4")
                self.emit(f"    ldz r4, ${vinfo.zp_addr:02X}")
                if op == "+=":
                    self.emit("    add r4, r5")
                elif op == "-=":
                    self.emit("    sub r4, r5")
                elif op == "&=":
                    self.emit("    and r4, r5")
                elif op == "|=":
                    self.emit("    or r4, r5")
                elif op == "^=":
                    self.emit("    xor r4, r5")
                self.emit(f"    stz r4, ${vinfo.zp_addr:02X}")
            return

        self.compile_expr_u8_into_r4()
        self.match("PUNCT", ";")

    # ---- top level ----
    def parse_data_decl(self) -> None:
        self.consume("IDENT", "data")
        name_tok = self.consume("IDENT")
        name = name_tok.value
        self.check_free_name(name, name_tok.line)
        self.consume("PUNCT", "=")
        label = f"__d_{name}"
        values: list[int] | None = None
        incbin: str | None = None
        nxt = self.peek()
        if nxt is not None and nxt.kind == "STRING":
            text = self.consume("STRING").value[1:-1]
            esc = {"n": 10, "r": 13, "t": 9, "0": 0, "\\": 92, '"': 34}
            values, i = [], 0
            while i < len(text):
                if text[i] == "\\" and i + 1 < len(text) and text[i + 1] in esc:
                    values.append(esc[text[i + 1]])
                    i += 2
                else:
                    values.append(ord(text[i]) & 0xFF)
                    i += 1
        elif nxt is not None and nxt.kind == "IDENT" and nxt.value == "incbin":
            self.consume("IDENT", "incbin")
            self.consume("PUNCT", "(")
            incbin = self.consume("STRING").value[1:-1]
            self.consume("PUNCT", ")")
        else:
            self.consume("PUNCT", "[")
            values = []
            while not self.match("PUNCT", "]"):
                v = self.eval_const_expr()
                if not 0 <= v <= 255:
                    raise OWSCError(f"Line {name_tok.line}: data value {v} is not a byte (0..255)")
                values.append(v)
                if not self.match("PUNCT", ","):
                    self.consume("PUNCT", "]")
                    break
        self.match("PUNCT", ";")
        self.data_lines.append(f"{label}:")
        if incbin is not None:
            self.data_lines.append(f'    .incbin "{incbin}"')
            length = 256
        else:
            if not values:
                raise OWSCError(f"Line {name_tok.line}: data '{name}' is empty")
            if len(values) > 256:
                raise OWSCError(f"Line {name_tok.line}: data '{name}' has {len(values)} bytes; the index is 8-bit (max 256)")
            for i in range(0, len(values), 16):
                self.data_lines.append("    .byte " + ", ".join(f"${v:02X}" for v in values[i : i + 16]))
            length = len(values)
            self.consts[f"{name}_len"] = length
        self.arrays[name] = ArrInfo(name, length, None, label)

    def plan_frames(self, sizes: dict[str, int] | None = None) -> dict[str, int]:
        """After pass 1: where each function's locals (or, given `fn_psize`, its parameters) start, relative to their
        area.  A function's frame sits above the frames of all its callers (direct and indirect), so a callee never
        overwrites a caller's locals or parameters."""
        sizes = self.fn_size if sizes is None else sizes
        base = {f: 0 for f in self.funcs}
        edges = [(c, f) for c, callees in self.fn_calls.items() for f in callees if f != c and f in base]
        for _ in range(len(base) + 1):
            changed = False
            for c, f in edges:
                need = base.get(c, 0) + sizes.get(c, 0)
                if need > base[f]:
                    base[f] = need
                    changed = True
            if not changed:
                return base
        raise OWSCError("functions call each other in a loop (recursion is not supported)")

    def compile_program(self) -> str:
        body_lines: list[str] = []
        fn_chunks: list[str] = []

        self.emit(f".org ${self.base_addr:04X}")
        self.emit("owsc_entry:")
        self.emit("    cli")
        self.emit("    ldi r7, #$FF")

        while self.peek() is not None:
            tok = self.peek()
            assert tok is not None
            if tok.kind == "IDENT" and tok.value == "const":
                self.consume("IDENT", "const")
                cname = self.consume("IDENT").value
                self.consume("PUNCT", "=")
                cval = self.eval_const_expr()
                self.match("PUNCT", ";")
                self.consts[cname] = cval
            elif tok.kind == "IDENT" and tok.value == "data":
                self.parse_data_decl()
            elif tok.kind == "IDENT" and tok.value == "fn":
                self.consume("IDENT", "fn")
                fname = self.consume("IDENT").value
                self.consume("PUNCT", "(")

                saved_vars = dict(self.vars)
                params: list[tuple[str, str, VarInfo]] = []
                self.param_fn = fname
                self.param_off = 0
                if not self.match("PUNCT", ")"):
                    while True:
                        pname_tok = self.consume("IDENT")
                        self.consume("PUNCT", ":")
                        ptype_tok = self.consume("IDENT")
                        pvar = self.alloc_var(pname_tok.value, ptype_tok.value, pname_tok.line, is_param=True)
                        params.append((pname_tok.value, ptype_tok.value, pvar))
                        if self.match("PUNCT", ")"):
                            break
                        self.consume("PUNCT", ",")

                self.fn_psize[fname] = self.param_off
                ret_type: str | None = None
                if self.match("ARROW"):
                    ret_type = self.consume("IDENT").value

                finfo = FnInfo(fname, params, ret_type)
                self.funcs[fname] = finfo

                saved_lines = self.lines
                param_summary = ", ".join(f"{n}=${v.zp_addr:02X}" for n, _, v in params)
                self.lines = [f"{fname}: ; params: {param_summary}" if param_summary else f"{fname}:"]
                self.current_fn = finfo
                self.local_off = 0
                self.fn_size[fname] = 0
                self.parse_block()
                self.emit("    ret")
                self.current_fn = None
                fn_chunks.extend(self.lines)
                self.lines = saved_lines
                self.vars = saved_vars
            else:
                saved_lines = self.lines
                self.lines = body_lines
                self.parse_statement()
                self.lines = saved_lines

        self.lines.extend(body_lines)
        if "main" in self.funcs:
            self.emit("    ldi r2, #(main >> 8)")
            self.emit("    ldi r3, #(main & $FF)")
            self.emit("    call p1")
        self.emit("    wai")
        self.emit("")
        self.lines.extend(fn_chunks)
        self.emit("")
        self.lines.extend(self.data_lines)
        self.emit("")
        self.emit(".org $FFFE")
        self.emit(".word owsc_entry")
        self.lines_text = "\n".join(self.lines) + "\n"
        return self.lines_text


INCLUDE_RE = re.compile(r'^\s*include\s+"([^"\n]*)"\s*;?\s*(//.*)?$')
MAX_INCLUDE_DEPTH = 16


def expand_includes(source: str, path: Path | None = None) -> tuple[str, list[tuple[str, int]]]:
    """Paste every `include "file";` line (alone on its line) with that file's text.

    Paths are relative to the file that contains the include.  Each file is pasted once, the first time it is
    met, so two files may both include a shared third one and cycles end by themselves.  Returns the combined
    text and, for every line of it, (file name, line number in that file), so errors can name the right file.
    """
    out: list[str] = []
    origin: list[tuple[str, int]] = []
    seen: set[Path] = set()
    main_name = path.name if path else "<source>"
    if path:
        seen.add(path.resolve())

    def walk(text: str, name: str, here: Path | None, depth: int) -> None:
        in_block = False
        for n, line in enumerate(text.split("\n"), 1):
            m = None if in_block else INCLUDE_RE.match(line)
            if m:
                if here is None:
                    raise OWSCError(f"Line {n}: include needs a source file on disk to find '{m.group(1)}' from")
                target = (here / m.group(1)).resolve()
                if not target.is_file():
                    raise OWSCError(f"{name} line {n}: include file not found: {m.group(1)}")
                if target in seen:
                    continue
                if depth >= MAX_INCLUDE_DEPTH:
                    raise OWSCError(f"{name} line {n}: includes nested more than {MAX_INCLUDE_DEPTH} deep")
                seen.add(target)
                walk(target.read_text(encoding="utf-8"), target.name, target.parent, depth + 1)
                continue
            out.append(line)
            origin.append((name, n))
            # crude block-comment tracking so an `include` inside /* ... */ is left alone
            i = 0
            while i < len(line):
                if not in_block and line.startswith("/*", i):
                    in_block = True; i += 2
                elif in_block and line.startswith("*/", i):
                    in_block = False; i += 2
                else:
                    i += 1

    walk(source, main_name, path.resolve().parent if path else None, 0)
    return "\n".join(out), origin


def _name_the_file(err: OWSCError, origin: list[tuple[str, int]], main_name: str) -> OWSCError:
    """'Line 120: ...' counts lines of the pasted-together text; say which file and line it really is."""
    m = re.match(r"Line (\d+)(.*)", str(err), re.S)
    if not m or not (1 <= int(m.group(1)) <= len(origin)):
        return err
    name, n = origin[int(m.group(1)) - 1]
    if name == main_name:
        return OWSCError(f"Line {n}{m.group(2)}")
    return OWSCError(f"Line {n} of {name}{m.group(2)}")


def compile_program_ex(source: str, base_addr: int = 0xC000, path: Path | None = None) -> tuple[str, "Compiler"]:
    """Compile; returns the OWFC text and the Compiler (for the symbol map)."""
    text, origin = expand_includes(source, path)
    try:
        tokens = tokenize(text)
        first = Compiler(text, tokens, base_addr=base_addr)       # pass 1: measure the frames
        first.compile_program()
        if not any(first.fn_size.values()) and not any(first.fn_psize.values()):
            return first.lines_text, first
        plan = (first.next_zp, first.plan_frames(), first.plan_frames(first.fn_psize))
        comp = Compiler(text, tokens, base_addr=base_addr, frame_plan=plan)
        comp.compile_program()
        return comp.lines_text, comp
    except OWSCError as e:
        raise _name_the_file(e, origin, path.name if path else "<source>") from None


def compile_owsc(source: str, base_addr: int = 0xC000, path: Path | None = None) -> str:
    return compile_program_ex(source, base_addr, path)[0]


def symbol_map(comp: "Compiler") -> dict:
    """Global variables (zero page), arrays and data tables, for test harnesses."""
    return {
        "vars": {n: v.zp_addr for n, v in comp.vars.items() if not v.is_param},
        "arrays": {n: {"addr": a.base, "len": a.length} for n, a in comp.arrays.items() if not a.is_data},
        "data": {n: {"label": a.label, "len": a.length} for n, a in comp.arrays.items() if a.is_data},
        "funcs": sorted(comp.funcs),
        "param_space": {"frames": {f: {"base": 0x80 + comp.param_base.get(f, 0), "size": comp.fn_psize.get(f, 0)}
                                   for f in sorted(comp.funcs)},
                        "top": max([0x80] + [0x80 + comp.param_base.get(f, 0) + comp.fn_psize.get(f, 0) for f in comp.funcs])},
        "zero_page": {"globals_end": comp.locals_start, "frames": {f: {"base": comp.locals_start + comp.frame_base.get(f, 0),
                                                                    "size": comp.fn_size.get(f, 0)} for f in sorted(comp.funcs)},
                      "top": max([comp.locals_start] + [comp.locals_start + comp.frame_base.get(f, 0) + comp.fn_size.get(f, 0)
                                                        for f in comp.funcs])},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile OWSC (.owsc) source to OWFC (.owfc) or .bin ROM")
    parser.add_argument("input", type=Path, help="Input .owsc source file")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output .owfc or .bin path")
    parser.add_argument("--bin", action="store_true", help="Assemble output directly into a binary .bin ROM")
    parser.add_argument("--base", type=lambda s: int(s, 0), default=0xC000, help="Base ROM address (default $C000)")
    parser.add_argument("--map", type=Path, default=None, help="also write the global symbol map (variables, arrays, data) as JSON")
    args = parser.parse_args()

    src = args.input.read_text(encoding="utf-8")
    try:
        owfc_text, comp = compile_program_ex(src, base_addr=args.base, path=args.input)
    except OWSCError as e:
        raise SystemExit(f"{args.input.name}: {e}")
    if args.map:
        import json
        args.map.parent.mkdir(parents=True, exist_ok=True)
        args.map.write_text(json.dumps(symbol_map(comp), indent=1), encoding="utf-8")

    if args.bin:
        if assemble_owfc is None:
            raise OWSCError("Could not import assemble() from asm/owfc.py")
        rom_bytes = assemble_owfc(owfc_text, base_addr=args.base, base_dir=args.input.resolve().parent)
        out_path = args.output or args.input.with_suffix(".bin")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(rom_bytes)
        print(f"Compiled & assembled {len(rom_bytes)} bytes -> {out_path}")
    else:
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(owfc_text, encoding="utf-8")
            print(f"Compiled OWSC -> {args.output}")
        else:
            print(owfc_text)


if __name__ == "__main__":
    main()