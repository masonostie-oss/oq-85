#!/usr/bin/env bash
# OQ-85 synthesis: design checks, gate count, area on GF180MCU and a timing estimate.
#   scripts/synth/synth.sh           everything (fetches the GF180 cell library on first run)
#   scripts/synth/synth.sh --no-pdk  checks and generic gate count only, no download
# Results go to build/synth/. Needs Yosys 0.40 or newer (apt's 0.33 cannot parse the RTL):
#   pip install yowasp-yosys     (gives yowasp-yosys; ABC comes from a yosys-abc on PATH, e.g. apt's yosys)
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=build/synth
mkdir -p "$OUT"
if [ -z "${YOSYS:-}" ]; then
  if command -v yowasp-yosys >/dev/null; then YOSYS=yowasp-yosys; else YOSYS=yosys; fi
fi
ABC=${ABC:-yosys-abc}
ver=$($YOSYS -V | sed -n 's/^Yosys 0\.\([0-9]*\).*/\1/p')
if [ -z "$ver" ] || [ "$ver" -lt 40 ]; then echo "need Yosys 0.40 or newer, found: $($YOSYS -V)"; exit 1; fi

echo "== design checks and generic gate count"
$YOSYS -q -l "$OUT/check.log" -s scripts/synth/check.ys
awk '/Count including submodules/{t=1} t&&/ cells$/{c=$1} t&&/\$_.*DFF/{f+=$1} END{printf "generic cells: %d, of them flops: %d\n", c, f}' "$OUT/generic_stat.txt"
echo "check: $(grep -c 'Found and reported 0 problems' "$OUT/check.txt") (1 = clean), no latches"
[ "${1:-}" = "--no-pdk" ] && exit 0

[ -f "$OUT/lib/gf180_ss_125C_3v00.lib" ] || scripts/synth/get_gf180_lib.sh "$OUT/lib"

echo "== area per block (typical corner)"
$YOSYS -q -l "$OUT/blocks.log" -s scripts/synth/map_blocks.ys

for corner in tt_025C_5v00; do          # cell areas are the same at every corner
  echo "== whole chip mapped flat, $corner"
  lib=$OUT/lib/gf180_$corner.lib
  $YOSYS -q -l "$OUT/map_$corner.log" -p "script scripts/synth/read_rtl.ys; synth -top oq_top -flatten; \
    dfflibmap -liberty $lib; abc -liberty $lib -D 31250; opt_clean; \
    tee -o $OUT/chip_area_$corner.txt stat -liberty $lib"
  grep -i "chip area" "$OUT/chip_area_$corner.txt" | tail -n 1
done

echo "== timing estimate"
$YOSYS -q -l "$OUT/timing_blif.log" -s scripts/synth/timing_blif.ys
python3 scripts/synth/timing.py --abc "$ABC" --corners tt_025C_5v00,ss_125C_4v50,tt_025C_3v30,ss_125C_3v00
