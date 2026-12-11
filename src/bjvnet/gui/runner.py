"""Qt process ownership for the existing bjvnet lifecycle CLI."""
import codecs
from copy import deepcopy
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

from PySide6.QtCore import QObject, QProcess, Signal

from bjvnet.config import save_environment


class EnvironmentRunner(QObject):
    changed = Signal()
    output = Signal(str)
    observation_ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.context = None
        self.phase = 'idle'
        self.message = '실제 실행 상태: 조회하지 않음'
        self.stop_requested = False
        self.acknowledged = False
        self.cleanup_needed = False
        self.process = QProcess(self)
        self.command = QProcess(self)
        self.command_action = None
        self.command_buffer = ''
        self.status_context = None
        self.status_directory = None
        self.buffer = ''
        self.decoder = codecs.getincrementaldecoder('utf-8')('replace')
        self.command_decoder = codecs.getincrementaldecoder('utf-8')('replace')
        for process in (self.process, self.command):
            process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_run)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._run_error)
        self.command.readyReadStandardOutput.connect(self._read_command)
        self.command.finished.connect(self._command_finished)
        self.command.errorOccurred.connect(self._command_error)

    @property
    def active(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    @property
    def command_active(self):
        return self.command.state() != QProcess.ProcessState.NotRunning

    def _launch(self, process, action, context, extra=()):
        if process is self.command:
            self.command_decoder.reset()
        definition = (str(Path(self.status_directory.name) / 'environment.json')
                      if action == 'status' and self.status_directory else context['path'])
        args = [sys.executable, '-m', 'bjvnet', action, '--environment', definition,
                '--target', context['target'], '--state-dir', context['state'], *extra]
        if os.geteuid() != 0:
            if shutil.which('pkexec'):
                # A QProcess has no controlling terminal. Let an existing
                # desktop or process-specific agent authenticate instead of
                # pkexec trying to create its own unusable textual agent.
                args = [shutil.which('pkexec'), '--disable-internal-agent', *args]
            elif shutil.which('sudo'):
                args = [shutil.which('sudo'), '-n', *args]
            else:
                raise RuntimeError('실행에는 관리자 권한이 필요합니다. pkexec 또는 sudo를 준비하세요.')
        process.setWorkingDirectory(str(Path(__file__).resolve().parent))
        process.setProgram(args[0])
        process.setArguments(args[1:])
        process.start()

    def _report_authentication_failure(self, process, code):
        if Path(process.program()).name != 'pkexec' or code not in (126, 127):
            return False
        if code == 126:
            self.output.emit('\n관리자 인증이 취소되었습니다. 다시 요청할 수 있습니다.\n')
            return True
        self.output.emit('\n관리자 인증을 완료하지 못했습니다. WSL에 인증창이 없으면 '
                         '아래 명령을 같은 배포판의 터미널에서 실행해 두고 GUI 버튼을 다시 누르세요.\n')
        agent = shutil.which('pkttyagent')
        if agent:
            # Include process start time so a recycled PID cannot receive this
            # GUI's authentication prompts. The terminal/agent owns passwords.
            ticks = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]
            self.output.emit(shlex.join([agent, '--process', f'{os.getpid()},{ticks}']) + '\n')
            self.output.emit('비밀번호는 해당 터미널에 입력합니다. GUI 실행·상태 확인·종료를 마칠 때까지 '
                             '터미널을 유지하고, 사용을 마치면 Ctrl+C로 인증 agent를 끝내세요.\n')
        else:
            self.output.emit('시스템 polkit 인증 agent 또는 pkttyagent를 설치하거나 '
                             '터미널에서 sudo로 bjvnet CLI를 실행하세요.\n')
        return True

    def start(self, path, target, digest):
        if self.active or self.command_active or self.cleanup_needed:
            raise RuntimeError('현재 실행/명령을 먼저 종료하세요')
        path = Path(path).resolve()
        self.context = {'path': str(path), 'target': target, 'state': str(path.parent / 'build/bjvnet')}
        self.phase = 'starting'
        self.message = f'{target.upper()} 시작 요청 중 · 관리자 승인/실행 로그를 확인하세요'
        self.stop_requested = False
        self.acknowledged = False
        self.cleanup_needed = False
        self.buffer = ''
        self.decoder.reset()
        self._launch(self.process, 'start', self.context, ['--events', '--expected-sha256', digest])
        self.changed.emit()

    def stop(self):
        if not self.active and not self.cleanup_needed:
            return
        self.stop_requested = True
        self.phase = 'stopping'
        self.message = '정상 종료 요청 중 · 이번 실행의 네트워크를 정리합니다'
        if self.command_active:
            self.changed.emit()
            return
        # Do not race a stop against initialization before the supervisor has
        # installed its handlers and ownership record (or administrator auth).
        if self.acknowledged:
            self.command_action = 'stop'
            try:
                self._launch(self.command, 'stop', self.context)
            except (OSError, RuntimeError) as exc:
                self.stop_requested = False
                self.phase = 'stop_failed'
                self.message = '종료 요청 실패: ' + str(exc)
                self.output.emit(self.message + '\n')
        self.changed.emit()

    def status(self, path, target, document=None):
        if self.command_active:
            return
        path = Path(path).resolve()
        context = {'path': str(path), 'target': target,
                   'state': self.context['state'] if self.active or self.cleanup_needed else str(path.parent / 'build/bjvnet')}
        self.status_context = {**context, 'document': deepcopy(document)}
        self.command_buffer = ''
        self.command_decoder.reset()
        self.command_action = 'status'
        self.output.emit('\n=== 현재 상태 조회 · 이전 READY 로그는 실행 증거가 아닙니다 ===\n')
        try:
            if document is not None:
                self.status_directory = tempfile.TemporaryDirectory(prefix='bjvnet-observe-')
                save_environment(document, Path(self.status_directory.name) / 'environment.json')
            self._launch(self.command, 'status', context, ['--events'])
        except (OSError, ValueError, RuntimeError):
            self.command_action = None
            self._finish_status('조회 명령을 시작하지 못했습니다')
            raise
        self.changed.emit()

    def _finish_status(self, error=None):
        context, self.status_context = self.status_context, None
        try:
            if context is None:
                return
            observation = None
            if error is None:
                try:
                    events = [json.loads(line[len('BJVNET_STATUS '):]) for line in self.command_buffer.splitlines()
                              if line.startswith('BJVNET_STATUS ')]
                    observation = events[-1]['observation'] if events else None
                    if (not isinstance(observation, dict) or observation.get('target') != context['target']
                            or not isinstance(observation.get('resources'), dict)
                            or not isinstance(observation.get('observed_at'), str)
                            or not all(isinstance(value, dict) for value in observation['resources'].values())):
                        raise ValueError('현재 자원의 조회 결과가 없습니다')
                except (ValueError, KeyError, TypeError) as exc:
                    error = str(exc)
            self.observation_ready.emit({**context, 'observation': observation if error is None else None, 'error': error})
        finally:
            if self.status_directory is not None:
                self.status_directory.cleanup()
                self.status_directory = None

    def _read_run(self):
        text = self.decoder.decode(bytes(self.process.readAllStandardOutput()))
        self.output.emit(text)
        self.buffer += text
        while '\n' in self.buffer:
            line, self.buffer = self.buffer.split('\n', 1)
            if line.startswith('BJVNET_RUN '):
                try:
                    event = json.loads(line[len('BJVNET_RUN '):])
                    if event['target'] != self.context['target']:
                        continue
                    self.acknowledged = True
                    if event.get('kind') == 'network':
                        self.message = ('네트워크 구성 완료 · 통신 미검증' if event.get('phase') == 'ready'
                                        else '그려진 네트워크 구성 중') + f" · PID {event['pid']}"
                    else:
                        self.message = f"{event['target'].upper()} 실행기 동작 중 · PID {event['pid']} · 통신 준비 미확인"
                    self.phase = 'running'
                    if self.stop_requested:
                        self.stop()
                    self.changed.emit()
                except (ValueError, KeyError, TypeError):
                    pass

    def _finished(self, code, exit_status):
        self._read_run()
        tail = self.decoder.decode(b'', final=True)
        if tail:
            self.output.emit(tail)
        normal = code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        self.cleanup_needed = self.acknowledged and not normal
        self.stop_requested = False
        self.phase = 'finished' if normal else 'failed'
        self.message = ('실행 명령 종료 · 정리 결과는 로그에서 확인하세요' if normal else
                        f'실행 실패/비정상 종료 (code={code}) · 로그와 소유 자원 기록을 확인하세요')
        if not self.acknowledged and self._report_authentication_failure(self.process, code):
            self.message = '관리자 인증 필요/취소 · 실행 로그의 안내를 확인하세요'
        self.changed.emit()

    def _run_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.phase = 'failed'
            self.message = '실행 명령을 시작하지 못했습니다: ' + self.process.errorString()
            self.output.emit(self.message + '\n')
            self.changed.emit()

    def _read_command(self):
        text = self.command_decoder.decode(bytes(self.command.readAllStandardOutput()))
        if self.command_action == 'status':
            self.command_buffer += text
        self.output.emit(text)

    def _command_finished(self, code, exit_status):
        self._read_command()
        tail = self.command_decoder.decode(b'', final=True)
        self.command_buffer += tail
        self.output.emit(tail)
        action = self.command_action
        self.command_action = None
        self.output.emit(f'\n{action} 종료 코드: {code}\n')
        self._report_authentication_failure(self.command, code)
        if action == 'status':
            self._finish_status(None if code == 0 and exit_status == QProcess.ExitStatus.NormalExit
                                else '현재 상태를 조회하지 못했습니다. 관리자 인증과 실행 로그를 확인하세요')
        if action == 'stop' and code != 0:
            self.stop_requested = False
            self.phase = 'stop_failed'
            self.message = '종료 명령 실패 · 로그를 확인하고 종료를 다시 요청하세요'
        elif action == 'stop' and not self.active:
            self.cleanup_needed = False
            self.stop_requested = False
            self.phase = 'finished'
            self.message = '종료 명령 완료 · 자원 반환 결과는 로그에서 확인하세요'
        elif action == 'status' and code != 0:
            self.output.emit('현재 상태를 확인하지 못했습니다. 관리자 권한과 실행 로그를 확인하세요.\n')
        if action == 'status' and self.stop_requested and self.acknowledged:
            self.stop()
        self.changed.emit()

    def _command_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.output.emit('명령 시작 실패: ' + self.command.errorString() + '\n')
            action = self.command_action
            self.command_action = None
            self.stop_requested = False
            if action == 'stop':
                self.phase = 'stop_failed'
            elif action == 'status':
                self._finish_status('조회 명령을 시작하지 못했습니다: ' + self.command.errorString())
            self.changed.emit()
