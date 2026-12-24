#!/usr/bin/env python3
"""OQ 85 fast emulator: the C core (emu/fast/oq85core.c) behind the same interface as emu/oq85_emu.py's OQ85Emulator,
so the app and the tests can use either.  emu/oq85_emu.py stays the reference model; tests/test_fast.py checks that
this one writes identical traces.

  import oq85_fast
  if oq85_fast.available():
      emu = oq85_fast.FastEmulator(audio=True)

Build the library with tools/build_fast.py (gcc).  It is looked for next to this file (emu/fast/) and, in the packaged
app, next to the program."""
from __future__ import annotations

import ctypes as C
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(_ROOT / "tools"))
import oq85_spec_gen as SPEC  # noqa: E402

LIB_NAME = "oq85core.dll" if os.name == "nt" else "liboq85core.so"
_lib = None
_err = None


def lib_paths() -> list[Path]:
    out = [_HERE / "fast" / LIB_NAME]
    mei = getattr(sys, "_MEIPASS", None)
    if mei:
        out.insert(0, Path(mei) / LIB_NAME)
    return out


def _load():
    global _lib, _err
    if _lib is not None or _err is not None:
        return _lib
    for p in lib_paths():
        if p.exists():
            try:
                lib = C.CDLL(str(p))
                break
            except OSError as exc:
                _err = str(exc)
    else:
        _err = _err or "fast core not built (python3 tools/build_fast.py)"
        return None
    P, I, LL, U8P = C.c_void_p, C.c_int, C.c_longlong, C.POINTER(C.c_uint8)
    sig = {
        "oq_new": (P, [C.POINTER(C.c_int), I, I]),
        "oq_free": (None, [P]),
        "oq_mem": (U8P, [P]),
        "oq_load": (None, [P, C.c_char_p, I, I]),
        "oq_set_pads": (None, [P, I, I, I, I]),
        "oq_run": (None, [P, LL, LL, LL, I]),
        "oq_run_frame": (None, [P]),
        "oq_get": (None, [P, C.POINTER(LL)]),
        "oq_get_regs": (None, [P, C.POINTER(C.c_int)]),
        "oq_log_writes": (None, [P, I, I]),
        "oq_write_log": (LL, [P, C.POINTER(C.c_int32), LL]),
        "oq_frame_raw": (None, [P, C.c_char_p]),
        "oq_frame_rgb": (None, [P, C.c_char_p, I]),
        "oq_board_attach": (None, [P, C.c_char_p, I, I, C.c_char_p, I, I, I, I, I, C.c_char_p, I, I, I, I, I, I,
                                   C.c_char_p, C.c_char_p, I, C.POINTER(C.c_int), I]),
        "oq_board_reset": (None, [P]),
        "oq_board_rtc_tick": (None, [P]),
        "oq_board_set_pins": (None, [P, I]),
        "oq_board_key_in": (None, [P, I]),
        "oq_board_set_keyboard": (None, [P, I]),
        "oq_board_set_mods": (None, [P, I]),
        "oq_board_set_mouse": (None, [P, I]),
        "oq_board_mouse_in": (None, [P, I, I, I]),
        "oq_run_linked": (None, [P, P, LL, LL]),
        "oq_board_reg_write": (None, [P, I, I]),
        "oq_board_text_mode": (I, [P]),
        "oq_board_buf": (U8P, [P, I, C.POINTER(C.c_int)]),
        "oq_board_reg_read": (I, [P, I]),
        "oq_trace_open": (I, [P, C.c_char_p, I, I]),
        "oq_trace_close": (None, [P, I]),
        "oq_rec_samples": (LL, [P, C.POINTER(C.c_int32), LL, LL]),
        "oq_rec_clear": (None, [P]),
        "oq_audio_hash": (None, [P, C.POINTER(LL)]),
        "oq_audio_open": (I, [P]),
        "oq_audio_pending": (I, [P]),
        "oq_audio_pump": (I, [P, I]),
        "oq_audio_close": (None, [P]),
        "oq_audio_flush": (None, [P]),
    }
    for name, (res, args) in sig.items():
        try:
            f = getattr(lib, name)
        except AttributeError:
            _err = f"fast core built from an older source: no {name} (python3 tools/build_fast.py)"
            return None
        f.restype = res
        f.argtypes = args
    _lib = lib
    return lib


def available() -> bool:
    return _load() is not None


def load_error() -> str | None:
    _load()
    return _err


def _spec_array():
    v = SPEC.VIDEO
    s = SPEC.SYS
    vals = [SPEC.PC_RESET, SPEC.SP_RESET, SPEC.IRQ_VECTOR, v["width"], v["height"], v["h_total"], v["v_total"],
            int(s["id"], 16), int(s["rev"], 16), int(s["caps"], 16), int(s["caps2"], 16), s["res_w"], s["res_h"]]
    return (C.c_int * len(vals))(*vals)


def _view(ptr, n: int) -> memoryview:
    if not n or not ptr:
        return memoryview(bytearray(0))
    return memoryview((C.c_uint8 * n).from_address(C.addressof(ptr.contents))).cast("B")


class _Card:
    def __init__(self, data: memoryview, ram_from: int, present: bool, wp: bool):
        self.data, self.ram_from, self.present, self.wp = data, ram_from, present, wp

    def writable(self, a: int) -> bool:
        return self.ram_from <= a < len(self.data)


class _Rtc:
    def __init__(self, regs: memoryview):
        self.regs = regs


class FastBoard:
    """The board inside the C core, looking like emu/oq85_board.Board for the parts the app and tests use."""

    def __init__(self, emu: "FastEmulator", has_top: bool, cards: dict, batt_low: bool):
        self._e = emu
        self.has_top = has_top
        self.batt_low = batt_low
        self._cards = cards                      # {1: (ram_from, present, wp), 2: ...}
        lib, h = emu._lib, emu._h
        n = C.c_int(0)

        def buf(which):
            p = lib.oq_board_buf(h, which, C.byref(n))
            return _view(p, n.value)
        self.rom = buf(0)
        self.side = _Card(buf(1), *cards[1]) if 1 in cards else None
        self.top = _Card(buf(2), *cards[2]) if 2 in cards else None
        self.dram = buf(3)
        self.rtc = _Rtc(buf(4))

    # mapper registers as emu/oq85_board.Board keeps them (for moving a board to a new chip)
    def regs(self) -> list[int]:
        r = [self._e._lib.oq_board_reg_read(self._e._h, 0xFFE0 + k) for k in range(16)]
        return r

    def reset(self) -> None:
        self._e._lib.oq_board_reset(self._e._h)

    def rtc_tick(self) -> None:
        self._e._lib.oq_board_rtc_tick(self._e._h)

    def set_pins(self, pins: int) -> None:
        self._e._lib.oq_board_set_pins(self._e._h, pins)
        if self.side:
            self.side.present, self.side.wp = bool(pins & 1), bool(pins & 2)
        if self.top:
            self.top.present, self.top.wp = bool(pins & 4), bool(pins & 8)
        self.batt_low = bool(pins & 16)

    def reg_read(self, a: int) -> int:
        return self._e._lib.oq_board_reg_read(self._e._h, a)

    def reg_write(self, a: int, v: int) -> None:
        """A CPU write to a mapper register (for tests; the chip's own writes go through the bus)."""
        self._e._lib.oq_board_reg_write(self._e._h, a, v)

    def key_in(self, code: int) -> None:
        """A typed key into the board's queue (KEY_STATUS/KEY_DATA, decision 67)."""
        self._e._lib.oq_board_key_in(self._e._h, code)

    def set_mods(self, shift: bool, ctrl: bool) -> None:
        self._e._lib.oq_board_set_mods(self._e._h, int(bool(shift)) | (int(bool(ctrl)) << 1))

    @property
    def text_mode(self) -> int:
        return self._e._lib.oq_board_text_mode(self._e._h)

    def set_keyboard(self, present: bool) -> None:
        self._e._lib.oq_board_set_keyboard(self._e._h, int(bool(present)))

    def set_mouse(self, present: bool) -> None:
        """A USB mouse plugged in or pulled out (MOUSE $FFEE bit 7, decision 82)."""
        self._e._lib.oq_board_set_mouse(self._e._h, int(bool(present)))

    def mouse_in(self, dx: int, dy: int, buttons: int) -> None:
        """One mouse report: motion added to the board's counters, the buttons held ([0] left [1] right [2] middle)."""
        self._e._lib.oq_board_mouse_in(self._e._h, int(dx), int(dy), int(buttons))


class _Psg:
    decim = 80

    def __init__(self, emu: "FastEmulator"):
        self._e = emu

    @property
    def samples(self) -> list[int]:
        lib, h = self._e._lib, self._e._h
        n = lib.oq_rec_samples(h, None, 0, 0)
        buf = (C.c_int32 * max(1, n))()
        lib.oq_rec_samples(h, buf, 0, n)
        return list(buf[:n])

    def _hash(self):
        out = (C.c_longlong * 3)()
        self._e._lib.oq_audio_hash(self._e._h, out)
        return out[0], out[1], out[2] & 0xFFFFFFFF

    @property
    def ctrl(self) -> list[int]:
        """The 16 sound registers $8020-$802F."""
        return self._e._regs(67, 16)

    @property
    def ticks(self): return self._hash()[0]
    @property
    def ones(self): return self._hash()[1]
    @property
    def fnv(self): return self._hash()[2]


class FastEmulator:
    """The C core with OQ85Emulator's interface (the parts outside code uses)."""

    W, H = 400, 200

    def __init__(self, audio: bool = False, record_audio: bool = False) -> None:
        lib = _load()
        if lib is None:
            raise RuntimeError(f"OQ 85 fast core not available: {_err}")
        self._lib = lib
        self.audio = audio
        self._h = lib.oq_new(_spec_array(), int(audio), int(record_audio))
        if not self._h:
            raise RuntimeError("oq_new failed")
        self.mem = _view(lib.oq_mem(self._h), 0x10000)
        self.board = None
        self.psg = _Psg(self)
        self._pads = [0xFF, 0, 0, 0]
        self._st = (C.c_longlong * 20)()
        self._raw = C.create_string_buffer(400 * 200)
        self._rg = (C.c_int * 83)()

    def __del__(self):
        try:
            if self._h:
                self._lib.oq_audio_close(self._h)
                self._lib.oq_free(self._h)
                self._h = None
        except Exception:
            pass

    # ---- pads
    def _set_pad(self, i: int, v: int) -> None:
        self._pads[i] = v & 0xFF
        self._lib.oq_set_pads(self._h, *self._pads)

    pad_in = property(lambda s: s._pads[0], lambda s, v: s._set_pad(0, v))
    pad_in2 = property(lambda s: s._pads[1], lambda s, v: s._set_pad(1, v))
    pad_in3 = property(lambda s: s._pads[2], lambda s, v: s._set_pad(2, v))
    pad_in4 = property(lambda s: s._pads[3], lambda s, v: s._set_pad(3, v))

    # ---- state
    def _get(self, i: int) -> int:
        self._lib.oq_get(self._h, self._st)
        return self._st[i]

    cyc = property(lambda s: s._get(0))
    instr = property(lambda s: s._get(1))
    frames = property(lambda s: s._get(2))
    pc = property(lambda s: s._get(3))
    halted = property(lambda s: bool(s._get(4)))
    state = property(lambda s: s._get(5))
    ppu_ly = property(lambda s: s._get(6))
    h_cnt = property(lambda s: s._get(7))
    pad_state = property(lambda s: s._get(8))
    pad_state2 = property(lambda s: s._get(9))

    @property
    def r(self) -> list[int]:
        self._lib.oq_get(self._h, self._st)
        return list(self._st[11:19])

    # ---- registers the tests read
    def _regs(self, i: int, n: int) -> list[int]:
        self._lib.oq_get_regs(self._h, self._rg)
        return list(self._rg[i:i + n])

    halted_wai = property(lambda s: bool(s._regs(0, 1)[0]))
    ppu_ctrl = property(lambda s: s._regs(1, 1)[0])
    tile_hi = property(lambda s: s._regs(2, 1)[0])
    psg_ctrl = property(lambda s: s._regs(67, 16))

    @property
    def pals(self) -> list[list[int]]:
        """A copy of the 4 palette banks of 16 colours."""
        v = self._regs(3, 64)
        return [v[b * 16:b * 16 + 16] for b in range(4)]

    def log_writes(self, lo: int, hi: int) -> None:
        """Keep every write to registers lo..hi ($80xx) from now on; read them back with write_log()."""
        self._lib.oq_log_writes(self._h, lo, hi)

    def write_log(self) -> list[tuple[int, int, int]]:
        """[(frame, address, value)] since log_writes()."""
        n = self._lib.oq_write_log(self._h, None, 0)
        buf = (C.c_int32 * max(1, 3 * n))()
        self._lib.oq_write_log(self._h, buf, n)
        return [(buf[k], buf[k + 1], buf[k + 2]) for k in range(0, 3 * n, 3)]

    # ---- loading and running
    def load_rom(self, data: bytes, base_addr: int = SPEC.PC_RESET) -> None:
        data = bytes(data)
        self._lib.oq_load(self._h, data, len(data), base_addr)

    def run(self, max_cycles: int = 1_000_000, max_instr: int | None = None, frames: int | None = None,
            stop_on_halt: bool = True) -> None:
        self._lib.oq_run(self._h, max_cycles, -1 if max_instr is None else max_instr,
                         -1 if frames is None else frames, int(stop_on_halt))

    def run_cycles(self, n: int) -> None:
        self.run(max_cycles=n, stop_on_halt=False)

    def run_frame(self) -> None:
        self._lib.oq_run_frame(self._h)

    def run_linked(self, other: "FastEmulator", frames: int = 1, max_cycles: int | None = None) -> None:
        """This machine and `other` joined by a link cable (decision 82), cycle by cycle, until this one has made
        `frames` more frames (tools/link2.py run_emu() is the reference)."""
        if max_cycles is None:
            max_cycles = (frames + 1) * 4 * 592 * 225     # a frame is 2 x 592 x 225 cycles; twice that to spare
        self._lib.oq_run_linked(self._h, other._h, max_cycles, frames)

    # ---- the board
    def attach_board(self, b) -> FastBoard:
        """Copies an emu/oq85_board.Board (or another FastEmulator's board) into the core, mapper state included."""
        def card(c):
            if c is None:
                return 0, b"", 0, 0, 0, 0
            d = bytes(c.data)
            return 1, d, len(d), c.ram_from, int(bool(c.wp)), int(bool(c.present))
        if isinstance(b, FastBoard):
            rom = bytes(b.rom)
            vals = b.regs()
            # src base page x2, we, shadow, armed, changed bits, rtc_addr; the "previous present" lines are the current ones
            ctrl, st = vals[6], vals[8]
            regs = [vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], ctrl & 1, (ctrl >> 1) & 1, (ctrl >> 2) & 1,
                    int(vals[7] == 0x5A), (st >> 4) & 1, (st >> 5) & 1, vals[12], st & 1, (st >> 2) & 1]
        else:
            rom = bytes(b.rom)
            regs = [b.src[0], b.base[0], b.page[0], b.src[1], b.base[1], b.page[1], b.we[0], b.we[1], b.shadow,
                    b.armed, b.chg_side, b.chg_top, b.rtc_addr, b._prev_present[0], b._prev_present[1]]
        se, sd, sl, sr, sw, sp = card(b.side)
        te, td, tl, tr, tw, tp = card(b.top)
        dram = bytes(b.dram)
        rtc = bytes(b.rtc.regs)
        arr = (C.c_int * 15)(*regs)
        self._lib.oq_board_attach(self._h, rom, len(rom), se, sd, sl, sr, sw, sp, te, td, tl, tr, tw, tp,
                                  int(b.has_top), len(dram), dram, rtc, int(bool(b.batt_low)), arr, 1)
        cards = {}
        if se:
            cards[1] = (sr, bool(sp), bool(sw))
        if te and b.has_top:
            cards[2] = (tr, bool(tp), bool(tw))
        self.board = FastBoard(self, bool(b.has_top), cards, bool(b.batt_low))
        return self.board

    # ---- pictures
    @property
    def frame_fb(self) -> list[int] | None:
        self._lib.oq_frame_raw(self._h, self._raw)
        return list(self._raw.raw)

    def render_frame(self) -> tuple[int, int, list[tuple[int, int, int]]]:
        self._lib.oq_frame_raw(self._h, self._raw)
        lv = (0, 85, 170, 255)
        return 400, 200, [(lv[(c >> 4) & 3], lv[(c >> 2) & 3], lv[c & 3]) for c in self._raw.raw]

    def frame_rgb(self, scale: int = 1) -> bytes:
        buf = C.create_string_buffer(400 * 200 * 3 * scale * scale)
        self._lib.oq_frame_rgb(self._h, buf, scale)
        return buf.raw

    # ---- trace
    def trace_open(self, path, level: int = 1, hash_frames: bool = True) -> None:
        if not self._lib.oq_trace_open(self._h, str(path).encode(), level, int(hash_frames)):
            raise OSError(f"cannot write {path}")

    def trace_close(self, final_dump: bool = True) -> None:
        self._lib.oq_trace_close(self._h, int(final_dump))

    # ---- live sound
    def audio_open(self) -> bool:
        return bool(self._lib.oq_audio_open(self._h))

    def audio_pump(self, volume: int = 100) -> int:
        return self._lib.oq_audio_pump(self._h, volume)

    def audio_pending(self) -> int:
        return self._lib.oq_audio_pending(self._h)

    def audio_flush(self) -> None:
        self._lib.oq_audio_flush(self._h)

    def audio_close(self) -> None:
        self._lib.oq_audio_close(self._h)
