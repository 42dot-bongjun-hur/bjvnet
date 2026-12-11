"""A Linux PTY shell view; network commands keep their ordinary terminal lifecycle."""
import codecs
import errno
import fcntl
import os
from pathlib import Path
import pty
import shlex
import shutil
import signal
import struct
import termios
import time

import pyte
from PySide6.QtCore import QEvent, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontDatabase, QPainter, QTextCursor
from PySide6.QtWidgets import QApplication, QMenu, QPlainTextEdit

from .terminal import prepare_session


class ShellTerminal(QPlainTextEdit):
    state_changed = Signal()
    _PROMPT = b'\x1b]133;A\x07'

    def __init__(self, directory, parent=None):
        super().__init__(parent)
        self.directory = Path(directory).resolve()
        self.pid = None
        self.fd = None
        self.notifier = None
        self.writer = None
        self.pending_input = bytearray()
        self.at_prompt = False
        self.prompt_seen = False
        self.line_dirty = False
        self.tail = b''
        self.decoder = codecs.getincrementaldecoder('utf-8')('replace')
        self.screen = pyte.HistoryScreen(100, 16, history=1500)
        self.stream = pyte.Stream(self.screen)
        self.screen.write_process_input = lambda text: self._write(text.encode())
        self.paint_timer = QTimer(self)
        self.paint_timer.setSingleShot(True)
        self.paint_timer.timeout.connect(self._render)
        self.terminal_cursor = QTextCursor(self.document())
        self.cursor_visible = True
        self.cursor_timer = QTimer(self)
        self.cursor_timer.timeout.connect(self._blink_cursor)
        self.cursor_timer.setInterval(max(100, QApplication.cursorFlashTime() // 2))
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSizeF(QApplication.font().pointSizeF())
        self.setFont(font)
        self.setStyleSheet('QPlainTextEdit { background:#18212b; color:#e7edf4; border:0; padding:6px; }')
        self.setAccessibleName('프로젝트 Bash 터미널')
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    @property
    def busy(self):
        return self.pid is not None and self.prompt_seen and not self.at_prompt

    @property
    def can_execute(self):
        return self.pid is not None and self.at_prompt and not self.line_dirty

    def start(self):
        if self.pid is not None:
            return
        environment = {**os.environ, 'TERM': 'linux', 'PS1': r'\[\e]133;A\a\]\w \$ ', 'PROMPT_COMMAND': ''}
        pid, descriptor = pty.fork()
        if pid == 0:
            try:
                os.chdir(self.directory)
                os.execvpe('bash', ['bash', '--noprofile', '--norc', '-i'], environment)
            except OSError:
                os._exit(127)
        self.pid, self.fd = pid, descriptor
        self.at_prompt = False
        self.prompt_seen = False
        os.set_blocking(descriptor, False)
        self.notifier = QSocketNotifier(descriptor, QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self._read)
        self.writer = QSocketNotifier(descriptor, QSocketNotifier.Type.Write, self)
        self.writer.setEnabled(False)
        self.writer.activated.connect(self._flush_input)
        self._resize_shell()
        if self.hasFocus() and QApplication.cursorFlashTime() > 0:
            self.cursor_timer.start()
        self.state_changed.emit()

    def run_command(self, command, directory, *, result=None):
        if not self.can_execute:
            raise RuntimeError('터미널의 작업이나 입력을 먼저 마치세요. 실행 중인 프로그램은 Ctrl+C로 종료할 수 있습니다.')
        session = prepare_session(command, directory, result=result)
        try:
            text = 'cd -- ' + shlex.quote(str(directory)) + ' && ' + shlex.join(['python3', str(session / 'session.py')]) + '\r'
            self._write(text.encode())
        except BaseException:
            shutil.rmtree(session)
            raise
        self.at_prompt, self.line_dirty = False, False
        self.setFocus()
        self.state_changed.emit()

    def _write(self, data):
        if self.fd is None:
            raise RuntimeError('터미널 셸이 종료됐습니다. 새 셸을 열어 주세요.')
        self.pending_input.extend(data)
        self._flush_input()

    def _flush_input(self):
        while self.pending_input and self.fd is not None:
            try:
                written = os.write(self.fd, self.pending_input)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno not in (errno.EIO, errno.EBADF):
                    raise
                self.close_shell()
                return
            del self.pending_input[:written]
        if self.writer:
            self.writer.setEnabled(bool(self.pending_input))

    def _read(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            data = b''
        if not data:
            self.close_shell()
            return
        combined = self.tail + data
        if self._PROMPT in combined:
            self.at_prompt, self.line_dirty = True, False
            self.prompt_seen = True
            self.state_changed.emit()
        self.tail = combined[-(len(self._PROMPT) - 1):]
        self.stream.feed(self.decoder.decode(data))
        if not self.paint_timer.isActive():
            self.paint_timer.start(16)

    def _render(self):
        history = [''.join(line[x].data for x in range(self.screen.columns)).rstrip()
                   for line in self.screen.history.top]
        lines = history + self.screen.display
        self.setPlainText('\n'.join(lines))
        cursor = QTextCursor(self.document().findBlockByNumber(len(history) + self.screen.cursor.y))
        line = self.screen.buffer[self.screen.cursor.y]
        prefix = ''.join(line[column].data for column in range(self.screen.cursor.x))
        cursor.setPosition(cursor.position() + len(prefix.encode('utf-16-le')) // 2)
        self.terminal_cursor = QTextCursor(cursor)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        self.cursor_visible = True
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        # QPlainTextEdit hides its caret in read-only mode. Input belongs to the
        # PTY, so draw the terminal cursor independently of the mouse selection.
        if self.pid is None or self.screen.cursor.hidden or not self.cursor_visible:
            return
        rect = self.cursorRect(self.terminal_cursor)
        rect.setWidth(self.fontMetrics().horizontalAdvance('M'))
        painter = QPainter(self.viewport())
        if self.hasFocus():
            painter.fillRect(rect, QColor(231, 237, 244, 180))
        else:
            painter.setPen(QColor('#a5b4c4'))
            painter.drawRect(rect.adjusted(0, 0, -1, -1))

    def _blink_cursor(self):
        self.cursor_visible = not self.cursor_visible
        self.viewport().update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.cursor_visible = True
        if self.pid is not None and QApplication.cursorFlashTime() > 0:
            self.cursor_timer.start()
        self.viewport().update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.cursor_timer.stop()
        self.cursor_visible = True
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'screen'):
            self._resize_shell()

    def _resize_shell(self):
        columns = max(20, self.viewport().width() // max(1, self.fontMetrics().horizontalAdvance('M')))
        rows = max(3, self.viewport().height() // max(1, self.fontMetrics().lineSpacing()))
        self.screen.resize(lines=rows, columns=columns)
        if self.fd is not None:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, columns, 0, 0))

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        modifiers = event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if control and shift and event.key() == Qt.Key.Key_C:
            self.copy()
            return
        if (control and shift and event.key() == Qt.Key.Key_V) or (shift and event.key() == Qt.Key.Key_Insert):
            self._paste()
            return
        keys = {Qt.Key.Key_Return: b'\r', Qt.Key.Key_Enter: b'\r', Qt.Key.Key_Backspace: b'\x7f',
                Qt.Key.Key_Tab: b'\t', Qt.Key.Key_Escape: b'\x1b', Qt.Key.Key_Up: b'\x1b[A',
                Qt.Key.Key_Down: b'\x1b[B', Qt.Key.Key_Right: b'\x1b[C', Qt.Key.Key_Left: b'\x1b[D',
                Qt.Key.Key_Home: b'\x1b[H', Qt.Key.Key_End: b'\x1b[F', Qt.Key.Key_Delete: b'\x1b[3~'}
        if control and Qt.Key.Key_A <= event.key() <= Qt.Key.Key_Z:
            data = bytes([event.key() - Qt.Key.Key_A + 1])
        else:
            data = keys.get(event.key(), event.text().encode())
        if data and self.fd is not None:
            self._write(data)
            if data in (b'\r', b'\x03', b'\x04'):
                self.at_prompt = False
            else:
                self.line_dirty = True
            self.state_changed.emit()

    def inputMethodEvent(self, event):
        if event.commitString() and self.fd is not None:
            self._write(event.commitString().encode())
            self.line_dirty = True
            self.state_changed.emit()
        event.accept()

    def _paste(self):
        text = QApplication.clipboard().text()
        if text and self.fd is not None:
            self._write(text.encode())
            self.line_dirty = True
            if '\n' in text or '\r' in text:
                self.at_prompt = False
            self.state_changed.emit()

    def _menu(self, point):
        menu = QMenu(self)
        menu.addAction('복사 (Ctrl+Shift+C)', self.copy)
        menu.addAction('붙여넣기 (Ctrl+Shift+V)', self._paste)
        menu.exec(self.mapToGlobal(point))

    def close_shell(self):
        self.paint_timer.stop()
        self.cursor_timer.stop()
        if self.writer:
            self.writer.setEnabled(False)
            self.writer.deleteLater()
            self.writer = None
        self.pending_input.clear()
        if self.notifier:
            self.notifier.setEnabled(False)
            self.notifier.deleteLater()
            self.notifier = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        if self.pid is not None:
            try:
                if os.waitpid(self.pid, os.WNOHANG)[0] == 0:
                    os.kill(self.pid, signal.SIGHUP)
                    deadline = time.monotonic() + .2
                    while os.waitpid(self.pid, os.WNOHANG)[0] == 0:
                        if time.monotonic() >= deadline:
                            os.kill(self.pid, signal.SIGKILL)
                            os.waitpid(self.pid, 0)
                            break
                        time.sleep(.01)
            except (ProcessLookupError, ChildProcessError):
                pass
            self.pid = None
        self.at_prompt = False
        self.viewport().update()
        self.state_changed.emit()
