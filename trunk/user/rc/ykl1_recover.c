/* YK-L1 wireless-cable recovery: scan only after sustained link loss, then use
 * the tested fixed-channel reinitialization sequence. Never writes NVRAM. */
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

#if defined(USE_YKL1_RECOVERY)
static volatile sig_atomic_t quitting;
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
static void event(const char *state, unsigned channel)
{
 FILE *f = fopen("/tmp/ykl1-recovery.status", "w");
 if (f) {
  fprintf(f, "uptime=%lu state=%s channel=%u\n", monotime(), state, channel);
  fclose(f);
 }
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
 memset(&policy, 0, sizeof(policy)); policy.next = monotime() + 45;
 event("startup-grace", 0);
 while (!quitting) {
  struct yk_scan q, cfg;
  unsigned poll;
  int enabled = settings(&cfg);
  int linked = enabled && get_apcli_connected(IFNAME_2G_APCLI);
  if (enabled != was_enabled) {
   if (!enabled) event(nvram_match("ykl1_recovery", "0") ? "disabled" : "inactive", 0);
   else if (was_enabled == 0) event("enabled", 0);
   was_enabled = enabled;
  }
  if (linked && !was_linked) event("link-up", 0);
  was_linked = linked;
  if (!enabled) restore_client(fd, &active_cfg, &client_disabled);
  if (!yk_due(&policy, monotime(), enabled, linked)) { sleep(5); continue; }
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
   char channel[8], bssid[18];
   snprintf(channel, sizeof(channel), "%u", q.channel);
   snprintf(bssid, sizeof(bssid), "%02x:%02x:%02x:%02x:%02x:%02x",
    q.bssid[0], q.bssid[1], q.bssid[2], q.bssid[3], q.bssid[4], q.bssid[5]);
   /* Always reinitialize, including when scan found the old channel. This is
    * intentionally outside the driver's scan-completion callback. */
   if (set_value(fd, "ApCliEnable", "0") || set_value(fd, "Channel", channel) ||
       set_value(fd, "ApCliBssid", bssid) || set_value(fd, "ApCliEnable", "1")) {
    event("reconnect-command-failed", q.channel);
    goto retry;
   }
   client_disabled = 0;
   event(q.preferred_seen ? "connecting-preferred" : "connecting-fallback", q.channel);
   policy.next = monotime() + 60;
  }
  sleep(5);
  continue;
retry:
  /* Never leave the STA disabled on an error, but respect radio/config changes. */
  restore_client(fd, &active_cfg, &client_disabled);
  yk_failed(&policy, monotime());
  sleep(5);
 }
 restore_client(fd, &active_cfg, &client_disabled);
 close(fd); close(lock);
 return 0;
}
#else
void start_ykl1_recovery(void) {}
int ykl1_recover_main(int argc, char **argv) { (void)argc; (void)argv; return 1; }
#endif
