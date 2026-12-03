#!/usr/bin/env python3
"""OWSC (Ostie Works Script Code) compiler lowering to OWFC (and optional .bin)."""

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
    ("COMMENT", r"//[^\n]*"),
    ("WS", r"[ \t\r\n]+"),
    ("ARROW", r"->"),
    ("LE", r"<="),
    ("GE", r">="),
    ("EQ", r"=="),
    ("NE", r"!="),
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
    ("PUNCT", r"[\{\}\(\)\[\],:;+\-*/%&|^~<>!=#]"),
]

MASTER_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKEN_SPEC))


class Token:
    def __init__(self, kind: str, value: str, line: int, start: int = 0, end: int = 0) -> None:
        self.kind = kind
        self.value = value
        self.line = line
        self.start = start
        self.end = end

    def __repr__(self) -> str:
        return f"Token({self.kind}, {self.value!r}, line={self.line})"


def tokenize(src: str) -> list[Token]:
    tokens: list[Token] = []
    line = 1
    pos = 0
    while pos < len(src):
        m = MASTER_RE.match(src, pos)
        if not m:
            snippet = src[pos : pos + 24].replace("\n", "\\n")
            raise OWSCError(f"Line {line}: unexpected character near '{snippet}'")
        kind = m.lastgroup or ""
        text = m.group(0)
        start, end = m.start(), m.end()
        if kind == "WS":
            line += text.count("\n")
        elif kind != "COMMENT":
            tokens.append(Token(kind, text, line, start, end))
        pos = end
    return tokens


class VarInfo:
    def __init__(self, name: str, vtype: str, zp_addr: int, is_param: bool = False) -> None:
        self.name = name
        self.vtype = vtype  # "u8", "i8", "u16"
        self.zp_addr = zp_addr
        self.is_param = is_param


class FnInfo:
    def __init__(self, name: str, params: list[tuple[str, str, VarInfo]], ret_type: str | None) -> None:
        self.name = name
        self.params = params
        self.ret_type = ret_type


class Compiler:
    def __init__(self, source: str, tokens: list[Token], base_addr: int = 0xC000) -> None:
        self.source = source
        self.tokens = tokens
        self.pos = 0
        self.base_addr = base_addr
        self.consts: dict[str, int] = dict(MMIO_CONSTANTS)
        self.vars: dict[str, VarInfo] = {}
        self.next_zp = 0x30       # $0030-$007F for non-param OWSC variables
        self.next_param_zp = 0x80 # $0080-$00BF for function parameter slots
        self.funcs: dict[str, FnInfo] = {}
        self.lines: list[str] = []
        self.label_seq = 0
        self.current_fn: FnInfo | None = None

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

    def alloc_var(self, name: str, vtype: str, line: int, is_param: bool = False) -> VarInfo:
        size = 2 if vtype == "u16" else 1
        if is_param:
            if self.next_param_zp + size > 0xC0:
                raise OWSCError(f"Line {line}: out of Zero-Page parameter space ($0080-$00BF)")
            info = VarInfo(name, vtype, self.next_param_zp, is_param=True)
            self.next_param_zp += size
            self.vars[name] = info
            return info

        if name in self.vars and not self.vars[name].is_param:
            raise OWSCError(f"Line {line}: duplicate variable '{name}'")
        if self.next_zp + size > 0x80:
            raise OWSCError(f"Line {line}: out of Zero-Page variable space ($0030-$007F)")
        info = VarInfo(name, vtype, self.next_zp, is_param=False)
        self.next_zp += size
        self.vars[name] = info
        return info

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
        tok = self.consume()
        if tok.kind in ("NUM", "HEX_DOLLAR", "HEX_0X", "BIN_PCT", "BIN_0B", "CHAR"):
            val = self.parse_int_literal(tok)
        elif tok.kind == "IDENT":
            if tok.value not in self.consts:
                raise OWSCError(f"Line {tok.line}: unknown constant '{tok.value}'")
            val = self.consts[tok.value]
        elif tok.value == "(":
            val = self.eval_const_expr()
            self.consume("PUNCT", ")")
        else:
            raise OWSCError(f"Line {tok.line}: invalid constant expression at '{tok.value}'")

        while (op_tok := self.peek()) is not None and op_tok.value in ("+", "-", "&", "|", "^", "<<", ">>"):
            self.consume()
            rhs = self.eval_const_expr()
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

    def compile_expr_u8_into_r4(self) -> None:
        tok = self.peek()
        if tok is None:
            raise OWSCError("Expected expression")

        if tok.value == "(":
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
                vinfo = self.vars[name]
                self.emit(f"    ldz r4, ${vinfo.zp_addr:02X}")
            elif name in self.consts:
                val = self.consts[name] & 0xFF
                self.emit(f"    ldi r4, #${val:02X}")
            elif self.match("PUNCT", "("):
                args: list[str] = []
                if not self.match("PUNCT", ")"):
                    while True:
                        self.compile_expr_u8_into_r4()
                        lbl_arg = self.new_label("arg")
                        zp_slot = 0xC0 + len(args)
                        if zp_slot >= 0xE0:
                            raise OWSCError(f"Line {ident.line}: too many call arguments")
                        self.emit(f"    stz r4, ${zp_slot:02X} ; {lbl_arg}")
                        args.append(name)
                        if self.match("PUNCT", ")"):
                            break
                        self.consume("PUNCT", ",")

                if name == "mmio_read":
                    if len(args) != 1:
                        raise OWSCError(f"Line {ident.line}: mmio_read(addr) expects 1 arg")
                    self.emit("    ldz r1, $C0")
                    self.emit("    ldi r0, #$80")
                    self.emit("    ld r4, [p0 + 0]")
                elif name == "mem_read":
                    if len(args) != 1:
                        raise OWSCError(f"Line {ident.line}: mem_read(addr_lo) expects 1 arg")
                    self.emit("    ldz r1, $C0")
                    self.emit("    ldi r0, #$00")
                    self.emit("    ld r4, [p0 + 0]")
                elif name in self.funcs:
                    fn_info = self.funcs[name]
                    if len(args) != len(fn_info.params):
                        raise OWSCError(f"Line {ident.line}: '{name}' expects {len(fn_info.params)} args")
                    for idx, (_, _, pvar) in enumerate(fn_info.params):
                        self.emit(f"    ldz r4, ${0xC0 + idx:02X}")
                        self.emit(f"    stz r4, ${pvar.zp_addr:02X}")
                    self.emit(f"    ldi r2, #({name} >> 8)")
                    self.emit(f"    ldi r3, #({name} & $FF)")
                    self.emit("    call p1")
                else:
                    raise OWSCError(f"Line {ident.line}: unknown function '{name}'")
            else:
                raise OWSCError(f"Line {ident.line}: unknown identifier '{name}'")
        else:
            raise OWSCError(f"Line {tok.line}: unexpected token '{tok.value}' in expression")

        while (op_tok := self.peek()) is not None and op_tok.value in (
            "+",
            "-",
            "&",
            "|",
            "^",
            "<<",
            ">>",
        ):
            op = self.consume().value
            slot = 0xE0 + (self.label_seq % 15)
            self.label_seq += 1
            self.emit(f"    stz r4, ${slot:02X}")
            self.compile_expr_u8_into_r4()
            self.emit("    mov r5, r4")
            self.emit(f"    ldz r4, ${slot:02X}")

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
            elif op == "<<":
                lbl_lp = self.new_label("shl")
                lbl_dn = self.new_label("shl_done")
                self.emit(f"{lbl_lp}:")
                self.emit("    cmpi r5, #0")
                self.emit(f"    beq {lbl_dn}")
                self.emit("    shl r4")
                self.emit("    subi r5, #1")
                self.emit(f"    bra {lbl_lp}")
                self.emit(f"{lbl_dn}:")
            elif op == ">>":
                lbl_lp = self.new_label("shr")
                lbl_dn = self.new_label("shr_done")
                self.emit(f"{lbl_lp}:")
                self.emit("    cmpi r5, #0")
                self.emit(f"    beq {lbl_dn}")
                self.emit("    shr r4")
                self.emit("    subi r5, #1")
                self.emit(f"    bra {lbl_lp}")
                self.emit(f"{lbl_dn}:")

    def compile_condition_jump_if_false(self, false_label: str) -> None:
        self.compile_expr_u8_into_r4()
        slot = 0xEF
        self.emit(f"    stz r4, ${slot:02X}")

        cmp_tok = self.peek()
        if cmp_tok is None or cmp_tok.value not in ("==", "!=", "<", "<=", ">", ">="):
            self.emit("    cmpi r4, #0")
            self.emit(f"    beq {false_label}")
            return

        op = self.consume().value
        self.compile_expr_u8_into_r4()
        self.emit("    mov r5, r4")
        self.emit(f"    ldz r4, ${slot:02X}")
        self.emit("    cmp r4, r5")

        if op == "==":
            self.emit(f"    bne {false_label}")
        elif op == "!=":
            self.emit(f"    beq {false_label}")
        elif op == "<":
            self.emit(f"    bcs {false_label}")
        elif op == ">=":
            self.emit(f"    bcc {false_label}")
        elif op == ">":
            self.emit(f"    bcc {false_label}")
            self.emit(f"    beq {false_label}")
        elif op == "<=":
            lbl_ok = self.new_label("le_ok")
            self.emit(f"    bcc {lbl_ok}")
            self.emit(f"    beq {lbl_ok}")
            self.emit(f"    bra {false_label}")
            self.emit(f"{lbl_ok}:")

    def consume_raw_asm_block(self, asm_tok: Token) -> list[str]:
        open_brace = self.consume("PUNCT", "{")
        start_idx = open_brace.end
        depth = 1
        idx = start_idx
        while idx < len(self.source) and depth > 0:
            ch = self.source[idx]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            idx += 1
        if depth != 0:
            raise OWSCError(f"Line {asm_tok.line}: unterminated asm {{ ... }} block")

        raw_block = self.source[start_idx:idx]
        while self.pos < len(self.tokens) and self.tokens[self.pos].end <= idx + 1:
            self.pos += 1

        out_lines: list[str] = []
        for raw_line in raw_block.splitlines():
            code_part = raw_line.split("//", 1)[0].split(";", 1)[0].strip()
            if code_part:
                out_lines.append(f"    {code_part}")
        return out_lines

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
            vinfo = self.alloc_var(name_tok.value, type_tok.value, name_tok.line)
            if self.match("PUNCT", "="):
                self.compile_expr_u8_into_r4()
                self.emit(f"    stz r4, ${vinfo.zp_addr:02X}")
            self.match("PUNCT", ";")
            return

        if tok.kind == "IDENT" and tok.value == "asm":
            asm_tok = self.consume("IDENT", "asm")
            raw_lines = self.consume_raw_asm_block(asm_tok)
            self.lines.extend(raw_lines)
            self.match("PUNCT", ";")
            return

        if tok.kind == "IDENT" and tok.value == "if":
            self.consume("IDENT", "if")
            lbl_else = self.new_label("else")
            lbl_end = self.new_label("endif")
            self.compile_condition_jump_if_false(lbl_else)
            self.parse_block()
            if self.match("IDENT", "else"):
                self.emit(f"    bra {lbl_end}")
                self.emit(f"{lbl_else}:")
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
            self.parse_block()
            self.emit(f"    bra {lbl_top}")
            self.emit(f"{lbl_exit}:")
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

        if tok.kind == "IDENT" and tok.value in self.vars and self.peek(1) and self.peek(1).value in (
            "=",
            "+=",
            "-=",
            "&=",
            "|=",
            "^=",
        ):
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
            elif tok.kind == "IDENT" and tok.value == "fn":
                self.consume("IDENT", "fn")
                fname = self.consume("IDENT").value
                self.consume("PUNCT", "(")

                saved_vars = dict(self.vars)
                params: list[tuple[str, str, VarInfo]] = []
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

                ret_type: str | None = None
                if self.match("ARROW"):
                    ret_type = self.consume("IDENT").value

                finfo = FnInfo(fname, params, ret_type)
                self.funcs[fname] = finfo

                saved_lines = self.lines
                param_summary = ", ".join(f"{n}=${v.zp_addr:02X}" for n, _, v in params)
                self.lines = [f"{fname}: ; params: {param_summary}" if param_summary else f"{fname}:"]
                self.current_fn = finfo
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
        self.emit(".org $FFFE")
        self.emit(".word owsc_entry")
        return "\n".join(self.lines) + "\n"


def compile_owsc(source: str, base_addr: int = 0xC000) -> str:
    tokens = tokenize(source)
    comp = Compiler(source, tokens, base_addr=base_addr)
    return comp.compile_program()


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile OWSC (.owsc) source to OWFC (.owfc) or .bin ROM")
    parser.add_argument("input", type=Path, help="Input .owsc source file")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output .owfc or .bin path")
    parser.add_argument("--bin", action="store_true", help="Assemble output directly into a binary .bin ROM")
    parser.add_argument("--base", type=lambda s: int(s, 0), default=0xC000, help="Base ROM address (default $C000)")
    args = parser.parse_args()

    src = args.input.read_text(encoding="utf-8")
    owfc_text = compile_owsc(src, base_addr=args.base)

    if args.bin:
        if assemble_owfc is None:
            raise OWSCError("Could not import assemble() from asm/owfc.py")
        rom_bytes = assemble_owfc(owfc_text, base_addr=args.base)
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