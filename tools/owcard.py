#!/usr/bin/env python3
"""owcard: the Files box of an OQ 85 memory card image (.owc), from the PC side (decision 66).

The layout is OWL's (owl/lib/files.owsc): a box table entry of type 3; in its first bank a directory of 64 entries of
32 bytes, a block table of 256 bytes at $0800 (0 free, $FF last block, $FE not usable, else the next block), and 512-byte
blocks from block 5.  A write goes in the same safe order as OWL's: the data blocks, the block table, the entry.

  python3 tools/owcard.py list card.owc
  python3 tools/owcard.py put card.owc notes.txt          (a .txt becomes a note, a .owa a song)
  python3 tools/owcard.py get card.owc 3 out.bin          (entry 3)
  python3 tools/owcard.py notes card.owc folder           (every note as a .txt file)
  python3 tools/owcard.py new card.owc 128                (a blank card: 64, 128 or 256 KB; OWL sets it up)

OQ85.exe uses the same functions for its Card menu.
"""
from __future__ import annotations

import datetime
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import owp  # noqa: E402

BANK = owp.BANK
BOX_FILES = 3
F_NOTE, F_SONG, F_SAVE, F_PICTURE = 1, 2, 3, 4
KIND = {0: "file", F_NOTE: "note", F_SONG: "song", F_SAVE: "save", F_PICTURE: "picture"}
KEY_NOTEBOOK = 0xF001
KEY_LISTEN = 0xF004
FIRST = 5
NOTE_MAX = 8000                 # Notebook's longest note
SONG_MAX = 1536                 # Listen's longest song (MU_MAX)
SIZES = {64: 4, 128: 8, 256: 16}


class CardError(Exception):
    pass


def new_card(kb: int, serial: int | None = None, name: str = "MEMORY CARD") -> bytearray:
    """A blank memory card as OQ85.exe makes them: the header and one profile box; OWL sets up the rest."""
    if kb not in SIZES:
        raise CardError("a memory card is 64, 128 or 256 KB")
    if serial is None:
        serial = int((datetime.datetime.now() - datetime.datetime(2000, 1, 1)).total_seconds()) & 0xFFFFFFFF
    return owp.memory_card(SIZES[kb], name, serial, boxes=[(1, 1, "PROFILE", 1, 0x02, 1)])


def files_box(img) -> tuple[int, int]:
    """(first bank, blocks) of the Files box."""
    if bytes(img[0:4]) != b"OWCD":
        raise CardError("this is not a memory card")
    for e in range(8):
        b = 0x40 + 16 * e
        if img[b + 15] == BOX_FILES and img[b + 2]:
            return img[b], min(img[b + 2] * 32, 255)
    raise CardError("this card has no Files box yet: put it in the OQ 85 once so OWL sets it up")


def _at(bank: int, k: int) -> int:
    return (bank + (k >> 5)) * BANK + ((k & 31) << 9)


def entries(img) -> list[dict]:
    bank, _ = files_box(img)
    d0 = bank * BANK
    out = []
    for i in range(64):
        e = bytes(img[d0 + 32 * i:d0 + 32 * i + 32])
        if e[0] == 0:
            continue
        out.append(dict(index=i, name=e[0:16].decode("ascii", "replace").rstrip(), kind=e[16],
                        size=struct.unpack_from("<H", e, 18)[0], first=e[20], when=tuple(e[21:25]),
                        key=struct.unpack_from("<H", e, 25)[0], slot=e[31]))
    return out


def read(img, index: int) -> bytes:
    bank, blocks = files_box(img)
    e = [x for x in entries(img) if x["index"] == index]
    if not e:
        raise CardError(f"no file {index}")
    fat = img[bank * BANK + 0x800:bank * BANK + 0x900]
    left, k, out = e[0]["size"], e[0]["first"], bytearray()
    while left > 0 and FIRST <= k < blocks:
        n = min(512, left)
        out += img[_at(bank, k):_at(bank, k) + n]
        left -= n
        k = fat[k]
    return bytes(out)


def put(img, name: str, kind: int, key: int, data: bytes, now: datetime.datetime | None = None) -> int:
    """Writes data as a new file; returns its entry.  The card image (bytearray) is changed in place."""
    bank, blocks = files_box(img)
    d0, f0 = bank * BANK, bank * BANK + 0x800
    free = [i for i in range(64) if img[d0 + 32 * i] == 0]
    if not free:
        raise CardError("the card's directory is full (64 files)")
    need = max(1, (len(data) + 511) // 512)
    ks = [k for k in range(FIRST, blocks) if img[f0 + k] == 0][:need]
    if len(ks) < need:
        raise CardError("the card is full: delete something in Drives first")
    for j, k in enumerate(ks):
        part = data[j * 512:(j + 1) * 512]
        img[_at(bank, k):_at(bank, k) + len(part)] = part
        img[f0 + k] = ks[j + 1] if j + 1 < len(ks) else 0xFF
    now = now or datetime.datetime.now()
    nm = name.encode("ascii", "replace")[:16].ljust(16, b" ")
    ent = nm + bytes([kind, 0]) + struct.pack("<H", len(data)) + bytes([ks[0], now.month, now.day, now.hour,
                                                                      now.minute]) + struct.pack("<H", key) + bytes(5)
    i = free[0]
    img[d0 + 32 * i:d0 + 32 * i + 32] = ent
    return i


def note_text(raw: bytes) -> bytes:
    """A PC text file as a note: line ends as LF, characters outside ASCII $20-$7E as '?', at most NOTE_MAX bytes."""
    t = raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    out = bytes(c if c == 10 or 32 <= c < 127 else 63 for c in t.encode("ascii", "replace"))
    return out[:NOTE_MAX]


def _song_text(raw: bytes) -> bool:
    """A text file that starts like OWA song text (its first real line is 'name:')."""
    for line in raw[:256].decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line.lower().startswith("name:")
    return False


def put_path(img, path: Path) -> tuple[int, str]:
    """A .txt as a note or a .owa as a song, named after the file.  (entry, what it became)."""
    raw = path.read_bytes()
    if path.suffix.lower() == ".owa":
        if raw[:3] != b"OWA":
            raise CardError(f"{path.name} is not an OWA song")
        if len(raw) > SONG_MAX:
            raise CardError(f"{path.name} is {len(raw):,} bytes: Listen plays songs up to {SONG_MAX:,}")
        return put(img, path.stem, F_SONG, KEY_LISTEN, raw), "song"
    if path.suffix.lower() == ".txt" and _song_text(raw):
        import owa                           # OWA song text (owl/songs/*.txt), compiled as tools/owa.py does
        try:
            data = owa.compile_song(raw.decode("utf-8"))
        except (UnicodeDecodeError, owa.SongError) as exc:
            raise CardError(f"{path.name}: not a song I can read ({exc})") from None
        if len(data) > SONG_MAX:
            raise CardError(f"{path.name} is {len(data):,} bytes as a song: Listen plays songs up to {SONG_MAX:,}")
        return put(img, path.stem, F_SONG, KEY_LISTEN, data), "song"
    if path.suffix.lower() == ".txt":
        return put(img, path.stem, F_NOTE, KEY_NOTEBOOK, note_text(raw)), "note"
    raise CardError("only .txt (a note) and .owa (a song) go on the card")


def export_notes(img, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for e in entries(img):
        if e["kind"] != F_NOTE:
            continue
        stem = "".join(c if c.isalnum() or c in " -_" else "_" for c in e["name"]).strip() or f"note {e['index']}"
        p = folder / f"{stem}.txt"
        n = 2
        while p in out:                      # two notes with the same name
            p = folder / f"{stem} {n}.txt"
            n += 1
        p.write_bytes(read(img, e["index"]).replace(b"\n", b"\r\n"))
        out.append(p)
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, card = argv[1], Path(argv[2])
    try:
        if cmd == "new":
            card.write_bytes(new_card(int(argv[3]) if len(argv) > 3 else 128))
            print(f"wrote {card}")
            return 0
        img = bytearray(card.read_bytes())
        if cmd == "list":
            for e in entries(img):
                print(f"{e['index']:2d}  {e['name']:16s}  {KIND.get(e['kind'], 'file'):8s} {e['size']:6,d} B  "
                      f"{e['when'][0]:02d}-{e['when'][1]:02d} {e['when'][2]:02d}:{e['when'][3]:02d}")
        elif cmd == "put":
            for a in argv[3:]:
                i, what = put_path(img, Path(a))
                print(f"{a}: {what}, entry {i}")
            card.write_bytes(img)
        elif cmd == "get":
            Path(argv[4]).write_bytes(read(img, int(argv[3])))
        elif cmd == "notes":
            for p in export_notes(img, Path(argv[3])):
                print(p)
        else:
            print(__doc__)
            return 2
    except CardError as exc:
        print(f"owcard: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
