#!/bin/sh
# One-device, one-image migration. No raw flash writing in this script.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
fail() { echo "REFUSED: $*" >&2; exit 1; }
mode=${1:---check}
case "$mode" in
 --check|--backup) [ "$#" -le 1 ] || fail 'Unexpected argument';;
 --flash) [ "$#" = 3 ] && [ "$2" = '--backups-saved-off-device' ] &&
          [ "$3" = '--accept-no-remote-rollback' ] || fail 'Explicit backup and no-rollback acknowledgements required';;
 *) fail 'Usage: sh migrate.sh [--check | --backup | --flash --backups-saved-off-device --accept-no-remote-rollback]';;
esac
[ "$(id -u)" = 0 ] || fail 'Root required'
for cmd in ubus jsonfilter sha256sum readlink awk dd wc df; do
 command -v "$cmd" >/dev/null || fail "Missing $cmd"
done
board=$(ubus call system board | jsonfilter -e '@.board_name')
[ "$board" = 'youku,yk-l1' ] || fail 'Wrong board'
[ "$(ubus call system board | jsonfilter -e '@.release.version')" = '21.02.7' ] || fail 'Unexpected OpenWrt version'
expected='mtd0:00030000:00001000:"u-boot"
mtd1:00010000:00001000:"u-boot-env"
mtd2:00010000:00001000:"factory"
mtd3:01fb0000:00001000:"firmware"'
actual=$(awk '$1 ~ /^mtd[0-3]:$/ {gsub(/:$/, "", $1); print $1 ":" $2 ":" $3 ":" $4}' /proc/mtd)
[ "$actual" = "$expected" ] || fail 'Partition geometry/numbering changed'
check_hash() {
 got=$(sha256sum "$1")
 [ "${got%% *}" = "$2" ] || fail "SHA256 mismatch: $1"
}
check_hash /dev/mtd0 332ea16c2146c6e8f298ba1e3b2adaa3ae42f6107cdb7613e33fd55f64edeec4
check_hash /dev/mtd1 71189f7fb6aed638640078fba3a35fda6c39c8962e74dcc75935aac948da9063
check_hash /dev/mtd2 39bffae3e83d81ac797ad9622ede3ae08985693541684338bcad633d9415eb30
awk '$2=="/tmp" && $3=="tmpfs" {ok=1} END {exit !ok}' /proc/mounts || fail '/tmp is not tmpfs'
if [ "$mode" = '--backup' ]; then
 out=/tmp/yk-l1-original
 [ ! -e "$out" ] || fail "$out already exists; preserve/download it before retrying"
 free_kb=$(df -k /tmp | awk 'END {print $4}')
 [ "$free_kb" -ge 36000 ] || fail 'Need 36000 KiB free in /tmp; back up BEFORE unpacking payload'
 mkdir -m 700 "$out"
 for pair in '0 u-boot.bin 196608' '1 u-boot-env.bin 65536' '2 factory.bin 65536' '3 openwrt-firmware.bin 33226752'; do
  set -- $pair
  dd if="/dev/mtd$1" of="$out/$2" bs=65536
  [ "$(wc -c < "$out/$2" | tr -d ' ')" = "$3" ] || fail 'Incomplete backup; do not flash'
 done
 cp /proc/mtd "$out/proc-mtd.txt"
 cp /lib/upgrade/platform.sh "$out/platform.sh"
 cp /lib/upgrade/common.sh "$out/common.sh"
 (cd "$out" && sha256sum *.bin > SHA256SUMS)
 echo "Saved $out. Download ALL files to PC, verify SHA256 there, then remove this temporary directory to free RAM."
 echo 'This is a live firmware snapshot; the writable overlay may change during reading. It is not an atomic filesystem backup.'
 echo 'Also keep a fresh sysupgrade -b configuration backup off-device. No automatic rollback has been created.'
 exit 0
fi
base=$(readlink -f "$(dirname "$0")")
case "$base" in /tmp/*) ;; *) fail 'Unpack the migration directory under /tmp';; esac
image="$base/YK-L1-migration.bin"
[ -f "$image" ] && [ ! -L "$image" ] || fail 'Missing regular migration payload'
[ "$(wc -c < "$image" | tr -d ' ')" = 33226752 ] || fail 'Wrong payload length'
check_hash "$image" 1e508d9f3267ec6b16ea51d4fc53d8d27d7d5c079cbbea1b1ee5da4a030c18e4
[ -x /sbin/sysupgrade ] && [ -x /usr/libexec/validate_firmware_image ] || fail 'Missing normal OpenWrt upgrade machinery'
# Pin the platform file actually reviewed. Never guess a different board upgrade path.
check_hash /lib/upgrade/platform.sh 69e1e59643c97f39c6e183720f742ffc9c469a8eec296ebad7055ced400368b9
# Pin only these reviewed functions; unrelated common.sh functions may vary by build.
normalize_function() { sed -n "/^$1()/,/^}/p" /lib/upgrade/common.sh | awk '{ gsub(/[[:space:]]/, ""); printf "%s", $0 }'; }
get_image_hash=$(normalize_function get_image | sha256sum)
[ "${get_image_hash%% *}" = '51e2401994ad612420afb0c71a94da4b7d3a7bc1e2b9f0d424d4c98c509dd02c' ] || fail 'get_image function differs from the reviewed implementation'
upgrade_hash=$(normalize_function default_do_upgrade | sha256sum)
[ "${upgrade_hash%% *}" = '85c0640873092689dddb5695993889ad0a54398a8602b2eeacec935ae6850aaa' ] || fail 'default_do_upgrade differs from the reviewed implementation'
mem_kb=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
[ -n "$mem_kb" ] && [ "$mem_kb" -ge 24000 ] || fail 'Need at least 24000 KiB MemAvailable after loading the payload'
echo 'Device hashes, geometry, payload SHA256 and reviewed upgrade path match.'
echo 'WARNING: this is cross-firmware migration, not an OpenWrt-compatible sysupgrade image.'
echo 'The firmware region including old overlay/tail will be replaced. Bootloader/env/Factory are not targeted.'
echo 'PC connectivity WILL drop. DHCP, IPv6, boot and automatic rollback are NOT hardware-verified.'
if [ "$mode" = '--check' ]; then
 echo 'CHECK ONLY: no flash writes, erase or reboot performed.'
 exit 0
fi
# Exclusive lock prevents concurrent starts, but is not a persistent rollback marker.
mkdir /tmp/yk-l1-migration.lock 2>/dev/null || fail 'Migration lock exists'
trap 'rmdir /tmp/yk-l1-migration.lock 2>/dev/null || true' EXIT
# No config restore: OpenWrt config is incompatible with Padavan.
# -F bypasses missing OpenWrt metadata ONLY after the above independent checks.
# Use procd/sysupgrade RAM pivot and its normal mtd path, not live-root raw writes.
sync
/sbin/sysupgrade -n -F "$image"
