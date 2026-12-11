import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('diagnostics', ROOT / 'tools/yk_l1_build_diagnostics.py')
diag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diag)


class BuildDiagnosticsTests(unittest.TestCase):
    def test_banner_does_not_hide_actual_error(self):
        lines = ['worker.c:12: error: incompatible types', 'make[2]: *** [rc] Error 2']
        lines += ['*** OpenSSL build instructions ***'] * 100
        self.assertEqual(diag.extract(lines), ['worker.c:12: error: incompatible types', 'make[2]: *** [rc] Error 2'])
