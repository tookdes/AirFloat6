#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
export THEOS=${THEOS:-/Volumes/Optane/theos}
OUT="$ROOT/build/ap2-probe-validation"
mkdir -p "$OUT"
make -C "$ROOT/Diagnostics/AP2Probe" package FINALPACKAGE=1 >"$OUT/build.log" 2>&1 || {
    tail -60 "$OUT/build.log"; exit 1;
}
BIN="$ROOT/Diagnostics/AP2Probe/.theos/obj/armv7/airfloat-ap2-probe"
file "$BIN" | tee "$OUT/file.txt"
otool -L "$BIN" >"$OUT/dependencies.txt"
otool -l "$BIN" >"$OUT/load-commands.txt"
nm -u "$BIN" >"$OUT/undefined-symbols.txt"
file "$BIN" | grep -q arm_v7
grep -A4 LC_VERSION_MIN_IPHONEOS "$OUT/load-commands.txt" | grep -q 'version 6.0'
if grep -Eq '/opt/|/usr/local/|@rpath|Simulator' "$OUT/dependencies.txt"; then
    echo 'Unexpected non-device runtime dependency'; exit 1
fi
if grep -Eq '(_clock_gettime|_clock_gettime_nsec_np|___atomic_|___chkstk_darwin)' "$OUT/undefined-symbols.txt"; then
    echo 'Unexpected modern clock / atomic / stack dependency'; exit 1
fi
python3 "$ROOT/scripts/ap2/validate_package.py" \
  "$ROOT/Diagnostics/AP2Probe/packages/com.tren.airfloat.ap2-probe_0.1.0_iphoneos-arm.deb" >"$OUT/package.json"
echo 'PASS: ARMv7, iOS 6.0 minimum, dependency/symbol audit, diagnostic-only .deb payload'
echo "Build warnings remain in $OUT/build.log; a successful build is NOT a device pass."
