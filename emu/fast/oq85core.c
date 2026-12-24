/* OQ 85 fast core: a C port of emu/oq85_emu.py (the chip) and emu/oq85_board.py (the board), cycle for cycle.

   emu/oq85_emu.py stays the reference: it is the model that is parity-tested against the RTL.  This file follows it
   line by line (same names, same order of updates inside a cycle), and tests/test_fast.py checks that both write
   identical traces (every instruction fetch, interrupt, bus write, frame hash, sound hash and the final state) on the
   parity ROMs, the boot ROM, OWL, Ten 85 and the hardware demo.  Change the Python model first, then this file.

   Built as a shared library (tools/build_fast.py) and used from Python through ctypes (emu/oq85_fast.py).
   On Windows it can also play the sound live (waveOut). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#include <mmsystem.h>
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif

#define FNV_INIT 0x811C9DC5u
#define FNV_PRIME 0x01000193u
#define WIN_MASK ((1u << 22) - 1)

enum { IF_LO, IF_HI, EXEC, MEM_RD, CALL_PUSH_PCL, POP_FLAGS, POP_PCL, POP_PCH_JUMP,
       IRQ_PUSH_PCL, IRQ_PUSH_FLG, IRQ_VEC_LO, IRQ_VEC_HI };
enum { OAM_IDLE, OAM_SCAN_Y, OAM_RD_X, OAM_RD_TILE, OAM_RD_ATTR, OAM_RD_PIX };
enum { SRC_ROM, SRC_SIDE, SRC_TOP, SRC_DRAM };

static const uint8_t DEFAULT_PAL[16] = {
    0x3E, 0x2D, 0x19, 0x04, 0x30, 0x0C, 0x03, 0x3C, 0x0F, 0x33, 0x38, 0x23, 0x15, 0x2A, 0x3F, 0x00 };
static const uint8_t DUTY[4] = { 0x01, 0x03, 0x0F, 0x3F };
static const uint16_t PSC_MASK[4] = { 0x000, 0x007, 0x03F, 0x3FF };

typedef struct {
    uint8_t *data; uint32_t len; uint32_t ram_from; int wp; int present; int exists;
} Card;

typedef struct {
    int on;
    uint8_t *rom; uint32_t rom_len;
    Card side, top;
    int has_top;
    uint8_t *dram; uint32_t dram_len;
    uint8_t rtc[64];
    int batt_low;
    int src[2], base[2], page[2], we[2];
    int shadow, armed, chg_side, chg_top, rtc_addr;
    int prev_sp, prev_tp;
    uint8_t keys[16]; int nkeys, kb, mods, text_mode;   /* typed keys waiting, a keyboard plugged in, Shift/Ctrl, text mode (decision 67) */
    int mouse, mbtn, mcnt[2], mlat[2], msel;             /* a USB mouse (decision 82): plugged in, buttons, motion counters, taken, MOUSE_DATA shows dy */
} Board;

typedef struct {
    uint8_t ctrl[16], wave[16];
    int synth, record, decim;
    int32_t *rec; size_t rec_n, rec_cap;          /* recorded sums (like Psg.samples) */
    int32_t acc; int n;
    int p1_period_cur, p1_cnt, p2_cnt, wav_cnt, p1_step, p2_step, wav_idx;
    int lfsr, noise_div, p1_vol, p2_vol, noi_vol, p1_env_cnt, p2_env_cnt, noi_env_cnt, p1_swp_cnt;
    int frame_div, frame_half, dsm_acc;
    uint64_t ticks, ones; uint32_t fnv;
    /* live output ring (sums, like rec) */
    int live; int32_t *ring; uint32_t ring_cap, ring_w, ring_r;
} Psg;

typedef struct {
    /* spec */
    int pc_reset, sp_reset, irq_vec, vid_w, vid_h, vid_ht, v_total;
    int sys_id, sys_rev, sys_caps, sys_caps2, res_w, res_h;
    int audio;
    uint8_t mem[0x10000];
    /* CPU */
    uint8_t r[8];
    int pc, fz, fc, fn, fv, fi, state, ret_pc_lo, rd_latch, lo_latch, tmp_lo;
    int irq_pending, halted_wai, halted;
    int bus_addr, bus_wdata, bus_we, m_rdata_q, cpu_we_seen, dma_act_q;
    uint64_t cyc, instr;
    int irq_cause;
    /* PPU */
    int ppu_ctrl, lyc_flag, vblank_flag, spr_overflow, ppu_scx, scx_hi, ppu_scy, ppu_ly, ppu_lyc;
    int tile_hi, map_hi, oam_hi;
    uint8_t pals[4][16];
    int pal_bank, attr_hi, attr_en, lyc_hb, ovf_ly, bg_attr, cur_bank, nxt_bank, cur_bgpri, nxt_bgpri, cur_spr_t8;
    int spr_bank[8];
    int h_cnt, bg_tile_id;
    uint8_t cur_row[8], nxt_row[8], fetch_row[8];
    int oam_state, oam_idx, spr_count, cur_spr_y_off, cur_spr_tile, cur_spr_yflip, cur_spr_xflip, oam_byte_idx;
    int spr_valid[8], spr_x[8], spr_prio[8];
    uint8_t spr_pix[8][8];
    uint8_t cur_fb[400 * 200], frame_fb[400 * 200];
    int has_frame;
    uint64_t frames;
    uint32_t vis_count, vis_hash;
    Psg psg;
    /* DMA */
    int dma_src, dma_dst, dma_len, dma_fill, dma_irq_en, dma_ctrl_en, dma_active, dma_rd_phase, dma_rd_buf;
    /* pad / link */
    int pad_in, pad_in2, pad_in3, pad_in4, pad_state, pad_state2, pad_state3, pad_state4;
    int pad_shift_hi, pad2_shift_hi, pad_bit_cnt, pad_poll_div;
    int link_rx_in, link_clk_in, lclk_prev, link_tx_reg, link_rx_reg, link_cfg, link_bit_cnt, link_busy, link_clk_int, link_div;
    /* timer, multiplier */
    int tmr_cnt, tmr_reload, tmr_ctrl, tmr_psc, tmr_expired;
    int mul_a, mul_b, mul_ctrl, mul_res, mul_acc;
    Board board;
    /* trace */
    FILE *trace; int trace_level, trace_hash_frames;
    /* write log (oq_log_writes): frame, address, value of every write to $80xx registers lo..hi */
    int wlog_on, wlog_lo, wlog_hi; int32_t *wlog; long long wlog_n, wlog_cap;
#ifdef _WIN32
    HWAVEOUT wo; WAVEHDR hdr[8]; int16_t *wbuf[8]; int wo_open; int wo_next;
    double hp_x, hp_y;
#endif
} Emu;

static uint32_t fnv_bytes(const uint8_t *d, size_t n) {
    uint32_t h = FNV_INIT;
    for (size_t i = 0; i < n; i++) h = (h ^ d[i]) * FNV_PRIME;
    return h;
}

/* =========================================================== board (emu/oq85_board.py) */
static int rtc_read(Board *b, int a) {
    a &= 63;
    if (a == 0x0A) return b->rtc[a] & 0x7F;
    if (a == 0x0C) return 0x00;
    if (a == 0x0D) return 0x80;
    return b->rtc[a];
}

static int days_in(int month, int year) {
    if (month == 2) return (year & 3) == 0 ? 29 : 28;
    return (month == 4 || month == 6 || month == 9 || month == 11) ? 30 : 31;
}

static void rtc_tick_regs(uint8_t *r) {
    if (r[0x0B] & 0x80) return;
    r[0] = (uint8_t)(r[0] + 1);
    if (r[0] < 60) return;
    r[0] = 0;
    r[2] = (uint8_t)(r[2] + 1);
    if (r[2] < 60) return;
    r[2] = 0;
    r[4] = (uint8_t)(r[4] + 1);
    if (r[4] < 24) return;
    r[4] = 0;
    r[6] = r[6] >= 7 ? 1 : r[6] + 1;
    if (r[7] < days_in(r[8], r[9])) { r[7]++; return; }
    r[7] = 1;
    if (r[8] < 12) { r[8]++; return; }
    r[8] = 1;
    r[9] = r[9] >= 99 ? 0 : r[9] + 1;
}

static void present_bits(Board *b, int *sp, int *tp) {
    *sp = b->side.exists && b->side.present;
    *tp = b->has_top && b->top.exists && b->top.present;
}

static int board_status(Board *b) {
    int sp, tp; present_bits(b, &sp, &tp);
    int swp = b->side.exists && b->side.wp;
    int twp = b->has_top ? (b->top.exists && b->top.wp) : 0;
    return sp | (swp << 1) | (tp << 2) | (twp << 3) | (b->chg_side << 4) | ((b->has_top ? b->chg_top : 0) << 5) | (b->batt_low << 6);
}

static int reg_read(Board *b, int a) {
    int k = a & 0xF;
    switch (k) {
    case 0x0: return b->src[0];
    case 0x1: return b->base[0];
    case 0x2: return b->page[0];
    case 0x3: return b->src[1];
    case 0x4: return b->base[1];
    case 0x5: return b->page[1];
    case 0x6: return b->we[0] | (b->we[1] << 1) | (b->shadow << 2);
    case 0x7: return b->armed ? 0x5A : 0x00;
    case 0x8: return board_status(b);
    case 0x9: return 0x01;
    case 0xA: return (b->nkeys > 0) | (b->kb << 1) | ((b->mods & 3) << 2) | (b->text_mode << 4);
    case 0xB: return b->nkeys > 0 ? b->keys[0] : 0x00;
    case 0xC: return b->rtc_addr;
    case 0xD: return rtc_read(b, b->rtc_addr);
    case 0xE: return b->mouse ? ((b->mbtn & 7) | (b->msel << 3) | ((b->mcnt[0] || b->mcnt[1]) << 4) | 0x80) : 0x00;
    case 0xF: return b->mouse ? (b->mlat[b->msel] & 0xFF) : 0x00;
    }
    return 0;
}

/* source s: data and length, card (or NULL); returns 0 when nothing answers */
static int source(Board *b, int s, uint8_t **data, uint32_t *len, Card **card) {
    *card = NULL;
    if (s == SRC_ROM) { *data = b->rom; *len = b->rom_len; return 1; }
    if (s == SRC_DRAM) { *data = b->dram; *len = b->dram_len; return 1; }
    Card *c = (s == SRC_SIDE) ? &b->side : &b->top;
    if (s == SRC_TOP && !b->has_top) return 0;
    if (!c->exists || !c->present) return 0;
    *data = c->data; *len = c->len; *card = c;
    return 1;
}

static uint32_t eff(Board *b, int slot, uint32_t off) {
    return (((uint32_t)b->base[slot] << 14) + ((uint32_t)b->page[slot] << 13) + off) & WIN_MASK;
}

static uint32_t win_offset(Board *b, int addr) {
    if (addr < 0xA000) {
        if (b->shadow && addr < 0x8200) return addr - 0x8100;
        return addr - 0x8000;
    }
    return addr - 0xA000;
}

static void mirror_regs(Emu *e) {
    for (int a = 0xFFE0; a < 0xFFF0; a++) e->mem[a] = (uint8_t)reg_read(&e->board, a);
}

static void fill_span(uint8_t *m, int a0, int a1, uint32_t e0, uint8_t *data, uint32_t len) {
    for (int i = 0; i < a1 - a0; i++) {
        uint32_t ee = (e0 + i) & WIN_MASK;
        m[a0 + i] = ee < len ? data[ee] : 0xFF;
    }
}

static void board_refresh(Emu *e) {
    Board *b = &e->board;
    uint8_t *m = e->mem;
    for (int s = 0; s < 2; s++) {
        int lo = s == 0 ? 0x8100 : 0xA000, hi = s == 0 ? 0xA000 : 0xC000;
        uint8_t *data; uint32_t len; Card *c;
        if (!source(b, b->src[s], &data, &len, &c)) { memset(m + lo, 0xFF, hi - lo); continue; }
        if (s == 0 && b->shadow) {
            fill_span(m, 0x8100, 0x8200, eff(b, 0, 0), data, len);
            fill_span(m, 0x8200, 0xA000, eff(b, 0, 0x200), data, len);
        } else {
            fill_span(m, lo, hi, eff(b, s, lo - (s == 0 ? 0x8000 : 0xA000)), data, len);
        }
    }
    mirror_regs(e);
}

static void reg_write(Emu *e, int a, int v) {
    Board *b = &e->board;
    int k = a & 0xF;
    int armed = b->armed;
    b->armed = 0;
    int remap = 0;
    if (k == 0x0 || k == 0x3) { b->src[k / 3] = v & 3; remap = 1; }
    else if (k == 0x1 || k == 0x4) { b->base[k / 4] = v; remap = 1; }
    else if (k == 0x2 || k == 0x5) { b->page[k / 5] = v; remap = 1; }
    else if (k == 0x6) {
        int wa = v & 1, wb = (v >> 1) & 1;
        if (!armed) { wa &= b->we[0]; wb &= b->we[1]; }
        b->we[0] = wa; b->we[1] = wb;
        int sh = (v >> 2) & 1;
        remap = sh != b->shadow;
        b->shadow = sh;
    }
    else if (k == 0x7) b->armed = v == 0x5A;
    else if (k == 0x8) { if (v & 0x10) b->chg_side = 0; if (v & 0x20) b->chg_top = 0; }
    else if (k == 0xA) {
        b->text_mode = (v >> 4) & 1;
        if ((v & 1) && b->nkeys > 0) { memmove(b->keys, b->keys + 1, (size_t)(b->nkeys - 1)); b->nkeys--; }
    }
    else if (k == 0xC) b->rtc_addr = v & 63;
    else if (k == 0xD) b->rtc[b->rtc_addr & 63] = (uint8_t)v;
    else if (k == 0xE) {
        if (v & 1) { b->mlat[0] = b->mcnt[0]; b->mlat[1] = b->mcnt[1]; b->mcnt[0] = b->mcnt[1] = 0; b->msel = 0; }
        else if (v & 2) b->msel = 1;
    }
    if (remap) board_refresh(e); else mirror_regs(e);
}

static void board_bus_write(Emu *e, int addr, int v) {
    Board *b = &e->board;
    if (addr >= 0xFFE0 && addr <= 0xFFEF) { reg_write(e, addr, v); return; }
    if (!(addr >= 0x8100 && addr < 0xC000)) return;
    int s = addr < 0xA000 ? 0 : 1;
    int src = b->src[s];
    if (!b->we[s] || src == SRC_ROM) return;
    uint8_t *data; uint32_t len; Card *card;
    if (!source(b, src, &data, &len, &card)) return;
    uint32_t ee = eff(b, s, win_offset(b, addr));
    if (ee >= len) return;
    if (card && (card->wp || !(card->ram_from <= ee && ee < card->len))) return;
    data[ee] = (uint8_t)v;
    uint8_t *m = e->mem;
    for (int t = 0; t < 2; t++) {
        if (b->src[t] != src) continue;
        uint32_t o = (ee - eff(b, t, 0)) & WIN_MASK;
        if (o >= 0x2000) continue;
        if (t == 1) m[0xA000 + o] = (uint8_t)v;
        else {
            if (o >= 0x200 || (o >= 0x100 && !b->shadow)) m[0x8000 + o] = (uint8_t)v;
            else if (o < 0x100 && b->shadow) m[0x8100 + o] = (uint8_t)v;
        }
    }
}

static void board_reset_regs(Emu *e) {
    Board *b = &e->board;
    b->src[0] = b->src[1] = 0; b->base[0] = b->base[1] = 0; b->page[0] = 0; b->page[1] = 1;
    b->we[0] = b->we[1] = 0; b->shadow = 0; b->armed = 0; b->chg_side = 0; b->chg_top = 0; b->rtc_addr = 0; b->nkeys = 0; b->text_mode = 0;
    b->mcnt[0] = b->mcnt[1] = 0; b->mlat[0] = b->mlat[1] = 0; b->msel = 0;
    present_bits(b, &b->prev_sp, &b->prev_tp);
    board_refresh(e);
}

/* =========================================================== PSG */
static void psg_write(Psg *p, int off, int v) {
    if (off & 0x10) { p->wave[off & 0xF] = (uint8_t)v; return; }
    int k = off & 0xF;
    uint8_t *c = p->ctrl;
    c[k] = (uint8_t)v;
    if (!p->synth) return;
    if (k == 0) p->p1_period_cur = (p->p1_period_cur & 0x700) | v;
    else if (k == 1) {
        p->p1_period_cur = (p->p1_period_cur & 0xFF) | ((v & 7) << 8);
        if (v & 0x80) { p->p1_step = 0; p->p1_vol = c[2] >> 4; p->p1_env_cnt = c[2] & 7; p->p1_swp_cnt = (c[3] >> 4) & 7; }
    } else if (k == 5) {
        if (v & 0x80) { p->p2_step = 0; p->p2_vol = c[6] >> 4; p->p2_env_cnt = c[6] & 7; }
    } else if (k == 9) {
        if (v & 0x80) p->wav_idx = 0;
    } else if (k == 0xD) {
        if (v & 0x80) { p->lfsr = 0x7FFF; p->noi_vol = c[12] >> 4; p->noi_env_cnt = c[12] & 7; }
    }
}

static void env_step(int pc_reg, int *cnt, int *vol) {
    int pc = pc_reg & 7;
    if (!pc) return;
    if (*cnt <= 1) {
        *cnt = pc;
        if (pc_reg & 8) { if (*vol < 15) (*vol)++; }
        else if (*vol > 0) (*vol)--;
    } else (*cnt)--;
}

static void psg_tick(Psg *p) {
    uint8_t *c = p->ctrl;
    int bit = (p->dsm_acc >> 9) & 1;
    p->ticks++;
    p->ones += bit;
    p->fnv = (p->fnv ^ (uint32_t)bit) * FNV_PRIME;
    int master = c[15];
    int mix_prod = 0;
    if (master & 0x80) {
        int mask = master & 15, s = 0;
        if ((mask & 1) && ((DUTY[(c[1] >> 5) & 3] >> p->p1_step) & 1)) s += p->p1_vol;
        if ((mask & 2) && ((DUTY[(c[5] >> 5) & 3] >> p->p2_step) & 1)) s += p->p2_vol;
        if (mask & 4) {
            int b = p->wave[(p->wav_idx >> 1) & 0xF];
            int raw = (p->wav_idx & 1) ? (b & 0xF) : (b >> 4);
            int wv = c[10] & 3;
            s += wv == 1 ? raw : wv == 2 ? (raw >> 1) : wv == 3 ? (raw >> 2) : 0;
        }
        if ((mask & 8) && (p->lfsr & 1)) s += p->noi_vol;
        mix_prod = s * ((master >> 4) & 7);
    }
    if (p->record || p->live) {
        p->acc += mix_prod;
        p->n++;
        if (p->n == p->decim) {
            if (p->record) {
                if (p->rec_n == p->rec_cap) {
                    size_t nc = p->rec_cap ? p->rec_cap * 2 : 65536;
                    int32_t *nr = (int32_t *)realloc(p->rec, nc * sizeof(int32_t));
                    if (nr) { p->rec = nr; p->rec_cap = nc; }
                }
                if (p->rec_n < p->rec_cap) p->rec[p->rec_n++] = p->acc;
            }
            if (p->live && p->ring) {
                uint32_t nw = (p->ring_w + 1) % p->ring_cap;
                if (nw != p->ring_r) { p->ring[p->ring_w] = p->acc; p->ring_w = nw; }
            }
            p->acc = 0;
            p->n = 0;
        }
    }
    int p1_cur = p->p1_period_cur;
    p->dsm_acc = (p->dsm_acc & 0x1FF) + mix_prod;
    if (p->p1_cnt == 0) { p->p1_cnt = p1_cur == 0 ? 1 : p1_cur; p->p1_step = (p->p1_step + 1) & 7; }
    else p->p1_cnt--;
    int p2_period = ((c[5] & 7) << 8) | c[4];
    if (p->p2_cnt == 0) { p->p2_cnt = p2_period == 0 ? 1 : p2_period; p->p2_step = (p->p2_step + 1) & 7; }
    else p->p2_cnt--;
    int wav_period = ((c[9] & 7) << 8) | c[8];
    if (p->wav_cnt == 0) { p->wav_cnt = wav_period == 0 ? 1 : wav_period; p->wav_idx = (p->wav_idx + 1) & 31; }
    else p->wav_cnt--;
    if (p->noise_div == 0) {
        p->noise_div = (c[11] & 0x7F) + 4;
        int l = p->lfsr;
        int fb = ((l >> 1) ^ l) & 1;
        if (c[11] & 0x80) p->lfsr = (fb << 14) | (((l >> 8) & 0x7F) << 7) | (fb << 6) | ((l >> 1) & 0x3F);
        else p->lfsr = (fb << 14) | (l >> 1);
    } else p->noise_div--;
    if (p->frame_div == 31249) {
        p->frame_div = 0;
        int half = p->frame_half;
        p->frame_half ^= 1;
        int swp_pc = (c[3] >> 4) & 7;
        if (swp_pc) {
            if (p->p1_swp_cnt <= 1) {
                p->p1_swp_cnt = swp_pc;
                int delta = p1_cur >> (c[3] & 7);
                int nxt = (c[3] & 8) ? (p1_cur - delta) : (p1_cur + delta);
                if (nxt >= 0 && nxt < 2048) p->p1_period_cur = nxt;
            } else p->p1_swp_cnt--;
        }
        if (half) {
            env_step(c[2], &p->p1_env_cnt, &p->p1_vol);
            env_step(c[6], &p->p2_env_cnt, &p->p2_vol);
            env_step(c[12], &p->noi_env_cnt, &p->noi_vol);
        }
    } else p->frame_div++;
}

/* =========================================================== MMIO */
static int acc_sat(Emu *e) {
    int sh = e->mul_ctrl >> 3; if (sh > 23) sh = 23;
    int32_t a = e->mul_acc;
    int32_t v = (a & 0x800000) ? a - (1 << 24) : a;
    v >>= sh;                               /* arithmetic shift, as Python's >> on a negative int */
    if (v < -128) v = -128;
    if (v > 127) v = 127;
    return v & 0xFF;
}

static int mmio_read(Emu *e, int addr) {
    int off = addr & 0xFF, top = off >> 5, k;
    if (top == 0) {
        if (off & 0x10) return e->pals[e->pal_bank][off & 0xF] & 0x3F;
        k = off & 0xF;
        switch (k) {
        case 0: return e->ppu_ctrl;
        case 1: return ((e->ppu_ly >= e->vid_h) << 7) | ((e->h_cnt >= e->vid_w) << 6) | (e->lyc_flag << 2) | (e->vblank_flag << 1) | e->spr_overflow;
        case 2: return e->ppu_scx;
        case 3: return e->ppu_scy;
        case 4: return e->ppu_ly;
        case 5: return e->ppu_lyc;
        case 6: return e->tile_hi;
        case 7: return e->map_hi;
        case 8: return e->oam_hi;
        case 9: return e->scx_hi;
        case 10: return e->pal_bank;
        case 11: return e->attr_hi;
        case 12: return (e->lyc_hb << 1) | e->attr_en;
        case 13: return e->ovf_ly;
        }
        return 0;
    }
    if (top == 1) return (off & 0x10) ? e->psg.wave[off & 0xF] : e->psg.ctrl[off & 0xF];
    if ((off >> 6) == 1 && ((off >> 4) & 3) != 3) {
        k = off & 0x3F;
        if (k == 0x00) return e->pad_state;
        if (k == 0x01) return e->pad_state2;
        if (k == 0x02) return e->pad_state3;
        if (k == 0x03) return e->pad_state4;
        if (k == 0x20) return e->link_rx_reg;
        if (k == 0x21) return (e->link_busy << 7) | e->link_cfg;
        return 0;
    }
    if ((off >> 4) == 8) {
        k = off & 0xF;
        switch (k) {
        case 0: return e->sys_id; case 1: return e->sys_rev; case 2: return e->sys_caps; case 3: return e->sys_caps2;
        case 4: return e->res_w; case 5: return e->res_h; case 6: return e->irq_cause;
        }
        return 0;
    }
    if ((off >> 4) == 9) {
        k = off & 0xF;
        switch (k) {
        case 0: return e->tmr_cnt & 0xFF; case 1: return e->tmr_cnt >> 8;
        case 2: return e->tmr_reload & 0xFF; case 3: return e->tmr_reload >> 8;
        case 4: return e->tmr_ctrl; case 5: return e->tmr_expired;
        }
        return 0;
    }
    if ((off >> 4) == 0xA) {
        k = off & 0xF;
        if (k == 0) return e->mul_a;
        if (k == 1) return e->mul_b;
        if (k == 2) return e->mul_ctrl;
        if (k == 3) return e->mul_res & 0xFF;
        if (k == 4) return e->mul_res >> 8;
        if (k >= 5 && k <= 7) return (e->mul_acc >> (8 * (k - 5))) & 0xFF;
        if (k == 8) return acc_sat(e);
        return 0;
    }
    if ((off >> 4) == 7) {
        k = off & 0xF;
        switch (k) {
        case 0: return e->dma_src & 0xFF; case 1: return e->dma_src >> 8;
        case 2: return e->dma_dst & 0xFF; case 3: return e->dma_dst >> 8;
        case 4: return e->dma_len & 0xFF; case 5: return e->dma_len >> 8;
        case 6: return (e->dma_active << 7) | (e->dma_irq_en << 2) | (e->dma_fill << 1) | e->dma_ctrl_en;
        }
        return 0;
    }
    return 0;
}

static void mmio_write(Emu *e, int addr, int v) {
    int off = addr & 0xFF, top = off >> 5, k;
    if (top == 0) {
        if (off & 0x10) { e->pals[e->pal_bank][off & 0xF] = v & 0x3F; return; }
        k = off & 0xF;
        if (k == 0) e->ppu_ctrl = v & 0xFC;
        else if (k == 1) { if (v & 4) e->lyc_flag = 0; if (v & 2) e->vblank_flag = 0; }
        else if (k == 2) e->ppu_scx = v;
        else if (k == 3) e->ppu_scy = v;
        else if (k == 5) e->ppu_lyc = v;
        else if (k == 6) e->tile_hi = v;
        else if (k == 7) e->map_hi = v;
        else if (k == 8) e->oam_hi = v;
        else if (k == 9) e->scx_hi = v & 1;
        else if (k == 10) e->pal_bank = v & 3;
        else if (k == 11) e->attr_hi = v;
        else if (k == 12) { e->attr_en = v & 1; e->lyc_hb = (v >> 1) & 1; }
    } else if (top == 1) {
        psg_write(&e->psg, off, v);
    } else if ((off >> 6) == 1 && ((off >> 4) & 3) != 3) {
        k = off & 0x3F;
        if (k == 0x20) e->link_tx_reg = v;
        else if (k == 0x21) {
            e->link_cfg = v & 0x7F;
            if ((v & 0x80) && !e->link_busy) { e->link_busy = 1; e->link_bit_cnt = 8; e->link_clk_int = 0; e->link_div = 0; }
        }
    } else if ((off >> 4) == 8) {
        if ((off & 0xF) == 6) e->irq_cause &= ~v & 0x3F;
    } else if ((off >> 4) == 9) {
        k = off & 0xF;
        if (k == 2) e->tmr_reload = (e->tmr_reload & 0xFF00) | v;
        else if (k == 3) e->tmr_reload = (e->tmr_reload & 0x00FF) | (v << 8);
        else if (k == 4) {
            if ((v & 0x80) && !(e->tmr_ctrl & 0x80)) { e->tmr_cnt = e->tmr_reload; e->tmr_psc = 0; }
            e->tmr_ctrl = v & 0xE3;
        } else if (k == 5) { if (v & 1) e->tmr_expired = 0; }
    } else if ((off >> 4) == 0xA) {
        k = off & 0xF;
        if (k == 0) e->mul_a = v;
        else if (k == 1) {
            e->mul_b = v;
            int a = e->mul_a, b = v;
            if (e->mul_ctrl & 1) { a = (a & 0x80) ? a - 256 : a; b = (b & 0x80) ? b - 256 : b; }
            int prod = a * b;
            e->mul_res = prod & 0xFFFF;
            if (e->mul_ctrl & 2) e->mul_acc = (e->mul_acc + prod) & 0xFFFFFF;
        } else if (k == 2) {
            if (v & 4) e->mul_acc = 0;
            e->mul_ctrl = v & 0xFB;
        } else if (k >= 5 && k <= 7) {
            int sh = 8 * (k - 5);
            e->mul_acc = ((e->mul_acc & ~(0xFF << sh)) | (v << sh)) & 0xFFFFFF;
        }
    } else if ((off >> 4) == 7) {
        if (e->dma_active) return;
        k = off & 0xF;
        if (k == 0) e->dma_src = (e->dma_src & 0xFF00) | v;
        else if (k == 1) e->dma_src = (e->dma_src & 0x00FF) | (v << 8);
        else if (k == 2) e->dma_dst = (e->dma_dst & 0xFF00) | v;
        else if (k == 3) e->dma_dst = (e->dma_dst & 0x00FF) | (v << 8);
        else if (k == 4) e->dma_len = (e->dma_len & 0xFF00) | v;
        else if (k == 5) e->dma_len = (e->dma_len & 0x00FF) | (v << 8);
        else if (k == 6) {
            e->dma_irq_en = (v >> 2) & 1; e->dma_fill = (v >> 1) & 1; e->dma_ctrl_en = v & 1;
            if ((v & 0x80) && e->dma_len != 0) { e->dma_active = 1; e->dma_rd_phase = 0; }
        }
    }
}

/* =========================================================== CPU */
static inline int pack_flags(Emu *e) { return e->fz | (e->fc << 1) | (e->fn << 2) | (e->fv << 3) | (e->fi << 4); }

static void fetch_trace(Emu *e) {
    e->instr++;
    if (e->trace) {
        fprintf(e->trace, "F %llu %04X ", (unsigned long long)e->cyc, e->pc);
        for (int i = 0; i < 8; i++) fprintf(e->trace, "%02X", e->r[i]);
        fprintf(e->trace, " %02X\n", pack_flags(e));
    }
}

static inline int ptr_get(Emu *e, int pid) {
    uint8_t *r = e->r;
    if (pid == 0) return (r[0] << 8) | r[1];
    if (pid == 1) return (r[2] << 8) | r[3];
    if (pid == 2) return (r[4] << 8) | r[5];
    return 0;
}

static inline void ptr_set(Emu *e, int pid, int v) {
    uint8_t *r = e->r;
    v &= 0xFFFF;
    if (pid == 0) { r[0] = v >> 8; r[1] = v & 0xFF; }
    else if (pid == 1) { r[2] = v >> 8; r[3] = v & 0xFF; }
    else if (pid == 2) { r[4] = v >> 8; r[5] = v & 0xFF; }
}

#define ZN(v) do { e->fz = (v) == 0; e->fn = (v) >> 7; } while (0)

static void cpu_exec(Emu *e, int hi) {
    uint8_t *r = e->r;
    int op = hi >> 3, rd = hi & 7, lo = e->lo_latch, rs = lo >> 5, pid = lo >> 6, o6 = lo & 0x3F;
    int a = r[rd], b = r[rs];
    int nxt = IF_LO, res, p, y, s, d;
    e->rd_latch = rd;
    switch (op) {
    case 0x00: break;
    case 0x01: r[rd] = lo; ZN(lo); break;
    case 0x02: r[rd] = b; ZN(b); break;
    case 0x03: e->bus_addr = lo; nxt = MEM_RD; break;
    case 0x04: e->bus_addr = lo; e->bus_wdata = a; e->bus_we = 1; break;
    case 0x05: e->bus_addr = (ptr_get(e, pid) + o6) & 0xFFFF; nxt = MEM_RD; break;
    case 0x06: e->bus_addr = (ptr_get(e, pid) + o6) & 0xFFFF; e->bus_wdata = a; e->bus_we = 1; break;
    case 0x07: p = ptr_get(e, pid); e->bus_addr = p; ptr_set(e, pid, p + 1); nxt = MEM_RD; break;
    case 0x08: p = ptr_get(e, pid); e->bus_addr = p; e->bus_wdata = a; e->bus_we = 1; ptr_set(e, pid, p + 1); break;
    case 0x09: e->bus_addr = 0x100 | r[7]; e->bus_wdata = a; e->bus_we = 1; r[7] = (uint8_t)(r[7] - 1); break;
    case 0x0A: r[7] = (uint8_t)(r[7] + 1); e->bus_addr = 0x100 | r[7]; nxt = MEM_RD; break;
    case 0x0B: case 0x0C: case 0x0D:
        y = op != 0x0C ? b : lo;
        s = a + y + (op == 0x0D ? e->fc : 0);
        res = s & 0xFF;
        r[rd] = res; ZN(res);
        e->fc = (s >> 8) & 1;
        e->fv = ((~(a ^ y)) & (a ^ res) & 0x80) >> 7;
        break;
    case 0x0E: case 0x0F: case 0x10: case 0x11: case 0x12:
        y = (op == 0x0F || op == 0x12) ? lo : b;
        d = a - y - (op == 0x10 ? (1 - e->fc) : 0);
        res = d & 0xFF;
        if (op <= 0x10) r[rd] = res;
        ZN(res);
        e->fc = d < 0 ? 0 : 1;
        e->fv = ((a ^ y) & (a ^ res) & 0x80) >> 7;
        break;
    case 0x13: res = a & b; r[rd] = res; ZN(res); break;
    case 0x14: res = a & lo; r[rd] = res; ZN(res); break;
    case 0x15: res = a | b; r[rd] = res; ZN(res); break;
    case 0x16: res = a | lo; r[rd] = res; ZN(res); break;
    case 0x17: res = a ^ b; r[rd] = res; ZN(res); break;
    case 0x18: e->fc = a >> 7; res = (a << 1) & 0xFF; r[rd] = res; ZN(res); break;
    case 0x19: e->fc = a & 1; res = a >> 1; r[rd] = res; ZN(res); break;
    case 0x1A: res = ((a << 1) | e->fc) & 0xFF; e->fc = a >> 7; r[rd] = res; ZN(res); break;
    case 0x1B: res = (e->fc << 7) | (a >> 1); e->fc = a & 1; r[rd] = res; ZN(res); break;
    case 0x1C:
        if ((rd == 0 && e->fz) || (rd == 1 && !e->fz) || (rd == 2 && e->fc) || (rd == 3 && !e->fc) ||
            (rd == 4 && e->fn) || (rd == 5 && !e->fn) || (rd == 6 && e->fv) || rd == 7)
            e->pc = (e->pc + (int8_t)lo) & 0xFFFF;
        break;
    case 0x1D: e->pc = ptr_get(e, lo & 3); break;
    case 0x1E:
        e->bus_addr = 0x100 | r[7]; e->bus_wdata = e->pc >> 8; e->bus_we = 1;
        r[7] = (uint8_t)(r[7] - 1);
        e->ret_pc_lo = e->pc & 0xFF;
        e->pc = ptr_get(e, lo & 3);
        nxt = CALL_PUSH_PCL;
        break;
    default: {
        int sub = lo & 7;
        if (sub == 0) e->fi = 0;
        else if (sub == 1) e->fi = 1;
        else if (sub == 2 || sub == 3) {
            r[7] = (uint8_t)(r[7] + 1);
            e->bus_addr = 0x100 | r[7];
            nxt = sub == 2 ? POP_PCH_JUMP : POP_FLAGS;
        } else if (sub == 4) e->halted_wai = 1;
        else if (sub == 5) e->halted = 1;
    }
    }
    e->state = nxt;
}

static void cpu_edge(Emu *e) {
    uint8_t *r = e->r;
    int rdb = e->m_rdata_q;
    e->bus_we = 0;
    switch (e->state) {
    case IF_LO:
        if (e->halted) {
        } else if (e->irq_pending && e->fi) {
            if (e->trace) fprintf(e->trace, "Q %llu %04X %02X %02X\n", (unsigned long long)e->cyc, e->pc, pack_flags(e), r[7]);
            e->irq_pending = 0; e->halted_wai = 0;
            e->bus_addr = 0x100 | r[7]; e->bus_wdata = e->pc >> 8; e->bus_we = 1;
            r[7] = (uint8_t)(r[7] - 1);
            e->state = IRQ_PUSH_PCL;
        } else if (e->halted_wai) {
            if (e->irq_pending) {
                e->irq_pending = 0; e->halted_wai = 0;
                fetch_trace(e);
                e->bus_addr = e->pc; e->pc = (e->pc + 1) & 0xFFFF; e->state = IF_HI;
            }
        } else {
            fetch_trace(e);
            e->bus_addr = e->pc; e->pc = (e->pc + 1) & 0xFFFF; e->state = IF_HI;
        }
        break;
    case IF_HI:
        e->lo_latch = rdb; e->bus_addr = e->pc; e->pc = (e->pc + 1) & 0xFFFF; e->state = EXEC;
        break;
    case EXEC: cpu_exec(e, rdb); break;
    case MEM_RD:
        r[e->rd_latch] = (uint8_t)rdb; e->fz = rdb == 0; e->fn = rdb >> 7; e->state = IF_LO;
        break;
    case CALL_PUSH_PCL:
        e->bus_addr = 0x100 | r[7]; e->bus_wdata = e->ret_pc_lo; e->bus_we = 1; r[7] = (uint8_t)(r[7] - 1); e->state = IF_LO;
        break;
    case POP_FLAGS:
        e->fz = rdb & 1; e->fc = (rdb >> 1) & 1; e->fn = (rdb >> 2) & 1; e->fv = (rdb >> 3) & 1; e->fi = (rdb >> 4) & 1;
        r[7] = (uint8_t)(r[7] + 1); e->bus_addr = 0x100 | r[7]; e->state = POP_PCH_JUMP;
        break;
    case POP_PCH_JUMP:
        e->tmp_lo = rdb; r[7] = (uint8_t)(r[7] + 1); e->bus_addr = 0x100 | r[7]; e->state = POP_PCL;
        break;
    case POP_PCL:
        e->pc = (rdb << 8) | e->tmp_lo; e->state = IF_LO;
        break;
    case IRQ_PUSH_PCL:
        e->bus_addr = 0x100 | r[7]; e->bus_wdata = e->pc & 0xFF; e->bus_we = 1; r[7] = (uint8_t)(r[7] - 1); e->state = IRQ_PUSH_FLG;
        break;
    case IRQ_PUSH_FLG:
        e->bus_addr = 0x100 | r[7]; e->bus_wdata = pack_flags(e); e->bus_we = 1; r[7] = (uint8_t)(r[7] - 1);
        e->fi = 0; e->state = IRQ_VEC_LO;
        break;
    case IRQ_VEC_LO:
        e->bus_addr = e->irq_vec; e->state = IRQ_VEC_HI;
        break;
    case IRQ_VEC_HI:
        e->tmp_lo = rdb; e->bus_addr = e->irq_vec + 1; e->state = POP_PCL;
        break;
    default: e->state = IF_LO;
    }
}

/* =========================================================== DMA, pad/link, timer */
static int dma_edge(Emu *e) {
    int pulse = 0;
    if (e->dma_fill) {
        int last = e->dma_len == 1;
        e->dma_dst = (e->dma_dst + 1) & 0xFFFF;
        e->dma_len = (e->dma_len - 1) & 0xFFFF;
        if (last) { e->dma_active = 0; pulse = e->dma_irq_en != 0; }
    } else if (!e->dma_rd_phase) {
        e->dma_rd_buf = e->m_rdata_q;
        e->dma_rd_phase = 1;
    } else {
        int last = e->dma_len == 1;
        e->dma_src = (e->dma_src + 1) & 0xFFFF;
        e->dma_dst = (e->dma_dst + 1) & 0xFFFF;
        e->dma_rd_phase = 0;
        e->dma_len = (e->dma_len - 1) & 0xFFFF;
        if (last) { e->dma_active = 0; pulse = e->dma_irq_en != 0; }
    }
    return pulse;
}

static int io_edge(Emu *e) {
    int pulse = 0;
    if (e->pad_bit_cnt == 0) {
        e->pad_poll_div = (e->pad_poll_div + 1) & 0xFF;
        if (e->pad_poll_div == 0) { e->pad_bit_cnt = 16; e->pad_shift_hi = 0; e->pad2_shift_hi = 0; }
    } else {
        int n = e->pad_bit_cnt - 1;
        int bit = (((e->pad_in << 8) | e->pad_in2) >> n) & 1;
        int bit2 = (((e->pad_in3 << 8) | e->pad_in4) >> n) & 1;
        if (e->pad_bit_cnt == 1) {
            int w = ((e->pad_shift_hi << 1) | bit) & 0xFFFF;
            int w2 = ((e->pad2_shift_hi << 1) | bit2) & 0xFFFF;
            e->pad_state = w >> 8; e->pad_state2 = w & 0xFF;
            e->pad_state3 = w2 >> 8; e->pad_state4 = w2 & 0xFF;
            e->pad_bit_cnt = 0;
        } else {
            e->pad_shift_hi = ((e->pad_shift_hi << 1) | bit) & 0x7FFF;
            e->pad2_shift_hi = ((e->pad2_shift_hi << 1) | bit2) & 0x7FFF;
            e->pad_bit_cnt--;
        }
    }
    int lv = e->link_clk_in;
    if (e->link_busy && !(e->link_cfg & 0x40)) {
        if (lv && !e->lclk_prev) e->link_rx_reg = ((e->link_rx_reg << 1) | e->link_rx_in) & 0xFF;
        else if (e->lclk_prev && !lv) {
            e->link_tx_reg = (e->link_tx_reg << 1) & 0xFF;
            if (e->link_bit_cnt == 1) { e->link_busy = 0; e->link_bit_cnt = 0; pulse = (e->link_cfg & 0x20) != 0; }
            else e->link_bit_cnt--;
        }
    }
    e->lclk_prev = lv;
    if (e->link_busy && (e->link_cfg & 0x40)) {
        int d = e->link_div;
        e->link_div = (d + 1) & 3;
        if (d == 3) {
            if (!e->link_clk_int) {
                e->link_clk_int = 1;
                e->link_rx_reg = ((e->link_rx_reg << 1) | e->link_rx_in) & 0xFF;
            } else {
                e->link_clk_int = 0;
                e->link_tx_reg = (e->link_tx_reg << 1) & 0xFF;
                if (e->link_bit_cnt == 1) { e->link_busy = 0; e->link_bit_cnt = 0; pulse = (e->link_cfg & 0x20) != 0; }
                else e->link_bit_cnt--;
            }
        }
    }
    return pulse;
}

static int timer_edge(Emu *e) {
    int c = e->tmr_ctrl;
    if (!(c & 0x80)) return 0;
    int p = e->tmr_psc;
    e->tmr_psc = (p + 1) & 0x3FF;
    int m = PSC_MASK[c & 3];
    if ((p & m) != m) return 0;
    int d = (e->tmr_cnt - 1) & 0xFFFF;
    if (d) { e->tmr_cnt = d; return 0; }
    e->tmr_expired = 1;
    if (c & 0x20) e->tmr_cnt = e->tmr_reload;
    else { e->tmr_cnt = 0; e->tmr_ctrl = c & 0x7F; }
    return (c & 0x40) != 0;
}

/* =========================================================== PPU */
static inline int vread(Emu *e, int a) {
    a &= 0xFFFF;
    return (a >> 8) == 0x80 ? 0 : e->mem[a];
}

static void frame_end(Emu *e) {
    e->frames++;
    memcpy(e->frame_fb, e->cur_fb, sizeof e->cur_fb);
    e->has_frame = 1;
    if (e->trace && e->trace_hash_frames)
        fprintf(e->trace, "P %llu %u %08X\n", (unsigned long long)(e->frames - 1), e->vis_count, e->vis_hash);
    e->vis_count = 0;
    e->vis_hash = FNV_INIT;
}

static int ppu_edge(Emu *e) {
    int ctrl = e->ppu_ctrl, disp_en = ctrl & 0x80;
    int aw = e->vid_w, ah = e->vid_h, ht = e->vid_ht;
    int ly = e->ppu_ly, h = e->h_cnt;
    int next_ly = ly == e->v_total - 1 ? 0 : ly + 1;
    int in_vblank = ly >= ah, in_hblank = h >= aw;
    int visible = disp_en && !in_vblank && !in_hblank;
    int pf_start = ht - 16;
    int in_prefetch = disp_en && next_ly < ah && h >= pf_start;
    int in_fetch = visible || in_prefetch;
    int scx_full = (e->scx_hi << 8) | e->ppu_scx;
    int sub = h & 7;
    int pulses = 0;

    if (visible) {
        int pos = (h & 7) + (scx_full & 7);
        int bg_px, bg_bank, bg_pri;
        if (ctrl & 4) {
            if (pos & 8) { bg_px = e->nxt_row[pos & 7]; bg_bank = e->nxt_bank; bg_pri = e->nxt_bgpri; }
            else { bg_px = e->cur_row[pos & 7]; bg_bank = e->cur_bank; bg_pri = e->cur_bgpri; }
        } else bg_px = bg_bank = bg_pri = 0;
        int pix = e->pals[bg_bank][bg_px];
        if (ctrl & 8) {
            int h9 = h & 0x1FF, hit = 0, sp_px = 0, sp_prio = 0, sp_bank = 0;
            for (int k = 7; k >= 0; k--) {
                if (e->spr_valid[k]) {
                    int dx = (h9 - e->spr_x[k]) & 0x1FF;
                    if (dx < 8) {
                        int c = e->spr_pix[k][dx & 7];
                        if (c) { hit = 1; sp_px = c; sp_prio = e->spr_prio[k]; sp_bank = e->spr_bank[k]; }
                    }
                }
            }
            if (hit && (bg_px == 0 || (!sp_prio && !bg_pri))) pix = e->pals[sp_bank][sp_px];
        }
        e->cur_fb[ly * 400 + h] = (uint8_t)pix;
        if (e->trace_hash_frames) e->vis_hash = (e->vis_hash ^ (uint32_t)pix) * FNV_PRIME;
        e->vis_count++;
    }

    if (in_fetch) {
        int ae = e->attr_en;
        int attr = ae ? e->bg_attr : 0;
        int first = ae ? 2 : 1;
        if (sub == 0 || (ae && sub == 1)) {
            int fy = ((in_prefetch ? next_ly : ly) + e->ppu_scy) & 0xFF;
            int col;
            if (in_prefetch) col = h < ht - 8 ? (scx_full >> 3) : (scx_full >> 3) + 1;
            else col = (scx_full >> 3) + ((h >> 3) & 0x3F) + 2;
            col &= 0x3F;
            int cell = ((fy >> 3) << 6) | col;
            if (sub == 0) e->bg_tile_id = vread(e, (e->map_hi << 8) + cell);
            else e->bg_attr = vread(e, (e->attr_hi << 8) + cell);
        } else if (first <= sub && sub <= first + 3) {
            int fy = ((in_prefetch ? next_ly : ly) + e->ppu_scy) & 7;
            if (attr & 0x40) fy = 7 - fy;
            int off = sub - first;
            int tbase = e->tile_hi << 8;
            int a = tbase + (((attr >> 3) & 1) << 13) + (e->bg_tile_id << 5) + (fy << 2) + off;
            int d = vread(e, a);
            uint8_t *fr = e->fetch_row;
            if (attr & 0x20) { fr[7 - 2 * off] = d >> 4; fr[6 - 2 * off] = d & 0xF; }
            else { fr[2 * off] = d >> 4; fr[2 * off + 1] = d & 0xF; }
        } else if (sub == 7) {
            memcpy(e->cur_row, e->nxt_row, 8);
            memcpy(e->nxt_row, e->fetch_row, 8);
            e->cur_bank = e->nxt_bank; e->nxt_bank = attr & 3;
            e->cur_bgpri = e->nxt_bgpri; e->nxt_bgpri = attr >> 7;
        }
    }

    if (h == aw - 1) {
        for (int k = 0; k < 8; k++) e->spr_valid[k] = 0;
        e->spr_count = 0;
        e->oam_idx = 0;
        if (ly == e->v_total - 1) { e->spr_overflow = 0; e->ovf_ly = 0xFF; }
        e->oam_state = (disp_en && (ctrl & 8) && next_ly < ah) ? OAM_SCAN_Y : OAM_IDLE;
    } else if (aw <= h && h < pf_start) {
        int os_ = e->oam_state;
        if (os_ != OAM_IDLE) {
            int oam = e->oam_hi << 8, idx = e->oam_idx, d, slot;
            if (os_ == OAM_SCAN_Y) {
                d = vread(e, oam + idx * 4);
                int spr_h = (ctrl & 0x10) ? 16 : 8;
                int ydiff = (next_ly - d) & 0xFF;
                if (ydiff < spr_h) {
                    if (e->spr_count < 8) { e->cur_spr_y_off = ydiff & 0xF; e->oam_state = OAM_RD_X; }
                    else {
                        if (!e->spr_overflow) e->ovf_ly = next_ly;
                        e->spr_overflow = 1;
                        e->oam_state = OAM_IDLE;
                    }
                } else if (idx == 31) e->oam_state = OAM_IDLE;
                else e->oam_idx = idx + 1;
            } else if (os_ == OAM_RD_X) {
                slot = e->spr_count & 7;
                e->spr_x[slot] = (e->spr_x[slot] & 0x100) | vread(e, oam + idx * 4 + 1);
                e->oam_state = OAM_RD_TILE;
            } else if (os_ == OAM_RD_TILE) {
                e->cur_spr_tile = vread(e, oam + idx * 4 + 2);
                e->oam_state = OAM_RD_ATTR;
            } else if (os_ == OAM_RD_ATTR) {
                d = vread(e, oam + idx * 4 + 3);
                slot = e->spr_count & 7;
                e->spr_prio[slot] = d >> 7;
                e->spr_bank[slot] = d & 3;
                e->cur_spr_t8 = (d >> 2) & 1;
                e->cur_spr_yflip = (d >> 6) & 1;
                e->cur_spr_xflip = (d >> 5) & 1;
                e->spr_x[slot] = (e->spr_x[slot] & 0xFF) | (((d >> 4) & 1) << 8);
                e->oam_byte_idx = 0;
                e->oam_state = OAM_RD_PIX;
            } else {
                int tall = (ctrl & 0x10) != 0, yo = e->cur_spr_y_off, yf = e->cur_spr_yflip, erow, etile;
                if (tall) { erow = yf ? ((15 - yo) & 0xF) : yo; etile = (e->cur_spr_tile & 0xFE) | ((erow >> 3) & 1); }
                else { erow = yf ? ((7 - (yo & 7)) & 7) : (yo & 7); etile = e->cur_spr_tile; }
                int tbase = e->tile_hi << 8, bi = e->oam_byte_idx;
                int a = tbase + (e->cur_spr_t8 << 13) + (etile << 5) + ((erow & 7) << 2) + bi;
                d = vread(e, a);
                slot = e->spr_count & 7;
                uint8_t *pix = e->spr_pix[slot];
                int pl = bi * 2, pr = pl + 1;
                if (!e->cur_spr_xflip) { pix[pl] = d >> 4; pix[pr] = d & 0xF; }
                else { pix[7 - pl] = d >> 4; pix[7 - pr] = d & 0xF; }
                if (bi == 3) {
                    e->spr_valid[slot] = 1;
                    e->spr_count = (e->spr_count + 1) & 0xF;
                    if (idx == 31) e->oam_state = OAM_IDLE;
                    else { e->oam_idx = idx + 1; e->oam_state = OAM_SCAN_Y; }
                } else e->oam_byte_idx = (bi + 1) & 3;
            }
        }
    } else e->oam_state = OAM_IDLE;

    int lhb = e->lyc_hb;
    if (lhb && h == aw - 1 && ly == e->ppu_lyc) { e->lyc_flag = 1; if (ctrl & 0x20) pulses |= 2; }
    if (h == ht - 1) {
        e->h_cnt = 0;
        if (ly == e->v_total - 1) {
            e->ppu_ly = 0;
            if (!lhb && e->ppu_lyc == 0) { e->lyc_flag = 1; if (ctrl & 0x20) pulses |= 2; }
            frame_end(e);
        } else {
            e->ppu_ly = ly + 1;
            if (ly + 1 == ah) { e->vblank_flag = 1; if (ctrl & 0x40) pulses |= 1; }
            if (!lhb && ly + 1 == e->ppu_lyc) { e->lyc_flag = 1; if (ctrl & 0x20) pulses |= 2; }
        }
    } else e->h_cnt = (h + 1) & 0x3FF;
    return pulses;
}

/* =========================================================== one system cycle */
static void wlog_add(Emu *e, int addr, int v) {
    if (e->wlog_n == e->wlog_cap) {
        long long cap = e->wlog_cap ? e->wlog_cap * 2 : 1024;
        int32_t *p = (int32_t *)realloc(e->wlog, (size_t)cap * 3 * sizeof *p);
        if (!p) return;
        e->wlog = p; e->wlog_cap = cap;
    }
    int32_t *w = e->wlog + 3 * e->wlog_n++;
    w[0] = (int32_t)e->frames; w[1] = addr; w[2] = v & 0xFF;
}

static void cycle(Emu *e) {
    int addr, wdata, wr;
    if (e->dma_active && e->dma_act_q) {
        wr = e->dma_fill || e->dma_rd_phase;
        addr = wr ? e->dma_dst : e->dma_src;
        wdata = e->dma_fill ? (e->dma_src & 0xFF) : e->dma_rd_buf;
    } else {
        addr = e->bus_addr; wdata = e->bus_wdata; wr = e->bus_we && !e->cpu_we_seen;
    }
    e->m_rdata_q = (addr >> 8) == 0x80 ? mmio_read(e, addr) : e->mem[addr];
    if (wr) {
        if (e->trace) fprintf(e->trace, "W %llu %04X %02X\n", (unsigned long long)e->cyc, addr, wdata);
        if ((addr >> 8) == 0x80) {
            if (e->wlog_on && addr >= e->wlog_lo && addr <= e->wlog_hi) wlog_add(e, addr, wdata);
            mmio_write(e, addr, wdata);
        }
        else if (addr < 0x8000) e->mem[addr] = (uint8_t)wdata;
        else if (e->board.on) board_bus_write(e, addr, wdata);
    }
    int dma_now = e->dma_active;
    if (e->trace && e->trace_level >= 2)
        fprintf(e->trace, "C %llu %X %04X %04X %d %02X %d%d%d%d %d %d\n", (unsigned long long)e->cyc, e->state, e->pc,
                e->bus_addr, e->bus_we ? 1 : 0, pack_flags(e), e->irq_pending, e->halted_wai, e->halted, dma_now,
                e->ppu_ly, e->h_cnt);
    int seen = e->bus_we && dma_now;
    if (!dma_now) cpu_edge(e);
    int pp = ppu_edge(e);
    int pend = pp != 0;
    int src = pp & 3;
    if (e->dma_act_q && dma_now) { if (dma_edge(e)) { pend = 1; src |= 4; } }
    if (io_edge(e)) { pend = 1; src |= 8; }
    if ((e->tmr_ctrl & 0x80) && timer_edge(e)) { pend = 1; src |= 16; }
    e->irq_cause |= src;
    if (pend) e->irq_pending = 1;
    e->cpu_we_seen = seen;
    e->dma_act_q = dma_now;
    if (e->audio && (e->cyc & 1)) psg_tick(&e->psg);
    e->cyc++;
}

/* =========================================================== API */
API Emu *oq_new(const int *spec, int audio, int record) {
    /* spec: pc_reset sp_reset irq_vec vid_w vid_h vid_ht v_total sys_id sys_rev sys_caps sys_caps2 res_w res_h */
    if (spec[3] != 400 || spec[4] != 200) return NULL;
    Emu *e = (Emu *)calloc(1, sizeof(Emu));
    if (!e) return NULL;
    e->pc_reset = spec[0]; e->sp_reset = spec[1]; e->irq_vec = spec[2]; e->vid_w = spec[3]; e->vid_h = spec[4];
    e->vid_ht = spec[5]; e->v_total = spec[6]; e->sys_id = spec[7]; e->sys_rev = spec[8]; e->sys_caps = spec[9];
    e->sys_caps2 = spec[10]; e->res_w = spec[11]; e->res_h = spec[12];
    e->audio = audio;
    memset(e->mem + 0x8000, 0xFF, 0x4000);
    e->r[7] = (uint8_t)e->sp_reset;
    e->pc = e->pc_reset; e->state = IF_LO; e->bus_addr = e->pc_reset;
    e->tile_hi = 0x60; e->map_hi = 0x70; e->oam_hi = 0x78;
    for (int b = 0; b < 4; b++) memcpy(e->pals[b], DEFAULT_PAL, 16);
    e->ovf_ly = 0xFF;
    e->vis_hash = FNV_INIT;
    Psg *p = &e->psg;
    memset(p->wave, 0x88, 16);
    p->synth = audio; p->record = record; p->decim = 80; p->lfsr = 0x7FFF; p->fnv = FNV_INIT;
    e->pad_in = 0xFF;
    e->link_rx_in = 1;
    return e;
}

static void board_free(Board *b) {
    free(b->rom); free(b->side.data); free(b->top.data); free(b->dram);
    memset(b, 0, sizeof *b);
}

API void oq_free(Emu *e) {
    if (!e) return;
    if (e->trace) fclose(e->trace);
    board_free(&e->board);
    free(e->psg.rec); free(e->psg.ring); free(e->wlog);
    free(e);
}

API uint8_t *oq_mem(Emu *e) { return e->mem; }

API void oq_load(Emu *e, const uint8_t *data, int len, int base) {
    for (int i = 0; i < len; i++) {
        int a = (base + i) & 0xFFFF;
        if (a >= 0x8000) e->mem[a] = data[i];
    }
    e->pc = e->pc_reset;
    e->bus_addr = e->pc_reset;
}

API void oq_set_pads(Emu *e, int p1, int p2, int p3, int p4) {
    e->pad_in = p1 & 0xFF; e->pad_in2 = p2 & 0xFF; e->pad_in3 = p3 & 0xFF; e->pad_in4 = p4 & 0xFF;
}

API void oq_run(Emu *e, long long max_cycles, long long max_instr, long long frames, int stop_on_halt) {
    uint64_t end = e->cyc + (uint64_t)max_cycles;
    uint64_t f_end = frames >= 0 ? e->frames + (uint64_t)frames : 0;
    uint64_t i_end = max_instr >= 0 ? e->instr + (uint64_t)max_instr : 0;
    while (e->cyc < end) {
        cycle(e);
        if (stop_on_halt && e->halted) break;
        if (frames >= 0 && e->frames >= f_end) break;
        if (max_instr >= 0 && e->instr >= i_end) break;
    }
}

/* Two machines on one link cable (decision 82: Drives sends a file): before every cycle each chip sees the other's
   pins as they were after the last edge, then both run one cycle (tools/link2.py wire() and run_emu(), the
   reference).  link_tx idles high; link_clk is the master's, or low when neither drives it (the board pulls it down).
   Runs until machine a has made `frames` more frames, or max_cycles. */
static void link_pins(Emu *e, int *tx, int *clk) {
    *tx = e->link_busy ? ((e->link_tx_reg >> 7) & 1) : 1;
    *clk = (e->link_busy && (e->link_cfg & 0x40)) ? e->link_clk_int : -1;
}

API void oq_run_linked(Emu *a, Emu *b, long long max_cycles, long long frames) {
    uint64_t end = a->cyc + (uint64_t)max_cycles;
    uint64_t f_end = frames >= 0 ? a->frames + (uint64_t)frames : 0;
    while (a->cyc < end) {
        int ta, ca, tb, cb;
        link_pins(a, &ta, &ca);
        link_pins(b, &tb, &cb);
        int clk = ca >= 0 ? ca : (cb >= 0 ? cb : 0);
        a->link_rx_in = tb; b->link_rx_in = ta;
        a->link_clk_in = b->link_clk_in = clk;
        cycle(a);
        cycle(b);
        if (frames >= 0 && a->frames >= f_end) break;
    }
}

API void oq_run_frame(Emu *e) { oq_run(e, 2LL * e->vid_ht * e->v_total * 2, -1, 1, 0); }

/* values: cyc instr frames pc halted state ppu_ly h_cnt pad_state pad_state2 flags r0..r7 has_frame (18 entries) */
API void oq_get(Emu *e, long long *out) {
    out[0] = (long long)e->cyc; out[1] = (long long)e->instr; out[2] = (long long)e->frames; out[3] = e->pc;
    out[4] = e->halted; out[5] = e->state; out[6] = e->ppu_ly; out[7] = e->h_cnt; out[8] = e->pad_state;
    out[9] = e->pad_state2; out[10] = pack_flags(e);
    for (int i = 0; i < 8; i++) out[11 + i] = e->r[i];
    out[19] = e->has_frame;
}

/* for the tests: WAI with nothing pending, PPU_CTRL, the tile table's page, the 4 x 16 colours, the 16 PSG registers */
API void oq_get_regs(Emu *e, int *out) {
    out[0] = e->halted_wai; out[1] = e->ppu_ctrl; out[2] = e->tile_hi;
    for (int i = 0; i < 64; i++) out[3 + i] = e->pals[i >> 4][i & 15];
    for (int i = 0; i < 16; i++) out[67 + i] = e->psg.ctrl[i];
}

/* for the tests: from now on keep every write to lo..hi (inside $8000-$80FF); oq_write_log copies the log to out
   (frame, address, value each) when out is not NULL and gives the number of writes */
API void oq_log_writes(Emu *e, int lo, int hi) { e->wlog_on = 1; e->wlog_lo = lo; e->wlog_hi = hi; e->wlog_n = 0; }
API long long oq_write_log(Emu *e, int32_t *out, long long max) {
    long long n = e->wlog_n;
    if (out && max > 0) memcpy(out, e->wlog, (size_t)((n < max ? n : max) * 3) * sizeof *out);
    return n;
}

/* the last completed frame (the live one if none yet) as raw 6-bit pixels (400 x 200) */
API void oq_frame_raw(Emu *e, uint8_t *out) {
    memcpy(out, e->has_frame ? e->frame_fb : e->cur_fb, 400 * 200);
}

/* the same as RGB888, every pixel repeated scale x scale times, preceded by nothing (caller adds the PPM header) */
API void oq_frame_rgb(Emu *e, uint8_t *out, int scale) {
    static const uint8_t lv[4] = { 0, 85, 170, 255 };
    const uint8_t *fb = e->has_frame ? e->frame_fb : e->cur_fb;
    int w = 400 * scale;
    for (int y = 0; y < 200; y++) {
        uint8_t *row = out + (size_t)y * scale * w * 3;
        for (int x = 0; x < 400; x++) {
            int c = fb[y * 400 + x];
            uint8_t r = lv[(c >> 4) & 3], g = lv[(c >> 2) & 3], b = lv[c & 3];
            for (int s = 0; s < scale; s++) {
                uint8_t *px = row + ((size_t)x * scale + s) * 3;
                px[0] = r; px[1] = g; px[2] = b;
            }
        }
        for (int s = 1; s < scale; s++) memcpy(row + (size_t)s * w * 3, row, (size_t)w * 3);
    }
}

/* ---- board ---- */
static uint8_t *dup(const uint8_t *d, uint32_t n) {
    uint8_t *p = (uint8_t *)malloc(n ? n : 1);
    if (p && n) memcpy(p, d, n);
    return p;
}

/* cards: exists, len, ram_from, wp, present.  Attaching copies every image; read them back with oq_board_buf. */
API void oq_board_attach(Emu *e, const uint8_t *rom, int rom_len,
                         int side_exists, const uint8_t *side, int side_len, int side_ram_from, int side_wp, int side_present,
                         int top_exists, const uint8_t *top, int top_len, int top_ram_from, int top_wp, int top_present,
                         int has_top, int dram_len, const uint8_t *dram, const uint8_t *rtc, int batt_low,
                         const int *regs, int use_regs) {
    Board *b = &e->board;
    board_free(b);
    b->on = 1;
    b->rom = dup(rom, rom_len); b->rom_len = rom_len;
    b->has_top = has_top;
    if (side_exists) {
        b->side.exists = 1; b->side.data = dup(side, side_len); b->side.len = side_len; b->side.ram_from = side_ram_from;
        b->side.wp = side_wp; b->side.present = side_present;
    }
    if (top_exists && has_top) {
        b->top.exists = 1; b->top.data = dup(top, top_len); b->top.len = top_len; b->top.ram_from = top_ram_from;
        b->top.wp = top_wp; b->top.present = top_present;
    }
    b->dram = (uint8_t *)calloc(dram_len ? dram_len : 1, 1); b->dram_len = dram_len;
    if (dram) memcpy(b->dram, dram, dram_len);
    memcpy(b->rtc, rtc, 64);
    b->batt_low = batt_low;
    if (use_regs) {     /* the mapper state of a board that already ran (src, base, page x2, we x2, shadow, armed, chg x2, rtc_addr, prev x2) */
        b->src[0] = regs[0]; b->base[0] = regs[1]; b->page[0] = regs[2]; b->src[1] = regs[3]; b->base[1] = regs[4];
        b->page[1] = regs[5]; b->we[0] = regs[6]; b->we[1] = regs[7]; b->shadow = regs[8]; b->armed = regs[9];
        b->chg_side = regs[10]; b->chg_top = regs[11]; b->rtc_addr = regs[12]; b->prev_sp = regs[13]; b->prev_tp = regs[14];
        board_refresh(e);
    } else {
        board_reset_regs(e);
    }
}

API void oq_board_reset(Emu *e) { if (e->board.on) board_reset_regs(e); }

API void oq_board_rtc_tick(Emu *e) {
    if (!e->board.on) return;
    rtc_tick_regs(e->board.rtc);
    mirror_regs(e);
}

API void oq_board_set_pins(Emu *e, int pins) {
    Board *b = &e->board;
    if (!b->on) return;
    if (b->side.exists) { b->side.present = (pins & 1) != 0; b->side.wp = (pins & 2) != 0; }
    if (b->top.exists) { b->top.present = (pins & 4) != 0; b->top.wp = (pins & 8) != 0; }
    b->batt_low = (pins & 16) != 0;
    int sp, tp; present_bits(b, &sp, &tp);
    if (sp != b->prev_sp) b->chg_side = 1;
    if (tp != b->prev_tp) b->chg_top = 1;
    b->prev_sp = sp; b->prev_tp = tp;
    board_refresh(e);
}

/* which: 0 board ROM, 1 side card, 2 top card, 3 device RAM, 4 clock registers.  Returns the pointer, length in *len. */
API uint8_t *oq_board_buf(Emu *e, int which, int *len) {
    Board *b = &e->board;
    switch (which) {
    case 0: *len = (int)b->rom_len; return b->rom;
    case 1: *len = b->side.exists ? (int)b->side.len : 0; return b->side.data;
    case 2: *len = b->top.exists ? (int)b->top.len : 0; return b->top.data;
    case 3: *len = (int)b->dram_len; return b->dram;
    case 4: *len = 64; return b->rtc;
    }
    *len = 0;
    return NULL;
}

API void oq_board_key_in(Emu *e, int code) {
    Board *b = &e->board;
    if (!b->on) return;
    b->kb = 1;
    if (b->nkeys < 16) b->keys[b->nkeys++] = (uint8_t)code;
    mirror_regs(e);
}

API void oq_board_set_mods(Emu *e, int mods) {
    if (!e->board.on) return;
    e->board.mods = mods & 3;
    mirror_regs(e);
}

API void oq_board_reg_write(Emu *e, int a, int v) { if (e->board.on) reg_write(e, a, v & 0xFF); }

API int oq_board_text_mode(Emu *e) { return e->board.on ? e->board.text_mode : 0; }

API void oq_board_set_keyboard(Emu *e, int on) {
    Board *b = &e->board;
    if (!b->on) return;
    b->kb = on != 0;
    if (!on) b->nkeys = 0;
    mirror_regs(e);
}

static int clamp127(int v) { return v < -127 ? -127 : (v > 127 ? 127 : v); }

API void oq_board_set_mouse(Emu *e, int on) {
    Board *b = &e->board;
    if (!b->on) return;
    b->mouse = on != 0;
    if (!on) { b->mbtn = 0; b->mcnt[0] = b->mcnt[1] = 0; b->mlat[0] = b->mlat[1] = 0; b->msel = 0; }
    mirror_regs(e);
}

API void oq_board_mouse_in(Emu *e, int dx, int dy, int buttons) {
    Board *b = &e->board;
    if (!b->on || !b->mouse) return;
    b->mcnt[0] = clamp127(b->mcnt[0] + dx); b->mcnt[1] = clamp127(b->mcnt[1] + dy);
    b->mbtn = buttons & 7;
    mirror_regs(e);
}

API int oq_board_reg_read(Emu *e, int a) { return e->board.on ? reg_read(&e->board, a) : 0; }

/* ---- trace ---- */
API int oq_trace_open(Emu *e, const char *path, int level, int hash_frames) {
    if (e->trace) fclose(e->trace);
    e->trace = fopen(path, "w");
    if (!e->trace) return 0;
    setvbuf(e->trace, NULL, _IOFBF, 1 << 20);
    fprintf(e->trace, "# OQ85 trace v2\n");
    e->trace_level = level;
    e->trace_hash_frames = hash_frames;
    return 1;
}

static void hex_list(FILE *f, const uint8_t *d, int n) {
    for (int i = 0; i < n; i++) fprintf(f, i ? " %02X" : "%02X", d[i]);
}

API void oq_trace_close(Emu *e, int final_dump) {
    FILE *f = e->trace;
    if (!f) return;
    if (final_dump) {
        fprintf(f, "E CPU cyc=%llu pc=%04X fl=%02X r=", (unsigned long long)e->cyc, e->pc, pack_flags(e));
        for (int i = 0; i < 8; i++) fprintf(f, "%02X", e->r[i]);
        fprintf(f, " st=%X ip=%d wai=%d hlt=%d\n", e->state, e->irq_pending, e->halted_wai, e->halted);
        fprintf(f, "E RAM fnv=%08X\n", fnv_bytes(e->mem, 0x8000));
        fprintf(f, "E PPU ctrl=%02X scx=%02X sx9=%d scy=%02X ly=%d lyc=%02X tile=%02X map=%02X oam=%02X h=%d fl=%d%d%d\n",
                e->ppu_ctrl, e->ppu_scx, e->scx_hi, e->ppu_scy, e->ppu_ly, e->ppu_lyc, e->tile_hi, e->map_hi, e->oam_hi,
                e->h_cnt, e->lyc_flag, e->vblank_flag, e->spr_overflow);
        fprintf(f, "E PAL "); hex_list(f, e->pals[0], 16); fprintf(f, "\n");
        fprintf(f, "E PALB sel=%d attr=%02X c2=%d ovf=%02X | ", e->pal_bank, e->attr_hi, (e->lyc_hb << 1) | e->attr_en, e->ovf_ly);
        for (int b = 1; b < 4; b++) { if (b > 1) fprintf(f, " | "); hex_list(f, e->pals[b], 16); }
        fprintf(f, "\n");
        fprintf(f, "E DMA src=%04X dst=%04X len=%04X ctrl=%02X act=%d\n", e->dma_src, e->dma_dst, e->dma_len,
                (e->dma_irq_en << 2) | (e->dma_fill << 1) | e->dma_ctrl_en, e->dma_active);
        fprintf(f, "E IO pad=%02X ltx=%02X lrx=%02X lcfg=%02X busy=%d\n", e->pad_state, e->link_tx_reg, e->link_rx_reg,
                e->link_cfg, e->link_busy);
        fprintf(f, "E PAD2 s2=%02X s3=%02X s4=%02X\n", e->pad_state2, e->pad_state3, e->pad_state4);
        fprintf(f, "E SYS cause=%02X\n", e->irq_cause);
        fprintf(f, "E TMR cnt=%04X rel=%04X ctrl=%02X psc=%03X exp=%d\n", e->tmr_cnt, e->tmr_reload, e->tmr_ctrl, e->tmr_psc,
                e->tmr_expired);
        fprintf(f, "E MUL a=%02X b=%02X ctrl=%02X res=%04X acc=%06X\n", e->mul_a, e->mul_b, e->mul_ctrl, e->mul_res, e->mul_acc);
        fprintf(f, "E PSG "); hex_list(f, e->psg.ctrl, 16); fprintf(f, " | "); hex_list(f, e->psg.wave, 16); fprintf(f, "\n");
        if (e->audio)
            fprintf(f, "E AUD ticks=%llu ones=%llu fnv=%08X\n", (unsigned long long)e->psg.ticks, (unsigned long long)e->psg.ones, e->psg.fnv);
        if (e->board.on) {
            Board *b = &e->board;
            fprintf(f, "E MAP");
            for (int k = 0; k < 16; k++) fprintf(f, " %02X", reg_read(b, 0xFFE0 + k));
            fprintf(f, "\n");
            uint32_t side = b->side.exists ? fnv_bytes(b->side.data, b->side.len) : 0;
            uint32_t top = b->top.exists ? fnv_bytes(b->top.data, b->top.len) : 0;
            fprintf(f, "E BRD side=%08X top=%08X dram=%08X rtc=%08X\n", side, top, fnv_bytes(b->dram, b->dram_len),
                    fnv_bytes(b->rtc, 64));
        }
    }
    fclose(f);
    e->trace = NULL;
}

/* ---- sound ---- */
/* recorded sums (Psg.samples): copies up to max from index start, returns how many there are in all */
API long long oq_rec_samples(Emu *e, int32_t *out, long long start, long long max) {
    long long n = (long long)e->psg.rec_n;
    if (out) for (long long i = 0; i < max && start + i < n; i++) out[i] = e->psg.rec[start + i];
    return n;
}

API void oq_rec_clear(Emu *e) { e->psg.rec_n = 0; }

API void oq_audio_hash(Emu *e, long long *out) { out[0] = (long long)e->psg.ticks; out[1] = (long long)e->psg.ones; out[2] = e->psg.fnv; }

/* live sound: the sums of every 80 PSG ticks (50,000 a second) go into a ring that oq_audio_pump plays */
API int oq_audio_open(Emu *e) {
    Psg *p = &e->psg;
    if (!e->audio) return 0;
    if (!p->ring) { p->ring_cap = 50000; p->ring = (int32_t *)calloc(p->ring_cap, sizeof(int32_t)); }
    p->ring_r = p->ring_w = 0;
    p->live = 1;
#ifdef _WIN32
    if (e->wo_open) return 1;
    WAVEFORMATEX wf;
    memset(&wf, 0, sizeof wf);
    wf.wFormatTag = WAVE_FORMAT_PCM; wf.nChannels = 1; wf.nSamplesPerSec = 50000; wf.wBitsPerSample = 16;
    wf.nBlockAlign = 2; wf.nAvgBytesPerSec = 100000;
    if (waveOutOpen(&e->wo, WAVE_MAPPER, &wf, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) { p->live = 0; return 0; }
    for (int i = 0; i < 8; i++) {
        e->wbuf[i] = (int16_t *)calloc(2000, sizeof(int16_t));
        memset(&e->hdr[i], 0, sizeof(WAVEHDR));
        e->hdr[i].dwFlags = WHDR_DONE;
    }
    e->wo_open = 1; e->wo_next = 0; e->hp_x = e->hp_y = 0;
    return 1;
#else
    return 0;   /* live output is only built for Windows; the ring still fills (tests) */
#endif
}

/* how many sums are waiting in the ring */
API int oq_audio_pending(Emu *e) {
    Psg *p = &e->psg;
    if (!p->ring) return 0;
    return (int)((p->ring_w + p->ring_cap - p->ring_r) % p->ring_cap);
}

/* Moves waiting sound to the output in blocks of up to 2,000 samples (40 ms).  volume: 0-100.
   Returns how many samples are queued at the output (0 when there is no output). */
API int oq_audio_pump(Emu *e, int volume) {
    Psg *p = &e->psg;
    if (!p->live || !p->ring) return 0;
#ifdef _WIN32
    if (!e->wo_open) return 0;
    for (;;) {
        int avail = oq_audio_pending(e);
        int idle = 1;
        for (int i = 0; i < 8; i++) if (!(e->hdr[i].dwFlags & WHDR_DONE)) idle = 0;
        if (avail < (idle ? 3000 : 1000)) break;            /* 60 ms in hand before (re)starting, then 20 ms blocks */
        WAVEHDR *h = &e->hdr[e->wo_next];
        if (!(h->dwFlags & WHDR_DONE)) break;               /* every buffer is still playing */
        if (h->dwFlags & WHDR_PREPARED) waveOutUnprepareHeader(e->wo, h, sizeof(WAVEHDR));
        int n = avail < 2000 ? avail : 2000;
        int16_t *buf = e->wbuf[e->wo_next];
        double gain = volume * 2.4;                          /* 100 -> a single loud channel about a third of full scale */
        for (int i = 0; i < n; i++) {
            double x = p->ring[p->ring_r] / 80.0;            /* mixer level 0..420 */
            p->ring_r = (p->ring_r + 1) % p->ring_cap;
            double y = x - e->hp_x + 0.995 * e->hp_y;        /* DC blocker: a held level is silent */
            e->hp_x = x; e->hp_y = y;
            double v = y * gain;
            if (v > 32767) v = 32767;
            if (v < -32768) v = -32768;
            buf[i] = (int16_t)v;
        }
        memset(h, 0, sizeof(WAVEHDR));
        h->lpData = (LPSTR)buf; h->dwBufferLength = n * 2;
        waveOutPrepareHeader(e->wo, h, sizeof(WAVEHDR));
        waveOutWrite(e->wo, h, sizeof(WAVEHDR));
        e->wo_next = (e->wo_next + 1) % 8;
    }
    int queued = 0;
    for (int i = 0; i < 8; i++) if (!(e->hdr[i].dwFlags & WHDR_DONE)) queued += (int)e->hdr[i].dwBufferLength / 2;
    return queued;
#else
    p->ring_r = p->ring_w;      /* no output here: drop it */
    return 0;
#endif
}

/* throw away waiting sound (fast forward) */
API void oq_audio_flush(Emu *e) { e->psg.ring_r = e->psg.ring_w; }

API void oq_audio_close(Emu *e) {
    e->psg.live = 0;
#ifdef _WIN32
    if (e->wo_open) {
        waveOutReset(e->wo);
        for (int i = 0; i < 8; i++) {
            if (e->hdr[i].dwFlags & WHDR_PREPARED) waveOutUnprepareHeader(e->wo, &e->hdr[i], sizeof(WAVEHDR));
            free(e->wbuf[i]); e->wbuf[i] = NULL;
        }
        waveOutClose(e->wo);
        e->wo_open = 0;
    }
#endif
}

/* copy the whole RAM ($0000-$7FFF) from another emulator: the reset switch keeps RAM */
API void oq_copy_ram(Emu *dst, const Emu *src) { memcpy(dst->mem, src->mem, 0x8000); }
