#!/usr/bin/env bash
# Builds the GF180MCU 7-track 5 V standard-cell liberty files the synthesis flow maps to.
# The open PDK keeps one .lib per cell; this fetches only the corners we use (typical and slow, at a 5 V and at a
# 3.3 V supply) and joins each into one library file.
#   usage: scripts/synth/get_gf180_lib.sh [OUT_DIR]      (default build/synth/lib)
set -euo pipefail
OUT=${1:-build/synth/lib}
REPO=https://github.com/google/globalfoundries-pdk-libs-gf180mcu_fd_sc_mcu7t5v0
REV=43beb45e4d323a76239de436db2df6732e9a689b      # the revision the Phase 5 numbers were taken with
SRC=$OUT/src
mkdir -p "$OUT"
if [ ! -d "$SRC/.git" ]; then
  git clone --filter=blob:none --no-checkout --sparse "$REPO" "$SRC"
  git -C "$SRC" sparse-checkout set --no-cone \
    '/liberty/*tt_025C_5v00.lib' '/liberty/*ss_125C_4v50.lib' '/liberty/*tt_025C_3v30.lib' '/liberty/*ss_125C_3v00.lib' \
    '/cells/*/*__tt_025C_5v00.lib' '/cells/*/*__ss_125C_4v50.lib' '/cells/*/*__tt_025C_3v30.lib' '/cells/*/*__ss_125C_3v00.lib'
  git -C "$SRC" checkout -q "$REV"
fi
for corner in tt_025C_5v00 ss_125C_4v50 tt_025C_3v30 ss_125C_3v00; do
  hdr=$SRC/liberty/gf180mcu_fd_sc_mcu7t5v0__${corner}.lib
  lib=$OUT/gf180_${corner}.lib
  { sed '$d' "$hdr"                      # header without its closing brace
    cat "$SRC"/cells/*/*__"${corner}".lib
    echo "}"; } > "$lib"
  echo "$lib: $(grep -c '^ *cell *(' "$lib") cells"
done
