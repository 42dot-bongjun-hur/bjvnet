"""Authentication failures must remain retryable without creating a network."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from runner import EnvironmentRunner

ROOT = Path(__file__).resolve().parents[1]


class AuthenticationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runner = EnvironmentRunner()
        self.output = []
        self.runner.output.connect(self.output.append)
        self.allowed = self.root / 'allowed'
        self.pkexec = self.root / 'pkexec'
        # The fixture stands in for the OS authorizer; successful authorization
        # launches the existing process-only CLI, never any actual network code.
        self.pkexec.write_text('#!' + sys.executable + '\n' +
            'import os, sys\nfrom pathlib import Path\n' +
            'assert sys.argv[1] == "--disable-internal-agent"\n' +
            f'flag = Path({str(self.allowed)!r})\n' +
            'if not flag.exists():\n print("No authentication agent found")\n sys.exit(127)\n' +
            'if flag.read_text() == "cancel":\n sys.exit(126)\n' +
            f'fixture = {str(ROOT / "tests/fixtures/runtime_cli.py")!r}\n' +
            'os.execv(sys.executable, [sys.executable, fixture, *sys.argv[sys.argv.index("bjvnet") + 1:]])\n')
        self.pkexec.chmod(0o755)
        privilege = patch('runner.os.geteuid', return_value=1000)
        paths = patch('runner.shutil.which', side_effect=lambda name: {
            'pkexec': str(self.pkexec), 'pkttyagent': '/usr/bin/pkttyagent', 'sudo': '/usr/bin/sudo'}.get(name))
        privilege.start()
        paths.start()
        self.addCleanup(privilege.stop)
        self.addCleanup(paths.stop)
        self.addCleanup(self.cleanup_processes)

    def cleanup_processes(self):
        if self.runner.active:
            self.runner.process.terminate()
            self.runner.process.waitForFinished(3000)
        if self.runner.command_active:
            self.runner.command.waitForFinished(3000)

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate(), ''.join(self.output))

    def start(self):
        self.runner.start(self.root / 'environment.json', 'linux', 'fixture-digest')

    def test_missing_agent_reports_process_bound_terminal_command_then_can_retry(self):
        self.start()
        self.wait(lambda: not self.runner.active)
        output = ''.join(self.output)
        ticks = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]
        self.assertIn(f'/usr/bin/pkttyagent --process {os.getpid()},{ticks}', output)
        self.assertIn('터미널', self.runner.message + output)
        self.assertFalse(self.runner.acknowledged)
        self.assertFalse(self.runner.cleanup_needed)
        self.assertFalse((self.root / 'build/bjvnet').exists())
        self.allowed.write_text('allow')
        self.start()
        self.wait(lambda: self.runner.acknowledged)
        self.assertTrue(self.runner.active)
        self.runner.status(self.root / 'other.json', 'qnx')
        self.wait(lambda: not self.runner.command_active)
        self.runner.stop()
        self.wait(lambda: not self.runner.active and not self.runner.command_active)
        self.assertFalse(self.runner.cleanup_needed)
        self.assertIn('STOPPED exit=0', ''.join(self.output))

    def test_authentication_cancellation_is_retryable_without_agent_install_advice(self):
        self.allowed.write_text('cancel')
        self.start()
        self.wait(lambda: not self.runner.active)
        output = ''.join(self.output)
        self.assertIn('인증이 취소', output)
        self.assertNotIn('pkttyagent --process', output)
        self.assertFalse(self.runner.cleanup_needed)

    def test_stop_authentication_failure_preserves_owned_context_for_retry(self):
        self.allowed.write_text('allow')
        self.start()
        self.wait(lambda: self.runner.acknowledged)
        context = dict(self.runner.context)
        self.allowed.unlink()
        self.runner.stop()
        self.wait(lambda: not self.runner.command_active)
        self.assertTrue(self.runner.active)
        self.assertEqual(self.runner.phase, 'stop_failed')
        self.assertEqual(self.runner.context, context)
        self.assertIn('pkttyagent --process', ''.join(self.output))
        self.allowed.write_text('allow')
        self.runner.stop()
        self.wait(lambda: not self.runner.active and not self.runner.command_active)
        self.assertFalse(self.runner.cleanup_needed)


if __name__ == '__main__':
    unittest.main()
