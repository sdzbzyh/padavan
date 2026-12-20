"""Host regression for the YK-L1 link-failure diagnosis tool.

The classifier is a pure function of saved evidence directories, so every
decision-tree rule can be exercised on the host with synthetic survey tables
(driver fixed-column format) and synthetic driver log slices. These tests do
not touch a radio and do not substitute for an on-device run.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'deliverables/yk-l1/yk-l1-diagnose-link.sh'

BSSID_PREF = '5c:87:d8:c3:1c:05'
BSSID_OTHER = '5c:87:d8:c3:1c:06'


def survey_line(ch, ssid, bssid, sec, sig=85, mode='11b/g/n'):
    """One get_site_survey row in the driver's fixed-column layout:
    ch(4) ssid(33) bssid(17)+3sp security(23) signal(9) mode(9)."""
    return f'{ch:<4}{ssid:<33}{bssid}   {sec:<23}{sig:<9}{mode:<9}'


def write_evidence(d, *, config=None, worker=None, meta=None,
                   survey=None, events=None, logs=None, join_meta=None):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    base_cfg = {
        'sw_mode': '3', 'rt_mode_x': '3', 'rt_radio_x': '1', 'rt_channel': '4',
        'rt_HT_BW': '0', 'rt_country_code': 'HK',
        'rt_sta_ssid': 'HomeNet', 'rt_sta_bssid': BSSID_PREF,
        'rt_sta_auth_mode': 'WPA2PSK', 'rt_sta_wpa_mode': '2',
        'rt_sta_crypto': 'AES', 'rt_sta_auto': '0', 'rt_sta_wisp': '0',
        'ykl1_recovery': '1', 'ykl1_recovery_paused': '0',
        'ykl1_privacy': '1', 'lan_ipaddr': '192.168.6.2',
        'lan_gateway': '192.168.6.1', 'apcli_enable': '1',
    }
    base_cfg.update(config or {})
    (d / 'config.txt').write_text(
        ''.join(f'{k}={v}\n' for k, v in base_cfg.items()))
    base_worker = {
        'worker_running': '1', 'ykl1_recovery': '1',
        'ykl1_recovery_paused': '0', 'status_state': 'link-down',
        'status_arp': '-1', 'status_age': '30',
    }
    base_worker.update(worker or {})
    (d / 'worker.txt').write_text(
        ''.join(f'{k}={v}\n' for k, v in base_worker.items()))
    base_meta = {
        'mode': 'join', 'scan_taken': '1', 'debug_raised': '1', 'ab_run': '0',
    }
    base_meta.update(meta or {})
    (d / 'meta.txt').write_text(
        ''.join(f'{k}={v}\n' for k, v in base_meta.items()))
    if survey is not None:
        (d / 'survey.txt').write_text('\n'.join(survey) + '\n')
    if events is not None:
        (d / 'worker_events.txt').write_text('\n'.join(events) + '\n')
    for tag, lines in (logs or {}).items():
        (d / f'{tag}.log').write_text('\n'.join(lines) + '\n')
    for tag, kv in (join_meta or {}).items():
        (d / f'{tag}.meta').write_text(
            ''.join(f'{k}={v}\n' for k, v in kv.items()))
    return d


class DiagnoseLinkTests(unittest.TestCase):
    def classify(self, evidence_dir):
        out = subprocess.run(
            ['sh', str(TOOL), '--classify', str(evidence_dir)],
            check=True, capture_output=True, text=True)
        return out.stdout

    def assertFinding(self, out, confidence, rule_id):
        self.assertIn(f' {confidence} {rule_id}:', out,
                      f'missing {confidence} {rule_id} in:\n{out}')

    def test_shell_syntax(self):
        subprocess.run(['sh', '-n', str(TOOL)], check=True)

    def test_no_psk_reference_anywhere(self):
        # The pre-shared key must never be read, printed or stored.
        source = TOOL.read_text()
        self.assertNotIn('rt_sta_wpa_psk', source)
        self.assertNotIn('ApCliWpaPsk', source)

    def test_channel_drift_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, survey=[survey_line(7, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout']})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'channel-drift')
        # configured channel 4 is not among the target channels
        self.assertIn('target_channels=7', out)

    def test_channel_ok_no_drift_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout']})
            out = self.classify(d)
        self.assertNotIn('channel-drift', out)

    def test_security_mismatch_from_survey_and_rsn(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp,
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/TKIP')],
                logs={'join1': [
                    'ApCliValidateRSNIE - Validate RSIE Failure',
                ]})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'security-drift')
        self.assertFinding(out, 'CONFIRMED', 'security-mismatch')

    def test_silent_auth_needs_ab(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout']})
            out = self.classify(d)
        self.assertFinding(out, 'NEEDS-AB', 'silent-auth')

    def test_auth_rejected_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp,
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': [
                    'APCLI AUTH - Receive AUTH_RSP seq#2 to me (Alg=1, Status=13)',
                ]})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'auth-rejected')
        self.assertIn('status 13', out)

    def test_psk_mismatch_from_handshake(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp,
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': [
                    'MIC Different in pairwise msg 3 of 4-way handshake!',
                ]})
            out = self.classify(d)
        self.assertFinding(out, 'LIKELY', 'psk-mismatch')

    def test_rx_deaf_only_with_active_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(tmp, survey=[])
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'rx-deaf')
        # a cached-empty survey must not claim deafness
        d2 = write_evidence(Path(tmp) / 'cached', meta={'scan_taken': '0'},
                            survey=[])
        out2 = self.classify(d2)
        self.assertNotIn('rx-deaf', out2)

    def test_band_or_hidden_needs_external_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, survey=[survey_line(6, 'OtherNet', BSSID_OTHER, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout']})
            out = self.classify(d)
        self.assertFinding(out, 'NEEDS-EXTERNAL', 'band-or-hidden')
        self.assertFinding(out, 'NEEDS-AB', 'silent-auth-no-survey')

    def test_mac_filter_confirmed_by_rotation_ab(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp,
                config={'apcli_enable': '1'},
                meta={'ab_run': '1'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout'],
                      'join2': ['!!! APCLI LINK UP - IF(apcli0) AuthMode(4)=WPA2PSK, WepStatus(4)=AES !!!']},
                join_meta={'join1': {'mac': '02:11:22:33:44:55'},
                           'join2': {'mac': '02:aa:bb:cc:dd:ee'}})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'mac-filter')
        self.assertIn('02:11:22:33:44:55', out)
        self.assertIn('02:aa:bb:cc:dd:ee', out)

    def test_ab_without_rotation_is_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, meta={'ab_run': '1'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['APCLI AUTH - AuthTimeout'],
                      'join2': ['APCLI AUTH - AuthTimeout']},
                join_meta={'join1': {'mac': '02:11:22:33:44:55'},
                           'join2': {'mac': '02:11:22:33:44:55'}})
            out = self.classify(d)
        self.assertFinding(out, 'INCONCLUSIVE', 'ab-not-rotated')

    def test_data_path_when_associated_but_arp_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, worker={'status_arp': '0', 'status_state': 'gateway-unreachable'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': ['!!! APCLI LINK UP - IF(apcli0) AuthMode(4)=WPA2PSK, WepStatus(4)=AES !!!']})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'data-path')

    def test_recovery_disabled_and_stale_preferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp,
                config={'ykl1_recovery': '0', 'rt_sta_bssid': BSSID_PREF},
                worker={'ykl1_recovery': '0', 'worker_running': '0'},
                survey=[survey_line(4, 'HomeNet', BSSID_OTHER, 'WPA2PSK/AES')])
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'recovery-disabled')
        self.assertFinding(out, 'LIKELY', 'stale-preferred')

    def test_worker_enabled_but_not_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, worker={'worker_running': '0'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')])
            out = self.classify(d)
        self.assertFinding(out, 'LIKELY', 'recovery-not-running')

    def test_driver_scan_stuck_from_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, events=['YK-L1 recovery: scan-not-started channel=0',
                             'YK-L1 recovery: ioctl-failed cmd=0x8be0 errno=16'],
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')])
            out = self.classify(d)
        self.assertFinding(out, 'LIKELY', 'driver-scan-stuck')

    def test_no_stage_evidence_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, meta={'debug_raised': '0'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')],
                logs={'join1': []})
            out = self.classify(d)
        self.assertFinding(out, 'INCONCLUSIVE', 'no-stage-evidence')

    def test_empty_log_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')])
            # join1.log created empty by the helper
            (Path(tmp) / 'join1.log').write_text('')
            out = self.classify(d)
        self.assertFinding(out, 'INCONCLUSIVE', 'empty-log')

    def test_read_only_evidence_has_no_join_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(
                tmp, meta={'mode': 'read-only', 'scan_taken': '0',
                           'debug_raised': '0'},
                survey=[survey_line(4, 'HomeNet', BSSID_PREF, 'WPA2PSK/AES')])
            out = self.classify(d)
        self.assertNotIn('silent-auth', out)
        self.assertNotIn('data-path', out)
        self.assertIn('E1 worker:', out)

    def test_radio_off_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(tmp, config={'rt_radio_x': '0'})
            out = self.classify(d)
        self.assertFinding(out, 'CONFIRMED', 'radio-off')

    def test_limits_always_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = write_evidence(tmp, survey=[])
            out = self.classify(d)
        self.assertIn('===== limits =====', out)
        self.assertIn('L1', out)
        self.assertIn('L2', out)

    def test_usage_errors(self):
        r = subprocess.run(['sh', str(TOOL), '--bogus'],
                           capture_output=True, check=False)
        self.assertEqual(r.returncode, 2)
        r = subprocess.run(['sh', str(TOOL), '--classify', '/nonexistent'],
                           capture_output=True, check=False)
        self.assertEqual(r.returncode, 2)


if __name__ == '__main__':
    unittest.main()
