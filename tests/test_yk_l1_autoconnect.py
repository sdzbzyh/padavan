"""Host regression for the actual legacy driver's SSID candidate expression."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'trunk/proprietary/rt_wifi/rtsoc/2.7.X.X/rt2860v2/ap/ap_apcli.c'


class AutoConnectTests(unittest.TestCase):
    def test_exact_ssid_candidate_matching(self):
        source = DRIVER.read_text().split('BOOLEAN ApCliAutoConnectExec(', 1)[1]
        expression = re.search(r'if \((\(CfgSsidLen > 0\).*?)\n\t\t\{', source, re.S).group(1)
        expression = expression.rsplit(')', 1)[0]
        program = r'''
#include <string.h>
#include <assert.h>
#define NdisEqualMemory(a,b,n) (!memcmp(a,b,n))
#define MAX_LEN_OF_BSS_TABLE 64
struct entry { unsigned SsidLen; char Ssid[32]; };
struct table { unsigned BssNr; };
static int match(const char *pCfgSsid, unsigned CfgSsidLen, struct entry *pBssEntry) {
    struct table table = {0}, *pSsidBssTab = &table;
    return EXPRESSION;
}
int main(void) {
    struct entry exact = {3, "abc"}, longer = {4, "abcd"};
    struct entry shorter = {2, "ab"}, empty = {0, ""};
    struct entry utf8 = {6, "\xe6\xb5\x8b\xe8\xaf\x95"};
    assert(match("abc", 3, &exact));
    assert(!match("abc", 3, &longer));
    assert(!match("abc", 3, &shorter));
    assert(!match("", 0, &empty));
    assert(match(utf8.Ssid, 6, &utf8));
    return 0;
}
'''.replace('EXPRESSION', expression)
        with tempfile.TemporaryDirectory() as tmp:
            src, binary = Path(tmp) / 'match.c', Path(tmp) / 'match'
            src.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_bssid_lock_candidate_filter(self):
        source = DRIVER.read_text().split('BOOLEAN ApCliAutoConnectExec(', 1)[1]
        expression = re.search(r'if \((preferredSeen &&.*?)\)\n\t\t\tcontinue;', source, re.S).group(1)
        expression = expression.replace('pAd->ApCfg.ApCliTab[ifIdx].AutoConnectBssid', 'lock').replace('pBssEntry->Bssid', 'candidate')
        program = r'''
#include <string.h>
#include <assert.h>
#define MAC_ADDR_EQUAL(a,b) (!memcmp(a,b,6))

static int reject(int preferredSeen, const unsigned char *lock, const unsigned char *candidate) {
    return EXPRESSION;
}
int main(void) {
    unsigned char lock[6] = {2,1,2,3,4,5};
    unsigned char other[6] = {2,1,2,3,4,6};
    assert(!reject(1, lock, lock));
    assert(reject(1, lock, other));
    assert(!reject(0, lock, lock));
    assert(!reject(0, lock, other));
    /* A later scan still uses the original constraint, not a candidate. */
    assert(reject(1, lock, other));
    return 0;
}
'''.replace('EXPRESSION', expression)
        with tempfile.TemporaryDirectory() as tmp:
            src, binary = Path(tmp) / 'lock.c', Path(tmp) / 'lock'
            src.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_lock_lifecycle_wiring(self):
        base = DRIVER.parents[1]
        profile = (base / 'common/cmm_profile.c').read_text()
        self.assertIn('COPY_MAC_ADDR(pApCliEntry->AutoConnectBssid, macAddress)', profile)
        init = (base / 'common/rtmp_init.c').read_text()
        self.assertIn('NdisZeroMemory(apcli_entry->AutoConnectBssid, MAC_ADDR_LEN)', init)
        cfg = (base / 'ap/ap_cfg.c').read_text()
        setter = cfg.split('INT Set_ApCli_Bssid_Proc(', 2)[2].split('INT\tSet_ApCli_AuthMode_Proc(', 1)[0]
        self.assertLess(setter.index('if (strlen(arg) != 17)'), setter.index('ApCliIfDown(pAd)'))
        self.assertIn('COPY_MAC_ADDR(pAd->ApCfg.ApCliTab[ifIndex].AutoConnectBssid, bssid)', setter)
        self.assertIn('pAd->MlmeAux.SsidBssTab.BssNr = 0', setter)
        self.assertIn('NdisZeroMemory(pAd->ApCfg.ApCliTab[ifIndex].AutoConnectBssid, MAC_ADDR_LEN)', cfg)
        # Automatic selection must only update the current BSSID.
        self.assertNotIn('->AutoConnectBssid,', DRIVER.read_text().split('VOID ApCliSetBssid(', 1)[-1].split('BOOLEAN ApCliAutoConnectStart(', 1)[0])

    def test_preferred_presence_scan(self):
        source = DRIVER.read_text().split('BOOLEAN ApCliAutoConnectExec(', 1)[1]
        block = source.split('\t/* Prefer the configured BSSID', 1)[1]
        block = block[block.index('\tif (!MAC_ADDR_EQUAL'):block.index('\n\t/*')]
        block = block.replace('pAd->ApCfg.ApCliTab[ifIdx].AutoConnectBssid', 'preferred')
        program = r'''
#include <string.h>
#include <assert.h>
#define TRUE 1
#define MAC_ADDR_EQUAL(a,b) (!memcmp(a,b,6))
static const unsigned char ZERO_MAC_ADDR[6] = {0};
struct entry { unsigned char Channel, Bssid[6]; };
struct table { unsigned BssNr; struct entry BssEntry[4]; };
static int seen(const unsigned char *preferred, struct table *pScanTab) {
    int preferredSeen = 0;
    unsigned entryIdx;
    BLOCK
    return preferredSeen;
}
int main(void) {
    unsigned char preferred[6] = {2,1,2,3,4,5};
    struct table table = {0, {{4, {2,1,2,3,4,6}}, {9, {2,1,2,3,4,5}}}};
    assert(!seen(preferred, &table)); /* missing: fallback allowed */
    table.BssNr = 1;
    assert(!seen(preferred, &table)); /* other BSSID only */
    table.BssNr = 2;
    assert(seen(preferred, &table)); /* preferred on another channel */
    assert(!seen(ZERO_MAC_ADDR, &table)); /* unconstrained SSID selection */
    table.BssEntry[1].Channel = 0;
    assert(!seen(preferred, &table)); /* invalid scan entry */
    table.BssEntry[1].Channel = 11;
    assert(seen(preferred, &table)); /* reappearance after fallback */
    return 0;
}
'''.replace('BLOCK', block)
        with tempfile.TemporaryDirectory() as tmp:
            src, binary = Path(tmp) / 'seen.c', Path(tmp) / 'seen'
            src.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_existing_nvram_profile_upgrade(self):
        source = (ROOT / 'trunk/user/rc/rc.c').read_text()
        block = source.split('\t/* Upgrades preserve NVRAM:', 1)[1]
        block = block[block.index('\tif (nvram_get_int'):block.index('\n#endif')]
        program = r'''
#include <assert.h>
#include <string.h>
static const char *keys[] = {"sw_mode", "wan_nat_x", "dhcp_enable_x", "lan_dhcpd_x",
 "rt_sta_wisp", "rt_sta_auto", "rt_channel", "ykl1_bridge_rev"};
static int values[] = {1,1,1,1,0,0,3,0};
static int nvram_get_int(const char *key) {
 unsigned i; for(i=0;i<8;i++) if(!strcmp(keys[i],key)) return values[i];
 assert(0); return 0;
}
static void nvram_set_int(const char *key,int value) {
 unsigned i; for(i=0;i<8;i++) if(!strcmp(keys[i],key)) {values[i]=value;return;}
 assert(0);
}
static void migrate(void) {
 BLOCK
}
int main(void) {
 migrate();
 assert(values[0]==3 && values[1]==0 && values[2]==0 && values[3]==0);
 assert(values[4]==0 && values[5]==0 && values[6]==4 && values[7]==2);
 migrate(); assert(values[5]==0);
 values[5]=1; migrate(); assert(values[5]==1); /* respect later manual change */
 return 0;
}
'''.replace('BLOCK', block)
        with tempfile.TemporaryDirectory() as tmp:
            src, binary = Path(tmp) / 'upgrade.c', Path(tmp) / 'upgrade'
            src.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', str(src), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_stable_runtime_gate_ignores_inherited_auto(self):
        source = (ROOT / 'trunk/user/rc/net_wifi.c').read_text()
        function = source.split('int\nget_apcli_sta_auto(', 1)[1].split('\nchar *', 1)[0]
        program = '''
#include <assert.h>
static int stored;
int nvram_wlan_get_int(int band, const char *key) {(void)band;(void)key;return stored;}
int get_apcli_sta_auto(''' + function + '''
int main(void) {
 stored=0; assert(get_apcli_sta_auto(0)==0);
 stored=1; assert(get_apcli_sta_auto(0)==EXPECTED);
 return 0;
}
'''
        for flags, expected in [([], 1), (['USE_YKL1_BRIDGE'], 0),
                                (['USE_YKL1_BRIDGE', 'USE_YKL1_AUTOCONNECT_EXPERIMENTAL'], 1)]:
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                src, binary = Path(tmp) / 'gate.c', Path(tmp) / 'gate'
                src.write_text(program)
                subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', *['-D'+f for f in flags],
                                '-DEXPECTED='+str(expected), str(src), '-o', str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_directed_scan_and_full_table_guard(self):
        source = DRIVER.read_text()
        scan = source.split('BOOLEAN ApCliAutoConnectStart(', 1)[1].split('BOOLEAN ApCliAutoConnectExec(', 1)[0]
        self.assertLess(scan.index('if (ApScanRunning(pAd))'), scan.index('ApCliSetIfState'))
        self.assertIn('Ssid.SsidLength = pApCfg->ApCliTab[ifIndex].CfgSsidLen;', scan)
        self.assertIn('NdisCopyMemory(Ssid.Ssid, pApCfg->ApCliTab[ifIndex].CfgSsid, Ssid.SsidLength);', scan)
        self.assertIn('if (pSsidBssTab->BssNr < MAX_LEN_OF_BSS_TABLE)\n\t\tNdisZeroMemory', source)
        wifi = (ROOT / 'trunk/user/rc/net_wifi.c').read_text()
        self.assertNotIn('if (nvram_wlan_get_int(0, "sta_auto"))', wifi)
        self.assertNotIn('if (nvram_wlan_get_int(1, "sta_auto"))', wifi)
