#!/bin/bash
# Run a VPC Configuration Tool version with the hidlog shim, recording every
# feature report (bytes included) on /dev/hidraw*.
#   Usage: capture-hid.sh <version|latest> <label>
set -e
here="$(cd "$(dirname "$0")" && pwd)"
v="${1:-20260105}"; label="${2:-session}"
prefix="$HOME/.wine-virpil-$v"; [ "$v" = latest ] && prefix="$HOME/.wine-virpil"
out="$here/../analysis/capture/$(date +%Y%m%d-%H%M%S)-$v-$label.hidlog"
export WINEPREFIX="$prefix" WINEDEBUG=-all
wineserver -k 2>/dev/null || true
: > "$out"
echo "Logging to $out"
cd "$prefix/drive_c/Program Files (x86)/VPC Software Suite"
VPC_HIDLOG="$out" LD_PRELOAD="$here/hidlog/hidlog.so" wine VPC_JOY_SETUP.exe
wineserver -w
echo "Captured $(wc -l < "$out") feature reports"
