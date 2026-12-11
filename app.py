"""bjVNet: native Qt Widgets environment editor."""
import argparse
import base64
from copy import deepcopy
import json
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QFontDatabase, QPainterPath, QPen, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QDialog, QFileDialog,
    QGraphicsScene,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from diagram import (BLUE, SIDES, BendHandle, ConnectionItem, NamespaceBox, TopologyItem,
                     TopologyView, adapt_manual_route, connection_point, move_route_segment, route_connection)
from bjvnet.config import TEMPLATE, load_environment
from bjvnet.model import build_snapshot
from editor import EnvironmentEditor, NetworkItemEditor
from bjvnet.runtime import validate_execution
from bjvnet.network_script import export_network_script, save_project
from runner import EnvironmentRunner

ROOT = Path(__file__).resolve().parent
DEFAULT_ENVIRONMENT = ROOT / "examples/linux-veth/environment.json"
if not DEFAULT_ENVIRONMENT.is_file():
    DEFAULT_ENVIRONMENT = TEMPLATE


class MainWindow(QMainWindow):
    def __init__(self, environment=DEFAULT_ENVIRONMENT):
        super().__init__()
        self.snapshot = None
        self.dirty = False
        self.target = "linux"
        self.selected = "dut"
        self.items = {}
        self.panels = {}
        self.layouts = {}
        self.tree_items = {}
        self.wires = []
        self.attachments = {}
        self.routes = {}
        self.manual_routes = {}
        self.bend_handles = {}
        self.bend_key = None
        self.close_pending = False
        self.rendering_network = False
        self.connect_source = None
        self.observation = None
        self.observation_phase = 'idle'
        self.runner = EnvironmentRunner(self)
        self.runner.observation_ready.connect(self.receive_observation)
        self.route_timer = QTimer(self)
        self.route_timer.setSingleShot(True)
        self.route_timer.timeout.connect(self.update_routes)
        self.setWindowTitle("bjVNet · 환경 편집·실행[*]")
        self.resize(1760, 1060)
        self.setMinimumSize(1100, 740)

        toolbar = QToolBar("보기", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        reload_action = QAction("설정 다시 읽기", self)
        reload_action.setShortcut("Ctrl+R")
        reload_action.triggered.connect(self.reload)
        toolbar.addAction(reload_action)
        toolbar.addSeparator()
        fit_action = toolbar.addAction("화면에 맞춤", lambda: self.canvas.fit())
        fit_action.setShortcut("Ctrl+0")
        actual_size_action = toolbar.addAction('100% 보기', lambda: self.canvas.resetTransform())
        actual_size_action.setShortcut('Ctrl+1')
        toolbar.addAction("확대 +", lambda: self.canvas.zoom(1.2))
        toolbar.addAction("축소 −", lambda: self.canvas.zoom(1 / 1.2))
        self.align_action = toolbar.addAction("가까운 접점 정렬")
        self.align_action.setCheckable(True)
        self.align_action.setChecked(True)
        self.align_action.setToolTip("가까운 접점·박스 모서리·규격에 맞춥니다. 해제하면 선택한 간격만 사용합니다.")
        self.reset_layout_action = toolbar.addAction("자동 배치", self.reset_layout)
        self.reset_layout_action.setToolTip('현재 보기의 배치를 Windows → WSL → DUT → Peer 순서로 정렬합니다')
        self.reset_bend_action = toolbar.addAction("꺾임 초기화", self.reset_bend)
        self.reset_bend_action.setEnabled(False)
        toolbar.addSeparator()
        self.json_action = toolbar.addAction("JSON 위치", self.show_json)
        self.edit_action = toolbar.addAction("환경 편집…", self.edit_environment)
        self.save_action = toolbar.addAction("저장", self.save)
        self.save_action.setShortcut("Ctrl+S")
        self.save_as_action = toolbar.addAction("다른 이름으로 저장…", lambda: self.save(save_as=True))
        self.edit_action.setEnabled(False)
        self.save_action.setEnabled(False)
        self.save_as_action.setEnabled(False)
        toolbar.addAction("Linux veth 예제 열기", self.open_example)
        toolbar.addAction('새 네트워크', self.new_network)
        self.addToolBarBreak()
        graph_toolbar = QToolBar('네트워크 그리기', self)
        graph_toolbar.setMovable(False)
        self.addToolBar(graph_toolbar)
        self.node_action = graph_toolbar.addAction('노드 추가', lambda: self.add_network_item('nodes'))
        self.port_action = graph_toolbar.addAction('포트 추가', lambda: self.add_network_item('ports'))
        self.connect_action = graph_toolbar.addAction('포트 연결', self.begin_connection)
        self.connect_action.setCheckable(True)
        self.disconnect_action = graph_toolbar.addAction('연결 삭제', self.delete_network_link)
        self.delete_action = graph_toolbar.addAction('항목 삭제', self.delete_network_item)
        self.plan_action = graph_toolbar.addAction('실행 계획', self.show_network_plan)
        self.graph_actions = (self.node_action, self.port_action, self.connect_action,
                              self.disconnect_action, self.delete_action, self.plan_action)
        self.graph_hint = QLabel('  자유 네트워크: 노드 → 포트 → 포트 연결 → 저장 → 실행')
        graph_toolbar.addWidget(self.graph_hint)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 18, 24, 16)
        layout.setSpacing(13)
        self.setCentralWidget(central)
        header = QHBoxLayout()
        title = QLabel("시험 환경 구성")
        title.setStyleSheet("font-size:24px; font-weight:700; color:#233c55")
        header.addWidget(title)
        self.project_label = QLabel("  Linux / QNX")
        header.addWidget(self.project_label)
        header.addStretch()
        header.addWidget(QLabel("환경 정의 편집 · 실행 상태는 실행 영역에서 확인"))
        layout.addLayout(header)

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("환경 정의 파일"))
        self.root_input = QLineEdit(str(Path(environment).expanduser().resolve()))
        self.root_input.setAccessibleName("환경 정의 JSON 파일 경로")
        self.root_input.returnPressed.connect(self.reload)
        source_row.addWidget(self.root_input, 1)
        browse = QPushButton("파일 열기…")
        browse.clicked.connect(self.browse)
        source_row.addWidget(browse)
        self.reload_button = QPushButton("설정 다시 읽기")
        self.reload_button.clicked.connect(self.reload)
        source_row.addWidget(self.reload_button)
        layout.addLayout(source_row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setStyleSheet("color:#72849a; font-size:12px")
        layout.addWidget(self.status)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error.setStyleSheet("background:#fff0ed; color:#943b30; padding:14px; border:1px solid #ebc7c0; border-radius:5px")
        self.error.hide()
        layout.addWidget(self.error)

        tabs = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.linux_button, self.qnx_button = QPushButton("Linux · 04"), QPushButton("QNX · 03")
        for button, target in ((self.linux_button, "linux"), (self.qnx_button, "qnx")):
            button.setCheckable(True)
            self.group.addButton(button)
            button.clicked.connect(lambda checked=False, value=target: self.change_view(value))
            tabs.addWidget(button)
        self.linux_button.setChecked(True)
        tabs.addStretch()
        self.service_label = QLabel()
        tabs.addWidget(self.service_label)
        tabs.addWidget(QLabel("   파일 기반 구성"))
        layout.addLayout(tabs)

        runtime_row = QHBoxLayout()
        self.script_button = QPushButton('실행 스크립트 생성…')
        self.script_button.setToolTip('현재 구성으로 네트워크만 준비·확인·종료하는 스크립트를 만듭니다.')
        self.script_button.clicked.connect(self.export_script)
        self.project_button = QPushButton('프로젝트 예제 만들기…')
        self.project_button.clicked.connect(self.create_project)
        runtime_row.addWidget(self.project_button)
        self.direct_controls = QPushButton('직접 실행 도구')
        self.direct_controls.setCheckable(True)
        self.direct_controls.setToolTip('네트워크만 준비·종료합니다. 앱·VM·시험은 프로젝트에서 실행합니다.')
        runtime_row.addWidget(self.direct_controls)
        runtime_row.addWidget(self.script_button)
        self.script_button.setVisible(False)
        self.direct_controls.toggled.connect(self.script_button.setVisible)
        self.run_button = QPushButton('환경 실행')
        self.run_button.setToolTip('선택한 Linux/QNX 환경을 저장된 JSON으로 기동합니다. 관리자 권한이 필요합니다.')
        self.run_button.clicked.connect(self.start_environment)
        self.stop_button = QPushButton('환경 종료')
        self.stop_button.clicked.connect(self.runner.stop)
        self.status_button = QPushButton('상태 확인')
        self.status_button.clicked.connect(self.check_runtime_status)
        self.runtime_label = QLabel(self.runner.message)
        self.runtime_label.setWordWrap(True)
        for button in (self.run_button, self.stop_button):
            runtime_row.addWidget(button)
            button.setVisible(False)
            self.direct_controls.toggled.connect(button.setVisible)
        runtime_row.addWidget(self.status_button)
        self.status_button.setToolTip('실행하지 않고 현재 정의의 namespace·NIC·TAP을 조회합니다. namespace 조회에는 관리자 인증이 필요할 수 있습니다.')
        runtime_row.addWidget(self.runtime_label, 1)
        layout.addLayout(runtime_row)
        self.observation_label = QLabel('현재 망: 조회하지 않음 · 상태 확인으로 기존 자원을 조회할 수 있습니다.')
        self.observation_label.setWordWrap(True)
        self.observation_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.observation_label)

        connections = QHBoxLayout()
        connections.addWidget(QLabel("선 접점"))
        self.link_combo = QComboBox()
        self.link_combo.setMinimumWidth(220)
        self.link_combo.setAccessibleName("접점을 지정할 연결선")
        self.link_combo.currentIndexChanged.connect(self.show_connection_sides)
        connections.addWidget(self.link_combo, 1)
        self.source_side, self.target_side = QComboBox(), QComboBox()
        for label, combo in (("시작 면", self.source_side), ("끝 면", self.target_side)):
            connections.addWidget(QLabel(label))
            for text, value in (("자동", "auto"), ("위", "top"), ("아래", "bottom"), ("왼쪽", "left"), ("오른쪽", "right")):
                combo.addItem(text, value)
            combo.setAccessibleName(label)
            combo.currentIndexChanged.connect(self.change_connection_sides)
            connections.addWidget(combo)
        connections.addSpacing(16)
        connections.addWidget(QLabel("이동·크기 간격"))
        self.grid_combo = QComboBox()
        for step in (10, 20, 40):
            self.grid_combo.addItem(str(step), step)
        self.grid_combo.setCurrentIndex(1)
        self.grid_combo.currentIndexChanged.connect(self.change_grid_step)
        connections.addWidget(self.grid_combo)
        layout.addLayout(connections)
        self.routing_status = QLabel()
        self.routing_status.setStyleSheet("color:#9a4934; font-size:12px")
        self.routing_status.hide()
        layout.addWidget(self.routing_status)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["구성 항목", "현재 상태"])
        self.tree.setMinimumWidth(160)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 165)
        self.tree.setColumnWidth(1, 90)
        self.tree.currentItemChanged.connect(self.tree_selected)
        splitter.addWidget(self.tree)
        self.scene = QGraphicsScene(self)
        self.scene.selectionChanged.connect(self.scene_selected)
        self.canvas = TopologyView(self.scene)
        splitter.addWidget(self.canvas)
        detail_panel = QWidget()
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.addWidget(QLabel("선택 항목 · 환경 JSON · 실행 로그"))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("선택 항목 상세")
        self.details.setMinimumWidth(290)
        json_panel = QWidget()
        json_layout = QVBoxLayout(json_panel)
        json_layout.setContentsMargins(0, 0, 0, 0)
        self.json_path = QLabel()
        self.json_path.setWordWrap(True)
        self.json_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        json_layout.addWidget(self.json_path)
        self.json_locations = QComboBox()
        self.json_locations.setAccessibleName('선택 항목의 JSON 위치')
        self.json_locations.currentIndexChanged.connect(self.focus_json_location)
        json_layout.addWidget(self.json_locations)
        self.json_view = QPlainTextEdit()
        self.json_view.setReadOnly(True)
        self.json_view.setAccessibleName('환경 JSON 원문 · 현재 편집본')
        json_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        json_font.setPointSizeF(QApplication.font().pointSizeF())
        self.json_view.setFont(json_font)
        json_layout.addWidget(self.json_view)
        self.runtime_output = QPlainTextEdit()
        self.runtime_output.setReadOnly(True)
        self.runtime_output.setMaximumBlockCount(2500)
        self.runtime_output.setAccessibleName('환경 실행 및 상태 조회 로그')
        self.runner.output.connect(self.append_runtime_output)
        self.runner.changed.connect(self.runtime_changed)
        self.detail_tabs = QTabWidget()
        self.detail_tabs.addTab(self.details, "상세")
        self.detail_tabs.addTab(json_panel, "JSON")
        self.detail_tabs.addTab(self.runtime_output, "실행 로그")
        detail_layout.addWidget(self.detail_tabs)
        splitter.addWidget(detail_panel)
        splitter.setSizes([280, 1060, 440])
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)
        note = QLabel("모든 연결 포트의 동그라미: 접점 면 선택  ·  선이 여러 개인 포트는 상단 목록에서 연결선 선택\n"
                      "선 클릭 → 네모 손잡이 드래그: 꺾임 위치 조절  ·  노드 이름 머리글 클릭: 노드 상세\n"
                      "박스 드래그: 이동  ·  오른쪽 아래 손잡이: 크기 조절  ·  가까운 접점은 자동 정렬  ·  바깥 빈 공간: 화면 이동\n"
                      "이름·IP·QEMU 매핑 더블클릭: 관련 설정 편집  ·  자동 배치: 영역 분리·접점 정렬\n"
                      "실선: 물리·가상 연결  ·  점선: IP 처리·앱 경로  |  환경 설정과 화면 배치는 저장 버튼으로 environment.json에 기록합니다.\n"
                      "구성도는 파일 정의입니다. 실행기 동작은 실행 영역, 실제 망·프로세스 조회 결과는 실행 로그에서 확인하세요.")
        note.setWordWrap(True)
        note.setToolTip(note.text())
        note.setText('박스 드래그·모서리: 이동·크기 조절 · 이름·IP·QEMU 매핑 더블클릭: 설정 편집\n'
                     '동그라미: 접점 면 선택 · 선의 네모 손잡이: 꺾임 조절 · Ctrl+휠: 확대·축소 · Ctrl+1: 100% 보기\n'
                     '구성도는 파일 정의입니다. 실제 망·프로세스 조회 결과는 실행 로그에서 확인하세요.')
        note.setStyleSheet("color:#7c8c9e; font-size:12px")
        layout.addWidget(note)
        self.help_note, self.example_help = note, note.text()
        self.statusBar().showMessage("환경 편집 → JSON 저장 → 환경 실행 · 기동은 실행 버튼을 누를 때만 수행합니다.")
        self.setStyleSheet("QMainWindow { background:#f5f7fa; } QToolBar { spacing:12px; padding:7px; background:white; border-bottom:1px solid #dce4ed; }"
                           "QLineEdit, QPlainTextEdit, QTreeWidget { background:white; color:#263d55; border:1px solid #d8e1eb; border-radius:5px; padding:6px; }"
                           "QPushButton { padding:8px 14px; background:white; border:1px solid #cddae8; border-radius:5px; color:#3c5f86; }"
                           "QPushButton:checked { background:#e7f1ff; border:1px solid #4c80bb; color:#205c9f; }"
                           "QPushButton:hover { background:#edf5ff; } QSplitter::handle { background:#e7edf4; }")
        self.reload()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "환경 정의 열기", self.root_input.text(), "환경 정의 (*.json)")
        if path:
            self.root_input.setText(path)
            self.reload()

    def open_example(self):
        self.root_input.setText(str(DEFAULT_ENVIRONMENT))
        self.reload()

    def mark_dirty(self):
        if self.snapshot:
            self.dirty = True
            self.setWindowModified(True)
            self.statusBar().showMessage("미저장 변경 · 환경 파일에 기록하려면 저장하세요. 실제 망에는 아직 적용되지 않았습니다.")
            self.runtime_changed()
            self.refresh_observed_items()

    def confirm_discard(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(self, "미저장 변경", "환경 정의/화면 배치 변경을 저장할까요?",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def closeEvent(self, event):
        if self.close_pending:
            if self.runner.active or self.runner.command_active or self.runner.cleanup_needed:
                event.ignore()
            else:
                event.accept()
            return
        if self.confirm_discard():
            if self.runner.active or self.runner.command_active or self.runner.cleanup_needed:
                self.close_pending = True
                self.runner.stop()
                event.ignore()
            else:
                event.accept()
        else:
            event.ignore()

    def edit_environment(self, checked=False, *, pointers=None):
        if self.snapshot is None:
            return
        dialog = EnvironmentEditor(self.snapshot['document'], self, pointers=pointers)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.document['schema_version'] == 2:
                self.apply_network(dialog.document)
                return
            self.remember_layout()
            self.snapshot = build_snapshot(dialog.document, self.snapshot['root'])
            self.render_view()
            self.mark_dirty()

    def save(self, checked=False, save_as=False):
        if self.snapshot is None:
            return False
        path = self.snapshot['root']
        if Path(path) in (TEMPLATE, ROOT / 'bjvnet/templates/network.json') or Path(path).name != 'environment.json':
            save_as = True
            path = str(Path.cwd() / 'environment.json' if Path(path).parent == TEMPLATE.parent
                       else Path(path).with_name('environment.json'))
        if save_as:
            path, _ = QFileDialog.getSaveFileName(self, '환경 정의 저장', path, '환경 정의 (*.json)')
            if not path:
                return False
            if not path.lower().endswith('.json'):
                path += '.json'
        self.remember_layout()
        document = deepcopy(self.snapshot['document'])
        old_root = self.snapshot['root']
        document['layout'] = {}
        for (root, target), layout in self.layouts.items():
            if root == old_root:
                document['layout'][target] = {
                    'boxes': {key: list(value) for key, value in layout['boxes'].items()},
                    'attachments': [{'a': key[0], 'b': key[1], 'sides': list(value)} for key, value in layout['attachments'].items()],
                    'manual_routes': [{'a': key[0], 'b': key[1], 'route': json.loads(json.dumps(value))} for key, value in layout['manual_routes'].items()]}
        try:
            save_project(path, document, overwrite=True)
            new_root = str(Path(path).resolve())
            for (root, target), value in list(self.layouts.items()):
                if root == old_root:
                    self.layouts[(new_root, target)] = value
            self.snapshot = build_snapshot(document, path)
            self.root_input.setText(new_root)
            self.render_view()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, '저장 실패', str(exc))
            return False
        self.dirty = False
        self.setWindowModified(False)
        self.statusBar().showMessage(f'프로젝트 설정과 network.sh 저장됨: {path}')
        self.runtime_changed()
        return True

    def reload(self):
        if not self.confirm_discard():
            if self.snapshot:
                self.root_input.setText(self.snapshot['root'])
            return
        self.observation = None
        self.observation_label.setText('현재 망: 조회하지 않음 · 상태 확인으로 기존 자원을 조회할 수 있습니다.')
        self.route_timer.stop()
        self.clear_bend_handles()
        self.snapshot = None
        self.dirty = False
        self.setWindowModified(False)
        self.items.clear()
        self.panels.clear()
        self.tree_items.clear()
        self.wires.clear()
        self.routes.clear()
        self.attachments.clear()
        self.manual_routes.clear()
        self.layouts.clear()
        self.reset_bend_action.setEnabled(False)
        with QSignalBlocker(self.link_combo):
            self.link_combo.clear()
        self.source_side.setEnabled(False)
        self.target_side.setEnabled(False)
        self.routing_status.hide()
        with QSignalBlocker(self.scene), QSignalBlocker(self.tree):
            self.scene.clear()
            self.tree.clear()
        self.details.clear()
        self.json_view.clear()
        self.json_path.clear()
        self.json_locations.clear()
        self.service_label.clear()
        for action in (self.json_action, self.edit_action, self.save_action, self.save_as_action):
            action.setEnabled(False)
        self.error.hide()
        self.status.setText('환경 정의 읽는 중… 이전 구성은 표시하지 않습니다.')
        self.reload_button.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if not self.root_input.text().strip():
                raise ValueError('환경 정의 파일 경로를 입력하세요')
            path = Path(self.root_input.text()).expanduser().resolve()
            document = load_environment(path)
            self.snapshot = build_snapshot(document, path)
            self.root_input.setText(str(path))
            for target, layout in document['layout'].items():
                self.layouts[(str(path), target)] = {
                    'boxes': {key: tuple(value) for key, value in layout['boxes'].items()},
                    'attachments': {(item['a'], item['b']): tuple(item['sides']) for item in layout['attachments']},
                    'manual_routes': {(item['a'], item['b']): item['route'] for item in layout['manual_routes']}}
            when = datetime.fromisoformat(self.snapshot['read_at']).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')
            self.status.setText(f'환경 정의 읽음 · {when} · 파일 기반 구성')
            for action in (self.json_action, self.edit_action, self.save_action, self.save_as_action):
                action.setEnabled(True)
            self.render_view()
        except (ValueError, OSError, RuntimeError) as exc:
            self.snapshot = None
            self.status.setText('환경 정의 읽기 실패 · 표시할 최신 구성 없음')
            self.error.setText(f'{exc}\n파일을 확인한 뒤 다시 읽으세요.')
            self.error.show()
        finally:
            QApplication.restoreOverrideCursor()
            self.reload_button.setEnabled(True)
            self.runtime_changed()

    def start_environment(self):
        if not self.snapshot or self.runner.active or self.runner.command_active or self.runner.cleanup_needed:
            return
        if self.dirty and not self.save():
            return
        try:
            path = self.snapshot['root']
            document = load_environment(path)
            if document != self.snapshot['document']:
                raise ValueError('JSON 파일이 외부에서 변경됐습니다. 설정을 다시 읽고 실행하세요.')
            validate_execution(document, Path(path).parent, self.target)
            self.detail_tabs.setCurrentWidget(self.runtime_output)
            self.append_runtime_output(f'\n=== {self.target.upper()} 실행 · {path} ===\n')
            self.runner.start(path, self.target, self.snapshot['sources'][0]['sha256'])
        except (ValueError, OSError, RuntimeError) as exc:
            self.append_runtime_output(str(exc) + '\n')
            self.detail_tabs.setCurrentWidget(self.runtime_output)
            self.runtime_label.setText('실행하지 못했습니다 · 실행 로그를 확인하세요')

    def export_script(self):
        if not self.snapshot or (self.dirty and not self.save()):
            return
        path, _ = QFileDialog.getSaveFileName(self, '네트워크 실행 스크립트 생성',
                                             str(Path(self.snapshot['root']).with_name('network.sh')),
                                             'Bash 실행 스크립트 (*.sh)')
        if not path:
            return
        if not path.endswith('.sh'):
            path += '.sh'
        try:
            destination = Path(path).resolve()
            managed_project = (Path(self.snapshot['root']).name == 'environment.json'
                               and destination == Path(self.snapshot['root']).with_name('network.sh'))
            script = export_network_script(self.snapshot['document'], self.snapshot['root'], self.target, path, project=managed_project)
            import shlex
            command = shlex.quote(str(script))
            self.detail_tabs.setCurrentWidget(self.runtime_output)
            self.append_runtime_output(f'\n=== 네트워크 스크립트 생성 완료 ===\n{script}\n'
                                       f'Linux 시작: {command} start linux\n종료: {command} stop\n'
                                       '필요한 sudo 인증은 터미널에서 받습니다. 서버·Peer·QEMU는 자동 실행하지 않습니다.\n'
                                       '생성된 Bash에서 설정과 ip/iptables 명령을 직접 읽을 수 있습니다.\n'
                                       '시작 마지막에 실제 링크·주소를 확인합니다. 변경 시 stop 후 재실행하세요.\n')
            if self.snapshot['document']['schema_version'] == 1:
                self.append_runtime_output(f'QNX 시작: {command} start qnx\n')
                self.append_runtime_output('QEMU TAP helper와 설정은 스크립트 안에 포함되어 있습니다.\n'
                                           'QNX는 호스트 TAP까지 준비합니다. 게스트 NIC는 VM 기동 전까지 미검증입니다.\n')
            self.statusBar().showMessage('실행 스크립트 생성됨 · 실제 망은 터미널에서 실행할 때 로딩됩니다.')
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, '스크립트 생성 실패', str(exc))

    def create_project(self):
        if not self.snapshot:
            return
        folder = QFileDialog.getExistingDirectory(self, '프로젝트 폴더 선택')
        if not folder:
            return
        try:
            outputs = save_project(Path(folder) / 'environment.json', deepcopy(self.snapshot['document']))
            self.root_input.setText(str(outputs[0]))
            self.dirty = False
            self.reload()
            self.append_runtime_output('\n프로젝트 준비 완료 · 수정할 파일은 environment.json입니다.\n'
                                       + '\n'.join(str(path) for path in outputs)
                                       + '\nGUI 저장 시 network.sh도 갱신됩니다.\n'
                                         '시작: ./network.sh start linux 또는 ./network.sh start qnx\n종료: ./network.sh stop\n')
            self.detail_tabs.setCurrentWidget(self.runtime_output)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, '프로젝트 생성 실패', str(exc))

    def check_runtime_status(self):
        if self.runner.command_active:
            return
        if not self.snapshot and not self.runner.active and not self.runner.cleanup_needed:
            return
        try:
            self.observation = None
            self.observation_label.setText('현재 망 조회 중 · 관리자 인증이 필요하면 실행 로그를 확인하세요.')
            self.refresh_observed_items()
            self.detail_tabs.setCurrentWidget(self.runtime_output)
            self.runner.status(self.snapshot['root'] if self.snapshot else self.runner.context['path'], self.target,
                               self.snapshot['document'] if self.snapshot else None)
        except (ValueError, OSError, RuntimeError) as exc:
            self.append_runtime_output(str(exc) + '\n')
            self.observation_label.setText('현재 망 조회 실패 · 실행 로그를 확인하세요.')

    def receive_observation(self, result):
        if self.snapshot is None:
            return
        current = {key: value for key, value in self.snapshot['document'].items() if key != 'layout'}
        requested = {key: value for key, value in (result['document'] or {}).items() if key != 'layout'}
        if result['path'] != self.snapshot['root'] or result['target'] != self.target or requested != current:
            self.observation_label.setText('조회 중 구성이 변경됐습니다 · 현재 구성을 다시 조회하세요.')
            return
        observation, error = result['observation'], result['error']
        if not error:
            try:
                timestamp = datetime.fromisoformat(observation['observed_at']).astimezone()
                when = timestamp.strftime('%H:%M:%S')
                if any(observation.get(name + 'ns') != os.readlink('/proc/self/ns/' + name) for name in ('net', 'mnt')):
                    raise ValueError('GUI와 다른 network/mount namespace에서 조회했습니다')
            except (KeyError, TypeError, ValueError) as exc:
                error = str(exc)
        if error:
            self.observation = None
            self.observation_label.setText('현재 망 조회 실패 · ' + error)
        else:
            self.observation = {**result, 'document': deepcopy(current), 'display_time': timestamp.strftime('%Y-%m-%d %H:%M:%S %Z')}
            self.observation_label.setText(f'현재 망 관측: {when} · 조회 시점의 존재·UP/DOWN 표시 · 소유 여부·앱·통신은 미확인')
        self.refresh_observed_items()
        if not error:
            self.detail_tabs.setCurrentWidget(self.details)

    def observed_state(self, entity):
        resource = None
        if self.observation:
            resources = self.observation['observation']['resources']
            resource = next((resources[source['pointer']] for source in entity['sources'] if source['pointer'] in resources), None)
        if resource is None:
            return '미조회', '#788594', ['실제 실행 상태: 조회하지 않음']
        state, kind = resource.get('state'), resource.get('kind')
        if state == 'missing':
            label, color = '없음', '#788594'
        elif state == 'unavailable':
            label, color = '조회 불가', '#a56a13'
        elif state == 'unobserved':
            label, color = ('게스트 미조회' if kind == 'guest' else '미조회'), '#788594'
        elif state == 'present' and kind != 'interface':
            label, color = ('호스트 존재' if kind == 'qemu_namespace' else '존재'), '#2f73ad'
        elif state == 'present':
            label, color = ('UP', '#228453') if resource.get('up') else ('DOWN', '#a56a13')
            if resource.get('address_match') is False or resource.get('kind_match') is False:
                label, color = '설정 다름', '#b44b3f'
        else:
            label, color = '조회 불가', '#a56a13'
        lines = ['실제 자원 관측: ' + label, '조회 시각: ' + self.observation['display_time']]
        if resource.get('reason'):
            lines.append(resource['reason'])
        if kind == 'interface' and state == 'present':
            lines += ['현재 인터페이스: ' + resource.get('interface', ''),
                      '현재 상태: ' + ('UP' if resource.get('up') else 'DOWN'),
                      '현재 IPv4: ' + (' · '.join(resource.get('addresses', [])) or '주소 없음'),
                      '현재 종류: ' + str(resource.get('actual_kind') or '일반 NIC'),
                      'carrier: ' + ('있음' if resource.get('carrier') else '없음/미보고')]
            if resource.get('address_match') is False:
                lines.append('설정된 주소와 현재 주소가 다릅니다')
            if resource.get('kind_match') is False:
                lines.append('설정된 종류와 현재 종류가 다릅니다')
        if kind == 'qemu_namespace':
            lines.append('QEMU용 호스트 namespace 관측입니다. QNX 게스트 부팅·NIC는 미조회입니다')
        lines.append('존재 여부는 소유·통신 성공을 뜻하지 않습니다. 기존 자원은 자동 인수하거나 종료하지 않습니다')
        return label, color, lines

    def refresh_observed_items(self):
        if self.snapshot is None:
            return
        if self.observation and (self.observation['path'] != self.snapshot['root'] or self.observation['target'] != self.target
                                 or self.observation['document'] != {key: value for key, value in self.snapshot['document'].items() if key != 'layout'}):
            self.observation = None
            self.observation_label.setText('구성이 변경됐습니다 · 현재 망 상태를 다시 조회하세요.')
        for id, box in self.items.items():
            label, color, lines = self.observed_state(box.entity)
            box.observed_label, box.observed_color = label, QColor(color)
            if box.observation_tip_base is None:
                box.observation_tip_base = box.toolTip()
            box.setToolTip(box.observation_tip_base + '\n\n' + '\n'.join(lines))
            box.update()
            if id in self.tree_items:
                item = self.tree_items[id]
                item.setText(1, label)
                item.setForeground(1, QColor(color))
                item.setToolTip(1, '\n'.join(lines))
        if self.selected in self.items:
            self.select_entity(self.selected)

    def append_runtime_output(self, text):
        cursor = self.runtime_output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.runtime_output.setTextCursor(cursor)
        self.runtime_output.ensureCursorVisible()

    def runtime_changed(self):
        active = self.runner.active
        command = self.runner.command_active
        if self.runner.phase != self.observation_phase:
            self.observation_phase = self.runner.phase
            if self.observation:
                self.observation = None
                self.observation_label.setText('실행 상태가 변경됐습니다 · 현재 망 상태를 다시 조회하세요.')
                self.refresh_observed_items()
        self.run_button.setText('저장 후 실행' if self.dirty else '환경 실행')
        owned = active or self.runner.cleanup_needed
        self.script_button.setEnabled(self.snapshot is not None)
        self.project_button.setEnabled(self.snapshot is not None)
        if owned:
            self.direct_controls.setChecked(True)
        self.direct_controls.setEnabled(not owned and not command)
        self.run_button.setEnabled(self.snapshot is not None and not owned and not command)
        self.stop_button.setEnabled(owned and not command and not self.runner.stop_requested)
        self.status_button.setEnabled((self.snapshot is not None or owned) and not command)
        message = self.runner.message
        if not owned and not command and self.runner.phase == 'idle':
            message = '프로젝트 예제 만들기 → 설정 편집·저장 → network.sh start · 수정할 파일은 environment.json입니다'
        if active and self.runner.context:
            message += ' · 실행 시 정의 사용 (편집/저장은 재실행 시 적용)'
        self.runtime_label.setText(message)
        graph = self.snapshot is not None and self.snapshot['document']['schema_version'] == 2
        for action in self.graph_actions:
            action.setEnabled(graph)
        self.graph_hint.setText('  포트 연결: 두 포트를 차례로 선택 · 네트워크만 실행합니다' if graph
                                else '  기존 Linux/QNX 네트워크(v1) · 자유 편집은 새 네트워크(v2)에서 시작하세요')
        if self.close_pending and self.runner.phase == 'stop_failed':
            self.close_pending = False
        elif self.close_pending and not owned and not command:
            QTimer.singleShot(0, self.close)
        elif self.close_pending and owned and not command and not self.runner.stop_requested:
            self.runner.stop()

    def change_view(self, target):
        self.remember_layout()
        self.target = target
        self.linux_button.setChecked(target == "linux")
        self.qnx_button.setChecked(target == "qnx")
        if self.snapshot:
            self.render_view()

    def render_view(self):
        if self.snapshot['document']['schema_version'] == 2:
            self.render_network()
            return
        self.linux_button.setVisible(True)
        self.qnx_button.setVisible(True)
        self.help_note.setText(self.example_help)
        document = self.snapshot['document']
        self.project_label.setText('  ' + document['name'] + ' · Linux / QNX')
        self.linux_button.setText('Linux')
        self.qnx_button.setText('QNX')
        view = self.snapshot["views"][self.target]
        data = {e["id"]: e for e in view["entities"]}
        if self.selected not in data:
            self.selected = "dut"
        with QSignalBlocker(self.scene), QSignalBlocker(self.tree):
            self.clear_view()
            for node_id, port_ids in (("windows", []), ("wsl-client", []), ("wsl", ["host", "router"]),
                                      ("dut", [e["id"] for e in view["entities"] if e["kind"] == "port" and e["id"] not in ("host", "router", "peer-port")]),
                                      ("peer", ["peer-port"])):
                node = QTreeWidgetItem(self.tree, [data[node_id]["name"]])
                node.setData(0, Qt.ItemDataRole.UserRole, node_id)
                self.tree_items[node_id] = node
                for id in port_ids:
                    label = data[id]["name"]
                    if self.target == "qnx" and id in ("router", "peer-port"):
                        label += " · 호스트 TAP"
                    elif self.target == "qnx" and id in ("up", "down"):
                        label += " · 게스트 NIC"
                    child = QTreeWidgetItem(node, [label])
                    child.setData(0, Qt.ItemDataRole.UserRole, id)
                    child.setToolTip(0, data[id]["role"] + "\n" + data[id]["namespace"])
                    self.tree_items[id] = child
                node.setExpanded(True)
            self.base_scene_rect = QRectF(0, 0, 1440, 560)
            self.scene.setSceneRect(self.base_scene_rect)
            windows = data["windows"]
            ip = next(f["value"] for f in windows["fields"] if f["label"] == "설정된 Windows IP")
            self.panel(windows, 25, 122.5, 285, 140, "#c7d7e7", (windows["role"], "설정된 IP: " + ip))
            addresses = document['network']['addresses']
            tester = self.panel(data['wsl-client'], 25, 292.5, 285, 160, '#c7d7e7',
                                ('시험 클라이언트 · WSL 기본 namespace',
                                 '송신 IP: ' + addresses['snat']['ip'], '대상 DUT: ' + addresses['dut_up']['ip']))
            panel = self.panel(data["wsl"], 350, 40, 285, 350, "#c7d7e7",
                               ("기본 namespace · 망/프로세스 실행 공간", "라우팅 · DNAT/SNAT"))
            self.add_item(data["host"], (15, 100, 255, 105), parent=panel)
            self.add_item(data["router"], (15, 225, 255, 105), parent=panel)
            dut_fields = {field["label"]: field["value"] for field in data["dut"]["fields"]}
            dut_notes = (dut_fields["노드 방식"],
                         dut_fields['연결 방식'])
            panel = self.panel(data["dut"], 695, 167.5, 355, 350, "#accdc2", dut_notes)
            self.add_item(data["up"], (15, 100, 325, 100), parent=panel)
            self.add_item(data["down"], (15, 230, 325, 100), parent=panel)
            panel = self.panel(data["peer"], 1110, 315, 280, 205, "#e6cca9", ("하위 노드 · Linux namespace",))
            self.add_item(data["peer-port"], (15, 80, 250, 105), parent=panel)
            self.connect_view(view)
        fields = data["dut"]["fields"]
        self.service_label.setText(" / ".join(f"{f['label'][:3]} {f['value']}" for f in fields if f["label"] in ("UDP 서비스 포트", "TCP 서비스 포트")))
        self.select_entity(self.selected)
        self.refresh_observed_items()
        self.canvas.fit()

    def clear_view(self):
        self.clear_bend_handles()
        self.items.clear()
        self.panels.clear()
        self.tree_items.clear()
        self.wires.clear()
        self.routes.clear()
        self.route_timer.stop()
        self.scene.clear()
        self.tree.clear()

    def connect_view(self, view):
        data = {entity["id"]: entity for entity in view["entities"]}
        boxes = {**{"panel:" + k: v for k, v in self.panels.items()},
                 **{k: v for k, v in self.items.items() if v.entity["kind"] == "port"}}
        saved = self.layouts.get((self.snapshot["root"], self.target), {})
        for id, (x, y, width, height) in saved.get("boxes", {}).items():
            if id in boxes:
                boxes[id].setRect(0, 0, width, height)
                boxes[id].setPos(x, y)
        if self.snapshot['document']['schema_version'] == 1 and 'wsl-client' in self.panels and 'panel:wsl-client' not in saved.get('boxes', {}):
            tester = self.panels['wsl-client']
            # Older documents have no client card. Add it in free space
            # beside the saved topology without moving any existing box.
            wsl = self.panels['wsl'].mapRectToScene(self.panels['wsl'].rect())
            windows = self.panels['windows'].mapRectToScene(self.panels['windows'].rect())
            router = self.items['router'].mapRectToScene(self.items['router'].rect())
            x = min(windows.left(), wsl.left() - tester.rect().width() - 40)
            y = router.center().y() - tester.rect().height() / 2
            other = [box.sceneBoundingRect() for box in self.panels.values() if box is not tester]
            while True:
                collisions = [rect for rect in other if rect.intersects(QRectF(x, y, tester.rect().width(), tester.rect().height()).adjusted(-15, -15, 15, 15))]
                if not collisions:
                    break
                y = max(rect.bottom() for rect in collisions) + 30
            tester.setPos(x, y)
        valid_links = {(link["a"], link["b"]) for link in view["links"]}
        for id, item in self.items.items():
            item.connected = any(id in key for key in valid_links)
        self.attachments = {key: value for key, value in saved.get("attachments", {}).items() if key in valid_links}
        self.manual_routes = {key: value for key, value in saved.get("manual_routes", {}).items() if key in valid_links}
        for link in view["links"]:
            self.draw_link(link)
        with QSignalBlocker(self.link_combo):
            self.link_combo.clear()
            for link in view["links"]:
                label = f"{data[link['a']]['name']} ↔ {data[link['b']]['name']}"
                if self.snapshot['document']['schema_version'] == 2:
                    document = self.snapshot['document']
                    endpoints = [document['nodes'][document['ports'][link[end]]['node']]['name'] + '/' + data[link[end]]['name']
                                 for end in ('a', 'b')]
                    label = ' ↔ '.join(endpoints)
                if link.get("label"):
                    label += " · " + link["label"]
                self.link_combo.addItem(label, (link["a"], link["b"]))
        self.update_routes()
        self.show_connection_sides()

    def panel(self, entity, x, y, width, height, color, notes=()):
        box = NamespaceBox(QRectF(x, y, width, height), entity, color, self.geometry_changed, notes)
        box.grid_step = self.grid_combo.currentData()
        box.align_geometry = self.align_geometry
        self.scene.addItem(box)
        box.side_selected = self.choose_box_side
        box.entity_selected = self.select_entity
        if self.snapshot['document']['schema_version'] == 2:
            box.editable_fields['name'] = ['/nodes/' + entity['id'] + '/name']
            if self.snapshot['document']['nodes'][entity['id']]['kind'] == 'namespace':
                box.editable_fields['note:0'] = ['/nodes/' + entity['id'] + '/namespace']
        elif entity['id'] in ('dut', 'peer'):
            box.editable_fields['name'] = ['/nodes/' + (self.target if entity['id'] == 'dut' else 'peer')]
        if self.snapshot['document']['schema_version'] == 1 and entity['id'] == 'windows':
            box.editable_fields['note:1'] = ['/host/windows_ip']
        elif self.snapshot['document']['schema_version'] == 1 and entity['id'] == 'wsl-client':
            box.editable_fields['note:1'] = ['/network/addresses/snat']
            box.editable_fields['note:2'] = ['/network/addresses/dut_up']
        elif self.snapshot['document']['schema_version'] == 1 and entity['id'] == 'dut':
            box.editable_fields['note:0'] = ['/nodes/' + self.target]
            if self.target == 'qnx':
                box.editable_fields['note:1'] = ['/execution/qnx', '/network/qnx']
        box.field_edited = lambda pointers: self.edit_environment(pointers=pointers)
        if box.editable_fields:
            box.setToolTip(box.toolTip() + '\n이름·설정값 더블클릭: 관련 설정 편집 (적용 후 저장)')
        self.panels[entity["id"]] = box
        self.items[entity["id"]] = box
        return box

    def add_item(self, entity, rect, compact=False, parent=None):
        rect = QRectF(*rect)
        item = TopologyItem(entity, rect, self.geometry_changed, compact, parent)
        item.grid_step = self.grid_combo.currentData()
        item.side_selected = self.choose_box_side
        item.entity_selected = self.select_entity
        pointer = entity['sources'][0]['pointer']
        qnx_guest = self.target == 'qnx' and entity['id'] in ('up', 'down')
        item.editable_fields['name'] = [pointer + '/name' if self.snapshot['document']['schema_version'] == 2
                                        else pointer + '/nic' if qnx_guest else pointer]
        if self.snapshot['document']['schema_version'] == 2 or entity['id'] != 'host':
            item.editable_fields['addresses'] = [source['pointer'] for field in entity['fields']
                                                if field['label'] == '설정된 IP/마스크' for source in field['sources']]
        if qnx_guest:
            item.editable_fields['role'] = [pointer + '/' + key for key in ('netdev', 'model', 'mac')]
        item.field_edited = lambda pointers: self.edit_environment(pointers=pointers)
        item.setToolTip(item.toolTip() + '\n이름·IP' + ('·QEMU 매핑' if qnx_guest else '') + ' 더블클릭: 관련 설정 편집 (적용 후 저장)')
        item.align_geometry = self.align_geometry
        if parent is None:
            self.scene.addItem(item)
        self.items[entity["id"]] = item

    def draw_link(self, link):
        pen = QPen(QColor("#6f87a3"), 2)
        pen.setCosmetic(True)
        if self.snapshot['document']['schema_version'] == 1 and link["a"] in ("windows", "wsl-client", "host"):
            pen.setStyle(Qt.PenStyle.DashLine)
        item = ConnectionItem((link["a"], link["b"]), self.pick_connection)
        item.setToolTip("\n".join(["클릭: 연결 상세·꺾임 조절", link.get("label", link["kind"]),
                                    *(f"{field['label']}: {field['value']}" for field in link.get("fields", []))]))
        item.setPen(pen)
        self.scene.addItem(item)
        item.setZValue(0)
        self.wires.append((link, item))

    def geometry_changed(self):
        if not self.wires:
            if self.snapshot and self.snapshot['document']['schema_version'] == 2 and not self.rendering_network:
                self.scene.setSceneRect(self.base_scene_rect.united(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)))
                self.mark_dirty()
            return
        self.scene.setSceneRect(self.base_scene_rect.united(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)))
        self.mark_dirty()
        # A group move notifies every child. Route once per event loop turn.
        self.route_timer.start(0)

    def routing_rectangles(self):
        rectangles = {id: box.mapRectToScene(box.rect()) for id, box in self.items.items()
                      if isinstance(box, TopologyItem) or box.connected}
        for id, panel in self.panels.items():
            for index, caption in enumerate(panel.caption_rects()):
                rectangles[("caption", id, index)] = panel.mapRectToScene(caption)
        return rectangles

    def update_routes(self):
        if not self.snapshot or not self.wires:
            return
        rectangles = self.routing_rectangles()
        port_points = [box.mapToScene(connection_point(box.rect(), side))
                       for box in self.items.values() if box.connected for side in SIDES]
        missing, automatic = [], []
        for link, item in self.wires:
            key = (link["a"], link["b"])
            route = None
            if key in self.manual_routes:
                route = adapt_manual_route(self.manual_routes[key], rectangles, *key)
                if route is None:
                    automatic.append(key)
            if route is None:
                route = route_connection(rectangles, *key, self.attachments.get(key, ("auto", "auto")))
            self.routes[key] = route
            path = QPainterPath()
            if route:
                path.moveTo(QPointF(*route["points"][0]))
                for point in route["points"][1:]:
                    path.lineTo(QPointF(*point))
            else:
                missing.append(f"{self.items[key[0]].entity['name']} ↔ {self.items[key[1]].entity['name']}")
            item.setPath(path)
            item.port_points = port_points
        messages = []
        if missing:
            messages.append(f"표시할 경로가 없는 선 {len(missing)}개: 박스 겹침이나 접점 면을 확인하세요.")
        if automatic:
            messages.append(f"수동 꺾임 {len(automatic)}개가 현재 배치와 맞지 않아 자동 경로로 표시합니다. 꺾임을 조절하거나 초기화하세요.")
        self.routing_status.setText("\n".join(messages))
        self.routing_status.setToolTip("\n".join(missing))
        self.routing_status.setVisible(bool(messages))
        self.update_connection_markers()
        self.scene.setSceneRect(self.base_scene_rect.united(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)))

    def show_connection_sides(self):
        key = self.link_combo.currentData()
        self.source_side.setEnabled(key is not None)
        self.target_side.setEnabled(key is not None)
        sides = self.attachments.get(key, ("auto", "auto"))
        with QSignalBlocker(self.source_side), QSignalBlocker(self.target_side):
            self.source_side.setCurrentIndex(self.source_side.findData(sides[0]))
            self.target_side.setCurrentIndex(self.target_side.findData(sides[1]))
        self.update_connection_markers()
        if key is not None:
            self.show_link_details(key)

    def change_connection_sides(self):
        self.mark_dirty()
        key = self.link_combo.currentData()
        if key is None:
            return
        self.manual_routes.pop(key, None)
        sides = (self.source_side.currentData(), self.target_side.currentData())
        if sides == ("auto", "auto"):
            self.attachments.pop(key, None)
        else:
            self.attachments[key] = sides
        self.update_routes()

    def update_connection_markers(self):
        key = self.link_combo.currentData()
        for link, item in self.wires:
            active = (link["a"], link["b"]) == key or self.selected in (link["a"], link["b"])
            pen = item.pen()
            pen.setColor(BLUE if active else QColor("#6f87a3"))
            pen.setWidthF(3 if active else 2)
            item.setPen(pen)
        for box in self.items.values():
            box.attachment_side = None
        if key is not None:
            route = self.routes.get(key)
            sides = route["sides"] if route else self.attachments.get(key, ("auto", "auto"))
            for id, side in zip(key, sides):
                self.items[id].attachment_side = side
        for box in self.items.values():
            box.update()
        self.update_bend_handles()

    def pick_connection(self, key):
        index = next((i for i in range(self.link_combo.count()) if self.link_combo.itemData(i) == key), -1)
        self.link_combo.setCurrentIndex(index)
        if index >= 0:
            self.show_link_details(key)

    def show_link_details(self, key):
        view = self.snapshot["views"][self.target]
        link = next(link for link in view["links"] if (link["a"], link["b"]) == key)
        a, b = (self.items[id].entity for id in key)
        states = ' / '.join(f"{entity['name']}: " + self.observed_state(entity)[0].replace('미조회', '조회하지 않음') for entity in (a, b))
        lines = [f"연결: {a['name']} ↔ {b['name']}", link["kind"], '현재 끝점 관측: ' + states, '연결·통신 성공은 별도 확인이 필요합니다', "",
                 f"시작 공간: {a['namespace']}", f"끝 공간: {b['namespace']}", ""]
        for field in link.get("fields", []):
            lines += [field["label"], field["value"], ""]
        self.details.setPlainText("\n".join(lines))
        sources = link["sources"] + [source for field in link.get("fields", []) for source in field["sources"]]
        self.update_json_sources(sources)

    def clear_bend_handles(self):
        for handle in self.bend_handles.values():
            self.scene.removeItem(handle)
        self.bend_handles.clear()
        self.bend_key = None

    def update_bend_handles(self):
        key = self.link_combo.currentData()
        self.reset_bend_action.setEnabled(key in self.manual_routes)
        if any(handle.drag_start is not None for handle in self.bend_handles.values()):
            return
        route = self.routes.get(key)
        runs = {}
        if route:
            points = route["points"]
            port_points = [box.mapToScene(connection_point(box.rect(), side))
                           for box in self.items.values() if box.connected for side in SIDES]
            for index in range(len(points) - 1):
                a, b = points[index:index + 2]
                center = QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) >= 24 and all((center - point).manhattanLength() >= 15 for point in port_points):
                    runs[index] = (a, b)
        if self.bend_key != key or self.bend_handles.keys() != runs.keys():
            self.clear_bend_handles()
            self.bend_key = key
            for index in runs:
                handle = BendHandle(key, index, self.move_bend, self.update_bend_handles)
                self.scene.addItem(handle)
                self.bend_handles[index] = handle
        for index, (a, b) in runs.items():
            handle = self.bend_handles[index]
            handle.horizontal = a[1] == b[1]
            handle.coordinate = a[1] if handle.horizontal else a[0]
            handle.grid_step = self.grid_combo.currentData()
            handle.route = route
            handle.setCursor(Qt.CursorShape.SizeVerCursor if handle.horizontal else Qt.CursorShape.SizeHorCursor)
            handle.setPos(QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))

    def move_bend(self, key, index, coordinate, route):
        if route is None:
            return False
        a, b = route["points"][index:index + 2]
        if coordinate == (a[1] if a[1] == b[1] else a[0]):
            return True
        moved = move_route_segment(route, index, coordinate, self.routing_rectangles(), *key)
        if moved is None:
            self.statusBar().showMessage("박스·설명 영역을 지나거나 접점 방향을 바꾸는 위치로는 옮길 수 없습니다.", 4000)
            return False
        self.mark_dirty()
        self.manual_routes[key] = moved
        self.update_routes()
        return True

    def reset_bend(self):
        self.mark_dirty()
        key = self.link_combo.currentData()
        self.manual_routes.pop(key, None)
        self.update_routes()

    def choose_box_side(self, id, side):
        self.select_entity(id)
        key = self.link_combo.currentData()
        if key is not None and id in key:
            combo = self.source_side if id == key[0] else self.target_side
            combo.setCurrentIndex(combo.findData(side))

    def change_grid_step(self):
        for box in (*self.panels.values(), *self.items.values()):
            box.grid_step = self.grid_combo.currentData()
        self.update_bend_handles()

    def align_geometry(self, box, position, rect, resizing):
        """Snap nearby connected centers first, then sibling edges/sizes.

        Grid snapping happens before this step. A small exact correction can
        override the grid so different card sizes can still share one line.
        """
        if not self.align_action.isChecked() or not self.snapshot:
            return position, rect
        members = {id: item for id, item in self.items.items() if item is box or item.parentItem() is box}
        fixed = {id: item.mapRectToScene(item.rect()) for id, item in self.items.items()
                 if id not in members and (isinstance(item, TopologyItem) or item.connected)}

        def projected(pos, size):
            origin = box.parentItem().mapToScene(pos) if box.parentItem() else pos
            delta = origin - box.scenePos()
            return {id: size.translated(origin) if item is box else item.mapRectToScene(item.rect()).translated(delta)
                    for id, item in members.items()}

        proposed = projected(position, rect)
        corrections = [[], []]
        if not resizing or box.connected:
            for link in self.snapshot["views"][self.target]["links"]:
                a, b = link["a"], link["b"]
                if (a in members) == (b in members):
                    continue
                moving, other = (a, b) if a in members else (b, a)
                source = proposed.get(a, fixed.get(a))
                target = proposed.get(b, fixed.get(b))
                sides = self.attachments.get((a, b), ("auto", "auto"))
                for axis in (0, 1):
                    if axis == 1:
                        required = ("right", "left") if source.right() <= target.left() else (("left", "right") if target.right() <= source.left() else None)
                    else:
                        required = ("bottom", "top") if source.bottom() <= target.top() else (("top", "bottom") if target.bottom() <= source.top() else None)
                    if required and all(value in ("auto", face) for value, face in zip(sides, required)):
                        mine, peer = proposed[moving].center(), fixed[other].center()
                        correction = peer.x() - mine.x() if axis == 0 else peer.y() - mine.y()
                        if abs(correction) <= 20:
                            corrections[axis].append((0, correction * (2 if resizing else 1)))

        origin = box.parentItem().mapToScene(position) if box.parentItem() else position
        bounds = rect.translated(origin)
        peers = self.panels.values() if isinstance(box, NamespaceBox) else self.items.values()
        for peer in peers:
            if peer is box or peer.parentItem() is not box.parentItem():
                continue
            target = peer.mapRectToScene(peer.rect())
            for axis in (0, 1):
                if resizing:
                    differences = [target.width() - bounds.width()] if axis == 0 else [target.height() - bounds.height()]
                    tolerance = min(10, self.grid_combo.currentData() / 2)
                else:
                    differences = ([target.left() - bounds.left(), target.right() - bounds.right(), target.center().x() - bounds.center().x()]
                                   if axis == 0 else [target.top() - bounds.top(), target.bottom() - bounds.bottom(), target.center().y() - bounds.center().y()])
                    tolerance = 12
                corrections[axis] += [(1, difference) for difference in differences if abs(difference) <= tolerance]

        def valid(pos, size):
            if size.width() < box.minimum[0] or size.height() < box.minimum[1]:
                return False
            if box.parentItem() and not box.parentItem().content_rect().contains(size.translated(pos)):
                return False
            if any(not size.contains(child.mapRectToParent(child.boundingRect())) for child in box.childItems()):
                return False
            return not any(candidate.intersects(peer) for candidate in projected(pos, size).values() for peer in fixed.values())

        position, rect = QPointF(position), QRectF(rect)
        for axis, candidates in enumerate(corrections):
            for _, correction in sorted(candidates, key=lambda value: (value[0], abs(value[1]))):
                candidate_pos, candidate_rect = QPointF(position), QRectF(rect)
                if resizing:
                    if axis == 0:
                        candidate_rect.setWidth(rect.width() + correction)
                    else:
                        candidate_rect.setHeight(rect.height() + correction)
                elif axis == 0:
                    candidate_pos.setX(position.x() + correction)
                else:
                    candidate_pos.setY(position.y() + correction)
                if valid(candidate_pos, candidate_rect):
                    position, rect = candidate_pos, candidate_rect
                    break
        return position, rect

    def remember_layout(self):
        if self.snapshot and self.items:
            boxes = {**{"panel:" + k: v for k, v in self.panels.items()},
                     **{k: v for k, v in self.items.items() if v.entity["kind"] == "port"}}
            geometry = {
                id: (box.pos().x(), box.pos().y(), box.rect().width(), box.rect().height())
                for id, box in boxes.items()
            }
            self.layouts[(self.snapshot["root"], self.target)] = {
                "boxes": geometry, "attachments": dict(self.attachments), "manual_routes": dict(self.manual_routes)}

    def reset_layout(self):
        self.mark_dirty()
        if self.snapshot:
            self.layouts.pop((self.snapshot["root"], self.target), None)
            self.render_view()

    def tree_selected(self, current, previous):
        if current:
            self.select_entity(current.data(0, Qt.ItemDataRole.UserRole))

    def scene_selected(self):
        selected = self.scene.selectedItems()
        if selected:
            self.select_entity(selected[0].data(0))

    def select_entity(self, id):
        if not self.snapshot or id not in self.items:
            return
        if self.snapshot['document']['schema_version'] == 2 and self.connect_action.isChecked() and id in self.snapshot['document']['ports']:
            if self.connect_source is None:
                self.connect_source = id
                self.statusBar().showMessage('첫 포트 선택됨 · 연결할 두 번째 포트를 선택하세요')
            elif self.connect_source != id:
                document = deepcopy(self.snapshot['document'])
                number = 1
                while 'l' + str(number) in document['links']:
                    number += 1
                document['links']['l' + str(number)] = {'kind': 'veth', 'a': self.connect_source, 'b': id}
                self.connect_source = None
                self.connect_action.setChecked(False)
                # Rebuild after the graphics mouse event releases its item.
                QTimer.singleShot(0, lambda: self.apply_network(document))
        self.selected = id
        with QSignalBlocker(self.scene), QSignalBlocker(self.tree):
            self.scene.clearSelection()
            self.items[id].setSelected(True)
            self.tree.setCurrentItem(self.tree_items[id])
        key = self.link_combo.currentData()
        if key is None or id not in key:
            linked = [index for index in range(self.link_combo.count()) if id in self.link_combo.itemData(index)]
            if linked:
                index = next((i for i in linked if self.link_combo.itemData(i)[0] == id), linked[0])
                self.link_combo.setCurrentIndex(index)
        self.update_connection_markers()
        entity = self.items[id].entity
        space_label = "호스트 QEMU namespace" if self.target == "qnx" and id == "dut" else "namespace / 실행 공간"
        lines = [entity["name"], entity["role"], "", *self.observed_state(entity)[2], "",
                 space_label, entity["namespace"], ""]
        evidence = {}

        def collect(sources):
            for source in sources:
                evidence[source['pointer']] = source

        collect(entity["sources"])
        for field in entity["fields"]:
            lines += [field["label"], field["value"]]
            collect(field["sources"])
            lines.append("")
        view = self.snapshot["views"][self.target]
        data = {e["id"]: e for e in view["entities"]}
        lines += ["연결 대상"]
        if self.tree_items[id].childCount():
            lines += ["소속 포트를 선택하면 직접 연결과 근거를 볼 수 있습니다."]
            for index in range(self.tree_items[id].childCount()):
                lines.append("  " + self.tree_items[id].child(index).text(0))
        for link in view["links"]:
            if id not in (link["a"], link["b"]):
                continue
            peer = data[link["b"] if id == link["a"] else link["a"]]
            lines += [f"{link['kind']} ↔ {peer['name']}", "  " + peer["namespace"]]
            collect(link["sources"])
            for field in link.get("fields", []):
                lines += [field["label"], field["value"]]
                collect(field["sources"])
        if self.snapshot['document']['schema_version'] == 1:
            lines += ['', '서비스 포트는 공통 설정값입니다. 실제 listen 상태는 조회하지 않았습니다.']
        lines += ['', '환경 파일의 해당 위치는 JSON 탭에서 확인하세요.']
        self.details.setPlainText("\n".join(lines))
        self.update_json_sources(evidence.values())

    def update_json_sources(self, sources):
        if not self.snapshot:
            return
        text = json.dumps(self.snapshot['document'], ensure_ascii=False, indent=2)
        if self.json_view.toPlainText() != text:
            self.json_view.setPlainText(text)
        self.json_path.setText(self.snapshot['root'] + '\n현재 편집본 · 파일 기록은 저장 시 반영')
        with QSignalBlocker(self.json_locations):
            self.json_locations.clear()
            for pointer in dict.fromkeys(source['pointer'] for source in sources):
                self.json_locations.addItem(pointer, pointer)
        self.focus_json_location()

    def focus_json_location(self):
        pointer = self.json_locations.currentData()
        if not pointer or not hasattr(self, 'json_view'):
            return
        text = self.json_view.toPlainText()
        offset = 0
        # Each step searches an immediate object's unique key at its JSON
        # indentation, so repeated keys such as ip/prefix select the right role.
        for depth, key in enumerate(pointer.strip('/').split('/'), 1):
            key = key.replace('~1', '/').replace('~0', '~')
            pattern = '\n' + '  ' * depth + json.dumps(key, ensure_ascii=False) + ': '
            found = text.find(pattern, offset)
            if found < 0:
                return
            offset = found + len(pattern)
        cursor = self.json_view.textCursor()
        # QTextCursor counts UTF-16 code units, not Python Unicode code points.
        cursor.setPosition(len(text[:offset].encode('utf-16-le')) // 2)
        cursor.select(QTextCursor.SelectionType.LineUnderCursor)
        self.json_view.setTextCursor(cursor)
        self.json_view.centerCursor()

    def show_json(self):
        if self.snapshot:
            self.detail_tabs.setCurrentIndex(1)
            self.focus_json_location()

    def new_network(self):
        if not self.confirm_discard():
            return
        parent = Path(self.root_input.text()).resolve().parent
        if parent == ROOT / 'bjvnet/templates':
            parent = Path.cwd()
        path = parent / 'network.json'
        number = 2
        while path.exists():
            path = path.with_name('network-' + str(number) + '.json')
            number += 1
        document = load_environment(ROOT / 'bjvnet/templates/network.json')
        self.target, self.selected = 'linux', ''
        self.connect_action.setChecked(False)
        self.root_input.setText(str(path))
        self.snapshot = build_snapshot(document, path)
        for action in (self.json_action, self.edit_action, self.save_action, self.save_as_action):
            action.setEnabled(True)
        self.render_view()
        self.mark_dirty()

    def render_network(self):
        self.rendering_network = True
        try:
            self.target = 'linux'
            self.linux_button.setChecked(True)
            self.qnx_button.setChecked(False)
            self.linux_button.setVisible(False)
            self.qnx_button.setVisible(False)
            self.help_note.setText('노드 추가 → 포트 추가 → 포트 연결 → 저장 → 실행 스크립트 생성 · 터미널에서 실행하세요.\n'
                                   '이름·주소 더블클릭: 편집 · 박스 드래그/모서리: 이동·크기 · 동그라미: 접점 · 선의 네모 손잡이: 꺾임\n'
                                   '구성도는 파일 정의입니다. 실제 자원과 주소는 상태 확인 후 실행 로그에서 확인하세요.')
            document = self.snapshot['document']
            view = self.snapshot['views']['linux']
            data = {entity['id']: entity for entity in view['entities']}
            self.project_label.setText('  ' + document['name'] + ' · 자유 네트워크 v2')
            self.service_label.setText(f"{len(document['nodes'])} 노드 · {len(document['links'])} veth")
            with QSignalBlocker(self.scene), QSignalBlocker(self.tree):
                self.clear_view()
                self.base_scene_rect = QRectF(0, 0, max(900, min(len(document['nodes']), 3) * 380), 540)
                self.scene.setSceneRect(self.base_scene_rect)
                y = 35
                heights = []
                for index, (id, node) in enumerate(document['nodes'].items()):
                    ports = [(port_id, port) for port_id, port in document['ports'].items() if port['node'] == id]
                    if index and index % 3 == 0:
                        y += max(heights) + 60
                        heights = []
                    height = max(215, 95 + len(ports) * 125)
                    heights.append(height)
                    panel = self.panel(data[id], 25 + index % 3 * 380, y, 320, height, '#accdc2',
                                       (node['namespace'] or '기본 namespace · 기존 호스트 공간',))
                    tree_node = QTreeWidgetItem(self.tree, [node['name']])
                    tree_node.setData(0, Qt.ItemDataRole.UserRole, id)
                    self.tree_items[id] = tree_node
                    for offset, (port_id, port) in enumerate(ports):
                        self.add_item(data[port_id], (15, 80 + offset * 125, 290, 105), parent=panel)
                        child = QTreeWidgetItem(tree_node, [port['name']])
                        child.setData(0, Qt.ItemDataRole.UserRole, port_id)
                        self.tree_items[port_id] = child
                    tree_node.setExpanded(True)
                self.connect_view(view)
                for panel in self.panels.values():
                    width, height = panel.rect().width(), panel.rect().height()
                    for child in panel.childItems():
                        width = max(width, child.pos().x() + child.rect().width() + 15)
                        height = max(height, child.pos().y() + child.rect().height() + 15)
                    panel.setRect(0, 0, width, height)
                if self.selected not in self.items:
                    self.selected = next(iter(self.items), '')
                if self.selected:
                    self.select_entity(self.selected)
                else:
                    self.details.setPlainText('노드 추가 → 포트 추가 → 포트 연결로 네트워크를 그리세요.\n저장한 연결대로 Linux 네트워크를 실행합니다.')
                    self.update_json_sources([{'pointer': '/nodes'}])
                self.scene.setSceneRect(self.base_scene_rect.united(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)))
                self.refresh_observed_items()
                self.canvas.fit()
        finally:
            self.rendering_network = False

    def apply_network(self, document):
        self.remember_layout()
        boxes = {'panel:' + id for id in document['nodes']} | set(document['ports'])
        links = {(link['a'], link['b']) for link in document['links'].values()}
        for (root, target), layout in self.layouts.items():
            if root == self.snapshot['root']:
                layout['boxes'] = {key: value for key, value in layout['boxes'].items() if key in boxes}
                for category in ('attachments', 'manual_routes'):
                    layout[category] = {key: value for key, value in layout[category].items() if key in links}
        document['layout'] = {}
        try:
            snapshot = build_snapshot(document, self.snapshot['root'])
        except ValueError as exc:
            QMessageBox.warning(self, '네트워크 편집', str(exc))
            return
        self.snapshot = snapshot
        self.connect_action.setChecked(False)
        self.connect_source = None
        self.render_view()
        self.mark_dirty()

    def add_network_item(self, category):
        if not self.snapshot or self.snapshot['document']['schema_version'] != 2:
            return
        document = self.snapshot['document']
        if category == 'ports' and not document['nodes']:
            self.statusBar().showMessage('먼저 노드를 추가하세요')
            return
        selected_node = document['ports'].get(self.selected, {}).get('node', self.selected)
        dialog = NetworkItemEditor(document, category, selected_node, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.selected = dialog.item_id
            self.apply_network(dialog.document)

    def begin_connection(self):
        self.connect_source = None
        if self.connect_action.isChecked():
            self.statusBar().showMessage('연결할 두 포트를 차례로 클릭하세요')

    def delete_network_link(self):
        if not self.snapshot or self.snapshot['document']['schema_version'] != 2:
            return
        key = self.link_combo.currentData()
        document = deepcopy(self.snapshot['document'])
        document['links'] = {id: link for id, link in document['links'].items() if (link['a'], link['b']) != key}
        self.apply_network(document)

    def delete_network_item(self):
        if not self.snapshot or self.snapshot['document']['schema_version'] != 2:
            return
        document = deepcopy(self.snapshot['document'])
        ports = {self.selected} if self.selected in document['ports'] else {
            id for id, port in document['ports'].items() if port['node'] == self.selected}
        document['nodes'].pop(self.selected, None)
        document['ports'] = {id: port for id, port in document['ports'].items() if id not in ports}
        document['links'] = {id: link for id, link in document['links'].items() if link['a'] not in ports and link['b'] not in ports}
        self.apply_network(document)

    def show_network_plan(self):
        from bjvnet.graph import plan_network
        try:
            plan = plan_network(self.snapshot['document'])
        except ValueError as exc:
            QMessageBox.warning(self, '실행 계획', str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('네트워크 실행 계획')
        dialog.resize(850, 650)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit(json.dumps(plan, ensure_ascii=False, indent=2))
        text.setReadOnly(True)
        layout.addWidget(text)
        dialog.exec()


def _match_windows_scale(app):
    """Compensate for WSLg's scale using the Windows primary monitor setting."""
    if (not os.environ.get('WSL_DISTRO_NAME') or app.platformName() != 'wayland'
            or any(key in os.environ for key in (
                'QT_SCALE_FACTOR', 'QT_SCREEN_SCALE_FACTORS', 'QT_FONT_DPI',
                'QT_ENABLE_HIGHDPI_SCALING'))):
        return
    powershell = shutil.which('powershell.exe')
    if not powershell:
        return
    script = r'''
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type @'
using System;
using System.Runtime.InteropServices;
[StructLayout(LayoutKind.Sequential)] public struct ScalePoint { public int x, y; }
public static class DisplayScale {
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromPoint(ScalePoint point, uint flags);
    [DllImport("shcore.dll")] public static extern int GetScaleFactorForMonitor(IntPtr monitor, out int scale);
}
'@
$monitor = [DisplayScale]::MonitorFromPoint((New-Object ScalePoint), 1)
[int]$scale = 0
if ([DisplayScale]::GetScaleFactorForMonitor($monitor, [ref]$scale) -ne 0) { exit 1 }
[Console]::Write($scale)
'''
    try:
        result = subprocess.run(
            [powershell, '-NoProfile', '-NonInteractive', '-EncodedCommand',
             base64.b64encode(script.encode('utf-16le')).decode('ascii')],
            capture_output=True, timeout=5, check=True)
        windows_scale = int(result.stdout.strip()) / 100
    except (OSError, subprocess.SubprocessError, ValueError):
        return
    screen = app.primaryScreen()
    if screen is None or not 1 <= windows_scale <= 5:
        return
    # QT_SCALE_FACTOR multiplies the native ratio, so account for WSLg scaling
    # that is already present. Restart before creating any application windows;
    # Qt reads this setting during startup. The explicit variable prevents a loop.
    correction = windows_scale / screen.devicePixelRatio()
    if abs(correction - 1) > .01:
        os.environ['QT_SCALE_FACTOR'] = f'{correction:.6g}'
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", type=Path, default=DEFAULT_ENVIRONMENT, help="환경 정의 JSON 파일")
    args = parser.parse_args()
    if os.environ.get("WSL_DISTRO_NAME") and os.environ.get("WAYLAND_DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland")
    app = QApplication(sys.argv[:1])
    _match_windows_scale(app)
    app.setApplicationName("bjVNet")
    # WSLg may have no Korean fonts even when Windows has them installed.
    if os.environ.get("WSL_DISTRO_NAME"):
        font_path = Path("/mnt/c/Windows/Fonts/malgun.ttf")
        if font_path.is_file():
            QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Malgun Gothic" if "Malgun Gothic" in QFontDatabase.families() else app.font().family(), 10))
    window = MainWindow(args.environment)
    available = app.primaryScreen().availableGeometry()
    window.resize(min(1760, int(available.width() * .9)), min(1060, int(available.height() * .9)))
    window.show()
    window.canvas.fit()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
