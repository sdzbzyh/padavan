/* Runtime-only radio profile override; never overwrite the configured preference.
 * Ignore stale plans after UI changes, radio disable, feature disable or reboot. */
#ifndef YKL1_RECOVER_TARGET_H
#define YKL1_RECOVER_TARGET_H
static inline int yk_target_valid(void)
{
 return !nvram_match("ykl1_recovery", "0") &&
  nvram_get_int("sw_mode")==3 && nvram_get_int("rt_mode_x")==3 &&
  nvram_get_int("rt_radio_x") &&
  *nvram_safe_get("ykl1_target_ssid") &&
  !strcmp(nvram_safe_get("ykl1_target_ssid"),nvram_safe_get("rt_sta_ssid")) &&
  !strcmp(nvram_safe_get("ykl1_target_preferred"),nvram_safe_get("rt_sta_bssid")) &&
  !strcmp(nvram_safe_get("ykl1_target_auth"),nvram_safe_get("rt_sta_auth_mode")) &&
  !strcmp(nvram_safe_get("ykl1_target_crypto"),nvram_safe_get("rt_sta_crypto")) &&
  nvram_get_int("ykl1_target_wpa")==nvram_get_int("rt_sta_wpa_mode") &&
  nvram_get_int("ykl1_target_source_channel")==nvram_get_int("rt_channel") &&
  nvram_get_int("ykl1_target_channel")>=1 && nvram_get_int("ykl1_target_channel")<=14;
}
#endif
