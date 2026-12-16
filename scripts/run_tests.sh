#!/usr/bin/env bash
# Run from the repo root (the OQ-85 folder):  bash scripts/run_tests.sh
set -e
# A failing check stops the run: each test exits non-zero on a failure, and pipefail keeps that through the grep that trims its output.
set -o pipefail
RTL="rtl/oq85_pkg.sv rtl/oq_core8.sv rtl/oq_ppu.sv rtl/oq_psg.sv rtl/oq_dma.sv rtl/oq_io_link.sv rtl/oq_sys.sv rtl/oq_timer.sv rtl/oq_mul.sv rtl/oq_top.sv"
# Testbench-only relaxed warnings. The RTL itself is linted strictly below (-Wall, no -Wno-WIDTH).
TBW="--binary --timing -Wno-fatal -Wno-WIDTH -Wno-CASEINCOMPLETE -Wno-UNUSED -Wno-UNOPTFLAT -Wno-MULTIDRIVEN -Wno-BLKSEQ -Wno-INITIALDLY -Wno-PINMISSING -Wno-LATCH -Irtl -Isim"
run() { # name top params files...
  local n=$1 top=$2 par=$3; shift 3
  rm -rf sim/obj_$n; verilator $TBW $par --top-module $top -Mdir sim/obj_$n "$@" >/dev/null 2>&1
  ./sim/obj_$n/V$top | grep -E "FAIL|checks|PASSED|info:"
}

echo "--- generate"; python3 tools/gen_spec.py; python3 tools/gen_cycles_svh.py; python3 tools/mk_smoke_rom.py
echo "--- SoC map page matches the spec"; python3 tools/gen_soc_map.py --check
echo "--- system ROM font matches its generator"; python3 tools/gen_sysfont.py --check
echo "--- strict lint (-Wall, whole chip)"
verilator --lint-only -Wall --top-module oq_top -Irtl $RTL && echo "lint clean"
echo "--- strict lint, board chips (mapper, clock chip)"
verilator --lint-only -Wall --top-module oq_mapper rtl/board/oq_mapper.sv && verilator --lint-only -Wall --top-module oq_rtc rtl/board/oq_rtc.sv && echo "board lint clean"

echo "--- CPU, ce every clock";    run core1 tb_core8  ""            rtl/oq85_pkg.sv rtl/oq_core8.sv sim/tb_core8.sv
echo "--- CPU, ce every 4th clock"; run core4 tb_core8  "-GCE_DIV=4"  rtl/oq85_pkg.sv rtl/oq_core8.sv sim/tb_core8.sv
echo "--- DMA / PSG / LINK+PAD / SYS / TIMER / MUL";        run per1  tb_periph ""           rtl/oq85_pkg.sv rtl/oq_dma.sv rtl/oq_psg.sv rtl/oq_io_link.sv rtl/oq_sys.sv rtl/oq_timer.sv rtl/oq_mul.sv sim/tb_periph.sv
echo "--- DMA / PSG / LINK+PAD / SYS / TIMER / MUL, ce every 4th clock"; run per4 tb_periph "-GCE_DIV=4" rtl/oq85_pkg.sv rtl/oq_dma.sv rtl/oq_psg.sv rtl/oq_io_link.sv rtl/oq_sys.sv rtl/oq_timer.sv rtl/oq_mul.sv sim/tb_periph.sv
echo "--- FULL CHIP (400x200 golden frame)"; run top tb_top "" $RTL sim/tb_top.sv
echo "--- PPU pixel dump (standalone)"; run ppu tb_ppu_dump "" rtl/oq85_pkg.sv rtl/oq_ppu.sv sim/tb_ppu_dump.sv

echo "--- fast core (OQ85.exe's C core) built and run against the reference emulator on every ROM the repo makes: every parity ROM, the system ROM and OWL on both boards, the Ten 85 cart, Ten 85 and the demo on the bare chip; traces identical"
python3 tools/build_fast.py; python3 tools/test_fast.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- OQ85.exe's app layer: its shipped ROMs built, the same frames as the emulator, cards and saves written back, the self-test hashes"
python3 app/build_roms.py >/dev/null; python3 app/test_app.py | grep -E "FAIL|ALL PASS"

echo "--- toolchain unit tests (assembler rules, emulator cycle table, owsc)"
python3 tools/test_toolchain.py | grep -E "FAIL|PASSED|FAILED"
echo "--- Ten 85 rules engine in OWSC vs the host engine (frozen vectors)"
python3 tools/ten85_harness.py | grep -E "FAIL|MATCH|FAILED"
echo "--- Ten 85 table screen (emulator frame vs independent Python drawing)"
python3 tools/test_ten85_screen.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Ten 85 watch mode (bots playing on the screen vs the host engine and the screen model)"
python3 tools/test_ten85_watch.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Ten 85 play mode (a whole match played with the pad vs the host engine and the screen model)"
python3 tools/test_ten85_play.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Ten 85 game cart on the board with OWL (save chip, Continue, stats, table colors, volume, OWL button mid-turn, side slot)"
python3 tools/test_ten85_cart.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Jumper 85 greybox cart on the board with OWL (title, saves at checkpoints, Continue, a bot plays the whole level, a death, OWL button mid-play, volume)"
python3 tools/test_jumper85.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Ten 85 sound (every note and jingle rendered by the emulator PSG and measured)"
python3 tools/test_ten85_sound.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- REV3 packages 2 and 3 in the emulator vs the spec (timer, multiplier vs MulEmulator, two-pad scan)"
python3 tools/test_rev3.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- generate parity ROMs"; python3 tools/mk_parity_roms.py
echo "--- PARITY: every ROM in asm/parity on RTL and emulator, trace diff"
python3 tools/parity_suite.py | grep -E "FAIL|zero trace"
echo "--- Ten 85 on the RTL: the table picture, 20 turns of watch mode and play mode with a scripted pad, cart image loaded, vs the emulator and the screen model"
python3 tools/test_ten85_rtl.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Hardware demo: 48 frames with a scripted pad on the RTL and the emulator vs an independent model (picture, raster timing, DMA, sound); starter kit; sprite edges"
python3 tools/test_hwdemo.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Board (Platform Contract): formats, the emulator's mapper vs a reference, the clock chip vs the calendar, ROMs 23-25 on RTL and emulator"
python3 tools/test_board.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- Link with two chips: slave mode on RTL and emulator, the contract's link protocol (Station host, Pocket controller)"
python3 tools/test_link.py | grep -E "FAIL|ALL PASS|FAILED|info:"
echo "--- OWOS 85 system ROM: every boot path and every error (E1-E4, E9) on the emulator; the good boot, E2, E3 and E4 on the RTL"
python3 tools/test_boot.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- OWL 85 v1: the system ROM card routines, first-run setup, every boot decision, the launcher and every page, places across a power-off; RTL = emulator"
python3 tools/test_owl.py | grep -E "FAIL|ALL PASS|FAILED"
echo "--- OWSC 1.0 language (every operator at every width vs Python, pointers, structs, modules, port check of every program, last so that the generated files exist)"
python3 tools/test_owsc.py | grep -E "FAIL|ALL PASS|failure"
echo "--- OWSC 1.0 language again, every program through the peephole pass (owsc --opt)"
python3 tools/test_owsc.py --opt | grep -E "FAIL|ALL PASS|failure"
echo "=== ALL SUITES PASSED"
