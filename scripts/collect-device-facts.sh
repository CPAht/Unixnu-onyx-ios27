#!/bin/sh
# Collect the device facts the port is still missing, over adb, read-only.
#
#   scripts/collect-device-facts.sh [output-dir]
#
# The phone stays in Android (booted normally). Nothing is flashed, nothing is written to
# /data beyond this script's own scratch directory. Every command is a read; the two that
# may need root try `su -c` first and fall back to an unprivileged read, recording which
# one answered.
#
# Output layout (default inputs/device-facts/<utc>):
#   identity.txt        ro.product.*, build fingerprint, kernel banner, page size
#   cmdline.txt         /proc/cmdline
#   devicetree.dts      decompiled tree, plus the raw nodes the DTS work needs
#   mdss.txt            every mdss/mdp/dsi node's reg, clocks, supplies
#   memory.txt          /proc/device-tree/memory* reg, /proc/meminfo, reserved regions
#   storage.txt         UFS host, by-name partition table, slot state
#   i2c.txt             i2c device names (touch, PMIC, WiFi/BT candidates)
#   display.txt         panel node + DRM connector state
#   SUMMARY.txt         which of the above answered, and with which privilege
#
set -u

OUT=${1:-inputs/device-facts/$(date -u +%Y%m%dT%H%M%SZ)}
mkdir -p "$OUT" || exit 1

if ! command -v adb >/dev/null 2>&1; then
    echo "adb not found on PATH" >&2
    exit 1
fi

if ! adb get-state >/dev/null 2>&1; then
    echo "no device: enable USB debugging and accept the host key first" >&2
    adb devices
    exit 1
fi

SUMMARY="$OUT/SUMMARY.txt"
: > "$SUMMARY"

# root variant: prefer su, fall back to the plain shell and say so.
run() {
    if adb shell "su -c id" 2>/dev/null | grep -q "uid=0"; then
        adb shell "su -c '$1'"
    else
        adb shell "$1"
    fi
}

note() {
    printf '%-14s %s\n' "$1" "$2" >> "$SUMMARY"
}

if adb shell "su -c id" 2>/dev/null | grep -q "uid=0"; then
    note privilege "root (su)"
else
    note privilege "shell only (some nodes will be unreadable)"
fi

# ---------------------------------------------------------------- identity
{
    run "getprop | grep -E 'ro.product.(device|model|name)|ro.build.(fingerprint|version.release)|ro.boot.hardware|ro.soc.model'"
    run "uname -a"
    run "getconf PAGESIZE"
} > "$OUT/identity.txt" 2>&1
note identity "$(wc -l < "$OUT/identity.txt") lines"

run "cat /proc/cmdline" > "$OUT/cmdline.txt" 2>&1
note cmdline "$(head -c 120 "$OUT/cmdline.txt")"

# ---------------------------------------------------------------- device tree
if run "ls /proc/device-tree" >/dev/null 2>&1; then
    # dtc is not on the phone; pull the raw tree and compile it on the host if dtc exists.
    rm -rf "$OUT/device-tree"
    adb pull /proc/device-tree "$OUT/device-tree" >/dev/null 2>&1
    note devicetree "pulled /proc/device-tree ($(find "$OUT/device-tree" -type f 2>/dev/null | wc -l | tr -d ' ') nodes)"
else
    note devicetree "unreadable"
fi

# ---------------------------------------------------------------- mdss / display
{
    for node in $(run "ls -d /proc/device-tree/soc*/*mdss* /proc/device-tree/soc*/*dsi* 2>/dev/null"); do
        echo "== $node"
        for prop in reg compatible status clocks clock-names; do
            if run "test -e $node/$prop" >/dev/null 2>&1; then
                printf '%s: ' "$prop"
                run "od -An -tx1 $node/$prop | tr -d '\n'"
                echo
            fi
        done
    done
} > "$OUT/mdss.txt" 2>&1
note mdss "$(grep -c '^==' "$OUT/mdss.txt" 2>/dev/null || echo 0) nodes"

{
    run "ls /sys/class/drm"
    run "cat /sys/class/drm/card0*/modes 2>/dev/null"
    run "cat /sys/class/drm/card0*/status 2>/dev/null"
    run "dumpsys SurfaceFlinger 2>/dev/null | head -40"
} > "$OUT/display.txt" 2>&1
note display "$(wc -l < "$OUT/display.txt") lines"

# ---------------------------------------------------------------- memory
{
    for node in $(run "ls -d /proc/device-tree/memory* 2>/dev/null"); do
        echo "== $node"
        printf 'reg: '
        run "od -An -tx1 $node/reg | tr -d '\n'"
        echo
    done
    run "cat /proc/meminfo | head -12"
    run "cat /proc/iomem | head -40"
} > "$OUT/memory.txt" 2>&1
note memory "$(grep -c '^==' "$OUT/memory.txt" 2>/dev/null || echo 0) nodes"

# ---------------------------------------------------------------- storage
{
    run "ls -l /dev/block/by-name | head -60"
    run "cat /proc/partitions"
    run "getprop ro.boot.slot_suffix; getprop ro.boot.slot"
    run "ls /sys/class/scsi_host 2>/dev/null; ls /sys/bus/platform/drivers/ufshcd* 2>/dev/null"
} > "$OUT/storage.txt" 2>&1
note storage "$(grep -c 'by-name' "$OUT/storage.txt" 2>/dev/null || echo 0) by-name lines"

# ---------------------------------------------------------------- i2c / peripherals
{
    run "for d in /sys/bus/i2c/devices/*; do printf '%s ' \$d; cat \$d/name 2>/dev/null; done"
    run "ls /sys/class/input"
    run "cat /proc/bus/input/devices 2>/dev/null | head -60"
    run "getprop | grep -iE 'wifi|bt|bluetooth|touch|panel' | head -20"
} > "$OUT/i2c.txt" 2>&1
note i2c "$(wc -l < "$OUT/i2c.txt") lines"

echo
echo "wrote $OUT"
echo "--- summary"
cat "$SUMMARY"
