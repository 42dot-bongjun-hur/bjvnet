"""Real PTY input, output, authentication-style prompts and terminal launch contracts."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bjvnet.config import load_environment
from bjvnet.gui.shell import ShellTerminal
from bjvnet.gui.terminal import StatusQuery, open_terminal

ROOT = Path(__file__).resolve().parents[1]


class TerminalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.terminal = ShellTerminal(self.root)
        self.terminal.resize(900, 280)
        self.terminal.show()
        self.addCleanup(self.terminal.close)
        self.addCleanup(self.terminal.close_shell)
        self.terminal.start()
        self.wait(lambda: self.terminal.can_execute)

    def wait(self, condition):
        deadline = time.monotonic() + 6
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition(), self.terminal.toPlainText())

    def test_session_is_a_tty_and_preserves_literal_arguments(self):
        folder = self.root / "space ' ; $(touch UNEXPECTED)"
        folder.mkdir()
        output = self.root / 'arguments.json'
        value = "quote ' ; $(touch UNEXPECTED) 한글"
        script = 'import json,os,sys; from pathlib import Path; Path(sys.argv[1]).write_text(json.dumps([os.isatty(0),os.getcwd(),sys.argv[2]]))'
        self.terminal.run_command([sys.executable, '-c', script, str(output), value], folder)
        self.wait(lambda: output.exists() and self.terminal.can_execute)
        self.assertEqual(json.loads(output.read_text()), [True, str(folder), value])
        self.assertFalse((folder / 'UNEXPECTED').exists())

    def test_silent_password_prompt_and_ctrl_c_use_the_pty(self):
        self.terminal._write(b"read -rs -p 'Password:' answer; printf '\\nPASSWORD_DONE\\n'\r")
        self.terminal.at_prompt = False
        self.wait(lambda: 'Password:' in self.terminal.toPlainText())
        with self.assertRaisesRegex(RuntimeError, '먼저'):
            self.terminal.run_command(['echo', 'must not enter password'], self.root)
        QTest.keyClicks(self.terminal, 'SAMPLE_SECRET')
        QTest.keyClick(self.terminal, Qt.Key.Key_Return)
        self.wait(lambda: self.terminal.can_execute)
        QTest.qWait(30)
        self.assertNotIn('SAMPLE_SECRET', self.terminal.toPlainText())
        self.terminal._write(b'sleep 30\r')
        self.terminal.at_prompt = False
        QTest.qWait(50)
        QTest.keyClick(self.terminal, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.wait(lambda: self.terminal.can_execute)

    def test_large_input_is_queued_without_blocking_the_gui(self):
        output = self.root / 'received'
        program = (
            'import os,sys,termios,tty; from pathlib import Path; '
            'saved=termios.tcgetattr(0); tty.setraw(0); '
            'print("INPUT_READY",flush=True); received=0\n'
            'while received < 131072: received += len(os.read(0,131072-received))\n'
            'termios.tcsetattr(0,termios.TCSANOW,saved); '
            'Path(sys.argv[1]).write_text(str(received))'
        )
        self.terminal.run_command([sys.executable, '-c', program, str(output)], self.root)
        self.wait(lambda: 'INPUT_READY' in self.terminal.toPlainText())
        # INPUT_READY occurs in the displayed command too; wait for the child's raw mode.
        self.wait(lambda: not (termios.tcgetattr(self.terminal.fd)[3] & termios.ICANON))
        self.terminal._write(b'x' * 131072)
        self.wait(lambda: output.exists() and self.terminal.can_execute)
        self.assertEqual(output.read_text(), '131072')

    def test_frozen_status_result_is_display_data_and_does_not_save_the_project(self):
        sudo = self.root / 'sudo'
        sudo.write_text(
            '#!/bin/sh\n'
            'case "$*" in\n'
            '  -v) echo AUTHENTICATED >&2 ;;\n'
            '  "-n -- ip -j netns list") echo \'[{"name":"bjvnet-net-a"}]\' ;;\n'
            '  "-n -- ip -n bjvnet-net-a -j -d addr show")\n'
            '    echo \'[{"ifname":"net0","flags":["UP"],"addr_info":[]}]\' ;;\n'
            '  *) echo "Unexpected sudo command: $*" >&2; exit 1 ;;\n'
            'esac\n',
            encoding='utf-8',
        )
        sudo.chmod(0o700)
        self.terminal.close_shell()
        with patch.dict(os.environ, {'PATH': str(self.root) + os.pathsep + os.environ['PATH']}):
            self.terminal.start()
        self.wait(lambda: self.terminal.can_execute)
        query = StatusQuery()
        self.addCleanup(query.cancel)
        results = []
        query.finished.connect(results.append)
        path = self.root / 'environment.json'
        document = load_environment(ROOT / 'examples/linux-veth/environment.json')
        query.request(path, 'linux', document, self.terminal)
        directory = Path(query.directory.name)
        document['name'] = 'edited while querying'
        self.wait(lambda: len(results) == 1 and self.terminal.can_execute)
        self.assertIsNone(results[0]['error'])
        self.assertNotEqual(results[0]['document']['name'], document['name'])
        self.assertIn('/ports/left-port', results[0]['observation']['resources'])
        if os.geteuid() != 0:
            self.assertIn('AUTHENTICATED', self.terminal.toPlainText())
            self.assertTrue(results[0]['observation']['resources']['/ports/left-port']['up'])
            self.assertEqual(results[0]['observation']['resources']['/ports/right-port']['state'], 'missing')
        self.wait(lambda: '종료 코드: 0' in self.terminal.toPlainText())
        self.assertNotIn('BJVNET_STATUS ', self.terminal.toPlainText())
        self.assertFalse(path.exists())
        self.assertFalse(directory.exists())

    def test_failed_status_and_historical_ready_text_are_not_observations(self):
        query = StatusQuery()
        self.addCleanup(query.cancel)
        results = []
        query.finished.connect(results.append)
        document = load_environment(ROOT / 'examples/linux-veth/environment.json')
        def historical(*args, result):
            result.write_text('NETWORK_READY\n')
            result.with_suffix('.exit').write_text('0')
        with patch.object(self.terminal, 'run_command', side_effect=historical):
            query.request(self.root / 'environment.json', 'linux', document, self.terminal)
        self.wait(lambda: bool(results))
        self.assertIsNone(results[0]['observation'])
        self.assertTrue(results[0]['error'])

    def test_failed_status_launch_cleans_the_frozen_definition(self):
        query = StatusQuery()
        document = load_environment(ROOT / 'examples/linux-veth/environment.json')
        with patch.object(self.terminal, 'run_command', side_effect=RuntimeError('busy')):
            with self.assertRaisesRegex(RuntimeError, 'busy'):
                query.request(self.root / 'environment.json', 'linux', document, self.terminal)
        self.assertFalse(query.pending)
        self.assertIsNone(query.directory)

    def test_external_windows_terminal_receives_no_user_shell_text(self):
        command = ['bash', str(self.root / "path ; $(touch BAD) ' network.sh"), 'start', 'linux']
        sessions = []
        def detach(program, arguments, directory):
            session = Path(arguments[-1]).parent
            sessions.append(session)
            self.assertEqual(program, '/windows/wt.exe')
            self.assertIn('new', arguments)
            self.assertNotIn(command[1], arguments)
            self.assertEqual(json.loads((session / 'request.json').read_text())['command'], command)
            return True, 123
        with patch.dict(os.environ, {'WSL_DISTRO_NAME': 'Ubuntu-test'}), \
                patch('bjvnet.gui.terminal.shutil.which', return_value='/windows/wt.exe'), \
                patch('bjvnet.gui.terminal.QProcess.startDetached', side_effect=detach):
            open_terminal(command, self.root)
        for session in sessions:
            shutil.rmtree(session)
