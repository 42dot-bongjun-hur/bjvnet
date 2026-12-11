"""Interactive terminal sessions and read-only status result delivery."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from bjvnet.config import save_environment


def prepare_session(command, directory, *, result=None, hold=False):
    """Serialize argv and create a disposable interactive session with its own lifetime."""
    session = Path(tempfile.mkdtemp(prefix='bjvnet-terminal-'))
    try:
        shutil.copyfile(Path(__file__).with_name('terminal_session.py'), session / 'session.py')
        request = {'command': list(map(str, command)), 'directory': str(directory),
                   'result': str(result) if result else None, 'hold': hold}
        (session / 'request.json').write_text(json.dumps(request), encoding='utf-8')
    except BaseException:
        shutil.rmtree(session)
        raise
    return session


def open_terminal(command, directory, *, result=None):
    """Open an independent terminal; its session owns the temporary request."""
    directory = Path(directory).resolve()
    session = prepare_session(command, directory, result=result, hold=True)
    try:
        # User paths and command arguments travel as JSON, never as terminal-shell syntax.
        distro, windows_terminal = os.environ.get('WSL_DISTRO_NAME'), shutil.which('wt.exe')
        if distro and windows_terminal:
            arguments = [windows_terminal, '-w', 'new', 'new-tab', '--title', 'bjVNet',
                         'wsl.exe', '--distribution', distro, '--exec', 'python3', str(session / 'session.py')]
        else:
            arguments = None
            for executable, options in (('x-terminal-emulator', ['-e']), ('gnome-terminal', ['--window', '--']),
                                        ('konsole', ['--separate', '-e']), ('xterm', ['-e'])):
                terminal = shutil.which(executable)
                if terminal:
                    arguments = [terminal, *options, 'python3', str(session / 'session.py')]
                    break
            if arguments is None:
                raise RuntimeError('별도 터미널을 찾지 못했습니다. WSL에서는 Windows Terminal, Linux에서는 터미널 앱을 설치하세요.')
        started, _ = QProcess.startDetached(arguments[0], arguments[1:], str(directory))
        if not started:
            raise RuntimeError('실행 창을 열지 못했습니다. 설치한 터미널 앱을 확인하세요.')
    except BaseException:
        shutil.rmtree(session)
        raise


class StatusQuery(QObject):
    changed = Signal()
    finished = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.directory = None
        self.context = None
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._poll)

    @property
    def pending(self):
        return self.context is not None

    def request(self, path, target, document, terminal):
        if self.pending:
            return
        path = Path(path).resolve()
        self.directory = tempfile.TemporaryDirectory(prefix='bjvnet-observe-')
        self.context = {'path': str(path), 'target': target, 'document': deepcopy(document)}
        result = Path(self.directory.name) / 'result.json'
        try:
            definition = Path(self.directory.name) / 'environment.json'
            save_environment(document, definition)
            command = [sys.executable, '-m', 'bjvnet', 'status', '--environment', str(definition),
                       '--target', target, '--state-dir', str(path.parent / '.network.state'), '--events']
            if os.geteuid() != 0:
                command = ['sudo', '--', *command]
            terminal.run_command(command, path.parent, result=result)
            self.deadline = time.monotonic() + 120
            self.timer.start()
        except BaseException:
            self.cancel()
            raise
        self.changed.emit()

    def _poll(self):
        result = Path(self.directory.name) / 'result.json'
        done = result.with_suffix('.exit')
        if not done.exists() and time.monotonic() < self.deadline:
            return
        observation, error = None, None
        try:
            if not done.exists():
                raise ValueError('조회 결과를 받지 못했습니다. 실행 창을 확인하고 다시 조회하세요.')
            if int(done.read_text()) != 0:
                raise ValueError('현재 상태를 조회하지 못했습니다. 실행 창의 인증·오류 내용을 확인하세요.')
            events = [json.loads(line[len('BJVNET_STATUS '):]) for line in result.read_text().splitlines()
                      if line.startswith('BJVNET_STATUS ')]
            observation = events[-1]['observation'] if events else None
            if (not isinstance(observation, dict) or observation.get('target') != self.context['target']
                    or not isinstance(observation.get('resources'), dict)
                    or not isinstance(observation.get('observed_at'), str)
                    or not all(isinstance(value, dict) for value in observation['resources'].values())):
                raise ValueError('현재 자원의 조회 결과가 없습니다')
        except (OSError, ValueError, TypeError, KeyError) as exc:
            error = str(exc)
        report = {**self.context, 'observation': observation if error is None else None, 'error': error}
        self.cancel()
        self.finished.emit(report)

    def cancel(self):
        self.timer.stop()
        self.context = None
        if self.directory:
            self.directory.cleanup()
            self.directory = None
        self.changed.emit()
