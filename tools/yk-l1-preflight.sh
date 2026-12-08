#!/bin/sh
# Read-only device checks. Never calls mtd, sysupgrade, flash_erase or fw_setenv.
set -eu
fail() { echo "REFUSED: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail 'Run as root on the OpenWrt device'
command -v jsonfilter >/dev/null || fail 'jsonfilter missing'
board=$(ubus call system board | jsonfilter -e '@.board_name')
[ "$board" = 'youku,yk-l1' ] || fail "Unexpected board: $board"
check_partition() {
    count=$(awk -v label="\"$1\"" '$4 == label {n++} END {print n+0}' /proc/mtd)
    [ "$count" = 1 ] || fail "Missing/ambiguous partition $1"
    actual=$(awk -v label="\"$1\"" '$4 == label {print $2 ":" $3}' /proc/mtd)
    [ "$actual" = "$2:00001000" ] || fail "Unexpected partition geometry for $1"
}
check_partition u-boot 00030000
check_partition u-boot-env 00010000
check_partition factory 00010000
check_partition firmware 01fb0000
printf 'Board and reported partition sizes match the supplied YK-L1 baseline.\n'
printf 'WARNING: offsets, bootloader compatibility and recovery are NOT verified.\n'
printf 'Read-only inspection complete. Nothing was flashed or erased.\n'
if [ "$#" -gt 0 ]; then
    [ "$#" = 2 ] || fail 'Usage: sh yk-l1-preflight.sh [IMAGE EXPECTED_SHA256]'
    image=$1
    expected=$2
    [ -f "$image" ] || fail 'Image not found'
    [ "${#expected}" = 64 ] || fail 'SHA256 must have 64 hexadecimal characters'
    case "$expected" in *[!0-9a-f]*) fail 'Use lowercase hexadecimal SHA256';; esac
    command -v sha256sum >/dev/null || fail 'sha256sum missing'
    actual=$(sha256sum "$image")
    actual=${actual%% *}
    [ "$actual" = "$expected" ] || fail 'Image SHA256 mismatch'
    size=$(wc -c < "$image" | tr -d ' ')
    [ "$size" -ge 500000 ] && [ "$size" -le 32964608 ] || fail 'Image exceeds Padavan Firmware bounds or is too small'
    printf 'Image SHA256 and size match. This does NOT approve it for flashing.\n'
fi
