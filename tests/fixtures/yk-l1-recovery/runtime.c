#include <assert.h>
#include <stdarg.h>
#include "worker.c"
static int scenario, enabled, radio_on, changed, linked;
static int disabled, attempts, channels, enable_calls, failed_channel, querying;
static unsigned long now;
static unsigned long first_attempt_at;
static int target_channel, restarts, probes;
static int status_writes, log_count, reachable_logs, unreachable_logs;
int mock_open(const char *s,int f,...) {(void)s;(void)f;return 3;}
int mock_close(int fd) {(void)fd;return 0;}
int mock_flock(int fd,int mode) {(void)fd;(void)mode;return 0;}
int mock_daemon(int a,int b) {(void)a;(void)b;return 0;}
int mock_socket(int a,int b,int c) {(void)a;(void)b;(void)c;return 4;}
int mock_prctl(int p,...) {(void)p;return 0;}
void mock_signal(int n,void(*f)(int)) {(void)n;(void)f;}
int mock_sysinfo(struct sysinfo *s) {memset(s,0,sizeof(*s));s->uptime=now;return 0;}
FILE *mock_fopen(const char *p,const char *m) {(void)p;(void)m;status_writes++;return NULL;}
int nvram_set_temp(const char *key,const char *val) {(void)key;(void)val;return 0;}
int nvram_set_int_temp(const char *key,int val) {
 if (!strcmp(key,"ykl1_target_channel")) {
  if (val && scenario==2 && !failed_channel) {failed_channel=1;return -1;}
  target_channel=val;
 }
 return 0;
}
void notify_rc(const char *event) {
 assert(!strcmp(event,"restart_wifi_rt") && target_channel==11);
 restarts++;channels++;disabled=0;linked=1;
}
int ykl1_probe_gateway(const char *iface,const char *gw) {
 (void)gw;assert(!strcmp(iface,"br0"));probes++;
 if (scenario==16) return 0; /* nonzero BSSID but broken data path */
 if (scenario==19 || scenario==23) return probes%2 ? 0 : 1;
 if (scenario==17) return -1; /* probe errors never prove failure */
 return linked ? 1 : 0;
}
int get_ap_mode(void) {return 1;}
int nvram_get_int(const char *key) {
 if (!strcmp(key,"ykl1_recovery_hold") && scenario==18) return 180;
 if (!strcmp(key,"rt_channel") && scenario==21) return attempts ? 4 : 7;
 if (!strcmp(key,"rt_mode_x")) return 3;
 if (!strcmp(key,"rt_radio_x")) return radio_on;
 return 0;
}
int nvram_match(const char *key,const char *value) {
 return !strcmp(key,"ykl1_recovery") && !strcmp(value,"0") && !enabled;
}
char *nvram_safe_get(const char *key) {
 if (!strcmp(key,"rt_sta_ssid")) return changed ? "xyz" : "abc";
 if (!strcmp(key,"rt_sta_bssid")) return "02:01:02:03:04:05";
 return "";
}
int is_interface_up(const char *name) {(void)name;return radio_on;}
int pids(const char *name) {(void)name;return 0;}
int eval(const char *name) {(void)name;return 0;}
int get_apcli_connected(const char *name) {(void)name;return linked;}
void logmessage(const char *name,const char *fmt,...) {
 (void)name;log_count++;
 if (!strcmp(fmt,"%s channel=%u")) {
  va_list args;const char *state;va_start(args,fmt);state=va_arg(args,const char *);
  if (!strcmp(state,"gateway-reachable")) reachable_logs++;
  if (!strcmp(state,"gateway-unreachable")) unreachable_logs++;
  va_end(args);
 }
}
unsigned mock_sleep(unsigned seconds) {
 now+=seconds; assert(now<(scenario>=22 && scenario<=23 ? 4000 : 1000));
 if (scenario>=22 && scenario<=23) {if (now>=3600) quitting=1;return 0;}
 /* Scenario 24: association completes within the boot grace (late join).
  * Scenario 26: transient 10-second association blip on an otherwise healthy
  * link. Scenario 27: permanent deauth/MAC kick after a healthy probe. */
 if (scenario==24 && now>=25) linked=1;
 if (scenario==26 && now>=60) linked=1;
 else if (scenario==26 && now>=50) linked=0;
 if (scenario==27 && now>=65) linked=0;
 if (querying && seconds==1) {
  if (scenario==3) quitting=1;
  if (scenario==4) enabled=0;
  if (scenario==5) {radio_on=0;quitting=1;}
  if (scenario==6) {changed=1;quitting=1;}
 }
 if ((linked && now>=100) || now>=220 || (!enabled && now>=60)) quitting=1;
 return 0;
}
int mock_ioctl(int fd,unsigned long cmd,void *arg) {
 struct iwreq *wrq=arg;
 (void)fd;
 if (cmd==RTPRIV_IOCTL_SET) {
  const char *text=wrq->u.data.pointer;
  assert(strcmp(text,"ApCliAutoConnect=1"));
  if (!strcmp(text,"ApCliEnable=0")) disabled=1;
  if (!strcmp(text,"Channel=11")) {
   if (scenario==2 && !failed_channel) {failed_channel=1;return -1;}
   channels++;
  }
  if (!strcmp(text,"ApCliEnable=1")) {
   enable_calls++;disabled=0;
   if (channels) linked=1;
  }
  return 0;
 }
 assert(cmd==RTPRIV_IOCTL_GSITESURVEY && wrq->u.data.flags==YK_RECOVERY_FLAG);
 {
  struct yk_scan *q=wrq->u.data.pointer;
  if (q->action==YK_SCAN_START) {
   attempts++;
   if (!first_attempt_at) first_attempt_at=now;
   if (scenario==8) {q->accepted=0;return 0;}
   if (scenario==9) {wrq->u.data.length=0;return 0;}
   q->accepted=1;q->scanning=1;q->serial=1;querying=1;
  } else {
   querying=0;
   if (scenario==7) return -1;
   if (scenario==10) {q->scanning=1;return 0;}
   q->scanning=0;q->found=1;q->preferred_seen=1;q->channel=11;
   if (scenario==11) q->channel=0;
   if (scenario==14) {q->preferred_seen=0;q->found=q->allow_fallback;}
   if (scenario==15) {assert(!q->allow_fallback);q->found=0;}
   memcpy(q->bssid,q->preferred,6);
  }
 }
 return 0;
}
int main(void) {
 for (scenario=0;scenario<=27;scenario++) {
  enabled=(scenario!=13);radio_on=1;changed=disabled=attempts=channels=enable_calls=0;
  failed_channel=querying=quitting=0;target_channel=restarts=probes=0;
  first_attempt_at=0;
  status_writes=log_count=reachable_logs=unreachable_logs=0;now=0;
  linked=(scenario==0 || scenario==16 || scenario==17 || scenario==19 ||
          scenario==26 || scenario==27 || (scenario>=22 && scenario<=23));
  assert(ykl1_recover_main(0,NULL)==0);
  if (scenario==0) assert(!attempts && !disabled && !channels);
  if (scenario==1) assert(attempts==1 && channels==1 && linked && !disabled);
  if (scenario==2) assert(attempts==2 && failed_channel && linked && !disabled);
  if (scenario==3 || scenario==4) assert(!channels && !disabled && enable_calls==1);
  if (scenario==5 || scenario==6) assert(!channels && disabled && !enable_calls);
  if (scenario>=7 && scenario<=11) assert(attempts>=2 && !channels && !disabled);
  if (scenario==12) assert(linked && !disabled); /* repeated ordinary recovery */
  if (scenario==13) assert(!attempts && !disabled);
  if (scenario==14) assert(attempts==3 && linked && !disabled);
  if (scenario==15) assert(attempts>=2 && !channels && !disabled);
  if (scenario==16) assert(probes>=3 && restarts==1 && attempts==1);
  if (scenario==17) assert(probes && !restarts && !attempts);
  if (scenario==18) assert(now>=180 && restarts==1);
  if (scenario==19) assert(probes>=2 && !restarts && !attempts);
  if (scenario==21) assert(restarts==1 && attempts==2);
  if (scenario==24) assert(!attempts && !restarts && !disabled);
  /* Stale stored channel: the directed scan must start within the boot grace
   * (30s + one 5s poll), not after the historical 45-second window. */
  if (scenario==25) assert(attempts==1 && restarts==1 &&
                           first_attempt_at && first_attempt_at<=40);
  /* A transient association blip shorter than the debounce must not scan. */
  if (scenario==26) assert(!attempts && !restarts);
  /* Permanent deauth/MAC kick after a good probe: stale positive probe must
   * expire within one poll, so the scan starts by 65+5+15+... <= 82s. */
  if (scenario==27) assert(attempts==1 && restarts==1 &&
                           first_attempt_at>=65 && first_attempt_at<=82);
  if (scenario>=22 && scenario<=23) {
   assert(!attempts && !restarts && reachable_logs==1 && !unreachable_logs);
   assert(status_writes>=60 && log_count<=4); /* one hour, not 60 syslog entries */
  }
 }
 return 0;
}
