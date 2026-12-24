#!/usr/bin/env python3
"""OQ 85 desktop app: a window around the cycle-exact emulator (emu/oq85_emu.py), for people who just want to
power on a Station 85 or Pocket 85 and put a cart in.

It does not change how the chip is emulated.  It builds the same Board (emu/oq85_board.py) the tests use from
files on disk, loads the system ROM at $C000 the way tests/test_boot.py does, and runs whole frames with
OQ85Emulator.run_frame().  Everything here is around the chip: picking files, the keyboard, drawing, and keeping
the memory card, cart save RAM, device RAM and the clock chip's battery RAM between runs (like batteries would).

  python3 app/oq85_app.py                     the start window
  python3 app/oq85_app.py FILE                start with FILE (.owp cart or OWL image, .img/.bin program, system ROM;
                                              a song, .owa or OWA text, goes on the memory card for Listen)

Packaged for Windows with app/build_windows.py (PyInstaller, one double-clickable OQ85.exe).  The ROMs it ships
with are in app/roms/ when packaged; when run from the repo they are built from source on first use.

Where things are kept: Documents/OQ 85/ (memory card, saves, clock and device RAM, screenshots, recorded sound,
settings.json).
"""
from __future__ import annotations

import datetime
import json
import struct
import sys
import time
import traceback
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
if not FROZEN:
    for _p in (ROOT / "emu", ROOT / "tools", ROOT / "asm"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

import oq85_emu as E      # noqa: E402
import oq85_board as B    # noqa: E402
import owp                # noqa: E402
import owcard             # noqa: E402
from oq85_debug import Where  # noqa: E402
import card_files as CF   # noqa: E402  (songs into the memory card's Files box, decision 58)
import gamepad            # noqa: E402  (game controllers, decision 67)
try:
    import oq85_fast as F  # noqa: E402  (the C core; emu/oq85_emu.py stays the reference and the fallback)
except Exception:          # pragma: no cover
    F = None


def fast_available() -> bool:
    return F is not None and F.available()

APP_VERSION = "1.4"
BANK = 0x4000
PAGE = 0x2000
FRAMES_PER_SECOND = 60          # the clock chip ticks once per 60 emulated frames (one emulated second)
CHIP_FPS = 8_000_000 / 133_200  # the chip's real frame rate (60.06)
CLIP_MAX = 8000                 # the clipboard's most (owl/kit/kit_decl.owsc)
MAX_CARD = 16 * 0x4000          # the biggest memory card (256 KB): the card slot's buffer, so any card can go in
CARD_BANKS = 8                  # a 128 KB memory card (the OWL 85 plan's standard); older 64 KB cards grow to it
DRAM_SIZE = 0x8000

DEVICES = {"station": "Station 85", "pocket": "Pocket 85"}

# The window's keys (same as emu/oq85_emu.py --window, plus F5 reset, F9 where, F12 picture, Esc back to the start window)
CONTROLS = [
    ("D-pad", "Arrow keys or W A S D"),
    ("A", "Z or J"),
    ("B", "X or K"),
    ("Start", "Enter or Space"),
    ("Select", "Shift"),
    ("L / R", "Q / E"),
    ("X / Y", "C / V"),
    ("OWL button", "O"),
    ("Fast forward", "Tab"),
    ("Sound on / off", "M"),
    ("Reset switch", "F5"),
    ("Where is the chip? (debug help)", "F9"),
    ("Save a picture", "F12"),
    ("Stop", "Esc or close the window"),
    ("Copy / cut / paste in Notebook", "Ctrl+C / Ctrl+X / Ctrl+V"),
    ("A / B / Start with the mouse (Station)", "left / right / middle click"),
]

KEYS = {
    "Up": E.PAD_BIT_UP, "w": E.PAD_BIT_UP, "W": E.PAD_BIT_UP,
    "Down": E.PAD_BIT_DOWN, "s": E.PAD_BIT_DOWN, "S": E.PAD_BIT_DOWN,
    "Left": E.PAD_BIT_LEFT, "a": E.PAD_BIT_LEFT, "A": E.PAD_BIT_LEFT,
    "Right": E.PAD_BIT_RIGHT, "d": E.PAD_BIT_RIGHT, "D": E.PAD_BIT_RIGHT,
    "z": E.PAD_BIT_A, "Z": E.PAD_BIT_A, "j": E.PAD_BIT_A, "J": E.PAD_BIT_A,
    "x": E.PAD_BIT_B, "X": E.PAD_BIT_B, "k": E.PAD_BIT_B, "K": E.PAD_BIT_B,
    "Shift_L": E.PAD_BIT_SELECT, "Shift_R": E.PAD_BIT_SELECT,
    "Return": E.PAD_BIT_START, "space": E.PAD_BIT_START,
    "q": E.PAD2_BIT_L << 8, "Q": E.PAD2_BIT_L << 8, "e": E.PAD2_BIT_R << 8, "E": E.PAD2_BIT_R << 8,
    "l": E.PAD2_BIT_L << 8, "L": E.PAD2_BIT_L << 8, "r": E.PAD2_BIT_R << 8, "R": E.PAD2_BIT_R << 8,
    "c": E.PAD2_BIT_X << 8, "C": E.PAD2_BIT_X << 8, "v": E.PAD2_BIT_Y << 8, "V": E.PAD2_BIT_Y << 8,
    "o": E.PAD2_BIT_OWL << 8, "O": E.PAD2_BIT_OWL << 8,
}


# the typing keys that are not characters, as the board's KEY_DATA codes (decision 67)
TYPED = {"BackSpace": 0x08, "Tab": 0x09, "Escape": 0x1B, "Return": 0x0D, "KP_Enter": 0x0D, "Delete": 0x7F,
         "Up": 0x11, "Down": 0x12, "Left": 0x13, "Right": 0x14}


# ------------------------------------------------------------------------------------------------ files and folders
def user_dir() -> Path:
    home = Path.home()
    docs = home / "Documents"
    d = (docs if docs.is_dir() else home) / "OQ 85"
    d.mkdir(parents=True, exist_ok=True)
    return d


def built_in(name: str) -> Path | None:
    """A ROM shipped with the app (app/roms/ or, packaged, roms/ next to the code)."""
    for d in (HERE / "roms", ROOT / "app" / "roms"):
        p = d / name
        if p.is_file():
            return p
    return None


def built_in_roms() -> dict:
    """{'sysrom', 'owl', 'ten85', 'hwdemo'}: paths of shipped ROMs that exist; read app/roms/roms.json for labels."""
    out = {}
    for key, name in (("sysrom", "sysrom.bin"), ("owl", "board_rom.bin"), ("ten85", "ten85_play.img"), ("hwdemo", "hwdemo.img"),
                      ("ten85_cart", "ten85.owp")):
        p = built_in(name)
        if p:
            out[key] = p
    return out


def roms_info() -> dict:
    p = built_in("roms.json")
    try:
        return json.loads(p.read_text()) if p else {}
    except Exception:
        return {}


# ------------------------------------------------------------------------------------------------ what a file is
def is_system_rom(data: bytes) -> bool:
    """A 16 KB image whose Fletcher-16 at $FFF0 fits (tools/build_sysrom.py), so it goes in the chip at $C000."""
    if len(data) != 0x4000:
        return False
    s = owp.fletcher16(data, 0, 0xFFE0 - 0xC000)
    return data[0x3FF0] == (s & 0xFF) and data[0x3FF1] == (s >> 8)


def owp_type(data: bytes) -> int | None:
    """Program type of an .owp (1 game/app, 2 OWL), or None when it has no program header."""
    if len(data) >= 0x100 and data[0:4] == b"OWCD" and data[0x80:0x84] == b"OWP\x00":
        return data[0x84]
    return None


def classify(path: Path) -> str:
    """'sysrom', 'owl', 'cart', 'card', 'program' or 'unknown'."""
    try:
        data = path.read_bytes()
    except OSError:
        return "unknown"
    t = owp_type(data)
    if t == 2:
        return "owl"
    if t is not None:
        return "cart"
    if len(data) >= 0x40 and data[0:4] == b"OWCD" and data[5] == 2:
        return "card"
    if path.suffix.lower() in (".txt", ".owa"):
        return "onto_card"                 # a note or a song for the memory card's Files box (decision 66)
    if is_system_rom(data):
        return "sysrom"
    if 0 < len(data) <= 0x8000:
        return "program"
    return "unknown"


def program_base(data: bytes) -> int:
    """Where a flat program image goes: it ends at $FFFF (Ten 85 .img at $A000, the hardware demo at $9800,
    a 16 KB ROM at $C000)."""
    return 0x10000 - len(data)


# ------------------------------------------------------------------------------------------------ the board
def rtc_now(saved: bytes | None, now: datetime.datetime | None = None) -> bytes:
    """The clock chip: battery RAM ($0E-$3F) as last saved, the time set from this computer's clock."""
    r = bytearray(64)
    if saved and len(saved) == 64:
        r[:] = saved
    else:
        r[0x0E:] = bytes(50)          # never set up: OWL runs first-run setup
    t = now or datetime.datetime.now()
    r[0], r[2], r[4] = t.second, t.minute, t.hour
    r[6] = t.isoweekday() % 7 + 1     # 1 = Sunday ... 7 = Saturday (the test board's 2026-12-06 is a Sunday = 1)
    r[7], r[8], r[9] = t.day, t.month, t.year % 100
    r[0x0A] = 0x26
    r[0x0B] = 0x06                    # binary, 24-hour
    return bytes(r)


def grow_card(img: bytes) -> bytes | None:
    """An older, smaller memory card (OWCD, kind 2) grown to CARD_BANKS banks: the same header (new size, checksum
    redone), box table and contents, the new banks empty.  OWL gives the new banks to the Files box.  None if it is
    already that big or is not a memory card."""
    if len(img) < 64 or img[0:4] != b"OWCD" or img[5] != 2:
        return None
    banks = struct.unpack_from("<H", img, 8)[0]
    if banks >= CARD_BANKS or len(img) > CARD_BANKS * BANK:
        return None
    out = bytearray(img) + bytes(CARD_BANKS * BANK - len(img))
    struct.pack_into("<H", out, 8, CARD_BANKS)
    struct.pack_into("<H", out, 0x3E, owp.fletcher16(out, 0, 0x3E))
    return bytes(out)


def cart_card(data: bytes, save: bytes | None) -> tuple[B.Card, int, int]:
    """A game cart in a slot: (card, ROM bytes, save RAM bytes).  Kind 3 save RAM follows the ROM banks."""
    img = bytearray(data)
    rom_banks = struct.unpack_from("<H", img, 8)[0] if len(img) >= 0x40 else 0
    save_banks = img[0x0A] if len(img) >= 0x40 and img[5] == 3 else 0
    rom_len = rom_banks * BANK if rom_banks else len(img)
    del img[rom_len:]
    img += b"\xFF" * (rom_len - len(img))
    ram_len = save_banks * BANK
    if ram_len:
        ram = bytearray(save[:ram_len]) if save else bytearray()
        ram += bytes(ram_len - len(ram))
        img += ram
    return B.Card(img, ram_from=rom_len), rom_len, ram_len


class Machine:
    """One Station 85 or Pocket 85: the chip (emulator), its board and the files behind the batteries."""

    def __init__(self, device: str, sysrom: bytes | None = None, owl: bytes | None = None, cart: Path | None = None,
                 card: Path | None = None, program: bytes | None = None, base: int | None = None, record: bool = False,
                 now: datetime.datetime | None = None, folder: Path | None = None, backend: str = "auto",
                 sound: bool = False):
        self.device = device
        self.now = now
        self.record = record
        self.fast = backend == "fast" or (backend == "auto" and fast_available())
        self.sound = sound and self.fast          # live sound needs the fast core
        self.board_spec = None
        self.dir = folder or user_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.cart_path = cart
        self.card_path = card
        self.program = program
        self.board = None
        self.cart_ram = (0, 0)
        self.card_len = 0                   # the memory card's own size (the slot's buffer is MAX_CARD)
        self.card_present = True
        if program is not None:                # a flat image straight into the chip: the old test board
            self.rom = program
            self.base = program_base(program) if base is None else base
        else:
            self.rom = sysrom
            self.base = 0xC000
            self.board_spec = self._make_board(owl)
        self.emu = self._power_on()
        self.frames_left_in_second = FRAMES_PER_SECOND
        self.link = None                    # the other machine on the link cable (decision 82), or None
        self.link_lead = False              # True: this machine runs both, cycle by cycle (the C core's run_linked)

    # ---- batteries
    def _clock_file(self) -> Path:
        return self.dir / f"{self.device}_clock.bin"

    def _dram_file(self) -> Path:
        return self.dir / f"{self.device}_device_ram.bin"

    def _save_file(self) -> Path | None:
        if not self.cart_path:
            return None
        return self.dir / "saves" / (self.cart_path.stem + ".sav")

    def _make_board(self, owl: bytes | None) -> B.Board:
        brom = bytearray(owl or b"")
        brom += b"\xFF" * max(0, 16 * BANK - len(brom))             # 256 KB board ROM (decision 48), unused space erased
        side = top = None
        card = None
        if self.card_path:
            if not self.card_path.exists():
                self.card_path.parent.mkdir(parents=True, exist_ok=True)
                self.card_path.write_bytes(owp.memory_card(CARD_BANKS, "MEMORY CARD", int(((self.now or datetime.datetime.now()) - datetime.datetime(2000, 1, 1)).total_seconds()) & 0xFFFFFFFF, boxes=[(1, 1, "PROFILE", 1, 0x02, 1)]))
            img = grow_card(self.card_path.read_bytes())
            if img is not None:
                self.card_path.write_bytes(img)
            data = self.card_path.read_bytes()[:MAX_CARD]
            self.card_len = len(data)
            # a memory card is battery RAM throughout; past its end it reads $FF, like a smaller card
            card = B.Card(data + b"\xFF" * (MAX_CARD - len(data)), ram_from=0)
        cart = None
        if self.cart_path:
            sf = self._save_file()
            save = sf.read_bytes() if sf and sf.exists() else None
            cart, rom_len, ram_len = cart_card(self.cart_path.read_bytes(), save)
            self.cart_ram = (rom_len, ram_len)
        side, top = card, cart          # both machines: the game cart on top, the memory card in the side (decision 67)
        clock = self._clock_file()
        rtc = B.Rtc(rtc_now(clock.read_bytes() if clock.exists() else None, self.now))
        b = B.Board(bytes(brom), side, top, has_top=True, dram_size=DRAM_SIZE, rtc=rtc)
        d = self._dram_file()
        if d.exists():
            data = d.read_bytes()[:DRAM_SIZE]
            b.dram[:len(data)] = data
        return b

    def _power_on(self, keep_ram: bytes | None = None, old=None):
        audio = self.record or self.sound
        if self.fast:
            e = F.FastEmulator(audio=audio, record_audio=self.record)
        else:
            e = E.OQ85Emulator(audio=self.record, record_audio=self.record)
        e.pad_in = e.pad_in2 = 0          # nothing held at power-on (the emulator's default is all buttons held)
        e.load_rom(self.rom, base_addr=self.base)
        if keep_ram is not None:
            e.mem[0:0x8000] = keep_ram
        if self.board_spec is not None:
            if self.fast:
                self.board = e.attach_board(old.board if old is not None else self.board_spec)
                if old is not None:
                    self.board.reset()
            else:
                self.board = self.board_spec
                if old is not None:
                    self.board.reset()
                self.board.attach(e)
        if self.sound:
            self.sound = e.audio_open()
        return e

    def reset(self) -> None:
        """The reset switch: the chip restarts, RAM keeps what it held (so the system ROM sees a warm start)."""
        old = self.emu
        if self.sound:
            old.audio_close()
        self.emu = self._power_on(bytes(old.mem[0:0x8000]), old)

    def stop_sound(self) -> None:
        if self.sound:
            self.emu.audio_close()
            self.sound = False

    def frame(self, pad: int, pad2: int = 0) -> None:
        """One frame with pad 1's buttons (and pad 2's: a second controller, decision 60's two-pad play)."""
        e = self.emu
        e.pad_in = pad & 0xFF
        e.pad_in2 = (pad >> 8) & 0xFF
        e.pad_in3 = pad2 & 0xFF
        e.pad_in4 = (pad2 >> 8) & 0xFF
        if self.link is not None:
            if not self.link_lead:          # both chips on one cable run together: the other window runs this one
                return
            e.run_linked(self.link.emu, frames=1)
            self.link.clock_frame()
        else:
            e.run_frame()
        self.clock_frame()

    def clock_frame(self) -> None:
        """The clock chip ticks once every 60 frames (one emulated second)."""
        if self.board is not None:
            self.frames_left_in_second -= 1
            if self.frames_left_in_second <= 0:
                self.frames_left_in_second = FRAMES_PER_SECOND
                self.board.rtc_tick()

    # ---- the clipboard in device RAM (system ROM 0.8, decision 82): "CLIP", the length (2), the text from $0010
    def clipboard(self) -> str:
        d = bytes(self.board.dram[:0x2000]) if self.board is not None else b""
        if d[:4] != b"CLIP":
            return ""
        n = min(d[4] | (d[5] << 8), CLIP_MAX)
        return d[0x10:0x10 + n].decode("latin-1")

    def set_clipboard(self, text: str) -> int:
        """Windows text onto the OQ 85's clipboard: line ends as one $0A, characters the font has, 8,000 at most."""
        t = text.replace("\r\n", "\n").replace("\r", "\n")
        data = bytes(ord(c) for c in t if c == "\n" or 0x20 <= ord(c) < 0x7F)[:CLIP_MAX]
        d = self.board.dram
        d[0x10:0x10 + len(data)] = data
        d[0:6] = b"CLIP" + bytes([len(data) & 255, len(data) >> 8])
        return len(data)

    # ---- the memory card while the machine runs (the window's Card menu, decision 66)
    def has_card(self) -> bool:
        """True when the memory card is in the side slot (both machines have it, decision 67)."""
        return bool(self.card_path) and self.board is not None

    def card_image(self) -> bytearray:
        return bytearray(self.board.side.data[:self.card_len])

    def set_card_image(self, img: bytes) -> None:
        img = bytes(img)[:MAX_CARD]
        d = self.board.side.data
        d[:len(img)] = img
        d[len(img):MAX_CARD] = b"\xFF" * (MAX_CARD - len(img))
        self.card_len = len(img)

    def save_card(self) -> None:
        if self.has_card():
            self.card_path.write_bytes(bytes(self.card_image()))

    def set_card_present(self, present: bool) -> None:
        """The card in or out of the side slot: the slot's present line, as the chip sees it (STATUS, changed bit)."""
        b = self.board
        top = 4 if b.top is not None and b.top.present else 0
        self.card_present = present
        b.set_pins((1 if present else 0) | top)

    def save_batteries(self) -> list[str]:
        """Write the memory card, cart save RAM, device RAM and clock chip back to disk.  Returns what was saved."""
        done = []
        b = self.board
        if b is None:
            return done
        self._clock_file().write_bytes(bytes(b.rtc.regs))
        self._dram_file().write_bytes(bytes(b.dram))
        done.append("clock settings and device RAM")
        card_slot = b.side
        if self.card_path and card_slot is not None:
            self.card_path.write_bytes(bytes(card_slot.data[:self.card_len or len(card_slot.data)]))
            done.append(f"memory card ({self.card_path.name})")
        rom_len, ram_len = self.cart_ram
        cart = b.top
        if self.cart_path and ram_len and cart is not None:
            sf = self._save_file()
            sf.parent.mkdir(parents=True, exist_ok=True)
            sf.write_bytes(bytes(cart.data[rom_len:rom_len + ram_len]))
            done.append(f"cart save ({sf.name})")
        return done


# ------------------------------------------------------------------------------------------------ drawing
def frame_ppm(w: int, h: int, fb) -> bytes:
    return b"P6\n%d %d\n255\n" % (w, h) + bytes(c for px in fb for c in px)


# ------------------------------------------------------------------------------------------------ the windows
class App:
    def __init__(self, first_file: Path | None = None):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = tk.Tk()
        self.root.title(f"OQ 85 {APP_VERSION}")
        self.root.resizable(False, False)
        self.settings_path = user_dir() / "settings.json"
        try:
            self.settings = json.loads(self.settings_path.read_text())
        except Exception:
            self.settings = {}
        self.roms = built_in_roms()
        self.info = roms_info()
        s = self.settings
        self.device = tk.StringVar(value=s.get("device", "station"))
        self.sysrom = tk.StringVar(value=s.get("sysrom", ""))          # "" = built in
        self.owl = tk.StringVar(value=s.get("owl", ""))                # "" = built in (or none if none shipped)
        self.cart = tk.StringVar(value=s.get("cart", ""))              # "" = no cart
        if "ten85_cart" in self.roms:   # keep the app's own Ten 85 cart file up to date with the one it ships
            mine = user_dir() / "carts" / "Ten 85.owp"
            if mine.exists() and mine.read_bytes() != self.roms["ten85_cart"].read_bytes():
                mine.write_bytes(self.roms["ten85_cart"].read_bytes())
        if not s.get("ten85_cart_given") and not self.cart.get() and "ten85_cart" in self.roms:
            # games are not built into OWL (decision 48): the first time, Ten 85 goes in the cart slot as a real file
            carts = user_dir() / "carts"
            carts.mkdir(parents=True, exist_ok=True)
            dest = carts / "Ten 85.owp"
            if not dest.exists():
                dest.write_bytes(self.roms["ten85_cart"].read_bytes())
            self.cart.set(str(dest))
            s["ten85_cart_given"] = True
        self.card = tk.StringVar(value=s.get("card", str(user_dir() / "memory_card.owc")))
        self.scale = tk.IntVar(value=int(s.get("scale", 2)))
        self.record = tk.BooleanVar(value=bool(s.get("record", False)))
        self.sound = tk.BooleanVar(value=bool(s.get("sound", True)))
        self.game = None
        self._build_start()
        if first_file:
            self.root.after(50, lambda: self.open_file(first_file, start=True))

    # ---- settings
    def save_settings(self) -> None:
        self.settings.update(device=self.device.get(), sysrom=self.sysrom.get(), owl=self.owl.get(),
                             cart=self.cart.get(), card=self.card.get(), scale=self.scale.get(),
                             record=self.record.get(), sound=self.sound.get())
        try:
            self.settings_path.write_text(json.dumps(self.settings, indent=1))
        except OSError:
            pass

    # ---- the start window
    def _build_start(self) -> None:
        tk, ttk = self.tk, self.ttk
        f = ttk.Frame(self.root, padding=12)
        f.grid(sticky="nsew")
        ttk.Label(f, text="OQ 85", font=("Segoe UI", 18, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text="Ostie Works  ·  cycle-exact REV3 emulator").grid(row=1, column=0, columnspan=3, sticky="w")

        dev = ttk.LabelFrame(f, text="Device", padding=8)
        dev.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        for i, (k, label) in enumerate(DEVICES.items()):
            ttk.Radiobutton(dev, text=label, value=k, variable=self.device, command=self._refresh).grid(row=0, column=i, padx=(0, 16))

        on = ttk.LabelFrame(f, text="Power on (OQ System, then OWL from board ROM)", padding=8)
        on.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.lbl = {}
        rows = [("sysrom", "System ROM"), ("owl", "Board ROM (OWL)"), ("cart", "Game cart"), ("card", "Memory card")]
        for r, (key, title) in enumerate(rows):
            ttk.Label(on, text=title + ":").grid(row=r, column=0, sticky="w", pady=2)
            self.lbl[key] = ttk.Label(on, width=46)
            self.lbl[key].grid(row=r, column=1, sticky="w", padx=6)
            ttk.Button(on, text="Choose...", command=lambda k=key: self.choose(k)).grid(row=r, column=2, padx=2)
            ttk.Button(on, text="Clear" if key in ("cart", "card") else "Built-in",
                       command=lambda k=key: self.clear(k)).grid(row=r, column=3, padx=2)
            if key == "card":
                ttk.Button(on, text="New...", command=self.new_card).grid(row=r, column=4, padx=2)
                ttk.Button(on, text="Add a song...", command=self.choose_song).grid(row=r, column=5, padx=2)
        ttk.Button(on, text="Power on", command=self.power_on).grid(row=len(rows), column=0, columnspan=4, pady=(8, 0), sticky="ew")

        prog = ttk.LabelFrame(f, text="Run a program straight on the chip (no OS, the old test board)", padding=8)
        prog.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        col = 0
        if "ten85" in self.roms:
            ttk.Button(prog, text="Ten 85", command=lambda: self.run_program(self.roms["ten85"])).grid(row=0, column=col, padx=2); col += 1
        if "hwdemo" in self.roms:
            ttk.Button(prog, text="Hardware demo", command=lambda: self.run_program(self.roms["hwdemo"])).grid(row=0, column=col, padx=2); col += 1
        ttk.Button(prog, text="Open a program file...", command=self.choose_program).grid(row=0, column=col, padx=2)

        opt = ttk.LabelFrame(f, text="Options", padding=8)
        opt.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(opt, text="Window size:").grid(row=0, column=0, sticky="w")
        for i, n in enumerate((1, 2, 3)):
            ttk.Radiobutton(opt, text=f"{n}x", value=n, variable=self.scale).grid(row=0, column=1 + i)
        ttk.Checkbutton(opt, text="Play sound", variable=self.sound).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Checkbutton(opt, text="Also record the sound to a .wav file when I stop", variable=self.record).grid(
            row=2, column=0, columnspan=4, sticky="w")
        core = "fast core (full speed)" if fast_available() else "reference core only (slow): the fast core didn't load"
        ttk.Label(opt, text=f"Emulator: {core}", foreground="#555").grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))

        keys = ttk.LabelFrame(f, text="Keys", padding=8)
        keys.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        half = (len(CONTROLS) + 1) // 2
        for i, (what, key) in enumerate(CONTROLS):
            c = 0 if i < half else 2
            ttk.Label(keys, text=what, font=("Segoe UI", 9, "bold")).grid(row=i % half, column=c, sticky="w", padx=(0, 6))
            ttk.Label(keys, text=key).grid(row=i % half, column=c + 1, sticky="w", padx=(0, 18))

        ttk.Label(f, text=f"Your memory card, saves, pictures and sound go in {user_dir()}", foreground="#555").grid(
            row=7, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.msg = ttk.Label(f, text="", foreground="#a00", wraplength=520)
        self.msg.grid(row=8, column=0, columnspan=3, sticky="w")
        self._refresh()

    def _show(self, key: str) -> str:
        v = self.__dict__[key].get()
        if key in ("sysrom", "owl") and not v:
            if key in self.roms:
                return "built in: " + self.info.get(key, self.roms[key].name)
            return "none (OQ System will stop at E4 and offer the cart)" if key == "owl" else "missing"
        if not v:
            return "none" if key == "cart" else "no card"
        return Path(v).name

    def _refresh(self) -> None:
        for k in self.lbl:
            self.lbl[k].configure(text=self._show(k))
        self.msg.configure(text="")

    def choose(self, key: str) -> None:
        from tkinter import filedialog
        types = {
            "sysrom": [("System ROM", "*.bin *.rom"), ("All files", "*.*")],
            "owl": [("OWL board ROM", "*.owp *.bin"), ("All files", "*.*")],
            "cart": [("Game cart", "*.owp"), ("All files", "*.*")],
            "card": [("Memory card", "*.owc *.img"), ("All files", "*.*")],
        }[key]
        if key == "card":
            p = filedialog.asksaveasfilename(title="Memory card file (a new one is made if it doesn't exist)",
                                             filetypes=types, defaultextension=".owc", confirmoverwrite=False,
                                             initialdir=str(user_dir()))
        else:
            p = filedialog.askopenfilename(title=f"Choose the {key}", filetypes=types)
        if p:
            self.__dict__[key].set(p)
            self._refresh()
            self.save_settings()

    def clear(self, key: str) -> None:
        self.__dict__[key].set("")
        self._refresh()
        self.save_settings()

    def choose_program(self) -> None:
        from tkinter import filedialog
        p = filedialog.askopenfilename(title="Program image (.img or .bin, ends at $FFFF)",
                                       filetypes=[("Program image", "*.img *.bin"), ("All files", "*.*")])
        if p:
            self.open_file(Path(p), start=True)

    def choose_song(self) -> None:
        from tkinter import filedialog
        p = filedialog.askopenfilename(title="A song for Listen (.owa, or OWA song text)",
                                       filetypes=[("Song", "*.owa *.txt"), ("All files", "*.*")])
        if p:
            self.add_song(Path(p))

    def add_song(self, path: Path) -> bool:
        """Puts a song on the memory card in the Card row, where Listen finds it.  True if it went on."""
        ok = False
        try:
            card_path = Path(self.card.get()) if self.card.get() else None
            if card_path is None or not card_path.is_file():
                raise CF.CardError("there is no memory card yet: power on with one and make a profile first")
            data = CF.song_bytes(path)
            img = card_path.read_bytes()
            img = grow_card(img) or img
            card_path.write_bytes(CF.add_song(img, data))
            text, color, ok = (f"{CF.song_name(data)} is on your memory card ({card_path.name}). "
                               "Power on and open Listen to play it."), "#060", True
        except (CF.CardError, OSError) as exc:
            text, color = f"Could not add {Path(path).name}: {exc}", "#a00"
        self.msg.configure(text=text, foreground=color)
        return ok

    def open_file(self, path: Path, start: bool = False) -> None:
        """A file dropped on the .exe or picked: put it where it belongs."""
        running = self.game is not None and self.game.m.has_card()
        if CF.is_song_file(path) and not running:   # the card file; a running machine's card goes by put_on_card
            self.add_song(path)
            return
        kind = classify(path)
        if kind == "program":
            if start:
                self.run_program(path)
            return
        if kind == "unknown":
            self.msg.configure(text=f"{path.name}: not an OQ 85 file I know (.owp, .owc, .img, .bin, .txt, .owa).",
                               foreground="#a00")
            return
        if kind == "onto_card":
            self.put_on_card([path])
            return
        {"sysrom": self.sysrom, "owl": self.owl, "cart": self.cart, "card": self.card}[kind].set(str(path))
        self._refresh()
        self.save_settings()
        if start and kind in ("cart", "owl", "sysrom"):
            self.power_on()

    # ---- memory cards (decision 66): new blank cards, files from the PC onto the card, notes back out
    def ask_card_size(self, parent) -> int | None:
        """A small window: 64, 128 or 256 KB.  The size picked, or None."""
        tk, ttk = self.tk, self.ttk
        d = tk.Toplevel(parent)
        d.title("New memory card")
        d.resizable(False, False)
        d.transient(parent)
        got = {"kb": None}
        ttk.Label(d, text="How big should the new memory card be?", padding=10).grid(row=0, column=0, columnspan=3)
        for i, (kb, note) in enumerate(((64, "small"), (128, "standard"), (256, "big"))):
            ttk.Button(d, text=f"{kb} KB ({note})", command=lambda k=kb: (got.update(kb=k), d.destroy())).grid(
                row=1, column=i, padx=6, pady=(0, 10))
        d.grab_set()
        d.wait_window()
        return got["kb"]

    def new_card_file(self, parent) -> Path | None:
        from tkinter import filedialog
        kb = self.ask_card_size(parent)
        if kb is None:
            return None
        p = filedialog.asksaveasfilename(parent=parent, title="Save the new memory card as", defaultextension=".owc",
                                         filetypes=[("Memory card", "*.owc")], initialdir=str(user_dir()),
                                         initialfile=f"memory_card_{kb}kb.owc")
        if not p:
            return None
        Path(p).write_bytes(owcard.new_card(kb))
        return Path(p)

    def new_card(self) -> None:
        p = self.new_card_file(self.root)
        if p:
            self.card.set(str(p))
            self._refresh()
            self.save_settings()
            self.msg.configure(text=f"Made a blank memory card: {p.name}. OWL sets it up the first time it goes in.",
                               foreground="#060")

    def put_on_card(self, paths: list[Path]) -> None:
        """Notes (.txt) and songs (.owa) into the memory card's Files box: the running machine's card (taken out,
        written, put back), else the card file."""
        if self.game is not None and self.game.m.has_card():
            self.game.put_files(paths)
            return
        v = self.card.get()
        if not v or not Path(v).exists():
            self.msg.configure(text="Choose a memory card first.", foreground="#a00")
            return
        img = bytearray(Path(v).read_bytes())
        done = []
        try:
            for p in paths:
                done.append(f"{p.name} as a {owcard.put_path(img, p)[1]}")
        except owcard.CardError as exc:
            self.msg.configure(text=f"{exc}", foreground="#a00")
            return
        Path(v).write_bytes(img)
        self.msg.configure(text="Put on the card: " + ", ".join(done) + ".", foreground="#060")

    # ---- starting
    def _read(self, key: str) -> bytes | None:
        v = self.__dict__[key].get()
        p = Path(v) if v else self.roms.get(key)
        return p.read_bytes() if p else None

    def power_on(self) -> None:
        self.save_settings()
        try:
            sysrom = self._read("sysrom")
            if sysrom is None:
                raise RuntimeError("No system ROM: choose one (sysrom.bin).")
            if len(sysrom) != 0x4000:
                raise RuntimeError("The system ROM must be 16 KB (it fills $C000-$FFFF).")
            owl = self._read("owl")
            cart = Path(self.cart.get()) if self.cart.get() else None
            card = Path(self.card.get()) if self.card.get() else None
            m = Machine(self.device.get(), sysrom=sysrom, owl=owl, cart=cart, card=card, record=self.record.get(),
                        sound=self.sound.get())
            m.map_path = self.map_path()
        except Exception as exc:
            self.msg.configure(text=f"Could not power on: {exc}", foreground="#a00")
            return
        title = DEVICES[self.device.get()] + (f"  ·  {cart.name}" if cart else "")
        self.start_game(m, title)

    def map_path(self) -> Path | None:
        """The symbol map for the board ROM in use: owl.map.json next to a chosen board ROM, else the shipped one."""
        v = self.owl.get()
        if v:
            p = Path(v).with_name("owl.map.json")
            return p if p.is_file() else None
        return built_in("owl.map.json")

    def run_program(self, path: Path) -> None:
        self.save_settings()
        try:
            data = Path(path).read_bytes()
            if not 0 < len(data) <= 0x8000:
                raise RuntimeError("a program image is at most 32 KB (it is loaded so it ends at $FFFF)")
            m = Machine("station", program=data, record=self.record.get(), sound=self.sound.get())
        except Exception as exc:
            self.msg.configure(text=f"Could not start {Path(path).name}: {exc}", foreground="#a00")
            return
        self.start_game(m, f"{Path(path).name}  (at ${program_base(data):04X})")

    def start_game(self, m: Machine, title: str) -> None:
        if self.game is not None:
            self.game.stop()
        # The launcher stays open beside the game window (Mason 2026-12-11):
        # its buttons and card tools work while the machine runs.
        self.game = Game(self, m, title, self.scale.get())

    def game_closed(self, note: str) -> None:
        self.game = None
        self.msg.configure(text=note, foreground="#060")

    def run(self) -> None:
        self.root.mainloop()


class Game:
    """The running machine's window."""

    def __init__(self, app: App, m: Machine, title: str, scale: int, second: bool = False):
        tk = app.tk
        self.second = second               # the second machine on the link cable (decision 82): its own window
        self.app, self.m, self.scale = app, m, max(1, scale)
        self.win = tk.Toplevel(app.root)
        self.win.title(f"OQ 85 - {title}")
        self.win.resizable(False, False)
        w, h = E.VID_W, E.VID_H
        self.canvas = tk.Canvas(self.win, width=w * self.scale, height=h * self.scale, highlightthickness=0, bg="black")
        self.canvas.pack(expand=True)
        self.win_scale = self.scale
        self.full = False
        self.pads = gamepad.Pads()
        self.shift = self.ctrl = False
        self.lines = []
        if getattr(m, "board", None) is not None and hasattr(m.board, "set_keyboard"):
            m.board.set_keyboard(True)           # the computer's keyboard is plugged in (KEY_STATUS bit 1)
        self.mouse_on = False                    # the computer's mouse as the board's USB mouse (decision 82)
        self.m_last = None                       # the PC pointer's last place on the screen, in OQ pixels
        self.m_btn = 0
        self.m_sync = True                       # the next motion puts OWL's pointer under the PC's
        self.other = None                        # the other machine's window on the link cable
        self.status = tk.StringVar(value="starting...")
        self.lines.append(tk.Label(self.win, textvariable=self.status, anchor="w", padx=6, font=("Consolas", 9)))
        self.note = tk.StringVar(value="")
        self.lines.append(tk.Label(self.win, textvariable=self.note, anchor="w", padx=6, fg="#060"))
        self._card_menu(tk)
        self.lines.append(tk.Label(self.win, anchor="w", padx=6, fg="#555",
                 text="Arrows/WASD  Z=A  X=B  Enter=Start  Shift=Select  Q/E=L/R  C/V=X/Y  O=OWL  Tab=fast  M=mute  "
                      "F5=reset  F9=where  F11=full screen  F12=picture  Esc=stop  (a game controller and the mouse work too)"))
        for lb in self.lines:
            lb.pack(fill="x")
        self.photo = None
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        self.pad = E.PadLatch(2)
        self.fast = False
        self.muted = False
        self.fps = 0.0
        self.count = 0
        self.fps_t = time.perf_counter()
        self.t0, self.done = time.perf_counter(), 0
        self.running = True
        self.where = Where(getattr(m, "map_path", None), m.board.rom if getattr(m, "board", None) is not None else None)
        self.stopped_note = None                  # set when the error screen comes up or the chip stops
        self.win.bind("<KeyPress>", self.on_press)
        self.win.bind("<KeyRelease>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Enter>", lambda ev: setattr(self, "m_sync", True))
        for n, bit in ((1, 1), (2, 4), (3, 2)):             # Tk: 1 left, 2 middle, 3 right
            self.canvas.bind(f"<ButtonPress-{n}>", lambda ev, b=bit: self.on_button(b, True))
            self.canvas.bind(f"<ButtonRelease-{n}>", lambda ev, b=bit: self.on_button(b, False))
        if getattr(m, "board", None) is not None and hasattr(m.board, "set_mouse") and m.device == "station":
            self.set_mouse(True)                 # Station 85's board has the USB ports (Board Rev A)
        self.win.protocol("WM_DELETE_WINDOW", self.stop)
        self.win.focus_force()
        self.win.after(1, self.tick)

    # ---- the Card menu (decision 66)
    def _card_menu(self, tk) -> None:
        bar = tk.Menu(self.win)
        self.menubar = bar
        self.cmenu = tk.Menu(bar, tearoff=0)
        bar.add_cascade(label="Card", menu=self.cmenu)
        self.win.configure(menu=bar)
        if getattr(self.m, "board", None) is not None:
            # the clipboard, the mouse and the link cable (OWL 85 1.4, decision 82)
            em = tk.Menu(bar, tearoff=0)
            bar.add_cascade(label="Edit", menu=em)
            em.add_command(label="Copy the OQ 85 clipboard to Windows", command=self.clip_to_pc)
            em.add_command(label="Paste Windows text onto the OQ 85 clipboard", command=self.clip_from_pc)
            self.dmenu = tk.Menu(bar, tearoff=0)
            bar.add_cascade(label="Devices", menu=self.dmenu)
            self.dmenu.add_command(label="Plug in the mouse", command=lambda: self.set_mouse(not self.mouse_on),
                                   state="normal" if self.m.device == "station" else "disabled")
            if self.m.fast and not self.second:
                self.dmenu.add_separator()
                self.dmenu.add_command(label="Link cable: plug in a Station 85", command=lambda: self.plug_other("station"))
                self.dmenu.add_command(label="Link cable: plug in a Pocket 85", command=lambda: self.plug_other("pocket"))
        if not self.m.has_card():
            self.cmenu.add_command(label="No memory card in this machine", state="disabled")
            return
        self.cmenu.add_command(label="Take the card out", command=self.toggle_card)
        self.cmenu.add_separator()
        self.cmenu.add_command(label="Put a note or song on the card (.txt, .owa)...", command=self.pick_files)
        self.cmenu.add_command(label="Save my notes as .txt files", command=self.export_notes)
        self.cmenu.add_separator()
        self.cmenu.add_command(label="Use another card file...", command=self.other_card)
        self.cmenu.add_command(label="New blank card...", command=self.new_card)

    def _say(self, text: str) -> None:
        self.note.set(text)

    def toggle_card(self) -> None:
        m = self.m
        if m.card_present:
            m.save_card()
            m.set_card_present(False)
            self.cmenu.entryconfigure(0, label="Put the card in")
            self._say("The memory card is out (saved to its file). Card > Put the card in when you're ready.")
        else:
            m.set_card_present(True)
            self.cmenu.entryconfigure(0, label="Take the card out")
            self._say("The memory card is in.")

    def _out_then_in(self, change) -> None:
        """Takes the card out, lets OWL see it go (a third of a second), changes it, puts it back in."""
        m = self.m
        was_in = m.card_present
        if was_in:
            m.set_card_present(False)
        try:
            msg = change()
        except owcard.CardError as exc:
            msg = f"Nothing changed: {exc}"
        m.save_card()
        self._say(msg)
        if was_in:
            self.win.after(350, lambda: (m.set_card_present(True), self.cmenu.entryconfigure(0, label="Take the card out")))

    def put_files(self, paths: list[Path]) -> None:
        def change():
            img = self.m.card_image()
            done = [f"{p.name} as a {owcard.put_path(img, p)[1]}" for p in paths]
            self.m.set_card_image(img)
            return "Put on the card: " + ", ".join(done) + "."
        self._out_then_in(change)

    def pick_files(self) -> None:
        from tkinter import filedialog
        ps = filedialog.askopenfilenames(parent=self.win, title="Notes (.txt) and songs (.owa) for the memory card",
                                         filetypes=[("Notes and songs", "*.txt *.owa"), ("All files", "*.*")])
        if ps:
            self.put_files([Path(p) for p in ps])

    def export_notes(self) -> None:
        try:
            out = owcard.export_notes(self.m.card_image(), user_dir() / "notes")
        except owcard.CardError as exc:
            self._say(str(exc))
            return
        self._say(f"Saved {len(out)} note{'s' if len(out) != 1 else ''} in {user_dir() / 'notes'}." if out
                  else "There are no notes on the card yet.")
        if out:
            try:
                import os
                os.startfile(str(user_dir() / "notes"))      # Windows: show the folder
            except Exception:
                pass

    def _use_card(self, path: Path) -> None:
        def change():
            data = path.read_bytes()
            grown = grow_card(data)
            if grown is not None:
                data = bytes(grown)
                path.write_bytes(data)
            if data[:4] != b"OWCD":
                raise owcard.CardError(f"{path.name} is not a memory card")
            self.m.save_card()                       # the old card back to its own file first
            self.m.card_path = path
            self.m.set_card_image(data)
            self.app.card.set(str(path))
            self.app._refresh()
            self.app.save_settings()
            return f"Now using {path.name}."
        self._out_then_in(change)

    def other_card(self) -> None:
        from tkinter import filedialog
        p = filedialog.askopenfilename(parent=self.win, title="Another memory card", initialdir=str(user_dir()),
                                       filetypes=[("Memory card", "*.owc"), ("All files", "*.*")])
        if p and Path(p) != self.m.card_path:
            self._use_card(Path(p))

    def new_card(self) -> None:
        p = self.app.new_card_file(self.win)
        if p:
            self._use_card(p)

    # ---- the mouse (decision 82): the PC's pointer over the picture drives the board's USB mouse
    def set_mouse(self, on: bool) -> None:
        self.mouse_on = on
        self.m.board.set_mouse(on)
        self.canvas.configure(cursor="none" if on else "")
        self.m_last, self.m_btn, self.m_sync = None, 0, True
        if hasattr(self, "dmenu"):
            self.dmenu.entryconfigure(0, label="Unplug the mouse" if on else "Plug in the mouse")

    def _oq_xy(self, ev):
        ox, oy = self.canvas.coords(self.item)
        x = int((ev.x - ox) // self.scale)
        y = int((ev.y - oy) // self.scale)
        return max(0, min(E.VID_W - 1, x)), max(0, min(E.VID_H - 1, y))

    def on_motion(self, ev) -> None:
        if not self.mouse_on:
            return
        x, y = self._oq_xy(ev)
        if self.m_sync:                     # OWL's pointer to the PC's (OWL keeps it at $02A1-$02A3 in OS RAM)
            mem = self.m.emu.mem
            px, py = mem[0x02A1] | (mem[0x02A2] << 8), mem[0x02A3]
            if mem[0x02A0] == 1 and px < E.VID_W and py < E.VID_H:
                self.m_last = (px, py)
            self.m_sync = False
        if self.m_last is not None:
            dx, dy = x - self.m_last[0], y - self.m_last[1]
            if dx or dy:
                self.m.board.mouse_in(dx, dy, self.m_btn)
        self.m_last = (x, y)

    def on_button(self, bit: int, down: bool) -> None:
        if not self.mouse_on:
            return
        self.m_btn = (self.m_btn | bit) if down else (self.m_btn & ~bit)
        self.m.board.mouse_in(0, 0, self.m_btn)
        self.win.focus_force()

    # ---- the clipboard (decision 82): the OQ 85's lives in device RAM; these move it to and from Windows
    def clip_to_pc(self) -> None:
        t = self.m.clipboard()
        if not t:
            self._say("The OQ 85's clipboard is empty.")
            return
        self.win.clipboard_clear()
        self.win.clipboard_append(t.replace("\n", "\r\n"))
        self._say(f"Copied {len(t)} characters to the Windows clipboard.")

    def clip_from_pc(self) -> None:
        try:
            t = self.win.clipboard_get()
        except Exception:
            t = ""
        if not t:
            self._say("The Windows clipboard has no text.")
            return
        n = self.m.set_clipboard(t)
        self._say(f"The OQ 85's clipboard now holds {n} characters: paste them with Ctrl+V or Start, Paste.")

    # ---- the link cable (decision 82): a second machine in its own window, both run together cycle by cycle
    def plug_other(self, device: str) -> None:
        if self.other is not None:
            self._say("A machine is already on the link cable. Close its window to unplug it.")
            return
        folder = user_dir() / f"linked {device}"
        try:
            sysrom = self.m.rom
            owl = bytes(self.m.board.rom)
            m2 = Machine(device, sysrom=sysrom, owl=owl, card=folder / "memory_card.owc", folder=folder)
            m2.map_path = getattr(self.m, "map_path", None)
        except Exception as exc:
            self._say(f"Could not start the second machine: {exc}")
            return
        g = Game(self.app, m2, DEVICES[device] + "  ·  on the link cable", self.scale, second=True)
        self.other, g.other = g, self
        self.m.link, m2.link = m2, self.m
        self.m.link_lead, m2.link_lead = True, False
        self._say(f"A {DEVICES[device]} is on the link cable (its card: {folder / 'memory_card.owc'}). "
                  "In Drives: Start, Link cable... to send or receive a file.")

    def unplug_other(self) -> None:
        o = self.other
        if o is None:
            return
        self.other, o.other = None, None
        self.m.link = o.m.link = None
        self.m.link_lead = o.m.link_lead = False

    def _mods(self, k: str, down: bool) -> None:
        b = getattr(self.m, "board", None)
        if b is None or not hasattr(b, "set_mods"):
            return
        if k.startswith("Shift"):
            self.shift = down
        elif k.startswith("Control"):
            self.ctrl = down
        else:
            return
        b.set_mods(self.shift, self.ctrl)

    def on_press(self, ev) -> None:
        k = getattr(ev, "keysym", "")
        ch = getattr(ev, "char", "")
        self._mods(k, True)
        b = getattr(self.m, "board", None)
        if self.ctrl and len(k) == 1 and k.isalpha() and b is not None and hasattr(b, "key_in"):
            # Ctrl and a letter (decision 82): the board queues the letter with KEY_STATUS's Ctrl bit held (Ctrl+C,
            # Ctrl+X, Ctrl+V, Ctrl+A in Notebook); it is not a pad button
            b.key_in(ord(k.lower()))
            return
        if getattr(b, "text_mode", 0) and (k in ("Escape", "Tab") or k.startswith(("Shift", "Control"))
                                            or (len(ch) == 1 and 0x20 <= ord(ch) < 0x7F)):
            # text mode (board rev 16, decision 67): a character key only types; arrows and Enter still press the pad
            self.type_key(ev)
            return
        if k == "F5":                       # the reset switch (R is the R shoulder button)
            self.pad.clear()
            self.stopped_note = None
            self.where.recent.clear()
            self.m.reset()
            self.where.rom = self.m.board.rom if self.m.board is not None else None
        elif k == "F11" or (k == "Return" and (getattr(ev, "state", 0) & 0x20000)):   # F11 or Alt+Enter
            self.toggle_full()
        elif k == "Escape":
            if self.full:
                self.toggle_full()
            else:
                self.stop()
        elif k == "Tab":
            self.fast = not self.fast
        elif k in ("m", "M"):
            self.muted = not self.muted
        elif k == "F12":
            self.picture()
        elif k == "F9":
            self.debug_report()
        elif k in KEYS:
            self.pad.press(KEYS[k])
        self.type_key(ev)

    def type_key(self, ev) -> None:
        """Typed text into the board's keyboard registers (KEY_STATUS/KEY_DATA, decision 67), as a USB keyboard on the
        real board: the key also works as its pad button (above), and OWL's text boxes take the letter."""
        b = getattr(self.m, "board", None)
        if b is None or not hasattr(b, "key_in"):
            return
        k = getattr(ev, "keysym", "")
        ch = getattr(ev, "char", "")
        code = TYPED.get(k)
        if code is None and len(ch) == 1 and 0x20 <= ord(ch) < 0x7F:
            code = ord(ch)
        if code is not None:
            b.key_in(code)

    def on_release(self, ev) -> None:
        k = getattr(ev, "keysym", "")
        self._mods(k, False)
        if k in KEYS:
            self.pad.release(KEYS[k])

    def picture(self) -> None:
        w, h, fb = self.m.emu.render_frame()
        p = user_dir() / "pictures" / time.strftime("oq85_%Y%m%d_%H%M%S.png")
        p.parent.mkdir(parents=True, exist_ok=True)
        E.save_png(p, w, h, fb, self.scale)
        self.status.set(f"saved {p}")

    def _mapper(self) -> list[int]:
        b = self.m.board
        return b.regs() if b is not None and hasattr(b, "regs") else [0] * 16

    def debug_report(self, auto: bool = False) -> None:
        """F9 (and the error screen, by itself): where the chip is, by name; the details go to debug.txt."""
        e, regs = self.m.emu, self._mapper()
        p = user_dir() / "debug.txt"
        try:
            p.write_text(self.where.report(e, regs, e.frames))
            saved = " (details in debug.txt in the OQ 85 folder)"
        except OSError:
            saved = ""
        note = self.where.summary(e, regs) + saved
        if auto:
            self.stopped_note = note
        self.status.set(note)

    def draw(self) -> None:
        e = self.m.emu
        if self.m.fast:
            s = self.scale
            data = b"P6\n%d %d\n255\n" % (400 * s, 200 * s) + e.frame_rgb(s)
            img = self.app.tk.PhotoImage(data=data, format="PPM")
        else:
            w, h, fb = e.render_frame()
            img = self.app.tk.PhotoImage(data=frame_ppm(w, h, fb), format="PPM")
            if self.scale > 1:
                img = img.zoom(self.scale, self.scale)
        self.photo = img
        self.canvas.itemconfigure(self.item, image=img)

    def toggle_full(self) -> None:
        """Full screen (decision 67): the picture at the biggest whole scale that fits, centered on black; F11, Alt+Enter
        or Esc goes back to the window."""
        self.full = not self.full
        self.win.resizable(self.full, self.full)
        self.win.attributes("-fullscreen", self.full)
        self.win.update_idletasks()
        w, h = E.VID_W, E.VID_H
        if self.full:
            for lb in self.lines:
                lb.pack_forget()
            self.win.configure(menu="")
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            self.scale = max(1, min(sw // w, sh // h))
            self.canvas.configure(width=sw, height=sh)
            self.canvas.coords(self.item, (sw - w * self.scale) // 2, (sh - h * self.scale) // 2)
            self.win.configure(bg="black")
        else:
            self.scale = self.win_scale
            self.canvas.configure(width=w * self.scale, height=h * self.scale)
            self.canvas.coords(self.item, 0, 0)
            self.win.configure(menu=self.menubar)
            for lb in self.lines:
                lb.pack(fill="x")
        self.win.focus_force()

    def _frame(self) -> None:
        p1 = self.pads.pad()
        self.m.frame(self.pad.pad() | p1, self.pads.second)
        self.pad.frame_done()
        self.count += 1
        e = self.m.emu
        if self.where.parts:
            self.where.frame(e, self._mapper())
            if self.stopped_note is None and (e.halted or self.where.on_error_screen(e.pc)):
                self.debug_report(auto=True)

    def tick(self) -> None:
        """Runs the frames that are due by the clock (60 a second, like the chip), plays their sound, draws once."""
        if not self.running:
            return
        try:
            now = time.perf_counter()
            if self.fast:                                   # fast forward: as many frames as fit in 30 ms
                while time.perf_counter() - now < 0.03:
                    self._frame()
                if self.m.sound:
                    self.m.emu.audio_flush()
                self.t0, self.done = time.perf_counter(), 0
            else:
                due = int((now - self.t0) * CHIP_FPS) - self.done
                if due > 4:                                 # this computer fell behind (or the window was dragged)
                    self.done += due - 1
                    due = 1
                for _ in range(max(0, due)):
                    self._frame()
                self.done += max(0, due)
            if self.m.sound:
                self.m.emu.audio_pump(0 if self.muted else 100)
            self.draw()
            if now - self.fps_t >= 1.0 and self.stopped_note is None:
                self.fps = self.count / (now - self.fps_t)
                self.count, self.fps_t = 0, now
                e = self.m.emu
                snd = ("muted" if self.muted else "sound on") if self.m.sound else "no sound"
                core = "fast core" if self.m.fast else "reference core (slow)"
                self.status.set(f"{'FAST FORWARD' if self.fast else 'normal'} | {self.fps:4.1f} frames/s (the chip: 60) | "
                                f"{snd} | {core} | time {e.frames / CHIP_FPS:7.1f} s")
            wait = self.t0 + (self.done + 1) / CHIP_FPS - time.perf_counter()
            delay = 1 if self.fast else max(1, int(wait * 1000))
        except Exception:
            self.running = False
            err = traceback.format_exc()
            (user_dir() / "last_error.txt").write_text(err)
            self.status.set("The emulator stopped with an error (saved to last_error.txt in the OQ 85 folder).")
            return
        self.win.after(delay, self.tick)

    def stop(self) -> None:
        if not self.running and self.win is None:
            return
        self.running = False
        self.unplug_other()
        notes = []
        try:
            self.m.stop_sound()
        except Exception:
            pass
        try:
            notes += self.m.save_batteries()
        except Exception as exc:
            notes.append(f"could not save: {exc}")
        if self.m.record:
            p = self.m.emu.psg
            out = user_dir() / "sound" / time.strftime("oq85_%Y%m%d_%H%M%S.wav")
            out.parent.mkdir(parents=True, exist_ok=True)
            E.save_wav(out, p.samples, 4_000_000 // p.decim, 420 * p.decim, True)
            notes.append(f"sound ({out.name})")
        try:
            self.win.destroy()
        except Exception:
            pass
        self.win = None
        if not self.second:
            self.app.game_closed(("Saved " + ", ".join(notes) + ".") if notes else "Stopped.")


# ------------------------------------------------------------------------------------------------ self-test
SELFTEST_FRAMES = 30
SELFTEST_TIME = datetime.datetime(2026, 12, 6, 9, 30, 0)


def selftest_hashes(folder: Path, backend: str = "py") -> dict:
    """Frame hashes of the shipped ROMs after SELFTEST_FRAMES frames: the same numbers from the Python source
    (app/test_app.py writes them to roms/selftest.json) and from the packaged .exe (--self-test) show that the
    packaged program emulates exactly what the source does."""
    import hashlib
    out = {}
    roms = built_in_roms()

    def h(m: Machine) -> str:
        for _ in range(SELFTEST_FRAMES):
            m.frame(0)
        w, hh, fb = m.emu.render_frame()
        d = hashlib.sha256(bytes(c for px in fb for c in px))
        d.update(b"%d %d %d" % (m.emu.cyc, m.emu.instr, m.emu.pc))
        return d.hexdigest()[:16]

    for key in ("ten85", "hwdemo"):
        if key in roms:
            out[key] = h(Machine("station", program=roms[key].read_bytes(), folder=folder, backend=backend))
    sysrom = roms["sysrom"].read_bytes()
    owl = roms["owl"].read_bytes() if "owl" in roms else None
    for dev in DEVICES:
        out["power_on_" + dev] = h(Machine(dev, sysrom=sysrom, owl=owl, card=folder / f"{dev}_card.owc",
                                           now=SELFTEST_TIME, folder=folder / dev, backend=backend))
    return out


def self_test(report: Path) -> None:
    """For the build machine: tkinter works, the fast core loads, and both cores give the reference's frames."""
    import tempfile
    lines = []
    ok = True
    try:
        import tkinter as tk
        r = tk.Tk(); r.withdraw(); r.update(); r.destroy()
        lines.append("tkinter: ok")
    except Exception as exc:
        lines.append(f"tkinter: FAILED {exc}"); ok = False
    if fast_available():
        lines.append("fast core: loaded")
    else:
        lines.append(f"fast core: FAILED {F.load_error() if F else 'no module'}"); ok = False
    try:
        want = json.loads(built_in("selftest.json").read_text())
        for backend in ("fast", "py"):
            if backend == "fast" and not fast_available():
                continue
            with tempfile.TemporaryDirectory() as td:
                got = selftest_hashes(Path(td), backend)
            for k, v in want.items():
                same = got.get(k) == v
                ok &= same
                lines.append(f"{backend} {k}: {got.get(k)} {'=' if same else '!='} {v}")
        if fast_available():
            m = Machine("station", program=built_in("hwdemo.img").read_bytes(), backend="fast", sound=True)
            t = time.perf_counter()
            for _ in range(300):
                m.frame(0)
            fps = 300 / (time.perf_counter() - t)
            ok &= fps > 60
            lines.append(f"fast core speed: {fps:.0f} frames a second with sound (the chip: 60)")
            lines.append(f"live sound output: {'opened' if m.sound else 'no audio device here'}")
            m.stop_sound()
    except Exception:
        lines.append("FAILED " + traceback.format_exc()); ok = False
    lines.insert(0, "PASS" if ok else "FAIL")
    report.write_text("\n".join(lines) + "\n")


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        self_test(Path(sys.argv[2]))
        return
    first = Path(sys.argv[1]) if len(sys.argv) > 1 and Path(sys.argv[1]).is_file() else None
    try:
        App(first).run()
    except Exception:
        err = traceback.format_exc()
        try:
            (user_dir() / "last_error.txt").write_text(err)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    main()
