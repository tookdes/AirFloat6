#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
OUT="$ROOT/build/ap2-probe-host"
mkdir -p "$OUT"
${CC:-cc} -std=gnu99 -Wall -Wextra -Werror -O2 -pthread \
  -I"$ROOT/Diagnostics/AP2Probe" "$ROOT/Diagnostics/AP2Probe/probe_core.c" \
  "$ROOT/Tests/AP2Probe/test_core.c" -o "$OUT/test-core"
"$OUT/test-core"
python3 "$ROOT/Tests/AP2Probe/test_gate.py"

python3 "$ROOT/Tests/AP2Probe/test_runner.py"
