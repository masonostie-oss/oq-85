#!/usr/bin/env python3
"""OQ 85 emulator, REV3: a cycle-exact model of the RTL (oq_top).

One call to cycle() is one system cycle (8 MHz, one 400x200 screen):

  1. bus phase   the bus master (CPU, or DMA once it owns the bus) does its read and
                 write for this cycle, exactly like sub 0-1 of oq_top.  Reads see the
                 state left by the previous edge.  A write lands before the edge.
  2. edge        PPU, DMA, pad/link and the CPU state machine advance one step.  The PPU
                 reads VRAM here (sub 2-3 slot), so it sees this cycle's CPU write.
                 Interrupt pulses made at this edge are seen by the CPU at the next edge.

The CPU is modelled as the same 12-state machine as oq_core8, so cycle counts, bus
timing, stalls and interrupts come out the same as the RTL.  tools/trace_diff.py
compares this emulator's trace against the RTL testbench (sim/tb_trace.sv).

All constants come from spec/oq85_spec.json through tools/oq85_spec_gen.py.

This Python model is the REFERENCE the tests check everything against (the RTL, the fast C core emu/fast/oq85core.c).
It is not for playing: to run the OQ 85, use OQ85.exe (the fast core).  Rule: change this file first, then port the
change to the C core and run tools/test_fast.py.
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
import zlib
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
for _p in (_ROOT / "tools", Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
try:
    import oq85_spec_gen as SPEC  # generated from spec/oq85_spec.json
except ImportError as exc:  # pragma: no cover
    raise SystemExit("oq85_emu: cannot import tools/oq85_spec_gen.py (run: python3 tools/gen_spec.py)") from exc

PC_RESET = SPEC.PC_RESET
SP_RESET = SPEC.SP_RESET
IRQ_VEC = SPEC.IRQ_VECTOR
VIDEO = SPEC.VIDEO
V_TOTAL = VIDEO["v_total"]
VID_W = VIDEO["width"]
VID_H = VIDEO["height"]
VID_HT = VIDEO["h_total"]
SPEC_SYS = SPEC.SYS

# Pad bit layout ($8040): [7]Start [6]Select [5]B [4]A [3]Right [2]Left [1]Down [0]Up
PAD_BIT_UP = 1 << 0
PAD_BIT_DOWN = 1 << 1
PAD_BIT_LEFT = 1 << 2
PAD_BIT_RIGHT = 1 << 3
PAD_BIT_A = 1 << 4
PAD_BIT_B = 1 << 5
PAD_BIT_SELECT = 1 << 6
PAD_BIT_START = 1 << 7
# PAD_STATE2 ($8041, REV3): [0] OWL button [1] L [2] R [3] X [4] Y; PAD_STATE3/4 ($8042/3) are pad 2 in the same layouts
PAD2_BIT_OWL = 1 << 0
PAD2_BIT_L = 1 << 1
PAD2_BIT_R = 1 << 2
PAD2_BIT_X = 1 << 3
PAD2_BIT_Y = 1 << 4

# CPU states (same order as oq_core8)
(IF_LO, IF_HI, EXEC, MEM_RD, CALL_PUSH_PCL, POP_FLAGS, POP_PCL, POP_PCH_JUMP,
 IRQ_PUSH_PCL, IRQ_PUSH_FLG, IRQ_VEC_LO, IRQ_VEC_HI) = range(12)

# PPU sprite-evaluation states
OAM_IDLE, OAM_SCAN_Y, OAM_RD_X, OAM_RD_TILE, OAM_RD_ATTR, OAM_RD_PIX = range(6)

# Default palette (RGB222, same as the RTL reset values)
DEFAULT_PAL = [
    0b111110, 0b101101, 0b011001, 0b000100,
    0b110000, 0b001100, 0b000011, 0b111100,
    0b001111, 0b110011, 0b111000, 0b100011,
    0b010101, 0b101010, 0b111111, 0b000000,
]

FNV_INIT = 0x811C9DC5
FNV_PRIME = 0x01000193


def fnv_bytes(data) -> int:
    h = FNV_INIT
    for b in data:
        h = ((h ^ b) * FNV_PRIME) & 0xFFFFFFFF
    return h


def rgb222_to_rgb888(c6: int) -> tuple[int, int, int]:
    """6-bit RGB222 ([5:4]=R, [3:2]=G, [1:0]=B) to 24-bit RGB888."""
    c6 &= 0x3F
    return ((c6 >> 4) & 3) * 85, ((c6 >> 2) & 3) * 85, (c6 & 3) * 85


def sign8(v: int) -> int:
    v &= 0xFF
    return v - 0x100 if v & 0x80 else v


class Psg:
    """OQ-PSG as in rtl/oq_psg.sv: two pulse channels (envelope, sweep on pulse 1), a 32-sample wave channel, a noise channel,
    a frame sequencer and a 1st-order delta-sigma output.  The register file (ctrl, wave) is always kept.  The synthesis state
    only runs when `synth` is on (the emulator is built with audio=True); then tick() must be called on every 4 MHz enable
    (every second system cycle, on the odd ones counted from reset) and write() sees every register write.

    audio hash: at every tick the pre-edge PDM bit (dsm_acc[9]) is folded into an FNV-1a hash (as one byte, 0 or 1), the
    ticks and the one-bits are counted; the RTL testbench does the same, so parity compares the real waveform.
    samples: with record=True the mixer value (0..420) of every tick is summed over `decim` ticks (80 gives 50,000 samples a
    second at 4 MHz) and kept in `samples`; tools/oq85_wav.py style rendering turns them into a .wav."""

    DUTY = (0x01, 0x03, 0x0F, 0x3F)          # duty_bit(d, s) = (DUTY[d] >> s) & 1: s == 0, s <= 1, s <= 3, s <= 5

    def __init__(self, synth: bool = False, record: bool = False, decim: int = 80) -> None:
        self.ctrl = [0] * 16
        self.wave = [0x88] * 16
        self.synth = synth
        self.record = record
        self.decim = decim
        self.samples: list[int] = []
        self._acc = 0
        self._n = 0
        self.p1_period_cur = 0
        self.p1_cnt = self.p2_cnt = self.wav_cnt = 0
        self.p1_step = self.p2_step = 0
        self.wav_idx = 0
        self.lfsr = 0x7FFF
        self.noise_div = 0
        self.p1_vol = self.p2_vol = self.noi_vol = 0
        self.p1_env_cnt = self.p2_env_cnt = self.noi_env_cnt = 0
        self.p1_swp_cnt = 0
        self.frame_div = 0
        self.frame_half = 0
        self.dsm_acc = 0
        self.ticks = 0
        self.ones = 0
        self.fnv = FNV_INIT

    def write(self, off: int, v: int) -> None:
        if off & 0x10:
            self.wave[off & 0xF] = v
            return
        k = off & 0xF
        c = self.ctrl
        c[k] = v
        if not self.synth:
            return
        if k == 0:
            self.p1_period_cur = (self.p1_period_cur & 0x700) | v
        elif k == 1:
            self.p1_period_cur = (self.p1_period_cur & 0xFF) | ((v & 7) << 8)
            if v & 0x80:
                self.p1_step = 0
                self.p1_vol = c[2] >> 4
                self.p1_env_cnt = c[2] & 7
                self.p1_swp_cnt = (c[3] >> 4) & 7
        elif k == 5:
            if v & 0x80:
                self.p2_step = 0
                self.p2_vol = c[6] >> 4
                self.p2_env_cnt = c[6] & 7
        elif k == 9:
            if v & 0x80:
                self.wav_idx = 0
        elif k == 0xD:
            if v & 0x80:
                self.lfsr = 0x7FFF
                self.noi_vol = c[12] >> 4
                self.noi_env_cnt = c[12] & 7

    def tick(self) -> None:
        c = self.ctrl
        # ---- output side, from the pre-edge state ----
        bit = (self.dsm_acc >> 9) & 1
        self.ticks += 1
        self.ones += bit
        self.fnv = ((self.fnv ^ bit) * 0x01000193) & 0xFFFFFFFF
        master = c[15]
        mix_prod = 0
        if master & 0x80:
            mask = master & 15
            s = 0
            if mask & 1 and (self.DUTY[(c[1] >> 5) & 3] >> self.p1_step) & 1:
                s += self.p1_vol
            if mask & 2 and (self.DUTY[(c[5] >> 5) & 3] >> self.p2_step) & 1:
                s += self.p2_vol
            if mask & 4:
                b = self.wave[(self.wav_idx >> 1) & 0xF]
                raw = (b & 0xF) if self.wav_idx & 1 else (b >> 4)
                wv = c[10] & 3
                s += raw if wv == 1 else (raw >> 1) if wv == 2 else (raw >> 2) if wv == 3 else 0
            if mask & 8 and self.lfsr & 1:
                s += self.noi_vol
            mix_prod = s * ((master >> 4) & 7)
        if self.record:
            self._acc += mix_prod
            self._n += 1
            if self._n == self.decim:
                self.samples.append(self._acc)
                self._acc = 0
                self._n = 0
        # ---- next state (everything below reads pre-edge values) ----
        p1_period, p1_cur = self.p1_period_cur, self.p1_period_cur
        self.dsm_acc = (self.dsm_acc & 0x1FF) + mix_prod
        if self.p1_cnt == 0:
            self.p1_cnt = 1 if p1_cur == 0 else p1_cur
            self.p1_step = (self.p1_step + 1) & 7
        else:
            self.p1_cnt -= 1
        p2_period = ((c[5] & 7) << 8) | c[4]
        if self.p2_cnt == 0:
            self.p2_cnt = 1 if p2_period == 0 else p2_period
            self.p2_step = (self.p2_step + 1) & 7
        else:
            self.p2_cnt -= 1
        wav_period = ((c[9] & 7) << 8) | c[8]
        if self.wav_cnt == 0:
            self.wav_cnt = 1 if wav_period == 0 else wav_period
            self.wav_idx = (self.wav_idx + 1) & 31
        else:
            self.wav_cnt -= 1
        if self.noise_div == 0:
            self.noise_div = (c[11] & 0x7F) + 4
            l = self.lfsr
            fb = ((l >> 1) ^ l) & 1
            if c[11] & 0x80:
                self.lfsr = (fb << 14) | (((l >> 8) & 0x7F) << 7) | (fb << 6) | ((l >> 1) & 0x3F)
            else:
                self.lfsr = (fb << 14) | (l >> 1)
        else:
            self.noise_div -= 1
        if self.frame_div == 31249:
            self.frame_div = 0
            half = self.frame_half
            self.frame_half ^= 1
            swp_pc = (c[3] >> 4) & 7
            if swp_pc:
                if self.p1_swp_cnt <= 1:
                    self.p1_swp_cnt = swp_pc
                    delta = p1_cur >> (c[3] & 7)
                    nxt = (p1_cur - delta) if c[3] & 8 else (p1_cur + delta)
                    if 0 <= nxt < 2048:
                        self.p1_period_cur = nxt
                else:
                    self.p1_swp_cnt -= 1
            if half:
                pc = c[2] & 7
                if pc:
                    if self.p1_env_cnt <= 1:
                        self.p1_env_cnt = pc
                        if c[2] & 8:
                            if self.p1_vol < 15: self.p1_vol += 1
                        elif self.p1_vol > 0:
                            self.p1_vol -= 1
                    else:
                        self.p1_env_cnt -= 1
                pc = c[6] & 7
                if pc:
                    if self.p2_env_cnt <= 1:
                        self.p2_env_cnt = pc
                        if c[6] & 8:
                            if self.p2_vol < 15: self.p2_vol += 1
                        elif self.p2_vol > 0:
                            self.p2_vol -= 1
                    else:
                        self.p2_env_cnt -= 1
                pc = c[12] & 7
                if pc:
                    if self.noi_env_cnt <= 1:
                        self.noi_env_cnt = pc
                        if c[12] & 8:
                            if self.noi_vol < 15: self.noi_vol += 1
                        elif self.noi_vol > 0:
                            self.noi_vol -= 1
                    else:
                        self.noi_env_cnt -= 1
        else:
            self.frame_div += 1


class OQ85Emulator:
    """Whole-chip model: OQ-CORE8 + OQ-PPU + OQ-PSG + OQ-DMA + OQ-LINK/pad + OQ-SYS + OQ-TIMER + OQ-MUL."""

    def __init__(self, audio: bool = False, record_audio: bool = False) -> None:
        self.audio = audio                    # run the PSG synthesis (about 15% slower); needed for the audio hash and the .wav

        # External memory: RAM $0000-$7FFF, cart $8100-$BFFF (empty reads $FF), ROM $C000-$FFFF
        self.mem = bytearray(0x10000)
        for a in range(0x8000, 0xC000):
            self.mem[a] = 0xFF

        # ---- CPU ----
        self.r = [0, 0, 0, 0, 0, 0, 0, SP_RESET]
        self.pc = PC_RESET
        self.fz = self.fc = self.fn = self.fv = self.fi = 0
        self.state = IF_LO
        self.ret_pc_lo = 0
        self.rd_latch = 0
        self.lo_latch = 0
        self.tmp_lo = 0
        self.irq_pending = False
        self.halted_wai = False
        self.halted = False
        self.bus_addr = PC_RESET
        self.bus_wdata = 0
        self.bus_we = False
        self.m_rdata_q = 0
        self.cpu_we_seen = False
        self.dma_act_q = False
        self.cyc = 0           # system cycles (ce edges) completed
        self.instr = 0         # instructions fetched

        # ---- SYS ----
        self.irq_cause = 0      # $8086, sticky, write-one-to-clear

        # ---- PPU ----
        self.ppu_ctrl = 0
        self.lyc_flag = 0
        self.vblank_flag = 0
        self.spr_overflow = 0
        self.ppu_scx = 0
        self.scx_hi = 0
        self.ppu_scy = 0
        self.ppu_ly = 0
        self.ppu_lyc = 0
        self.tile_hi = 0x60
        self.map_hi = 0x70
        self.oam_hi = 0x78
        self.pals = [list(DEFAULT_PAL) for _ in range(4)]   # REV3 R3-5: 4 banks x 16 entries
        self.pal_bank = 0           # PPU_PAL_BANK ($800A): the bank shown in the $8010-$801F window
        self.attr_hi = 0x00         # PPU_ATTR_HI ($800B)
        self.attr_en = 0            # PPU_CTRL2 ($800C) bit 0 (R3-6)
        self.lyc_hb = 0             # PPU_CTRL2 bit 1: LYC at the start of the blank (h 400) instead of h 0
        self.ovf_ly = 0xFF          # PPU_OVF_LY ($800D): first line that dropped a sprite this frame, $FF none
        self.bg_attr = 0
        self.cur_bank = self.nxt_bank = 0
        self.cur_bgpri = self.nxt_bgpri = 0
        self.cur_spr_t8 = 0
        self.spr_bank = [0] * 8
        self.h_cnt = 0
        self.bg_tile_id = 0
        self.cur_row = [0] * 8
        self.nxt_row = [0] * 8
        self.fetch_row = [0] * 8
        self.oam_state = OAM_IDLE
        self.oam_idx = 0
        self.spr_count = 0
        self.cur_spr_y_off = 0
        self.cur_spr_tile = 0
        self.cur_spr_yflip = 0
        self.cur_spr_xflip = 0
        self.oam_byte_idx = 0
        self.spr_valid = [0] * 8
        self.spr_x = [0] * 8
        self.spr_prio = [0] * 8
        self.spr_pix = [[0] * 8 for _ in range(8)]

        # frame capture (pix_out of every visible dot, stride 400)
        self.cur_fb = [0] * (400 * 200)
        self.frame_fb: list[int] | None = None
        self.frame_w = 0
        self.frame_h = 0
        self.frames = 0
        self.vis_count = 0
        self.vis_hash = FNV_INIT

        # ---- PSG (register file only; no audio synthesis) ----
        self.psg = Psg(synth=audio, record=record_audio)
        self.psg_ctrl = self.psg.ctrl
        self.psg_wave = self.psg.wave

        # ---- DMA ----
        self.dma_src = 0
        self.dma_dst = 0
        self.dma_len = 0
        self.dma_fill = 0
        self.dma_irq_en = 0
        self.dma_ctrl_en = 0
        self.dma_active = False
        self.dma_rd_phase = 0
        self.dma_rd_buf = 0

        # ---- pad / link ----
        # 16-bit scan (REV3 R3-7): pad 1 shifts in (pad_in << 8) | pad_in2, pad 2 (pad_in3 << 8) | pad_in4, bit 15 first
        self.pad_in = 0xFF          # pad 1 main byte -> PAD_STATE ($8040)
        self.pad_in2 = 0x00         # pad 1 extra byte -> PAD_STATE2 ($8041): OWL, L, R, X, Y
        self.pad_in3 = 0x00         # pad 2 main byte -> PAD_STATE3 ($8042)
        self.pad_in4 = 0x00         # pad 2 extra byte -> PAD_STATE4 ($8043)
        self.pad_state = 0
        self.pad_state2 = 0
        self.pad_state3 = 0
        self.pad_state4 = 0
        self.pad_shift_hi = 0
        self.pad2_shift_hi = 0
        self.pad_bit_cnt = 0
        self.pad_poll_div = 0
        self.link_rx_in = 1         # level on the link_rx pin
        self.link_clk_in = 0        # level an outside master drives on link_clk (slave mode); the board pulls it down
        self.lclk_prev = 0          # link_clk level seen at the previous edge (the RTL's synchroniser output)
        self.link_tx_reg = 0
        self.link_rx_reg = 0
        self.link_cfg = 0
        self.link_bit_cnt = 0
        self.link_busy = 0
        self.link_clk_int = 0
        self.link_div = 0

        # ---- timer ($8090, REV3 R3-2) ----
        self.tmr_cnt = 0
        self.tmr_reload = 0
        self.tmr_ctrl = 0           # [7] enable [6] IRQ enable [5] auto-reload [1:0] prescale
        self.tmr_psc = 0
        self.tmr_expired = 0

        # ---- multiplier ($80A0, REV3 R3-3) ----
        self.mul_a = 0
        self.mul_b = 0
        self.mul_ctrl = 0           # bit 2 (ACC_CLR) is never stored
        self.mul_res = 0
        self.mul_acc = 0

        # ---- board (mapper, cards, clock chip): None = the plain test board, cart window read-only ----
        self.board = None

        # ---- tracing ----
        self.trace = None           # open text file or None
        self.trace_level = 1
        self.trace_hash_frames = False

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    def load_rom(self, data: bytes, base_addr: int = PC_RESET) -> None:
        for i, b in enumerate(data):
            a = (base_addr + i) & 0xFFFF
            if a >= 0x8000:               # RAM is never preloaded
                self.mem[a] = b
        self.pc = PC_RESET
        self.bus_addr = PC_RESET

    # ------------------------------------------------------------------
    # Flags
    # ------------------------------------------------------------------
    def pack_flags(self) -> int:
        return self.fz | (self.fc << 1) | (self.fn << 2) | (self.fv << 3) | (self.fi << 4)

    # old-name aliases (v1 API)
    _pack_flags = pack_flags

    @property
    def flag_z(self): return self.fz
    @property
    def flag_c(self): return self.fc
    @property
    def flag_n(self): return self.fn
    @property
    def flag_v(self): return self.fv
    @property
    def flag_i(self): return self.fi

    @property
    def pal(self) -> list[int]:
        """Palette bank 0 (the only bank before REV3 R3-5)."""
        return self.pals[0]

    # ------------------------------------------------------------------
    # PPU helpers (combinational view of the registers)
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # MMIO
    # ------------------------------------------------------------------
    def _mmio_read(self, addr: int) -> int:
        off = addr & 0xFF
        top = off >> 5
        if top == 0:                                       # PPU $8000-$801F
            if off & 0x10:
                return self.pals[self.pal_bank][off & 0xF] & 0x3F
            k = off & 0xF
            if k == 0: return self.ppu_ctrl
            if k == 1:
                return ((self.ppu_ly >= VID_H) << 7) | ((self.h_cnt >= VID_W) << 6) | \
                       (self.lyc_flag << 2) | (self.vblank_flag << 1) | self.spr_overflow
            if k == 2: return self.ppu_scx
            if k == 3: return self.ppu_scy
            if k == 4: return self.ppu_ly
            if k == 5: return self.ppu_lyc
            if k == 6: return self.tile_hi
            if k == 7: return self.map_hi
            if k == 8: return self.oam_hi
            if k == 9: return self.scx_hi
            if k == 10: return self.pal_bank
            if k == 11: return self.attr_hi
            if k == 12: return (self.lyc_hb << 1) | self.attr_en
            if k == 13: return self.ovf_ly
            return 0
        if top == 1:                                       # PSG $8020-$803F
            return self.psg_wave[off & 0xF] if off & 0x10 else self.psg_ctrl[off & 0xF]
        if (off >> 6) == 1 and ((off >> 4) & 3) != 3:      # pad/link $8040-$806F
            k = off & 0x3F
            if k == 0x00: return self.pad_state
            if k == 0x01: return self.pad_state2
            if k == 0x02: return self.pad_state3
            if k == 0x03: return self.pad_state4
            if k == 0x20: return self.link_rx_reg
            if k == 0x21: return (self.link_busy << 7) | self.link_cfg
            return 0
        if (off >> 4) == 8:                                # SYS $8080-$808F
            k = off & 0xF
            if k == 0: return int(SPEC_SYS["id"], 16)
            if k == 1: return int(SPEC_SYS["rev"], 16)
            if k == 2: return int(SPEC_SYS["caps"], 16)
            if k == 3: return int(SPEC_SYS["caps2"], 16)
            if k == 4: return SPEC_SYS["res_w"]
            if k == 5: return SPEC_SYS["res_h"]
            if k == 6: return self.irq_cause
            return 0
        if (off >> 4) == 9:                                # timer $8090-$809F
            k = off & 0xF
            if k == 0: return self.tmr_cnt & 0xFF
            if k == 1: return self.tmr_cnt >> 8
            if k == 2: return self.tmr_reload & 0xFF
            if k == 3: return self.tmr_reload >> 8
            if k == 4: return self.tmr_ctrl
            if k == 5: return self.tmr_expired
            return 0
        if (off >> 4) == 0xA:                              # multiplier $80A0-$80AF
            k = off & 0xF
            if k == 0: return self.mul_a
            if k == 1: return self.mul_b
            if k == 2: return self.mul_ctrl
            if k == 3: return self.mul_res & 0xFF
            if k == 4: return self.mul_res >> 8
            if 5 <= k <= 7: return (self.mul_acc >> (8 * (k - 5))) & 0xFF
            if k == 8: return self.acc_sat()
            return 0
        if (off >> 4) == 7:                                # DMA $8070-$807F
            k = off & 0xF
            if k == 0: return self.dma_src & 0xFF
            if k == 1: return self.dma_src >> 8
            if k == 2: return self.dma_dst & 0xFF
            if k == 3: return self.dma_dst >> 8
            if k == 4: return self.dma_len & 0xFF
            if k == 5: return self.dma_len >> 8
            if k == 6:
                return (int(self.dma_active) << 7) | (self.dma_irq_en << 2) | (self.dma_fill << 1) | self.dma_ctrl_en
            return 0
        return 0

    def _mmio_write(self, addr: int, v: int) -> None:
        off = addr & 0xFF
        top = off >> 5
        if top == 0:
            if off & 0x10:
                self.pals[self.pal_bank][off & 0xF] = v & 0x3F
                return
            k = off & 0xF
            if k == 0: self.ppu_ctrl = v & 0xFC
            elif k == 1:
                if v & 4: self.lyc_flag = 0
                if v & 2: self.vblank_flag = 0
            elif k == 2: self.ppu_scx = v
            elif k == 3: self.ppu_scy = v
            elif k == 5: self.ppu_lyc = v
            elif k == 6: self.tile_hi = v
            elif k == 7: self.map_hi = v
            elif k == 8: self.oam_hi = v
            elif k == 9: self.scx_hi = v & 1
            elif k == 10: self.pal_bank = v & 3
            elif k == 11: self.attr_hi = v
            elif k == 12:
                self.attr_en = v & 1
                self.lyc_hb = (v >> 1) & 1
        elif top == 1:
            self.psg.write(off, v)
        elif (off >> 6) == 1 and ((off >> 4) & 3) != 3:
            k = off & 0x3F
            if k == 0x20:
                self.link_tx_reg = v
            elif k == 0x21:
                self.link_cfg = v & 0x7F
                if (v & 0x80) and not self.link_busy:
                    self.link_busy = 1
                    self.link_bit_cnt = 8
                    self.link_clk_int = 0
                    self.link_div = 0
        elif (off >> 4) == 8:
            if (off & 0xF) == 6:
                self.irq_cause &= ~v & 0x3F
        elif (off >> 4) == 9:
            k = off & 0xF
            if k == 2: self.tmr_reload = (self.tmr_reload & 0xFF00) | v
            elif k == 3: self.tmr_reload = (self.tmr_reload & 0x00FF) | (v << 8)
            elif k == 4:
                if (v & 0x80) and not (self.tmr_ctrl & 0x80):     # enabling: load the count, clear the prescaler
                    self.tmr_cnt = self.tmr_reload
                    self.tmr_psc = 0
                self.tmr_ctrl = v & 0xE3
            elif k == 5:
                if v & 1: self.tmr_expired = 0
        elif (off >> 4) == 0xA:
            k = off & 0xF
            if k == 0: self.mul_a = v
            elif k == 1:
                self.mul_b = v
                a, b = self.mul_a, v
                if self.mul_ctrl & 1:
                    a = a - 256 if a & 0x80 else a
                    b = b - 256 if b & 0x80 else b
                prod = a * b
                self.mul_res = prod & 0xFFFF
                if self.mul_ctrl & 2:
                    self.mul_acc = (self.mul_acc + prod) & 0xFFFFFF
            elif k == 2:
                if v & 4: self.mul_acc = 0
                self.mul_ctrl = v & 0xFB
            elif 5 <= k <= 7:
                sh = 8 * (k - 5)
                self.mul_acc = (self.mul_acc & ~(0xFF << sh) | (v << sh)) & 0xFFFFFF
        elif (off >> 4) == 7:
            if self.dma_active:
                return                       # registers are locked while a transfer runs
            k = off & 0xF
            if k == 0: self.dma_src = (self.dma_src & 0xFF00) | v
            elif k == 1: self.dma_src = (self.dma_src & 0x00FF) | (v << 8)
            elif k == 2: self.dma_dst = (self.dma_dst & 0xFF00) | v
            elif k == 3: self.dma_dst = (self.dma_dst & 0x00FF) | (v << 8)
            elif k == 4: self.dma_len = (self.dma_len & 0xFF00) | v
            elif k == 5: self.dma_len = (self.dma_len & 0x00FF) | (v << 8)
            elif k == 6:
                self.dma_irq_en = (v >> 2) & 1
                self.dma_fill = (v >> 1) & 1
                self.dma_ctrl_en = v & 1
                if (v & 0x80) and self.dma_len != 0:
                    self.dma_active = True
                    self.dma_rd_phase = 0

    def acc_sat(self) -> int:
        """ACC_SAT ($80A8): the accumulator shifted right arithmetically by MUL_CTRL bits 7:3 (24 and above act as 23),
        saturated to a signed byte."""
        sh = min(self.mul_ctrl >> 3, 23)
        a = self.mul_acc
        v = (a - (1 << 24) if a & 0x800000 else a) >> sh
        return max(-128, min(127, v)) & 0xFF

    # CPU-view helpers (debugging / tests; not used by the cycle loop)
    def read_mem(self, addr: int) -> int:
        addr &= 0xFFFF
        return self._mmio_read(addr) if (addr >> 8) == 0x80 else self.mem[addr]

    def write_mem(self, addr: int, val: int) -> None:
        addr &= 0xFFFF
        if (addr >> 8) == 0x80:
            self._mmio_write(addr, val & 0xFF)
        elif addr < 0x8000:
            self.mem[addr] = val & 0xFF
        elif self.board is not None:
            self.board.bus_write(addr, val & 0xFF)

    # ------------------------------------------------------------------
    # CPU state machine (one call = one system-cycle edge with no stall)
    # ------------------------------------------------------------------
    def _cpu_edge(self) -> None:
        r = self.r
        st = self.state
        rdb = self.m_rdata_q
        self.bus_we = False

        if st == IF_LO:
            if self.halted:
                pass
            elif self.irq_pending and self.fi:
                if self.trace:
                    self._t(f"Q {self.cyc} {self.pc:04X} {self.pack_flags():02X} {r[7]:02X}")
                self.irq_pending = False
                self.halted_wai = False
                self.bus_addr = 0x100 | r[7]
                self.bus_wdata = self.pc >> 8
                self.bus_we = True
                r[7] = (r[7] - 1) & 0xFF
                self.state = IRQ_PUSH_PCL
            elif self.halted_wai:
                if self.irq_pending:
                    self.irq_pending = False
                    self.halted_wai = False
                    self._fetch_trace()
                    self.bus_addr = self.pc
                    self.pc = (self.pc + 1) & 0xFFFF
                    self.state = IF_HI
            else:
                self._fetch_trace()
                self.bus_addr = self.pc
                self.pc = (self.pc + 1) & 0xFFFF
                self.state = IF_HI

        elif st == IF_HI:
            self.lo_latch = rdb
            self.bus_addr = self.pc
            self.pc = (self.pc + 1) & 0xFFFF
            self.state = EXEC

        elif st == EXEC:
            self._exec(rdb)

        elif st == MEM_RD:
            v = rdb
            r[self.rd_latch] = v
            self.fz = int(v == 0)
            self.fn = v >> 7
            self.state = IF_LO

        elif st == CALL_PUSH_PCL:
            self.bus_addr = 0x100 | r[7]
            self.bus_wdata = self.ret_pc_lo
            self.bus_we = True
            r[7] = (r[7] - 1) & 0xFF
            self.state = IF_LO

        elif st == POP_FLAGS:
            self.fz = rdb & 1
            self.fc = (rdb >> 1) & 1
            self.fn = (rdb >> 2) & 1
            self.fv = (rdb >> 3) & 1
            self.fi = (rdb >> 4) & 1
            r[7] = (r[7] + 1) & 0xFF
            self.bus_addr = 0x100 | r[7]
            self.state = POP_PCH_JUMP

        elif st == POP_PCH_JUMP:
            self.tmp_lo = rdb
            r[7] = (r[7] + 1) & 0xFF
            self.bus_addr = 0x100 | r[7]
            self.state = POP_PCL

        elif st == POP_PCL:
            self.pc = (rdb << 8) | self.tmp_lo
            self.state = IF_LO

        elif st == IRQ_PUSH_PCL:
            self.bus_addr = 0x100 | r[7]
            self.bus_wdata = self.pc & 0xFF
            self.bus_we = True
            r[7] = (r[7] - 1) & 0xFF
            self.state = IRQ_PUSH_FLG

        elif st == IRQ_PUSH_FLG:
            self.bus_addr = 0x100 | r[7]
            self.bus_wdata = self.pack_flags()
            self.bus_we = True
            r[7] = (r[7] - 1) & 0xFF
            self.fi = 0
            self.state = IRQ_VEC_LO

        elif st == IRQ_VEC_LO:
            self.bus_addr = IRQ_VEC
            self.state = IRQ_VEC_HI

        elif st == IRQ_VEC_HI:
            self.tmp_lo = rdb
            self.bus_addr = IRQ_VEC + 1
            self.state = POP_PCL

        else:
            self.state = IF_LO

    def _fetch_trace(self) -> None:
        self.instr += 1
        if self.trace:
            self._t("F %d %04X %s %02X" % (self.cyc, self.pc, "".join("%02X" % x for x in self.r),
                                          self.pack_flags()))

    def _ptr(self, pid: int) -> int:
        r = self.r
        if pid == 0: return (r[0] << 8) | r[1]
        if pid == 1: return (r[2] << 8) | r[3]
        if pid == 2: return (r[4] << 8) | r[5]
        return 0                                   # pid 3 is reserved and reads as $0000

    def _set_ptr(self, pid: int, v: int) -> None:
        r = self.r
        v &= 0xFFFF
        if pid == 0: r[0], r[1] = v >> 8, v & 0xFF
        elif pid == 1: r[2], r[3] = v >> 8, v & 0xFF
        elif pid == 2: r[4], r[5] = v >> 8, v & 0xFF

    def _zn(self, v: int) -> None:
        self.fz = int(v == 0)
        self.fn = v >> 7

    def _exec(self, hi: int) -> None:
        r = self.r
        op = hi >> 3
        rd = hi & 7
        lo = self.lo_latch
        rs = lo >> 5
        pid = lo >> 6
        o6 = lo & 0x3F
        a = r[rd]
        b = r[rs]
        self.rd_latch = rd
        nxt = IF_LO

        if op == 0x00:                                    # NOP
            pass
        elif op == 0x01:                                  # LDI
            r[rd] = lo; self._zn(lo)
        elif op == 0x02:                                  # MOV
            r[rd] = b; self._zn(b)
        elif op == 0x03:                                  # LDZ
            self.bus_addr = lo
            nxt = MEM_RD
        elif op == 0x04:                                  # STZ
            self.bus_addr = lo; self.bus_wdata = a; self.bus_we = True
        elif op == 0x05:                                  # LD
            self.bus_addr = (self._ptr(pid) + o6) & 0xFFFF
            nxt = MEM_RD
        elif op == 0x06:                                  # ST
            self.bus_addr = (self._ptr(pid) + o6) & 0xFFFF
            self.bus_wdata = a; self.bus_we = True
        elif op == 0x07:                                  # LDI_P
            p = self._ptr(pid)
            self.bus_addr = p
            self._set_ptr(pid, p + 1)
            nxt = MEM_RD
        elif op == 0x08:                                  # STI_P
            p = self._ptr(pid)
            self.bus_addr = p; self.bus_wdata = a; self.bus_we = True
            self._set_ptr(pid, p + 1)
        elif op == 0x09:                                  # PUSH
            self.bus_addr = 0x100 | r[7]; self.bus_wdata = a; self.bus_we = True
            r[7] = (r[7] - 1) & 0xFF
        elif op == 0x0A:                                  # POP
            r[7] = (r[7] + 1) & 0xFF
            self.bus_addr = 0x100 | r[7]
            nxt = MEM_RD
        elif op in (0x0B, 0x0C, 0x0D):                    # ADD ADDI ADC
            y = b if op != 0x0C else lo
            s = a + y + (self.fc if op == 0x0D else 0)
            res = s & 0xFF
            r[rd] = res
            self._zn(res)
            self.fc = (s >> 8) & 1
            self.fv = (~(a ^ y) & (a ^ res) & 0x80) >> 7
        elif op in (0x0E, 0x0F, 0x10, 0x11, 0x12):        # SUB SUBI SBC CMP CMPI
            y = lo if op in (0x0F, 0x12) else b
            d = a - y - ((1 - self.fc) if op == 0x10 else 0)
            res = d & 0xFF
            if op in (0x0E, 0x0F, 0x10):
                r[rd] = res
            self._zn(res)
            self.fc = 0 if d < 0 else 1
            self.fv = ((a ^ y) & (a ^ res) & 0x80) >> 7
        elif op in (0x13, 0x14, 0x15, 0x16, 0x17):        # AND ANDI OR ORI XOR
            if op == 0x13: res = a & b
            elif op == 0x14: res = a & lo
            elif op == 0x15: res = a | b
            elif op == 0x16: res = a | lo
            else: res = a ^ b
            r[rd] = res; self._zn(res)
        elif op == 0x18:                                  # SHL
            self.fc = a >> 7; res = (a << 1) & 0xFF; r[rd] = res; self._zn(res)
        elif op == 0x19:                                  # SHR
            self.fc = a & 1; res = a >> 1; r[rd] = res; self._zn(res)
        elif op == 0x1A:                                  # ROL
            res = ((a << 1) | self.fc) & 0xFF; self.fc = a >> 7; r[rd] = res; self._zn(res)
        elif op == 0x1B:                                  # ROR
            res = (self.fc << 7) | (a >> 1); self.fc = a & 1; r[rd] = res; self._zn(res)
        elif op == 0x1C:                                  # BR
            if (rd == 0 and self.fz) or (rd == 1 and not self.fz) or (rd == 2 and self.fc) or \
               (rd == 3 and not self.fc) or (rd == 4 and self.fn) or (rd == 5 and not self.fn) or \
               (rd == 6 and self.fv) or rd == 7:
                self.pc = (self.pc + sign8(lo)) & 0xFFFF
        elif op == 0x1D:                                  # JMP
            self.pc = self._ptr(lo & 3)
        elif op == 0x1E:                                  # CALL
            self.bus_addr = 0x100 | r[7]; self.bus_wdata = self.pc >> 8; self.bus_we = True
            r[7] = (r[7] - 1) & 0xFF
            self.ret_pc_lo = self.pc & 0xFF
            self.pc = self._ptr(lo & 3)
            nxt = CALL_PUSH_PCL
        else:                                             # SYS
            sub = lo & 7
            if sub == 0: self.fi = 0
            elif sub == 1: self.fi = 1
            elif sub == 2 or sub == 3:                    # RET / RETI
                r[7] = (r[7] + 1) & 0xFF
                self.bus_addr = 0x100 | r[7]
                nxt = POP_PCH_JUMP if sub == 2 else POP_FLAGS
            elif sub == 4: self.halted_wai = True
            elif sub == 5: self.halted = True
        self.state = nxt

    # ------------------------------------------------------------------
    # DMA (one step per system cycle once it owns the bus)
    # ------------------------------------------------------------------
    def _dma_edge(self) -> bool:
        pulse = False
        if self.dma_fill:
            last = self.dma_len == 1
            self.dma_dst = (self.dma_dst + 1) & 0xFFFF
            self.dma_len = (self.dma_len - 1) & 0xFFFF
            if last:
                self.dma_active = False
                pulse = bool(self.dma_irq_en)
        elif not self.dma_rd_phase:
            self.dma_rd_buf = self.m_rdata_q
            self.dma_rd_phase = 1
        else:
            last = self.dma_len == 1
            self.dma_src = (self.dma_src + 1) & 0xFFFF
            self.dma_dst = (self.dma_dst + 1) & 0xFFFF
            self.dma_rd_phase = 0
            self.dma_len = (self.dma_len - 1) & 0xFFFF
            if last:
                self.dma_active = False
                pulse = bool(self.dma_irq_en)
        return pulse

    # ------------------------------------------------------------------
    # Pad scan and link.  Slave mode follows link_clk_in, the level an outside master drives
    # (W6): a level change presented for this cycle acts at this cycle's edge.  In the RTL
    # the 2-flop synchroniser adds that delay: an outside clock that changes in sub 1 of
    # cycle N acts at the ce edge of cycle N; another OQ 85's master clock, which changes
    # at its edge N-1, acts in sub 2 of cycle N, which the CPU cannot tell apart (its reads
    # latch at the end of sub 1) - see tools/link2.py.
    # ------------------------------------------------------------------
    def _io_edge(self) -> bool:
        pulse = False
        if self.pad_bit_cnt == 0:
            self.pad_poll_div = (self.pad_poll_div + 1) & 0xFF
            if self.pad_poll_div == 0:                    # was 0xFF before the increment
                self.pad_bit_cnt = 16
                self.pad_shift_hi = 0
                self.pad2_shift_hi = 0
        else:
            n = self.pad_bit_cnt - 1
            bit = (((self.pad_in << 8) | self.pad_in2) >> n) & 1
            bit2 = (((self.pad_in3 << 8) | self.pad_in4) >> n) & 1
            if self.pad_bit_cnt == 1:
                w = ((self.pad_shift_hi << 1) | bit) & 0xFFFF
                w2 = ((self.pad2_shift_hi << 1) | bit2) & 0xFFFF
                self.pad_state, self.pad_state2 = w >> 8, w & 0xFF
                self.pad_state3, self.pad_state4 = w2 >> 8, w2 & 0xFF
                self.pad_bit_cnt = 0
            else:
                self.pad_shift_hi = ((self.pad_shift_hi << 1) | bit) & 0x7FFF
                self.pad2_shift_hi = ((self.pad2_shift_hi << 1) | bit2) & 0x7FFF
                self.pad_bit_cnt -= 1

        lv = self.link_clk_in
        if self.link_busy and not (self.link_cfg & 0x40):
            if lv and not self.lclk_prev:                       # rising: shift in
                self.link_rx_reg = ((self.link_rx_reg << 1) | self.link_rx_in) & 0xFF
            elif self.lclk_prev and not lv:                     # falling: shift out, count
                self.link_tx_reg = (self.link_tx_reg << 1) & 0xFF
                if self.link_bit_cnt == 1:
                    self.link_busy = 0
                    self.link_bit_cnt = 0
                    pulse = bool(self.link_cfg & 0x20)
                else:
                    self.link_bit_cnt -= 1
        self.lclk_prev = lv
        if self.link_busy and (self.link_cfg & 0x40):
            d = self.link_div
            self.link_div = (d + 1) & 3
            if d == 3:
                if not self.link_clk_int:
                    self.link_clk_int = 1
                    self.link_rx_reg = ((self.link_rx_reg << 1) | self.link_rx_in) & 0xFF
                else:
                    self.link_clk_int = 0
                    self.link_tx_reg = (self.link_tx_reg << 1) & 0xFF
                    if self.link_bit_cnt == 1:
                        self.link_busy = 0
                        self.link_bit_cnt = 0
                        pulse = bool(self.link_cfg & 0x20)
                    else:
                        self.link_bit_cnt -= 1
        return pulse

    def link_pins(self) -> tuple[int, int | None]:
        """(link_tx level, link_clk level this chip drives or None when it lets the line float), after the last edge."""
        tx = (self.link_tx_reg >> 7) & 1 if self.link_busy else 1
        clk = self.link_clk_int if (self.link_busy and (self.link_cfg & 0x40)) else None
        return tx, clk

    # ------------------------------------------------------------------
    # Timer (system-cycle part): returns True when it pulses its IRQ
    # ------------------------------------------------------------------
    _PSC_MASK = (0x000, 0x007, 0x03F, 0x3FF)

    def _timer_edge(self) -> bool:
        c = self.tmr_ctrl
        if not c & 0x80:
            return False
        p = self.tmr_psc
        self.tmr_psc = (p + 1) & 0x3FF
        m = self._PSC_MASK[c & 3]
        if (p & m) != m:
            return False
        d = (self.tmr_cnt - 1) & 0xFFFF
        if d:
            self.tmr_cnt = d
            return False
        self.tmr_expired = 1
        if c & 0x20:
            self.tmr_cnt = self.tmr_reload
        else:
            self.tmr_cnt = 0
            self.tmr_ctrl = c & 0x7F
        return bool(c & 0x40)

    # ------------------------------------------------------------------
    # PPU (one dot per system cycle)
    # ------------------------------------------------------------------
    def _vread(self, a: int) -> int:
        a &= 0xFFFF
        return 0 if (a >> 8) == 0x80 else self.mem[a]

    def _ppu_edge(self) -> int:
        """Advance one dot.  Returns a bitmask of interrupt pulses: 1 = VBlank, 2 = LYC."""
        mem = self.mem
        ctrl = self.ppu_ctrl
        disp_en = ctrl & 0x80
        aw, ah, ht = VID_W, VID_H, VID_HT
        ly = self.ppu_ly
        h = self.h_cnt
        next_ly = 0 if ly == V_TOTAL - 1 else ly + 1
        in_vblank = ly >= ah
        in_hblank = h >= aw
        visible = bool(disp_en) and not in_vblank and not in_hblank
        pf_start = ht - 16
        in_prefetch = bool(disp_en) and next_ly < ah and h >= pf_start
        in_fetch = visible or in_prefetch
        scx_full = (self.scx_hi << 8) | self.ppu_scx
        sub = h & 7
        pulses = 0

        # ---- pixel output for this dot ----
        if visible:
            pos = (h & 7) + (scx_full & 7)
            if ctrl & 4:
                if pos & 8:
                    bg_px, bg_bank, bg_pri = self.nxt_row[pos & 7], self.nxt_bank, self.nxt_bgpri
                else:
                    bg_px, bg_bank, bg_pri = self.cur_row[pos & 7], self.cur_bank, self.cur_bgpri
            else:
                bg_px = bg_bank = bg_pri = 0
            pix = self.pals[bg_bank][bg_px]          # index 0 shows colour 0 of the tile's own bank
            if ctrl & 8:
                h9 = h & 0x1FF
                valid = self.spr_valid
                sx = self.spr_x
                hit = False
                sp_px = sp_prio = sp_bank = 0
                for k in range(7, -1, -1):
                    if valid[k]:
                        dx = (h9 - sx[k]) & 0x1FF                     # R3-8: modulo 512
                        if dx < 8:
                            c = self.spr_pix[k][dx & 7]
                            if c:
                                hit = True; sp_px = c; sp_prio = self.spr_prio[k]; sp_bank = self.spr_bank[k]
                if hit and (bg_px == 0 or (not sp_prio and not bg_pri)):
                    pix = self.pals[sp_bank][sp_px]
            self.cur_fb[ly * 400 + h] = pix
            if self.trace_hash_frames:
                self.vis_hash = ((self.vis_hash ^ pix) * FNV_PRIME) & 0xFFFFFFFF
                self.vis_count += 1
            else:
                self.vis_count += 1

        # ---- 1. background fetch ----
        # slots per tile: ATTR_EN 0 = map, 4 tile bytes (subs 0-4); ATTR_EN 1 = map, attribute, 4 tile bytes (subs 0-5)
        if in_fetch:
            ae = self.attr_en
            attr = self.bg_attr if ae else 0
            first = 2 if ae else 1
            if sub == 0 or (ae and sub == 1):
                fy = ((next_ly if in_prefetch else ly) + self.ppu_scy) & 0xFF
                if in_prefetch:
                    col = (scx_full >> 3) if h < ht - 8 else (scx_full >> 3) + 1
                else:
                    col = (scx_full >> 3) + ((h >> 3) & 0x3F) + 2
                col &= 0x3F
                cell = ((fy >> 3) << 6) | col
                if sub == 0:
                    self.bg_tile_id = self._vread((self.map_hi << 8) + cell)
                else:
                    self.bg_attr = self._vread((self.attr_hi << 8) + cell)
            elif first <= sub <= first + 3:
                fy = ((next_ly if in_prefetch else ly) + self.ppu_scy) & 7
                if attr & 0x40:
                    fy = 7 - fy
                off = sub - first
                tbase = self.tile_hi << 8
                a = tbase + (((attr >> 3) & 1) << 13) + (self.bg_tile_id << 5) + (fy << 2) + off
                d = self._vread(a)
                fr = self.fetch_row
                if attr & 0x20:
                    fr[7 - 2 * off] = d >> 4
                    fr[6 - 2 * off] = d & 0xF
                else:
                    fr[2 * off] = d >> 4
                    fr[2 * off + 1] = d & 0xF
            elif sub == 7:
                self.cur_row = self.nxt_row
                self.nxt_row = list(self.fetch_row)
                self.cur_bank, self.nxt_bank = self.nxt_bank, attr & 3
                self.cur_bgpri, self.nxt_bgpri = self.nxt_bgpri, attr >> 7

        # ---- 2. hblank OAM evaluation / sprite row fetch ----
        if h == aw - 1:
            self.spr_valid = [0] * 8
            self.spr_count = 0
            self.oam_idx = 0
            if ly == V_TOTAL - 1:                             # line 0 is evaluated next: a new frame's overflow
                self.spr_overflow = 0                         # (decision 38; was reset at the end of line 224,
                self.ovf_ly = 0xFF                            # after line 0's evaluation, so line 0 was never seen)
            if disp_en and (ctrl & 8) and next_ly < ah:
                self.oam_state = OAM_SCAN_Y
            else:
                self.oam_state = OAM_IDLE
        elif aw <= h < pf_start:
            os_ = self.oam_state
            if os_ == OAM_IDLE:
                pass
            else:
                oam = self.oam_hi << 8
                idx = self.oam_idx
                if os_ == OAM_SCAN_Y:
                    d = self._vread(oam + idx * 4)
                    spr_h = 16 if (ctrl & 0x10) else 8
                    ydiff = (next_ly - d) & 0xFF                       # R3-8: modulo 256
                    if ydiff < spr_h:
                        if self.spr_count < 8:
                            self.cur_spr_y_off = ydiff & 0xF
                            self.oam_state = OAM_RD_X
                        else:
                            if not self.spr_overflow:
                                self.ovf_ly = next_ly
                            self.spr_overflow = 1
                            self.oam_state = OAM_IDLE
                    elif idx == 31:
                        self.oam_state = OAM_IDLE
                    else:
                        self.oam_idx = idx + 1
                elif os_ == OAM_RD_X:
                    slot = self.spr_count & 7
                    self.spr_x[slot] = (self.spr_x[slot] & 0x100) | self._vread(oam + idx * 4 + 1)
                    self.oam_state = OAM_RD_TILE
                elif os_ == OAM_RD_TILE:
                    self.cur_spr_tile = self._vread(oam + idx * 4 + 2)
                    self.oam_state = OAM_RD_ATTR
                elif os_ == OAM_RD_ATTR:
                    d = self._vread(oam + idx * 4 + 3)
                    slot = self.spr_count & 7
                    self.spr_prio[slot] = d >> 7
                    self.spr_bank[slot] = d & 3
                    self.cur_spr_t8 = (d >> 2) & 1
                    self.cur_spr_yflip = (d >> 6) & 1
                    self.cur_spr_xflip = (d >> 5) & 1
                    self.spr_x[slot] = (self.spr_x[slot] & 0xFF) | (((d >> 4) & 1) << 8)
                    self.oam_byte_idx = 0
                    self.oam_state = OAM_RD_PIX
                else:                                                  # OAM_RD_PIX
                    tall = bool(ctrl & 0x10)
                    yo = self.cur_spr_y_off
                    yf = self.cur_spr_yflip
                    if tall:
                        erow = (15 - yo) & 0xF if yf else yo
                        etile = (self.cur_spr_tile & 0xFE) | ((erow >> 3) & 1)
                    else:
                        erow = ((7 - (yo & 7)) & 7) if yf else (yo & 7)
                        etile = self.cur_spr_tile
                    tbase = self.tile_hi << 8
                    bi = self.oam_byte_idx
                    a = tbase + (self.cur_spr_t8 << 13) + (etile << 5) + ((erow & 7) << 2) + bi
                    d = self._vread(a)
                    slot = self.spr_count & 7
                    pix = self.spr_pix[slot]
                    xf = self.cur_spr_xflip
                    pl = bi * 2
                    pr = pl + 1
                    if not xf:
                        pix[pl] = d >> 4; pix[pr] = d & 0xF
                    else:
                        pix[7 - pl] = d >> 4; pix[7 - pr] = d & 0xF
                    done = bi == 3
                    if done:
                        self.spr_valid[slot] = 1
                        self.spr_count = (self.spr_count + 1) & 0xF
                        if idx == 31:
                            self.oam_state = OAM_IDLE
                        else:
                            self.oam_idx = idx + 1
                            self.oam_state = OAM_SCAN_Y
                    else:
                        self.oam_byte_idx = (bi + 1) & 3
        else:
            self.oam_state = OAM_IDLE

        # ---- 3. dot / scanline counters and interrupts ----
        lhb = self.lyc_hb
        if lhb and h == aw - 1 and ly == self.ppu_lyc:
            self.lyc_flag = 1
            if ctrl & 0x20: pulses |= 2
        if h == ht - 1:
            self.h_cnt = 0
            if ly == V_TOTAL - 1:
                self.ppu_ly = 0
                if not lhb and self.ppu_lyc == 0:
                    self.lyc_flag = 1
                    if ctrl & 0x20: pulses |= 2
                self._frame_end(ah)
            else:
                self.ppu_ly = ly + 1
                if ly + 1 == ah:
                    self.vblank_flag = 1
                    if ctrl & 0x40: pulses |= 1
                if not lhb and ly + 1 == self.ppu_lyc:
                    self.lyc_flag = 1
                    if ctrl & 0x20: pulses |= 2
        else:
            self.h_cnt = (h + 1) & 0x3FF
        return pulses

    def _frame_end(self, ah: int) -> None:
        self.frames += 1
        self.frame_fb = self.cur_fb
        self.cur_fb = list(self.cur_fb)
        self.frame_w = VID_W
        self.frame_h = VID_H
        if self.trace and self.trace_hash_frames:
            self._t("P %d %d %08X" % (self.frames - 1, self.vis_count, self.vis_hash))
        self.vis_count = 0
        self.vis_hash = FNV_INIT

    # ------------------------------------------------------------------
    # One system cycle
    # ------------------------------------------------------------------
    def cycle(self) -> None:
        # -------- bus phase (sub 0-1) --------
        pre_dma = self.dma_active
        if pre_dma and self.dma_act_q:                       # DMA owns the bus
            wr = bool(self.dma_fill or self.dma_rd_phase)
            addr = self.dma_dst if wr else self.dma_src
            wdata = (self.dma_src & 0xFF) if self.dma_fill else self.dma_rd_buf
        else:
            addr = self.bus_addr
            wdata = self.bus_wdata
            wr = self.bus_we and not self.cpu_we_seen
        # read data is latched before the write lands (same clk edge in the RTL)
        self.m_rdata_q = self._mmio_read(addr) if (addr >> 8) == 0x80 else self.mem[addr]
        if wr:
            if self.trace:
                self._t(f"W {self.cyc} {addr:04X} {wdata:02X}")
            if (addr >> 8) == 0x80:
                self._mmio_write(addr, wdata)
            elif addr < 0x8000:
                self.mem[addr] = wdata
            elif self.board is not None:                     # cart window, mapper registers (emu/oq85_board.py)
                self.board.bus_write(addr, wdata)

        # state seen by the edge: writes of this cycle have landed (a DMA start already stalls the CPU)
        dma_now = self.dma_active

        # -------- optional per-cycle trace (pre-edge state) --------
        if self.trace and self.trace_level >= 2:
            self._t("C %d %X %04X %04X %d %02X %d%d%d%d %d %d" % (
                self.cyc, self.state, self.pc, self.bus_addr, int(self.bus_we), self.pack_flags(),
                int(self.irq_pending), int(self.halted_wai), int(self.halted), int(dma_now),
                self.ppu_ly, self.h_cnt))

        # -------- edge --------
        seen = self.bus_we and dma_now
        if not dma_now:
            self._cpu_edge()
        pp = self._ppu_edge()
        pend = bool(pp)
        src = pp & 3                                          # bit0 VBlank, bit1 LYC
        if self.dma_act_q and dma_now:
            if self._dma_edge():
                pend = True
                src |= 4                                      # bit2 DMA
        if self._io_edge():
            pend = True
            src |= 8                                          # bit3 link
        if self.tmr_ctrl & 0x80 and self._timer_edge():
            pend = True
            src |= 16                                         # bit4 timer
        self.irq_cause |= src                                 # latch sets at the pulse, after this cycle's writes
        if pend:
            self.irq_pending = True
        self.cpu_we_seen = seen
        self.dma_act_q = dma_now
        if self.audio and self.cyc & 1:                       # 4 MHz PSG enable: every second system cycle, the odd ones
            self.psg.tick()
        self.cyc += 1

    # ------------------------------------------------------------------
    # Run control
    # ------------------------------------------------------------------
    def run_cycles(self, n: int) -> None:
        cyc = self.cycle
        for _ in range(n):
            cyc()

    def run(self, max_cycles: int = 1_000_000, max_instr: int | None = None,
            frames: int | None = None, stop_on_halt: bool = True) -> None:
        end = self.cyc + max_cycles
        f_end = None if frames is None else self.frames + frames
        i_end = None if max_instr is None else self.instr + max_instr
        cyc = self.cycle
        while self.cyc < end:
            cyc()
            if stop_on_halt and self.halted:
                break
            if f_end is not None and self.frames >= f_end:
                break
            if i_end is not None and self.instr >= i_end:
                break

    def run_frame(self) -> None:
        """Run until one more video frame has completed (133,200 system cycles)."""
        self.run(max_cycles=2 * VID_HT * V_TOTAL * 2, frames=1, stop_on_halt=False)

    # ------------------------------------------------------------------
    # Trace helpers
    # ------------------------------------------------------------------
    def _t(self, line: str) -> None:
        self.trace.write(line + "\n")

    def final_dump(self) -> list[str]:
        r = self.r
        out = []
        out.append("E CPU cyc=%d pc=%04X fl=%02X r=%s st=%X ip=%d wai=%d hlt=%d" % (
            self.cyc, self.pc, self.pack_flags(), "".join("%02X" % x for x in r), self.state,
            int(self.irq_pending), int(self.halted_wai), int(self.halted)))
        out.append("E RAM fnv=%08X" % fnv_bytes(self.mem[0:0x8000]))
        out.append("E PPU ctrl=%02X scx=%02X sx9=%d scy=%02X ly=%d lyc=%02X tile=%02X map=%02X oam=%02X h=%d fl=%d%d%d" % (
            self.ppu_ctrl, self.ppu_scx, self.scx_hi, self.ppu_scy, self.ppu_ly, self.ppu_lyc,
            self.tile_hi, self.map_hi, self.oam_hi, self.h_cnt, self.lyc_flag, self.vblank_flag,
            self.spr_overflow))
        out.append("E PAL " + " ".join("%02X" % p for p in self.pals[0]))
        out.append("E PALB sel=%d attr=%02X c2=%d ovf=%02X | %s" % (self.pal_bank, self.attr_hi, (self.lyc_hb << 1) | self.attr_en, self.ovf_ly, " | ".join(
            " ".join("%02X" % p for p in self.pals[b]) for b in (1, 2, 3))))
        out.append("E DMA src=%04X dst=%04X len=%04X ctrl=%02X act=%d" % (
            self.dma_src, self.dma_dst, self.dma_len,
            (self.dma_irq_en << 2) | (self.dma_fill << 1) | self.dma_ctrl_en, int(self.dma_active)))
        out.append("E IO pad=%02X ltx=%02X lrx=%02X lcfg=%02X busy=%d" % (
            self.pad_state, self.link_tx_reg, self.link_rx_reg, self.link_cfg, self.link_busy))
        out.append("E PAD2 s2=%02X s3=%02X s4=%02X" % (self.pad_state2, self.pad_state3, self.pad_state4))
        out.append("E SYS cause=%02X" % self.irq_cause)
        out.append("E TMR cnt=%04X rel=%04X ctrl=%02X psc=%03X exp=%d" % (
            self.tmr_cnt, self.tmr_reload, self.tmr_ctrl, self.tmr_psc, self.tmr_expired))
        out.append("E MUL a=%02X b=%02X ctrl=%02X res=%04X acc=%06X" % (
            self.mul_a, self.mul_b, self.mul_ctrl, self.mul_res, self.mul_acc))
        out.append("E PSG " + " ".join("%02X" % x for x in self.psg_ctrl) + " | " +
                   " ".join("%02X" % x for x in self.psg_wave))
        if self.audio:
            out.append("E AUD ticks=%d ones=%d fnv=%08X" % (self.psg.ticks, self.psg.ones, self.psg.fnv))
        if self.board is not None:
            out.extend(self.board.dump())
        return out

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    def render_frame(self) -> tuple[int, int, list[tuple[int, int, int]]]:
        """Last completed frame as RGB888 (the live frame if none has completed yet)."""
        if self.frame_fb is not None:
            fb, w, h = self.frame_fb, self.frame_w, self.frame_h
        else:
            fb, w, h = self.cur_fb, VID_W, VID_H
        out = []
        cvt = rgb222_to_rgb888
        for y in range(h):
            row = fb[y * 400:y * 400 + w]
            out.extend(cvt(p) for p in row)
        return w, h, out


# ----------------------------------------------------------------------
# Image writers and GUI (unchanged behaviour from the v1 tool)
# ----------------------------------------------------------------------
def save_bmp(path: Path, width: int, height: int, fb: list[tuple[int, int, int]]) -> None:
    row_stride = (width * 3 + 3) & ~3
    pixel_bytes = row_stride * height
    hdr = struct.pack("<2sIHHI IIIHHIIIIII", b"BM", 54 + pixel_bytes, 0, 0, 54, 40, width, height,
                      1, 24, 0, pixel_bytes, 2835, 2835, 0, 0)
    body = bytearray(pixel_bytes)
    for y in range(height):
        src = (height - 1 - y) * width
        dst = y * row_stride
        for x in range(width):
            r, g, b = fb[src + x]
            body[dst + x * 3] = b
            body[dst + x * 3 + 1] = g
            body[dst + x * 3 + 2] = r
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(hdr + bytes(body))


def save_ppm(path: Path, width: int, height: int, fb: list[tuple[int, int, int]]) -> None:
    body = bytearray(width * height * 3)
    for i, (r, g, b) in enumerate(fb):
        body[i * 3] = r; body[i * 3 + 1] = g; body[i * 3 + 2] = b
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(f"P6\n{width} {height}\n255\n".encode("ascii") + bytes(body))


def save_png(path: Path, width: int, height: int, fb: list[tuple[int, int, int]], scale: int = 1) -> None:
    """RGB888 pixels to a .png (no third-party libraries).  scale repeats every pixel scale x scale times (nearest neighbour)."""
    raw = bytearray()
    for y in range(height):
        row = bytearray()
        for (r, g, b) in fb[y * width:(y + 1) * width]:
            row += bytes((r, g, b)) * scale
        raw += (b"\x00" + bytes(row)) * scale
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width * scale, height * scale, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def save_wav(path: Path, samples: list[int], rate: int, full_scale: int, loud: bool = False) -> int:
    """16-bit mono .wav from Psg.samples (sums of the 0..420 mixer value over `decim` ticks).  full_scale is the sum a fully loud
    mix would give (420 * decim).  The mean is removed so a held level is silent; returns the peak amplitude written (0..32767).
    loud=True scales the loudest sample up to 90% of full scale (the chip's own level is much lower, as a real amplifier would add gain)."""
    n = len(samples)
    mean = sum(samples) / n if n else 0.0
    gain = 30000.0 / (full_scale / 2.0)
    if loud and n:
        top = max(abs(v - mean) for v in samples)
        if top > 0:
            gain = 29000.0 / top
    pcm = bytearray()
    peak = 0
    for v in samples:
        x = int(round((v - mean) * gain))
        x = max(-32768, min(32767, x))
        peak = max(peak, abs(x))
        pcm += struct.pack("<h", x)
    hdr = (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
           + b"data" + struct.pack("<I", len(pcm)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(hdr + bytes(pcm))
    return peak


def _fb_to_photo_rows(width: int, height: int, fb) -> str:
    rows = []
    for y in range(height):
        rows.append("{" + " ".join(f"#{r:02x}{g:02x}{b:02x}" for (r, g, b) in fb[y * width:(y + 1) * width]) + "}")
    return " ".join(rows)


class PadLatch:
    """Window keyboard to pad bits.  The emulator runs a frame in a fraction of a second, so a quick tap
    can begin and end between two emulated frames and be missed.  A tapped key therefore stays down for at
    least `min_frames` emulated frames; a key that is held stays down while held."""

    def __init__(self, min_frames: int = 2) -> None:
        self.min_frames = min_frames
        self.held = 0
        self.left: dict = {}

    def press(self, bit: int) -> None:
        self.held |= bit
        self.left[bit] = self.min_frames

    def release(self, bit: int) -> None:
        self.held &= ~bit

    def clear(self) -> None:
        self.held = 0
        self.left.clear()

    def pad(self) -> int:
        v = self.held
        for bit, n in self.left.items():
            if n > 0:
                v |= bit
        return v

    def frame_done(self) -> None:
        for bit in list(self.left):
            self.left[bit] -= 1
            if self.left[bit] <= 0:
                del self.left[bit]


def try_show_window(emu: OQ85Emulator, rom_bytes: bytes, base_addr: int, base_pad: int,
                    scale: int = 2, wav_path: Path | None = None, wav_loud: bool = False) -> bool:
    """Interactive Tk window.  Pure-Python cycle-exact emulation runs a few frames per second, far too slow for live sound,
    so with wav_path the PSG output is recorded in emulated time and written to a .wav when the window closes (Esc or the X)."""
    try:
        import tkinter as tk
    except Exception:
        return False
    keys = {
        "Up": PAD_BIT_UP, "w": PAD_BIT_UP, "W": PAD_BIT_UP,
        "Down": PAD_BIT_DOWN, "s": PAD_BIT_DOWN, "S": PAD_BIT_DOWN,
        "Left": PAD_BIT_LEFT, "a": PAD_BIT_LEFT, "A": PAD_BIT_LEFT,
        "Right": PAD_BIT_RIGHT, "d": PAD_BIT_RIGHT, "D": PAD_BIT_RIGHT,
        "z": PAD_BIT_A, "Z": PAD_BIT_A, "j": PAD_BIT_A, "J": PAD_BIT_A,
        "x": PAD_BIT_B, "X": PAD_BIT_B, "k": PAD_BIT_B, "K": PAD_BIT_B,
        "Shift_L": PAD_BIT_SELECT, "Shift_R": PAD_BIT_SELECT,
        "Return": PAD_BIT_START, "space": PAD_BIT_START,
        # PAD_STATE2 bits ride in bits 8-15 of the latch
        "q": PAD2_BIT_L << 8, "Q": PAD2_BIT_L << 8, "e": PAD2_BIT_R << 8, "E": PAD2_BIT_R << 8,
        "c": PAD2_BIT_X << 8, "C": PAD2_BIT_X << 8, "v": PAD2_BIT_Y << 8, "V": PAD2_BIT_Y << 8,
        "o": PAD2_BIT_OWL << 8, "O": PAD2_BIT_OWL << 8,
    }
    try:
        emu.run_frame()
        width, height, fb = emu.render_frame()
        root = tk.Tk()
        root.title(f"OQ 85 ({width}x{height}) - Arrows/WASD, Z/J=A, X/K=B, Enter=Start, Q/E=L/R, C/V=X/Y, O=OWL, Tab=fast, R=Reset")
        status = tk.StringVar()
        canvas = tk.Canvas(root, width=width * scale, height=height * scale, highlightthickness=0)
        canvas.pack()
        tk.Label(root, textvariable=status, anchor="w", padx=6).pack(fill="x")
        img = tk.PhotoImage(width=width, height=height)
        img.put(_fb_to_photo_rows(width, height, fb))
        scaled = img.zoom(scale, scale)
        canvas.create_image(0, 0, anchor="nw", image=scaled)
        pad = PadLatch(2)
        keep = {"emu": emu, "fast": False, "fps": 0.0, "key": "-"}

        def on_press(ev) -> None:
            k = getattr(ev, "keysym", "")
            if k in ("r", "R"):
                pad.clear()
                e = OQ85Emulator(audio=wav_path is not None, record_audio=wav_path is not None)
                e.load_rom(rom_bytes, base_addr=base_addr)
                keep["emu"] = e
            elif k == "Escape":
                root.destroy()
            elif k == "Tab":
                keep["fast"] = not keep["fast"]
            elif k in keys:
                pad.press(keys[k])
                keep["key"] = k

        def on_release(ev) -> None:
            k = getattr(ev, "keysym", "")
            if k in keys:
                pad.release(keys[k])

        root.bind("<KeyPress>", on_press)
        root.bind("<KeyRelease>", on_release)

        def tick() -> None:
            nonlocal scaled
            e = keep["emu"]
            n = 8 if keep["fast"] else 1
            t0 = time.time()
            for _ in range(n):
                e.pad_in = (base_pad | pad.pad()) & 0xFF
                e.pad_in2 = (pad.pad() >> 8) & 0xFF
                e.run_frame()
                pad.frame_done()
            t1 = time.time()
            w, h, f = e.render_frame()
            img.put(_fb_to_photo_rows(w, h, f))
            scaled = img.zoom(scale, scale)
            canvas.itemconfigure(1, image=scaled)
            t2 = time.time()
            emu_ms = (t1 - t0) * 1000.0 / n          # per emulated frame
            draw_ms = (t2 - t1) * 1000.0             # per picture
            tot = max(t2 - t0, 1e-6)
            sm = lambda old, new: new if not old else 0.7 * old + 0.3 * new
            keep["fps"] = sm(keep["fps"], n / tot)
            keep["emu_ms"] = sm(keep.get("emu_ms", 0.0), emu_ms)
            keep["draw_ms"] = sm(keep.get("draw_ms", 0.0), draw_ms)
            status.set(f"{'FAST x8' if keep['fast'] else 'normal'} | {keep['fps']:4.1f} frames/s (hardware 60) | "
                       f"emulate {keep['emu_ms']:3.0f} ms/frame + draw {keep['draw_ms']:3.0f} ms/picture | "
                       f"frame {e.frames} | key {keep['key']} | PAD=${e.pad_state:02X} ${e.pad_state2:02X}")
            root.after(1, tick)

        root.after(1, tick)
        root.mainloop()
        if wav_path is not None:
            p = keep["emu"].psg
            peak = save_wav(wav_path, p.samples, 4_000_000 // p.decim, 420 * p.decim, wav_loud)
            print(f"Saved {len(p.samples)} samples ({len(p.samples) / (4_000_000 // p.decim):.1f} s of emulated sound, peak {peak}) -> {wav_path}")
        return True
    except Exception:
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="Run an OQ 85 ROM image (cycle-exact REV3 emulator)")
    ap.add_argument("rom", type=Path, help="assembled .bin (loaded at --base, default $C000)")
    ap.add_argument("--base", type=lambda s: int(s, 0), default=PC_RESET, help="load address")
    ap.add_argument("--cycles", type=lambda s: int(s, 0), default=None, help="system cycles to run")
    ap.add_argument("--max-steps", type=int, default=None, help="stop after this many instructions")
    ap.add_argument("--frames", type=int, default=None, help="stop after this many video frames")
    ap.add_argument("--pad", type=lambda s: int(s, 0), default=0x00, help="byte the pad hardware shifts in")
    ap.add_argument("--pad2", type=lambda s: int(s, 0), default=0x00, help="pad 1 extra byte (PAD_STATE2: OWL, L, R, X, Y)")
    ap.add_argument("--pad3", type=lambda s: int(s, 0), default=0x00, help="pad 2 main byte (PAD_STATE3)")
    ap.add_argument("--pad4", type=lambda s: int(s, 0), default=0x00, help="pad 2 extra byte (PAD_STATE4)")
    ap.add_argument("--dump-zp", action="store_true", help="print non-zero Zero-Page bytes")
    ap.add_argument("--bmp", type=Path, default=None, help="save the last frame as .bmp")
    ap.add_argument("--ppm", type=Path, default=None, help="save the last frame as .ppm")
    ap.add_argument("--png", type=Path, default=None, help="save the last frame as .png")
    ap.add_argument("--scale", type=int, default=1, help="pixel repeat for --png (default 1)")
    ap.add_argument("--wav-loud", action="store_true", help="with --wav: scale the loudest sample to 90 percent of full scale")
    ap.add_argument("--wav", type=Path, default=None, help="render the PSG output to a 16-bit mono .wav (50 kHz)")
    ap.add_argument("--window", action="store_true", help="interactive Tk window")
    ap.add_argument("--board", choices=("station", "pocket"), default=None,
                    help="run on the Platform Contract board (mapper, cards, device RAM, clock chip; tools/oq85_boards.py)")
    ap.add_argument("--brom", type=Path, default=None,
                    help="with --board (station if not given): this board ROM image instead of the test pattern, e.g. "
                         "build/owl/board_rom.bin from tools/build_owl.py, run with the system ROM build/owl/sysrom.bin")
    ap.add_argument("--setup-done", action="store_true",
                    help="with --board: the clock chip holds valid device settings with setup done (OWL skips its "
                         "setup notice)")
    ap.add_argument("--trace", type=Path, default=None, help="write an RTL-comparable trace here")
    ap.add_argument("--trace-level", type=int, default=1, help="1 = F/Q/W/P/E lines, 2 = add per-cycle C lines")
    args = ap.parse_args()

    rom_bytes = args.rom.read_bytes()
    emu = OQ85Emulator(audio=args.wav is not None, record_audio=args.wav is not None)
    emu.pad_in = args.pad & 0xFF
    emu.pad_in2, emu.pad_in3, emu.pad_in4 = args.pad2 & 0xFF, args.pad3 & 0xFF, args.pad4 & 0xFF
    emu.load_rom(rom_bytes, base_addr=args.base)
    if args.brom and not args.board:
        args.board = "station"
    if args.board:
        import oq85_boards
        spec = oq85_boards.build(args.board, rom_bytes, args.base)
        if args.brom:
            spec.brom = bytearray(args.brom.read_bytes())
        if args.setup_done:
            spec.rtc = oq85_boards.rtc_with_settings(0x01)
        spec.make().attach(emu)

    tf = None
    if args.trace:
        args.trace.parent.mkdir(parents=True, exist_ok=True)
        tf = open(args.trace, "w")
        emu.trace = tf
        emu.trace_level = args.trace_level
        emu.trace_hash_frames = True
        tf.write("# OQ85 trace v2\n")

    if args.cycles is None and args.max_steps is None and args.frames is None:
        args.cycles = 2_000_000
    emu.run(max_cycles=args.cycles if args.cycles is not None else 1 << 40,
            max_instr=args.max_steps, frames=args.frames,
            stop_on_halt=args.cycles is None)
    if tf:
        for line in emu.final_dump():
            emu._t(line)
        tf.close()

    print(f"Halted={emu.halted} | Cycles={emu.cyc} | Instr={emu.instr} | PC=${emu.pc:04X} | "
          f"LY={emu.ppu_ly} | Frames={emu.frames} | PAD=${emu.pad_state:02X}")
    print("Registers:", " ".join(f"R{i}=${v:02X}" for i, v in enumerate(emu.r)))
    print(f"Flags: Z={emu.fz} C={emu.fc} N={emu.fn} V={emu.fv} I={emu.fi}")
    print(f"Zero-Page[$0010] = ${emu.mem[0x0010]:02X} ({emu.mem[0x0010]})")
    if args.dump_zp:
        nz = [(a, emu.mem[a]) for a in range(0x100) if emu.mem[a]]
        print("Non-zero ZP:", ", ".join(f"${a:02X}=${v:02X}" for a, v in nz) or "(none)")

    if args.wav:
        peak = save_wav(args.wav, emu.psg.samples, 4_000_000 // emu.psg.decim, 420 * emu.psg.decim, args.wav_loud)
        print(f"Saved {len(emu.psg.samples)} samples ({len(emu.psg.samples) / (4_000_000 // emu.psg.decim):.2f} s, peak {peak}) -> {args.wav}")
    if args.bmp or args.ppm or args.png:
        w, h, fb = emu.render_frame()
        if args.png:
            save_png(args.png, w, h, fb, max(1, args.scale)); print(f"Saved {w}x{h} PNG -> {args.png}")
        if args.bmp:
            save_bmp(args.bmp, w, h, fb); print(f"Saved {w}x{h} BMP -> {args.bmp}")
        if args.ppm:
            save_ppm(args.ppm, w, h, fb); print(f"Saved {w}x{h} PPM -> {args.ppm}")

    if args.window:
        print("The Python emulator is the test reference now and is too slow to play: open the file in OQ85.exe "
              "instead (drag it onto the .exe).")
        return
        if not try_show_window(emu, rom_bytes, args.base, args.pad & 0xFF, wav_path=args.wav, wav_loud=args.wav_loud):
            print("No GUI display available; use --bmp to inspect the frame.")


if __name__ == "__main__":
    main()
