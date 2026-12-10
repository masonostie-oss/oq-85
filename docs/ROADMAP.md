# OQ 85 roadmap v3 (2026-12-04; REV3 frozen 2026-12-06)

Status words: LOCKED / PAPER-OK / MEASURED / VERIFIED (see `DECISIONS.md`).

## Principle
The hardware list only has to be **frozen before fab** (Phase 5). Until then the RTL can change. Real programs are the only thing that can show the hardware is wrong, so they run **before** the REV3 packages 2 and 3 are built, not after.

## Done
| Phase | What | Evidence |
|---|---|---|
| 0 | Spec lock (`spec/oq85_spec.json` is the single source of numbers) | generates RTL headers, assembler tables, emulator constants |
| 1A / 1B | PPU, CPU, PSG, DMA, link and pad, top level | 184 CPU checks (x2), peripheral checks, full-chip tests, strict lint |
| 2 | Emulator, assembler, compiler; trace parity | MEASURED |
| 2.5a | REV3 package 1: one 400x200 screen, SYS block | 25 of 25 parity runs identical (re-checked 2026-12-04 from a fresh clone of GitHub), 41 of 41 mutations caught (recorded earlier), golden frame 0 of 80,000 pixels differ |
| B2 (part) | Spec audit from the RTL: DMA copy timing, 62.5 ns memory budget, PPU fetch slots and window fetch, register read-back, pins, sprite capacity | `DECISIONS.md` section 4 |
| A4 (part) | Ten 85 rules v1 frozen, reference engine, test vectors | `games/ten85/` |
| Repo | All of the above committed and pushed (`de1697e`); `.gitignore` fixed so hand-written ROM sources are kept | |

**We are here:** Ten 85 build path steps 3 and 4 are being done in the other order: **the static table screen is done** (first picture, `docs/ten85_table_first_picture.png`; drawn by an OWSC program on the emulator, tiles read from the cart window, checked pixel for pixel against an independent Python drawing). **The rules engine in OWSC is done and matches the host engine** (see `games/ten85/ENGINE.md`): all frozen vectors, 300 fresh random rounds and 15 matches, and 18 of 18 deliberate breakages caught. **The compiler's zero-page locals overlay is done**, and **watch mode runs: four bots play a whole match on the table screen** (`games/ten85/SCREEN.md`, `tools/test_ten85_watch.py`; the screen and the engine state match the host engine and an independent screen model pixel for pixel). **Play mode runs: you against three bots with the pad** (a ring cursor, choose the card and the slot, Queens and Kings placed where you choose; `games/ten85/SCREEN.md`, `tools/test_ten85_play.py` plays a whole match against the host engine and the screen model). **OWSC parameter slots are shared by call chain (2026-12-05; play mode uses 12 of 64 bytes), and the repo housekeeping (the `spi` entries, the REV2 headers, the DMA comment) is applied.** **The pacing pass is done** (three beats for each placement, a blinking landing slot, bots 30% quicker, `tools/ten85_play_gif.py` records a true-speed GIF). **The title, setup (2 to 4 players, a level per bot), end screen and rematch are done** (`games/ten85/SCREEN.md`). **Emulator audio, the audio hash in the parity trace, `--wav` and `--png` are done (2026-12-05), and Ten 85 has sound** (a blip when a card goes down, higher for you; a noise tick when a card is turned over; jingles for round over, you win, a bot wins; `games/ten85/ui/sound.owsc`, `tools/test_ten85_sound.py` measures every note). **Ten 85 runs on the RTL (2026-12-06):** `sim/tb_trace.sv` loads a cart image (`+cart`) and writes the frame it put out (`+frame`); `tools/parity.py` sends whatever lands in `$8100-$BFFF` to the cart window; `tools/test_ten85_rtl.py` runs the table picture and 20 turns of watch mode on the RTL and on the emulator: traces identical, frames equal pixel for pixel to the emulator and to the independent screen model, the PPU fetching its tiles from the cart window (`docs/ten85_table_rtl.png`, `docs/ten85_watch_rtl.png`). `scripts/run_tests.sh` ran end to end in the cloud for the first time (Verilator 5.020, about 9 minutes, all green). **The hardware demo runs (2026-12-06, A3):** `demos/hwdemo/hwdemo.owsc` uses all 32 sprites (nine on one line, the ninth dropped and the overflow flag read back; sixteen bouncing over the full width; flips; priority), a raster split (status bar unscrolled, playfield scrolled in both directions round the 512 x 256 map), DMA every frame (shadow sprite table to OAM, palette, and seven palette entries inside the blank of line 151), palette cycling, all four sound channels and the pad. `sim/tb_trace.sv` takes a scripted pad (`+padseq`) and saves every frame (`+framedir`); `tools/test_hwdemo.py` runs 48 frames with pad presses: RTL and emulator traces identical, every frame equal to the emulator's and to an independent model, raster writes inside the blanks, PSG writes equal to the tune. The starter kit is rewritten for the 4bpp screen (`lang/oq85_kit.owsc`, `lang/kit_demo.owsc`). Six findings are listed in `demos/hwdemo/README.md` for the REV3 decision (sprite wrap at the left and top edges, an hblank-timed LYC, sprite-limit data, shared sprite palette, RAM layout for the Platform Contract, 16-bit OWSC arithmetic). Mason decided findings 1-3 (decisions 33, 34). **REV3 packages 2 and 3 are built (2026-12-06, A5)**: see `docs/REV3_PACKAGE23_NOTES.md`. **The mapper, card and link models are built (2026-12-06, A6 and A7)**: see `docs/MAPPER_CARD_LINK.md`; the pre-freeze audit is `docs/REV3_FREEZE_AUDIT.md`. The audit's two chip fixes are applied (decisions 37 and 38) and **REV3 is frozen (2026-12-06, decision 39)**; the SoC map page shows REV3 and is generated from the spec. Next: Jumper 85, Ten 85 v1.

## Track A: build
| Step | What | Notes |
|---|---|---|
| A1 | ~~Phase 3 minimum, driven by Ten 85~~ **done 2026-12-04**, plus `include`, the symbol map and the zero-page locals overlay | `docs/OWSC_REFERENCE.md` |
| A1b | ~~Share OWSC parameter slots~~ **done 2026-12-05** (frame overlay like locals) | play mode 63 -> 12 of 64 bytes |
| A2 | **Tools to see and hear:** frame PNG dump; emulator audio and an audio hash in the parity trace; WAV render **(done 2026-12-05)** | the waveform is compared tick for tick, 26 parity ROMs |
| A3 | ~~**Hardware demo:** scrolling, 8 sprites on a line plus overflow, sound, palette change, tiles drawn from the cart bank~~ **done 2026-12-06** (`demos/hwdemo/`, `tools/test_hwdemo.py`) | findings for REV3 in `demos/hwdemo/README.md` |
| A4 | **Ten 85 v0:** single bank, solo vs bots, no card. Rules and reference engine (done) -> OWSC random numbers (done) -> **static UI (done)** -> **OWSC engine and headless comparison with vectors (done, bots included)** -> **engine + screen together: watch mode (done)** -> **interaction: play mode (done)** -> **pacing and animation (done)** -> **title, setup, rematch (done)** -> **emulator audio (done)** -> **sound (done)** | first real program |
| A5 | ~~**REV3 packages 2 and 3**~~ **done 2026-12-06:** `PAD_STATE2/3/4`, timer, multiplier with MAC accumulate and ACC_SAT, sprite edge wrap, palette banks, attribute map, opt-in hblank LYC, overflow line; 67 of 67 emulator mutations caught. Still to do: the SoC map page | `docs/REV3_PACKAGE23_NOTES.md` |
| A6 | ~~**Mapper and card model** in the emulator and testbench~~ **done 2026-12-06** (W6): mapper, side/top cards, device RAM, clock chip, `.owp` and the launch sequence; parity ROMs 23-25, `tools/test_board.py` | `docs/MAPPER_CARD_LINK.md` |
| A7 | ~~**Link harness** (two emulators) and slave-mode parity~~ **done 2026-12-06** (W6): two chips on the RTL against two emulators in lockstep, the contract's link protocol; `tools/test_link.py` | found the dropped link interrupt (`docs/REV3_FREEZE_AUDIT.md`) |
| A8 | **Ten 85 v1:** palette-banked suits, card saves, second pad, link, party variant, unlocks | needs A5, A6, A7 |
| A9 | ~~**Freeze the OWSC grammar**~~ **done 2026-12-09: OWSC 1.0** (decision 44, gate B); the beginner's guide done 2026-12-10 (`docs/OWSC_GUIDE.md`, `tools/owsc_run.py`); next the code checker | `docs/OWSC_REFERENCE.md` |
| A10 | **PopPol kernel experiment:** ternary and int8 kernels in the emulator | any time after A1 |

## Track B: paper and decisions
| Step | What |
|---|---|
| B1 | **Platform Contract v0, memory model first:** bank-call and copy-from-bank routines, streaming loops run from RAM, itemised 16 KB system-ROM budget; then mapper, card header, readback list, input model, app lifecycle, clipboard |
| B2 | ~~**Spec audit, remaining:** sprite per-line decision, second tile base register, `DMA_CTRL` bit 0~~ **settled at the freeze 2026-12-06:** 8 per line, one tile base, bit 0 reserved (decisions 22, 39) |
| B3 | ~~**Pin plan and freeze**~~ **frozen 2026-12-06 at 53 of 56** on the chip-on-board ring (decision 39); the pin order on the ring is Phase 5 work |

## Later
| Phase | What |
|---|---|
| 4 | OWL Nano-8 (OWOS 85) in stages: boot, launcher, Drives, Arcade, Settings first. **Boot flow approved 2026-12-06 (decision 40); stage 1, the boot ROM (self-test, errors E1-E4 and E9, hand-off to OWL), built and on the RTL (`owl/BOOT.md`). 2026-12-09: the thin OWL slice in board ROM (master plan S1, gate A): logo and chime, the boot decision, a bare launcher in the settled order that starts Ten 85 and the cart (decisions 41-43, `tools/test_owl.py`); what hurt in OWSC is in `docs/OWSC_1_0_NOTES.md`.** OWSC 1.0 (S2, gate B) done 2026-12-09 (decision 44). **2026-12-10: OWL 85 v1 (S3, gate C, decisions 45-47): setup with PopPol, card format and repair, profiles, the System screen, the Tray, Spaces, Settings, Ask, places across a power-off; a resident core plus pages.** Next: the apps behind Drives, Notebook, Time and Listen, Utilities' own apps, more PopPol |
| 4b | Engine v1 extracted from Ten 85 and Jumper 85; Combat 85 and Monster 85 on it; Studio; Royale 85 |
| 5 | FPGA with real SRAM and cards; real synthesis and timing; address-hold check; shuttle (wafer.space, chip-on-board); the board (PCBWay) |

## Decisions recorded
No second tile layer and no extra sprites in REV3 (the PPU fetch budget is full with the attribute map; revisit at OQ 90). Sprite per-line limit is 8 (frozen with REV3; area, not time, is the cost).

## Known gaps
- ~~The Ten 85 table picture has only been drawn by the emulator~~ closed 2026-12-06: the testbench loads a cart image and the table picture and watch mode run on the RTL (`tools/test_ten85_rtl.py`). The testbench cart is a flat read-only 16 KB image unless `+board` (2026-12-06, A6): then the mapper, the cards and device RAM sit behind the window, with banking and saves; card timing (the 62.5 ns budget through a real mapper) waits for Phase 5. The testbench now takes a scripted pad (`+padseq`, 2026-12-06): Ten 85 play mode runs on the RTL too (nine presses over 40 frames, a whole round, traces and frames identical to the emulator; `tools/test_ten85_rtl.py`), and so does the hardware demo.
- Parity proves emulator = RTL, not that the RTL is right: A3 and A4 address this.
- Gate count (about 7,200 gates, 880 flops) is a rough estimate; real synthesis and timing wait for Phase 5.
- ~~Link slave mode is not covered by parity~~ covered 2026-12-06 by the two-chip bench (`tools/test_link.py`). The golden frame is a test card, not a game picture.
- Address hold after the write strobe depends on clock-to-output skew; settle in Phase 5.
- ~~`lang/oq85_kit.owsc` still draws 2-bit tiles~~ rewritten 2026-12-06 as a 4bpp library (`lang/kit_demo.owsc` shows it; checked on the RTL by `tools/test_hwdemo.py`).
- ~~Sprites cannot hang off the left or top edge~~ fixed by R3-8 (decision 33), built 2026-12-06.
- ~~An overflow on line 0 is never reported~~ fixed by decision 38 (2026-12-06).
- `scripts/run_tests.sh` ran end to end in the cloud on 2026-12-06 (Verilator 5.020 from Ubuntu, all green, about 9 minutes).
- RTL housekeeping (the `spi` entries in the spec, the REV2 headers, the DMA comment) was applied 2026-12-05; the SoC map page was rewritten for REV3 at the freeze (2026-12-06, `tools/gen_soc_map.py`).
