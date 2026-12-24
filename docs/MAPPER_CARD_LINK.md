# Mapper, cards and the link port (W6, roadmap A6 and A7, 2026-12-06)

> The contract itself is now `docs/PLATFORM_CONTRACT.md` (v1, written from the code at OWL 85 1.0). This page is the
> record of how the board models were built and measured.

The Platform Contract v0 (the "OQ 85 Platform Contract v0" doc in the Claude project, decisions D1-D3) as models
that run: the board mapper, the side and top cards, device RAM and the clock chip on the emulator and as RTL beside
the chip, the card and `.owp` formats as a tool, and the link port with two chips, slave mode included. Nothing here
is inside the SoC: the mapper, the cards and the clock chip are board parts on the external memory bus, so this work
needed **no change to the chip** (the pre-freeze audit in `docs/history/REV3_FREEZE_AUDIT.md` lists the two chip fixes it
did find).

## What was built
| Part | Emulator | RTL | Tested by |
|---|---|---|---|
| Mapper ($FFE0-$FFEF, two 8 KB slots, SHADOW, unlock, STATUS, MAP_ID) | `emu/oq85_board.py` `Board` | `rtl/board/oq_mapper.sv` | parity ROMs 23, 24, 25; `tests/test_board.py` (a reference mapper written from the contract, 4,000 random steps) |
| Sources: board ROM, side card, top card, device RAM | `Card`, `Board` | `sim/tb_trace.sv +board` | the same |
| Clock chip (MC146818 style, behind the mapper) | `Rtc` | `rtl/board/oq_rtc.sv` | ROM 23 (a year rollover); `tests/test_board.py` (every month end 1985-2084 against Python's calendar) |
| Card header, box table, `.owp` program header, checksums | | `tools/owp.py` | `tests/test_board.py`; ROM 25 runs the launch sequence on the chip |
| Link slave mode | `oq85_emu.py` `link_clk_in`, `link_pins()` | (unchanged `oq_io_link.sv`) | `tests/test_link.py`: two chips, `sim/tb_link2.sv` against two emulators in lockstep (`tools/link2.py`) |
| Link protocol (frames, assign, identify, poll) | | | pair 2: a Station host and a Pocket controller, every frame checked by a parser written from the contract |

`tools/oq85_boards.py` describes the test boards once for both sides: **station** (128 KB board ROM, a 64 KB
formatted memory card in the side slot, a 64 KB game cart with a bank of save RAM in the top slot, 32 KB device RAM,
the clock at Sunday 2026-12-06 09:30) and **pocket** (no top slot). Board ROM pages 0 and 1 are whatever an image
puts in `$8100-$BFFF`, so at reset the window shows exactly what the old flat test cart showed: every existing
program runs unchanged on the board. Try it: `python3 tools/parity.py <rom> --board station`, or
`python3 emu/oq85_emu.py prog.bin --board station`.

## Rules the contract left open (decision 36, my picks, reopenable)
- **Unlock:** `$5A` to UNLOCK arms; any other mapper register write disarms. A CTRL write while not armed can clear
  write-enable bits but not set them. SHADOW needs no unlock. UNLOCK reads `$5A` while armed, else `$00`.
- **Reset:** both slots board ROM, base 0, PAGE_A 0, PAGE_B 1, CTRL 0, not armed, changed bits 0. Reserved register
  bits (SRC 7:2, CTRL 7:3) and reserved registers read 0.  `$FFEA` KEY_STATUS and `$FFEB` KEY_DATA (decision 67) carry
  a keyboard's typed text: see `docs/PLATFORM_CONTRACT.md` section 4.
- **Card detect:** a change of a present line after reset sets STATUS bit 4 or 5 (insert or remove); power-on does
  not. A set and a clear in the same clock: the set wins.
- **Addresses:** (BASE x 16 KB + PAGE x 8 KB + offset) mod 4 MB. A missing card, the missing top slot of a Pocket and
  any address past the end of a source read `$FF` and take no writes.
- **Timing:** the mapper registers load at the end of sub 1 of the writing cycle, so the picture chip's fetch in the
  same cycle and everything after see the new mapping; the instruction after a PAGE_A write comes from the new page
  (ROM 23 does it on purpose and lands in page 3).
- **Clock chip:** binary, 24 hours; A bit 7 reads 0, C reads `$00`, D reads `$80`; B bit 7 (SET) stops it; the alarm
  bytes are stored only, as the board has no interrupt line for them.
- **Checksums:** Fletcher-16 = (sum2 << 8) | sum1, both mod 255, stored little-endian. The body checksum and the bank
  table cover the image from `$0100` (the tag holds the headers and their own checksums).
- **Save RAM of a kind 3 cart** follows its ROM banks.
- **System ROM entries a program may call** (decision 55): 11 `sys_exit` and 76 `score_submit` (score in `$F0-$F1`);
  from system ROM 0.6 also 37 `card_xfer`, 77 `call_bank`, 78 `game_save`, 79 `game_load` (decision 57,
  docs/PLATFORM_CONTRACT.md).
  The OWL kit entries retired by the ROM plan (owl/sysrom/kit_abi.txt, `retired`) go to error E9; no game used them.

## Measured
- **call_bank round trip: 47 cycles** (5.9 µs) with an empty target routine: save PAGE_A, map, call, restore, return
  (the contract estimated 60 to 80).
- **Link speed with an interrupt-driven slave:** the Pocket's handler keeps up with a byte every 230 cycles at the
  least (the host must pause 72 cycles after each byte, and about 1,500 cycles after a frame so the device can build
  its reply). That is **about 35 KB/s, 580 bytes per video frame**, not the raw 62.5 KB/s the contract used: a 64 KB
  install takes **about 2.2 s**, not 1.0 to 1.3 s. Polling a controller still costs well under 2% of the link per
  frame. The contract's numbers should change; the chip need not.
- **Picture chip through the mapper:** tiles fetched from slot B while PAGE_B changes mid-frame (ROM 23) are the same
  on the RTL and the emulator, pixel hash for pixel hash.

## Files
`emu/oq85_board.py`, `rtl/board/oq_mapper.sv`, `rtl/board/oq_rtc.sv`, `sim/tb_trace.sv` (+board), `sim/tb_link2.sv`,
`tools/oq85_boards.py`, `tools/owp.py`, `tools/link2.py`, `tests/test_board.py`, `tests/test_link.py`,
`asm/parity/23_mapper.owfc`, `24_mapper_pocket.owfc`, `25_launch.owfc`, `asm/parity/pages/`, `asm/link/`.
