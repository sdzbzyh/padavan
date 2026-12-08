import hashlib
import importlib.util
from pathlib import Path
import sys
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
