/* YK-L1 wireless-cable recovery: scan only after sustained link loss, then use
 * the rc wireless-restart path. Runtime-only plans; never commits NVRAM. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <fcntl.h>
#include <ctype.h>
#include <errno.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <sys/sysinfo.h>
#include <sys/prctl.h>
#include <iwlib.h>
#include <ralink_priv.h>
#include "rc.h"
#include "ykl1_recovery.h"
#include "ykl1_recover_policy.h"
#include "ykl1_recover_arp.h"

#if defined(USE_YKL1_RECOVERY)
/* Ordinary fixed-channel joins that associate inside this window never trigger
 * a scan. Once it expires with no association the worker goes straight to the
 * directed-scan path, so a stale stored channel reconnects without waiting out
 * the old 45-second grace. Slow-but-successful joins inside the window are
 * never interrupted; anything slower pays at most one bounded scan+restart
 * (RAM-only 120s hold, capped backoff) instead of a second full grace. */
#define YK_BOOT_GRACE_SECS 30
/* How long a positive gateway probe may outlive a lost association before it
 * is treated as stale: one poll after association disappears, re-probe within
 * this bound so a deauth/MAC kick is not masked by the last good answer.
 * Only a positive result is expired; absent/failed probes are already fresh,
 * and a still-associating client keeps the ordinary probe grid. */
#define YK_STALE_PROBE_SECS 5
static volatile sig_atomic_t quitting;
static int health_assoc, health_arp = -1;
static unsigned health_misses;
static void stop_worker(int sig) { (void)sig; quitting = 1; }
static unsigned long monotime(void)
{
 struct sysinfo info;
 return sysinfo(&info) == 0 ? (unsigned long)info.uptime : 0;
}
static int request(int fd, int cmd, void *data, unsigned length, unsigned flags)
{
 struct iwreq wrq;
 memset(&wrq, 0, sizeof(wrq));
 strncpy(wrq.ifr_name, IFNAME_2G_APCLI, IFNAMSIZ - 1);
 wrq.u.data.pointer = data; wrq.u.data.length = length; wrq.u.data.flags = flags;
 if (ioctl(fd, cmd, &wrq) < 0) {
  int err = errno;
  logmessage("YK-L1 recovery", "ioctl-failed cmd=0x%x errno=%d", cmd, err);
  return -1;
 }
 if (cmd == RTPRIV_IOCTL_GSITESURVEY && wrq.u.data.length != length) {
  logmessage("YK-L1 recovery", "scan-abi-length expected=%u actual=%u",
             length, (unsigned)wrq.u.data.length);
  return -1;
 }
 return 0;
}
static int set_value(int fd, const char *key, const char *value)
{
 char buf[96];
 int n;
 if (quitting) return -1;
 n = snprintf(buf, sizeof(buf), "%s=%s", key, value);
 if (n < 0 || n >= (int)sizeof(buf)) return -1;
 return request(fd, RTPRIV_IOCTL_SET, buf, n + 1, 0);
}
static void write_status(const char *state, unsigned channel)
{
 FILE *f = fopen("/tmp/ykl1-recovery.status", "w");
 if (f) {
  fprintf(f, "uptime=%lu state=%s channel=%u associated=%d arp=%d misses=%u\n",
          monotime(), state, channel, health_assoc, health_arp, health_misses);
  fclose(f);
 }
}
static void event(const char *state, unsigned channel)
{
 write_status(state, channel);
 logmessage("YK-L1 recovery", "%s channel=%u", state, channel);
}
static int load_settings(struct yk_scan *q)
{
 const char *ssid, *mac;
 unsigned i, b[6];
 memset(q, 0, sizeof(*q)); q->version = YK_RECOVERY_VERSION;
 if (nvram_get_int("ykl1_recovery_paused") ||
     !get_ap_mode() || nvram_get_int("rt_mode_x") != 3 ||
     !nvram_get_int("rt_radio_x") ||
     !is_interface_up(IFNAME_2G_APCLI)) return 0;
 ssid = nvram_safe_get("rt_sta_ssid");
 if (!*ssid || strlen(ssid) > sizeof(q->ssid)) return 0;
 q->ssid_len = strlen(ssid); memcpy(q->ssid, ssid, q->ssid_len);
 mac = nvram_safe_get("rt_sta_bssid");
 if (*mac) {
  if (strlen(mac) != 17) return 0;
  for (i = 0; i < 6; i++)
   if (!isxdigit((unsigned char)mac[i*3]) || !isxdigit((unsigned char)mac[i*3+1]) ||
       (i < 5 && mac[i*3+2] != ':')) return 0;
  if (sscanf(mac, "%2x:%2x:%2x:%2x:%2x:%2x",
      &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) return 0;
  for (i = 0; i < 6; i++) q->preferred[i] = b[i];
  if (q->preferred[0] & 1) return 0;
 }
 return 1;
}
static int same_config(const struct yk_scan *old)
{
 struct yk_scan current;
 return load_settings(&current) && current.ssid_len == old->ssid_len &&
        !memcmp(current.ssid, old->ssid, sizeof(current.ssid)) &&
        !memcmp(current.preferred, old->preferred, sizeof(current.preferred));
}
static int settings(struct yk_scan *q)
{
 return !nvram_match("ykl1_recovery", "0") && load_settings(q);
}
static int unchanged(const struct yk_scan *old)
{
 return !quitting && !nvram_match("ykl1_recovery", "0") && same_config(old);
}
static void restore_client(int fd, const struct yk_scan *cfg, int *disabled)
{
 char enable[] = "ApCliEnable=1";
 /* Cleanup must work on cancellation/feature-disable too. Do not alter the
  * selected channel/BSSID, or re-enable a radio/mode/interface that was stopped. */
 if (*disabled && same_config(cfg) &&
     request(fd, RTPRIV_IOCTL_SET, enable, sizeof(enable), 0) == 0) *disabled = 0;
}
void start_ykl1_recovery(void)
{
 if (!nvram_get_int("ykl1_recovery_paused") &&
     !nvram_match("ykl1_recovery", "0") && get_ap_mode() &&
     nvram_get_int("rt_mode_x") == 3 && nvram_get_int("rt_radio_x") &&
     !pids("ykl1_recover")) eval("/sbin/ykl1_recover");
}
int ykl1_recover_main(int argc, char **argv)
{
 int lock, fd, was_linked = 0, client_disabled = 0, was_enabled = -1;
 struct yk_policy policy;
 struct yk_scan active_cfg;
 unsigned long next_probe = 0, next_status = 0, restart_after = 0;
 int handoff = 0, reported_gateway = -2;
 (void)argc; (void)argv;
 lock = open("/var/run/ykl1-recovery.lock", O_CREAT | O_RDWR, 0600);
 if (lock < 0) return 1;
 if (lock < 3) {
  int high = fcntl(lock, F_DUPFD, 3);
  close(lock); lock = high;
  if (lock < 0) return 1;
 }
 if (flock(lock, LOCK_EX | LOCK_NB) < 0) { close(lock); return 0; }
 if (daemon(0, 0) < 0) { close(lock); return 1; }
 prctl(PR_SET_NAME, "ykl1_recover", 0, 0, 0);
 signal(SIGTERM, stop_worker); signal(SIGINT, stop_worker);
 fd = socket(AF_INET, SOCK_DGRAM, 0);
 if (fd < 0) { close(lock); return 1; }
 memset(&active_cfg, 0, sizeof(active_cfg));
 memset(&policy, 0, sizeof(policy)); policy.next = monotime() + YK_BOOT_GRACE_SECS;
 next_probe = policy.next;
 if ((unsigned long)nvram_get_int("ykl1_recovery_hold") > policy.next &&
     (unsigned long)nvram_get_int("ykl1_recovery_hold") < monotime()+300)
  restart_after = nvram_get_int("ykl1_recovery_hold");
 health_assoc=0; health_arp=-1; health_misses=0;
 event("startup-grace", 0);
 while (!quitting) {
  struct yk_scan q, cfg;
  unsigned poll;
  int source_channel, source_wpa;
  char source_auth[32], source_crypto[16], source_psk[65];
  int enabled = settings(&cfg);
  int linked;
  health_assoc = enabled && get_apcli_connected(IFNAME_2G_APCLI);
  if (!enabled) { health_misses=0; health_arp=-1; reported_gateway=-2; next_probe=monotime()+YK_BOOT_GRACE_SECS; }
  /* Expire stale good news promptly: while the association is gone a positive
   * probe result may not sit out the ordinary grid. Fresh negative results and
   * an associating client keep the ordinary grid untouched. */
  if (enabled && !health_assoc && health_arp==1 &&
      next_probe > monotime()+YK_STALE_PROBE_SECS)
   next_probe = monotime()+YK_STALE_PROBE_SECS;
  if (enabled && monotime()>=next_probe) {
   health_arp = ykl1_probe_gateway(IFNAME_BR, nvram_safe_get("lan_gateway"));
   next_probe=monotime()+15;
   if (health_arp==1) health_misses=0;
   else if (health_arp==0 && health_misses<3) health_misses++;
   else if (health_arp<0) health_misses=0; /* errors are not proof of link failure */
   /* Only durable health changes enter syslog. A missed individual reply is
    * visible in the status file, but must not produce paired down/up noise. */
   {
    int outcome = health_arp==1 ? 1 :
                  (health_arp<0 ? -1 : (health_misses>=3 ? 0 : reported_gateway));
    if (outcome!=reported_gateway) {
     event(outcome==1 ? "gateway-reachable" :
           (outcome==0 ? "gateway-unreachable" : "gateway-probe-unavailable"), 0);
     reported_gateway=outcome;
    }
   }
  }
  linked = enabled && (health_arp==1 || (health_assoc && health_misses<3));
  if (enabled && monotime()>=next_status) {
   write_status(health_arp==1 ? "gateway-reachable" :
         (health_misses>=3 ? "gateway-unreachable" :
          (health_arp<0 ? "gateway-probe-unavailable" :
           (health_assoc ? "associated-unverified" : "link-down"))), 0);
   next_status=monotime()+60;
  }
  if (enabled != was_enabled) {
   if (!enabled) event(nvram_match("ykl1_recovery", "0") ? "disabled" : "inactive", 0);
   else if (was_enabled == 0) event("enabled", 0);
   was_enabled = enabled;
  }
  if (linked && !was_linked && health_arp!=1) event("associated-unverified", 0);
  was_linked = linked;
  if (!enabled) restore_client(fd, &active_cfg, &client_disabled);
  if (monotime()<restart_after || !yk_due(&policy, monotime(), enabled, linked)) { sleep(5); continue; }
  source_channel=nvram_get_int("rt_channel");
  source_wpa=nvram_get_int("rt_sta_wpa_mode");
  snprintf(source_auth,sizeof(source_auth),"%s",nvram_safe_get("rt_sta_auth_mode"));
  snprintf(source_crypto,sizeof(source_crypto),"%s",nvram_safe_get("rt_sta_crypto"));
  snprintf(source_psk,sizeof(source_psk),"%s",nvram_safe_get("rt_sta_wpa_psk"));
  q = cfg;
  q.action = YK_SCAN_START;
  /* Third completed miss may use a same-SSID fallback. */
  q.allow_fallback = !yk_has_preferred(&q) || policy.misses >= 2;
  if (set_value(fd, "ApCliAutoConnect", "0") ||
      set_value(fd, "ApCliEnable", "0")) {
   event("scan-disable-failed", 0);
   goto retry;
  }
  client_disabled = 1; active_cfg = cfg;
  if (request(fd, RTPRIV_IOCTL_GSITESURVEY, &q, sizeof(q), YK_RECOVERY_FLAG) || !q.accepted) {
   event("scan-not-started", 0);
   goto retry;
  }
  event("scanning", 0);
  for (poll = 0; poll < 30 && !quitting; poll++) {
   sleep(1);
   q.action = YK_SCAN_QUERY;
   if (request(fd, RTPRIV_IOCTL_GSITESURVEY, &q, sizeof(q), YK_RECOVERY_FLAG)) {
    event("scan-query-failed", 0);
    goto retry;
   }
   if (!q.scanning) break;
  }
  if (quitting) break;
  if (poll >= 30 || q.scanning || !unchanged(&cfg)) {
   event("scan-timeout-or-config-change", 0);
   goto retry;
  }
  if (q.preferred_seen) policy.misses = 0;
  else if (policy.misses < 3) policy.misses++;
  if (!q.found || q.channel < 1 || q.channel > 14) {
   event("no-eligible-candidate", 0);
   goto retry;
  }
  {
   char bssid[18];
   snprintf(bssid, sizeof(bssid), "%02x:%02x:%02x:%02x:%02x:%02x",
    q.bssid[0], q.bssid[1], q.bssid[2], q.bssid[3], q.bssid[4], q.bssid[5]);
   /* Match web Apply: write a temporary radio profile plan and ask PID 1 to
    * regenerate the profile and restart wireless. Never restart inside this
    * worker: stop_wifi_all_rt terminates it. Keep the configured BSSID intact. */
   if (!unchanged(&cfg) || source_channel!=nvram_get_int("rt_channel") ||
       source_wpa!=nvram_get_int("rt_sta_wpa_mode") ||
       strcmp(source_auth,nvram_safe_get("rt_sta_auth_mode")) ||
       strcmp(source_crypto,nvram_safe_get("rt_sta_crypto")) ||
       strcmp(source_psk,nvram_safe_get("rt_sta_wpa_psk"))) {
    event("config-changed-before-restart",0);
    goto retry;
   }
   if (nvram_set_int_temp("ykl1_target_channel", 0) ||
       nvram_set_temp("ykl1_target_ssid", nvram_safe_get("rt_sta_ssid")) ||
       nvram_set_temp("ykl1_target_preferred", nvram_safe_get("rt_sta_bssid")) ||
       nvram_set_int_temp("ykl1_target_source_channel", source_channel) ||
       nvram_set_temp("ykl1_target_auth",source_auth) ||
       nvram_set_temp("ykl1_target_crypto",source_crypto) ||
       nvram_set_int_temp("ykl1_target_wpa",source_wpa) ||
       nvram_set_temp("ykl1_target_bssid", bssid) ||
       nvram_set_int_temp("ykl1_recovery_hold", monotime()+120) ||
       nvram_set_int_temp("ykl1_target_channel", q.channel)) {
    nvram_set_int_temp("ykl1_target_channel", 0);
    event("restart-plan-failed", q.channel);
    goto retry;
   }
   event("radio-restart-requested", q.channel);
   handoff=1;
   notify_rc("restart_wifi_rt");
   break;
  }
  sleep(5);
  continue;
retry:
  /* Never leave the STA disabled on an error, but respect radio/config changes. */
  restore_client(fd, &active_cfg, &client_disabled);
  yk_failed(&policy, monotime());
  sleep(5);
 }
 if (!handoff) restore_client(fd, &active_cfg, &client_disabled);
 close(fd); close(lock);
 return 0;
}
#else
void start_ykl1_recovery(void) {}
int ykl1_recover_main(int argc, char **argv) { (void)argc; (void)argv; return 1; }
#endif
