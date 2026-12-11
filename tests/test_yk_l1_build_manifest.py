from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from yk_l1_build_manifest import build_manifest
import test_yk_l1_image as fixtures


class ManifestTests(unittest.TestCase):
    def test_profiles_and_override_order(self):
        config = b'CONFIG_FIRMWARE_YKL1_BRIDGE=y\nCONFIG_FIRMWARE_ENABLE_IPV6=y\nCONFIG_FIRMWARE_ENABLE_USB=y\nCONFIG_FIRMWARE_INCLUDE_DROPBEAR=y\n'
        data = fixtures.ImageTests().make_image()
        stable = build_manifest(data, config, 'testcommit')
        self.assertEqual(stable['profile'], 'stable')
        self.assertEqual(stable['autoconnect_policy'], 'runtime-disabled')
        self.assertFalse(stable['runtime_validated'])
        extra = b'CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL=y\n'
        self.assertEqual(build_manifest(data, config + extra, 'test')['profile'], 'experimental')
        self.assertEqual(build_manifest(data, config + extra + extra.replace(b'=y', b'=n'), 'test')['profile'], 'stable')
        recovery = b'CONFIG_FIRMWARE_YKL1_RECOVERY=y\n'
        report = build_manifest(data, config + recovery, 'test')
        self.assertEqual(report['profile'], 'recovery')
        self.assertTrue(report['disconnect_recovery'])
        with self.assertRaises(ValueError):
            build_manifest(data, config + recovery + extra, 'test')
        with self.assertRaises(ValueError):
            build_manifest(data, config.replace(b'ENABLE_IPV6=y', b'ENABLE_IPV6=n'), 'test')
