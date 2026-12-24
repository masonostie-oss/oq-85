# Status log, 2026-12-04 to 2026-12-10

This was the README's status paragraph until 2026-12-24, kept word for word (only the file paths follow the folders as
they are now, and the entries are on lines of their own). For today's state see `../ROADMAP.md`.

**Status (REV3 frozen 2026-12-06):** REV3 package 1 is built and verified on RTL and emulator. The first real program, the card game **Ten 85**, is in progress (rules frozen, reference engine and test vectors done, compiler extended, random numbers running in OWSC; the static table screen is drawn; the rules engine runs in OWSC and matches the host engine; next, engine and screen together and the first playable round).

**2026-12-06: Ten 85 runs on the RTL.** The testbench loads a cart image, and the table picture and 20 turns of watch mode (the OWSC rules engine and four bots) run on the Verilator model of the whole chip with tiles fetched from the cart window: the trace equals the emulator's cycle for cycle and the frame equals both the emulator's and an independent Python picture, 0 of 80,000 pixels different (`tests/test_ten85_rtl.py`, `docs/images/ten85_table_rtl.png`).

**2026-12-06: the hardware demo runs** (`demos/hwdemo/`): all 32 sprites with the 8-per-line limit and overflow, a raster split with both scroll registers, DMA every frame (also into the palette inside a horizontal blank), palette cycling and a mid-screen palette change, all four sound channels and the pad; 48 frames with a scripted pad are identical on the RTL and the emulator and equal an independent model (`tests/test_hwdemo.py`).

**2026-12-06: REV3 packages 2 and 3 are built** on the RTL and the emulator: second pad and 16-bit pad scan, timer, multiplier with MAC accumulate and ACC_SAT, sprite edge wrap, four palette banks with sprite palette select, the tile attribute map, an opt-in hblank LYC and an overflow-line register (`docs/history/REV3_PACKAGE23_NOTES.md`).

**2026-12-06: the Platform Contract board runs** (W6): the mapper with its two 8 KB slots, the side and top cards, device RAM and the clock chip on the emulator and as RTL beside the chip, the card and `.owp` formats with the launch sequence, and two chips on the link cable with slave mode and the contract's link protocol, all identical on the RTL and the emulator (`docs/MAPPER_CARD_LINK.md`). The pre-freeze audit is `docs/history/REV3_FREEZE_AUDIT.md`; its two chip fixes are applied (decisions 37 and 38).

**2026-12-06: REV3 is frozen** (decision 39); `docs/SOC_MAP.html` shows the frozen chip.

**2026-12-06: the OWOS 85 boot ROM runs** (`owl/`): the self-test (RAM, system ROM checksum, mapper, clock chip settings, cards, board ROM), its error screens and beep codes, and the hand-off to OWL in board ROM in 201 ms, identical on the RTL and the emulator (`owl/BOOT.md`, `tests/test_boot.py`).

**2026-12-09: OWL boots from board ROM** (the thin slice, gate A): the logo and chime, the boot decision and a bare launcher (Drives, Notebook, Utilities, Time / Listen, Arcade, Spaces, Settings) whose Arcade icon starts Ten 85 from board ROM, through the system ROM's new `sys_launch`; identical on the RTL and the emulator (`owl/owl.owsc`, `tools/build_owl.py`, `tests/test_owl.py`; run it in OQ85.exe).

**2026-12-09: OWSC 1.0, grammar frozen** (gate B): operator precedence, 16-bit and signed numbers, multiply and divide, pointers and strings, structs, big arrays, `for` loops, forward calls, `extern` calls into the system ROM, modules (`docs/OWSC_REFERENCE.md`, `tests/test_owsc.py`).

**2026-12-10: OWL 85 v1** (gate C): first-run setup with PopPol as the guide, memory card format and repair, profiles, the System screen and its tests, the Tray, Spaces (the diary and saved bundles), Settings, Ask PopPol, and places kept across a power-off (the system ROM's new `save_place`, `load_place`, `diary_log` and `card_io`); OWL is now a resident core plus pages swapped into slot B, identical on the RTL and the emulator (`owl/BOOT.md`, `tests/test_owl.py`).

**2026-12-10: one emulator to play on:** OQ85.exe (the fast C core); the Python model is kept only as the reference the tests check against. The compiler's new peephole pass (`--opt`) makes OWL about 16% smaller, the board ROM is 256 KB, and Ten 85 is a game cart, no longer built into OWL: Arcade plays whatever cart is in (decision 48).

**2026-12-10: OWL 85 1.0** (decisions 49-55): Drives, Notebook, Utilities, Time / Listen, Arcade, Cart, Settings all work; songs play on behind the other apps; games keep their best scores; Arcade installs a cart's game on the memory card (128 KB); the OWL button held leaves any program; the kit lives in the system ROM, which has about 4.4 KB free. **The Platform Contract v1** (`docs/PLATFORM_CONTRACT.md`) is what a program can count on, written from the code. New to the language? `docs/OWSC_GUIDE.md` is a beginner's guide. See `docs/ROADMAP.md`.
