#!/usr/bin/env python3
"""OQ 85 board model: the mapper, the clock chip and what sits behind them (Platform Contract v0, W6).

The mapper is a board chip, not part of the SoC.  It splits the cart window into two 8 KB slots
(decision D1) and answers $FFE0-$FFEF in place of the system ROM:

  $FFE0 SRC_A   [1:0] source of slot A: 0 board ROM, 1 side card, 2 top slot, 3 device RAM ([7:2] read 0)
  $FFE1 BASE_A  slot A base bank (16 KB units)
  $FFE2 PAGE_A  slot A page (8 KB units, counted from the base)
  $FFE3 SRC_B   $FFE4 BASE_B   $FFE5 PAGE_B   the same for slot B (D3: a game may write PAGE_B directly)
  $FFE6 CTRL    [0] write enable slot A, [1] write enable slot B, [2] SHADOW ([7:3] read 0)
  $FFE7 UNLOCK  write $5A just before a CTRL write that sets a write-enable bit; reads $5A while armed, else $00
  $FFE8 STATUS  RO [0] side present [1] side write-protect [2] top present [3] top write-protect
                   [4] side changed [5] top changed (4 and 5: write 1 to clear) [6] device RAM battery low
  $FFE9 MAP_ID  RO $01
  $FFEC RTC_ADDR [5:0] clock chip register select     $FFED RTC_DATA  clock chip register
  $FFEA KEY_STATUS  [0] a key is waiting  [1] a keyboard is plugged in  [2] Shift held  [3] Ctrl held (RO)
                    [4] text mode (RW: while set, the keyboard's character keys stop acting as pad buttons; arrows,
                    Enter and Esc still do).  A write sets bit 4 from the value, and 1 in bit 0 takes the waiting key
                    (the next one in the queue shows).   (decision 67, board Rev A rev 16: a USB keyboard's typed text)
  $FFEB KEY_DATA    RO the waiting key (0 when none): ASCII $20-$7E, $08 backspace, $0D enter, $1B escape, $7F delete,
                    $11-$14 up, down, left, right, $09 tab.  The board keeps up to 16 keys; more are dropped.
  $FFEE MOUSE       [0] left [1] right [2] middle button down  [3] MOUSE_DATA shows dy (else dx)  [4] motion waiting
                    [7] a mouse is plugged in (RO).  A write of 1 takes the motion: the counters go to dx and dy and
                    start again from 0, and MOUSE_DATA shows dx; a write of 2 shows dy.  (decision 82, board Rev A rev 17:
                    a USB mouse; the USB host chip adds each report's motion to two counters kept in -127..127)
  $FFEF MOUSE_DATA  RO the motion taken, signed: dx (right is +) or dy (down is +)

Slot A is $8100-$9FFF and shows bytes $0100-$1FFF of its page (SHADOW: $8100-$81FF shows the page tag, bytes
$0000-$00FF).  Slot B is $A000-$BFFF and shows the whole page.  Address on the source =
(BASE x 16 KB + PAGE x 8 KB + offset) mod 4 MB.  A missing card, a missing top slot (Pocket) and any address past
the end of a source read $FF.

Writes reach a source only when the slot's write-enable bit is set, the source is not board ROM, the card is present
and its write-protect slider is off, and the byte is RAM (a game cart's ROM banks ignore writes).

Rules that the contract left open, picked here (decision 36, reopenable):
  * UNLOCK arms on $5A and disarms on any other mapper register write; a CTRL write while not armed can clear
    write-enable bits but not set them; SHADOW is always writable.
  * The reset state is: both slots board ROM, base 0, PAGE_A 0, PAGE_B 1, CTRL 0, not armed, changed bits 0.
  * The changed bits are set by any change of a present line after reset (insert or remove), never by power-on.

The clock chip (MC146818 style, decision 1) is a 64-byte register file: 0 seconds, 2 minutes, 4 hours (24 h, binary),
6 day of week (1-7), 7 date, 8 month, 9 year (0-99); 1, 3, 5 alarm (stored only, there is no interrupt pin);
A and B stored (A bit 7, update in progress, reads 0; B bit 7 SET stops the clock); C reads $00; D reads $80
(valid RAM and time); 14-63 battery RAM.  It ticks once a second from its own crystal; the models take the tick from
outside (rtc_tick()).  The chip reset does not touch it.

Emulator integration: Board.attach(emu) keeps a mirror of what both slots and the register block show in emu.mem,
refreshed on every mapping change, so the emulator's read paths (CPU, DMA, PPU) stay plain array reads.  Writes at
$8100-$BFFF and $FFE0-$FFFF go to Board.bus_write (emu/oq85_emu.py cycle()).
"""

from __future__ import annotations

SRC_ROM, SRC_SIDE, SRC_TOP, SRC_DRAM = 0, 1, 2, 3
KEY_QUEUE = 16
MAP_ID = 0x01
UNLOCK_KEY = 0x5A
WIN_MASK = (1 << 22) - 1          # 4 MB


def fnv32(data) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


class Card:
    """A card in the side slot or the top slot: an image plus where its RAM starts (bytes before ram_from are ROM)."""

    def __init__(self, image: bytes, ram_from: int | None = None, wp: bool = False, present: bool = True):
        self.data = bytearray(image)
        self.ram_from = len(self.data) if ram_from is None else ram_from
        self.wp = wp
        self.present = present

    def writable(self, a: int) -> bool:
        return self.ram_from <= a < len(self.data)


class Rtc:
    """MC146818-style clock chip, binary 24-hour mode (see the module docstring)."""

    def __init__(self, regs: bytes | None = None):
        self.regs = bytearray(64)
        if regs:
            self.regs[:len(regs)] = regs

    def read(self, a: int) -> int:
        a &= 63
        if a == 0x0A: return self.regs[a] & 0x7F
        if a == 0x0C: return 0x00
        if a == 0x0D: return 0x80
        return self.regs[a]

    def write(self, a: int, v: int) -> None:
        self.regs[a & 63] = v & 0xFF

    @staticmethod
    def days_in(month: int, year: int) -> int:
        if month == 2:
            return 29 if (year & 3) == 0 else 28
        return 30 if month in (4, 6, 9, 11) else 31

    def tick(self) -> None:
        r = self.regs
        if r[0x0B] & 0x80:            # SET: the program is setting the time
            return
        r[0] = (r[0] + 1) & 0xFF
        if r[0] < 60: return
        r[0] = 0
        r[2] = (r[2] + 1) & 0xFF
        if r[2] < 60: return
        r[2] = 0
        r[4] = (r[4] + 1) & 0xFF
        if r[4] < 24: return
        r[4] = 0
        r[6] = 1 if r[6] >= 7 else r[6] + 1
        if r[7] < self.days_in(r[8], r[9]):
            r[7] += 1
            return
        r[7] = 1
        if r[8] < 12:
            r[8] += 1
            return
        r[8] = 1
        r[9] = 0 if r[9] >= 99 else r[9] + 1


class Board:
    """Mapper + sources + clock chip.  pins: bit 0 side present, 1 side WP, 2 top present, 3 top WP, 4 battery low."""

    def __init__(self, board_rom: bytes, side: Card | None = None, top: Card | None = None, has_top: bool = True,
                 dram_size: int = 0x8000, rtc: Rtc | None = None, batt_low: bool = False):
        self.rom = bytes(board_rom)
        self.side = side
        self.top = top if has_top else None
        self.has_top = has_top
        self.dram = bytearray(dram_size)
        self.rtc = rtc or Rtc()
        self.batt_low = batt_low
        self.mem = None
        self.reset()

    # ---------------- registers ----------------
    def reset(self) -> None:
        self.src = [0, 0]
        self.base = [0, 0]
        self.page = [0, 1]
        self.we = [0, 0]
        self.shadow = 0
        self.armed = 0
        self.chg_side = 0
        self.chg_top = 0
        self.rtc_addr = 0
        self.keys = []                  # typed keys waiting (KEY_DATA shows the first)
        self.text_mode = 0
        self.mods = getattr(self, "mods", 0)  # [0] Shift [1] Ctrl held
        self.mouse = getattr(self, "mouse", False)   # a mouse is plugged in (stays through the reset switch)
        self.mbtn = getattr(self, "mbtn", 0)         # its buttons held: [0] left [1] right [2] middle
        self.mcnt = [0, 0]              # motion not yet taken (x, y), each kept in -127..127
        self.mlat = [0, 0]              # the motion taken: MOUSE_DATA shows one of these
        self.msel = 0                   # 1: MOUSE_DATA shows dy
        self.kb = getattr(self, "kb", False)
        self._prev_present = self._present_bits()
        self.refresh()

    def _present_bits(self) -> tuple[int, int]:
        return (int(bool(self.side and self.side.present)), int(bool(self.top and self.top.present)))

    def status(self) -> int:
        sp, tp = self._present_bits()
        swp = int(bool(self.side and self.side.wp))
        twp = int(bool(self.top and self.top.wp)) if self.has_top else 0
        return (sp | (swp << 1) | (tp << 2) | (twp << 3) | (self.chg_side << 4) |
                ((self.chg_top if self.has_top else 0) << 5) | (int(self.batt_low) << 6))

    def reg_read(self, a: int) -> int:
        k = a & 0xF
        if k == 0x0: return self.src[0]
        if k == 0x1: return self.base[0]
        if k == 0x2: return self.page[0]
        if k == 0x3: return self.src[1]
        if k == 0x4: return self.base[1]
        if k == 0x5: return self.page[1]
        if k == 0x6: return self.we[0] | (self.we[1] << 1) | (self.shadow << 2)
        if k == 0x7: return UNLOCK_KEY if self.armed else 0x00
        if k == 0x8: return self.status()
        if k == 0x9: return MAP_ID
        if k == 0xA: return int(bool(self.keys)) | (int(self.kb) << 1) | ((self.mods & 3) << 2) | (self.text_mode << 4)
        if k == 0xB: return self.keys[0] if self.keys else 0x00
        if k == 0xC: return self.rtc_addr
        if k == 0xD: return self.rtc.read(self.rtc_addr)
        if k == 0xE:
            return ((self.mbtn & 7) | (self.msel << 3) | (int(self.mcnt != [0, 0]) << 4) | (int(self.mouse) << 7)
                    if self.mouse else 0x00)
        if k == 0xF: return self.mlat[self.msel] & 0xFF if self.mouse else 0x00
        return 0x00

    def reg_write(self, a: int, v: int) -> None:
        k = a & 0xF
        armed, self.armed = self.armed, 0
        remap = False
        if k in (0x0, 0x3):
            self.src[k // 3] = v & 3; remap = True
        elif k in (0x1, 0x4):
            self.base[k // 4] = v; remap = True
        elif k in (0x2, 0x5):
            self.page[k // 5] = v; remap = True
        elif k == 0x6:
            wa, wb = v & 1, (v >> 1) & 1
            if not armed:
                wa &= self.we[0]; wb &= self.we[1]
            self.we = [wa, wb]
            sh = (v >> 2) & 1
            remap = sh != self.shadow
            self.shadow = sh
        elif k == 0x7:
            self.armed = int(v == UNLOCK_KEY)
        elif k == 0x8:
            if v & 0x10: self.chg_side = 0
            if v & 0x20: self.chg_top = 0
        elif k == 0xA:
            self.text_mode = (v >> 4) & 1
            if v & 1 and self.keys:
                self.keys.pop(0)
        elif k == 0xC:
            self.rtc_addr = v & 63
        elif k == 0xD:
            self.rtc.write(self.rtc_addr, v)
        elif k == 0xE:
            if v & 1:
                self.mlat, self.mcnt, self.msel = self.mcnt, [0, 0], 0
            elif v & 2:
                self.msel = 1
        if remap:
            self.refresh()
        else:
            self._mirror_regs()

    # ---------------- board events ----------------
    def set_pins(self, pins: int) -> None:
        """Card detect and write-protect lines (bit 0 side present, 1 side WP, 2 top present, 3 top WP, 4 battery)."""
        if self.side:
            self.side.present = bool(pins & 1); self.side.wp = bool(pins & 2)
        if self.top:
            self.top.present = bool(pins & 4); self.top.wp = bool(pins & 8)
        self.batt_low = bool(pins & 16)
        sp, tp = self._present_bits()
        if sp != self._prev_present[0]: self.chg_side = 1
        if tp != self._prev_present[1]: self.chg_top = 1
        self._prev_present = (sp, tp)
        self.refresh()

    def key_in(self, code: int) -> None:
        """A key typed on the keyboard (the USB host chip hands it to the board): queued, at most 16."""
        self.kb = True
        if len(self.keys) < KEY_QUEUE:
            self.keys.append(code & 0xFF)
        self._mirror_regs()

    def set_mods(self, shift: bool, ctrl: bool) -> None:
        """Shift and Ctrl held on the keyboard (KEY_STATUS bits 2 and 3)."""
        self.mods = int(bool(shift)) | (int(bool(ctrl)) << 1)
        self._mirror_regs()

    def set_keyboard(self, present: bool) -> None:
        self.kb = bool(present)
        if not present:
            self.keys = []
        self._mirror_regs()

    def set_mouse(self, present: bool) -> None:
        """A USB mouse plugged in or pulled out (MOUSE bit 7, decision 82)."""
        self.mouse = bool(present)
        if not present:
            self.mbtn, self.mcnt, self.mlat, self.msel = 0, [0, 0], [0, 0], 0
        self._mirror_regs()

    def mouse_in(self, dx: int, dy: int, buttons: int) -> None:
        """One report from the mouse: its motion is added to the counters (kept in -127..127), its buttons held."""
        if not self.mouse:
            return
        self.mcnt = [max(-127, min(127, self.mcnt[0] + dx)), max(-127, min(127, self.mcnt[1] + dy))]
        self.mbtn = buttons & 7
        self._mirror_regs()

    def rtc_tick(self) -> None:
        self.rtc.tick()
        self._mirror_regs()

    # ---------------- translation ----------------
    def _source(self, s: int):
        """(bytes-like, card or None) for source s, or (None, None) when nothing answers."""
        if s == SRC_ROM: return self.rom, None
        if s == SRC_DRAM: return self.dram, None
        c = self.side if s == SRC_SIDE else self.top
        if c is None or not c.present:
            return None, None
        return c.data, c

    def slot_of(self, addr: int) -> int:
        return 0 if addr < 0xA000 else 1

    def offset(self, addr: int) -> int:
        """Page offset that a window address shows (SHADOW included)."""
        if addr < 0xA000:
            if self.shadow and addr < 0x8200:
                return addr - 0x8100
            return addr - 0x8000
        return addr - 0xA000

    def eff(self, slot: int, off: int) -> int:
        return ((self.base[slot] << 14) + (self.page[slot] << 13) + off) & WIN_MASK

    def read_window(self, addr: int) -> int:
        s = self.slot_of(addr)
        data, _ = self._source(self.src[s])
        e = self.eff(s, self.offset(addr))
        if data is None or e >= len(data):
            return 0xFF
        return data[e]

    def refresh(self) -> None:
        """Rebuild the mirror of both slots and the register block in emu.mem."""
        if self.mem is None:
            return
        m = self.mem
        for s, lo, hi in ((0, 0x8100, 0xA000), (1, 0xA000, 0xC000)):
            data, _ = self._source(self.src[s])
            if data is None:
                m[lo:hi] = b"\xFF" * (hi - lo)
                continue
            if s == 0 and self.shadow:
                spans = ((0x8100, 0x8200, self.eff(0, 0)), (0x8200, 0xA000, self.eff(0, 0x200)))
            else:
                spans = ((lo, hi, self.eff(s, lo - (0x8000 if s == 0 else 0xA000))),)
            for a0, a1, e0 in spans:
                n = a1 - a0
                if e0 + n <= len(data):
                    m[a0:a1] = data[e0:e0 + n]
                else:
                    for i in range(n):
                        e = (e0 + i) & WIN_MASK
                        m[a0 + i] = data[e] if e < len(data) else 0xFF
        self._mirror_regs()

    def _mirror_regs(self) -> None:
        if self.mem is None:
            return
        for a in range(0xFFE0, 0xFFF0):
            self.mem[a] = self.reg_read(a)

    # ---------------- bus ----------------
    def bus_write(self, addr: int, v: int) -> None:
        if 0xFFE0 <= addr <= 0xFFEF:
            self.reg_write(addr, v)
            return
        if not (0x8100 <= addr < 0xC000):
            return                                  # system ROM: writes go nowhere
        s = self.slot_of(addr)
        src = self.src[s]
        if not self.we[s] or src == SRC_ROM:
            return
        data, card = self._source(src)
        if data is None:
            return
        e = self.eff(s, self.offset(addr))
        if e >= len(data):
            return
        if card is not None and (card.wp or not card.writable(e)):
            return
        data[e] = v
        # update every window byte that shows this source byte (the other slot, or the same slot through SHADOW)
        m = self.mem
        if m is None:
            return
        for t in (0, 1):
            if self.src[t] != src:
                continue
            o = (e - self.eff(t, 0)) & WIN_MASK
            if o >= 0x2000:
                continue
            if t == 1:
                m[0xA000 + o] = v
            else:
                if o >= 0x200 or (o >= 0x100 and not self.shadow):
                    m[0x8000 + o] = v
                elif o < 0x100 and self.shadow:
                    m[0x8100 + o] = v

    # ---------------- glue ----------------
    def attach(self, emu) -> None:
        self.mem = emu.mem
        emu.board = self
        self.refresh()

    def dump(self) -> list[str]:
        """Final-state lines for the parity trace (sim/tb_trace.sv writes the same with +board)."""
        regs = " ".join("%02X" % self.reg_read(0xFFE0 + k) for k in range(16))
        side = fnv32(self.side.data) if self.side else 0
        top = fnv32(self.top.data) if self.top else 0
        return ["E MAP %s" % regs,
                "E BRD side=%08X top=%08X dram=%08X rtc=%08X" % (side, top, fnv32(self.dram), fnv32(self.rtc.regs))]
