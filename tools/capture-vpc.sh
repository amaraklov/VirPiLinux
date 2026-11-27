#!/bin/bash
# Run a VPC Configuration Tool version under strace, logging hidraw opens and
# ioctls (feature reports) with full buffers.  Usage: capture-vpc.sh <version> <label>
set -e
v="${1:-20260105}"; label="${2:-session}"
prefix="$HOME/.wine-virpil-$v"; [ "$v" = latest ] && prefix="$HOME/.wine-virpil"
out="$(dirname "$0")/../analysis/capture/$(date +%Y%m%d-%H%M%S)-$v-$label.strace"
export WINEPREFIX="$prefix" WINEDEBUG=-all
wineserver -k 2>/dev/null || true
cd "$prefix/drive_c/Program Files (x86)/VPC Software Suite"
echo "Logging to $out"
paths=(); for i in $(seq 0 63); do paths+=(-P "/dev/hidraw$i"); done
exec strace -f -tt -yy -x -s 1024 -e trace=openat,ioctl,close \
     -e signal=none "${paths[@]}" -o "$out" wine VPC_JOY_SETUP.exe
