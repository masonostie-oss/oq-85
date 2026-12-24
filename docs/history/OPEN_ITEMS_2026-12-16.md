# Open items and map notes as they stood in mid-December 2026

Taken word for word from two documents when they were brought up to date on 2026-12-24 (only file paths follow the
folders as they are now). For today's list see `../ROADMAP.md` and section 6 of `../DECISIONS.md`.

# From DECISIONS.md, section 6 (2026-12-17)

**Next: the OQ 85 finish plan (Mason approved it 2026-12-16, https://claude.ai/artifact/84TBUbLfjnXRjsSwu23usa; decisions 82-83).** One step at a time, games paused, Mason says yes before each merge or push. 1 OWL 85 1.4, the home computer pass (**done**, decision 82). 2 Ten 85 1.1's final test run and zip (**zip delivered**, decision 80). 3 Records tidy (**done**: contract section 13 shelved, `$FFEE` to the mouse, STATUS bit 7 / header `$8B` bit 7 / boot info `$0234-$0237` reserved, roadmap, this list, `app/README.md`, the bible pass). 4 Platform Contract v2 (**done**, decision 84: system ROM 0.9 checks the contract version, screen and SYS_CAPS at launch). 5 Chip timing: the colour path fix (0.6 ns short; reopens the freeze as decision 56 did), OpenSTA, GF180 place and route. 6 Board FPGA logic and the Rev A pin file. 7 Board Rev A update: M.2 out, a logic analyzer header and FPGA JTAG (decision 83). 8 Studio 85.exe part 1. 9 Jumper 85 greybox to M3. 10 Studio 85.exe part 2 (Engine 85, the platformer kit). 11 The manual and a quick-start card. 12 Release check and a GitHub release (OQ85.exe stays unsigned). **Hardware:** no purchase until much later; KiCad waits; no OQ-GPU 85 card (decision 83).
**The freeze:** done (decision 39), after the audit in `docs/history/REV3_FREEZE_AUDIT.md` and its two fixes (decisions 37 and 38). The SoC map page shows REV3.
**Tools:** done: hardware demo, RTL run of the table picture, mapper and card model, two-chip link harness with slave-mode parity.
**Phase 5 started:** a first Yosys synthesis of the frozen chip ran on 2026-12-10. Its two fixes (registered video pins, no gated `pad_clk`) reopen the freeze (decision 39), so they wait on draft PR #1 (`rtl/phase5-registered-outputs`) and Mason; the numbers are in that PR.
**Later:** real board (PCBWay); address-hold check and real timing on the board; OQ 90 pin plan.

# From the SoC map (2026-12-16)

Repo `masonostie-oss/oq-85`, main at commit `a979ed5` (Dec 16, OWL 85 1.3). Check counts are from the repo’s own map page; I did not re-run the full suite.

System ROM today (`tools/build_sysrom.py` on main): 3,427 of 16,384 bytes free, jump table 57 of 128 entries (45 kit).

## Status and open items

**Where it stands (Dec 16):** REV3 frozen on Dec 6 (decision 39) and reopened once for the Phase 5 pin fixes (decision 56), which are merged on main. OWL 85 1.3 is on main. RTL and emulator agree on every parity ROM.

The old map’s three open items are all done: link slave parity (two chips on one cable), emulator audio, and cartridge banking (the board mapper).

**Being built now in the oq 85 soc project (not on main yet):**

- OWL home computer pass (OWL 1.4): clipboard (kit entries 81-83), mouse pointer, then link send.
- Ten 85 1.1 last test run, then the Jumper 85 greybox.

**Next for the chip and board (finish plan order):**

1. Fix the 0.6 ns colour path.
2. Timing with OpenSTA and multicycle constraints, then place and route with pads.
3. FPGA build and pin file for the Rev A board; update Rev A for the logic analyzer header and JTAG.
4. Platform Contract v2 to take in the Dec 16 calls.

**Open:**

- Keyboard registers `$FFEA-$FFEB` are in the contract but main’s board model, C core and RTL mapper don’t answer them yet.
- Mouse layout at `$FFEE-$FFEF` is not published yet.
- Contract section 13 (OQ-GPU 85 `CARD_CTRL` at `$FFEE`) needs to be retired.
- OQ85.exe stays unsigned until it is shared.
- Buying hardware waits until much later (Mason, Dec 16).

**Direction (Mason, Dec 16):** OQ 85 matches Windows 1.0 at home jobs; OQ 90 is the full rival. Studio 85.exe is a PC tool only, with no Studio cart.

## Notes: disagreements and unconfirmed

Where the old map, the repo and the notes disagreed, this is what I went with.

| Point | Sources disagree | Went with | Why |
| --- | --- | --- | --- |
| Two machines | old map: Pocket 4 MHz 200 × 100 2bpp, Station 8 MHz 400 × 200 | one chip, 400 × 200, 8 MHz in both | REV3 spec and every RTL file |
| `$FFEE-$FFEF` | Contract section 13: OQ-GPU 85 card control; home computer pass: mouse | mouse | Mason dropped OQ-GPU 85 on Dec 16; layout unconfirmed |
| Keyboard `$FFEA-$FFEB` | Contract and OWL tests have them; main’s board model, C core and RTL don’t | listed as part of the board | decision 67; main is behind the OWL 1.2 work |
| M.2 slot | ROADMAP phase 5 and `tools/oq85_boards.py` still list it for OQ-GPU 85 | no M.2 on OQ 85 | Mason’s Dec 16 call |
| Phase 5 fixes | DECISIONS section 6 says they wait on PR #1 | done | the registered pins are in `oq_ppu.sv` and `oq_io_link.sv` on main |
| System ROM free space | Contract: 4.4 KB (at 1.0); build today: 3,427 B; home pass reports about 2.8 KB | 3,427 B, with the 2.8 KB noted | I built it from main; the home pass is not on main |
| CPU checks | map page 186, ROADMAP 184 | 186 | newer page |

**Not confirmed by me:** the test counts (186 checks, 34 ROMs) come from the repo page, not a fresh run. The Rev A board facts come from the board spec, not the repo. The sub-tick “what happens” row in Bus timing is read from the two-sub-tick memory rule.
