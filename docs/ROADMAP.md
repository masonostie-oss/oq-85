# OQ 85 roadmap

Updated 2026-12-24. The goal is to finish everything on OQ 85 that needs no hardware bought, with the games mostly after.

Mason approved the [finish plan](https://claude.ai/artifact/84TBUbLfjnXRjsSwu23usa) on 2026-12-16. It goes one step at a time,
and he says yes before each merge or push.

## The finish plan
| Step | What | State |
|---|---|---|
| 1 | **OWL 85 1.4, the home computer pass:** a clipboard between apps, a USB mouse pointer, file send over the link cable, OQ85.exe 1.4 (decisions 82, 83) | done |
| 2 | **Ten 85 1.1:** safer saves, a real Easy bot, rules pages, hints (decision 80) | done |
| 3 | **Records and repo tidy:** OQ-GPU 85's claims freed, then folders, README and docs put in order (2026-12-24) | done |
| 4 | **Platform Contract v2:** system ROM 0.9 checks at launch that a program fits the machine (decision 84) | done |
| 5 | **Chip timing:** fix the colour path, which is 0.6 ns too slow at 3.0 V. This reopens the freeze, as decision 56 did. Then a full timing run (OpenSTA) and place and route on GF180 | **next** |
| 6 | **Board FPGA logic:** the keyboard and mouse registers in `rtl/board/` (only the emulators have them today), and the Rev A pin file | |
| 7 | **Board Rev A update:** the M.2 slot out, a logic analyzer header and FPGA JTAG back in (decision 83) | |
| 8 | **Studio 85.exe, part 1** | |
| 9 | **Jumper 85** greybox to M3. A start is on the `jumper85-greybox` branch (decision 81) | |
| 10 | **Studio 85.exe, part 2:** Engine 85 and the platformer kit | |
| 11 | **Owner's manual and quick-start card** | |
| 12 | **Release check and a GitHub release** | |

## Waiting for the next OWL 85 release (decision 85)
- The 8x8 ROM font gets a plain zero in place of the center-dot zero, to match the brand fonts (`tools/gen_sysfont.py`,
  `owl/sysrom/font.inc`). The angled-flag 1 stays.
- The **Cart** icon is renamed **Carts**.
- The hand-written part of the system ROM has 16 bytes left, so new code goes in its OWSC part (1,405 bytes free). When it
  gets tight, optimize the code. Features aren't cut to make room.

## After the plan
1. **Royale 85**, with link play in 1.1 and OWL's link options (decisions 68, 75)
2. **Bitnoids 85**, after Royale 85 1.0 (decision 74)
3. **Combat 85** (the shooter line) and **Monster 85** (the monster line), on Royale's top-down engine (decisions 63, 72)
4. **PopPol's trained Quick brain** in board ROM banks 13-15 (decision 51)
5. **Hardware, much later:** buying an FPGA board or building Rev A, booting OWL on it, the Pocket 85 board, then the chip
   itself (wafer.space, chip-on-board). KiCad waits for this too.

**Dropped for OQ 85:** the OQ-GPU 85 card and the Studio 85 cart (decision 83). Graphics cards start at OQ-GPU 90. Studio 85
is a PC program.

**The machines after this one:** OQ 90, then OQ 95, then Mason's own devices: DS Lite, DSi, old 3DS XL, S1 Fascinate, PS4,
Switch 1, iPhone 7. OQ 90 and OQ 95 have locked specs, and nothing of either is built.

## Known gaps
- Parity proves that the emulator matches the RTL. It doesn't prove that the RTL works on real hardware. Nothing has run on an
  FPGA or silicon yet.
- Chip size and speed are synthesis estimates: 1,843 flops, about 12,300 gates, about 0.31 mm² on GF180. Wires, pads and the
  clock tree aren't in them until step 5.
- Address hold after the write strobe depends on clock-to-output skew. Step 5 settles it.
- Card timing through a real mapper (62.5 ns) needs the board.
- Link play between two games isn't in the Platform Contract yet. It comes with Royale 85 1.1.

## Done before the finish plan
| When | What |
|---|---|
| Dec 4 | Spec, chip REV3 package 1, emulator, assembler, compiler, cycle-by-cycle parity |
| Dec 5 | Ten 85 playable with sound on the emulator |
| Dec 6 | REV3 packages 2 and 3, the board mapper, cards and link, the hardware demo; **REV3 frozen** (decision 39); the boot ROM |
| Dec 9 | OWL boots from board ROM; **OWSC 1.0** (decision 44) |
| Dec 10 | **OWL 85 1.0** (decisions 45-55); OQ85.exe becomes the one emulator to play on |
| Dec 11 | First synthesis and its pin fixes (decision 56); Platform Contract v1; game saves, bank calls and the interrupt hook |
| Dec 12-16 | OWL 85 1.1 to 1.3, Ten 85's finish (decisions 66-75) |

The long version, with how each step was checked, is in [history/ROADMAP_V3.md](history/ROADMAP_V3.md).
