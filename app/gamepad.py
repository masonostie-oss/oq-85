"""Game controllers for OQ85.exe (decision 67): any XInput pad (Xbox pads, and most PC pads in their XInput mode)
works as the OQ 85's pad, next to the keyboard.  Pads are read once a frame: the first is player 1 (a third and
fourth join it), the second is player 2.  On a computer without XInput (not Windows) there are simply no pads.

Layout (the same places as the OQ 85's pad):
  D-pad or left stick -> D-pad      A -> A    B -> B    X -> X    Y -> Y
  Start -> Start      Back/View -> Select     LB / RB -> L / R
  either trigger, or a click of the right stick -> the OWL button (hold it in a game to go back to OWL)
"""
from __future__ import annotations

import ctypes
import sys

import oq85_emu as E

# XInput button bits (XINPUT_GAMEPAD wButtons)
X_UP, X_DOWN, X_LEFT, X_RIGHT = 0x0001, 0x0002, 0x0004, 0x0008
X_START, X_BACK, X_LTHUMB, X_RTHUMB = 0x0010, 0x0020, 0x0040, 0x0080
X_LB, X_RB, X_A, X_B, X_X, X_Y = 0x0100, 0x0200, 0x1000, 0x2000, 0x4000, 0x8000

STICK_DEAD = 12000      # of 32767: the left stick counts as the D-pad past about a third of the way
TRIGGER_ON = 100        # of 255

MAP = [(X_UP, E.PAD_BIT_UP), (X_DOWN, E.PAD_BIT_DOWN), (X_LEFT, E.PAD_BIT_LEFT), (X_RIGHT, E.PAD_BIT_RIGHT),
       (X_A, E.PAD_BIT_A), (X_B, E.PAD_BIT_B), (X_START, E.PAD_BIT_START), (X_BACK, E.PAD_BIT_SELECT),
       (X_LB, E.PAD2_BIT_L << 8), (X_RB, E.PAD2_BIT_R << 8), (X_X, E.PAD2_BIT_X << 8), (X_Y, E.PAD2_BIT_Y << 8),
       (X_RTHUMB, E.PAD2_BIT_OWL << 8)]


def to_pad(buttons: int, lt: int = 0, rt: int = 0, lx: int = 0, ly: int = 0) -> int:
    """One XInput state as OQ 85 pad bits (pad in the low byte, the second pad byte in the high byte)."""
    v = 0
    for x, bit in MAP:
        if buttons & x:
            v |= bit
    if lt >= TRIGGER_ON or rt >= TRIGGER_ON:
        v |= E.PAD2_BIT_OWL << 8
    if lx <= -STICK_DEAD:
        v |= E.PAD_BIT_LEFT
    elif lx >= STICK_DEAD:
        v |= E.PAD_BIT_RIGHT
    if ly >= STICK_DEAD:            # XInput's y grows upward
        v |= E.PAD_BIT_UP
    elif ly <= -STICK_DEAD:
        v |= E.PAD_BIT_DOWN
    return v


class _Gamepad(ctypes.Structure):
    _fields_ = [("wButtons", ctypes.c_ushort), ("bLeftTrigger", ctypes.c_ubyte), ("bRightTrigger", ctypes.c_ubyte),
                ("sThumbLX", ctypes.c_short), ("sThumbLY", ctypes.c_short),
                ("sThumbRX", ctypes.c_short), ("sThumbRY", ctypes.c_short)]


class _State(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_uint), ("Gamepad", _Gamepad)]


class Pads:
    """The connected pads.  pad() is called once a frame; a pad plugged in later is found within about a second."""

    def __init__(self) -> None:
        self.dll = None
        if sys.platform == "win32":
            for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
                try:
                    self.dll = getattr(ctypes.windll, name)
                    break
                except OSError:
                    continue
        self.live = [True] * 4          # which user slots to read this frame
        self.count = 0
        self.connected = 0
        self.second = 0                 # the second connected pad's buttons this frame (player 2, PAD_STATE3/4)

    @property
    def available(self) -> bool:
        return self.dll is not None

    def pad(self) -> int:
        """Player 1's buttons: the first connected pad, and any past the second.  The second connected pad is player 2
        (board Rev A: the first USB gamepad is player 1, the second player 2); read it from .second after this call."""
        self.second = 0
        if self.dll is None:
            return 0
        self.count += 1
        if self.count % 60 == 0:        # look for newly plugged pads once a second (a missing pad is slow to ask)
            self.live = [True] * 4
        v = 0
        n = 0
        st = _State()
        for i in range(4):
            if not self.live[i]:
                continue
            if self.dll.XInputGetState(i, ctypes.byref(st)) != 0:
                self.live[i] = False
                continue
            n += 1
            g = st.Gamepad
            b = to_pad(g.wButtons, g.bLeftTrigger, g.bRightTrigger, g.sThumbLX, g.sThumbLY)
            if n == 2:
                self.second = b
            else:
                v |= b
        self.connected = n
        return v
