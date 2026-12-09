#!/bin/sh
# Read-only diagnostic collection. No scans, NVRAM writes, services, restarts or flash operations.
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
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
section interfaces
ifconfig -a
section bridge
brctl show
section routes
route -n
if command -v ip >/dev/null 2>&1; then
 ip -6 addr show
 ip -6 route show
fi
section wireless_status
if command -v iwconfig >/dev/null 2>&1; then
 iwconfig 2>&1 | sed 's/Encryption key:[^ ]*/Encryption key:REDACTED/g'
fi
section cached_survey_no_scan_trigger
if command -v iwpriv >/dev/null 2>&1; then
 iwpriv apcli0 get_site_survey 2>&1
 iwpriv ra0 get_site_survey 2>&1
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
logread | tail -n 180
section done
printf 'No settings changed. Review report before sharing; SSID/MAC/IP and log contents remain visible.\n'
