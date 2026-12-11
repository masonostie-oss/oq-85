#!/usr/bin/env python3
"""OWA songs (decision 54): a small text format -> the .owa file OWL's music player plays (owl/kit/kit.owsc).

Text (owl/songs/*.txt):
    name: Morning Owl
    step: 8                 frames a line lasts (60 frames = 1 second)
    # a comment line
    E5  G4  C3  k           melody (pulse 1), harmony (pulse 2), bass (wave), drum (k kick, s snare, h hat)
    .   .   .   .           '.' holds what plays, '-' stops the channel
Notes are C4-style names (sharps '#', flats 'b'); the pulses reach down to B3, the bass to C2.

.owa: 32 bytes of header ("OWA", version 0, the name in 16 bytes, the length of the rows (2), the play time in
frames (2)), then rows: the row's length in frames, a count, that many (register, value) pairs (the PSG register as
its offset from $8000), and a 0 at the end.  The player knows nothing about notes: everything is worked out here.

  python3 tools/owa.py owl/songs/morning_owl.txt -o morning_owl.owa
  python3 tools/owa.py             checks the three starter songs (tools/build_owl.py builds them into the board ROM)
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SONGS = ROOT / "owl" / "songs"
STARTERS = ["morning_owl", "night_drive", "pocket_waltz"]
MAX = 1536                       # MU_MAX: the song area $3A00-$3FFF

NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
WAVE = list(range(16)) + list(range(15, -1, -1))                       # a triangle, 32 samples of 4 bits
ENV = {0: 0xB3, 1: 0x74}         # pulse 1: volume 11, falling; pulse 2: volume 7, falling slower
DUTY = {0: 0x40, 1: 0x20}        # 50 % and 25 %
DRUM = {"k": (0x50, 0xF2), "s": (0x1A, 0xC2), "h": (0x03, 0x71)}       # noise rate, envelope


class SongError(ValueError):
    pass


def midi(name: str, line: int) -> int:
    try:
        n = NOTE[name[0].upper()]
        rest = name[1:]
        if rest[:1] == "#":
            n, rest = n + 1, rest[1:]
        elif rest[:1] == "b":
            n, rest = n - 1, rest[1:]
        return n + 12 * (int(rest) + 1)
    except (KeyError, ValueError, IndexError):
        raise SongError(f"line {line}: '{name}' is not a note (like C4, F#5, Bb3)") from None


def pulse_period(m: int) -> int:
    return round(500000 / (440 * 2 ** ((m - 69) / 12))) - 1


def wave_period(m: int) -> int:
    return round(125000 / (440 * 2 ** ((m - 69) / 12))) - 1


def parse(text: str) -> tuple[str, int, list[tuple[int, list[str]]]]:
    name, step, lines = "SONG", 8, []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):          # a comment line ('#' inside a line is a sharp)
            continue
        if s.lower().startswith("name:"):
            name = s[5:].strip()
            continue
        if s.lower().startswith("step:"):
            step = int(s[5:])
            if not 1 <= step <= 60:
                raise SongError(f"line {i}: step must be 1-60 frames")
            continue
        cols = s.split()
        if len(cols) != 4:
            raise SongError(f"line {i}: four columns: melody harmony bass drum")
        lines.append((i, cols))
    return name, step, lines


def compile_song(text: str) -> bytes:
    name, step, lines = parse(text)
    rows: list[list] = []                        # [length, pairs]
    init = [(0x2F, 0x00)] + [(0x30 + k, (WAVE[2 * k] << 4) | WAVE[2 * k + 1]) for k in range(16)]
    init += [(0x22, ENV[0]), (0x26, ENV[1]), (0x23, 0x00), (0x2A, 0x00), (0x2F, 0x8F)]
    rows.append([1, init])
    on = [False, False, False]
    last_drum = None
    for ln, cols in lines:
        pairs = []
        for ch in (0, 1):
            c = cols[ch]
            base = 0x20 + 4 * ch
            if c == ".":
                continue
            if c == "-":
                pairs += [(base + 2, 0x00), (base + 1, 0x80 | DUTY[ch])]
                on[ch] = False
                continue
            m = midi(c, ln)
            if m < 59:
                raise SongError(f"line {ln}: {c} is too low for the melody and harmony (B3 and up)")
            p = pulse_period(m)
            if not on[ch]:
                pairs.append((base + 2, ENV[ch]))
            pairs += [(base, p & 0xFF), (base + 1, 0x80 | DUTY[ch] | (p >> 8))]
            on[ch] = True
        c = cols[2]
        if c == "-":
            pairs.append((0x2A, 0x00))
            on[2] = False
        elif c != ".":
            m = midi(c, ln)
            if m < 36:
                raise SongError(f"line {ln}: {c} is too low for the bass (C2 and up)")
            p = wave_period(m)
            pairs += [(0x28, p & 0xFF), (0x29, 0x80 | (p >> 8))]
            if not on[2]:
                pairs.append((0x2A, 0x01))
            on[2] = True
        d = cols[3]
        if d not in ".-":
            if d not in DRUM:
                raise SongError(f"line {ln}: drum is k, s, h or .")
            if d != last_drum:
                pairs += [(0x2B, DRUM[d][0]), (0x2C, DRUM[d][1])]
                last_drum = d
            pairs.append((0x2D, 0x80))
        if not pairs and rows[-1][0] + step <= 255 and len(rows) > 1:
            rows[-1][0] += step
        else:
            rows.append([step, pairs])
    body = bytearray()
    frames = 0
    for length, pairs in rows:
        if len(pairs) > 255:
            raise SongError("too many writes in one row")
        body += bytes([length, len(pairs)]) + b"".join(bytes(p) for p in pairs)
        frames += length
    body.append(0)
    head = bytearray(32)
    head[0:4] = b"OWA\x00"
    head[4:20] = name.encode("ascii", "replace")[:16].ljust(16, b" ")
    struct.pack_into("<HH", head, 20, len(body), frames)
    out = bytes(head + body)
    if len(out) > MAX:
        raise SongError(f"the song is {len(out)} bytes; at most {MAX} fit")
    return out


def starters() -> list[bytes]:
    """The three built-in songs, compiled (tools/build_owl.py puts them in a ROM page of their own)."""
    return [compile_song((SONGS / f"{stem}.txt").read_text()) for stem in STARTERS]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song", nargs="?", type=Path)
    ap.add_argument("-o", type=Path)

    a = ap.parse_args()
    try:
        if not a.song:
            for stem, data in zip(STARTERS, starters()):
                print(f"{stem}: {len(data)} bytes, {struct.unpack_from('<H', data, 22)[0] / 60:.1f} s")
            return
        data = compile_song(a.song.read_text())
        dest = a.o or a.song.with_suffix(".owa")
        dest.write_bytes(data)
        print(f"{dest}: {len(data)} bytes, {struct.unpack_from('<H', data, 22)[0] / 60:.1f} s")
    except SongError as e:
        sys.exit(f"{a.song or 'song'}: {e}")


if __name__ == "__main__":
    main()
