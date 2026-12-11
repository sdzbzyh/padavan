from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DiagnosticTests(unittest.TestCase):
    def test_lookup_does_not_need_command_builtin(self):
        script = (ROOT / 'deliverables/yk-l1/yk-l1-diagnose-v2.sh').read_text()
        helper = script[script.index('find_tool() {'):script.index('case "${1:')]
        shells = [['sh', '-c']]
        if shutil.which('busybox'):
            shells.append(['busybox', 'ash', '-c'])
        for shell in shells:
            with self.subTest(shell=shell):
                text = 'command() { exit 99; }\n' + helper + '\nfind_tool sh\n'
                result = subprocess.run(shell + [text], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0)
                self.assertTrue(result.stdout.strip().endswith('/sh'))
                result = subprocess.run(shell + [helper + '\nfind_tool yk_no_such_executable_123'], capture_output=True)
                self.assertEqual(result.returncode, 1)
        self.assertNotIn('command -v', script)

    def test_no_persistent_mutation_or_unconditional_scan(self):
        script = (ROOT / 'deliverables/yk-l1/yk-l1-diagnose-v2.sh').read_text()
        for forbidden in ('nvram set', 'nvram commit', 'reboot', 'ifconfig ra0 up', 'mtd write'):
            # Ignore the explanatory comments; check executable lines only.
            executable = '\n'.join(line for line in script.splitlines() if not line.lstrip().startswith('#'))
            self.assertNotIn(forbidden, executable)
        self.assertIn('if [ "$mode" = \'--scan\' ]; then', script)
        self.assertIn('mode=${1:---read-only}', script)
        self.assertIn('/tmp/syslog.log', script)
        subprocess.run(['sh', '-n', str(ROOT / 'deliverables/yk-l1/yk-l1-diagnose-v2.sh')], check=True)


if __name__ == '__main__':
    unittest.main()
