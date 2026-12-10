"""Debug help for OQ85.exe: where the chip is, by name.

The board ROM's map (owl.map.json, written by tools/build_owl.py and shipped next to the ROMs) names every function of
OWL's core, its pages and the system ROM.  `Where` turns the program counter and the mapper's registers into
"OWL page tray: tray_add" and keeps the last places outside the system ROM, so an error screen (E1-E9) can say what
called it.  F9 in a game window shows it and writes debug.txt; the app also does that by itself when the error screen
comes up or the chip stops.
"""
from __future__ import annotations

import bisect
import json
from collections import deque
from pathlib import Path

ERRORS = {1: "RAM test failed", 2: "system ROM checksum bad", 3: "chip ID wrong", 4: "board ROM bad (no OWL)",
          5: "memory card damaged", 9: "a program called a system routine this ROM lacks"}


class _Syms:
    def __init__(self, labels: dict):
        items = sorted((v, k) for k, v in labels.items() if isinstance(v, int))
        self.addr = [a for a, _ in items]
        self.name = [n for _, n in items]

    def at(self, pc: int) -> tuple[str, int] | None:
        i = bisect.bisect_right(self.addr, pc) - 1
        return (self.name[i], pc - self.addr[i]) if i >= 0 else None


class Where:
    def __init__(self, map_path: Path | None, rom=None):
        """rom: the board ROM's bytes (checks return addresses found on the stack)."""
        self.rom = rom
        self.parts: dict = {}
        self.sysrom = None
        self.pages: list[tuple[int, int, str]] = []         # (rom page, entry, part) for slot B
        self.recent: deque = deque(maxlen=16)
        if map_path and map_path.is_file():
            try:
                self.load(json.loads(map_path.read_text()))
            except (OSError, ValueError, KeyError):
                pass

    def load(self, mp: dict) -> None:
        for part, v in mp.items():
            self.parts[part] = _Syms(v.get("labels", {}))
            if part == "sysrom":
                self.sysrom = self.parts[part]
            elif part != "core" and "rom_page" in v:
                self.pages.append((v["rom_page"], v["entry"], part))
        self.pages.sort()
        self.error_lo = mp.get("sysrom", {}).get("labels", {}).get("sys_error")
        self.error_hi = mp.get("sysrom", {}).get("labels", {}).get("fletch")

    # ---- naming a place
    def name(self, pc: int, regs: list[int]) -> str:
        """regs: the mapper's $FFE0-$FFEF."""
        src_a, base_a, page_a, src_b, base_b, page_b = regs[:6]
        if pc >= 0xC000:
            return "system ROM" + self._fn(self.sysrom, pc)
        if 0x8000 <= pc < 0xA000:
            if (src_a, base_a, page_a) == (0, 0, 0) and "core" in self.parts:
                return "OWL core" + self._fn(self.parts["core"], pc)
            return f"slot A ({self._src(src_a)}, bank {base_a}, page {page_a})"
        if 0xA000 <= pc < 0xC000:
            if (src_b, base_b) == (0, 0):
                cands = [(e, p) for n, e, p in self.pages if n == page_b and e <= pc]
                if cands:
                    part = max(cands)[1]
                    return f"OWL page {part}" + self._fn(self.parts[part], pc)
            return f"slot B ({self._src(src_b)}, bank {base_b}, page {page_b})"
        return "RAM"

    @staticmethod
    def _src(s: int) -> str:
        return ("board ROM", "side card", "top slot", "device RAM")[s & 3]

    @staticmethod
    def _fn(syms, pc: int) -> str:
        if syms is None:
            return ""
        hit = syms.at(pc)
        return f": {hit[0]}" + (f"+{hit[1]}" if hit[1] else "") if hit else ""

    # ---- watching
    def caller(self, emu, regs: list[int]) -> tuple[int, str] | None:
        """While the chip is in the system ROM (the OWL kit, an error): the newest return address on the stack that
        is in OWL's code.  CALL pushes the high byte, then the low byte, at $0100 + r7 going down."""
        sp, mem = emu.r[7], emu.mem
        for i in range(sp + 1, 0xFF):
            a = mem[0x100 + i] | (mem[0x101 + i] << 8)
            if 0x8100 <= a < 0xC000 and self.is_call(a - 2, regs):
                here = self.name(a - 2, regs)
                if ": " in here:
                    return a - 2, here
        return None

    def is_call(self, at: int, regs: list[int]) -> bool:
        """Is there a CALL (`call p0/p1/p2`: bytes 0-2, $F0) at `at` in board ROM?  Without the ROM, say yes."""
        rom = self.rom
        if rom is None:
            return True
        slot_b = at >= 0xA000
        src, base, page = regs[3:6] if slot_b else regs[0:3]
        if src != 0:
            return False
        off = base * 0x4000 + page * 0x2000 + (at - (0xA000 if slot_b else 0x8000))
        return 0 <= off < len(rom) - 1 and rom[off + 1] == 0xF0 and rom[off] <= 2

    def frame(self, emu, regs: list[int]) -> None:
        """Called once a frame: keeps the last places outside the system ROM."""
        pc = emu.pc
        hit = (pc, self.name(pc, regs)) if pc < 0xC000 else self.caller(emu, regs)
        if hit and (not self.recent or self.recent[-1][1] != hit[1]):
            self.recent.append(hit)

    def on_error_screen(self, pc: int) -> bool:
        return self.error_lo is not None and self.error_hi is not None and self.error_lo <= pc < self.error_hi

    def report(self, emu, regs: list[int], frames: int) -> str:
        pc = emu.pc
        lines = [f"OQ 85 debug report, frame {frames}",
                 f"PC ${pc:04X}  {self.name(pc, regs)}",
                 "registers " + " ".join(f"r{i}=${v:02X}" for i, v in enumerate(emu.r)),
                 "mapper    " + " ".join(f"{n}={v}" for n, v in zip(("SRC_A", "BASE_A", "PAGE_A", "SRC_B", "BASE_B",
                                                                         "PAGE_B"), regs[:6])),
                 f"halted    {emu.halted}"]
        if pc >= 0xC000:
            c = self.caller(emu, regs)
            if c:
                lines.append(f"called from ${c[0]:04X}  {c[1]} (from the stack)")
        if self.on_error_screen(pc) or emu.halted:
            code = emu.mem[0]
            if code in ERRORS:
                lines.append(f"error     E{code}: {ERRORS[code]}")
        if self.recent:
            lines.append("last places outside the system ROM (newest last):")
            lines += [f"  ${p:04X}  {n}" for p, n in self.recent]
        return "\n".join(lines) + "\n"

    def summary(self, emu, regs: list[int]) -> str:
        pc = emu.pc
        s = f"PC ${pc:04X} {self.name(pc, regs)}"
        if self.on_error_screen(pc) or emu.halted:
            code = emu.mem[0]
            if code in ERRORS:
                s = f"E{code} ({ERRORS[code]})"
            if self.recent:
                s += f" after {self.recent[-1][1]}"
        return s
