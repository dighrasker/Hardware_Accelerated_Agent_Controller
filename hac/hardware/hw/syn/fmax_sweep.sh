#!/usr/bin/env bash
# fmax_sweep.sh -- find the fastest clock the design meets, with Design Compiler.
# Run from hac/hardware/hw on CAEN:   make fmax     (or: bash syn/fmax_sweep.sh)
#
# Runs dc_synth.tcl at each period below and reports slack. Fmax = 1 / the
# smallest period with slack >= 0. (A single run also gives an estimate:
# Fmax ~= 1 / (period - slack), but re-synthesizing at that period is the
# number to report, because DC optimizes harder when the target is tighter.)
set -euo pipefail
TOP=${TOP:-hac_core_wrap}
PERIODS=${PERIODS:-"4.0 3.0 2.5 2.0 1.75 1.5 1.25 1.0 0.9 0.8"}
mkdir -p build/syn
RES=build/syn/fmax_${TOP}.txt
: > "$RES"
best=""
for p in $PERIODS; do
  CLK_PERIOD=$p TOP=$TOP dc_shell -f syn/dc_synth.tcl > build/syn/dc_${TOP}_${p}.log 2>&1 || true
  line=$(cat build/syn/dc_${TOP}_${p}/summary.txt 2>/dev/null || echo "period_ns=$p FAILED")
  echo "$line" | tee -a "$RES"
  slack=$(echo "$line" | sed -n 's/.*slack_ns=\([-0-9.e]*\).*/\1/p')
  if [ -n "$slack" ] && awk "BEGIN{exit !($slack >= 0)}"; then best=$p; fi
done
if [ -n "$best" ]; then
  echo "Fmax ($TOP) = $(awk "BEGIN{printf \"%.0f\", 1000/$best}") MHz (period $best ns met)" | tee -a "$RES"
fi
