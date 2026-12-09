import importlib.util
import io
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('private', ROOT / 'tools/yk_l1_private.py')
private = importlib.util.module_from_spec(spec)
spec.loader.exec_module(private)


class BridgeTests(unittest.TestCase):
    def backup(self, ssid='test uplink', key='testpass123', bssid='02:11:22:33:44:55', extra=''):
        text = (f"config wifi-iface\n option mode 'sta'\n option encryption 'psk2'\n"
                f" option ssid '{ssid}'\n option key '{key}'\n option bssid '{bssid}'\n" + extra)
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w:gz') as archive:
            data = text.encode()
            info = tarfile.TarInfo('etc/config/wireless')
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        stream.seek(0)
        return stream

    def read(self, **kwargs):
        with tempfile.NamedTemporaryFile() as f:
            f.write(self.backup(**kwargs).read())
            f.flush()
            return private.read_uplink(f.name)

    def test_private_unicode(self):
        self.assertEqual(self.read(ssid='测试网络')['SSID'], '测试网络')

    def test_private_rejects_ambiguous_sta(self):
        with self.assertRaises(ValueError):
            self.read(extra="config wifi-iface\n option mode 'sta'\n")

    def test_private_rejects_invalid_values(self):
        for kwargs in ({'key': 'short'}, {'ssid': 'a;b'}, {'ssid': 'a' * 33},
                       {'bssid': '01:11:22:33:44:55'}, {'bssid': '00:00:00:00:00:00'},
                       {'bssid': '02:11:22:33:44:zz'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.read(**kwargs)

    def defaults(self, source, defines):
        source = re.sub(r'^#include.*$', '', source, flags=re.M)
        result = subprocess.run(['cpp', '-P', *['-D' + d for d in defines], '-'],
                                input=source, text=True, capture_output=True, check=True).stdout
        result = result.split('router_defaults[] = {', 1)[1].split('\n};', 1)[0]
        entries = re.findall(r'\{\s*"([^"\n]+)"\s*,\s*([^\n]*?)\s*\}', result)
        keys = [k for k, _ in entries]
        self.assertEqual(len(keys), len(set(keys)), 'duplicate NVRAM defaults')
        return dict(entries)

    def test_normal_defaults_unchanged(self):
        path = 'trunk/user/shared/defaults.c'
        baseline = subprocess.check_output(['git', 'show', '83cf647cfe375b3b8bf5395dbeb871e2dc1b245a:' + path],
                                           cwd=ROOT, text=True)
        current = (ROOT / path).read_text()
        for radios in ([], ['BOARD_HAS_2G_RADIO=1', 'BOARD_HAS_5G_RADIO=1']):
            for ipv6 in ([], ['USE_IPV6=1']):
                flags = radios + ipv6
                expected = self.defaults(baseline, flags)
                actual = self.defaults(current, flags)
                actual.pop('rt_sta_bssid', None)
                actual.pop('wl_sta_bssid', None)
                self.assertEqual(expected, actual)

    def test_profile_defaults(self):
        flags = ['BOARD_YKL1=1', 'USE_YKL1_BRIDGE=1', 'BOARD_HAS_2G_RADIO=1', 'USE_IPV6=1']
        values = self.defaults((ROOT / 'trunk/user/shared/defaults.c').read_text(), flags)
        for k, v in dict(sw_mode='3', wan_nat_x='0', dhcp_enable_x='0', lan_ipaddr='192.168.6.2', lan_proto_x='0', wan_route_x='IP_Bridged',
                         rt_mode_x='3', rt_HT_BW='0', rt_channel='4', rt_sta_auto='0', rt_sta_wisp='0',
                         lan_dhcpd_x='0', ip6_lan_radv='0', ip6_lan_dhcp='0', rt_guest_enable='0').items():
            self.assertEqual(values[k], '"' + v + '"', k)

    def test_experimental_defaults_are_explicit(self):
        flags = ['BOARD_YKL1=1', 'USE_YKL1_BRIDGE=1', 'BOARD_HAS_2G_RADIO=1',
                 'USE_YKL1_AUTOCONNECT_EXPERIMENTAL=1']
        values = self.defaults((ROOT / 'trunk/user/shared/defaults.c').read_text(), flags)
        self.assertEqual(values['rt_sta_auto'], '"1"')
        self.assertEqual(values['sw_mode'], '"3"')
        self.assertEqual(values['wan_nat_x'], '"0"')

    def test_profile_survives_actual_boot_mode_conversion(self):
        flags = ['BOARD_YKL1=1', 'USE_YKL1_BRIDGE=1', 'BOARD_HAS_2G_RADIO=1', 'USE_IPV6=1']
        values = self.defaults((ROOT / 'trunk/user/shared/defaults.c').read_text(), flags)
        initial_mode = int(values['sw_mode'].strip('"'))
        rc = (ROOT / 'trunk/user/rc/rc.c').read_text()
        start = rc.index('sw_mode = nvram_get_int("sw_mode");', rc.index('nvram_convert_misc_values(void)'))
        end = rc.index('#if defined (BOARD_GPIO_LED_ROUTER)', start)
        block = rc[start:end]
        harness = r'''#include <string.h>
static int mode, nat;
static char route[32];
static int nvram_get_int(const char *key) { (void)key; return mode; }
static void nvram_set_int(const char *key, int value) {
 if (!strcmp(key, "sw_mode")) mode = value;
 else if (!strcmp(key, "wan_nat_x")) nat = value;
}
static void nvram_set(const char *key, const char *value) {
 (void)key; strcpy(route, value);
}
static int check(int initial) {
 int sw_mode;
 mode = initial; nat = 0; strcpy(route, "IP_Bridged");
''' + block + r'''
 return mode == 3 && nat == 0 && !strcmp(route, "IP_Bridged");
}
int main(void) { return !check(INITIAL_MODE) || check(1); }
'''
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'mode.c'
            exe = Path(tmp) / 'mode'
            source.write_text(harness)
            subprocess.run(['gcc', '-Wall', '-Wextra', '-Werror',
                            '-DINITIAL_MODE=' + str(initial_mode), str(source), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

    def test_board_flag_is_opt_in(self):
        path = ROOT / 'trunk/configs/boards/YOUKU/YK-L1/board.mk'
        makefile = 'include ' + str(path) + '\nall:\n\t@echo $(CFLAGS)\n'
        for setting, enabled in [('n', False), ('y', True)]:
            output = subprocess.check_output(
                ['make', '-s', '-f', '-', 'ROOTDIR=' + str(ROOT / 'trunk'),
                 'CONFIG_FIRMWARE_YKL1_BRIDGE=' + setting], input=makefile, text=True)
            self.assertEqual('-DUSE_YKL1_BRIDGE' in output, enabled)
            self.assertEqual('bridge-private.h' in output,
                             enabled and private.DEFAULT_OUTPUT.exists())

    def test_template_preserves_ipv6_usb(self):
        text = (ROOT / 'trunk/configs/templates/youku/yk-l1-bridge.config').read_text()
        for name in ('ENABLE_IPV6', 'ENABLE_USB', 'ENABLE_EXT4', 'ENABLE_EXFAT',
                     'INCLUDE_TCPDUMP', 'INCLUDE_DROPBEAR', 'YKL1_BRIDGE'):
            self.assertRegex(text, r'(?m)^CONFIG_FIRMWARE_' + name + '=y$')
        self.assertNotRegex(text, r'(?m)^CONFIG_FIRMWARE_INCLUDE_(ARIA|TRANSMISSION|SMBD|SHORTCUT_FE)=y$')

    def test_bssid_validator_c(self):
        source = (ROOT / 'trunk/user/rc/ralink.c').read_text()
        helper = source[source.index('static int\nvalid_apcli_bssid('):source.index('static int\ngen_ralink_config(')]
        shutils = (ROOT / 'trunk/user/shared/shutils.c').read_text()
        converter = shutils[shutils.index('int\nether_atoe('):shutils.index('/*\n * Convert Ethernet address binary')]
        main = r'''
int main(void) {
 const char *bad[] = {"", "00:00:00:00:00:00", "01:11:22:33:44:55",
 "02-11-22-33-44-55", "02:11:22:33:44:zz", "02:11:22:33:44:5\n", 0};
 int i;
 if (!valid_apcli_bssid("02:11:22:33:44:55")) return 1;
 if (!valid_apcli_bssid("5C:87:D8:C3:1C:05")) return 2;
 for (i=0; bad[i]; i++) if (valid_apcli_bssid(bad[i])) return 3;
 return valid_apcli_bssid(0);
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            cfile = Path(tmp) / 'test.c'
            exe = Path(tmp) / 'test'
            cfile.write_text('#include <string.h>\n#include <stdlib.h>\n#define ETHER_ADDR_LEN 6\n' + converter + helper + main)
            subprocess.run(['gcc', '-Wall', '-Wextra', '-Werror', str(cfile), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    unittest.main()
