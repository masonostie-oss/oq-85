# OQ-85

OQ 85 is an 8-bit computer designed from scratch by Ostie Works, as if it had shipped in 1985. This repo holds the whole
machine: the chip (SystemVerilog), a cycle-exact emulator, an assembler and compiler, the operating system OWL 85, the
first game, and OQ85.exe, a Windows app that runs it all.

One chip goes in two machines, the handheld **Pocket 85** and the living-room **Station 85**. They run the same software.

![The OWL 85 launcher](docs/images/owl_launcher.png)

## Try it
Download [OQ85-windows.zip](https://github.com/masonostie-oss/oq-85/raw/windows-app-build/OQ85-windows.zip), unzip it and
run **OQ85.exe**. GitHub rebuilds that zip when a change to the app or its software reaches `main`. The app isn't signed,
so Windows asks before the first run. Keys, memory cards and the rest are in the [app guide](app/README.md).

## Where it stands
| Part | State |
|---|---|
| Chip | REV3, frozen 2026-12-06 and reopened once for the pin fixes of decision 56. Not made in silicon or run on an FPGA yet. One known timing fix is next. |
| System ROM | 0.9, keeps Platform Contract v2 |
| OWL 85 | 1.4: Drives, Notebook, Utilities, Time, Listen, Arcade, Cart, Settings |
| OQ85.exe | 1.4 |
| Ten 85 | 1.1, the first full game |
| Board | Rev A designed on paper; nothing bought or built |

What comes next is in the [roadmap](docs/ROADMAP.md). Every version so far, with how to get an old one back, is in the
[version log](docs/VERSIONS.md).

## The machine
| | |
|---|---|
| CPU | OQ-CORE8, 8 MHz, 16-bit fixed-width instructions, 3 to 6 cycles each |
| Memory map | RAM `$0000-$7FFF`, MMIO `$8000-$80FF`, cartridge window `$8100-$BFFF`, system ROM `$C000-$FFFF` |
| Screen | 400x200, 4 bits per pixel, 60 Hz; 4 palette banks of 16; tile attribute map (flips, bank, priority, 512 tiles); 32 sprites, 8 per scanline |
| Sound | 4-channel PSG (2 pulse, wave, noise) |
| DMA | copy 1 byte per 2 cycles (4 MB/s), fill 1 byte per cycle |
| Helpers | 16-bit timer; 8x8 multiplier with a 24-bit accumulator |
| Pins | 53 of the 56-pin chip-on-board ring |

`spec/oq85_spec.json` is the single source of these numbers. It generates the RTL headers, the assembler tables and the
emulator constants (`tools/gen_spec.py`). The [SoC map](docs/SOC_MAP.md) has every register and opcode.

## What is where
| Folder | What |
|---|---|
| `spec/` | the chip's numbers, in one JSON file |
| `rtl/` | the chip in SystemVerilog; `rtl/board/` is the mapper and clock chip that sit beside it |
| `sim/` | Verilator testbenches and the golden frame |
| `emu/` | the reference emulator in Python, and `emu/fast/`, the C core that OQ85.exe uses |
| `asm/` | the OWFC assembler, and the parity programs that run on both the chip and the emulator |
| `lang/` | the OWSC compiler and its starter kit |
| `owl/` | OWL 85: `sysrom/` the system ROM, `owl.owsc` the core, `ov/` the app pages, `kit/`, `lib/` and `abi/` the shared code |
| `app/` | OQ85.exe |
| `games/ten85/` | Ten 85: rules, engine, screens, art, test vectors |
| `demos/hwdemo/` | a demo that uses every part of the chip |
| `poppol/` | speed tests for PopPol, the planned helper brain |
| `tools/` | builders, generators, card and cart tools, trace comparison |
| `tests/` | the checks, listed in the [tests page](tests/README.md) |
| `scripts/` | `run_tests.sh` runs every check; `synth/` measures the chip's size and speed |
| `docs/` | the documents, listed in the [docs page](docs/README.md) |
| `ARCHIVE/` | the ROMs of every OWL 85 version, and old update zips and notes, kept for history |

## Run the checks
You need Python 3, a C compiler and Verilator 5. From this folder:

    bash scripts/run_tests.sh

A clean run ends with `=== ALL SUITES PASSED` and takes about 25 minutes. GitHub runs the same script on every push.

The main check is **parity**: each test program runs on the chip model and on the emulator, and the two traces have to match
cycle for cycle. That proves the emulator behaves like the chip design. It doesn't prove the design works in silicon.

## Write a program
    python3 lang/owsc.py lang/counter_demo.owsc --bin -o counter.bin   # compile OWSC
    python3 asm/owfc.py asm/hello_oq85.owfc -o hello.bin               # or assemble OWFC

Drag the `.bin` onto OQ85.exe to run it. Start with the [beginner's guide](docs/OWSC_GUIDE.md); what a program can count on
is in the [Platform Contract](docs/PLATFORM_CONTRACT.md).
