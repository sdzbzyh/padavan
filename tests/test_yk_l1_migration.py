import hashlib
import importlib.util
from pathlib import Path
import sys
import re
import shutil
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
spec = importlib.util.spec_from_file_location('bundle', ROOT / 'tools/yk_l1_migration_bundle.py')
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class MigrationTests(unittest.TestCase):
    def test_padding_preserves_prefix_and_clears_storage(self):
        data = b'known-image-prefix'
        report = {'sha256': hashlib.sha256(data).hexdigest()}
        with patch.object(bundle, 'inspect_image', return_value=report.copy()), \
                patch.object(bundle, 'EXPECTED_IMAGE', report['sha256']):
            payload, result = bundle.make_payload(data)
        self.assertEqual(payload[:len(data)], data)
        self.assertEqual(len(payload), 0x1FB0000)
        self.assertEqual(set(payload[len(data):]), {255})
        self.assertEqual(set(payload[bundle.PADAVAN_STORAGE_OFFSET_IN_FIRMWARE:]), {255})
        self.assertEqual(hashlib.sha256(payload).hexdigest(), result['migration_payload_sha256'])

    def test_rejects_unpinned_image(self):
        with patch.object(bundle, 'inspect_image', return_value={'sha256': 'wrong'}):
            with self.assertRaises(ValueError):
                bundle.make_payload(b'other')

    def test_uploaded_upgrade_functions_normalize_portably(self):
        script = (ROOT / 'tools/yk-l1-migrate.sh').read_text()
        helper = re.search(r'^normalize_function\(\).*$', script, re.M)[0]
        fixture = ROOT / 'tests/fixtures/yk-l1-upgrade-functions.sh'
        helper = helper.replace('/lib/upgrade/common.sh', str(fixture))
        expected = {
            'get_image': '51e2401994ad612420afb0c71a94da4b7d3a7bc1e2b9f0d424d4c98c509dd02c',
            'default_do_upgrade': '85c0640873092689dddb5695993889ad0a54398a8602b2eeacec935ae6850aaa',
        }
        variants = [('sh', helper)]
        if shutil.which('busybox'):
            variants.append(('busybox', helper.replace('sed -n', 'busybox sed -n')
                             .replace("| awk '", "| busybox awk '")))
        for label, function in variants:
            for name, digest in expected.items():
                with self.subTest(shell=label, function=name):
                    command = ['sh', '-c'] if label == 'sh' else ['busybox', 'ash', '-c']
                    data = subprocess.check_output(command + [function + '\nnormalize_function ' + name])
                    self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
        self.assertNotIn("tr -d '[:space:]'", helper)

    def test_script_defaults_to_checks_and_uses_sysupgrade(self):
        script = (ROOT / 'tools/yk-l1-migrate.sh').read_text()
        self.assertIn('mode=${1:---check}', script)
        self.assertIn('--backups-saved-off-device', script)
        self.assertIn('--accept-no-remote-rollback', script)
        self.assertIn('/sbin/sysupgrade -n -F "$image"', script)
        self.assertNotIn('mtd write', script)
        self.assertNotIn('fw_setenv ', script)
        self.assertIn('check_hash /dev/mtd2', script)
        self.assertEqual(script.count('@PAYLOAD_SHA256@'), 1)
        self.assertNotIn('@PLATFORM_SHA256@', script)


if __name__ == '__main__':
    unittest.main()
