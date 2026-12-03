#!/usr/bin/env python3
"""OQ-85 emulator: OQ-CORE8 CPU, OQ-DMA, OQ-PPU (tiles + 32 sprites), PSG/IO MMIO, and BMP/PPM/GUI output."""

from __future__ import annotations

import argparse
import struct
from pathlib import Path


def sign8(val: int) -> int:
    val &= 0xFF
    return val - 0x100 if val & 0x80 else val


def rgb222_to_rgb888(c6: int) -> tuple[int, int, int]:
    """Convert 6-bit RGB222 ([5:4]=R, [3:2]=G, [1:0]=B) to 24-bit RGB888."""
    c6 &= 0x3F
    r = ((c6 >> 4) & 0x03) * 85
    g = ((c6 >> 2) & 0x03) * 85
    b = (c6 & 0x03) * 85
    return r, g, b


POCKET_SHADES: list[tuple[int, int, int]] = [
    (216, 226, 204),
    (148, 170, 134),
    (82, 108, 76),
    (28, 42, 26),
]

# Cycles per scanline (64 cycles/line * 262 lines = 16,768 cycles/frame in emulation)
CYCLES_PER_LINE = 64
LINES_PER_FRAME = 262

# Pad bit layout ($8040): [7]Start [6]Select [5]B [4]A [3]Right [2]Left [1]Down [0]Up
PAD_BIT_UP = 1 << 0
PAD_BIT_DOWN = 1 << 1
PAD_BIT_LEFT = 1 << 2
PAD_BIT_RIGHT = 1 << 3
PAD_BIT_A = 1 << 4
PAD_BIT_B = 1 << 5
PAD_BIT_SELECT = 1 << 6
PAD_BIT_START = 1 << 7


class OQ85Emulator:
    def __init__(self, station_mode: bool = False) -> None:
        self.station_mode = station_mode
        self.mem = bytearray(65536)
        self.r = [0] * 8  # R0..R7; R7 = SP into $0100-$01FF
        self.pc = 0xC000
        self.flag_z = 0
        self.flag_c = 0
        self.flag_n = 0
        self.flag_v = 0
        self.flag_i = 0
        self.halted = False
        self.cycles = 0
        self._line_cycle_acc = 0

        # PPU registers ($8000-$801F)
        self.ppu_ctrl = 0x00
        self.ppu_stat = 0x00
        self.ppu_scx = 0x00
        self.ppu_scy = 0x00
        self.ppu_ly = 0
        self.ppu_lyc = 0x00
        self.ppu_tile_hi = 0x60
        self.ppu_map_hi = 0x70
        self.ppu_oam_hi = 0x78
        self.ppu_pal = [rgb222_to_rgb888(i * 4) for i in range(16)]

        # Pending peripheral IRQ latches
        self._irq_ppu_vblank = False
        self._irq_ppu_lyc = False
        self._irq_dma_done = False
        self._irq_link = False

        # PSG & IO/Link shadow registers ($8020-$806F)
        self.psg_regs = bytearray(17)   # $8020-$8030
        self.pad_state = 0x00          # $8040
        self.link_data = 0x00          # $8060
        self.link_ctrl = 0x00          # $8061

        # DMA registers ($8070-$8076)
        self.dma_src = 0x0000
        self.dma_dst = 0x0000
        self.dma_len = 0x0000
        self.dma_ctrl = 0x00

    def load_rom(self, data: bytes, base_addr: int = 0xC000) -> None:
        if base_addr == 0xC000 and len(data) == 0x4000:
            self.mem[0xC000:0x10000] = data
        else:
            for i, b in enumerate(data):
                self.mem[(base_addr + i) & 0xFFFF] = b

        vec = self.mem[0xFFFE] | (self.mem[0xFFFF] << 8)
        self.pc = vec if vec != 0 else (base_addr & 0xFFFF)

    def _pack_flags(self) -> int:
        return (
            (self.flag_z & 1)
            | ((self.flag_c & 1) << 1)
            | ((self.flag_n & 1) << 2)
            | ((self.flag_v & 1) << 3)
            | ((self.flag_i & 1) << 4)
        )

    def _unpack_flags(self, flg: int) -> None:
        self.flag_z = flg & 1
        self.flag_c = (flg >> 1) & 1
        self.flag_n = (flg >> 2) & 1
        self.flag_v = (flg >> 3) & 1
        self.flag_i = (flg >> 4) & 1

    def _advance_ppu(self, elapsed: int) -> None:
        if elapsed <= 0:
            return
        self._line_cycle_acc += elapsed
        while self._line_cycle_acc >= CYCLES_PER_LINE:
            self._line_cycle_acc -= CYCLES_PER_LINE
            self.ppu_ly = (self.ppu_ly + 1) % LINES_PER_FRAME

            vblank_line = 200 if (self.station_mode or (self.ppu_ctrl & 0x03) == 1) else 100
            if self.ppu_ly >= vblank_line:
                self.ppu_stat |= 0x80
            else:
                self.ppu_stat &= ~0x80

            if self.ppu_ly == vblank_line:
                self.ppu_stat |= 0x02
                if self.ppu_ctrl & 0x40:
                    self._irq_ppu_vblank = True

            if self.ppu_ly == (self.ppu_lyc & 0xFF):
                self.ppu_stat |= 0x04
                if self.ppu_ctrl & 0x20:
                    self._irq_ppu_lyc = True

    def _tick(self, delta_cycles: int) -> None:
        self.cycles += delta_cycles
        self._advance_ppu(delta_cycles)

    def _service_irq_if_ready(self) -> bool:
        pending = self._irq_ppu_vblank or self._irq_ppu_lyc or self._irq_dma_done or self._irq_link
        if not pending:
            return False

        if self.halted:
            self.halted = False

        if not self.flag_i:
            return False

        vec = self.mem[0xFFFE] | (self.mem[0xFFFF] << 8)
        if vec == 0:
            return False

        self.push8((self.pc >> 8) & 0xFF)
        self.push8(self.pc & 0xFF)
        self.push8(self._pack_flags())
        self.flag_i = 0
        self.pc = vec
        self._tick(4)
        return True

    def execute_dma(self) -> None:
        """Run OQ-DMA copy or fill synchronously (1 byte/cycle equivalent)."""
        is_fill = bool(self.dma_ctrl & 0x02)
        dst_inc = bool(self.dma_ctrl & 0x01)
        irq_on_done = bool(self.dma_ctrl & 0x40)
        count = self.dma_len if self.dma_len > 0 else 0x10000
        fill_val = self.dma_src & 0xFF
        src_addr = self.dma_src & 0xFFFF
        dst_addr = self.dma_dst & 0xFFFF

        for _ in range(count):
            val = fill_val if is_fill else self.mem[src_addr & 0xFFFF]
            if dst_addr < 0xC000:
                if 0x8000 <= dst_addr <= 0x80FF:
                    self.write_mmio(dst_addr, val)
                else:
                    self.mem[dst_addr] = val
            if not is_fill:
                src_addr = (src_addr + 1) & 0xFFFF
            if dst_inc:
                dst_addr = (dst_addr + 1) & 0xFFFF
            self._tick(1)

        self.dma_src = src_addr
        self.dma_dst = dst_addr
        self.dma_len = 0
        self.dma_ctrl &= ~0x80
        if irq_on_done:
            self._irq_dma_done = True

    def write_mmio(self, addr: int, val: int) -> None:
        val &= 0xFF
        if 0x8000 <= addr <= 0x801F:
            off = addr - 0x8000
            if off == 0x00:
                self.ppu_ctrl = val
            elif off == 0x01:
                if val & 0x04:
                    self.ppu_stat &= ~0x04
                    self._irq_ppu_lyc = False
                if val & 0x02:
                    self.ppu_stat &= ~0x02
                    self._irq_ppu_vblank = False
            elif off == 0x02:
                self.ppu_scx = val
            elif off == 0x03:
                self.ppu_scy = val
            elif off == 0x05:
                self.ppu_lyc = val
            elif off == 0x06:
                self.ppu_tile_hi = val
            elif off == 0x07:
                self.ppu_map_hi = val
            elif off == 0x08:
                self.ppu_oam_hi = val
            elif 0x10 <= off <= 0x1F:
                self.ppu_pal[off - 0x10] = rgb222_to_rgb888(val)
        elif 0x8020 <= addr <= 0x8030:
            self.psg_regs[addr - 0x8020] = val
        elif addr == 0x8040:
            self.pad_state = val
        elif addr == 0x8060:
            self.link_data = val
        elif addr == 0x8061:
            start = bool(val & 0x80)
            irq_en = bool(val & 0x20)
            self.link_ctrl = val & ~0x80
            if start:
                self.link_data = ((self.link_data << 1) | (self.link_data >> 7)) & 0xFF
                if irq_en:
                    self._irq_link = True
        elif 0x8070 <= addr <= 0x8076:
            off = addr - 0x8070
            if off == 0x00:
                self.dma_src = (self.dma_src & 0xFF00) | val
            elif off == 0x01:
                self.dma_src = (self.dma_src & 0x00FF) | (val << 8)
            elif off == 0x02:
                self.dma_dst = (self.dma_dst & 0xFF00) | val
            elif off == 0x03:
                self.dma_dst = (self.dma_dst & 0x00FF) | (val << 8)
            elif off == 0x04:
                self.dma_len = (self.dma_len & 0xFF00) | val
            elif off == 0x05:
                self.dma_len = (self.dma_len & 0x00FF) | (val << 8)
            elif off == 0x06:
                self.dma_ctrl = val
                if val & 0x80:
                    self.execute_dma()

    def read_mmio(self, addr: int) -> int:
        if 0x8000 <= addr <= 0x801F:
            off = addr - 0x8000
            if off == 0x00:
                return self.ppu_ctrl
            if off == 0x01:
                return self.ppu_stat
            if off == 0x02:
                return self.ppu_scx
            if off == 0x03:
                return self.ppu_scy
            if off == 0x04:
                return self.ppu_ly & 0xFF
            if off == 0x05:
                return self.ppu_lyc
            if off == 0x06:
                return self.ppu_tile_hi
            if off == 0x07:
                return self.ppu_map_hi
            if off == 0x08:
                return self.ppu_oam_hi
            if 0x10 <= off <= 0x1F:
                r, g, b = self.ppu_pal[off - 0x10]
                return ((r // 85) << 4) | ((g // 85) << 2) | (b // 85)
        if 0x8020 <= addr <= 0x8030:
            return self.psg_regs[addr - 0x8020]
        if addr == 0x8040:
            return self.pad_state
        if addr == 0x8060:
            return self.link_data
        if addr == 0x8061:
            return self.link_ctrl
        if 0x8070 <= addr <= 0x8076:
            off = addr - 0x8070
            if off == 0x00:
                return self.dma_src & 0xFF
            if off == 0x01:
                return (self.dma_src >> 8) & 0xFF
            if off == 0x02:
                return self.dma_dst & 0xFF
            if off == 0x03:
                return (self.dma_dst >> 8) & 0xFF
            if off == 0x04:
                return self.dma_len & 0xFF
            if off == 0x05:
                return (self.dma_len >> 8) & 0xFF
            if off == 0x06:
                return self.dma_ctrl
        return self.mem[addr]

    def write_mem(self, addr: int, val: int) -> None:
        addr &= 0xFFFF
        val &= 0xFF
        if 0x8000 <= addr <= 0x80FF:
            self.write_mmio(addr, val)
        elif addr < 0xC000:
            self.mem[addr] = val

    def read_mem(self, addr: int) -> int:
        addr &= 0xFFFF
        if 0x8000 <= addr <= 0x80FF:
            return self.read_mmio(addr)
        return self.mem[addr]

    def get_ptr(self, pid: int) -> int:
        if pid == 0:
            return ((self.r[0] << 8) | self.r[1]) & 0xFFFF
        if pid == 1:
            return ((self.r[2] << 8) | self.r[3]) & 0xFFFF
        if pid == 2:
            return ((self.r[4] << 8) | self.r[5]) & 0xFFFF
        return ((self.r[6] << 8) | self.r[7]) & 0xFFFF

    def set_ptr(self, pid: int, val: int) -> None:
        val &= 0xFFFF
        hi, lo = (val >> 8) & 0xFF, val & 0xFF
        if pid == 0:
            self.r[0], self.r[1] = hi, lo
        elif pid == 1:
            self.r[2], self.r[3] = hi, lo
        elif pid == 2:
            self.r[4], self.r[5] = hi, lo

    def push8(self, val: int) -> None:
        self.mem[0x0100 | self.r[7]] = val & 0xFF
        self.r[7] = (self.r[7] - 1) & 0xFF

    def pop8(self) -> int:
        self.r[7] = (self.r[7] + 1) & 0xFF
        return self.mem[0x0100 | self.r[7]]

    def cond_met(self, cnd: int) -> bool:
        return {
            0: bool(self.flag_z),
            1: not bool(self.flag_z),
            2: bool(self.flag_c),
            3: not bool(self.flag_c),
            4: bool(self.flag_n),
            5: not bool(self.flag_n),
            6: bool(self.flag_v),
            7: True,
        }.get(cnd, True)

    def set_zn(self, val: int) -> None:
        v = val & 0xFF
        self.flag_z = 1 if v == 0 else 0
        self.flag_n = 1 if (v & 0x80) else 0

    def step(self) -> None:
        if self._service_irq_if_ready():
            return

        if self.halted:
            self._tick(1)
            return

        lo = self.read_mem(self.pc)
        hi = self.read_mem((self.pc + 1) & 0xFFFF)
        next_pc = (self.pc + 2) & 0xFFFF
        self.pc = next_pc
        self._tick(2)

        op = (hi >> 3) & 0x1F
        rd = hi & 0x07
        cnd = hi & 0x07
        rs = (lo >> 5) & 0x07
        pid = (lo >> 6) & 0x03
        o6 = lo & 0x3F
        i8 = lo
        a_val = self.r[rd]
        b_val = self.r[rs]

        if op == 0x00:
            pass
        elif op == 0x01:
            self.r[rd] = i8
            self.set_zn(i8)
        elif op == 0x02:
            self.r[rd] = b_val
            self.set_zn(b_val)
        elif op == 0x03:
            v = self.read_mem(i8)
            self.r[rd] = v
            self.set_zn(v)
        elif op == 0x04:
            self.write_mem(i8, a_val)
        elif op == 0x05:
            v = self.read_mem((self.get_ptr(pid) + o6) & 0xFFFF)
            self.r[rd] = v
            self.set_zn(v)
        elif op == 0x06:
            self.write_mem((self.get_ptr(pid) + o6) & 0xFFFF, a_val)
        elif op == 0x07:
            ptr = self.get_ptr(pid)
            v = self.read_mem(ptr)
            self.r[rd] = v
            self.set_zn(v)
            self.set_ptr(pid, ptr + 1)
        elif op == 0x08:
            ptr = self.get_ptr(pid)
            self.write_mem(ptr, a_val)
            self.set_ptr(pid, ptr + 1)
        elif op == 0x09:
            self.push8(a_val)
        elif op == 0x0A:
            v = self.pop8()
            self.r[rd] = v
            self.set_zn(v)
        elif op == 0x0B:
            s = a_val + b_val
            res = s & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 1 if s > 0xFF else 0
            self.flag_v = 1 if (~(a_val ^ b_val) & (a_val ^ res) & 0x80) else 0
        elif op == 0x0C:
            s = a_val + i8
            res = s & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 1 if s > 0xFF else 0
            self.flag_v = 1 if (~(a_val ^ i8) & (a_val ^ res) & 0x80) else 0
        elif op == 0x0D:
            s = a_val + b_val + self.flag_c
            res = s & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 1 if s > 0xFF else 0
            self.flag_v = 1 if (~(a_val ^ b_val) & (a_val ^ res) & 0x80) else 0
        elif op == 0x0E:
            d = a_val - b_val
            res = d & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 0 if d < 0 else 1
            self.flag_v = 1 if ((a_val ^ b_val) & (a_val ^ res) & 0x80) else 0
        elif op == 0x0F:
            d = a_val - i8
            res = d & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 0 if d < 0 else 1
            self.flag_v = 1 if ((a_val ^ i8) & (a_val ^ res) & 0x80) else 0
        elif op == 0x10:
            d = a_val - b_val - (1 - self.flag_c)
            res = d & 0xFF
            self.r[rd] = res
            self.set_zn(res)
            self.flag_c = 0 if d < 0 else 1
        elif op == 0x11:
            d = a_val - b_val
            self.set_zn(d & 0xFF)
            self.flag_c = 0 if d < 0 else 1
        elif op == 0x12:
            d = a_val - i8
            self.set_zn(d & 0xFF)
            self.flag_c = 0 if d < 0 else 1
        elif op == 0x13:
            res = a_val & b_val
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x14:
            res = a_val & i8
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x15:
            res = a_val | b_val
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x16:
            res = a_val | i8
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x17:
            res = a_val ^ b_val
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x18:
            self.flag_c = (a_val >> 7) & 1
            res = (a_val << 1) & 0xFF
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x19:
            self.flag_c = a_val & 1
            res = (a_val >> 1) & 0xFF
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x1A:
            old_c = self.flag_c
            self.flag_c = (a_val >> 7) & 1
            res = ((a_val << 1) | old_c) & 0xFF
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x1B:
            old_c = self.flag_c
            self.flag_c = a_val & 1
            res = ((old_c << 7) | (a_val >> 1)) & 0xFF
            self.r[rd] = res
            self.set_zn(res)
        elif op == 0x1C:
            if self.cond_met(cnd):
                self.pc = (next_pc + sign8(i8)) & 0xFFFF
        elif op == 0x1D:
            self.pc = self.get_ptr(i8 & 0x03)
        elif op == 0x1E:
            target = self.get_ptr(i8 & 0x03)
            self.push8((next_pc >> 8) & 0xFF)
            self.push8(next_pc & 0xFF)
            self.pc = target
        elif op == 0x1F:
            sub = i8 & 0x07
            if sub == 0:
                self.flag_i = 0
            elif sub == 1:
                self.flag_i = 1
            elif sub == 2:
                lo_ret = self.pop8()
                hi_ret = self.pop8()
                self.pc = ((hi_ret << 8) | lo_ret) & 0xFFFF
            elif sub == 3:
                flg = self.pop8()
                self._unpack_flags(flg)
                lo_ret = self.pop8()
                hi_ret = self.pop8()
                self.pc = ((hi_ret << 8) | lo_ret) & 0xFFFF
            elif sub == 4:
                self.halted = True

    def run(self, max_steps: int = 10000) -> None:
        for _ in range(max_steps):
            self.step()
            if self.halted:
                break

    def run_frame(self, steps_per_frame: int = 2000) -> None:
        """Advance emulation across one display frame slice."""
        self.halted = False
        self.run(max_steps=steps_per_frame)

    def render_frame(self, station_mode: bool = False) -> tuple[int, int, list[tuple[int, int, int]]]:
        """Render 2:1 landscape framebuffer (200x100 Pocket or 400x200 Station) + OAM sprites."""
        use_station = station_mode or self.station_mode
        width = 400 if use_station else 200
        height = 200 if use_station else 100
        bg_en = bool(self.ppu_ctrl & 0x04)
        fb: list[tuple[int, int, int]] = []

        for y in range(height):
            eff_y = (y + self.ppu_scy) & 0xFF
            tile_row_idx = eff_y >> 3
            fine_y = eff_y & 0x07
            for x in range(width):
                eff_x = (x + self.ppu_scx) & 0xFF
                tile_col_idx = eff_x >> 3
                fine_x = eff_x & 0x07

                if not bg_en:
                    color = self.ppu_pal[0] if use_station else POCKET_SHADES[0]
                else:
                    map_addr = ((self.ppu_map_hi << 8) | (tile_row_idx << 5) | tile_col_idx) & 0xFFFF
                    tile_id = self.mem[map_addr]
                    tile_addr = ((self.ppu_tile_hi << 8) | (tile_id << 3) | fine_y) & 0xFFFF
                    row_byte = self.mem[tile_addr]
                    shift = (3 - (fine_x >> 1)) * 2
                    shade = (row_byte >> shift) & 0x03
                    color = self.ppu_pal[shade] if use_station else POCKET_SHADES[shade]
                fb.append(color)

        oam_base = (self.ppu_oam_hi << 8) & 0xFFFF
        spr_en = bool(self.ppu_ctrl & 0x08) or (self.mem[(oam_base + 1) & 0xFFFF] != 0)
        if spr_en:
            tall_spr = bool(self.ppu_ctrl & 0x10)
            spr_h = 16 if tall_spr else 8
            for idx in range(31, -1, -1):
                entry = (oam_base + idx * 4) & 0xFFFF
                sy = self.mem[entry]
                sx = self.mem[(entry + 1) & 0xFFFF]
                st_id = self.mem[(entry + 2) & 0xFFFF]
                s_attr = self.mem[(entry + 3) & 0xFFFF]
                if s_attr & 0x80:
                    continue
                flip_x = bool(s_attr & 0x40)
                flip_y = bool(s_attr & 0x20)
                for dy in range(spr_h):
                    py_coord = sy + dy
                    if 0 <= py_coord < height:
                        eff_dy = (spr_h - 1 - dy) if flip_y else dy
                        tile_num = (st_id + (eff_dy >> 3)) & 0xFF
                        row_y = eff_dy & 0x07
                        t_addr = ((self.ppu_tile_hi << 8) | (tile_num << 3) | row_y) & 0xFFFF
                        row_b = self.mem[t_addr]
                        for dx in range(8):
                            px_coord = sx + dx
                            if 0 <= px_coord < width:
                                eff_dx = (7 - dx) if flip_x else dx
                                sh = (3 - (eff_dx >> 1)) * 2
                                shade = (row_b >> sh) & 0x03
                                if shade != 0:
                                    color = self.ppu_pal[shade] if use_station else POCKET_SHADES[shade]
                                    fb[py_coord * width + px_coord] = color

        return width, height, fb


def save_bmp(path: Path, width: int, height: int, fb: list[tuple[int, int, int]]) -> None:
    """Save framebuffer as a standard 24-bit Windows .bmp file."""
    row_stride = (width * 3 + 3) & ~3
    pixel_bytes = row_stride * height
    file_size = 54 + pixel_bytes

    bmp_header = struct.pack(
        "<2sIHHI IIIHHIIIIII",
        b"BM",
        file_size,
        0,
        0,
        54,
        40,
        width,
        height,
        1,
        24,
        0,
        pixel_bytes,
        2835,
        2835,
        0,
        0,
    )

    body = bytearray(pixel_bytes)
    for y in range(height):
        src_row = (height - 1 - y) * width
        dst_off = y * row_stride
        for x in range(width):
            r, g, b = fb[src_row + x]
            body[dst_off + x * 3] = b
            body[dst_off + x * 3 + 1] = g
            body[dst_off + x * 3 + 2] = r

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bmp_header + bytes(body))


def save_ppm(path: Path, width: int, height: int, fb: list[tuple[int, int, int]]) -> None:
    header = f"P6\n{width} {height}\n255\n".encode("ascii")
    body = bytearray(width * height * 3)
    for idx, (r, g, b) in enumerate(fb):
        body[idx * 3] = r
        body[idx * 3 + 1] = g
        body[idx * 3 + 2] = b
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(body))


def _fb_to_photo_rows(width: int, height: int, fb: list[tuple[int, int, int]]) -> str:
    rows = []
    for y in range(height):
        row_colors = [f"#{r:02x}{g:02x}{b:02x}" for (r, g, b) in fb[y * width : (y + 1) * width]]
        rows.append("{" + " ".join(row_colors) + "}")
    return " ".join(rows)


def try_show_window(
    emu: OQ85Emulator,
    rom_bytes: bytes,
    base_addr: int,
    base_pad: int,
    station_mode: bool,
    scale: int = 3,
) -> bool:
    """Open an interactive Tkinter window with live keyboard-to-pad ($8040) polling."""
    try:
        import tkinter as tk
    except Exception:
        return False

    key_to_bit = {
        "Up": PAD_BIT_UP,
        "w": PAD_BIT_UP,
        "W": PAD_BIT_UP,
        "Down": PAD_BIT_DOWN,
        "s": PAD_BIT_DOWN,
        "S": PAD_BIT_DOWN,
        "Left": PAD_BIT_LEFT,
        "a": PAD_BIT_LEFT,
        "A": PAD_BIT_LEFT,
        "Right": PAD_BIT_RIGHT,
        "d": PAD_BIT_RIGHT,
        "D": PAD_BIT_RIGHT,
        "z": PAD_BIT_A,
        "Z": PAD_BIT_A,
        "j": PAD_BIT_A,
        "J": PAD_BIT_A,
        "x": PAD_BIT_B,
        "X": PAD_BIT_B,
        "k": PAD_BIT_B,
        "K": PAD_BIT_B,
        "Shift_L": PAD_BIT_SELECT,
        "Shift_R": PAD_BIT_SELECT,
        "Return": PAD_BIT_START,
        "space": PAD_BIT_START,
    }

    try:
        width, height, fb = emu.render_frame(station_mode=station_mode)
        root = tk.Tk()
        root.title(f"OQ-85 Live ({width}x{height} 2:1) — Arrows/WASD=DPad, Z/J=A, X/K=B, Enter=Start, R=Reset")

        status_var = tk.StringVar()
        canvas = tk.Canvas(root, width=width * scale, height=height * scale, highlightthickness=0)
        canvas.pack()
        status_lbl = tk.Label(root, textvariable=status_var, anchor="w", padx=6)
        status_lbl.pack(fill="x")

        img = tk.PhotoImage(width=width, height=height)
        img.put(_fb_to_photo_rows(width, height, fb))
        scaled = img.zoom(scale, scale)
        canvas.create_image(0, 0, anchor="nw", image=scaled)

        held_bits = 0

        def refresh_pad() -> None:
            emu.pad_state = (base_pad | held_bits) & 0xFF

        def reset_emu() -> None:
            nonlocal held_bits
            held_bits = 0
            emu.__init__(station_mode=station_mode)
            emu.load_rom(rom_bytes, base_addr=base_addr)
            refresh_pad()
            emu.run_frame(steps_per_frame=2500)

        def on_key_press(event: object) -> None:
            nonlocal held_bits
            keysym = getattr(event, "keysym", "")
            if keysym in ("r", "R"):
                reset_emu()
                return
            if keysym == "Escape":
                root.destroy()
                return
            bit = key_to_bit.get(keysym)
            if bit is not None:
                held_bits |= bit
                refresh_pad()

        def on_key_release(event: object) -> None:
            nonlocal held_bits
            keysym = getattr(event, "keysym", "")
            bit = key_to_bit.get(keysym)
            if bit is not None:
                held_bits &= ~bit
                refresh_pad()

        root.bind("<KeyPress>", on_key_press)
        root.bind("<KeyRelease>", on_key_release)

        def tick_frame() -> None:
            nonlocal scaled
            refresh_pad()
            emu.run_frame(steps_per_frame=1500)
            w, h, frame_fb = emu.render_frame(station_mode=station_mode)
            img.put(_fb_to_photo_rows(w, h, frame_fb))
            scaled = img.zoom(scale, scale)
            canvas.itemconfigure(1, image=scaled)
            status_var.set(
                f"PAD=${emu.pad_state:02X} | PC=${emu.pc:04X} | LY={emu.ppu_ly:3d} | Cycles={emu.cycles}"
            )
            root.after(16, tick_frame)

        root.after(16, tick_frame)
        root.mainloop()
        return True
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an OQ-85 .bin ROM with optional display output")
    parser.add_argument("rom", type=Path, help="Path to assembled .bin file")
    parser.add_argument("--base", type=lambda s: int(s, 0), default=0xC000, help="Load address")
    parser.add_argument("--max-steps", type=int, default=10000, help="Max instructions to execute")
    parser.add_argument("--frames", type=int, default=1, help="Number of frame slices to advance in batch mode")
    parser.add_argument("--pad", type=lambda s: int(s, 0), default=0x00, help="Initial PAD_STATE ($8040) byte")
    parser.add_argument("--dump-zp", action="store_true", help="Print non-zero Zero-Page bytes")
    parser.add_argument("--station", action="store_true", help="Render 400x200 Station mode instead of 200x100 Pocket")
    parser.add_argument("--bmp", type=Path, default=None, help="Save rendered frame to a Windows-viewable .bmp image")
    parser.add_argument("--ppm", type=Path, default=None, help="Save rendered frame to a .ppm image")
    parser.add_argument("--window", action="store_true", help="Open an interactive GUI window with keyboard pad input")
    args = parser.parse_args()

    rom_bytes = args.rom.read_bytes()
    emu = OQ85Emulator(station_mode=args.station)
    emu.pad_state = args.pad & 0xFF
    emu.load_rom(rom_bytes, base_addr=args.base)

    for _ in range(max(1, args.frames)):
        emu.halted = False
        emu.run(max_steps=args.max_steps)

    print(f"Halted={emu.halted} | Cycles={emu.cycles} | PC=${emu.pc:04X} | LY={emu.ppu_ly} | PAD=${emu.pad_state:02X}")
    print("Registers:", " ".join(f"R{i}=${v:02X}" for i, v in enumerate(emu.r)))
    print(f"Flags: Z={emu.flag_z} C={emu.flag_c} N={emu.flag_n} V={emu.flag_v} I={emu.flag_i}")
    print(f"Zero-Page[$0010] = ${emu.mem[0x0010]:02X} ({emu.mem[0x0010]})")

    if args.dump_zp:
        nz = [(a, emu.mem[a]) for a in range(0x0100) if emu.mem[a] != 0]
        print("Non-zero ZP:", ", ".join(f"${a:02X}=${v:02X}" for a, v in nz) or "(none)")

    width, height, fb = emu.render_frame(station_mode=args.station)
    if args.bmp:
        save_bmp(args.bmp, width, height, fb)
        print(f"Saved {width}x{height} BMP frame -> {args.bmp}")
    if args.ppm:
        save_ppm(args.ppm, width, height, fb)
        print(f"Saved {width}x{height} PPM frame -> {args.ppm}")

    if args.window:
        opened = try_show_window(
            emu=emu,
            rom_bytes=rom_bytes,
            base_addr=args.base,
            base_pad=args.pad & 0xFF,
            station_mode=args.station,
        )
        if not opened:
            print("No GUI display detected in shell; use --bmp lang/oq85_kit.bmp to inspect the rendered frame.")


if __name__ == "__main__":
    main()