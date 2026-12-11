"""The memory card's Files box from the PC side (decision 58): OQ85.exe puts a song you drop on it into the card's
Files box, where Listen finds it.

It writes the box exactly as OWL does (owl/lib/files.owsc):
  the box table at card $40: 8 entries of 16 bytes (first bank, 0, banks, 0, name 8, owner 2, 2, type);
  type 1 is the profile box, type 3 the Files box.
  Inside the Files box, counted from its first byte:
    $0000 the directory: 64 entries of 32 bytes (name 16 padded with spaces, type, flags, size u16, first block,
          month, day, hour, minute, owner key u16, 5 spare); a name starting with 0 is a free entry
    $0800 the block table: one byte per 512-byte block: 0 free, $FF the file's last block, $FE not usable,
          else the next block
    blocks 5 and up hold the files; a box of n banks has n x 32 blocks (at most 255)
A card with an OWL profile but no Files box yet gets one the way OWL's fs_mount makes it, in the banks after the
profile box.  Nothing here runs on the chip; tools/test_owl.py checks that OWL's Listen plays what this writes.
"""
from __future__ import annotations

import datetime
import struct
from pathlib import Path

BANK = 0x4000
BOX_PROFILE = 1
BOX_FILES = 3
F_SONG = 2
ENTRIES = 64
FIRST = 5
B_FREE, B_END, B_NONE = 0x00, 0xFF, 0xFE
SONG_MAX = 1536                    # Listen reads at most MU_MAX bytes of a song (owl/ov/listen.owsc, tools/owa.py)


class CardError(ValueError):
    """Why a song can't go on this card, in words for the person."""


def song_bytes(path: Path) -> bytes:
    """An .owa file as it is, or a song in OWA text (owl/songs/*.txt) compiled the way tools/owa.py does."""
    data = Path(path).read_bytes()
    if data[:3] == b"OWA":
        if len(data) < 32:
            raise CardError(f"{Path(path).name}: too short for an OWA song")
    else:
        import owa                              # tools/owa.py (on the path in the repo, bundled in OQ85.exe)
        try:
            data = owa.compile_song(data.decode("utf-8"))
        except (UnicodeDecodeError, owa.SongError) as exc:
            raise CardError(f"{Path(path).name}: not a song I can read ({exc})") from None
    if len(data) > SONG_MAX:
        raise CardError(f"{Path(path).name}: the song is {len(data)} bytes; Listen plays songs up to {SONG_MAX}")
    return data


def is_song_file(path: Path) -> bool:
    """An .owa file, or a text file that starts like OWA song text (a 'name:' line)."""
    p = Path(path)
    try:
        head = p.read_bytes()[:256]
    except OSError:
        return False
    if head[:3] == b"OWA":
        return True
    if p.suffix.lower() != ".txt":
        return False
    for line in head.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line.lower().startswith("name:")
    return False


def song_name(owa_data: bytes) -> str:
    """The name in the song's header (16 bytes at +4), as the directory shows it."""
    return owa_data[4:20].decode("ascii", "replace").rstrip(" \0")


def _boxes(card: bytearray) -> list[tuple[int, int]]:
    return [(0x40 + 16 * e, card[0x40 + 16 * e + 15]) for e in range(8)]


def _blocks(banks: int) -> int:
    return min(255, banks * 32)


def _make_files_box(card: bytearray) -> int:
    """OWL's fs_mount / fs_make on a card with no Files box: returns the box table entry's offset."""
    banks = struct.unpack_from("<H", card, 8)[0]
    free_e = prof_e = None
    used_end = 2
    for e, ty in _boxes(card):
        first, n = card[e], card[e + 2]
        if n == 0 and ty == 0:
            if free_e is None:
                free_e = e
        elif n != 0 and first + n > used_end:
            used_end = first + n
        if ty == BOX_PROFILE and n > 1 and prof_e is None:
            prof_e = e
    if free_e is None:
        raise CardError("this memory card's box table is full, so it has no room for a Files box")
    if prof_e is not None and card[prof_e] + card[prof_e + 2] == used_end:
        card[prof_e + 2] = 1                           # a profile box longer than one bank: its spare banks
        used_end = card[prof_e] + 1
    if used_end >= banks:
        raise CardError("this memory card has no free banks for a Files box")
    e = free_e
    n = banks - used_end
    card[e:e + 16] = bytes([used_end, 0, n, 0]) + b"FILES   " + bytes(card[0x0C:0x0E]) + bytes([2, BOX_FILES])
    at = used_end * BANK
    card[at:at + 0x800] = bytes(0x800)
    fat = bytearray([B_NONE]) * 256
    for k in range(FIRST, _blocks(n)):
        fat[k] = B_FREE
    card[at + 0x800:at + 0x900] = fat
    return e


def profile_bank(card: bytes) -> int | None:
    """The first bank of the card's OWL profile, or None if OWL hasn't made one on it yet."""
    for e, ty in _boxes(bytearray(card)):
        if ty == BOX_PROFILE and card[e + 2] and card[card[e] * BANK:card[e] * BANK + 4] == b"OWLP":
            return card[e]
    return None


def add_song(card_img: bytes, owa_data: bytes, now: datetime.datetime | None = None) -> bytes:
    """The card with this song in its Files box (a song of the same name is replaced).  Data blocks first, the
    directory and block table last, as OWL writes them."""
    card = bytearray(card_img)
    if len(card) < 0x100 or card[0:4] != b"OWCD" or card[5] != 2:
        raise CardError("that file is not an OQ 85 memory card")
    if profile_bank(card) is None:
        raise CardError("this memory card has no OWL profile yet: power on with it once and make one")
    if len(owa_data) > SONG_MAX:
        raise CardError(f"the song is {len(owa_data)} bytes; Listen plays songs up to {SONG_MAX}")
    fe = next((e for e, ty in _boxes(card) if ty == BOX_FILES and card[e + 2]), None)
    if fe is None:
        fe = _make_files_box(card)
    bank, nbanks = card[fe], card[fe + 2]
    base = bank * BANK
    nblocks = _blocks(nbanks)
    dirb = bytearray(card[base:base + 0x800])
    fat = bytearray(card[base + 0x800:base + 0x900])
    name = song_name(owa_data)[:16]
    name16 = name.encode("ascii", "replace").ljust(16, b" ")

    used = [dirb[32 * i] != 0 for i in range(ENTRIES)]
    same = [i for i in range(ENTRIES) if used[i] and dirb[32 * i + 16] == F_SONG and dirb[32 * i:32 * i + 16] == name16]
    ent = same[0] if same else next((i for i in range(ENTRIES) if not used[i]), None)
    if ent is None:
        raise CardError("the memory card's Files box already has 64 files: delete one in Drives first")
    old = dirb[32 * ent + 20] if used[ent] else 0

    need = max(1, (len(owa_data) + 511) // 512)
    free = [k for k in range(FIRST, nblocks) if fat[k] == B_FREE][:need]
    if len(free) < need:
        raise CardError(f"the memory card is full: the song needs {need} free blocks of 512 bytes")
    for j, k in enumerate(free):
        fat[k] = free[j + 1] if j + 1 < len(free) else B_END
        at = (bank + (k >> 5)) * BANK + (k & 31) * 512    # fs_bank_of(k), fs_at(k)
        part = owa_data[512 * j:512 * (j + 1)]
        card[at:at + len(part)] = part
    k, guard = old, 0
    while FIRST <= k < nblocks and guard < 255:          # the old chain is freed only now
        nx = fat[k]
        fat[k] = B_FREE
        k, guard = nx, guard + 1
    t = now or datetime.datetime.now()
    d = bytearray(32)
    d[0:16] = name16
    d[16], d[17] = F_SONG, 0
    struct.pack_into("<H", d, 18, len(owa_data))
    d[20] = free[0]
    d[21:25] = bytes([t.month, t.day, t.hour, t.minute])
    dirb[32 * ent:32 * ent + 32] = d
    card[base:base + 0x800] = dirb
    card[base + 0x800:base + 0x900] = fat
    return bytes(card)


def songs_on(card_img: bytes) -> list[str]:
    """The names of the songs in the card's Files box (for messages and tests)."""
    card = bytes(card_img)
    for e, ty in _boxes(bytearray(card)):
        if ty == BOX_FILES and card[e + 2]:
            base = card[e] * BANK
            return [card[base + 32 * i:base + 32 * i + 16].decode("ascii", "replace").rstrip()
                    for i in range(ENTRIES) if card[base + 32 * i] and card[base + 32 * i + 16] == F_SONG]
    return []
