#!/bin/sh
# Read-only by default. --scan explicitly triggers one temporary wireless site survey.
# Never changes NVRAM, bridges, DHCP, management addresses, services or flash.
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
find_tool() {
 for dir in /usr/sbin /usr/bin /sbin /bin; do
  if [ -x "$dir/$1" ] && [ ! -d "$dir/$1" ]; then
   printf '%s\n' "$dir/$1"
   return 0
  fi
 done
 return 1
}
case "${1:---read-only}" in
 --read-only|--scan) mode=${1:---read-only};;
 *) printf 'Usage: sh yk-l1-diagnose-v2.sh [--read-only|--scan]\n' >&2; exit 2;;
esac
[ "$#" -le 1 ] || exit 2
section() { printf '\n===== %s =====\n' "$1"; }
section system
date
uname -a
uptime
section selected_nvram
for key in sw_mode wan_route_x wan_nat_x lan_ipaddr lan_netmask lan_gateway lan_proto_x lan_dhcpd_x dhcp_enable_x rt_mode_x rt_radio_x rt_channel rt_HT_BW rt_gmode rt_country_code rt_sta_ssid rt_sta_bssid rt_sta_auth_mode rt_sta_wpa_mode rt_sta_crypto rt_sta_auto rt_sta_wisp ip6_service ip6_lan_radv ip6_lan_dhcp hw_nat_mode; do
 printf '%s=' "$key"
 nvram get "$key"
done
section diagnostic_tools
for tool in iwpriv iwconfig ip logread; do
 if path=$(find_tool "$tool"); then printf '%s=%s\n' "$tool" "$path";
 else printf '%s=not installed in standard paths\n' "$tool"; fi
done
section interfaces
ifconfig -a
section bridge
brctl show
section routes
route -n
if ip_bin=$(find_tool ip); then
 "$ip_bin" -6 addr show
 "$ip_bin" -6 route show
else
 printf 'ip tool unavailable; reading kernel IPv6 tables instead\n'
 for path in /proc/net/if_inet6 /proc/net/ipv6_route; do
  if [ -r "$path" ]; then printf '\n%s\n' "$path"; cat "$path"; fi
 done
fi
section wireless_status
if iwconfig_bin=$(find_tool iwconfig); then
 "$iwconfig_bin" 2>&1 | sed 's/Encryption key:[^ ]*/Encryption key:REDACTED/g'
fi
section private_driver_status_and_survey
if iwpriv_bin=$(find_tool iwpriv); then
 printf 'Driver connection query (some output may go to kernel log):\n'
 "$iwpriv_bin" apcli0 show connStatus 2>&1
 if [ "$mode" = '--scan' ]; then
  printf 'Explicit --scan: requesting one site survey; wireless traffic may pause briefly.\n'
  if "$iwpriv_bin" apcli0 set SiteSurvey=1 2>&1; then
   sleep 5
  else
   printf 'Survey request failed; not changing interfaces or retrying automatically.\n'
  fi
 else
  printf 'No scan requested; only cached results below.\n'
 fi
 "$iwpriv_bin" apcli0 get_site_survey 2>&1
else
 printf 'iwpriv not found in standard paths; no scan attempted.\n'
fi
section generated_wireless_config_without_keys
for path in /etc/Wireless/RT2860/RT2860AP.dat /etc/Wireless/iNIC/iNIC_ap.dat; do
 if [ -f "$path" ]; then
  printf '\n%s\n' "$path"
  grep -E '^(Channel|WirelessMode|CountryRegion|CountryCode|HT_BW|HT_EXTCHA|ApCliEnable|ApCliSsid|ApCliBssid|ApCliAuthMode|ApCliEncrypType|ApCliAutoConnect|BssidNum)=' "$path"
 fi
done
section daemon_state
ps
section recent_kernel_messages
dmesg | tail -n 180
section recent_syslog
if logread_bin=$(find_tool logread); then
 "$logread_bin" | tail -n 120
elif [ -r /tmp/syslog.log ]; then
 tail -n 120 /tmp/syslog.log
else
 printf 'No readable syslog source found\n'
fi
section done
printf 'Mode=%s. No persistent settings changed. SSID/MAC/IP and log contents remain visible.\n' "$mode"
