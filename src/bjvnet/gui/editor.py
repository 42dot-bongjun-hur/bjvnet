"""Qt editor for the actual shared environment document, not the view model."""
from copy import deepcopy
import json

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemDelegate, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QRadioButton, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from bjvnet.config import validate_environment


def _commit_edits(tree):
    delegate = tree.itemDelegate()
    for editor in tree.findChildren(QLineEdit):
        if editor.isVisible():
            delegate.commitData.emit(editor)
            delegate.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)


class NetworkItemEditor(QDialog):
    """Create one node or port and validate it in the current graph."""
    def __init__(self, document, category, selected_node=None, parent=None):
        super().__init__(parent)
        self.document = deepcopy(document)
        self.category = category
        prefix = 'n' if category == 'nodes' else 'p'
        count = 1
        while prefix + str(count) in set(document['nodes']) | set(document['ports']):
            count += 1
        self.item_id = prefix + str(count)
        self.setWindowTitle('노드 추가' if category == 'nodes' else '포트 추가')
        self.resize(490, 240)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_input = QLineEdit('Node ' + str(count) if category == 'nodes' else 'net' + str(count - 1))
        form.addRow('표시 이름' if category == 'nodes' else '인터페이스 이름', self.name_input)
        if category == 'nodes':
            self.kind_input = QComboBox()
            self.kind_input.addItem('새 Linux namespace', 'namespace')
            self.kind_input.addItem('기존 호스트 공간', 'host')
            self.namespace_input = QLineEdit('bjvnet-' + self.item_id)
            self.kind_input.currentIndexChanged.connect(lambda: self.namespace_input.setEnabled(self.kind_input.currentData() == 'namespace'))
            form.addRow('실행 공간', self.kind_input)
            form.addRow('namespace 이름', self.namespace_input)
        else:
            self.node_input = QComboBox()
            for id, node in document['nodes'].items():
                self.node_input.addItem(node['name'] + ' · ' + id, id)
            self.node_input.setCurrentIndex(max(0, self.node_input.findData(selected_node)))
            self.addresses_input = QLineEdit()
            self.addresses_input.setPlaceholderText('예: 198.18.0.1/30 · 여러 주소는 쉼표로 구분')
            form.addRow('소속 노드', self.node_input)
            form.addRow('IPv4/prefix', self.addresses_input)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setStyleSheet('color:#a02e24')
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self):
        document = deepcopy(self.document)
        if self.category == 'nodes':
            value = {'name': self.name_input.text().strip(), 'kind': self.kind_input.currentData(),
                     'namespace': self.namespace_input.text().strip() if self.kind_input.currentData() == 'namespace' else ''}
        else:
            value = {'node': self.node_input.currentData(), 'name': self.name_input.text().strip(),
                     'addresses': self.addresses_input.text().replace(',', ' ').split()}
        document[self.category][self.item_id] = value
        try:
            validate_environment(document)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.document = document
        self.accept()


class _ValueEditor(QStyledItemDelegate):
    def __init__(self, parent=None, columns=(1,)):
        super().__init__(parent)
        self.columns = columns

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        # A table row must fit the editor, including its border and padding.
        size.setHeight(max(size.height(), option.fontMetrics.height() + 12))
        return size

    def createEditor(self, parent, option, index):
        if index.column() in self.columns:
            editor = QLineEdit(parent)
            # The main window's standalone inputs use 6px padding. Inheriting
            # that inside a table cell clips almost the entire line of text.
            editor.setStyleSheet('QLineEdit { padding:1px 4px; border-radius:2px; '
                                'color:#263d55; background:white; '
                                'selection-color:white; selection-background-color:#2868b5; }')
            return editor
        return None


class EnvironmentEditor(QDialog):
    def __init__(self, document, parent=None, pointers=None):
        super().__init__(parent)
        self.document = deepcopy(document)
        self.setWindowTitle('환경 편집 · environment.json')
        self.resize(850, 720)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('값을 더블클릭해 편집합니다. 적용은 화면에 반영하며, 파일 기록은 저장 버튼으로 수행합니다.'))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['설정 필드', '값'])
        self.tree.setColumnWidth(0, 350)
        self.tree.setItemDelegate(_ValueEditor(self.tree))
        self.fields = {}
        paths = [tuple(pointer.strip('/').split('/')) for pointer in pointers] if pointers else None
        self.endpoint_target = self.endpoint_version = None
        if paths is None:
            form = QFormLayout()
            output = document.get('endpoint_output', {'target': 'all', 'version': 1})

            def add_choices(label, choices, selected):
                row = QHBoxLayout()
                group = QButtonGroup(self)
                for text, value in choices:
                    button = QRadioButton(text)
                    button.setProperty('value', value)
                    group.addButton(button)
                    button.setChecked(value == selected)
                    row.addWidget(button)
                row.addStretch()
                form.addRow(label, row)
                return group

            if document['schema_version'] == 1:
                self.endpoint_target = add_choices(
                    '구성 보기·접속 정보 대상',
                    (('Linux 및 QNX', 'all'), ('Linux만', 'linux'), ('QNX만', 'qnx')), output['target'])
            self.endpoint_version = add_choices(
                '접속 정보 형식',
                (('v1 · 기존 프로그램 호환', 1), ('v2 · 실행 위치 명시', 2), ('v3 · 포트 ID와 QNX 연결', 3)),
                output['version'])
            layout.addLayout(form)
        advanced_paths = {('execution',), ('network', 'nat_prefix'), ('network', 'broadcast_ip'),
                          ('network', 'addresses', 'probe')}
        advanced_items = []
        def add(parent, values, path=()):
            for key, value in values.items():
                pointer = path + (key,)
                if not paths and pointer in (('layout',), ('schema_version',), ('udp_relays',), ('endpoint_output',)):
                    continue
                if paths and not any(pointer[:len(p)] == p or p[:len(pointer)] == pointer for p in paths):
                    continue
                item = QTreeWidgetItem(parent, [key, '' if isinstance(value, dict) else json.dumps(value, ensure_ascii=False) if isinstance(value, list) else str(value)])
                item.setToolTip(0, '/' + '/'.join(pointer))
                if not paths and pointer in advanced_paths:
                    advanced_items.append(item)
                    item.setHidden(True)
                if isinstance(value, dict):
                    add(item, value, pointer)
                    item.setExpanded(True)
                elif pointer != ('schema_version',):
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                    self.fields[pointer] = (item, type(value))
        add(self.tree, document)
        if advanced_items:
            advanced = QCheckBox('고급 생성 설정 표시')
            def show_advanced(checked):
                for item in advanced_items:
                    item.setHidden(not checked)
            advanced.toggled.connect(show_advanced)
            layout.addWidget(advanced)
        layout.addWidget(self.tree)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color:#a02e24')
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).setText('적용')
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if paths:
            self.setWindowTitle('구성도 필드 편집 · ' + ', '.join(pointers))
            rows = len(self.tree.findItems('*', Qt.MatchFlag.MatchWildcard | Qt.MatchFlag.MatchRecursive))
            self.resize(650, min(650, 170 + 35 * rows))
            if self.fields:
                item = next(iter(self.fields.values()))[0]
                self.tree.setCurrentItem(item, 1)
                QTimer.singleShot(0, lambda: self.tree.editItem(item, 1) if self.isVisible() else None)

    def apply(self):
        # Commit any active cell editor before reading the field values.
        _commit_edits(self.tree)
        document = deepcopy(self.document)
        if self.endpoint_version is not None:
            target = document.get('endpoint_output', {}).get('target', 'all')
            if self.endpoint_target is not None:
                target = self.endpoint_target.checkedButton().property('value')
            output = {'target': target, 'version': self.endpoint_version.checkedButton().property('value')}
            if output == {'target': 'all', 'version': 1}:
                document.pop('endpoint_output', None)
            else:
                document['endpoint_output'] = output
        try:
            for pointer, (item, kind) in self.fields.items():
                value = item.text(1)
                if kind is int:
                    try:
                        value = int(value)
                    except ValueError as exc:
                        raise ValueError('/' + '/'.join(pointer) + ': 정수가 필요합니다') from exc
                elif kind is list:
                    try:
                        value = json.loads(value)
                    except ValueError as exc:
                        raise ValueError('/' + '/'.join(pointer) + ': JSON 목록이 필요합니다') from exc
                node = document
                for key in pointer[:-1]:
                    node = node[key]
                node[pointer[-1]] = value
            validate_environment(document)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.document = document
        self.accept()


class UdpRelayEditor(QDialog):
    """Edit optional network-owned broadcast copies in the environment document."""
    def __init__(self, document, target, parent=None):
        super().__init__(parent)
        self.document, self.target = deepcopy(document), target
        self.setWindowTitle('UDP 방송 중계 · environment.json')
        self.resize(900, 400)
        layout = QVBoxLayout(self)
        hint = QLabel('값을 더블클릭해 수신 namespace·인터페이스와 복제할 IPv4 목적지를 지정합니다. 빈 namespace는 호스트입니다.\n'
                      '복제 패킷은 원래 송신 IP·송수신 포트·내용을 사용합니다. 모든 UDP 포트를 전달하며 기존 라우팅/NAT 정책을 따릅니다.\n'
                      'start/stop이 중계 프로세스도 관리합니다. 적용 후 프로젝트를 저장하고 망을 다시 시작하세요.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['대상 (linux/qnx)', 'namespace', '수신 인터페이스', 'IPv4 목적지 (쉼표 구분)'])
        self.tree.setItemDelegate(_ValueEditor(self.tree, columns=range(4)))
        self.tree.setColumnWidth(0, 125)
        self.tree.setColumnWidth(1, 170)
        self.tree.setColumnWidth(2, 170)
        for relay in document.get('udp_relays', []):
            self.add_row(relay)
        layout.addWidget(self.tree)
        controls = QHBoxLayout()
        add = QPushButton('중계 추가')
        add.clicked.connect(lambda: self.add_row())
        remove = QPushButton('선택 중계 삭제')
        remove.clicked.connect(lambda: self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(self.tree.currentItem()))
                               if self.tree.currentItem() else None)
        controls.addWidget(add)
        controls.addWidget(remove)
        controls.addStretch()
        layout.addLayout(controls)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet('color:#a02e24')
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).setText('적용')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('취소')
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def add_row(self, relay=None):
        if relay is None:
            relay = {'target': self.target, 'namespace': '', 'interface': '', 'destinations': []}
            if self.document['schema_version'] == 1:
                network = self.document['network']
                relay['interface'] = network['linux']['router'] if self.target == 'linux' else network['qnx']['up']['tap']
                relay['destinations'] = [network['addresses']['snat']['ip'], self.document['host']['windows_ip']]
        item = QTreeWidgetItem(self.tree, [relay['target'], relay['namespace'], relay['interface'], ', '.join(relay['destinations'])])
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.tree.setCurrentItem(item)

    def apply(self):
        _commit_edits(self.tree)
        document = deepcopy(self.document)
        relays = []
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            relays.append({'target': item.text(0).strip(), 'namespace': item.text(1).strip(),
                           'interface': item.text(2).strip(), 'destinations': item.text(3).replace(',', ' ').split()})
        if relays:
            document['udp_relays'] = relays
        else:
            document.pop('udp_relays', None)
        try:
            validate_environment(document)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.document = document
        self.accept()
