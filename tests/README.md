# Tests

`bash scripts/run_tests.sh` from the top folder runs everything here in order, plus the Verilator testbenches in `sim/`, and
stops at the first failure. GitHub runs it on every push and pull request (`.github/workflows/tests.yml`), split into groups that run at the same time. Expect
`34/34 runs with zero trace differences` from parity and `ALL PASS` from each file below.

| File | Checks |
|---|---|
| `test_toolchain.py` | the assembler, the emulator's cycle table and the compiler |
| `test_owsc.py` | the OWSC 1.0 language, each operator at each width against Python |
| `test_fast.py` | the C core of OQ85.exe against the reference emulator, cycle for cycle |
| `test_rev3.py` | the timer, multiplier, two pads and palette banks against the spec |
| `test_board.py` | card and `.owp` formats, the mapper and the clock chip |
| `test_link.py` | two chips on a link cable |
| `test_boot.py` | each way the system ROM can boot, and each error screen |
| `test_owl.py` | OWL 85: setup, launcher, every page, saves, power-off |
| `test_owl_apps_rtl.py` | OWL's apps on the chip model (several minutes, not in `run_tests.sh`) |
| `test_hwdemo.py` | the hardware demo against an independent model of the picture |
| `test_ten85_*.py` | Ten 85: screens, watch mode, play mode, sound, the cart, and a run on the chip model |

Three more live beside their code: `app/test_app.py`, `poppol/test_poppol_kernels.py` and
`python3 games/ten85/ten85_host.py selftest`. The tools they share (`parity.py`, `parity_suite.py`, `link2.py`,
`ten85_harness.py` and the screen models) are in `tools/`.

## Groups
`bash scripts/run_tests.sh boot owl` runs only those groups. They are `chip`, `parity`, `fast`, `app`, `ten85`, `boot`, `owl` and
`lang`; `--list` prints the jobs GitHub starts, and `fast:2/3` is one of the three shares of `fast`. A new check goes into a
group in the script, and GitHub picks it up from there.

Ten 85 and the boot ROM are tested on the fast C core. Add `--python` to one of those tests to run it on the reference
emulator (`tools/emu_core.py`). `test_fast.py` checks the C core against the reference, so it needs both.

## Running one piece
Times are from a 4-core machine.

    python3 tools/build_fast.py && python3 tests/test_fast.py   # the fast C core (OQ85.exe) vs the reference emulator, cycle for cycle, on every ROM the repo makes (--quick: a shorter run; --part 1/3: a third of it)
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
    python3 tests/test_boot.py               # the boot ROM: every boot path and every error, emulator and RTL (about 2 minutes; --quick for the emulator only)
    python3 tests/test_owl.py                # OWL 85: card routines, setup, boot decisions, launcher and pages, places, RTL = emulator (--quick for the emulator only)
    python3 tools/mutate_emu.py              # break the emulator on purpose, one change at a time; the suite must notice (slow: re-runs parity per change, tens of minutes)
    python3 games/ten85/ten85_host.py selftest
    python3 tools/ten85_harness.py           # the OWSC rules engine on the emulator vs the host engine's frozen vectors (about 1 s)
    python3 tools/ten85_harness.py fuzz 300  # 300 fresh random rounds and 30 matches against the host engine (about 2 min)
    python3 tools/mutate_ten85.py            # break the engine on purpose, 18 ways; the vectors must notice every one (about 5 min)
    python3 tests/test_ten85_screen.py       # builds the Ten 85 table screen, runs it on the emulator, checks the frame pixel for pixel
    python3 tests/test_ten85_watch.py        # watch mode: four bots play on the screen; state, tile map and frame vs the host engine and the screen model (a few seconds; `all` for more)
    python3 tools/build_ten85.py watch       # build/watch.img: the bots playing a whole match (see games/ten85/SCREEN.md)
    python3 tools/ten85_gif.py out.gif       # record watch mode as an animated GIF (needs pillow)
