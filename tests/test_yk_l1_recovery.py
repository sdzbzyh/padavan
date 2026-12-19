"""Compile the shared selection/scheduling code and the actual worker on the host."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'trunk/proprietary/rt_wifi/rtsoc/2.7.X.X/rt2860v2'
RC = ROOT / 'trunk/user/rc'


class RecoveryTests(unittest.TestCase):
    def compile_run(self, program, extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            src, exe = Path(tmp) / 'test.c', Path(tmp) / 'test'
            src.write_text(program)
            subprocess.run(['cc', '-std=gnu99', '-Wall', '-Wextra', '-Werror',
                            '-I'+str(DRIVER / 'include'), '-I'+str(RC),
                            *extra, str(src), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    def test_candidate_and_retry_policy(self):
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
/* The proprietary driver redefines __inline this way. */
#define __inline static inline
#include "ykl1_recovery.h"
#include "ykl1_recover_policy.h"
int main(void) {
 struct yk_scan q, original;
 struct yk_policy p = {0,0,0,45};
 unsigned char pref[6] = {2,1,2,3,4,5}, other[6] = {2,1,2,3,4,6};
 unsigned i;
 memset(&q,0,sizeof(q)); q.ssid_len=3; memcpy(q.ssid,"abc",3);
 memcpy(q.preferred,pref,6); original=q;
 yk_consider(&q,11,(unsigned char*)"abc",3,other,-30,1);
 assert(!q.found); /* no fallback until policy permits it */
 q.allow_fallback=1;
 yk_consider(&q,11,(unsigned char*)"abc",3,other,-30,1);
 assert(q.found && q.channel==11);
 yk_consider(&q,6,(unsigned char*)"abc",3,pref,-80,1);
 assert(q.preferred_seen && q.channel==6 && yk_equal(q.bssid,pref,6));
 yk_consider(&q,11,(unsigned char*)"abc",3,other,-20,1);
 assert(q.channel==6); /* stronger fallback cannot replace preferred */
 q=original; q.allow_fallback=1;
 yk_consider(&q,11,(unsigned char*)"abc",3,other,-30,1);
 yk_consider(&q,4,(unsigned char*)"abc",3,pref,-80,0);
 assert(q.preferred_seen && !q.found); /* auth mismatch is not absence */
 q=original; q.allow_fallback=1;
 yk_consider(&q,4,(unsigned char*)"abcd",4,other,-30,1); assert(!q.found);
 yk_consider(&q,0,(unsigned char*)"abc",3,other,-30,1); assert(!q.found);
 yk_consider(&q,15,(unsigned char*)"abc",3,other,-30,1); assert(!q.found);
 memset(q.ssid,0xe9,32); q.ssid_len=32;
 yk_consider(&q,13,q.ssid,32,other,-40,1); assert(q.found && q.channel==13);
 assert(!yk_due(&p,5,1,0)); assert(!yk_due(&p,10,1,0));
 assert(!yk_due(&p,15,1,0)); assert(yk_due(&p,45,1,0));
 yk_failed(&p,45); assert(p.next==55);
 yk_failed(&p,55); assert(p.next==75);
 for(i=0;i<20;i++) yk_failed(&p,100);
 assert(p.next==220 && p.failures==5);
 assert(!yk_due(&p,300,1,1) && !p.failures && !p.down);
 assert(!yk_due(&p,305,1,0)); assert(!yk_due(&p,310,1,0));
 assert(yk_due(&p,315,1,0));
 assert(!yk_due(&p,400,0,0) && !p.down); /* disabled never scans */
 return 0;
}
''')

    def test_worker_compiles_with_target_interfaces(self):
        # Compile the complete production worker; only router-library declarations
        # are replaced. This is a host syntax/interface check, not a hardware test.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'iwlib.h').write_text('#include <linux/wireless.h>\n')
            (tmp / 'ralink_priv.h').write_text('#define RTPRIV_IOCTL_SET (SIOCIWFIRSTPRIV+2)\n#define RTPRIV_IOCTL_GSITESURVEY (SIOCIWFIRSTPRIV+13)\n')
            (tmp / 'mock_rc.h').write_text('''
#define IFNAME_BR "br0"
#define IFNAME_2G_APCLI "apcli0"
int nvram_set_temp(const char *, const char *);
int nvram_set_int_temp(const char *, int);
void notify_rc(const char *);
int get_ap_mode(void);
int nvram_get_int(const char *);
int nvram_match(const char *, const char *);
char *nvram_safe_get(const char *);
int is_interface_up(const char *);
int pids(const char *);
int eval(const char *);
int get_apcli_connected(const char *);
void logmessage(const char *, const char *, ...);
''')
            src = tmp / 'worker.c'
            src.write_text((RC / 'ykl1_recover.c').read_text().replace('"rc.h"', '"mock_rc.h"'))
            subprocess.run(['cc', '-std=gnu99', '-Wall', '-Wextra', '-Werror',
                            '-DUSE_YKL1_RECOVERY', '-I'+str(tmp), '-I'+str(RC),
                            '-I'+str(DRIVER / 'include'), '-c', str(src), '-o', str(tmp/'worker.o')], check=True)

    def test_no_persistent_mutations(self):
        worker = (RC / 'ykl1_recover.c').read_text()
        for forbidden in ('nvram_set(', 'nvram_set_int(', 'nvram_commit', 'system(', 'doSystem(', 'ping ', 'brctl ', 'ifconfig '):
            self.assertNotIn(forbidden, worker)
        self.assertIn('unchanged(&cfg)', worker)
        self.assertIn('policy.misses >= 2', worker)
        self.assertIn('flock(lock, LOCK_EX | LOCK_NB)', worker)
        self.assertIn('notify_rc("restart_wifi_rt")', worker)
        self.assertNotIn('set_value(fd, "Channel"', worker)
        self.assertNotIn('get_site_survey', worker)  # no text parsing

    def test_actual_driver_binary_adapter(self):
        source = (DRIVER / 'common/cmm_info.c').read_text()
        helper = 'static VOID Ykl1RecoverySurvey(' + source.split('static VOID Ykl1RecoverySurvey(', 1)[1].split('\n#endif', 1)[0]
        entry = (DRIVER/'os/linux/ap_ioctl.c').read_text()
        start = entry.index('\twrq->u.data.pointer = wrqin->u.data.pointer;')
        marshalling = entry[start:entry.index('\n\tpIoctlConfig->Status', start)]
        helper += r"""
static void through_ioctl(ADAPTER *a, RTMP_IOCTL_INPUT_STRUCT *wrqin) {
 RTMP_IOCTL_INPUT_STRUCT rt_wrq,*wrq=&rt_wrq;unsigned org_len;
 memset(&rt_wrq,0xa5,sizeof(rt_wrq));
MARSHAL
 if (wrq->u.data.flags==YK_RECOVERY_FLAG) Ykl1RecoverySurvey(a,wrq);
 else wrq->u.data.length=0; /* legacy text survey cannot fit in 55 bytes */
 if (wrq->u.data.length!=org_len) wrqin->u.data.length=wrq->u.data.length;
}
""".replace('MARSHAL', marshalling)
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
/* The proprietary driver redefines __inline this way. */
#define __inline static inline
#include "ykl1_recovery.h"
#include <stdio.h>
#define printk printf
#define VOID void
#define MAX_APCLI_NUM 1
#define INT_APCLI 7
#define FALSE 0
#define SCAN_ACTIVE 1
#define fRTMP_ADAPTER_INTERRUPT_IN_USE 1
#define RTMP_TEST_FLAG(a,b) ((void)(b), (a)->up)
#define NdisZeroMemory(a,n) memset(a,0,n)
#define NdisCopyMemory(a,b,n) memcpy(a,b,n)
#define copy_from_user(a,b,n) (memcpy(a,b,n),0)
#define copy_to_user(a,b,n) (memcpy(a,b,n),0)
typedef struct {unsigned ioctl_if_type, ioctl_if;} COOKIE, *POS_COOKIE;
typedef struct {int dummy;} CLI, *PAPCLI_STRUCT;
typedef struct {unsigned SsidLength; unsigned char Ssid[32];} NDIS_802_11_SSID;
typedef struct {unsigned char Channel,Ssid[32],SsidLen,Bssid[6];signed char Rssi;
 int AuthMode,AuthModeAux,WepStatus,WPA,WPA2;} BSS, *PBSS_ENTRY;
typedef struct {void *OS_Cookie; int scanning,up;
 struct {struct {unsigned CurrState;} ApSyncMachine;} Mlme;
 struct {CLI ApCliTab[1];int ApCliAutoConnectRunning,bImprovedScan,Ykl1SurveyPending;unsigned char Ykl1SurveySerial;} ApCfg;
 struct {unsigned BssNr; BSS BssEntry[3];} ScanTab;} ADAPTER, *PRTMP_ADAPTER;
typedef struct {union {struct {unsigned length,flags;void *pointer;} data;} u;} RTMP_IOCTL_INPUT_STRUCT;
static int ApScanRunning(ADAPTER *a) {return a->scanning;}
static int survey_mode=1;
static int ApSiteSurvey(ADAPTER *a, NDIS_802_11_SSID *s, int type, int sel) {
 assert(s->SsidLength==3 && !memcmp(s->Ssid,"abc",3)); assert(type==SCAN_ACTIVE && !sel);
 if (!survey_mode) return 0;
 a->scanning=(survey_mode==1); a->ApCfg.Ykl1SurveyPending=(survey_mode==2);
 a->ApCfg.Ykl1SurveySerial++; a->ScanTab.BssNr=0; return 1;
}
static int ApcliCompareAuthEncryp(CLI *c,int auth,int aux,int enc,int wpa) {
 (void)c;(void)auth;(void)aux;(void)enc;return wpa;
}
HELPER
int main(void) {
 COOKIE cookie={INT_APCLI,0}; ADAPTER a; struct yk_scan q;
 RTMP_IOCTL_INPUT_STRUCT wrq;
 memset(&a,0,sizeof(a)); a.OS_Cookie=&cookie; a.up=1;
 memset(&q,0,sizeof(q)); q.version=1;q.ssid_len=3;memcpy(q.ssid,"abc",3);
 q.action=YK_SCAN_START;
 memset(&wrq,0,sizeof(wrq));wrq.u.data.pointer=&q;wrq.u.data.length=sizeof(q);
 wrq.u.data.flags=YK_RECOVERY_FLAG;
 through_ioctl(&a,&wrq);
 assert(wrq.u.data.length==sizeof(q));
 assert(q.accepted && q.scanning && q.serial==1 && !a.ApCfg.bImprovedScan);
 q.action=YK_SCAN_QUERY; Ykl1RecoverySurvey(&a,&wrq); assert(q.scanning && !q.found);
 a.scanning=0; a.ScanTab.BssNr=1;
 a.ScanTab.BssEntry[0].Channel=11; a.ScanTab.BssEntry[0].SsidLen=3;
 memcpy(a.ScanTab.BssEntry[0].Ssid,"abc",3);a.ScanTab.BssEntry[0].WPA2=1;
 a.ScanTab.BssEntry[0].Bssid[0]=2;
 Ykl1RecoverySurvey(&a,&wrq);assert(q.found && q.channel==11 && !q.scanning);
 /* MLME may already be running: enqueue succeeds before dispatch. */
 survey_mode=2;q.action=YK_SCAN_START;
 Ykl1RecoverySurvey(&a,&wrq);
 assert(q.accepted && q.scanning && !a.scanning && a.ApCfg.Ykl1SurveyPending);
 q.action=YK_SCAN_QUERY;Ykl1RecoverySurvey(&a,&wrq);
 assert(q.scanning && !q.found); /* no premature cache selection */
 a.ApCfg.Ykl1SurveyPending=0;a.scanning=1;
 Ykl1RecoverySurvey(&a,&wrq);assert(q.scanning);
 a.scanning=0;
 survey_mode=0;q.action=YK_SCAN_START;
 Ykl1RecoverySurvey(&a,&wrq);assert(!q.accepted);
 q.action=YK_SCAN_QUERY;
 a.ApCfg.Ykl1SurveySerial++;
 Ykl1RecoverySurvey(&a,&wrq);assert(!wrq.u.data.length); /* stale scan */
 wrq.u.data.length=sizeof(q);q.action=YK_SCAN_START;q.version=9;
 Ykl1RecoverySurvey(&a,&wrq);assert(!wrq.u.data.length); /* unknown ABI */
 wrq.u.data.length=sizeof(q);q.version=1;q.ssid_len=33;
 Ykl1RecoverySurvey(&a,&wrq);assert(!wrq.u.data.length); /* bad bounds */
 return 0;
}
'''.replace('HELPER', helper))

    def test_legacy_unicode_format_buffer(self):
        source = (DRIVER / 'common/cmm_info.c').read_text()
        self.assertIn('Ssid[2 * MAX_LEN_OF_SSID + 3]', source)
        self.assertIn('if ((strlen(msg) + max_len) >= BufLen)', source)
        self.assertIn('if (BufLen < max_len + 1)', source)

    def test_actual_project_headers_for_changed_rc_units(self):
        # Do not mock rc.h here: the earlier mock-only test missed SIGTERM and
        # the nonexistent killall C API in net_wifi.c. glibc no longer declares
        # uClibc's stime(), so provide that one declaration for a syntax check.
        with tempfile.TemporaryDirectory() as tmp:
            shim = Path(tmp) / 'host-time.h'
            shim.write_text('#include <time.h>\nextern int stime(const time_t *);\n')
            flags = ['-DUSE_YKL1_RECOVERY', '-DUSE_YKL1_BRIDGE', '-DBOARD_YKL1',
                     '-DBOARD_HAS_2G_RADIO=1', '-DBOARD_HAS_5G_RADIO=0',
                     '-DBOARD_2G_IN_SOC=1', '-DBOARD_5G_IN_SOC=0', '-DUSE_RT2860V2_AP', '-DUSE_MTK_ESW']
            includes = [RC, ROOT/'trunk/user/shared', ROOT/'trunk/user/shared/include',
                        ROOT/'trunk/user/wireless_tools', DRIVER/'include',
                        ROOT/'trunk/linux-3.4.x/drivers/net/raeth']
            for unit in ('net_wifi.c', 'watchdog.c', 'ykl1_recover.c', 'rc.c', 'net_lan.c', 'ralink.c', 'ykl1_recover_arp.c', 'services.c', 'services_ex.c'):
                with self.subTest(unit=unit):
                    subprocess.run(['cc', '-fsyntax-only', '-Werror=implicit-function-declaration',
                                    '-include', str(shim), *flags,
                                    *['-I'+str(path) for path in includes],
                                    '-idirafter', '/usr/include/linux', str(RC/unit)], check=True)

    def test_complete_worker_recovery_and_cleanup_paths(self):
        import shutil
        fixture = ROOT / 'tests/fixtures/yk-l1-recovery'
        with tempfile.TemporaryDirectory() as temp:
            tmp = Path(temp)
            shutil.copyfile(fixture/'mock_sys.h', tmp/'mock_sys.h')
            shutil.copyfile(fixture/'runtime.c', tmp/'runtime.c')
            (tmp/'iwlib.h').write_text('#include <linux/wireless.h>\n')
            (tmp/'ralink_priv.h').write_text('#define RTPRIV_IOCTL_SET (SIOCIWFIRSTPRIV+2)\n#define RTPRIV_IOCTL_GSITESURVEY (SIOCIWFIRSTPRIV+13)\n')
            (tmp/'mock_rc.h').write_text('''
#define IFNAME_BR "br0"
#define IFNAME_2G_APCLI "apcli0"
int nvram_set_temp(const char *, const char *);
int nvram_set_int_temp(const char *, int);
void notify_rc(const char *);
int get_ap_mode(void);
int nvram_get_int(const char *);
int nvram_match(const char *, const char *);
char *nvram_safe_get(const char *);
int is_interface_up(const char *);
int pids(const char *);
int eval(const char *);
int get_apcli_connected(const char *);
void logmessage(const char *, const char *, ...);
''')
            worker = (RC/'ykl1_recover.c').read_text().replace('"rc.h"', '"mock_rc.h"')
            worker = worker.replace('#include "ykl1_recover_policy.h"', '#include "ykl1_recover_policy.h"\n#include "mock_sys.h"')
            (tmp/'worker.c').write_text(worker)
            exe = tmp/'runtime'
            subprocess.run(['cc', '-std=gnu99', '-Wall', '-Wextra', '-Werror',
                            '-DUSE_YKL1_RECOVERY', '-I'+str(tmp), '-I'+str(RC),
                            '-I'+str(DRIVER/'include'), str(tmp/'runtime.c'), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True, timeout=10)

    def test_real_scan_enqueue_acceptance(self):
        source = (DRIVER / 'ap/ap_sync.c').read_text()
        scan = source[source.index('BOOLEAN ApSiteSurvey('):source.index('\nBOOLEAN ApScanRunning(')]
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
#define IN
#define BOOLEAN int
#define UCHAR unsigned char
#define APCLI_SUPPORT
#define TRUE 1
#define FALSE 0
#define MAX_LEN_OF_SSID 32
#define fRTMP_ADAPTER_BSS_SCAN_IN_PROGRESS 1
#define AP_SYNC_IDLE 0
#define BSS_ANY 1
#define AP_SYNC_STATE_MACHINE 1
#define APMT2_MLME_SCAN_REQ 1
#define DBGPRINT(...)
#define RTMP_TEST_FLAG(a,f) ((void)(f),(a)->busy)
#define RTMPZeroMemory memset_zero
#define NdisMoveMemory memcpy
#define RTMP_MLME_HANDLER(a) ((void)(a)) /* another handler owns dispatch */
typedef struct {unsigned SsidLength;unsigned char Ssid[32];} SSID,*PNDIS_802_11_SSID;
typedef struct {unsigned char Ssid[32],SsidLen,BssType,ScanType;} MLME_SCAN_REQ_STRUCT;
typedef struct {int busy,queued;
 struct {unsigned char Ykl1SurveySerial;int Ykl1SurveyPending,bAutoChannelAtBootup;} ApCfg;
 struct {struct {int CurrState;} ApSyncMachine;} Mlme;
 int ScanTab;} ADAPTER,*PRTMP_ADAPTER;
static void memset_zero(void *p,unsigned n) {memset(p,0,n);}
static void AsicDisableSync(ADAPTER *a) {(void)a;}
static void BssTableInit(int *t) {*t=0;}
static int queue_ok;
static int MlmeEnqueue(ADAPTER *a,int machine,int msg,unsigned n,void *data,int priv) {
 (void)machine;(void)msg;(void)n;(void)data;(void)priv;
 a->queued=queue_ok;return queue_ok;
}
SCAN
int main(void) {
 ADAPTER a;SSID s;memset(&a,0,sizeof(a));memset(&s,0,sizeof(s));
 s.SsidLength=3;memcpy(s.Ssid,"abc",3);
 queue_ok=1;
 assert(ApSiteSurvey(&a,&s,1,0));
 assert(a.queued && a.ApCfg.Ykl1SurveyPending && a.Mlme.ApSyncMachine.CurrState==0);
 a.ApCfg.Ykl1SurveyPending=0;queue_ok=0;
 assert(!ApSiteSurvey(&a,&s,1,0) && !a.ApCfg.Ykl1SurveyPending);
 a.busy=1;queue_ok=1;
 assert(!ApSiteSurvey(&a,&s,1,0));
 return 0;
}
'''.replace('SCAN\n', scan+'\n'))

    def test_actual_bridge_boot_finishes_main_before_client(self):
        source = (RC/'net_lan.c').read_text()
        body = source[source.index('void\ninit_bridge('):source.index('\nvoid\nconfig_bridge(')]
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
#include <stdarg.h>
#include <stddef.h>
#define USE_YKL1_BRIDGE
#define BOARD_2G_IN_SOC 1
#define BOARD_HAS_5G_RADIO 0
#define BOARD_RAM_SIZE 128
#define IFNAME_MAC "eth2"
#define IFNAME_LAN "eth2.1"
#define IFNAME_BR "br0"
#define IFNAME_2G_MAIN "ra0"
#define IFUP 1
#define SWAPI_WAN_BRIDGE_DISABLE_WAN 0
#define SWAPI_WAN_BWAN_ISOLATION_NONE 0
static int mode=3,radio=1,main_up,final_profile,client_calls,bridge_up;
static int get_enabled_radio_rt(void) {return radio;}
static int get_mode_radio_rt(void) {return mode;}
static char *nvram_safe_get(const char *key) {(void)key;return "54:36:9b:11:d4:41";}
static void switch_config_vlan(int n) {(void)n;}
static void phy_bridge_mode(int a,int b) {(void)a;(void)b;}
static void set_interface_hwaddr(const char *n,const char *a) {(void)n;(void)a;}
static void ifconfig(const char *n,int f,void *a,void *b) {
 (void)f;(void)a;(void)b;if (!strcmp(n,"br0")) bridge_up=1;
}
static void switch_config_base(void) {}
static void switch_config_storm(void) {}
static void switch_config_link(void) {}
static void phy_ports_power(int n) {(void)n;}
static void gen_ralink_config_2g(int bootstrap) {final_profile=!bootstrap;}
static void doSystem(const char *fmt,const char *name,const char *state) {
 (void)fmt;assert(!strcmp(name,"ra0")); main_up=!strcmp(state,"up");
}
static void br_add_del_bridge(const char *n,int a) {(void)n;(void)a;}
static void br_set_stp(const char *n,int a) {(void)n;(void)a;}
static void br_set_fd(const char *n,int a) {(void)n;(void)a;}
static void br_add_del_if(const char *n,const char *i,int a) {(void)n;(void)i;(void)a;}
static void start_wifi_ap_rt(int on) {(void)on;}
static void start_wifi_wds_rt(int on) {(void)on;}
static void start_wifi_apcli_rt(int on) {
 client_calls++;
 if (mode==3) assert(!main_up && final_profile && bridge_up);
 (void)on;
}
static void sleep(int n) {(void)n;}
static void usleep(int n) {(void)n;}
static void update_vga_clamp_rt(int n) {(void)n;}
static void restart_guest_lan_isolation(void) {}
static void nvram_set_int_temp(const char *n,int a) {(void)n;(void)a;}
BODY
int main(void) {
 init_bridge(1);assert(client_calls==1 && !main_up && final_profile);
 mode=0;client_calls=0;init_bridge(1);assert(client_calls==1);
 mode=3;radio=0;client_calls=0;init_bridge(1);assert(client_calls==1 && !main_up);
 return 0;
}
'''.replace('BODY', body))

    def test_actual_ioctl_request_marshalling_preserves_flags(self):
        source = (DRIVER/'os/linux/ap_ioctl.c').read_text()
        start = source.index('\twrq->u.data.pointer = wrqin->u.data.pointer;')
        end = source.index('\n\tpIoctlConfig->Status', start)
        marshalling = source[start:end]
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
#include <linux/wireless.h>
#include "ykl1_recovery.h"
/* Exercise the actual production marshalling, not a mock ioctl that skips it. */
static unsigned forward(struct iwreq *wrqin) {
 struct iwreq rt_wrq, *wrq=&rt_wrq;
 unsigned org_len;
 memset(&rt_wrq,0xa5,sizeof(rt_wrq));
MARSHAL
 assert(wrq->u.data.pointer==wrqin->u.data.pointer);
 assert(org_len==wrqin->u.data.length);
 return wrq->u.data.flags;
}
int main(void) {
 struct iwreq in;struct yk_scan q;unsigned i;
 const unsigned flags[]={YK_RECOVERY_FLAG,0,1,0xffff};
 memset(&in,0,sizeof(in));memset(&q,0,sizeof(q));
 in.u.data.pointer=&q;in.u.data.length=sizeof(q);
 for (i=0;i<sizeof(flags)/sizeof(flags[0]);i++) {
  in.u.data.flags=flags[i];assert(forward(&in)==flags[i]);
 }
 return 0;
}
'''.replace('MARSHAL', marshalling))

    def test_fresh_arp_packet_validation(self):
        self.compile_run(r'''
#include <assert.h>
#include "ykl1_recover_arp.h"
int main(void) {
 unsigned char p[64],request[28],mac[6]={0x54,1,2,3,4,5};
 unsigned char ip[4]={192,168,6,2},gw[4]={192,168,6,1};
 unsigned char remote[6]={0x5c,1,2,3,4,5};unsigned i;
 yk_arp_request(request,mac,ip,gw);
 assert(request[7]==1 && !memcmp(request+8,mac,6) && !memcmp(request+24,gw,4));
 assert(!yk_arp_reply(request,28,mac,ip,gw)); /* never accept our own request */
 yk_arp_request(p,remote,gw,ip);p[7]=2;memcpy(p+18,mac,6);
 assert(yk_arp_reply(p,28,mac,ip,gw));
 for(i=0;i<28;i++) assert(!yk_arp_reply(p,i,mac,ip,gw));
 p[14]^=1;assert(!yk_arp_reply(p,28,mac,ip,gw));p[14]^=1;
 p[24]^=1;assert(!yk_arp_reply(p,28,mac,ip,gw));p[24]^=1;
 p[18]^=1;assert(!yk_arp_reply(p,28,mac,ip,gw));p[18]^=1;
 p[8]|=1;assert(!yk_arp_reply(p,28,mac,ip,gw));p[8]&=~1;
 p[2]=0x86;assert(!yk_arp_reply(p,28,mac,ip,gw));
 return 0;
}
''')

    def test_actual_gateway_probe_is_bounded_and_read_only(self):
        source=(RC/'ykl1_recover_arp.c').read_text()
        includes,body=source.split('int ykl1_probe_gateway(',1)
        self.compile_run(includes+r'''
#include <assert.h>
static int mode, ticks, sockets, sends, closed, selects;
static int fake_socket(int domain,int type,int protocol) {
 assert(domain==AF_PACKET && type==SOCK_DGRAM && protocol==htons(ETH_P_ARP));
 sockets++;return 5;
}
static int fake_ioctl(int fd,unsigned long cmd,struct ifreq *r) {
 (void)fd;
 if (cmd==SIOCGIFINDEX) {assert(!strcmp(r->ifr_name,"br0"));r->ifr_ifindex=7;}
 if (cmd==SIOCGIFHWADDR) memcpy(r->ifr_hwaddr.sa_data,"\x54\1\2\3\4\5",6);
 if (cmd==SIOCGIFADDR) inet_pton(AF_INET,"192.168.6.2",&((struct sockaddr_in *)&r->ifr_addr)->sin_addr);
 if (cmd==SIOCGIFNETMASK) inet_pton(AF_INET,"255.255.255.0",&((struct sockaddr_in *)&r->ifr_netmask)->sin_addr);
 return 0;
}
static int fake_bind(int fd,const struct sockaddr *a,socklen_t n) {(void)fd;(void)a;(void)n;return 0;}
static ssize_t fake_sendto(int fd,const void *p,size_t n,int flags,const struct sockaddr *a,socklen_t len) {
 (void)fd;(void)flags;(void)a;(void)len;assert(n==28 && ((const unsigned char*)p)[7]==1);sends++;return n;
}
static int fake_clock(clockid_t c,struct timespec *t) {
 assert(c==CLOCK_MONOTONIC);t->tv_sec=0;t->tv_nsec=ticks++ * 200000000L;return 0;
}
static int fake_select(int n,fd_set *r,void *w,void *e,struct timeval *t) {
 (void)n;(void)r;(void)w;(void)e;assert(t->tv_sec<=1);selects++;
 return mode==0 ? 0 : 1;
}
static ssize_t fake_recvfrom(int fd,void *buf,size_t n,int flags,struct sockaddr *a,socklen_t *len) {
 unsigned char ip[4]={192,168,6,2},gw[4]={192,168,6,1},remote[6]={0x5c,1,2,3,4,5};
 struct sockaddr_ll *peer=(struct sockaddr_ll *)a;unsigned char *p=buf;
 (void)fd;(void)n;(void)flags;(void)len;
 peer->sll_ifindex=7;peer->sll_pkttype=(mode==2 ? PACKET_OUTGOING : PACKET_HOST);
 yk_arp_request(p,remote,gw,ip);p[7]=2;memcpy(p+18,"\x54\1\2\3\4\5",6);
 if(mode==3) p[14]=1; /* unrelated ARP cannot satisfy probe */
 return 28;
}
static int fake_close(int fd) {assert(fd==5);closed++;return 0;}
#define socket fake_socket
#define ioctl fake_ioctl
#define bind fake_bind
#define sendto fake_sendto
#define clock_gettime fake_clock
#define select fake_select
#define recvfrom fake_recvfrom
#define close fake_close
int ykl1_probe_gateway('''+body+r'''
int main(void) {
 int m;
 assert(ykl1_probe_gateway("br0","")==-1 && sockets==0);
 for(m=0;m<4;m++) {
  mode=m;ticks=selects=0;
  assert(ykl1_probe_gateway("br0","192.168.6.1")== (m==1 ? 1 : 0));
  assert(ticks<=7 && selects<=5); /* unrelated packet stream still bounded */
 }
 assert(sends==4 && closed==4);
 assert(ykl1_probe_gateway("br0","192.168.7.1")==-1);
 assert(sends==4 && closed==5);
 return 0;
}
''')

    def test_runtime_profile_preserves_preference_and_rejects_stale_plan(self):
        self.compile_run(r'''
#include <assert.h>
#include <string.h>
static int enabled=1,mode=3,radio=1,channel=7,target=11;
static const char *ssid="abc",*pref="02:01:02:03:04:05";
static int nvram_match(const char *k,char *v) {(void)k;(void)v;return !enabled;}
static int nvram_get_int(const char *k) {
 if(!strcmp(k,"sw_mode") || !strcmp(k,"rt_mode_x")) return mode;
 if(!strcmp(k,"rt_radio_x")) return radio;
 if(!strcmp(k,"rt_channel")) return channel;
 if(!strcmp(k,"ykl1_target_source_channel")) return 7;
 if(!strcmp(k,"ykl1_target_channel")) return target;
 return 0;
}
static char *nvram_safe_get(const char *k) {
 if(!strcmp(k,"rt_sta_ssid")) return (char*)ssid;
 if(!strcmp(k,"ykl1_target_ssid")) return "abc";
 if(!strcmp(k,"rt_sta_bssid")) return (char*)pref;
 if(!strcmp(k,"ykl1_target_preferred")) return "02:01:02:03:04:05";
 return "";
}
#include "ykl1_recover_target.h"
int main(void) {
 assert(yk_target_valid()); /* selected channel need not equal stored channel */
 channel=4;assert(!yk_target_valid());channel=7;
 pref="02:01:02:03:04:06";assert(!yk_target_valid());pref="02:01:02:03:04:05";
 ssid="new";assert(!yk_target_valid());ssid="abc";
 enabled=0;assert(!yk_target_valid());enabled=1;
 radio=0;assert(!yk_target_valid());radio=1;
 mode=0;assert(!yk_target_valid());mode=3;
 target=0;assert(!yk_target_valid());target=15;assert(!yk_target_valid());
 return 0;
}
''')

    def test_status_refresh_writes_live_details_without_syslog(self):
        source=(RC/'ykl1_recover.c').read_text()
        events=source[source.index('static void write_status('):source.index('static int load_settings(')]
        self.compile_run(r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int health_assoc=1,health_arp=1;
static unsigned health_misses, logs;
static unsigned long now;
static FILE *saved;
static unsigned long monotime(void) {return now;}
static FILE *status_open(const char *p,const char *mode) {
 assert(!strcmp(p,"/tmp/ykl1-recovery.status") && !strcmp(mode,"w"));
 if(saved) fclose(saved);
 saved=tmpfile();assert(saved);return saved;
}
static int status_close(FILE *f) {assert(f==saved);return fflush(f);}
static void logmessage(const char *tag,const char *fmt,const char *state,unsigned ch) {
 assert(!strcmp(tag,"YK-L1 recovery") && !strcmp(fmt,"%s channel=%u"));
 assert(!strcmp(state,"scanning") && !ch);logs++;
}
#define fopen status_open
#define fclose status_close
EVENTS
#undef fclose
int main(void) {
 unsigned i;char line[256];
 for(i=0;i<100;i++) {now=i*60;write_status("gateway-reachable",0);}
 assert(!logs);rewind(saved);assert(fgets(line,sizeof(line),saved));
 assert(strstr(line,"uptime=5940 ") && strstr(line,"associated=1 arp=1 misses=0"));
 health_arp=0;health_misses=1;now++;
 write_status("associated-unverified",0);assert(!logs);
 rewind(saved);assert(fgets(line,sizeof(line),saved));assert(strstr(line,"arp=0 misses=1"));
 event("scanning",0);assert(logs==1);fclose(saved);
 return 0;
}
'''.replace('EVENTS',events))
