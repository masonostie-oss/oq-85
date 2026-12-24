# OQ-85 (Ostie Works 1985 8-bit SoC)

Ground-up 8-bit load/store RISC system-on-chip for the Ostie Works Pocket 85 and Station 85: the OQ-CORE8 CPU, a unified 64 KB memory bus, OQ-DMA, OQ-PPU (video), OQ-PSG (sound), OQ-LINK (two pads and serial link), a SYS block (ID, capabilities, IRQ cause), a timer and an 8x8 multiplier with a 24-bit MAC accumulator. It is the base for OWOS / OWL Nano-8 and the first Ostie Works chip.

**Status (REV3 frozen 2026-12-06):** REV3 package 1 is built and verified on RTL and emulator. The first real program, the card game **Ten 85**, is in progress (rules frozen, reference engine and test vectors done, compiler extended, random numbers running in OWSC; the static table screen is drawn; the rules engine runs in OWSC and matches the host engine; next, engine and screen together and the first playable round). **2026-12-06: Ten 85 runs on the RTL.** The testbench loads a cart image, and the table picture and 20 turns of watch mode (the OWSC rules engine and four bots) run on the Verilator model of the whole chip with tiles fetched from the cart window: the trace equals the emulator's cycle for cycle and the frame equals both the emulator's and an independent Python picture, 0 of 80,000 pixels different (`tests/test_ten85_rtl.py`, `docs/images/ten85_table_rtl.png`). **2026-12-06: the hardware demo runs** (`demos/hwdemo/`): all 32 sprites with the 8-per-line limit and overflow, a raster split with both scroll registers, DMA every frame (also into the palette inside a horizontal blank), palette cycling and a mid-screen palette change, all four sound channels and the pad; 48 frames with a scripted pad are identical on the RTL and the emulator and equal an independent model (`tests/test_hwdemo.py`). **2026-12-06: REV3 packages 2 and 3 are built** on the RTL and the emulator: second pad and 16-bit pad scan, timer, multiplier with MAC accumulate and ACC_SAT, sprite edge wrap, four palette banks with sprite palette select, the tile attribute map, an opt-in hblank LYC and an overflow-line register (`docs/history/REV3_PACKAGE23_NOTES.md`). **2026-12-06: the Platform Contract board runs** (W6): the mapper with its two 8 KB slots, the side and top cards, device RAM and the clock chip on the emulator and as RTL beside the chip, the card and `.owp` formats with the launch sequence, and two chips on the link cable with slave mode and the contract's link protocol, all identical on the RTL and the emulator (`docs/MAPPER_CARD_LINK.md`). The pre-freeze audit is `docs/history/REV3_FREEZE_AUDIT.md`; its two chip fixes are applied (decisions 37 and 38). **2026-12-06: REV3 is frozen** (decision 39); `docs/SOC_MAP.html` shows the frozen chip. **2026-12-06: the OWOS 85 boot ROM runs** (`owl/`): the self-test (RAM, system ROM checksum, mapper, clock chip settings, cards, board ROM), its error screens and beep codes, and the hand-off to OWL in board ROM in 201 ms, identical on the RTL and the emulator (`owl/BOOT.md`, `tests/test_boot.py`). **2026-12-09: OWL boots from board ROM** (the thin slice, gate A): the logo and chime, the boot decision and a bare launcher (Drives, Notebook, Utilities, Time / Listen, Arcade, Spaces, Settings) whose Arcade icon starts Ten 85 from board ROM, through the system ROM's new `sys_launch`; identical on the RTL and the emulator (`owl/owl.owsc`, `tools/build_owl.py`, `tests/test_owl.py`; run it in OQ85.exe). **2026-12-09: OWSC 1.0, grammar frozen** (gate B): operator precedence, 16-bit and signed numbers, multiply and divide, pointers and strings, structs, big arrays, `for` loops, forward calls, `extern` calls into the system ROM, modules (`docs/OWSC_REFERENCE.md`, `tests/test_owsc.py`). **2026-12-10: OWL 85 v1** (gate C): first-run setup with PopPol as the guide, memory card format and repair, profiles, the System screen and its tests, the Tray, Spaces (the diary and saved bundles), Settings, Ask PopPol, and places kept across a power-off (the system ROM's new `save_place`, `load_place`, `diary_log` and `card_io`); OWL is now a resident core plus pages swapped into slot B, identical on the RTL and the emulator (`owl/BOOT.md`, `tests/test_owl.py`). **2026-12-10: one emulator to play on:** OQ85.exe (the fast C core); the Python model is kept only as the reference the tests check against. The compiler's new peephole pass (`--opt`) makes OWL about 16% smaller, the board ROM is 256 KB, and Ten 85 is a game cart, no longer built into OWL: Arcade plays whatever cart is in (decision 48). **2026-12-10: OWL 85 1.0** (decisions 49-55): Drives, Notebook, Utilities, Time / Listen, Arcade, Cart, Settings all work; songs play on behind the other apps; games keep their best scores; Arcade installs a cart's game on the memory card (128 KB); the OWL button held leaves any program; the kit lives in the system ROM, which has about 4.4 KB free. **The Platform Contract v1** (`docs/PLATFORM_CONTRACT.md`) is what a program can count on, written from the code. New to the language? `docs/OWSC_GUIDE.md` is a beginner's guide. See `docs/ROADMAP.md`.

## The machine
| | |
|---|---|
| CPU | OQ-CORE8, 8 MHz, 16-bit fixed-width instructions, 3 to 6 cycles each |
| Memory map | RAM `$0000-$7FFF`, MMIO `$8000-$80FF`, cartridge window `$8100-$BFFF`, system ROM `$C000-$FFFF` |
| Screen | 400x200, 4 bits per pixel, 60 Hz; 4 palette banks of 16; tile attribute map (flips, bank, priority, 512 tiles); 32 sprites, 8 per scanline; one screen for the whole family |
| Sound | 4-channel PSG (2 pulse, wave, noise) |
| DMA | copy 1 byte per 2 cycles (4 MB/s), fill 1 byte per cycle |
| Pins | 53 (with the second pad data line) of the 56-pin chip-on-board ring |

`spec/oq85_spec.json` is the single source of numbers: it generates the RTL headers, the assembler tables and the emulator constants (`tools/gen_spec.py`, `tools/oq85_spec_gen.py`).

## Layout
| Folder | What |
|---|---|
| `rtl/` | SystemVerilog: core, PPU, PSG, DMA, link/pad, SYS block, timer, multiplier, top level; `rtl/board/` the board chips beside it (mapper, clock chip) |
| `sim/` | Verilator testbenches and the golden frame (`golden_station.ppm`) |
| `asm/` | OWFC assembler (`owfc.py`), hand-written `.owfc` programs, `parity/` ROMs (`parity/pages/`: board ROM pages), `link/` two-chip ROM pairs |
| `emu/` | cycle-exact Python emulator of the RTL; `oq85_board.py` the board (mapper, cards, clock chip) |
| `lang/` | OWSC compiler (`owsc.py`), the starter kit (`oq85_kit.owsc`, with `kit_demo.owsc`) and `.owsc` programs |
| `tools/` | spec generators, trace diff, parity suite, mutation tests, toolchain tests |
| `demos/hwdemo/` | the hardware demo: art generator, `hwdemo.owsc`, the sprite-edge probe, findings for REV3 |
| `owl/` | OWOS 85 (OWL Nano-8): `sysrom/` the system ROM (boot, self-test, errors, jump table, card routines), `owl.owsc` OWL's resident core (launcher), `ov/` its pages (boot, setup, profile, card, System, Drives, Settings, Tray, tests, Ask, Notebook, Time, Utilities, Listen, Arcade), `kit/` the kit in the system ROM, `songs/` the built-in songs, `lib/` and `abi/` shared code, `BOOT.md` |
| `app/` | OQ85.exe, the desktop app: the window, keys, the memory card file and saves (`oq85_app.py`), the debug helper (F9), its ROM build and checks, the Windows build; the fast C core is `emu/fast/` (`emu/oq85_fast.py`, `tools/build_fast.py`) |
| `games/ten85/` | Ten 85: rules, reference engine, test vectors, `engine/` (rules engine in OWSC), `art/` (tile generator), `ui/` (table screen) |
| `docs/` | roadmap, decisions, workflow, change lists |
| `scripts/` | `run_tests.sh`, the one-command check |

## Run the checks
Needs Python 3 and Verilator (tested with 5.x). From this folder:

    bash scripts/run_tests.sh

It generates the headers, lints the whole chip strictly, runs the CPU, peripheral, full-chip and PPU testbenches, the toolchain unit tests, then **parity**: every ROM in `asm/parity/` runs on the RTL and on the emulator and the cycle-by-cycle traces must match. Expect `34/34 runs with zero trace differences`, `0 / 80000 pixels differ` and `ALL PASS` for Ten 85 on the RTL, the hardware demo, the board and the link, then the boot ROM and OWL checks. Measured 2026-12-11 on a busy 4-core machine: parity about 75 s, the whole script about 24 minutes.

Smaller pieces:

    python3 tools/build_fast.py && python3 tests/test_fast.py   # the fast C core (OQ85.exe) vs the reference emulator, cycle for cycle, on every ROM the repo makes (--quick: a shorter run)
    python3 app/build_roms.py && python3 app/test_app.py         # OQ85.exe's app layer: same frames as the emulator, boot reaches OQ System
    python3 tests/test_toolchain.py          # assembler, emulator cycle table, compiler (no Verilator)
    python3 tools/parity_suite.py            # parity only
    python3 tests/test_ten85_rtl.py          # Ten 85 on the RTL: table picture, 20 turns of watch mode and a round of play mode with a scripted pad, vs the emulator and the screen model (about 1 min)
    python3 tools/parity.py build/table.img --base 0xA000 --cycles 533800 --frame t.ppm   # any image on RTL vs emulator; bytes in $8100-$BFFF go to the cart window
    python3 tools/parity.py prog.img --padseq pad.txt --framedir frames/                  # scripted pad ("cycle byte" lines) on both sides, every RTL frame saved
    python3 tests/test_hwdemo.py             # the hardware demo: 48 frames with a scripted pad, RTL vs emulator vs an independent model (about 1 min)
    python3 tools/build_hwdemo.py            # build/hwdemo.img; play it: drag it onto OQ85.exe
    python3 tests/test_rev3.py               # REV3 packages 2 and 3 in the emulator vs the spec: timer, multiplier, two pads, palette banks, attribute map (seconds)
    python3 tests/test_board.py              # the Platform Contract board: card/.owp formats, mapper vs a reference, clock chip vs the calendar, ROMs 23-25 on RTL and emulator (about 30 s)
    python3 tests/test_link.py               # two chips on the link cable: slave mode, the contract's link protocol, the link speed (about 30 s)
    python3 tools/parity.py rom.owfc --board station                                    # any ROM on the board (mapper, cards, clock chip) on RTL vs emulator
    python3 tools/link2.py host.owfc device.owfc --cycles 200000                         # two ROMs on two linked chips, RTL vs two emulators
    python3 tools/owp.py check game.owp      # card and .owp headers and every checksum
    python3 tools/build_sysrom.py            # the OWOS 85 system ROM: build/sysrom.bin with its checksum, and the space used
    python3 tests/test_boot.py               # the boot ROM: every boot path and every error, emulator and RTL (about 6 minutes; --quick for the emulator only)
    python3 tests/test_owl.py                # OWL 85: card routines, setup, boot decisions, launcher and pages, places, RTL = emulator (--quick for the emulator only)
    python3 tools/mutate_emu.py              # break the emulator on purpose, one change at a time; the suite must notice (slow: re-runs parity per change, tens of minutes)
    python3 games/ten85/ten85_host.py selftest
    python3 tools/ten85_harness.py           # the OWSC rules engine on the emulator vs the host engine's frozen vectors (about 15 s)
    python3 tools/ten85_harness.py fuzz 300  # 300 fresh random rounds and 30 matches against the host engine (about 2 min)
    python3 tools/mutate_ten85.py            # break the engine on purpose, 18 ways; the vectors must notice every one (about 5 min)
    python3 tests/test_ten85_screen.py       # builds the Ten 85 table screen, runs it on the emulator, checks the frame pixel for pixel
    python3 tests/test_ten85_watch.py        # watch mode: four bots play on the screen; state, tile map and frame vs the host engine and the screen model (about 30 s; `all` for more, about 2 min)
    python3 tools/build_ten85.py watch       # build/watch.img: the bots playing a whole match (see games/ten85/SCREEN.md)
    python3 tools/ten85_gif.py out.gif       # record watch mode as an animated GIF (needs pillow)

## Write and run a program
    python3 asm/owfc.py asm/hello_oq85.owfc -o hello.bin       # assemble OWFC
    python3 lang/owsc.py lang/counter_demo.owsc --bin -o c.bin   # compile OWSC to a ROM
    python3 emu/oq85_emu.py hello.bin --frames 2                 # run it in the reference emulator (tests); to watch it, drag hello.bin onto OQ85.exe

(`python3 emu/oq85_emu.py -h` lists the options.) `*.bin` and `*.bmp` outputs are not committed.

## What "verified" means here
Parity proves the emulator behaves exactly like the RTL. It does not prove the RTL is the right design. Status words used in the docs: **LOCKED** (decided), **PAPER-OK** (checked on paper and against the RTL), **MEASURED** (ran in RTL or emulator), **VERIFIED** (FPGA or silicon). Nothing is VERIFIED yet.

## Docs
- `docs/ROADMAP.md` where we are and what is next
- `docs/OWSC_REFERENCE.md` the OWSC 1.0 language and its frozen grammar (`tools/owsc_port_check.py` checks a 0.x program)
- `docs/DECISIONS.md` locked decisions, the multiplier spec, the RTL audit, open items
- `docs/PLATFORM_CONTRACT.md` **the Platform Contract v1**: what a program can count on (memory map, system calls, cards, launch and leaving, controls, link)
- `docs/MAPPER_CARD_LINK.md` the board (mapper, cards, clock chip) and the link port with two chips
- `docs/history/REV3_FREEZE_AUDIT.md` the pre-freeze audit (REV3 frozen 2026-12-06)
- `docs/SOC_MAP.html` the chip on one page (regenerate with `python3 tools/gen_soc_map.py`)
- `docs/WORKFLOW.md` how to apply an update and push to GitHub
- `docs/history/REV3_CHANGELIST.md`, `docs/history/REV3_PACKAGE1_NOTES.md`, `docs/history/PHASE2_NOTES.md` build notes (the change list is partly superseded; see its banner)
- `games/ten85/TEN85_RULES.md` the frozen Ten 85 rules

The larger design documents (OWL Nano-8, PopPol, Station/Pocket, games, store, Studio) live in the Claude project "oq 85 soc", not in this repo.
