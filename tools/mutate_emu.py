#!/usr/bin/env python3
"""Mutation check for the parity suite: break emu/oq85_emu.py on purpose, one change at a time, and
confirm tools/parity_suite.py notices.  A mutation that survives means the suite has a blind spot.

  python3 tools/mutate_emu.py [--quick]"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "emu" / "oq85_emu.py").read_text()

MUTATIONS = [
    ("SBC/CMP V flag always 0", "self.fv = ((a ^ y) & (a ^ res) & 0x80) >> 7", "self.fv = 0"),
    ("ADD V flag always 0", "self.fv = (~(a ^ y) & (a ^ res) & 0x80) >> 7", "self.fv = 0"),
    ("SBC ignores carry", "((1 - self.fc) if op == 0x10 else 0)", "(self.fc if op == 0x10 else 0)"),
    ("IRQ pushes wrong flags", "self.bus_wdata = self.pack_flags()\n            self.bus_we = True\n            r[7] = (r[7] - 1) & 0xFF\n            self.fi = 0",
                               "self.bus_wdata = 0\n            self.bus_we = True\n            r[7] = (r[7] - 1) & 0xFF\n            self.fi = 0"),
    ("CALL pushes wrong return low byte", "self.ret_pc_lo = self.pc & 0xFF", "self.ret_pc_lo = (self.pc + 1) & 0xFF"),
    ("WAI wake keeps IRQ pending", "                if self.irq_pending:\n                    self.irq_pending = False\n                    self.halted_wai = False\n                    self._fetch_trace()",
                                   "                if self.irq_pending:\n                    self.halted_wai = False\n                    self._fetch_trace()"),
    ("RETI ignores restored flags", "            self.fi = (rdb >> 4) & 1\n", "            self.fi = self.fi\n"),
    ("sprite priority ignored", "if hit and (not sp_prio or bg_px == 0):", "if hit:"),
    ("sprite order reversed", "for k in range(7, -1, -1):", "for k in range(8):"),
    ("LYC compares ly instead of ly+1", "if ly + 1 == self.ppu_lyc:", "if ly == self.ppu_lyc:"),
    ("sprite overflow never set", "                            self.spr_overflow = 1\n", "                            pass\n"),
    ("prefetch column off by one", "col = (scx_full >> 3) if h < ht - 8 else (scx_full >> 3) + 1", "col = (scx_full >> 3) if h < ht - 8 else (scx_full >> 3) + 2"),
    ("8x16 tile LSB not forced", "etile = (self.cur_spr_tile & 0xFE) | ((erow >> 3) & 1)", "etile = self.cur_spr_tile"),
    ("sprite y flip ignored", "erow = ((7 - (yo & 7)) & 7) if yf else (yo & 7)", "erow = (yo & 7)"),
    ("sprite x flip ignored", "                        pix[7 - pl] = d >> 4; pix[7 - pr] = d & 0xF", "                        pix[pl] = d >> 4; pix[pr] = d & 0xF"),
    ("BG map row stride wrong", "a = base + ((row5 << 6) | col)", "a = base + ((row5 << 5) | col)"),
    ("BG tile byte order swapped", "fr[2 * off] = d >> 4\n                    fr[2 * off + 1] = d & 0xF", "fr[2 * off] = d & 0xF\n                    fr[2 * off + 1] = d >> 4"),
    ("PPU_CTRL reserved bits stored", "self.ppu_ctrl = v & 0xFC", "self.ppu_ctrl = v"),
    ("IRQ cause W1C ignored", "self.irq_cause &= ~v & 0x3F", "pass"),
    ("IRQ cause write clears all", "self.irq_cause &= ~v & 0x3F", "self.irq_cause = 0"),
    ("IRQ cause misses DMA", "src |= 4                                      # bit2 DMA", "src |= 0"),
    ("IRQ cause link on wrong bit", "src |= 8                                          # bit3 link", "src |= 16"),
    ("IRQ cause ignores VBlank", "src = pp & 3 ", "src = pp & 2 "),
    ("SYS_RES_W reads height", 'if k == 4: return SPEC_SYS["res_w"]', 'if k == 4: return SPEC_SYS["res_h"]'),
    ("SYS reserved registers not zero", "if k == 6: return self.irq_cause\n            return 0", "if k == 6: return self.irq_cause\n            return 0xFF"),
    ("SYS_ID write sticks", "if (off & 0xF) == 6:\n                self.irq_cause", "if (off & 0xF) == 0:\n                self.irq_cause"),
    ("DMA fill skips a byte", "            self.dma_dst = (self.dma_dst + 1) & 0xFFFF\n            self.dma_len = (self.dma_len - 1) & 0xFFFF\n            if last:\n                self.dma_active = False\n                pulse = bool(self.dma_irq_en)\n        elif not",
                              "            self.dma_dst = (self.dma_dst + 2) & 0xFFFF\n            self.dma_len = (self.dma_len - 1) & 0xFFFF\n            if last:\n                self.dma_active = False\n                pulse = bool(self.dma_irq_en)\n        elif not"),
    ("DMA does not stall CPU write replay", "seen = self.bus_we and dma_now", "seen = False"),
    ("DMA done IRQ ignores enable", "                pulse = bool(self.dma_irq_en)\n        elif not", "                pulse = True\n        elif not"),
    ("pad scan starts early", "if self.pad_poll_div == 0:", "if self.pad_poll_div == 1:"),
    ("link half period 3", "if d == 3:", "if d == 2:"),
    ("PSG wave RAM reset", "self.psg_wave = [0x88] * 16", "self.psg_wave = [0x00] * 16"),
    ("STAT hblank bit missing", "((self.h_cnt >= VID_W) << 6)", "0"),
    ("VBlank IRQ at wrong line", "if ly + 1 == ah:", "if ly + 2 == ah:"),
    ("W1C clears both", "if v & 4: self.lyc_flag = 0\n                if v & 2: self.vblank_flag = 0", "self.lyc_flag = 0\n                self.vblank_flag = 0"),
    ("pid 3 not reserved", "        return 0                                   # pid 3", "        return (self.r[6] << 8) | self.r[7]  # pid 3"),
    ("palette write not masked", "self.pal[off & 0xF] = v & 0x3F", "self.pal[off & 0xF] = v"),
    ("scroll bit 9 ignored", "scx_full = (self.scx_hi << 8) | self.ppu_scx", "scx_full = self.ppu_scx"),
    ("LDI_P pointer not advanced", "            self.bus_addr = p\n            self._set_ptr(pid, p + 1)\n            nxt = MEM_RD", "            self.bus_addr = p\n            nxt = MEM_RD"),
    ("taken branch off by one", "self.pc = (self.pc + sign8(lo)) & 0xFFFF", "self.pc = (self.pc + sign8(lo) + 1) & 0xFFFF"),
]


def main():
    quick = "--quick" in sys.argv
    survived = []
    for name, old, new in MUTATIONS:
        if SRC.count(old) != 1:
            print(f"SKIP  {name}: pattern found {SRC.count(old)} times"); continue
        d = Path(tempfile.mkdtemp(prefix="oq85mut_"))
        (d / "oq85_emu.py").write_text(SRC.replace(old, new))
        env = dict(os.environ, OQ85_EMU_DIR=str(d))
        r = subprocess.run([sys.executable, "tools/parity_suite.py"] + (["--quick"] if quick else []),
                           cwd=ROOT, env=env, capture_output=True, text=True)
        caught = r.returncode != 0
        fails = [l.split()[1] for l in r.stdout.splitlines() if l.startswith("FAIL")]
        print(f"{'caught  ' if caught else 'SURVIVED'} {name:42s} {', '.join(sorted(set(fails)))[:70]}")
        if not caught:
            survived.append(name)
        shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(MUTATIONS) - len(survived)}/{len(MUTATIONS)} mutations caught")
    sys.exit(1 if survived else 0)


if __name__ == "__main__":
    main()
