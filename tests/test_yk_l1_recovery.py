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
#define IFNAME_2G_APCLI "apcli0"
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
        for forbidden in ('nvram_set', 'nvram_commit', 'system(', 'doSystem(', 'ping ', 'brctl ', 'ifconfig '):
            self.assertNotIn(forbidden, worker)
        self.assertIn('unchanged(&cfg)', worker)
        self.assertIn('policy.misses >= 2', worker)
        self.assertIn('flock(lock, LOCK_EX | LOCK_NB)', worker)
        self.assertIn('set_value(fd, "Channel", channel)', worker)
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
                     '-DBOARD_2G_IN_SOC=1', '-DUSE_RT2860V2_AP', '-DUSE_MTK_ESW']
            includes = [RC, ROOT/'trunk/user/shared', ROOT/'trunk/user/shared/include',
                        ROOT/'trunk/user/wireless_tools', DRIVER/'include',
                        ROOT/'trunk/linux-3.4.x/drivers/net/raeth']
            for unit in ('net_wifi.c', 'watchdog.c', 'ykl1_recover.c', 'rc.c', 'net_lan.c'):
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
#define IFNAME_2G_APCLI "apcli0"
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
