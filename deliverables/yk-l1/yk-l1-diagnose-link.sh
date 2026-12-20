#!/bin/sh
# yk-l1-diagnose-link.sh — pinpoint why this device cannot join the upstream
# AP while other devices can (wireless access layer, YK-L1 client-only mode).
#
# Modes (cumulative radio actions are opt-in and bounded):
#   --read-only   (default) collect config/worker/counters/log evidence only.
#   --scan        + one explicit site survey (brief airtime, no config change).
#   --join        + pause recovery (RAM-only), raise driver trace level,
#                 bounce ApCliEnable once, capture the join-attempt log slice.
#   --mac-ab      + after a failed join: full radio restart (the built-in
#                 per-restart identity rotation), then a second join attempt.
#   --classify D  pure classification from a saved evidence directory
#                 (no device tools; used by host regression tests).
#
# Safety: never writes flash, never commits NVRAM, never touches bridge, DHCP,
# management address, LAN or IPv6. ykl1_recovery_paused and the driver debug
# level are restored on exit (trap). Each join attempt waits at most 20s; the
# whole --mac-ab run is bounded to about 90s. The management path is wired and
# is not affected by any radio operation performed here. The WPA pre-shared
# key is never read, printed or stored.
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

usage() {
 printf 'Usage: sh yk-l1-diagnose-link.sh [--read-only|--scan|--join|--mac-ab]\n' >&2
 printf '       sh yk-l1-diagnose-link.sh --classify EVIDENCE_DIR\n' >&2
 exit 2
}

MODE=read-only
CLASSIFY_DIR=
while [ $# -gt 0 ]; do
 case "$1" in
  --read-only|--scan|--join|--mac-ab) MODE=${1#--};;
  --classify)
   shift
   [ $# -ge 1 ] || usage
   CLASSIFY_DIR=$1
   ;;
  *) usage;;
 esac
 shift
done
if [ -n "$CLASSIFY_DIR" ]; then
 [ "$MODE" = read-only ] || usage
 [ -d "$CLASSIFY_DIR" ] || { printf 'No such evidence dir: %s\n' "$CLASSIFY_DIR" >&2; exit 2; }
 classify_only=1
else
 classify_only=0
fi

# ---------------------------------------------------------------- classify ---
# Pure function of evidence files. Key=value lines in:
#   config.txt    selected nvram (never the pre-shared key)
#   worker.txt    recovery worker state
#   survey.txt    raw get_site_survey table (fixed columns, see driver
#                 RTMPCommSiteSurveyData: ch(4) ssid(33) bssid(20) sec(23)...)
#   meta.txt      mode / scan_taken / debug_raised / ab_run
#   joinN.log     syslog slice captured during attempt N
#   joinN.meta    attempt metadata (mac=..., written for the record; the
#                 verdict itself is derived from joinN.log)

cfg_get() {
 sed -n "s/^$2=//p" "$1" 2>/dev/null | head -n 1
}

analyze_survey() {
 # $1 survey file $2 target ssid $3 preferred bssid -> key=value on stdout
 awk -v tgt="$2" -v pref="$3" '
  function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
  {
   b = substr($0, 38, 17)
   if (b !~ /^[0-9A-Fa-f][0-9A-Fa-f]:[0-9A-Fa-f][0-9A-Fa-f]:[0-9A-Fa-f][0-9A-Fa-f]:[0-9A-Fa-f][0-9A-Fa-f]:[0-9A-Fa-f][0-9A-Fa-f]:[0-9A-Fa-f][0-9A-Fa-f]$/) next
   ch = substr($0, 1, 4) + 0
   ssid = trim(substr($0, 5, 33))
   sec = trim(substr($0, 58, 23))
   total++
   if (tgt != "" && ssid == tgt) {
    tvis = 1
    if (index("," tch ",", "," ch ",") == 0) tch = (tch == "" ? ch : tch "," ch)
    tsec = sec
   }
   if (pref != "" && tolower(b) == tolower(pref)) pvis = 1
  }
  END {
   printf "total_bss=%d\n", total + 0
   printf "target_visible=%d\n", tvis + 0
   printf "target_channels=%s\n", tch
   printf "target_security=%s\n", tsec
   printf "preferred_visible=%d\n", pvis + 0
  }' "$1"
}

analyze_join() {
 # $1 log file -> key=value on stdout (stage evidence; tolerant of absence)
 log=$1
 if [ ! -f "$log" ]; then
  printf 'attempt=0\nlink_up=0\nauth_timeout=0\nauth_rsp_status=none\n'
  printf 'rsn_fail=0\nmic_replay_fail=0\nbeacon_lost=0\nlink_down=0\n'
  return 0
 fi
 printf 'attempt=1\n'
 if grep -q 'APCLI LINK UP' "$log"; then printf 'link_up=1\n'; else printf 'link_up=0\n'; fi
 if grep -q 'AuthTimeout' "$log"; then printf 'auth_timeout=1\n'; else printf 'auth_timeout=0\n'; fi
 st=$(sed -n 's/.*Receive AUTH_RSP seq#2 to me (Alg=[0-9]*, Status=\([0-9][0-9]*\)).*/\1/p' "$log" | head -n 1)
 if [ -n "$st" ]; then printf 'auth_rsp_status=%s\n' "$st"; else printf 'auth_rsp_status=none\n'; fi
 if grep -q -E 'Validate RSIE Failure|authentication mode doesn.t match|AP is WPA security but APCLI is not' "$log"; then
  printf 'rsn_fail=1\n'
 else printf 'rsn_fail=0\n'; fi
 if grep -q -E 'MIC Different in pairwise|Replay Counter Different in pairwise' "$log"; then
  printf 'mic_replay_fail=1\n'
 else printf 'mic_replay_fail=0\n'; fi
 if grep -q 'BEACON lost >' "$log"; then printf 'beacon_lost=1\n'; else printf 'beacon_lost=0\n'; fi
 if grep -q 'APCLI LINK DOWN' "$log"; then printf 'link_down=1\n'; else printf 'link_down=0\n'; fi
}

classify() {
 d=$1
 cfg="$d/config.txt"
 wfile="$d/worker.txt"
 sfile="$d/survey.txt"
 mfile="$d/meta.txt"
 printf '===== evidence summary =====\n'
 # --- worker ---
 running=$(cfg_get "$wfile" worker_running)
 recovery=$(cfg_get "$wfile" ykl1_recovery)
 paused=$(cfg_get "$wfile" ykl1_recovery_paused)
 state=$(cfg_get "$wfile" status_state)
 age=$(cfg_get "$wfile" status_age)
 printf 'E1 worker: running=%s recovery=%s paused=%s state=%s age=%s\n' \
  "${running:-?}" "${recovery:-?}" "${paused:-?}" "${state:-?}" "${age:-?}"
 # --- config ---
 radio=$(cfg_get "$cfg" rt_radio_x)
 chan=$(cfg_get "$cfg" rt_channel)
 ssid=$(cfg_get "$cfg" rt_sta_ssid)
 pref=$(cfg_get "$cfg" rt_sta_bssid)
 auth=$(cfg_get "$cfg" rt_sta_auth_mode)
 crypto=$(cfg_get "$cfg" rt_sta_crypto)
 apcli=$(cfg_get "$cfg" apcli_enable)
 printf 'E2 config: radio=%s channel=%s apcli_enable=%s auth=%s/%s preferred=%s\n' \
  "${radio:-?}" "${chan:-?}" "${apcli:-?}" "${auth:-?}" "${crypto:-?}" \
  "$([ -n "$pref" ] && printf set || printf none)"
 # --- survey ---
 scan_taken=$(cfg_get "$mfile" scan_taken)
 debug_raised=$(cfg_get "$mfile" debug_raised)
 ab_run=$(cfg_get "$mfile" ab_run)
 total=0; tvis=0; tch=; tsec=; pvis=0
 if [ -f "$sfile" ]; then
  eval "$(analyze_survey "$sfile" "$ssid" "$pref" | sed 's/^/sv_/')"
  total=${sv_total_bss:-0}
  tvis=${sv_target_visible:-0}
  tch=${sv_target_channels:-}
  tsec=${sv_target_security:-}
  pvis=${sv_preferred_visible:-0}
 fi
 printf 'E3 survey(scan=%s): total_bss=%s target_visible=%s target_channels=%s target_security=%s preferred_visible=%s\n' \
  "${scan_taken:-0}" "${total:-0}" "${tvis:-0}" "${tch:-}" "${tsec:-}" "${pvis:-0}"
 # --- join attempts ---
 j1=$(analyze_join "$d/join1.log")
 eval "$(printf '%s\n' "$j1" | sed 's/^/j1_/')"
 printf 'E4 join1: link_up=%s auth_timeout=%s auth_rsp_status=%s rsn_fail=%s mic_replay_fail=%s beacon_lost=%s\n' \
  "$j1_link_up" "$j1_auth_timeout" "$j1_auth_rsp_status" "$j1_rsn_fail" \
  "$j1_mic_replay_fail" "$j1_beacon_lost"
 j2_link_up=; j2_present=0
 if [ -f "$d/join2.log" ]; then
  j2_present=1
  eval "$(analyze_join "$d/join2.log" | sed 's/^/j2_/')"
  printf 'E5 join2(after identity rotation): link_up=%s auth_rsp_status=%s\n' \
   "$j2_link_up" "$j2_auth_rsp_status"
 fi
 mac1=$(cfg_get "$d/join1.meta" mac)
 mac2=$(cfg_get "$d/join2.meta" mac)
 if [ -n "$mac1" ] || [ -n "$mac2" ]; then
  printf 'E6 identity: join1_mac=%s join2_mac=%s rotated=%s\n' \
   "${mac1:-?}" "${mac2:-?}" \
   "$([ -n "$mac1" ] && [ -n "$mac2" ] && [ "$mac1" != "$mac2" ] && printf yes || printf no)"
 fi
 printf '===== findings =====\n'
 fid=0
 emit() { fid=$((fid+1)); printf 'F%d %s %s: %s\n' "$fid" "$1" "$2" "$3"; }
 # --- blocking configuration ---
 if [ "$radio" = 0 ]; then
  emit CONFIRMED radio-off 'rt_radio_x=0, radio is switched off'
 fi
 if [ "$apcli" = 0 ]; then
  emit CONFIRMED apcli-disabled 'generated profile has ApCliEnable=0'
 fi
 if [ "$recovery" = 0 ]; then
  emit CONFIRMED recovery-disabled 'ykl1_recovery=0, no automatic re-scan/restart will run'
 elif [ "$running" = 0 ]; then
  emit LIKELY recovery-not-running 'recovery is enabled but no ykl1_recover process; a stale state will persist'
 fi
 # --- survey-driven causes ---
 if [ "${scan_taken:-0}" = 1 ] && [ "${total:-0}" -eq 0 ] 2>/dev/null && [ "$radio" = 1 ]; then
  emit CONFIRMED rx-deaf 'active survey returned zero BSS while other devices see the AP: local receive path/driver state'
 fi
 if [ "${tvis:-0}" = 1 ] && [ -n "$chan" ] && [ "$chan" != 0 ]; then
  case ",$tch," in
   *",$chan,"*) ;;
   *)
    extra=
    [ "${j1_attempt:-0}" = 1 ] && [ "$j1_link_up" = 0 ] && \
     extra='; join1 also failed on the configured channel'
    emit CONFIRMED channel-drift "configured channel $chan, target visible on $tch$extra"
    ;;
  esac
 fi
 if [ "${tvis:-0}" = 1 ] && [ -n "$pref" ]; then
  if [ "${pvis:-0}" = 0 ]; then
   emit LIKELY stale-preferred "preferred BSSID $pref absent while same SSID is visible; fallback needs 3 completed scans and a running worker"
  fi
 fi
 if [ "${tvis:-0}" = 1 ] && [ -n "$auth" ] && [ -n "$crypto" ] && [ -n "$tsec" ]; then
  case "$tsec" in
   *"$auth"*) case "$tsec" in *"$crypto"*) ;; *)
     emit CONFIRMED security-drift "configured $auth/$crypto, upstream advertises $tsec" ;;
   esac;;
   *) emit CONFIRMED security-drift "configured $auth/$crypto, upstream advertises $tsec" ;;
  esac
 fi
 if [ "${tvis:-0}" = 0 ] && [ "${total:-0}" -gt 0 ] 2>/dev/null; then
  emit NEEDS-EXTERNAL band-or-hidden 'target SSID not in any 2.4GHz survey row: check on the working device whether the AP moved to 5GHz (this radio is 2.4GHz-only) or is hidden'
 fi
 # --- join-stage causes ---
 if [ "${j1_rsn_fail:-0}" = 1 ]; then
  emit CONFIRMED security-mismatch 'driver RSN/validation failure during join: upstream security parameters differ from the stored configuration'
 fi
 if [ "${j1_mic_replay_fail:-0}" = 1 ]; then
  emit LIKELY psk-mismatch '4-way handshake MIC/replay failure: stored pre-shared key does not match the upstream (PTK derivation failed)'
 fi
 if [ -n "${j1_auth_rsp_status:-}" ] && [ "$j1_auth_rsp_status" != none ] && [ "$j1_auth_rsp_status" != 0 ]; then
  emit CONFIRMED auth-rejected "upstream answered AUTH with status $j1_auth_rsp_status: active admission control against this identity"
 fi
 if [ "${j1_auth_timeout:-0}" = 1 ] && [ "${j1_link_up:-0}" = 0 ]; then
  if [ "${tvis:-0}" = 1 ] && [ "${ab_run:-0}" = 1 ]; then
   rot=no
   [ -n "$mac1" ] && [ -n "$mac2" ] && [ "$mac1" != "$mac2" ] && rot=yes
   if [ "$j2_present" != 1 ] || [ "$rot" != yes ]; then
    emit INCONCLUSIVE ab-not-rotated 'identity did not change across the radio restart (or no second attempt ran), the A/B result is not valid'
   elif [ "$j2_link_up" = 1 ]; then
    emit CONFIRMED mac-filter "identity rotation changed the radio MAC ($mac1 -> $mac2) and the second attempt connected: upstream blocks the previous identity"
   else
    emit NEEDS-EXTERNAL silent-auth-rotated-failed 'AUTH still unanswered after a fresh identity: whitelist-style admission or a local transmit-path problem; device-side evidence cannot separate these'
   fi
  elif [ "${tvis:-0}" = 1 ]; then
   emit NEEDS-AB silent-auth 'target visible with matching channel/security but AUTH got no response: MAC filtering or local TX-path issue; re-run with --mac-ab to separate them'
  else
   emit NEEDS-AB silent-auth-no-survey 'no AUTH response and the target was not in the survey: run --scan first, then --mac-ab'
  fi
 fi
 if [ "${j1_link_up:-0}" = 1 ]; then
  gw=$(cfg_get "$wfile" status_arp)
  if [ "$gw" = 0 ]; then
   emit CONFIRMED data-path 'association succeeded but gateway ARP failed: data path (MAT/bridge/upstream) problem, not an association problem'
  else
   emit LIKELY link-now-ok 'the join attempt connected during diagnosis: the outage was intermittent or recovery was not running; check worker evidence above'
  fi
 fi
 # --- driver/recovery state evidence ---
 evfile="$d/worker_events.txt"
 if [ -f "$evfile" ]; then
  if grep -q -E 'scan-not-started|scan-query-failed|scan-abi-length|ioctl-failed' "$evfile"; then
   emit LIKELY driver-scan-stuck 'recovery logged scan refusal/ABI errors: driver scan-state defect class (see disconnect-recovery.md history)'
  fi
 fi
 if [ "${j1_attempt:-0}" = 1 ] && [ "${j1_link_up:-0}" = 0 ] &&
    [ "${j1_auth_timeout:-0}" = 0 ] && [ "${j1_auth_rsp_status:-none}" = none ] &&
    [ "${j1_rsn_fail:-0}" = 0 ] && [ "${j1_mic_replay_fail:-0}" = 0 ]; then
  if [ ! -s "$d/join1.log" ]; then
   emit INCONCLUSIVE empty-log 'no syslog lines were captured during the attempt: klogd/syslog capture problem, not a wireless verdict'
  elif [ "${debug_raised:-0}" != 1 ]; then
   emit INCONCLUSIVE no-stage-evidence 'driver trace level was not raised during the attempt; stage-level evidence is missing, re-run --join'
  else
   emit LIKELY driver-silent 'trace level was raised but the driver emitted no auth/assoc stage output during the bounce: driver state or capture problem'
  fi
 fi
 if [ "$fid" -eq 0 ]; then
  printf 'F0 INSUFFICIENT evidence: no finding matched; save this directory and inspect the raw files\n'
 fi
 printf '===== limits =====\n'
 printf 'L1 This device is 2.4GHz-only; "others can connect" must be checked on the same band/SSID.\n'
 printf 'L2 Whitelist-style admission and a pure local TX fault look identical without identity rotation.\n'
 printf 'L3 Survey/verdict evidence does not prove upstream policy; it narrows the cause space.\n'
}

if [ "$classify_only" = 1 ]; then
 classify "$CLASSIFY_DIR"
 exit 0
fi

# ------------------------------------------------------------- collection ---
EV=${YK_DIAG_OUT:-/tmp/yk-l1-link-diag-$(date +%Y%m%d-%H%M%S 2>/dev/null || echo run)}
mkdir -p "$EV" || exit 1
printf 'Evidence dir: %s\n' "$EV"
mode=$MODE
scan_taken=0
debug_raised=0
ab_run=0
DBG_ON=0
PAUSED=0
restore_all() {
 if [ "$DBG_ON" = 1 ]; then
  iwpriv_bin=$(find_tool iwpriv) && "$iwpriv_bin" apcli0 set Debug=1 >/dev/null 2>&1
  DBG_ON=0
 fi
 if [ "$PAUSED" = 1 ]; then
  nvram_bin=$(find_tool nvram) && "$nvram_bin" set ykl1_recovery_paused=0 >/dev/null 2>&1
  PAUSED=0
 fi
}
trap restore_all EXIT

# config (never the pre-shared key)
{
 for key in sw_mode rt_mode_x rt_radio_x rt_channel rt_HT_BW rt_country_code \
            rt_sta_ssid rt_sta_bssid rt_sta_auth_mode rt_sta_wpa_mode \
            rt_sta_crypto rt_sta_auto rt_sta_wisp ykl1_recovery \
            ykl1_recovery_paused ykl1_privacy lan_ipaddr lan_gateway; do
  v=$(nvram get "$key" 2>/dev/null)
  printf '%s=%s\n' "$key" "$v"
 done
 # generated profile flag (ApCliEnable is written by rc, not nvram)
 apcli=unknown
 for dat in /etc/Wireless/RT2860/RT2860AP.dat /etc/Wireless/iNIC/iNIC_ap.dat; do
  if [ -r "$dat" ]; then
   apcli=$(sed -n 's/^ApCliEnable=//p' "$dat" | head -n 1)
   [ -n "$apcli" ] && break
  fi
 done
 printf 'apcli_enable=%s\n' "$apcli"
} > "$EV/config.txt"

# worker state
{
 printf 'worker_running=%s\n' \
  "$(ps 2>/dev/null | grep -q '[y]kl1_recover' && printf 1 || printf 0)"
 printf 'ykl1_recovery=%s\n' "$(nvram get ykl1_recovery 2>/dev/null)"
 printf 'ykl1_recovery_paused=%s\n' "$(nvram get ykl1_recovery_paused 2>/dev/null)"
 if [ -r /tmp/ykl1-recovery.status ]; then
  st=$(cat /tmp/ykl1-recovery.status)
  printf 'status_raw=%s\n' "$st"
  printf 'status_state=%s\n' "$(printf '%s\n' "$st" | sed -n 's/.* state=\([^ ]*\).*/\1/p')"
  printf 'status_arp=%s\n' "$(printf '%s\n' "$st" | sed -n 's/.* arp=\([^ ]*\).*/\1/p')"
  su=$(printf '%s\n' "$st" | sed -n 's/^uptime=\([0-9]*\).*/\1/p')
  now=$(cut -d ' ' -f 1 /proc/uptime 2>/dev/null)
  if [ -n "$su" ] && [ -n "$now" ]; then
   printf 'status_age=%s\n' "$((now - su))"
  fi
 else
  printf 'status_state=missing\n'
 fi
} > "$EV/worker.txt"
if [ -r /tmp/syslog.log ]; then
 grep 'YK-L1 recovery' /tmp/syslog.log | tail -n 40 > "$EV/worker_events.txt" 2>/dev/null || :
fi

# counters / identity snapshot
ifconfig apcli0 > "$EV/counters.txt" 2>&1 || :
ifconfig br0 >> "$EV/counters.txt" 2>&1 || :
iwpriv_bin=$(find_tool iwpriv || true)
if [ -n "$iwpriv_bin" ]; then
 "$iwpriv_bin" apcli0 show connStatus >> "$EV/counters.txt" 2>&1 || :
fi

# survey (cached unless --scan or higher)
survey_level=0
case "$mode" in scan|join|mac-ab) survey_level=1;; esac
if [ -n "$iwpriv_bin" ]; then
 if [ "$survey_level" = 1 ]; then
  printf 'Requesting one explicit site survey (brief airtime impact).\n'
  if "$iwpriv_bin" apcli0 set SiteSurvey=1 >/dev/null 2>&1; then
   sleep 5
   scan_taken=1
  else
   printf 'Survey request failed; falling back to cached table.\n'
  fi
 fi
 "$iwpriv_bin" apcli0 get_site_survey > "$EV/survey.txt" 2>&1 || :
else
 printf 'iwpriv not available; no survey.\n'
 : > "$EV/survey.txt"
fi

get_apcli_mac() {
 ifconfig apcli0 2>/dev/null | sed -n 's/.*HWaddr \([0-9A-Fa-f:]*\).*/\1/p' | head -n 1
}

analyze_join_to() { # log, meta, extra key=val...
 log=$1; meta=$2; shift 2
 {
  analyze_join "$log"
  for kv in "$@"; do printf '%s\n' "$kv"; done
 } > "$meta"
}

do_join() {
 tag=$1
 snap=0
 [ -r /tmp/syslog.log ] && snap=$(wc -l < /tmp/syslog.log)
 pre_mac=$(get_apcli_mac)
 printf 'Join attempt %s (bounce ApCliEnable, wait <=20s for LINK UP)...\n' "$tag"
 "$iwpriv_bin" apcli0 set ApCliEnable=0 >/dev/null 2>&1 || :
 sleep 1
 "$iwpriv_bin" apcli0 set ApCliEnable=1 >/dev/null 2>&1 || :
 i=0
 while [ "$i" -lt 20 ]; do
  sleep 1
  i=$((i + 1))
  if [ -r /tmp/syslog.log ] && \
     tail -n +"$((snap + 1))" /tmp/syslog.log 2>/dev/null | grep -q 'APCLI LINK UP'; then
   break
  fi
 done
 if [ -r /tmp/syslog.log ]; then
  tail -n +"$((snap + 1))" /tmp/syslog.log > "$EV/$tag.log" 2>/dev/null || :
 else
  : > "$EV/$tag.log"
 fi
 dmesg 2>/dev/null | tail -n 150 > "$EV/$tag.dmesg" || :
 post_mac=$(get_apcli_mac)
 analyze_join_to "$EV/$tag.log" "$EV/$tag.meta" \
  "mac=${pre_mac:-unknown}" "mac_post=${post_mac:-unknown}"
}

rotate_identity() {
 pre=$1
 : > /tmp/rc_action_incomplete/restart_wifi_rt 2>/dev/null || :
 : > /tmp/rc_notification/restart_wifi_rt 2>/dev/null || :
 printf 'Requested full radio restart (identity rotation); waiting for apcli0...\n'
 i=0
 while [ "$i" -lt 25 ]; do
  sleep 1
  i=$((i + 1))
  m=$(get_apcli_mac)
  if [ -n "$m" ] && [ "$m" != "$pre" ]; then
   printf 'Identity rotated: %s -> %s\n' "$pre" "$m"
   return 0
  fi
 done
 printf 'Identity did not change within 25s (recording anyway).\n'
 return 1
}

case "$mode" in
 join|mac-ab)
  if [ -z "$iwpriv_bin" ]; then
   printf 'iwpriv unavailable; cannot run join attempts.\n'
  else
   nvram set ykl1_recovery_paused=1 >/dev/null 2>&1 && PAUSED=1
   if "$iwpriv_bin" apcli0 set Debug=3 >/dev/null 2>&1; then
    debug_raised=1
    DBG_ON=1
   else
    printf 'Warning: could not raise driver debug level; stage evidence will be limited.\n'
   fi
   do_join join1
   if [ "$mode" = mac-ab ]; then
    ab_run=1
    if grep -q 'APCLI LINK UP' "$EV/join1.log" 2>/dev/null; then
     printf 'join1 already connected; no rotation needed.\n'
     ab_run=0
    else
     m1=$(cfg_get "$EV/join1.meta" mac)
     if rotate_identity "${m1:-unknown}"; then
      do_join join2
     fi
    fi
   fi
   restore_all
  fi
  ;;
 *) : ;;
esac

printf 'mode=%s scan_taken=%s debug_raised=%s ab_run=%s\n' \
 "$mode" "$scan_taken" "$debug_raised" "$ab_run" > "$EV/meta.txt"
# re-emit metas for completeness after meta.txt
classify "$EV"
printf '\nEvidence kept in %s (contains no pre-shared key).\n' "$EV"
