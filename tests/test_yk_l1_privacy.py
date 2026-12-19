"""Execute the production random generator and APCLI address derivation."""
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
RC=ROOT/'trunk/user/rc'
DRIVER=ROOT/'trunk/proprietary/rt_wifi/rtsoc/2.7.X.X/rt2860v2'

class PrivacyTests(unittest.TestCase):
    def run_c(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'test.c';exe=Path(tmp)/'test'
            src.write_text(code)
            subprocess.run(['cc','-std=gnu99','-Wall','-Wextra','-Werror',str(src),'-o',str(exe)],check=True)
            subprocess.run([str(exe)],check=True)

    def test_random_generator_and_errors(self):
        text=(RC/'ralink.c').read_text()
        fn=text[text.index('static int ykl1_random_radio_mac('):text.index('static int\nvalid_apcli_bssid')]
        self.run_c(r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
static int mode,calls,closed;
static int fake_open(const char *name,int flags) {
 assert(!strcmp(name,"/dev/urandom") && flags==O_RDONLY);return mode==1 ? -1 : 3;
}
static ssize_t fake_read(int fd,void *p,size_t n) {
 assert(fd==3);calls++;
 if(mode==2 && calls==1) {errno=EINTR;return -1;}
 if(mode==3) return 0;
 if(mode==4) {errno=EIO;return -1;}
 if(n>2) n=2;
 memset(p,0xff,n);return n;
}
static int fake_close(int fd) {assert(fd==3);closed++;return 0;}
#define open fake_open
#define read fake_read
#define close fake_close
FUNCTION
int main(void) {
 char result[18];
 assert(!ykl1_random_radio_mac(result));assert(!strcmp(result,"fe:ff:ff:ff:ff:fc"));
 mode=2;calls=0;assert(!ykl1_random_radio_mac(result) && calls==4);
 mode=1;assert(ykl1_random_radio_mac(result)==-1);
 mode=3;assert(ykl1_random_radio_mac(result)==-1);
 mode=4;assert(ykl1_random_radio_mac(result)==-1);
 assert(closed==4);return 0;
}
'''.replace('FUNCTION',fn))

    def test_driver_refreshes_persistent_virtual_interface(self):
        text=(DRIVER/'ap/ap_apcli.c').read_text()
        a=text.index('static VOID ApCliRefreshAddress(')
        b=text.index('\nVOID APCli_Init',a)
        fn=text[a:b]
        self.run_c(r'''
#include <assert.h>
#include <string.h>
#define VOID void
#define MBSSID_MODE1 1
#define ENHANCE_NEW_MBSSID_MODE
#define MAX_MESH_NUM 0
#define MAX_APCLI_NUM 1
#define ETH_LENGTH_OF_ADDRESS 6
#define COPY_MAC_ADDR(a,b) memcpy(a,b,6)
typedef unsigned char UCHAR;
typedef struct {UCHAR CurrentAddress[6];} CLI,*PAPCLI_STRUCT;
typedef struct {UCHAR CurrentAddress[6];struct {int MBSSIDMode;} chipCap;
 struct {int BssidNum;} ApCfg;} ADAPTER,*PRTMP_ADAPTER;
FUNCTION
int main(void) {
 ADAPTER a;CLI cli;memset(&a,0,sizeof(a));memset(&cli,0,sizeof(cli));
 a.ApCfg.BssidNum=2;a.chipCap.MBSSIDMode=MBSSID_MODE1;
 memcpy(a.CurrentAddress,"\x22\x33\x44\x55\x66\x70",6);
 ApCliRefreshAddress(&a,&cli);
 assert(!memcmp(cli.CurrentAddress,"\x26\x33\x44\x55\x66\x70",6));
 memcpy(a.CurrentAddress,"\x32\x43\x54\x65\x76\x80",6);
 ApCliRefreshAddress(&a,&cli);
 assert(!memcmp(cli.CurrentAddress,"\x36\x43\x54\x65\x76\x80",6));
 a.chipCap.MBSSIDMode=0;ApCliRefreshAddress(&a,&cli);
 assert(cli.CurrentAddress[5]==0x82);
 return 0;
}
'''.replace('FUNCTION',fn))
        opened=text[text.index('BOOLEAN ApCli_Open('):text.index('BOOLEAN ApCli_Close(')]
        self.assertLess(opened.index('ApCliRefreshAddress('),opened.index('ApCliIfUp('))
        self.assertIn('RtmpOSNetDevAddrSet',opened)
        self.assertIn('MacAddress=%s', (RC/'ralink.c').read_text())

    def test_name_suppression_and_no_factory_mutation(self):
        lan=(RC/'net_lan.c').read_text()
        dhcp=lan[lan.index('start_udhcpc_lan(char'):]
        self.assertIn('if (ykl1_privacy_enabled())',dhcp)
        self.assertIn('dhcp_argv[i]=NULL',dhcp)
        for file,fn in [('services.c','start_lltd'),('services_ex.c','start_wins'),('services_ex.c','restart_nmbd'),('services_ex.c','start_upnp')]:
            source=(RC/file).read_text().split(fn+'(void)',1)[1]
            self.assertIn('ykl1_privacy_enabled()',source[:150])
        self.assertIn('disable netbios = yes',(RC/'services_ex.c').read_text())
        generator=(RC/'ralink.c').read_text().split('static int ykl1_random_radio_mac(',1)[1].split('static int\nvalid_apcli_bssid',1)[0]
        self.assertNotIn('flash_mtd',generator)
        self.assertNotIn('nvram_commit',generator)
