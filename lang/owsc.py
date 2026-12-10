#!/usr/bin/env python3
"""OWSC 1.0 (Ostie Works Script Code) compiler, lowering to OWFC assembly (and optionally a .bin).

The language is described in docs/OWSC_REFERENCE.md.  In short:
  let x: u8 = 5;   let p: *u8 = &buf;   let w: u16;   let a: u16[300];   let s: Card @ $0200;
  types u8 i8 u16 i16, pointers *T, structs, arrays of up to 32,768 elements (the index is u16 past 256)
  data t = [1, 2];  data w: u16 = [1000, &t];  data msgs: *u8 = ["HELLO", "BYE"];  "text" is a pointer
  const K = 3 * 4;  struct Card { rank: u8, suit: u8 }  fn f(a: u8) -> u16 { ... }  (forward calls are fine)
  extern fn sys_launch(src: u8 in r4, base: u8 in r5) -> u8 @ $C038;    import "kit.owsc" as kit;  kit.draw()
  if / else if / else, while, for i in 0..n, for i in 0..=255, loop, break, continue, return, asm { ... @name ... }
  operators, highest first: unary - ~ ! & *, as, * / %, + -, << >>, &, ^, |, == != < <= > >=, &&, ||
Code generation: an 8-bit value lives in r4, a 16-bit one in r4 (low) and r5 (high).  Temporaries and call
arguments go on the CPU stack.  r0:r1 (p0) is the address register, r2:r3 (p1) holds the right operand of 16-bit
operations, calls and long jumps.  Multiply, divide and modulo are small library routines added when used.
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

VERSION = "1.0"


class OWSCError(Exception):
    pass


TOKEN_SPEC = [
    ("BLOCKCOMMENT", r"/\*[\s\S]*?\*/"),
    ("COMMENT", r"//[^\n]*"),
    ("WS", r"[ \t\r\n]+"),
    ("STRING", r'"(?:[^"\\\n]|\\.)*"'),
    ("ARROW", r"->"),
    ("SHLEQ", r"<<="),
    ("SHREQ", r">>="),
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
    ("MULEQ", r"\*="),
    ("DIVEQ", r"/="),
    ("MODEQ", r"%="),
    ("SHL", r"<<"),
    ("SHR", r">>"),
    ("DOTDOTEQ", r"\.\.="),
    ("DOTDOT", r"\.\."),
    ("CHAR", r"'([^'\\]|\\.)'"),
    ("HEX_DOLLAR", r"#?\$[0-9A-Fa-f]+"),
    ("HEX_0X", r"#?0[xX][0-9A-Fa-f]+"),
    ("BIN_PCT", r"#?%[01]+"),
    ("BIN_0B", r"#?0[bB][01]+"),
    ("NUM", r"#?[0-9]+"),
    ("IDENT", r"[A-Za-z_][A-Za-z0-9_]*"),
    ("PUNCT", r"[\{\}\(\)\[\],:;+\-*/%&|^~<>!=#@.]"),
]

MASTER_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKEN_SPEC))
NUM_KINDS = ("NUM", "HEX_DOLLAR", "HEX_0X", "BIN_PCT", "BIN_0B", "CHAR")

CMP_OPS = ("==", "!=", "<", "<=", ">", ">=")
ARITH_OPS = ("+", "-", "&", "|", "^", "<<", ">>", "*", "/", "%")
LOWSAFE_OPS = ("+", "-", "&", "|", "^", "*", "<<")      # the low byte of the result needs only the low bytes
RUNTIME_OPS = ("*", "/", "%")
INV_BRANCH = {"beq": "bne", "bne": "beq", "bcc": "bcs", "bcs": "bcc"}
ASSIGN_OPS = {"=": None, "+=": "+", "-=": "-", "&=": "&", "|=": "|", "^=": "^", "*=": "*", "/=": "/", "%=": "%",
              "<<=": "<<", ">>=": ">>"}

# Operator precedence, higher binds tighter.  Bitwise & ^ | bind tighter than comparisons (as in Rust, Go and Python;
# unlike C), so `x & 1 == 0` means `(x & 1) == 0` (decision 44).
PREC = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 3, "<=": 3, ">": 3, ">=": 3, "|": 4, "^": 5, "&": 6,
        "<<": 7, ">>": 7, "+": 8, "-": 8, "*": 9, "/": 9, "%": 9}
# OWSC 0.x: one level for all arithmetic, left to right; comparisons below it.  Kept only so that tools can check
# that a program ported from 0.x means the same thing (legacy=True).
PREC_LEGACY = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 3, "<=": 3, ">": 3, ">=": 3, "|": 4, "^": 4, "&": 4,
               "<<": 4, ">>": 4, "+": 4, "-": 4, "*": 4, "/": 4, "%": 4}

RESERVED = {"let", "fn", "data", "const", "struct", "extern", "import", "include", "if", "else", "while", "for", "in",
            "loop", "break", "continue", "return", "asm", "as", "peek", "poke", "sizeof"}
BUILTIN_FUNCS = ("peek", "poke", "mem_read", "mem_write", "mmio_read", "mmio_write")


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


STR_ESC = {"n": 10, "r": 13, "t": 9, "0": 0, "\\": 92, '"': 34, "'": 39}


def string_bytes(tok: Token) -> list[int]:
    text = tok.value[1:-1]
    out, i = [], 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            if text[i + 1] in STR_ESC:
                out.append(STR_ESC[text[i + 1]])
                i += 2
                continue
            if text[i + 1] == "x" and re.match(r"[0-9A-Fa-f]{2}", text[i + 2 : i + 4]):
                out.append(int(text[i + 2 : i + 4], 16))
                i += 4
                continue
        out.append(ord(text[i]) & 0xFF)
        i += 1
    return out


# ---------------------------------------------------------------------------------------------------------------
# types

class Ty:
    """kind: 'int' (width 1 or 2, signed), 'lit' (an untyped number), 'ptr' (to target), 'struct' (name),
    'arr' (elem, count), 'void'."""

    __slots__ = ("kind", "width", "signed", "target", "name", "elem", "count")

    def __init__(self, kind: str, width: int = 1, signed: bool = False, target: "Ty | None" = None,
                 name: str = "", elem: "Ty | None" = None, count: int = 0) -> None:
        self.kind, self.width, self.signed, self.target = kind, width, signed, target
        self.name, self.elem, self.count = name, elem, count

    def __eq__(self, other) -> bool:
        return isinstance(other, Ty) and str(self) == str(other)

    def __hash__(self) -> int:
        return hash(str(self))

    def __str__(self) -> str:
        if self.kind == "int":
            return ("i" if self.signed else "u") + ("8" if self.width == 1 else "16")
        if self.kind == "ptr":
            return "*" + str(self.target)
        if self.kind == "struct":
            return self.name
        if self.kind == "arr":
            return f"{self.elem}[{self.count}]"
        return self.kind

    @property
    def is_value(self) -> bool:
        return self.kind in ("int", "lit", "ptr")


U8 = Ty("int", 1, False)
I8 = Ty("int", 1, True)
U16 = Ty("int", 2, False)
I16 = Ty("int", 2, True)
LIT = Ty("lit", 1)
VOID = Ty("void", 1)
SCALARS = {"u8": U8, "i8": I8, "u16": U16, "i16": I16}


def ptr_to(t: Ty) -> Ty:
    return Ty("ptr", 2, False, target=t)


class StructInfo:
    def __init__(self, name: str) -> None:
        self.name = name
        self.fields: dict[str, tuple[int, Ty]] = {}
        self.size = 0


class Node:
    """An expression.  k: num var obj str addr index field deref call ext bi un bin cast."""

    def __init__(self, k: str, ty: Ty, line: int, **kw) -> None:
        self.k = k
        self.ty = ty
        self.line = line
        self.__dict__.update(kw)

    def __repr__(self) -> str:
        return f"Node({self.k}, {self.ty}, {dict((a, b) for a, b in self.__dict__.items() if a not in ('k', 'ty', 'line'))})"


def lit_width(v: int) -> int:
    return 1 if -128 <= v <= 255 else 2


def vwidth(t: Ty, node: "Node | None" = None) -> int:
    """How many bytes a value of type t takes in registers."""
    if t.kind == "lit":
        return lit_width(node.value) if node is not None and node.k == "num" else 1
    if t.kind in ("int", "ptr"):
        return t.width
    return 1


class VarInfo:
    """A scalar in zero page (a global, a local, a parameter, or a fixed zero-page address)."""

    def __init__(self, name: str, vtype, zp_addr: int, is_param: bool = False) -> None:
        self.name = name
        self.ty = vtype if isinstance(vtype, Ty) else SCALARS.get(vtype, U8)
        self.vtype = str(self.ty)
        self.zp_addr = zp_addr
        self.is_param = is_param


class ArrInfo:
    """A RAM object (array, struct, or a scalar at a fixed address outside zero page) or a read-only ROM table (`data`,
    addressed through a label).  `length` counts elements; `ty` is the object's type (an 'arr' type for arrays)."""

    def __init__(self, name: str, length: int, base: int | None, label: str | None = None, ty: Ty | None = None,
                 readonly: bool = False) -> None:
        self.name = name
        self.length = length
        self.base = base      # RAM address, or None for ROM data
        self.label = label    # assembler label for ROM data
        self.ty = ty if ty is not None else Ty("arr", elem=U8, count=length)
        self.readonly = readonly or base is None

    @property
    def is_data(self) -> bool:
        return self.base is None

    @property
    def addr_expr(self) -> str:
        return f"${self.base:04X}" if self.base is not None else str(self.label)


class FnInfo:
    def __init__(self, name: str, params: list[tuple[str, str, VarInfo]], ret_type: str | None,
                 ret_ty: Ty | None = None) -> None:
        self.name = name
        self.params = params
        self.ret_type = ret_type
        self.ret_ty = ret_ty if ret_ty is not None else (SCALARS.get(ret_type, U8) if ret_type else None)
        self.place: tuple[int, int] | None = None


class ExternInfo:
    """A routine at a fixed address that takes its arguments in registers (the system ROM's jump table)."""

    def __init__(self, name: str, params: list[tuple[str, Ty, str]], ret_ty: Ty | None, ret_reg: str, addr: int) -> None:
        self.name, self.params, self.ret_ty, self.ret_reg, self.addr = name, params, ret_ty, ret_reg, addr


ARRAY_POOL_START = 0x0200      # auto-placed arrays start here (page 1 is the stack)
ARRAY_LIMIT = 0x8000           # arrays must end below the MMIO page
REG_PAIRS = {"p0": ("r1", "r0"), "p1": ("r3", "r2"), "p2": ("r5", "r4"), "r4": ("r4", "r5")}   # (low, high)


class Compiler:
    def __init__(self, source: str, tokens: list[Token], base_addr: int = 0xC000,
                 frame_plan: tuple | None = None, ram_base: int = ARRAY_POOL_START, legacy: bool = False,
                 fold: bool = True, program: bool = False, zp: tuple[int, int] = (0x30, 0x7F),
                 params: tuple[int, int] = (0x80, 0xBF), base_dir: Path | None = None, prune: bool = False,
                 keep: tuple[str, ...] = ()) -> None:
        self.source = source
        # prune=True: leave out functions nothing reaches (from the start code, main and placed functions), and the
        # strings and data tables only they used, so a program can include a big shared file and pay for what it uses
        self.prune = prune
        self.keep_prefixes = tuple(keep)        # with prune: functions whose names start so are kept (entry points)
        self.tokens = tokens
        self.pos = 0
        self.base_addr = base_addr
        # legacy=True: OWSC 0.x meaning and code (for checking ports); legacy="prec": 0.x code, 1.0 precedence
        self.legacy = bool(legacy)
        self.fold = fold and not legacy
        self.prec = PREC_LEGACY if legacy is True else PREC
        self.legacy_not = legacy is True
        self.program = program
        self.base_dir = base_dir
        self.zp_lo, self.zp_end = zp[0], zp[1] + 1
        self.par_lo, self.par_end = params[0], params[1] + 1
        self.consts: dict[str, int] = dict(MMIO_CONSTANTS)
        self.vars: dict[str, VarInfo] = {}
        self.arrays: dict[str, ArrInfo] = {}
        self.structs: dict[str, StructInfo] = {}
        self.externs: dict[str, ExternInfo] = {}
        self.next_zp = self.zp_lo
        self.next_array = ram_base
        self.funcs: dict[str, FnInfo] = {}
        self.lines: list[str] = []
        self.data_lines: list[str] = []
        self.strings: dict[tuple, str] = {}
        self.runtime: set[str] = set()
        self.loop_stack: list[tuple[str, str]] = []   # (continue label, break label)
        self.label_seq = 0
        self.current_fn: FnInfo | None = None
        # Locals of functions live in a shared zero-page area after the globals: a function's frame starts above
        # the frames of everything that can call it, so functions that are never active together share bytes.
        # Pass 1 (frame_plan is None) only measures; pass 2 gets (start of the locals area, frame base per function).
        self.planned = frame_plan is not None
        self.locals_start, self.frame_base = (frame_plan[0], frame_plan[1]) if frame_plan else (self.zp_lo, {})
        # Parameters work the same way in their own area: a function's parameters sit above the parameters of
        # everything that can call it, and functions never active together share bytes.
        self.param_base: dict[str, int] = frame_plan[2] if frame_plan and len(frame_plan) > 2 else {}
        self.fn_psize: dict[str, int] = {}                # bytes of parameters per function
        self.param_fn = ""                                # function whose header is being read
        self.param_off = 0
        self.fn_size: dict[str, int] = {}                 # bytes of locals per function
        self.fn_calls: dict[str, set[str]] = {}           # direct calls per function (asm @name counts as a call)
        self.local_off = 0
        self.hidden_seq = 0

    # ---- token helpers ----
    def peek(self, offset: int = 0) -> Token | None:
        idx = self.pos + offset
        return self.tokens[idx] if idx < len(self.tokens) else None

    def line(self) -> int:
        t = self.peek() or (self.tokens[-1] if self.tokens else None)
        return t.line if t else 0

    def consume(self, expected_kind: str | None = None, expected_val: str | None = None) -> Token:
        tok = self.peek()
        if tok is None:
            raise OWSCError(f"Line {self.line()}: unexpected end of file")
        if expected_kind and tok.kind != expected_kind:
            what = {"IDENT": "a name", "PUNCT": "punctuation", "STRING": "a string"}.get(expected_kind, expected_kind)
            want = repr(expected_val) if expected_val else what
            raise OWSCError(f"Line {tok.line}: expected {want}, got {tok.value!r}")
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

    def at(self, val: str, offset: int = 0) -> bool:
        t = self.peek(offset)
        return t is not None and t.value == val and t.kind in ("PUNCT", "IDENT", "DOTDOT", "DOTDOTEQ", "ARROW")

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

    # ---- names, variables and objects ----
    def check_free_name(self, name: str, line: int) -> None:
        if name in RESERVED and not (self.legacy and name in ("peek", "poke")):
            raise OWSCError(f"Line {line}: '{name}' is a reserved word in OWSC 1.0 and cannot be used as a name")
        if name in self.arrays or name in self.funcs or name in self.externs or name in self.structs or \
                (name in self.vars and not self.vars[name].is_param):
            raise OWSCError(f"Line {line}: duplicate name '{name}'")

    def alloc_var(self, name: str, vtype, line: int, is_param: bool = False) -> VarInfo:
        ty = vtype if isinstance(vtype, Ty) else SCALARS[vtype]
        size = vwidth(ty)
        if is_param:
            if name in RESERVED:
                raise OWSCError(f"Line {line}: '{name}' is a reserved word in OWSC 1.0 and cannot be used as a name")
            addr = self.par_lo + self.param_base.get(self.param_fn, 0) + self.param_off
            if self.planned and addr + size > self.par_end:
                raise OWSCError(f"Line {line}: out of Zero-Page parameter space (${self.par_lo:04X}-${self.par_end - 1:04X}): "
                                f"function '{self.param_fn}' sits above the parameters of its callers and needs more than is left")
            self.param_off += size
            info = VarInfo(name, ty, addr, is_param=True)
            self.vars[name] = info
            return info

        self.check_free_name(name, line)
        if self.current_fn is not None:               # a local: lives in the shared frame area
            fname = self.current_fn.name
            addr = self.locals_start + self.frame_base.get(fname, 0) + self.local_off
            if self.planned and addr + size > self.zp_end:
                raise OWSCError(f"Line {line}: out of Zero-Page variable space (${self.zp_lo:04X}-${self.zp_end - 1:04X}): globals take "
                                f"${self.locals_start - self.zp_lo:02X} bytes and the deepest chain of calls needs more locals "
                                f"than fit (function '{fname}')")
            self.local_off += size
            self.fn_size[fname] = self.local_off
            info = VarInfo(name, ty, addr, is_param=False)
            self.vars[name] = info
            return info
        if self.next_zp + size > self.zp_end:
            raise OWSCError(f"Line {line}: out of Zero-Page variable space (${self.zp_lo:04X}-${self.zp_end - 1:04X})")
        info = VarInfo(name, ty, self.next_zp, is_param=False)
        self.next_zp += size
        self.vars[name] = info
        return info

    def size_of(self, t: Ty, line: int = 0) -> int:
        if t.kind in ("int", "ptr"):
            return t.width
        if t.kind == "struct":
            return self.structs[t.name].size
        if t.kind == "arr":
            return self.size_of(t.elem, line) * t.count
        raise OWSCError(f"Line {line}: type {t} has no size")

    def alloc_array(self, name: str, length: int, addr: int | None, line: int, ty: Ty | None = None) -> ArrInfo:
        """A RAM object: an array of `length` elements of type ty.elem, or (ty not 'arr') one struct or scalar."""
        self.check_free_name(name, line)
        if ty is None:
            ty = Ty("arr", elem=U8, count=length)
        if ty.kind == "arr" and not 1 <= length <= 32768:
            raise OWSCError(f"Line {line}: array '{name}' length {length} must be 1..32768")
        size = self.size_of(ty, line)
        if addr is None:
            addr = self.next_array
        if addr < 0x0100:
            raise OWSCError(f"Line {line}: array '{name}' at ${addr:04X} is in page 0 (use scalar variables there)")
        if addr < 0x0200 and addr + size > 0x0100:
            raise OWSCError(f"Line {line}: array '{name}' at ${addr:04X} overlaps the stack page ($0100-$01FF)")
        if addr < ARRAY_LIMIT < addr + size or addr + size > 0x10000:
            raise OWSCError(f"Line {line}: array '{name}' (${addr:04X} + {size}) runs past $7FFF")
        if addr < 0x8100 and addr >= 0x8000 and addr + size > 0x8100:
            raise OWSCError(f"Line {line}: '{name}' (${addr:04X} + {size}) runs past the MMIO page")
        for other in self.arrays.values():
            if not other.is_data and addr < other.base + self.size_of(other.ty) and other.base < addr + size:
                raise OWSCError(f"Line {line}: array '{name}' overlaps array '{other.name}'")
        if addr < ARRAY_LIMIT:
            self.next_array = max(self.next_array, addr + size)
        info = ArrInfo(name, length, addr, ty=ty)
        self.arrays[name] = info
        return info

    # ---- types ----
    def parse_type(self) -> Ty:
        tok = self.peek()
        if tok is not None and tok.value == "*" and tok.kind == "PUNCT":
            self.consume()
            return ptr_to(self.parse_type())
        tok = self.consume("IDENT")
        if tok.value in SCALARS:
            return SCALARS[tok.value]
        if tok.value in self.structs:
            return Ty("struct", name=tok.value)
        raise OWSCError(f"Line {tok.line}: unknown type '{tok.value}' (types are u8, i8, u16, i16, *T and struct names)")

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

    def eval_const_expr(self) -> int:
        node = self.parse_expr()
        return self.const_value(node)

    def const_value(self, n: Node) -> int:
        v = self.try_const(n)
        if v is None:
            raise OWSCError(f"Line {n.line}: a constant is needed here (numbers, constants and operators only)")
        return v

    def try_const(self, n: Node) -> int | None:
        if n.k == "num":
            return n.value
        if n.k == "cast":
            v = self.try_const(n.e)
            if v is None:
                return None
            if n.ty.kind == "int":
                m = 0xFF if n.ty.width == 1 else 0xFFFF
                v &= m
                if n.ty.signed and v > m >> 1:
                    v -= m + 1
            return v
        if n.k == "un":
            v = self.try_const(n.e)
            if v is None:
                return None
            return {"-": -v, "~": ~v, "!": int(not v)}[n.op]
        if n.k == "bin":
            a = self.try_const(n.l)
            if a is None:
                return None
            if n.op == "&&" and not a:
                return 0
            if n.op == "||" and a:
                return 1
            b = self.try_const(n.r)
            if b is None:
                return None
            return const_binop(n.op, a, b, n.line)
        return None

    # ---- expressions: parsing ----
    def binop_at(self) -> str | None:
        tok = self.peek()
        if tok is None or tok.kind in ("STRING", "ASMRAW") or tok.kind in NUM_KINDS:
            return None
        v = tok.value
        return v if v in self.prec else None

    def parse_expr(self, min_prec: int = 1) -> Node:
        lhs = self.parse_unary()
        while True:
            op = self.binop_at()
            if op is None or self.prec[op] < min_prec:
                return lhs
            tok = self.consume()
            p = self.prec[op]
            rhs = self.parse_expr(p + 1)
            if op in CMP_OPS and self.binop_at() in CMP_OPS and not self.legacy_not:
                raise OWSCError(f"Line {tok.line}: comparisons cannot be chained (write a < b && b < c)")
            lhs = self.make_bin(op, lhs, rhs, tok.line)

    def parse_unary(self) -> Node:
        """A prefix expression, then any `as T` casts: `-x as u16` is `(-x) as u16`, `&a as u16` is `(&a) as u16`."""
        e = self.parse_prefix()
        while self.at("as"):
            line = self.consume().line
            t = self.parse_type()
            e = self.make_cast(e, t, line)
        return e

    def parse_prefix(self) -> Node:
        tok = self.peek()
        if tok is not None and tok.kind == "PUNCT" and tok.value in ("-", "~", "!", "&", "*"):
            self.consume()
            if tok.value == "!" and self.legacy_not:          # 0.x: `!` applied to a whole comparison
                return self.make_un("!", self.parse_expr(3), tok.line)
            e = self.parse_prefix()
            if tok.value == "&":
                return self.make_addr(e, tok.line)
            if tok.value == "*":
                if e.ty.kind != "ptr":
                    raise OWSCError(f"Line {tok.line}: '*' needs a pointer, got {e.ty}")
                return Node("deref", e.ty.target, tok.line, e=e)
            return self.make_un(tok.value, e, tok.line)
        return self.parse_postfix()

    def make_cast(self, e: Node, t: Ty, line: int) -> Node:
        if not e.ty.is_value:
            raise OWSCError(f"Line {line}: cannot convert {e.ty} to {t}")
        n = Node("cast", t, line, e=e)
        if self.fold and e.k == "num":
            return Node("num", LIT if t.kind != "ptr" else t, line, value=self.const_value(n) if t.kind == "int" else e.value & 0xFFFF)
        return n

    def make_un(self, op: str, e: Node, line: int) -> Node:
        if not e.ty.is_value:
            raise OWSCError(f"Line {line}: '{op}' needs a number, got {e.ty}")
        if op == "!":
            n = Node("un", U8, line, op=op, e=e)
        else:
            n = Node("un", e.ty if e.ty.kind != "ptr" else U16, line, op=op, e=e)
        if self.fold and e.k == "num":
            return Node("num", LIT, line, value=self.const_value(n))
        return n

    def make_addr(self, e: Node, line: int) -> Node:
        if e.k == "var":
            return Node("addr", ptr_to(e.var.ty), line, e=e)
        if e.k == "obj":
            t = e.ty.elem if e.ty.kind == "arr" else e.ty
            return Node("addr", ptr_to(t), line, e=e)
        if e.k in ("index", "field", "deref"):
            t = e.ty.elem if e.ty.kind == "arr" else e.ty
            return Node("addr", ptr_to(t), line, e=e)
        if e.k == "fnref":
            return Node("addr", ptr_to(U8), line, e=e)
        if e.k == "str":
            return e
        raise OWSCError(f"Line {line}: '&' needs a variable, array, element, field or function")

    def scale(self, e: Node, size: int, line: int) -> Node:
        e16 = e if vwidth(e.ty, e) == 2 else Node("cast", I16 if e.ty.signed else U16, line, e=e)
        if size == 1:
            return e16
        return self.make_bin("*", e16, Node("num", LIT, line, value=size), line)

    def make_bin(self, op: str, l: Node, r: Node, line: int) -> Node:
        for side in (l, r):
            if not side.ty.is_value:
                raise OWSCError(f"Line {line}: '{op}' needs numbers, got {side.ty} (index it, take a field, or use &)")
        if op in CMP_OPS or op in ("&&", "||"):
            ty = U8
        elif l.ty.kind == "ptr" and r.ty.kind == "ptr":
            if op != "-":
                raise OWSCError(f"Line {line}: '{op}' cannot combine two pointers")
            n = Node("bin", U16, line, op="-", l=Node("cast", U16, line, e=l), r=Node("cast", U16, line, e=r))
            sz = self.size_of(l.ty.target, line) if l.ty.target.kind != "void" else 1
            return n if sz == 1 else self.make_bin("/", n, Node("num", LIT, line, value=sz), line)
        elif l.ty.kind == "ptr" or r.ty.kind == "ptr":
            p, other = (l, r) if l.ty.kind == "ptr" else (r, l)
            if op not in ("+", "-") or (op == "-" and p is r):
                raise OWSCError(f"Line {line}: a pointer can only have a number added or subtracted")
            sz = self.size_of(p.ty.target, line) if p.ty.target.kind not in ("void",) else 1
            other = self.scale(other, sz, line)
            n = Node("bin", p.ty, line, op=op, l=Node("cast", U16, line, e=p) if False else p, r=other)
            return n
        else:
            lw, rw = vwidth(l.ty, l), vwidth(r.ty, r)
            if l.ty.kind == "lit" and r.ty.kind == "lit":
                ty = LIT if max(lw, rw) == 1 else U16
            else:
                w = max(lw, rw)
                signed = any(s.ty.kind == "int" and s.ty.signed for s in (l, r))
                ty = Ty("int", w, signed)
        n = Node("bin", ty, line, op=op, l=l, r=r)
        if self.fold and l.k == "num" and r.k == "num":
            return Node("num", LIT, line, value=self.const_value(n))
        return n

    def parse_postfix(self) -> Node:
        e = self.parse_primary()
        while True:
            tok = self.peek()
            if tok is None or tok.kind != "PUNCT":
                return e
            if tok.value == "[":
                self.consume()
                idx = self.parse_expr()
                self.consume("PUNCT", "]")
                e = self.make_index(e, idx, tok.line)
            elif tok.value == ".":
                self.consume()
                fname = self.consume("IDENT").value
                e = self.make_field(e, fname, tok.line)
            else:
                return e

    def make_index(self, base: Node, idx: Node, line: int) -> Node:
        if not idx.ty.is_value or idx.ty.kind == "ptr":
            raise OWSCError(f"Line {line}: an index must be a number")
        if base.ty.kind == "arr":
            return Node("index", base.ty.elem, line, base=base, idx=idx)
        if base.ty.kind == "ptr":
            return Node("index", base.ty.target, line, base=base, idx=idx)
        raise OWSCError(f"Line {line}: only arrays, data tables and pointers can be indexed")

    def make_field(self, base: Node, fname: str, line: int) -> Node:
        st = base.ty
        if st.kind == "ptr":
            st = st.target
        if st.kind != "struct":
            raise OWSCError(f"Line {line}: '.{fname}' needs a struct or a pointer to one, got {base.ty}")
        info = self.structs[st.name]
        if fname not in info.fields:
            raise OWSCError(f"Line {line}: struct {st.name} has no field '{fname}' (it has {', '.join(info.fields)})")
        off, fty = info.fields[fname]
        return Node("field", fty, line, base=base, off=off, fname=fname)

    def string_node(self, tok: Token) -> Node:
        data = tuple(string_bytes(tok)) + (0,)
        label = self.strings.get(data)
        if label is None:
            label = f"__str_{len(self.strings)}"
            self.strings[data] = label
        return Node("str", ptr_to(U8), tok.line, label=label)

    def parse_primary(self) -> Node:
        tok = self.peek()
        if tok is None:
            raise OWSCError(f"Line {self.line()}: expected an expression")
        if tok.kind == "PUNCT" and tok.value == "(":
            self.consume()
            e = self.parse_expr()
            self.consume("PUNCT", ")")
            if e.k in ("num",):
                e = Node("num", e.ty, e.line, value=e.value, paren=True)
            return e
        if tok.kind in NUM_KINDS:
            self.consume()
            return Node("num", LIT, tok.line, value=self.parse_int_literal(tok))
        if tok.kind == "STRING":
            self.consume()
            return self.string_node(tok)
        if tok.kind != "IDENT":
            raise OWSCError(f"Line {tok.line}: unexpected '{tok.value}' in an expression")
        name = tok.value
        self.consume()
        if name in self.vars:
            return Node("var", self.vars[name].ty, tok.line, var=self.vars[name])
        if name in self.arrays:
            a = self.arrays[name]
            return Node("obj", a.ty, tok.line, obj=a)
        if name in self.consts and not self.at("("):
            return Node("num", LIT, tok.line, value=self.consts[name], cname=name)
        if name == "sizeof" and self.at("("):
            self.consume()
            t = self.parse_type()
            self.consume("PUNCT", ")")
            return Node("num", LIT, tok.line, value=self.size_of(t, tok.line))
        if name == "len" and self.at("(") and self.peek(1) is not None and self.peek(1).value in self.arrays:
            self.consume()
            a = self.arrays[self.consume("IDENT").value]
            self.consume("PUNCT", ")")
            return Node("num", LIT, tok.line, value=a.length)
        if name in BUILTIN_FUNCS and self.at("(") and not (self.legacy and name in self.funcs):
            self.consume()
            return self.parse_builtin(name, tok.line)
        if name in self.funcs or name in self.externs:
            if not self.at("("):
                return Node("fnref", VOID, tok.line, name=name)
            self.consume()
            return self.parse_call(name, tok.line)
        if self.at("("):
            raise OWSCError(f"Line {tok.line}: unknown function '{name}'")
        raise OWSCError(f"Line {tok.line}: unknown identifier '{name}'")

    def parse_args(self) -> list[Node]:
        args: list[Node] = []
        if not self.match("PUNCT", ")"):
            while True:
                args.append(self.parse_expr())
                if self.match("PUNCT", ")"):
                    break
                self.consume("PUNCT", ",")
        return args

    def parse_builtin(self, name: str, line: int) -> Node:
        if name in ("mem_write", "mmio_write"):         # 0.x form: a constant address
            addr = self.eval_const_expr()
            self.consume("PUNCT", ",")
            v = self.parse_expr()
            self.consume("PUNCT", ")")
            return Node("bi", VOID, line, name=name, addr=addr, args=[v])
        args = self.parse_args()
        want = {"peek": 1, "poke": 2, "mem_read": 1, "mmio_read": 1}[name]
        if len(args) != want:
            raise OWSCError(f"Line {line}: '{name}' takes {want} argument{'s' if want > 1 else ''}")
        return Node("bi", VOID if name == "poke" else U8, line, name=name, args=args)

    def parse_call(self, name: str, line: int) -> Node:
        args = self.parse_args()
        if name in self.externs:
            ex = self.externs[name]
            if len(args) != len(ex.params):
                raise OWSCError(f"Line {line}: '{name}' expects {len(ex.params)} args")
            return Node("ext", ex.ret_ty or VOID, line, ext=ex, args=args)
        fn = self.funcs[name]
        if len(args) != len(fn.params):
            raise OWSCError(f"Line {line}: '{name}' expects {len(fn.params)} args")
        if self.current_fn is not None:
            self.fn_calls.setdefault(self.current_fn.name, set()).add(name)
        else:
            self.fn_calls.setdefault("", set()).add(name)
        return Node("call", fn.ret_ty or U8, line, fn=fn, args=args)

    # ---- expressions: code ----
    def is_imm(self, n: Node) -> bool:
        return n.k == "num" and not (self.legacy and getattr(n, "paren", False))

    def emit_array_addr(self, arr: ArrInfo, idx_reg: str) -> None:
        """Leave the address of arr[idx_reg] in p0 (r0:r1) for a byte array of at most 256 elements.  Uses r3 as a
        zero when a carry is possible."""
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

    def extend(self, t: Ty) -> None:
        """r4 holds an 8-bit value of type t: make r4:r5 the same value in 16 bits."""
        self.emit("    ldi r5, #0")
        if t.kind == "int" and t.signed:
            lbl = self.new_label("sx")
            self.emit("    cmpi r4, #$80")
            self.emit(f"    bcc {lbl}")
            self.emit("    ldi r5, #$FF")
            self.emit(f"{lbl}:")

    def gen(self, n: Node, w: int) -> None:
        """Code that leaves n's value in r4 (w == 1) or r4:r5 (w == 2)."""
        k = n.k
        if k == "num":
            v = n.value & 0xFFFF
            self.emit(f"    ldi r4, #${v & 0xFF:02X}")
            if w == 2:
                self.emit(f"    ldi r5, #${v >> 8:02X}")
            return
        if k == "str" or (k == "addr" and self.static_addr(n.e) is not None):
            e = f"{n.label}" if k == "str" else self.static_addr(n.e)
            self.emit(f"    ldi r4, #(({e}) & $FF)")
            if w == 2:
                self.emit(f"    ldi r5, #(({e}) >> 8)")
            return
        if k == "addr":
            off = self.addr_into_p0(n.e)
            self.emit("    mov r4, r1")
            self.emit("    mov r5, r0")
            if off:
                self.add16_const(off)
            return
        if k == "fnref":
            raise OWSCError(f"Line {n.line}: '{n.name}' is a function: call it with (...) or take its address with &")
        if k in ("var", "obj", "index", "field", "deref"):
            if not n.ty.is_value:
                raise OWSCError(f"Line {n.line}: a {n.ty} cannot be used as a number (index it, take a field, or use &)")
            nw = vwidth(n.ty)
            self.load_lvalue(n, min(nw, w))
            if w == 2 and nw == 1:
                self.extend(n.ty)
            return
        if k == "cast":
            tw = vwidth(n.ty)
            ew = vwidth(n.e.ty, n.e)
            if tw == 1 or ew == 2:
                self.gen(n.e, min(w, tw, ew) if tw == 1 else min(w, ew))
                if w == 2 and tw == 1:
                    self.extend(n.ty)
                return
            self.gen(n.e, 1)                         # widening an 8-bit value
            if w == 2:
                self.extend(n.e.ty)
            return
        if k == "call":
            self.gen_call(n)
            rw = vwidth(n.ty)
            if w == 2 and rw == 1:
                self.extend(n.ty)
            return
        if k == "ext":
            self.gen_ext(n)
            rw = vwidth(n.ty) if n.ty.kind != "void" else 1
            if w == 2 and rw == 1:
                self.extend(n.ty)
            return
        if k == "bi":
            self.gen_builtin(n)
            if w == 2:
                self.emit("    ldi r5, #0")
            return
        if k == "un":
            if n.op == "!":
                self.gen_bool(n, w)
                return
            ew = min(w, vwidth(n.ty, n))
            self.gen(n.e, ew)
            self.emit("    ldi r3, #$FF")
            self.emit("    xor r4, r3")
            if ew == 2:
                self.emit("    xor r5, r3")
            if n.op == "-":
                self.emit("    addi r4, #1")
                if ew == 2:
                    self.emit("    ldi r3, #0")
                    self.emit("    adc r5, r3")
            if w == 2 and ew == 1:
                self.extend(n.ty)
            return
        if k == "bin":
            if n.op in CMP_OPS or n.op in ("&&", "||"):
                self.gen_bool(n, w)
                return
            nw = vwidth(n.ty, n)
            ew = 1 if (w == 1 and n.op in LOWSAFE_OPS) else nw
            self.gen_binop(n, ew)
            if w == 2 and ew == 1:
                self.extend(n.ty)
            return
        raise OWSCError(f"Line {n.line}: cannot compute this expression ({k})")

    def add16_const(self, v: int) -> None:
        v &= 0xFFFF
        self.emit(f"    addi r4, #${v & 0xFF:02X}")
        self.emit(f"    ldi r3, #${v >> 8:02X}")
        self.emit("    adc r5, r3")

    def gen_bool(self, n: Node, w: int) -> None:
        f_lbl = self.new_label("bf")
        e_lbl = self.new_label("be")
        self.emit_cond(n, None, f_lbl)
        self.emit("    ldi r4, #1")
        self.emit(f"    bra {e_lbl}")
        self.emit(f"{f_lbl}:")
        self.emit("    ldi r4, #0")
        self.emit(f"{e_lbl}:")
        if w == 2:
            self.emit("    ldi r5, #0")

    def call_runtime(self, name: str) -> None:
        self.runtime.add(name)
        self.emit(f"    ldi r0, #({name} >> 8)")
        self.emit(f"    ldi r1, #({name} & $FF)")
        self.emit("    call p0")

    def gen_binop(self, n: Node, w: int) -> None:
        """n.l op n.r at width w into r4 / r4:r5."""
        op, l, r = n.op, n.l, n.r
        signed = n.ty.kind == "int" and n.ty.signed
        if op in ("<<", ">>"):
            self.gen(l, w)
            if self.is_imm(r):
                self.shift_const(op, r.value, w, signed)
                return
            if w == 1:
                self.emit("    push r4")
                self.gen(r, 1)
                self.emit("    mov r5, r4")
                self.emit("    pop r4")
            else:
                self.emit("    push r4")
                self.emit("    push r5")
                self.gen(r, 1)
                self.emit("    mov r3, r4")
                self.emit("    pop r5")
                self.emit("    pop r4")
            self.apply_op(op, w, signed)
            return
        if self.is_imm(r):
            self.gen(l, w)
            self.op_const(op, r.value, w, signed)
            return
        self.gen(l, w)
        if w == 1:
            self.emit("    push r4")
            self.gen(r, 1)
            self.emit("    mov r5, r4")
            self.emit("    pop r4")
        else:
            self.emit("    push r4")
            self.emit("    push r5")
            self.gen(r, 2)
            self.emit("    mov r3, r4")
            self.emit("    mov r2, r5")
            self.emit("    pop r5")
            self.emit("    pop r4")
        self.apply_op(op, w, signed)

    def apply_op(self, op: str, w: int, signed: bool) -> None:
        """r4 (or r4:r5) = r4 op r5 (8-bit), or r4:r5 op r3(low):r2(high) (16-bit; a shift count is r3)."""
        if w == 1:
            simple = {"+": "add", "-": "sub", "&": "and", "|": "or", "^": "xor"}
            if op in simple:
                self.emit(f"    {simple[op]} r4, r5")
            elif op in ("<<", ">>"):
                tag = "shl" if op == "<<" else ("sar" if signed else "shr")
                lbl_lp = self.new_label(tag)
                lbl_dn = self.new_label(tag + "_done")
                self.emit(f"{lbl_lp}:")
                self.emit("    cmpi r5, #0")
                self.emit(f"    beq {lbl_dn}")
                self.shift1(op, 1, signed)
                self.emit("    subi r5, #1")
                self.emit(f"    bra {lbl_lp}")
                self.emit(f"{lbl_dn}:")
            elif op == "*":
                self.call_runtime("__owsc_mul8")
            elif op in ("/", "%"):
                self.call_runtime("__owsc_divs8" if signed else "__owsc_divu8")
                if op == "%":
                    self.emit("    mov r4, r5")
            return
        lo_hi = {"+": ("add", "adc"), "-": ("sub", "sbc"), "&": ("and", "and"), "|": ("or", "or"), "^": ("xor", "xor")}
        if op in lo_hi:
            a, b = lo_hi[op]
            self.emit(f"    {a} r4, r3")
            self.emit(f"    {b} r5, r2")
        elif op in ("<<", ">>"):
            lbl_lp = self.new_label("shift16")
            lbl_dn = self.new_label("shift16_done")
            self.emit(f"{lbl_lp}:")
            self.emit("    cmpi r3, #0")
            self.emit(f"    beq {lbl_dn}")
            self.shift1(op, 2, signed)
            self.emit("    subi r3, #1")
            self.emit(f"    bra {lbl_lp}")
            self.emit(f"{lbl_dn}:")
        elif op == "*":
            self.call_runtime("__owsc_mul16")
        elif op in ("/", "%"):
            self.call_runtime("__owsc_divs16" if signed else "__owsc_divu16")
            if op == "%":
                self.emit("    mov r4, r1")
                self.emit("    mov r5, r0")

    def shift1(self, op: str, w: int, signed: bool) -> None:
        if op == "<<":
            self.emit("    shl r4")
            if w == 2:
                self.emit("    rol r5")
            return
        hi = "r5" if w == 2 else "r4"
        if signed:
            self.emit(f"    mov r2, {hi}")
            self.emit("    shl r2")
            self.emit(f"    ror {hi}")
        else:
            self.emit(f"    shr {hi}")
        if w == 2:
            self.emit("    ror r4")

    def shift_const(self, op: str, c: int, w: int, signed: bool) -> None:
        bits = 8 * w
        if c >= bits:
            if op == ">>" and signed:
                for _ in range(bits - 1):
                    self.shift1(op, w, True)
                return
            self.emit("    ldi r4, #0")
            if w == 2:
                self.emit("    ldi r5, #0")
            return
        if w == 2 and c >= 8 and not (op == ">>" and signed):
            if op == "<<":
                self.emit("    mov r5, r4")
                self.emit("    ldi r4, #0")
            else:
                self.emit("    mov r4, r5")
                self.emit("    ldi r5, #0")
            c -= 8
            for _ in range(c):
                if op == "<<":
                    self.emit("    shl r5")
                else:
                    self.emit("    shr r4")
            return
        for _ in range(c):
            self.shift1(op, w, signed)

    def op_const(self, op: str, c: int, w: int, signed: bool) -> None:
        v = c & 0xFFFF
        lo, hi = v & 0xFF, v >> 8
        if op in ("*", "/", "%") and not signed and v and v & (v - 1) == 0 and not self.legacy:
            k = v.bit_length() - 1
            if op == "*":
                self.shift_const("<<", k, w, False)
            elif op == "/":
                self.shift_const(">>", k, w, False)
            else:
                self.op_const("&", v - 1, w, False)
            return
        if op == "*" and signed and v and v & (v - 1) == 0:
            self.shift_const("<<", v.bit_length() - 1, w, False)
            return
        if w == 1:
            if op == "+":
                self.emit(f"    addi r4, #${lo:02X}")
            elif op == "-":
                self.emit(f"    subi r4, #${lo:02X}")
            elif op == "&":
                self.emit(f"    andi r4, #${lo:02X}")
            elif op == "|":
                self.emit(f"    ori r4, #${lo:02X}")
            elif op == "^":
                self.emit(f"    ldi r5, #${lo:02X}")
                self.emit("    xor r4, r5")
            else:
                self.emit(f"    ldi r5, #${lo:02X}")
                self.apply_op(op, 1, signed)
            return
        if op == "+":
            self.add16_const(v)
        elif op == "-":
            self.emit(f"    subi r4, #${lo:02X}")
            self.emit(f"    ldi r3, #${hi:02X}")
            self.emit("    sbc r5, r3")
        elif op == "&":
            self.emit(f"    andi r4, #${lo:02X}")
            self.emit(f"    andi r5, #${hi:02X}")
        elif op == "|":
            self.emit(f"    ori r4, #${lo:02X}")
            self.emit(f"    ori r5, #${hi:02X}")
        else:
            self.emit(f"    ldi r3, #${lo:02X}")
            self.emit(f"    ldi r2, #${hi:02X}")
            self.apply_op(op, 2, signed)

    # ---- places in memory ----
    def static_addr(self, n: Node) -> str | None:
        """The address of an lvalue as an assembler expression when it is known before running, else None."""
        if n.k == "var":
            return f"${n.var.zp_addr:02X}"
        if n.k == "obj":
            return n.obj.addr_expr
        if n.k == "fnref":
            return n.name
        if n.k == "field" and n.base.ty.kind != "ptr":
            b = self.static_addr(n.base)
            if b is not None:
                return f"{b}+{n.off}" if n.off else b
        if n.k == "index" and n.base.ty.kind == "arr" and n.idx.k == "num" and not self.legacy:
            b = self.static_addr(n.base)
            if b is not None:
                off = (n.idx.value & 0xFFFF) * self.size_of(n.ty, n.line)
                return f"{b}+{off}" if off else b
        return None

    def zp_of(self, n: Node) -> int | None:
        """A zero-page address known before running (variables, and fields of nothing else)."""
        if n.k == "var":
            return n.var.zp_addr
        return None

    def simple_byte_array(self, n: Node) -> ArrInfo | None:
        """n is arr[i] for a byte array or table of at most 256 elements: the 0.x code path."""
        if n.k == "index" and n.base.k == "obj" and n.base.ty.kind == "arr" and self.size_of(n.ty, n.line) == 1 \
                and n.base.obj.length <= 256:
            return n.base.obj
        return None

    def addr_into_p0(self, n: Node) -> int:
        """Code that leaves an address in p0; returns a constant offset still to add to it.  May use r0-r5."""
        sa = self.static_addr(n)
        if sa is not None:
            self.emit(f"    ldi r0, #(({sa}) >> 8)")
            self.emit(f"    ldi r1, #(({sa}) & $FF)")
            return 0
        if n.k == "deref":
            self.gen(n.e, 2)
            self.emit("    mov r0, r5")
            self.emit("    mov r1, r4")
            return 0
        if n.k == "field":
            if n.base.ty.kind == "ptr":
                self.gen(n.base, 2)
                self.emit("    mov r0, r5")
                self.emit("    mov r1, r4")
                return n.off
            return self.addr_into_p0(n.base) + n.off
        if n.k == "index":
            arr = self.simple_byte_array(n)
            if arr is not None:
                self.gen(n.idx, 1)
                self.emit_array_addr(arr, "r4")
                return 0
            size = self.size_of(n.ty, n.line)
            base = n.base
            sa = self.static_addr(base) if base.ty.kind == "arr" else None
            if base.ty.kind == "arr" and sa is None:          # an array field of a struct reached at run time
                off = self.addr_into_p0(base)
                self.emit("    mov r4, r1")
                self.emit("    mov r5, r0")
                if off:
                    self.add16_const(off)
                self.emit("    push r4")
                self.emit("    push r5")
                self.gen(self.scale(n.idx, size, n.line), 2)
                self.emit("    pop r2")
                self.emit("    pop r3")
                self.emit("    add r4, r3")
                self.emit("    adc r5, r2")
            elif base.ty.kind == "ptr":
                if self.is_imm(n.idx):
                    self.gen(base, 2)
                    self.emit("    mov r0, r5")
                    self.emit("    mov r1, r4")
                    return (n.idx.value * size) & 0xFFFF
                self.gen(base, 2)
                self.emit("    push r4")
                self.emit("    push r5")
                self.gen(self.scale(n.idx, size, n.line), 2)
                self.emit("    pop r2")
                self.emit("    pop r3")
                self.emit("    add r4, r3")
                self.emit("    adc r5, r2")
            else:
                if self.is_imm(n.idx):
                    self.emit(f"    ldi r0, #(({sa}) >> 8)")
                    self.emit(f"    ldi r1, #(({sa}) & $FF)")
                    return (n.idx.value * size) & 0xFFFF
                self.gen(self.scale(n.idx, size, n.line), 2)
                self.emit(f"    addi r4, #(({sa}) & $FF)")
                self.emit(f"    ldi r3, #(({sa}) >> 8)")
                self.emit("    adc r5, r3")
            self.emit("    mov r0, r5")
            self.emit("    mov r1, r4")
            return 0
        raise OWSCError(f"Line {n.line}: this is not a place in memory")

    def fix_p0_offset(self, off: int, size: int) -> int:
        """Keep [p0 + off] within the instruction's 0..63 reach."""
        if off + size - 1 <= 63:
            return off
        self.emit(f"    addi r1, #${off & 0xFF:02X}")
        self.emit(f"    ldi r3, #${(off >> 8) & 0xFF:02X}")
        self.emit("    adc r0, r3")
        return 0

    def load_lvalue(self, n: Node, w: int) -> None:
        """Load the value at lvalue n (w bytes of it) into r4 / r4:r5."""
        zp = self.zp_of(n)
        if zp is not None:
            self.emit(f"    ldz r4, ${zp:02X}")
            if w == 2:
                self.emit(f"    ldz r5, ${zp + 1:02X}")
            return
        sa = self.static_addr(n)
        if sa is not None:
            if re.fullmatch(r"\$[0-9A-F]{2}", sa) or (re.fullmatch(r"\$[0-9A-F]{4}", sa) and int(sa[1:], 16) < 0x100):
                a = int(sa[1:], 16)
                self.emit(f"    ldz r4, ${a:02X}")
                if w == 2:
                    self.emit(f"    ldz r5, ${a + 1:02X}")
                return
            self.emit(f"    ldi r0, #(({sa}) >> 8)")
            self.emit(f"    ldi r1, #(({sa}) & $FF)")
            if w == 2:
                self.emit("    ld r5, [p0 + 1]")
            self.emit("    ld r4, [p0 + 0]")
            return
        off = self.addr_into_p0(n)
        off = self.fix_p0_offset(off, w)
        if w == 2:
            self.emit(f"    ld r5, [p0 + {off + 1}]")
        self.emit(f"    ld r4, [p0 + {off}]")

    def store_p0(self, off: int, w: int) -> None:
        off = self.fix_p0_offset(off, w)
        self.emit(f"    st r4, [p0 + {off}]")
        if w == 2:
            self.emit(f"    st r5, [p0 + {off + 1}]")

    def lvalue_check(self, n: Node) -> None:
        if n.k == "var":
            return
        if n.k == "obj":
            if n.ty.kind == "arr" or n.ty.kind == "struct":
                raise OWSCError(f"Line {n.line}: a whole {n.ty} cannot be assigned (assign its elements or fields)")
            return
        if n.k in ("index", "field", "deref"):
            root = n
            while root.k in ("index", "field") and root.base.ty.kind != "ptr":
                root = root.base
            if root.k == "obj" and root.obj.is_data:
                raise OWSCError(f"Line {n.line}: '{root.obj.name}' is read-only ROM data")
            if not n.ty.is_value:
                raise OWSCError(f"Line {n.line}: a whole {n.ty} cannot be assigned (assign its elements or fields)")
            return
        raise OWSCError(f"Line {n.line}: the left side of an assignment must be a variable, element, field or *pointer")

    # ---- conditions ----
    # emit_cond lays an expression out as jumps; `&&` and `||` short-circuit, `!` swaps the targets.
    def cmp_leaf(self, n: Node) -> str:
        """Code for a comparison; returns the op to branch on, with the flags set as by `cmp l, r`."""
        op, l, r = n.op, n.l, n.r
        w = max(vwidth(l.ty, l), vwidth(r.ty, r))
        signed = any(s.ty.kind == "int" and s.ty.signed for s in (l, r))
        if w == 1:
            self.gen(l, 1)
            if self.is_imm(r):
                v = r.value & 0xFF
                if signed:
                    self.emit("    ldi r5, #$80")
                    self.emit("    xor r4, r5")
                    v ^= 0x80
                self.emit(f"    cmpi r4, #${v:02X}")
            else:
                self.emit("    push r4")
                self.gen(r, 1)
                self.emit("    mov r5, r4")
                self.emit("    pop r4")
                if signed:
                    self.emit("    ldi r3, #$80")
                    self.emit("    xor r4, r3")
                    self.emit("    xor r5, r3")
                self.emit("    cmp r4, r5")
            return op
        self.gen(l, 2)
        if self.is_imm(r):
            v = r.value & 0xFFFF
            self.emit(f"    ldi r3, #${v & 0xFF:02X}")
            self.emit(f"    ldi r2, #${v >> 8:02X}")
        else:
            self.emit("    push r4")
            self.emit("    push r5")
            self.gen(r, 2)
            self.emit("    mov r3, r4")
            self.emit("    mov r2, r5")
            self.emit("    pop r5")
            self.emit("    pop r4")
        if signed:
            self.emit("    ldi r1, #$80")
            self.emit("    xor r5, r1")
            self.emit("    xor r2, r1")
        if op in ("==", "!="):
            self.emit("    xor r4, r3")
            self.emit("    xor r5, r2")
            self.emit("    or r4, r5")
            return op
        if op in ("<", ">="):
            self.emit("    sub r4, r3")
            self.emit("    sbc r5, r2")
            return op
        self.emit("    sub r3, r4")             # b - a: carry set when b >= a
        self.emit("    sbc r2, r5")
        return {">": "<", "<=": ">="}[op]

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

    def emit_cond(self, n: Node, true_t: str | None, false_t: str | None) -> None:
        """Lay out a condition.  A target of None means "fall through" for that outcome."""
        if n.k == "un" and n.op == "!":
            self.emit_cond(n.e, false_t, true_t)
            return
        if n.k == "bin" and n.op == "&&":
            if false_t is not None:
                self.emit_cond(n.l, None, false_t)
                self.emit_cond(n.r, true_t, false_t)
            else:
                skip = self.new_label("and_f")
                self.emit_cond(n.l, None, skip)
                self.emit_cond(n.r, true_t, None)
                self.emit(f"{skip}:")
            return
        if n.k == "bin" and n.op == "||":
            if true_t is not None:
                self.emit_cond(n.l, true_t, None)
                self.emit_cond(n.r, true_t, false_t)
            else:
                skip = self.new_label("or_t")
                self.emit_cond(n.l, skip, None)
                self.emit_cond(n.r, None, false_t)
                self.emit(f"{skip}:")
            return
        if n.k == "num" and self.fold:
            target = true_t if n.value else false_t
            if target is not None:
                self.emit(f"    jra {target}")
            return
        if n.k == "bin" and n.op in CMP_OPS:
            op = self.cmp_leaf(n)
        else:
            if not n.ty.is_value and n.k != "bi":
                raise OWSCError(f"Line {n.line}: a {n.ty} cannot be tested (compare a value)")
            w = vwidth(n.ty, n)
            self.gen(n, w)
            if w == 2:
                self.emit("    or r4, r5")
            else:
                self.emit("    cmpi r4, #0")
            op = "nz"
        if true_t is None:
            self.jump_if_false(op, false_t)
        elif false_t is None:
            self.jump_if_true(op, true_t)
        else:
            self.jump_if_true(op, true_t)
            self.emit(f"    jra {false_t}")

    def compile_condition_jump_if_false(self, false_label: str) -> None:
        node = self.parse_expr()
        self.emit_cond(node, None, false_label)

    # ---- calls ----
    def gen_call(self, n: Node) -> None:
        """Arguments are evaluated left to right onto the stack, then moved into the callee's parameter slots, so a
        call inside an argument cannot clobber an earlier argument."""
        fn = n.fn
        widths = []
        for (pname, _, pv), a in zip(fn.params, n.args):
            w = vwidth(pv.ty)
            self.gen(a, w)
            self.emit("    push r4")
            if w == 2:
                self.emit("    push r5")
            widths.append(w)
        for idx in reversed(range(len(n.args))):
            pv = fn.params[idx][2]
            if widths[idx] == 2:
                self.emit("    pop r5")
                self.emit(f"    stz r5, ${pv.zp_addr + 1:02X}")
            self.emit("    pop r4")
            self.emit(f"    stz r4, ${pv.zp_addr:02X}")
        self.emit(f"    ldi r2, #({fn.name} >> 8)")
        self.emit(f"    ldi r3, #({fn.name} & $FF)")
        self.emit("    call p1")

    def gen_ext(self, n: Node) -> None:
        ex: ExternInfo = n.ext
        used: set[str] = set()
        for (pname, pty, reg), a in zip(ex.params, n.args):
            w = vwidth(pty)
            self.gen(a, w)
            self.emit("    push r4")
            if w == 2:
                self.emit("    push r5")
        for (pname, pty, reg), a in reversed(list(zip(ex.params, n.args))):
            if reg.startswith("zp:"):
                za = int(reg[3:])
                if vwidth(pty) == 2:
                    self.emit("    pop r5")
                    self.emit("    pop r4")
                    self.emit(f"    stz r4, ${za:02X}")
                    self.emit(f"    stz r5, ${za + 1:02X}")
                else:
                    self.emit("    pop r4")
                    self.emit(f"    stz r4, ${za:02X}")
                continue
            if vwidth(pty) == 2:
                lo, hi = REG_PAIRS[reg]
                self.emit(f"    pop {hi}")
                self.emit(f"    pop {lo}")
                used |= {lo, hi}
            else:
                self.emit(f"    pop {reg}")
                used.add(reg)
        for pair, (lo, hi) in (("p1", ("r3", "r2")), ("p0", ("r1", "r0")), ("p2", ("r5", "r4"))):
            if lo not in used and hi not in used:
                break
        else:
            raise OWSCError(f"Line {n.line}: '{ex.name}' takes arguments in every pointer register: no register is left to call it through")
        self.emit(f"    ldi {hi}, #${ex.addr >> 8:02X}")
        self.emit(f"    ldi {lo}, #${ex.addr & 0xFF:02X}")
        self.emit(f"    call {pair}")
        if ex.ret_ty is not None:
            if vwidth(ex.ret_ty) == 2:
                lo, hi = REG_PAIRS[ex.ret_reg]
                if (lo, hi) != ("r4", "r5"):
                    if lo == "r5":                       # p2: r4 high, r5 low
                        self.emit("    mov r3, r4")
                        self.emit("    mov r4, r5")
                        self.emit("    mov r5, r3")
                    else:
                        self.emit(f"    mov r4, {lo}")
                        self.emit(f"    mov r5, {hi}")
            elif ex.ret_reg != "r4":
                self.emit(f"    mov r4, {ex.ret_reg}")

    def gen_builtin(self, n: Node) -> None:
        name = n.name
        if name in ("mmio_read", "mem_read"):
            self.gen(n.args[0], 1)
            self.emit("    mov r1, r4")
            self.emit(f"    ldi r0, #${0x80 if name == 'mmio_read' else 0x00:02X}")
            self.emit("    ld r4, [p0 + 0]")
            return
        if name in ("mmio_write", "mem_write"):
            self.gen(n.args[0], 1)
            addr = (0x8000 | (n.addr & 0xFF)) if name == "mmio_write" else n.addr & 0xFFFF
            self.emit(f"    ldi r0, #${addr >> 8:02X}")
            self.emit(f"    ldi r1, #${addr & 0xFF:02X}")
            self.emit("    st r4, [p0 + 0]")
            return
        if name == "peek":
            a = n.args[0]
            if a.k == "num":
                v = a.value & 0xFFFF
                if v < 0x100:
                    self.emit(f"    ldz r4, ${v:02X}")
                    return
                self.emit(f"    ldi r0, #${v >> 8:02X}")
                self.emit(f"    ldi r1, #${v & 0xFF:02X}")
            else:
                self.gen(a, 2)
                self.emit("    mov r0, r5")
                self.emit("    mov r1, r4")
            self.emit("    ld r4, [p0 + 0]")
            return
        if name == "poke":
            a, v = n.args
            if a.k == "num":
                self.gen(v, 1)
                av = a.value & 0xFFFF
                if av < 0x100:
                    self.emit(f"    stz r4, ${av:02X}")
                    return
                self.emit(f"    ldi r0, #${av >> 8:02X}")
                self.emit(f"    ldi r1, #${av & 0xFF:02X}")
            else:
                self.gen(a, 2)
                self.emit("    push r4")
                self.emit("    push r5")
                self.gen(v, 1)
                self.emit("    pop r0")
                self.emit("    pop r1")
            self.emit("    st r4, [p0 + 0]")
            return
        raise OWSCError(f"Line {n.line}: unknown built-in '{name}'")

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
                return f"${(self.consts[name] + plus) & 0xFFFFFFFF:X}"
            if name in self.funcs:
                self.fn_calls.setdefault(self.current_fn.name if self.current_fn is not None else "", set()).add(name)
                return f"{name}+{plus}" if plus else name
            if name in self.externs:
                return f"${self.externs[name].addr + plus:04X}"
            if name in self.structs:
                return f"${self.structs[name].size + plus:X}"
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

    def parse_let(self) -> None:
        self.consume("IDENT", "let")
        name_tok = self.consume("IDENT")
        self.consume("PUNCT", ":")
        ty = self.parse_type()
        if self.match("PUNCT", "["):
            length = self.eval_const_expr()
            self.consume("PUNCT", "]")
            addr = self.eval_const_expr() if self.match("PUNCT", "@") else None
            self.alloc_array(name_tok.value, length, addr, name_tok.line, ty=Ty("arr", elem=ty, count=length))
            if self.at("="):
                raise OWSCError(f"Line {name_tok.line}: an array cannot be given a value when declared (use a loop, or a data table)")
            self.match("PUNCT", ";")
            return
        addr = self.eval_const_expr() if self.match("PUNCT", "@") else None
        if ty.kind == "struct" or (addr is not None and addr >= 0x100):
            obj = self.alloc_array(name_tok.value, 1, addr, name_tok.line, ty=ty)
            if self.match("PUNCT", "="):
                if ty.kind == "struct":
                    raise OWSCError(f"Line {name_tok.line}: a struct cannot be given a value when declared (set its fields)")
                e = self.parse_expr()
                self.gen(e, vwidth(ty))
                self.emit(f"    ldi r0, #(({obj.addr_expr}) >> 8)")
                self.emit(f"    ldi r1, #(({obj.addr_expr}) & $FF)")
                self.store_p0(0, vwidth(ty))
            self.match("PUNCT", ";")
            return
        if addr is not None:
            self.check_free_name(name_tok.value, name_tok.line)
            vinfo = VarInfo(name_tok.value, ty, addr)
            self.vars[name_tok.value] = vinfo
        else:
            vinfo = self.alloc_var(name_tok.value, ty, name_tok.line)
        if self.match("PUNCT", "="):
            w = vwidth(ty)
            self.gen(self.parse_expr(), w)
            self.emit(f"    stz r4, ${vinfo.zp_addr:02X}")
            if w == 2:
                self.emit(f"    stz r5, ${vinfo.zp_addr + 1:02X}")
        self.match("PUNCT", ";")

    def parse_statement(self) -> None:
        tok = self.peek()
        if tok is None:
            raise OWSCError(f"Line {self.line()}: unexpected end of file in a statement")
        kw = tok.value if tok.kind == "IDENT" else None

        if kw == "let":
            self.parse_let()
            return

        if kw == "asm":
            self.consume("IDENT", "asm")
            raw = self.consume("ASMRAW")
            self.lines.extend(self.asm_lines(raw))
            self.match("PUNCT", ";")
            return

        if kw == "if":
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

        if kw == "while":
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

        if kw == "loop":
            self.consume("IDENT", "loop")
            lbl_top = self.new_label("loop")
            lbl_exit = self.new_label("endloop")
            self.emit(f"{lbl_top}:")
            self.loop_stack.append((lbl_top, lbl_exit))
            self.parse_block()
            self.loop_stack.pop()
            self.emit(f"    jra {lbl_top}")
            self.emit(f"{lbl_exit}:")
            return

        if kw == "for":
            self.parse_for()
            return

        if kw in ("break", "continue"):
            self.consume("IDENT")
            if not self.loop_stack:
                raise OWSCError(f"Line {tok.line}: '{tok.value}' outside a loop")
            cont_lbl, brk_lbl = self.loop_stack[-1]
            self.match("PUNCT", ";")
            self.emit(f"    jra {brk_lbl if tok.value == 'break' else cont_lbl}")
            return

        if kw == "return":
            self.consume("IDENT", "return")
            if self.peek() and self.peek().value not in ("}", ";"):
                e = self.parse_expr()
                rt = self.current_fn.ret_ty if self.current_fn is not None else None
                self.gen(e, vwidth(rt) if rt is not None else vwidth(e.ty, e))
            self.match("PUNCT", ";")
            self.emit("    ret" if self.current_fn is not None else "    wai")
            return

        if kw in ("fn", "struct", "extern", "data", "const", "import") and self.current_fn is not None:
            raise OWSCError(f"Line {tok.line}: '{kw}' is only allowed outside functions")

        start = self.pos
        target = self.parse_expr()
        op_tok = self.peek()
        if op_tok is not None and op_tok.value in ASSIGN_OPS and op_tok.kind not in ("STRING",):
            self.consume()
            self.compile_assign(target, ASSIGN_OPS[op_tok.value], tok.line)
            self.match("PUNCT", ";")
            return
        if target.k not in ("call", "ext", "bi"):
            raise OWSCError(f"Line {tok.line}: this line does nothing (expected an assignment or a call)")
        if target.k == "bi" and target.name == "poke" or target.k == "bi" and target.name in ("mem_write", "mmio_write"):
            self.gen_builtin(target)
        else:
            self.gen(target, max(1, vwidth(target.ty) if target.ty.kind != "void" else 1))
        self.match("PUNCT", ";")

    def compile_assign(self, lv: Node, op: str | None, line: int) -> None:
        self.lvalue_check(lv)
        w = vwidth(lv.ty)
        signed = lv.ty.kind == "int" and lv.ty.signed
        zp = self.zp_of(lv)
        if zp is not None:
            if op is None:
                self.gen(self.parse_expr(), w)
            else:
                self.compound_value(lv, op, w, signed, lambda: (
                    self.emit(f"    ldz r4, ${zp:02X}"), w == 2 and self.emit(f"    ldz r5, ${zp + 1:02X}")))
            self.emit(f"    stz r4, ${zp:02X}")
            if w == 2:
                self.emit(f"    stz r5, ${zp + 1:02X}")
            return
        arr = self.simple_byte_array(lv)
        if arr is not None:                           # the 0.x code path for byte arrays
            self.gen(lv.idx, 1)
            self.emit("    push r4")                    # index
            e = self.parse_expr()
            if op is not None and op not in ("+", "-", "&", "|", "^"):
                self.emit_array_addr(arr, "r4")         # (p0 is recomputed below)
                self.emit("    push r0")
                self.emit("    push r1")
                self.gen(e, 1)
                self.emit("    mov r5, r4")
                self.emit("    pop r1")
                self.emit("    pop r0")
                self.emit("    ld r4, [p0 + 0]")
                self.apply_op(op, 1, signed)
                self.emit("    pop r5")
                self.emit_array_addr(arr, "r5")
                self.emit("    st r4, [p0 + 0]")
                return
            self.gen(e, 1)                              # value in r4
            self.emit("    pop r5")                     # index
            self.emit_array_addr(arr, "r5")
            if op is None:
                self.emit("    st r4, [p0 + 0]")
            else:
                self.emit("    mov r2, r4")
                self.emit("    ld r4, [p0 + 0]")
                self.emit({"+": "    add r4, r2", "-": "    sub r4, r2", "&": "    and r4, r2",
                           "|": "    or r4, r2", "^": "    xor r4, r2"}[op])
                self.emit("    st r4, [p0 + 0]")
            return
        sa = self.static_addr(lv)
        if sa is not None:
            if op is None:
                self.gen(self.parse_expr(), w)
            else:
                def load() -> None:
                    self.emit(f"    ldi r0, #(({sa}) >> 8)")
                    self.emit(f"    ldi r1, #(({sa}) & $FF)")
                    if w == 2:
                        self.emit("    ld r5, [p0 + 1]")
                    self.emit("    ld r4, [p0 + 0]")
                self.compound_value(lv, op, w, signed, load)
            self.emit(f"    ldi r0, #(({sa}) >> 8)")
            self.emit(f"    ldi r1, #(({sa}) & $FF)")
            self.store_p0(0, w)
            return
        off = self.addr_into_p0(lv)                     # anything else: the address goes on the stack
        off = self.fix_p0_offset(off, w)
        self.emit("    push r0")
        self.emit("    push r1")
        if op is None:
            self.gen(self.parse_expr(), w)
        else:
            def load() -> None:
                self.emit("    pop r1")
                self.emit("    pop r0")
                self.emit("    push r0")
                self.emit("    push r1")
                if w == 2:
                    self.emit(f"    ld r5, [p0 + {off + 1}]")
                self.emit(f"    ld r4, [p0 + {off}]")
            self.compound_value(lv, op, w, signed, load)
        self.emit("    pop r1")
        self.emit("    pop r0")
        self.emit(f"    st r4, [p0 + {off}]")
        if w == 2:
            self.emit(f"    st r5, [p0 + {off + 1}]")

    def compound_value(self, lv: Node, op: str, w: int, signed: bool, load) -> None:
        """r4 (r4:r5) = current value op the expression that follows."""
        e = self.parse_expr()
        if op in ("<<", ">>") and self.is_imm(e):
            load()
            self.shift_const(op, e.value, w, signed)
            return
        if self.is_imm(e) and op not in ("<<", ">>") and not (w == 1 and op in ("+", "-", "&", "|", "^") and self.legacy):
            load()
            self.op_const(op, e.value, w, signed)
            return
        self.gen(e, 1 if op in ("<<", ">>") else w)
        if w == 1 or op in ("<<", ">>"):
            self.emit("    mov r5, r4" if w == 1 else "    mov r3, r4")
        else:
            self.emit("    mov r3, r4")
            self.emit("    mov r2, r5")
        if w == 1:
            load()
        else:
            # load() may use r0-r1 and r4-r5 only
            load()
        self.apply_op(op, w, signed)

    def parse_for(self) -> None:
        line = self.consume("IDENT", "for").line
        name_tok = self.consume("IDENT")
        ty = None
        if self.match("PUNCT", ":"):
            ty = self.parse_type()
        self.consume("IDENT", "in")
        start = self.parse_expr()
        inclusive = bool(self.match("DOTDOTEQ"))
        if not inclusive:
            self.consume("DOTDOT")
        end = self.parse_expr()
        name = name_tok.value
        if name in self.vars and ty is None:
            v = self.vars[name]
        else:
            if ty is None:
                big = any((s.k == "num" and not 0 <= s.value <= 255) or (s.ty.kind in ("int", "ptr") and vwidth(s.ty) == 2)
                          for s in (start, end))
                signed = any(s.ty.kind == "int" and s.ty.signed for s in (start, end))
                ty = Ty("int", 2 if big else 1, signed)
            v = self.alloc_var(name, ty, name_tok.line)
        w = vwidth(v.ty)
        var = Node("var", v.ty, line, var=v)
        self.gen(start, w)
        self.emit(f"    stz r4, ${v.zp_addr:02X}")
        if w == 2:
            self.emit(f"    stz r5, ${v.zp_addr + 1:02X}")
        if end.k == "num":
            end_n = end
        else:
            self.hidden_seq += 1
            tv = self.alloc_var(f"__for_end_{self.hidden_seq}", v.ty, line)
            self.gen(end, w)
            self.emit(f"    stz r4, ${tv.zp_addr:02X}")
            if w == 2:
                self.emit(f"    stz r5, ${tv.zp_addr + 1:02X}")
            end_n = Node("var", v.ty, line, var=tv)
        top, step, exit_ = self.new_label("for"), self.new_label("for_next"), self.new_label("endfor")
        if inclusive:
            self.emit_cond(Node("bin", U8, line, op=">", l=var, r=end_n), exit_, None)
        self.emit(f"{top}:")
        if not inclusive:
            self.emit_cond(Node("bin", U8, line, op="<", l=var, r=end_n), None, exit_)
        self.loop_stack.append((step, exit_))
        self.parse_block()
        self.loop_stack.pop()
        self.emit(f"{step}:")
        if inclusive:
            self.emit_cond(Node("bin", U8, line, op="==", l=var, r=end_n), exit_, None)
        self.emit(f"    ldz r4, ${v.zp_addr:02X}")
        self.emit("    addi r4, #1")
        self.emit(f"    stz r4, ${v.zp_addr:02X}")
        if w == 2:
            self.emit(f"    ldz r5, ${v.zp_addr + 1:02X}")
            self.emit("    ldi r3, #0")
            self.emit("    adc r5, r3")
            self.emit(f"    stz r5, ${v.zp_addr + 1:02X}")
        self.emit(f"    jra {top}")
        self.emit(f"{exit_}:")

    # ---- top level ----
    def parse_struct(self, register: bool) -> None:
        self.consume("IDENT", "struct")
        name_tok = self.consume("IDENT")
        name = name_tok.value
        if register:
            self.check_free_name(name, name_tok.line)
            info = StructInfo(name)
            self.structs[name] = info          # (a struct may hold pointers to itself)
        else:
            info = None
        self.consume("PUNCT", "{")
        off = 0
        fields: dict[str, tuple[int, Ty]] = {}
        while not self.match("PUNCT", "}"):
            ftok = self.consume("IDENT")
            self.consume("PUNCT", ":")
            fty = self.parse_type()
            if fty.kind == "struct" and fty.name == name:
                raise OWSCError(f"Line {ftok.line}: struct {name} cannot contain itself (use a pointer)")
            if self.match("PUNCT", "["):
                n = self.eval_const_expr()
                self.consume("PUNCT", "]")
                fty = Ty("arr", elem=fty, count=n)
            if ftok.value in fields:
                raise OWSCError(f"Line {ftok.line}: struct {name} has two fields called '{ftok.value}'")
            fields[ftok.value] = (off, fty)
            off += self.size_of(fty, ftok.line)
            if not self.match("PUNCT", ","):
                self.match("PUNCT", ";")
        self.match("PUNCT", ";")
        if info is not None:
            info.fields = fields
            info.size = off
            if off == 0:
                raise OWSCError(f"Line {name_tok.line}: struct {name} has no fields")

    def parse_extern(self, register: bool) -> None:
        self.consume("IDENT", "extern")
        self.consume("IDENT", "fn")
        name_tok = self.consume("IDENT")
        self.consume("PUNCT", "(")
        params: list[tuple[str, Ty, str]] = []
        defaults = ["r4", "r5"]
        regs8 = {f"r{i}" for i in range(7)}
        if not self.match("PUNCT", ")"):
            while True:
                pn = self.consume("IDENT")
                self.consume("PUNCT", ":")
                pty = self.parse_type()
                if self.match("IDENT", "at"):          # a zero-page byte (or two): the system ROM kit's argument block
                    za = self.eval_const_expr()
                    if not 0 <= za <= 0x100 - vwidth(pty):
                        raise OWSCError(f"Line {pn.line}: '{pn.value}' at ${za:X}: arguments placed `at` go in page 0")
                    params.append((pn.value, pty, f"zp:{za}"))
                    if self.match("PUNCT", ")"):
                        break
                    self.consume("PUNCT", ",")
                    continue
                if self.match("IDENT", "in"):
                    reg = self.consume("IDENT").value
                elif vwidth(pty) == 1 and len(params) < 2:
                    reg = defaults[len(params)]
                else:
                    raise OWSCError(f"Line {pn.line}: say which register '{pn.value}' goes in (for example `in r4`, or `in p0` for 16 bits)")
                if vwidth(pty) == 2 and reg not in REG_PAIRS:
                    raise OWSCError(f"Line {pn.line}: a 16-bit argument goes in p0, p1, p2 or r4 (r4:r5), not {reg}")
                if vwidth(pty) == 1 and reg not in regs8:
                    raise OWSCError(f"Line {pn.line}: an 8-bit argument goes in r0 to r6, not {reg}")
                params.append((pn.value, pty, reg))
                if self.match("PUNCT", ")"):
                    break
                self.consume("PUNCT", ",")
        ret_ty, ret_reg = None, "r4"
        if self.match("ARROW"):
            ret_ty = self.parse_type()
            if self.match("IDENT", "in"):
                ret_reg = self.consume("IDENT").value
            if vwidth(ret_ty) == 2 and ret_reg not in REG_PAIRS or vwidth(ret_ty) == 1 and ret_reg not in regs8:
                raise OWSCError(f"Line {name_tok.line}: '{name_tok.value}' cannot return a {ret_ty} in {ret_reg}")
        self.consume("PUNCT", "@")
        addr = self.eval_const_expr()
        self.match("PUNCT", ";")
        if register:
            self.check_free_name(name_tok.value, name_tok.line)
            self.externs[name_tok.value] = ExternInfo(name_tok.value, params, ret_ty, ret_reg, addr & 0xFFFF)

    def parse_fn_header(self) -> tuple[FnInfo, tuple[int, int] | None]:
        self.consume("IDENT", "fn")
        name_tok = self.consume("IDENT")
        fname = name_tok.value
        if (fname in RESERVED or fname in BUILTIN_FUNCS) and not (self.legacy and fname in ("peek", "poke")):
            raise OWSCError(f"Line {name_tok.line}: '{fname}' is a {'built-in function' if fname in BUILTIN_FUNCS else 'reserved word'} in OWSC 1.0; pick another name")
        self.consume("PUNCT", "(")
        params: list[tuple[str, str, VarInfo]] = []
        self.param_fn = fname
        self.param_off = 0
        if not self.match("PUNCT", ")"):
            while True:
                pname_tok = self.consume("IDENT")
                self.consume("PUNCT", ":")
                pty = self.parse_type()
                if not pty.is_value:
                    raise OWSCError(f"Line {pname_tok.line}: a parameter cannot be a whole {pty} (pass a pointer: *{pty})")
                pvar = self.alloc_var(pname_tok.value, pty, pname_tok.line, is_param=True)
                params.append((pname_tok.value, str(pty), pvar))
                if self.match("PUNCT", ")"):
                    break
                self.consume("PUNCT", ",")
        ret_ty = None
        if self.match("ARROW"):
            ret_ty = self.parse_type()
            if not ret_ty.is_value:
                raise OWSCError(f"Line {name_tok.line}: a function cannot return a whole {ret_ty} (return a pointer)")
        place = None
        if self.match("IDENT", "in"):
            lo = self.eval_const_expr()
            self.consume("DOTDOT")
            hi = self.eval_const_expr()
            place = (lo, hi)
        info = FnInfo(fname, params, str(ret_ty) if ret_ty else None, ret_ty)
        info.place = place
        self.fn_psize[fname] = self.param_off
        return info, place

    def skip_block(self) -> None:
        self.consume("PUNCT", "{")
        depth = 1
        while depth:
            t = self.consume()
            if t.kind == "PUNCT" and t.value == "{":
                depth += 1
            elif t.kind == "PUNCT" and t.value == "}":
                depth -= 1

    def predeclare(self) -> None:
        """Read every constant, struct, extern and function header first, so that functions can be called before
        they are defined and types can be used before their struct is written.  Anything that cannot be read yet
        (a constant that needs a data table, say) is read again, in order, by the main pass."""
        saved = self.pos
        saved_consts = dict(self.consts)
        depth = 0
        while self.pos < len(self.tokens):
            t = self.peek()
            nxt = self.peek(1)
            if t.kind == "PUNCT" and t.value == "{":
                depth += 1
            elif t.kind == "PUNCT" and t.value == "}":
                depth -= 1
            elif depth == 0 and t.kind == "IDENT" and nxt is not None and nxt.kind == "IDENT" and \
                    t.value in ("struct", "const", "extern", "fn"):
                here = self.pos
                try:
                    if t.value == "struct":
                        self.parse_struct(register=True)
                    elif t.value == "const":
                        self.consume()
                        cname = self.consume("IDENT").value
                        self.consume("PUNCT", "=")
                        self.consts.setdefault(cname, self.eval_const_expr())
                    elif t.value == "extern":
                        self.parse_extern(register=True)
                    else:
                        saved_vars = dict(self.vars)
                        info, _ = self.parse_fn_header()
                        self.vars = saved_vars
                        if info.name in self.funcs:
                            raise OWSCError(f"Line {t.line}: duplicate name '{info.name}'")
                        self.funcs[info.name] = info
                    if t.value == "fn" and self.at("{"):
                        self.skip_block()
                    continue
                except OWSCError:
                    if t.value == "fn":
                        raise
                    self.structs.pop(nxt.value, None)
                    self.pos = here + 1
                    continue
            self.pos += 1
        self.pos = saved
        self.consts = saved_consts

    def parse_data_decl(self) -> None:
        self.consume("IDENT", "data")
        name_tok = self.consume("IDENT")
        name = name_tok.value
        self.check_free_name(name, name_tok.line)
        ety = U8
        if self.match("PUNCT", ":"):
            ety = self.parse_type()
            if not ety.is_value:
                raise OWSCError(f"Line {name_tok.line}: data tables hold numbers or pointers, not {ety}")
        esz = vwidth(ety)
        self.consume("PUNCT", "=")
        label = f"__d_{name}"
        items: list[str] = []
        incbin: str | None = None
        nxt = self.peek()
        if nxt is not None and nxt.kind == "STRING":
            if esz != 1:
                raise OWSCError(f"Line {name_tok.line}: a string makes a byte table (leave out the type, or use [\"...\"] for a table of pointers)")
            items = [f"${b:02X}" for b in string_bytes(self.consume("STRING"))]
        elif nxt is not None and nxt.kind == "IDENT" and nxt.value == "incbin":
            self.consume("IDENT", "incbin")
            self.consume("PUNCT", "(")
            incbin = self.consume("STRING").value[1:-1]
            self.consume("PUNCT", ")")
        else:
            self.consume("PUNCT", "[")
            while not self.match("PUNCT", "]"):
                e = self.parse_expr()
                v = self.try_const(e)
                if v is not None:
                    lo, hi = (-128, 255) if esz == 1 else (-32768, 65535)
                    if not lo <= v <= hi:
                        raise OWSCError(f"Line {name_tok.line}: data value {v} does not fit a {ety if ety.kind == 'int' else 'u16'}" +
                                        (" (0..255)" if esz == 1 else ""))
                    items.append(f"${v & (0xFF if esz == 1 else 0xFFFF):0{2 * esz}X}")
                else:
                    if e.k == "addr" and self.static_addr(e.e) is not None:
                        a = self.static_addr(e.e)
                    elif e.k == "str":
                        a = e.label
                    elif e.k in ("obj", "fnref"):
                        a = self.static_addr(e)
                    else:
                        a = None
                    if a is None or esz != 2:
                        raise OWSCError(f"Line {e.line}: a data value must be a constant" +
                                        (", an address (&name) or a string" if esz == 2 else " (addresses need a u16 or pointer table)"))
                    items.append(a)
                if not self.match("PUNCT", ","):
                    self.consume("PUNCT", "]")
                    break
        self.match("PUNCT", ";")
        self.data_lines.append(f"{label}:")
        if incbin is not None:
            self.data_lines.append(f'    .incbin "{incbin}"')
            length = 256
            if self.base_dir is not None and (self.base_dir / incbin).is_file():
                length = max(1, (self.base_dir / incbin).stat().st_size)
            if length != 256:
                self.consts[f"{name}_len"] = length
        else:
            if not items:
                raise OWSCError(f"Line {name_tok.line}: data '{name}' is empty")
            length = len(items)
            if length * esz > 32768:
                raise OWSCError(f"Line {name_tok.line}: data '{name}' is larger than 32 KB")
            d = ".byte" if esz == 1 else ".word"
            for i in range(0, len(items), 16 if esz == 1 else 8):
                self.data_lines.append(f"    {d} " + ", ".join(items[i : i + (16 if esz == 1 else 8)]))
            self.consts[f"{name}_len"] = length
        self.arrays[name] = ArrInfo(name, length, None, label, ty=Ty("arr", elem=ety, count=length), readonly=True)

    def plan_frames(self, sizes: dict[str, int] | None = None) -> dict[str, int]:
        """After pass 1: where each function's locals (or, given `fn_psize`, its parameters) start, relative to their
        area.  A function's frame sits above the frames of all its callers (direct and indirect), so a callee never
        overwrites a caller's locals or parameters."""
        sizes = self.fn_size if sizes is None else sizes
        base = {f: 0 for f in self.funcs}
        edges = [(c, f) for c, callees in self.fn_calls.items() for f in callees if f != c and f in base]
        for c, callees in self.fn_calls.items():
            if c in callees and c in base:
                raise OWSCError(f"function '{c}' calls itself (recursion is not supported: its locals have fixed places)")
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
        placed_chunks: list[str] = []
        fn_chunks: list[str] = []
        chunk_of: dict[str, tuple[bool, list[str]]] = {}     # function -> (placed, its lines), for prune

        lib = self.program == "library"
        self.emit(f".org ${self.base_addr:04X}")
        if not lib:
            self.emit("owsc_entry:")
            self.emit("    cli")
            self.emit("    ldi r7, #$FF")

        self.predeclare()
        while self.peek() is not None:
            tok = self.peek()
            assert tok is not None
            kw = tok.value if tok.kind == "IDENT" else None
            if kw == "const":
                self.consume("IDENT", "const")
                ctok = self.consume("IDENT")
                if ctok.value in RESERVED:
                    raise OWSCError(f"Line {ctok.line}: '{ctok.value}' is a reserved word in OWSC 1.0 and cannot be used as a name")
                self.consume("PUNCT", "=")
                cval = self.eval_const_expr()
                self.match("PUNCT", ";")
                self.consts[ctok.value] = cval
            elif kw == "data":
                self.parse_data_decl()
            elif kw == "struct" and self.peek(1) and self.peek(1).kind == "IDENT":
                self.parse_struct(register=self.peek(1).value not in self.structs)
            elif kw == "extern":
                self.parse_extern(register=not (self.peek(2) and self.peek(2).value in self.externs))
            elif kw == "fn":
                saved_vars = dict(self.vars)
                finfo, place = self.parse_fn_header()
                fname = finfo.name
                self.funcs[fname] = finfo

                saved_lines = self.lines
                param_summary = ", ".join(f"{n}=${v.zp_addr:02X}" for n, _, v in finfo.params)
                self.lines = [f"{fname}: ; params: {param_summary}" if param_summary else f"{fname}:"]
                self.current_fn = finfo
                self.local_off = 0
                self.fn_size[fname] = 0
                self.parse_block()
                self.emit("    ret")
                self.current_fn = None
                if place is not None:
                    self.emit(f"__owsc_end_{fname}:")
                    self.emit(f'    .assert_le ${place[0]:04X}, {fname}, "function {fname} must start at or after ${place[0]:04X}"')
                    self.emit(f'    .assert_le __owsc_end_{fname}, ${place[1]:04X}, "function {fname} must end by ${place[1]:04X}"')
                    placed_chunks.extend(self.lines)
                else:
                    fn_chunks.extend(self.lines)
                chunk_of[fname] = (place is not None, self.lines)
                self.lines = saved_lines
                self.vars = saved_vars
            else:
                saved_lines = self.lines
                self.lines = body_lines
                self.parse_statement()
                self.lines = saved_lines

        if lib:
            # a library (an OWL overlay, system ROM routines): functions only, entered by their labels; the placed ones
            # come first, so a single placed function starts at the base address
            if any(ln.strip() and not ln.strip().startswith(";") for ln in body_lines):
                raise OWSCError("a library has no start code: top-level statements (a global's '= value' too) are not "
                                "allowed; give globals their values inside a function")
        else:
            self.lines.extend(body_lines)
            if "main" in self.funcs:
                self.emit("    ldi r2, #(main >> 8)")
                self.emit("    ldi r3, #(main & $FF)")
                self.emit("    call p1")
            self.emit("    wai")
            self.emit("")
        data_lines = self.data_lines
        strings = dict(self.strings)
        if self.prune:
            roots = {f for f, (placed, _) in chunk_of.items() if placed} | {"", "main"}
            roots |= {f for f in chunk_of if any(f.startswith(p) for p in self.keep_prefixes)}
            keep: set[str] = set()
            todo = list(roots)
            while todo:
                f = todo.pop()
                if f in keep:
                    continue
                keep.add(f)
                todo.extend(self.fn_calls.get(f, ()))
            placed_chunks = [ln for f, (pl, lines) in chunk_of.items() if pl and f in keep for ln in lines]
            fn_chunks = [ln for f, (pl, lines) in chunk_of.items() if not pl and f in keep for ln in lines]
            self.pruned = sorted(f for f in chunk_of if f not in keep)
            used = "\n".join(self.lines + body_lines + placed_chunks + fn_chunks)
            words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", used))
            blocks: list[list[str]] = []
            for ln in self.data_lines:
                if ln and not ln[0].isspace() and ln.rstrip().endswith(":") or not blocks:
                    blocks.append([])
                blocks[-1].append(ln)
            while True:              # a kept table keeps what it points at (strings, other tables)
                data_lines = [ln for b in blocks
                              if not (b[0] and not b[0][0].isspace() and b[0].rstrip().endswith(":"))
                              or b[0].rstrip()[:-1] in words
                              for ln in b]
                more = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", "\n".join(data_lines))) - words
                if not more:
                    break
                words |= more
            strings = {d: lb for d, lb in strings.items() if lb in words}
        self.lines.extend(placed_chunks)
        self.lines.extend(fn_chunks)
        if self.runtime:
            self.emit("")
            self.lines.extend(runtime_lines(self.runtime))
        self.emit("")
        self.lines.extend(data_lines)
        for data, label in strings.items():
            self.lines.append(f"{label}:")
            for i in range(0, len(data), 16):
                self.lines.append("    .byte " + ", ".join(f"${b:02X}" for b in data[i : i + 16]))
        self.emit("")
        if not self.program:
            self.emit(".org $FFFE")
            self.emit(".word owsc_entry")
        self.lines_text = "\n".join(self.lines) + "\n"
        return self.lines_text


def const_binop(op: str, a: int, b: int, line: int) -> int:
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op in ("/", "%"):
        if b == 0:
            raise OWSCError(f"Line {line}: division by zero in a constant")
        q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)       # toward zero, as the chip does
        return q if op == "/" else a - q * b
    if op == "&":
        return a & b
    if op == "|":
        return a | b
    if op == "^":
        return a ^ b
    if op == "<<":
        return a << b
    if op == ">>":
        return a >> b
    if op == "==":
        return int(a == b)
    if op == "!=":
        return int(a != b)
    if op == "<":
        return int(a < b)
    if op == "<=":
        return int(a <= b)
    if op == ">":
        return int(a > b)
    if op == ">=":
        return int(a >= b)
    if op == "&&":
        return int(bool(a) and bool(b))
    if op == "||":
        return int(bool(a) or bool(b))
    raise OWSCError(f"Line {line}: unknown operator {op}")


# ---------------------------------------------------------------------------------------------------------------
# library routines, added to a program only when it uses them.  They are called through p0 and keep r6 and r7.
# The multiplier block's control register is saved, cleared of signed and accumulate mode, and put back, so a
# program that uses the MAC accumulator (PopPol) can still multiply with `*`.

RUNTIME = {
    "__owsc_mul8": """\
__owsc_mul8:                    ; r4 = r4 * r5 (low byte), r5 = high byte
    ldi r0, #$80
    ldi r1, #$A0
    ld r3, [p0 + 2]
    push r3
    andi r3, #$F8
    st r3, [p0 + 2]
    st r4, [p0 + 0]
    st r5, [p0 + 1]
    ld r4, [p0 + 3]
    ld r5, [p0 + 4]
    pop r3
    st r3, [p0 + 2]
    ret""",
    "__owsc_mul16": """\
__owsc_mul16:                   ; r4:r5 = r4:r5 * r3:r2 (low 16 bits)
    push r6
    ldi r0, #$80
    ldi r1, #$A0
    ld r6, [p0 + 2]
    push r6
    andi r6, #$F8
    st r6, [p0 + 2]
    st r4, [p0 + 0]
    st r2, [p0 + 1]
    ld r6, [p0 + 3]
    st r5, [p0 + 0]
    st r3, [p0 + 1]
    ld r5, [p0 + 3]
    add r6, r5
    st r4, [p0 + 0]
    st r3, [p0 + 1]
    ld r4, [p0 + 3]
    ld r5, [p0 + 4]
    add r5, r6
    pop r6
    st r6, [p0 + 2]
    pop r6
    ret""",
    "__owsc_divu8": """\
__owsc_divu8:                   ; r4 = r4 / r5, r5 = r4 % r5 (unsigned; / 0 gives 255 and the dividend)
    push r6
    ldi r1, #0
    ldi r6, #8
__owsc_divu8_l:
    shl r4
    rol r1
    bcs __owsc_divu8_f
    cmp r1, r5
    bcc __owsc_divu8_n
__owsc_divu8_f:
    sub r1, r5
    ori r4, #1
__owsc_divu8_n:
    subi r6, #1
    bne __owsc_divu8_l
    mov r5, r1
    pop r6
    ret""",
    "__owsc_divs8": """\
__owsc_divs8:                   ; signed: the quotient rounds toward 0, the remainder has the dividend's sign
    mov r0, r4
    xor r0, r5
    push r0
    push r4
    cmpi r4, #$80
    bcc __owsc_divs8_a
    ldi r0, #0
    sub r0, r4
    mov r4, r0
__owsc_divs8_a:
    cmpi r5, #$80
    bcc __owsc_divs8_b
    ldi r0, #0
    sub r0, r5
    mov r5, r0
__owsc_divs8_b:
    ldi r0, #(__owsc_divu8 >> 8)
    ldi r1, #(__owsc_divu8 & $FF)
    call p0
    pop r0
    cmpi r0, #$80
    bcc __owsc_divs8_c
    ldi r0, #0
    sub r0, r5
    mov r5, r0
__owsc_divs8_c:
    pop r0
    cmpi r0, #$80
    bcc __owsc_divs8_d
    ldi r0, #0
    sub r0, r4
    mov r4, r0
__owsc_divs8_d:
    ret""",
    "__owsc_divu16": """\
__owsc_divu16:                  ; r4:r5 = r4:r5 / r3:r2, r1:r0 = remainder (unsigned)
    push r6
    ldi r0, #0
    ldi r1, #0
    ldi r6, #16
__owsc_divu16_l:
    shl r4
    rol r5
    rol r1
    rol r0
    bcs __owsc_divu16_f
    cmp r0, r2
    bcc __owsc_divu16_n
    bne __owsc_divu16_f
    cmp r1, r3
    bcc __owsc_divu16_n
__owsc_divu16_f:
    sub r1, r3
    sbc r0, r2
    ori r4, #1
__owsc_divu16_n:
    subi r6, #1
    bne __owsc_divu16_l
    pop r6
    ret""",
    "__owsc_divs16": """\
__owsc_divs16:                  ; signed 16-bit: the quotient rounds toward 0, the remainder has the dividend's sign
    push r6
    mov r0, r5
    xor r0, r2
    push r0
    push r5
    cmpi r5, #$80
    bcc __owsc_divs16_a
    ldi r0, #0
    sub r0, r4
    mov r4, r0
    ldi r0, #0
    sbc r0, r5
    mov r5, r0
__owsc_divs16_a:
    cmpi r2, #$80
    bcc __owsc_divs16_b
    ldi r0, #0
    sub r0, r3
    mov r3, r0
    ldi r0, #0
    sbc r0, r2
    mov r2, r0
__owsc_divs16_b:
    ldi r0, #(__owsc_divu16 >> 8)
    ldi r1, #(__owsc_divu16 & $FF)
    call p0
    pop r6
    cmpi r6, #$80
    bcc __owsc_divs16_c
    ldi r6, #0
    sub r6, r1
    mov r1, r6
    ldi r6, #0
    sbc r6, r0
    mov r0, r6
__owsc_divs16_c:
    pop r6
    cmpi r6, #$80
    bcc __owsc_divs16_d
    ldi r6, #0
    sub r6, r4
    mov r4, r6
    ldi r6, #0
    sbc r6, r5
    mov r5, r6
__owsc_divs16_d:
    pop r6
    ret""",
}
RUNTIME_NEEDS = {"__owsc_divs8": {"__owsc_divu8"}, "__owsc_divs16": {"__owsc_divu16"}}


def runtime_lines(used: set[str]) -> list[str]:
    need = set(used)
    for u in list(used):
        need |= RUNTIME_NEEDS.get(u, set())
    out: list[str] = []
    for name in RUNTIME:
        if name in need:
            out.extend(RUNTIME[name].split("\n"))
    return out


# ---------------------------------------------------------------------------------------------------------------
# files: include (paste) and import (a module whose names are reached as alias.name)

INCLUDE_RE = re.compile(r'^\s*include\s+"([^"\n]*)"\s*;?\s*(//.*)?$')
IMPORT_RE = re.compile(r'^\s*import\s+"([^"\n]*)"\s+as\s+([A-Za-z_][A-Za-z0-9_]*)\s*;?\s*(//.*)?$')
MAX_INCLUDE_DEPTH = 16
MODULE_NAME_RE = re.compile(r"\bM\d+_([A-Za-z0-9_]+?)__")


def _top_level_names(text: str) -> tuple[set[str], set[int]]:
    """Names a file declares outside functions, and the token starts of struct field names (not to be renamed)."""
    toks = tokenize(text)
    names: set[str] = set()
    fields: set[int] = set()
    depth = 0
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.kind == "PUNCT" and t.value == "{":
            depth += 1
        elif t.kind == "PUNCT" and t.value == "}":
            depth -= 1
        elif depth == 0 and t.kind == "IDENT" and i + 1 < len(toks) and toks[i + 1].kind == "IDENT":
            nm = toks[i + 1].value
            if t.value in ("fn", "let", "const", "data", "struct"):
                names.add(nm)
                if t.value == "data":
                    names.add(nm + "_len")
                if t.value == "struct":
                    j = i + 2
                    if j < len(toks) and toks[j].value == "{":
                        j += 1
                        while j < len(toks) and toks[j].value != "}":
                            if toks[j].kind == "IDENT" and j + 1 < len(toks) and toks[j + 1].value == ":":
                                fields.add(toks[j].start)
                            j += 1
            elif t.value == "extern" and nm == "fn" and i + 2 < len(toks):
                names.add(toks[i + 2].value)
        i += 1
    return {n for n in names if not re.match(r"M\d+_", n)}, fields


def _rewrite(text: str, aliases: dict[str, str], rename: dict[str, str], fields: set[int]) -> str:
    """Token-aware rewrite of one file: `alias.name` becomes the module's name, and (in a module) its own top-level
    names get the module's prefix.  Line breaks are kept, so error lines still match."""
    if not aliases and not rename:
        return text
    toks = tokenize(text)
    out: list[str] = []
    last = 0
    i = 0
    while i < len(toks):
        t = toks[i]
        prev = toks[i - 1] if i else None
        after_dot = prev is not None and prev.kind == "PUNCT" and prev.value == "."
        if t.kind == "IDENT" and not after_dot and t.value in aliases and i + 2 < len(toks) and \
                toks[i + 1].value == "." and toks[i + 2].kind == "IDENT":
            out.append(text[last:t.start])
            out.append(aliases[t.value] + toks[i + 2].value)
            last = toks[i + 2].end
            i += 3
            continue
        if t.kind == "IDENT" and not after_dot and t.value in rename and t.start not in fields:
            out.append(text[last:t.start])
            out.append(rename[t.value])
            last = t.end
        elif t.kind == "ASMRAW" and (rename or aliases):
            def repl(m: re.Match) -> str:
                nm = m.group(1)
                if nm in rename:
                    return "@" + rename[nm]
                return m.group(0)
            raw = re.sub(r"@([A-Za-z_][A-Za-z0-9_]*)", repl, t.value)
            raw = re.sub(r"@([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)",
                         lambda m: "@" + aliases[m.group(1)] + m.group(2) if m.group(1) in aliases else m.group(0), raw)
            out.append(text[last:t.start])
            out.append(raw)
            last = t.start + len(t.value)
        i += 1
    out.append(text[last:])
    return "".join(out)


def expand_includes(source: str, path: Path | None = None) -> tuple[str, list[tuple[str, int]]]:
    """Paste every `include "file";` line (alone on its line) with that file's text, and every
    `import "file" as name;` line with that file as a module.

    Paths are relative to the file that contains the line.  Each file is pasted once, the first time it is met, so
    two files may both include a shared third one and cycles end by themselves.  A module's own top-level names get a
    prefix (M1_kit__draw), and `kit.draw` in the importing file becomes that name.  Returns the combined text and,
    for every line of it, (file name, line number in that file), so errors can name the right file.
    """
    seen: set[Path] = set()
    modules: dict[Path, str] = {}
    main_name = path.name if path else "<source>"
    if path:
        seen.add(path.resolve())

    def load(text: str, name: str, here: Path | None, depth: int, prefix: str | None) -> tuple[list[str], list[tuple[str, int]]]:
        own: list[str] = []
        origin: list[tuple[str, int]] = []
        aliases: dict[str, str] = {}
        inserts: list[tuple[int, list[str], list[tuple[str, int]]]] = []

        def walk(txt: str, nm: str, hr: Path | None, dp: int) -> None:
            in_block = False
            for n, line in enumerate(txt.split("\n"), 1):
                m = None if in_block else INCLUDE_RE.match(line)
                mi = None if in_block else IMPORT_RE.match(line)
                if m or mi:
                    rel = (m or mi).group(1)
                    if hr is None:
                        raise OWSCError(f"Line {n}: {'include' if m else 'import'} needs a source file on disk to find '{rel}' from")
                    target = (hr / rel).resolve()
                    if not target.is_file():
                        raise OWSCError(f"{nm} line {n}: {'include' if m else 'import'} file not found: {rel}")
                    if dp >= MAX_INCLUDE_DEPTH:
                        raise OWSCError(f"{nm} line {n}: includes nested more than {MAX_INCLUDE_DEPTH} deep")
                    if mi:
                        alias = mi.group(2)
                        if target not in modules:
                            mprefix = f"M{len(modules) + 1}_{re.sub(r'[^A-Za-z0-9_]', '_', target.stem)}__"
                            modules[target] = mprefix
                            seen.add(target)
                            lines2, orig2 = load(target.read_text(encoding="utf-8"), target.name, target.parent, dp + 1, mprefix)
                            inserts.append((len(own), lines2, orig2))
                        aliases[alias] = modules[target]
                        own.append("")
                        origin.append((nm, n))
                        continue
                    if target in seen:
                        own.append("")
                        origin.append((nm, n))
                        continue
                    seen.add(target)
                    own.append("")
                    origin.append((nm, n))
                    walk(target.read_text(encoding="utf-8"), target.name, target.parent, dp + 1)
                    continue
                own.append(line)
                origin.append((nm, n))
                i = 0
                while i < len(line):
                    if not in_block and line.startswith("//", i):
                        break                      # the rest is a line comment: a "/*" in it opens nothing
                    if not in_block and line.startswith("/*", i):
                        in_block = True; i += 2
                    elif in_block and line.startswith("*/", i):
                        in_block = False; i += 2
                    else:
                        i += 1

        walk(text, name, here, depth)
        joined = "\n".join(own)
        rename: dict[str, str] = {}
        fields: set[int] = set()
        if prefix is not None or aliases:
            try:
                if prefix is not None:
                    names, fields = _top_level_names(joined)
                    rename = {n: prefix + n for n in names}
                joined = _rewrite(joined, aliases, rename, fields)
            except OWSCError as e:
                raise _name_the_file(e, origin, main_name) from None
        own = joined.split("\n")
        # splice the modules in where they were imported
        lines_out: list[str] = []
        orig_out: list[tuple[str, int]] = []
        k = 0
        for at, l2, o2 in inserts:
            lines_out.extend(own[k:at]); orig_out.extend(origin[k:at])
            lines_out.extend(l2); orig_out.extend(o2)
            k = at
        lines_out.extend(own[k:]); orig_out.extend(origin[k:])
        return lines_out, orig_out

    lines, origin = load(source, main_name, path.resolve().parent if path else None, 0, None)
    return "\n".join(lines), origin


def _pretty_names(msg: str) -> str:
    return MODULE_NAME_RE.sub(lambda m: m.group(1) + ".", msg)


def _name_the_file(err: OWSCError, origin: list[tuple[str, int]], main_name: str) -> OWSCError:
    """'Line 120: ...' counts lines of the pasted-together text; say which file and line it really is."""
    m = re.match(r"Line (\d+)(.*)", str(err), re.S)
    if not m or not (1 <= int(m.group(1)) <= len(origin)):
        return OWSCError(_pretty_names(str(err)))
    name, n = origin[int(m.group(1)) - 1]
    if name == main_name:
        return OWSCError(_pretty_names(f"Line {n}{m.group(2)}"))
    return OWSCError(_pretty_names(f"Line {n} of {name}{m.group(2)}"))


def compile_program_ex(source: str, base_addr: int = 0xC000, path: Path | None = None,
                       ram_base: int = ARRAY_POOL_START, legacy: bool = False, fold: bool = True,
                       program: bool = False, zp: tuple[int, int] = (0x30, 0x7F),
                       params: tuple[int, int] = (0x80, 0xBF), prune: bool = False,
                       opt: bool = False, keep: tuple[str, ...] = ()) -> tuple[str, "Compiler"]:
    """Compile; returns the OWFC text and the Compiler (for the symbol map).  ram_base: where auto-placed arrays start
    ($0200 by default; a program started by OWL uses $0E00, the Platform Contract's program RAM).  program: leave out
    the reset vector (for an .owp body); program="library": no start code and no vector at all, only functions entered
    by their labels (OWL's overlays, system ROM routines).  zp / params: the zero-page areas for variables and for parameters.
    prune: leave out the functions nothing reaches, and the strings and data tables only they used.
    opt: run the peephole pass (lang/owsc_opt.py) over the result: same behaviour, smaller code."""
    text, origin = expand_includes(source, path)
    base_dir = path.resolve().parent if path else None
    kw = dict(base_addr=base_addr, ram_base=ram_base, legacy=legacy, fold=fold, program=program, zp=zp, params=params,
              base_dir=base_dir, prune=prune, keep=keep)
    try:
        tokens = tokenize(text)
        first = Compiler(text, tokens, **kw)        # pass 1: measure the frames
        first.compile_program()
        if not any(first.fn_size.values()) and not any(first.fn_psize.values()):
            if opt and not legacy:
                first.lines_text = _optimize(first.lines_text)
            return first.lines_text, first
        plan = (first.next_zp, first.plan_frames(), first.plan_frames(first.fn_psize))
        comp = Compiler(text, tokens, frame_plan=plan, **kw)
        comp.compile_program()
        if opt and not legacy:
            comp.lines_text = _optimize(comp.lines_text)
        return comp.lines_text, comp
    except OWSCError as e:
        raise _name_the_file(e, origin, path.name if path else "<source>") from None


def _optimize(text: str) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import owsc_opt
    return owsc_opt.optimize(text)


def compile_owsc(source: str, base_addr: int = 0xC000, path: Path | None = None, ram_base: int = ARRAY_POOL_START,
                 **kw) -> str:
    return compile_program_ex(source, base_addr, path, ram_base, **kw)[0]


def symbol_map(comp: "Compiler") -> dict:
    """Global variables (zero page), arrays and data tables, for test harnesses."""
    zlo = comp.zp_lo
    plo = comp.par_lo
    return {
        "vars": {_pretty_names(n): v.zp_addr for n, v in comp.vars.items() if not v.is_param},
        "var_types": {_pretty_names(n): v.vtype for n, v in comp.vars.items() if not v.is_param},
        "arrays": {_pretty_names(n): {"addr": a.base, "len": a.length, "size": comp.size_of(a.ty), "type": str(a.ty)}
                   for n, a in comp.arrays.items() if not a.is_data},
        "data": {_pretty_names(n): {"label": a.label, "len": a.length} for n, a in comp.arrays.items() if a.is_data},
        "structs": {_pretty_names(n): {"size": s.size, "fields": {f: o for f, (o, _) in s.fields.items()}}
                    for n, s in comp.structs.items()},
        "funcs": sorted(_pretty_names(f) for f in comp.funcs),
        "param_space": {"frames": {_pretty_names(f): {"base": plo + comp.param_base.get(f, 0), "size": comp.fn_psize.get(f, 0)}
                                   for f in sorted(comp.funcs)},
                        "top": max([plo] + [plo + comp.param_base.get(f, 0) + comp.fn_psize.get(f, 0) for f in comp.funcs])},
        "zero_page": {"globals_end": comp.locals_start, "frames": {_pretty_names(f): {"base": comp.locals_start + comp.frame_base.get(f, 0),
                                                                    "size": comp.fn_size.get(f, 0)} for f in sorted(comp.funcs)},
                      "top": max([comp.locals_start] + [comp.locals_start + comp.frame_base.get(f, 0) + comp.fn_size.get(f, 0)
                                                        for f in comp.funcs])},
    }


def _range(s: str) -> tuple[int, int]:
    a, b = s.replace("..", "-").split("-")
    return int(a.replace("$", "0x"), 0), int(b.replace("$", "0x"), 0)


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Compile OWSC {VERSION} (.owsc) source to OWFC (.owfc) or a .bin ROM")
    parser.add_argument("input", type=Path, help="Input .owsc source file")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output .owfc or .bin path")
    parser.add_argument("--bin", action="store_true", help="Assemble output directly into a binary .bin ROM")
    parser.add_argument("--base", type=lambda s: int(s.replace("$", "0x"), 0), default=0xC000, help="Base ROM address (default $C000)")
    parser.add_argument("--map", type=Path, default=None, help="also write the global symbol map (variables, arrays, data) as JSON")
    parser.add_argument("--ram-base", type=lambda s: int(s.replace("$", "0x"), 0), default=ARRAY_POOL_START,
                        help="first address for auto-placed arrays (default $0200; $0E00 for a program OWL starts)")
    parser.add_argument("--program", action="store_true", help="no reset vector: the body of an .owp program")
    parser.add_argument("--library", action="store_true",
                        help="no start code and no vector: functions only (placed ones first), entered by their labels")
    parser.add_argument("--zp", type=_range, default=(0x30, 0x7F), help="zero page for variables (default $30-$7F)")
    parser.add_argument("--params", type=_range, default=(0x80, 0xBF), help="zero page for parameters (default $80-$BF)")
    parser.add_argument("--prune", action="store_true",
                        help="leave out functions nothing reaches (and strings and data tables only they used)")
    parser.add_argument("--opt", action="store_true",
                        help="make the code smaller with the peephole pass (same behaviour)")
    args = parser.parse_args()

    src = args.input.read_text(encoding="utf-8")
    try:
        owfc_text, comp = compile_program_ex(src, base_addr=args.base, path=args.input, ram_base=args.ram_base,
                                             program="library" if args.library else args.program, zp=args.zp, params=args.params,
                                             prune=args.prune, opt=args.opt)
    except OWSCError as e:
        raise SystemExit(f"{args.input.name}: {e}")
    if args.map:
        import json
        args.map.parent.mkdir(parents=True, exist_ok=True)
        args.map.write_text(json.dumps(symbol_map(comp), indent=1), encoding="utf-8")

    if args.bin:
        if assemble_owfc is None:
            raise OWSCError("Could not import assemble() from asm/owfc.py")
        try:
            rom_bytes = assemble_owfc(owfc_text, base_addr=args.base, base_dir=args.input.resolve().parent)
        except Exception as e:                                         # noqa: BLE001
            raise SystemExit(f"{args.input.name}: {_pretty_names(str(e))}")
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
