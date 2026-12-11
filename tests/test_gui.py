"""Native Qt interactions against temporary copies of the network example files."""
from hashlib import sha256
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import json
from copy import deepcopy
from datetime import datetime, timezone
import os
import sys
import time

from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QApplication, QDialog, QPlainTextEdit, QLineEdit, QMessageBox,
                               QStyle, QStyleOptionFrame, QDialogButtonBox)

from bjvnet.gui.app import MainWindow
from bjvnet.gui.diagram import NamespaceBox, connection_point, route_is_clear
from bjvnet.config import TEMPLATE, load_environment, save_environment, shell_values
from bjvnet.gui.editor import EnvironmentEditor

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "examples/linux-qnx-routed/environment.json"
ENV = "environment.json"
SERVER = "/nodes/linux"
VM = "/execution/qnx"
GUEST = "/execution/qnx"
QNX_VM = "/network/qnx"


class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        # Use the installed Windows font for readable WSL screenshot artifacts.
        font = Path("/mnt/c/Windows/Fonts/malgun.ttf")
        if font.is_file():
            QFontDatabase.addApplicationFont(str(font))
            cls.app.setFont(QFont("Malgun Gothic", 10))
        cls.original_hashes = sha256(REFERENCE.read_bytes()).hexdigest()

    @classmethod
    def tearDownClass(cls):
        after = sha256(REFERENCE.read_bytes()).hexdigest()
        if after != cls.original_hashes:
            raise AssertionError("Reference files changed")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        document = load_environment(REFERENCE)
        document['layout'] = {}
        save_environment(document, self.root / ENV)
        confirmations = patch('bjvnet.gui.app.QMessageBox.question', return_value=QMessageBox.StandardButton.Discard)
        confirmations.start()
        self.addCleanup(confirmations.stop)
        warnings = patch('bjvnet.gui.app.QMessageBox.warning', side_effect=lambda *args: self.fail(str(args[1:])))
        warnings.start()
        self.addCleanup(warnings.stop)
        self.window = MainWindow(self.root / ENV)
        self.window.direct_controls.setChecked(True)
        self.addCleanup(self.window.close)
        self.window.show()
        self.app.processEvents()
        self.window.canvas.fit()

    def click_port(self, id):
        item = self.window.items[id]
        point = self.window.canvas.mapFromScene(item.mapToScene(item.rect().center()))
        QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        self.assertEqual(self.window.selected, id)

    def test_qnx_status_observes_host_resources_without_marking_the_guest_ready(self):
        self.window.change_view('qnx')
        self.window.receive_observation({
            'path': str(self.root / ENV), 'target': 'qnx', 'document': deepcopy(self.window.snapshot['document']), 'error': None,
            'observation': {'observed_at': datetime.now(timezone.utc).isoformat(), 'target': 'qnx',
                            'netns': os.readlink('/proc/self/ns/net'), 'mntns': os.readlink('/proc/self/ns/mnt'), 'resources': {
                                '/nodes/qnx': {'state': 'present', 'kind': 'qemu_namespace'},
                                '/network/qnx/up/tap': {'state': 'present', 'kind': 'interface', 'up': True, 'carrier': False},
                                '/network/qnx/up': {'state': 'unobserved', 'kind': 'guest'}}}})
        self.assertEqual(self.window.panels['dut'].observed_label, '호스트 존재')
        self.assertEqual(self.window.items['router'].observed_label, 'UP')
        self.assertEqual(self.window.items['up'].observed_label, '게스트 미조회')
        self.window.select_entity('dut')
        self.assertIn('QNX 게스트 부팅·NIC는 미조회', self.window.details.toPlainText())

    def json_pointers(self):
        return '\n'.join(self.window.json_locations.itemData(i) for i in range(self.window.json_locations.count()))

    def use_process_fixture(self):
        calls = []
        def launch(process, action, context, extra=()):
            calls.append((action, dict(context), list(extra)))
            process.setProgram(sys.executable)
            process.setArguments([str(Path(__file__).parent / 'fixtures/runtime_cli.py'), action,
                                  '--environment', context['path'], '--target', context['target'],
                                  '--state-dir', context['state'], *extra])
            process.start()
        launch_patch = patch.object(self.window.runner, '_launch', side_effect=launch)
        launch_patch.start()
        self.addCleanup(launch_patch.stop)
        preflight = patch('bjvnet.gui.app.validate_execution')
        preflight.start()
        self.addCleanup(preflight.stop)
        def cleanup():
            if self.window.runner.active:
                self.window.runner.process.terminate()
                self.window.runner.process.waitForFinished(3000)
            if self.window.runner.command_active:
                self.window.runner.command.waitForFinished(3000)
        self.addCleanup(cleanup)
        return calls

    def wait_until(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate(), self.window.runtime_output.toPlainText())

    def test_run_saves_definition_and_stop_remains_bound_to_original_context(self):
        calls = self.use_process_fixture()
        self.window.snapshot['document']['network']['addresses']['dut_up']['ip'] = '192.0.2.60'
        self.window.mark_dirty()
        self.assertEqual(self.window.run_button.text(), '저장 후 실행')
        QTest.mouseClick(self.window.run_button, Qt.MouseButton.LeftButton)
        self.wait_until(lambda: self.window.runner.acknowledged)
        self.assertEqual(load_environment(self.root / ENV)['network']['addresses']['dut_up']['ip'], '192.0.2.60')
        self.assertIn('통신 준비 미확인', self.window.runtime_label.text())
        self.assertFalse(self.window.run_button.isEnabled())
        self.assertTrue(self.window.stop_button.isEnabled())
        self.window.change_view('qnx')
        other = self.root / 'other.json'
        save_environment(load_environment(REFERENCE), other)
        self.window.root_input.setText(str(other))
        self.window.reload()
        QTest.mouseClick(self.window.status_button, Qt.MouseButton.LeftButton)
        self.wait_until(lambda: not self.window.runner.command_active)
        self.assertIn('과거 기록: READY', self.window.runtime_output.toPlainText())
        self.assertIn('준비 미확인', self.window.runtime_label.text())
        QTest.mouseClick(self.window.stop_button, Qt.MouseButton.LeftButton)
        self.wait_until(lambda: not self.window.runner.active and not self.window.runner.command_active)
        self.assertEqual([action for action, _, _ in calls], ['start', 'status', 'stop'])
        self.assertEqual(calls[0][1], calls[-1][1])
        self.assertEqual(calls[-1][1]['target'], 'linux')
        self.assertIn('--expected-sha256', calls[0][2])
        self.assertEqual(self.window.runner.phase, 'finished')
        self.assertIn('STOPPED exit=0', self.window.runtime_output.toPlainText())
        self.assertTrue(self.window.run_button.isEnabled())

    def test_close_waits_for_normal_stop_and_failed_stop_allows_retry(self):
        self.use_process_fixture()
        self.window.start_environment()
        self.wait_until(lambda: self.window.runner.acknowledged)
        deny = Path(self.window.runner.context['state']) / 'deny-stop'
        deny.touch()
        self.window.close()
        self.wait_until(lambda: not self.window.runner.command_active)
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.runner.active)
        self.assertFalse(self.window.close_pending)
        self.assertTrue(self.window.stop_button.isEnabled())
        deny.unlink()
        self.window.close()
        self.wait_until(lambda: not self.window.isVisible())
        self.assertFalse(self.window.runner.active)
        self.assertIn('STOPPED exit=0', self.window.runtime_output.toPlainText())

    def test_startup_close_is_deferred_until_owned_supervisor_is_available(self):
        calls = self.use_process_fixture()
        self.window.start_environment()
        self.window.close()
        self.wait_until(lambda: not self.window.isVisible())
        self.assertEqual([action for action, _, _ in calls], ['start', 'stop'])
        self.assertFalse(self.window.runner.active)

    def test_abnormal_exit_keeps_cleanup_available_before_another_start(self):
        self.use_process_fixture()
        self.window.start_environment()
        self.wait_until(lambda: self.window.runner.acknowledged)
        self.window.runner.process.kill()
        self.wait_until(lambda: not self.window.runner.active)
        self.assertTrue(self.window.runner.cleanup_needed)
        self.assertFalse(self.window.run_button.isEnabled())
        self.assertTrue(self.window.stop_button.isEnabled())
        QTest.mouseClick(self.window.stop_button, Qt.MouseButton.LeftButton)
        self.wait_until(lambda: not self.window.runner.command_active)
        self.assertFalse(self.window.runner.cleanup_needed)
        self.assertTrue(self.window.run_button.isEnabled())

    def test_close_during_status_waits_and_then_stops_original_run(self):
        calls = self.use_process_fixture()
        self.window.start_environment()
        self.wait_until(lambda: self.window.runner.acknowledged)
        self.window.check_runtime_status()
        self.window.close()
        self.wait_until(lambda: not self.window.isVisible())
        self.assertEqual([action for action, _, _ in calls], ['start', 'status', 'stop'])

    def test_network_execution_needs_no_application_files_and_rejects_external_changes(self):
        with patch.object(self.window.runner, 'start') as start:
            QTest.mouseClick(self.window.run_button, Qt.MouseButton.LeftButton)
            start.assert_called_once()
            start.reset_mock()
            document = load_environment(self.root / ENV)
            document['name'] = 'external-change'
            save_environment(document, self.root / ENV)
            QTest.mouseClick(self.window.run_button, Qt.MouseButton.LeftButton)
            start.assert_not_called()
            self.assertIn('외부에서 변경', self.window.runtime_output.toPlainText())

    def make_dogleg(self):
        # Rail editing needs an existing bend, independent of the default layout.
        self.window.panels['windows'].setPos(-100, 42.5)
        self.app.processEvents()
        self.window.pick_connection(('windows', 'host'))
        self.window.canvas.fit()

    def edit_diagram_field(self, id, region, values):
        failures = []
        opened = []
        def edit():
            opened.append(True)
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, EnvironmentEditor)
                self.assertEqual(set(dialog.fields), set(values))
                # Let the focused editor open before entering text.
                self.app.processEvents()
                for pointer, value in values.items():
                    item = dialog.fields[pointer][0]
                    if dialog.tree.currentItem() is not item or not any(e.isVisible() for e in dialog.tree.findChildren(QLineEdit)):
                        dialog.tree.setCurrentItem(item, 1)
                        dialog.tree.editItem(item, 1)
                    self.app.processEvents()
                    widget = next(e for e in dialog.tree.findChildren(QLineEdit) if e.isVisible())
                    widget.setFocus()
                    QTest.keyClick(widget, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                    QTest.keyClicks(widget, value)
                    QTest.keyClick(widget, Qt.Key.Key_Return)
                    self.app.processEvents()
                    self.assertEqual(item.text(1), value)
                dialog.apply()
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted, dialog.error.text())
            except Exception as exc:
                failures.append(exc)
                if dialog:
                    dialog.reject()
        item = self.window.items[id]
        point = self.window.canvas.mapFromScene(item.mapToScene(item.field_rects()[region].center()))
        QTimer.singleShot(30, edit)
        QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseDClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseRelease(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(40)
        self.assertTrue(opened)
        if failures:
            raise failures[0]

    def test_default_layout_separates_layers_and_aligns_connected_ports(self):
        for target in ('linux', 'qnx'):
            self.window.change_view(target)
            panels = [self.window.panels[id].sceneBoundingRect() for id in ('windows', 'wsl', 'dut', 'peer')]
            for left, right in zip(panels, panels[1:]):
                self.assertLess(left.right(), right.left())
            self.assertLess(panels[1].top(), panels[2].top())
            self.assertLess(panels[2].top(), panels[3].top())
            for key, route in self.window.routes.items():
                self.assertIsNotNone(route, (target, key))
                if key != ('wsl-client', 'router'):
                    self.assertEqual(len(route['points']), 2, (target, key, route))
                self.assertTrue(route_is_clear(route, self.window.routing_rectangles(), *key))

    def test_local_tester_is_a_selectable_peer_client_with_a_separate_app_path(self):
        for target in ('linux', 'qnx'):
            self.window.change_view(target)
            self.assertIsNone(self.window.tree_items['windows'].parent())
            self.assertIsNone(self.window.tree_items['wsl-client'].parent())
            self.click_port('wsl-client')
            client = self.window.items['wsl-client']
            self.assertEqual(client.entity['kind'], 'client')
            self.assertEqual(client.entity['namespace'], '기본 namespace')
            self.assertEqual(self.window.link_combo.currentData(), ('wsl-client', 'router'))
            self.assertIn('198.18.0.1', self.window.details.toPlainText())
            self.assertIn('198.18.1.1', self.window.details.toPlainText())
            self.assertNotIn('실행 파일', self.window.details.toPlainText())
            self.assertIn('/network/addresses/snat', self.json_pointers())
            link, wire = next((link, wire) for link, wire in self.window.wires if link['a'] == 'wsl-client')
            self.assertEqual(wire.pen().style(), Qt.PenStyle.DashLine)
            self.assertIn('앱 경로', link['kind'])
            self.assertIsNotNone(self.window.routes[('wsl-client', 'router')])
            self.assertFalse(client.sceneBoundingRect().intersects(self.window.panels['windows'].sceneBoundingRect()))
            self.assertFalse(client.sceneBoundingRect().intersects(self.window.panels['wsl'].sceneBoundingRect()))

    def test_tester_source_edit_updates_both_views_and_its_layout_can_be_saved(self):
        self.edit_diagram_field('wsl-client', 'note:1', {
            ('network', 'addresses', 'snat', 'ip'): '198.51.100.5',
            ('network', 'addresses', 'snat', 'prefix'): '32'})
        for target in ('linux', 'qnx'):
            self.window.change_view(target)
            self.assertIn('198.51.100.5', self.window.panels['wsl-client'].notes[1])
            self.window.select_entity('router')
            self.assertIn('198.51.100.5/32', self.window.details.toPlainText())
        self.window.change_view('linux')
        self.window.panels['wsl-client'].setPos(-300, 500)
        self.window.pick_connection(('wsl-client', 'router'))
        self.window.source_side.setCurrentIndex(self.window.source_side.findData('right'))
        self.window.target_side.setCurrentIndex(self.window.target_side.findData('left'))
        self.assertTrue(self.window.save())
        self.window.reload()
        self.assertEqual(self.window.panels['wsl-client'].pos(), QPointF(-300, 500))
        self.assertEqual(self.window.attachments[('wsl-client', 'router')], ('right', 'left'))
        self.assertEqual(shell_values(self.window.snapshot['document'], self.root)['LAB_SNAT_IP'], '198.51.100.5')

    def test_legacy_layout_adds_tester_without_moving_existing_boxes(self):
        document = load_environment(REFERENCE)
        save_environment(document, self.root / ENV)
        self.window.reload()
        for target in ('linux', 'qnx'):
            self.window.change_view(target)
            for key, geometry in document['layout'].get(target, {}).get('boxes', {}).items():
                box = self.window.panels[key[6:]] if key.startswith('panel:') else self.window.items[key]
                self.assertEqual((box.pos().x(), box.pos().y(), box.rect().width(), box.rect().height()), tuple(geometry))
            client = self.window.panels['wsl-client']
            for id, panel in self.window.panels.items():
                if id != 'wsl-client':
                    self.assertFalse(client.sceneBoundingRect().intersects(panel.sceneBoundingRect()), (target, id))
            self.assertTrue(all(self.window.routes.values()), target)

    def test_cell_editor_fits_text_and_applies_without_pressing_enter(self):
        for focused in (False, True):
            with self.subTest(focused=focused):
                dialog = EnvironmentEditor(self.window.snapshot['document'], self.window,
                                           pointers=['/network/addresses/peer'] if focused else None)
                dialog.show()
                QTest.qWait(30)
                item = dialog.fields[('network', 'addresses', 'peer', 'ip')][0]
                if not focused:
                    dialog.tree.scrollToItem(item)
                    dialog.tree.setCurrentItem(item, 1)
                    dialog.tree.editItem(item, 1)
                self.app.processEvents()
                widget = next(e for e in dialog.tree.findChildren(QLineEdit) if e.isVisible())
                frame = QStyleOptionFrame()
                frame.initFrom(widget)
                contents = widget.style().subElementRect(QStyle.SubElement.SE_LineEditContents, frame, widget)
                margins = widget.textMargins()
                self.assertGreaterEqual(contents.height() - margins.top() - margins.bottom(),
                                        widget.fontMetrics().height())
                self.assertGreaterEqual(dialog.tree.visualItemRect(item).height(), widget.sizeHint().height())
                widget.setFocus()
                widget.selectAll()
                QTest.keyClicks(widget, '192.0.2.70')
                self.assertEqual(widget.text(), '192.0.2.70')
                widget.selectAll()
                self.app.processEvents()
                output = Path(__file__).resolve().parents[1] / 'build/qt-smoke'
                output.mkdir(parents=True, exist_ok=True)
                self.assertTrue(dialog.grab().save(str(output / ('field-editor.png' if focused else 'environment-editor.png'))))
                button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply)
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted, dialog.error.text())
                self.assertEqual(dialog.document['network']['addresses']['peer']['ip'], '192.0.2.70')

    def test_double_click_shared_address_updates_both_views_and_runtime_input(self):
        before = (self.root / ENV).read_bytes()
        position = self.window.panels['dut'].pos()
        self.edit_diagram_field('up', 'addresses', {
            ('network', 'addresses', 'dut_up', 'ip'): '192.0.2.60',
            ('network', 'addresses', 'dut_up', 'prefix'): '28'})
        self.assertTrue(self.window.dirty)
        self.assertEqual((self.root / ENV).read_bytes(), before)
        self.assertEqual(self.window.panels['dut'].pos(), position)
        for target in ('linux', 'qnx'):
            self.window.change_view(target)
            self.window.select_entity('up')
            self.assertIn('192.0.2.60/28', self.window.details.toPlainText())
            self.window.select_entity('wsl')
            self.assertIn('192.0.2.60', self.window.details.toPlainText())
        document = self.window.snapshot['document']
        values = shell_values(document, self.root)
        self.assertEqual(values['LAB_DUT_IP'], '192.0.2.60')
        self.assertEqual(values['LAB_DUT_NETMASK'], '255.255.255.240')
        self.assertTrue(self.window.save())
        self.window.reload()
        self.assertEqual(load_environment(self.root / ENV)['network']['addresses']['dut_up'], {'ip': '192.0.2.60', 'prefix': 28})

    def test_double_click_namespace_and_qnx_mapping_update_references(self):
        self.edit_diagram_field('dut', 'name', {('nodes', 'linux'): 'gui-linux'})
        self.assertEqual(self.window.tree_items['dut'].text(0), 'gui-linux')
        self.assertEqual(self.window.items['up'].entity['namespace'], 'gui-linux')
        self.window.change_view('qnx')
        self.edit_diagram_field('up', 'role', {
            ('network', 'qnx', 'up', 'netdev'): 'uplink',
            ('network', 'qnx', 'up', 'model'): 'vmxnet3',
            ('network', 'qnx', 'up', 'mac'): '52:54:00:12:34:56'})
        self.assertIn('QEMU netdev: uplink', self.window.items['up'].entity['role'])
        self.window.pick_connection(('router', 'up'))
        self.assertIn('uplink', self.window.link_combo.currentText())
        self.assertIn('52:54:00:12:34:56', self.window.details.toPlainText())
        self.edit_diagram_field('router', 'name', {('network', 'qnx', 'up', 'tap'): 'gui-tap'})
        self.assertEqual(self.window.tree_items['router'].text(0), 'gui-tap · 호스트 TAP')
        self.window.pick_connection(('router', 'up'))
        self.assertIn('gui-tap', self.window.details.toPlainText())

    def test_focused_editor_rejects_invalid_and_preserves_unselected_settings(self):
        document = self.window.snapshot['document']
        dialog = EnvironmentEditor(document, self.window, pointers=['/network/addresses/dut_up'])
        dialog.fields[('network', 'addresses', 'dut_up', 'ip')][0].setText(1, 'bad-ip')
        dialog.apply()
        self.assertIn('/network/addresses/dut_up/ip', dialog.error.text())
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.fields[('network', 'addresses', 'dut_up', 'ip')][0].setText(1, '192.0.2.60')
        dialog.apply()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.document['execution'], document['execution'])
        self.assertEqual(dialog.document['network']['qnx'], document['network']['qnx'])
        self.assertEqual(self.window.snapshot['document'], document)

    def test_native_scene_selection_and_platform_switch(self):
        self.assertEqual(len(self.window.items), 10)
        self.assertIn("WSL 커널 공유", self.window.panels["dut"].notes[0])
        self.assertIn("veth", self.window.panels["dut"].notes[1])
        self.assertIn("WSL과 같은 Linux 커널", self.window.details.toPlainText())
        self.assertIn(SERVER, self.json_pointers())
        self.click_port("up")
        text = self.window.details.toPlainText()
        self.assertIn("198.18.1.1/32", text)
        self.assertIn("/network/addresses/dut_up", self.json_pointers())
        self.assertIn("veth-uplink", text)
        QTest.mouseClick(self.window.qnx_button, Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.window.items), 10)
        self.assertIn("별도 QNX 커널", self.window.panels["dut"].notes[0])
        self.assertIn("TAP", self.window.panels["dut"].notes[1])
        self.window.select_entity("dut")
        self.assertIn("호스트 QEMU namespace", self.window.details.toPlainText())
        self.assertIn("QEMU 가상 머신 내부의 QNX 게스트 OS", self.window.details.toPlainText())
        self.assertIn(VM, self.json_pointers())
        self.assertIn(GUEST, self.json_pointers())
        self.click_port("router")
        self.assertIn("WSL TAP", self.window.details.toPlainText())
        self.assertIn("198.18.0.1/32", self.window.details.toPlainText())
        self.assertIn("@UPPER_TAP_FD@", self.window.details.toPlainText())
        self.assertIn(QNX_VM, self.json_pointers())
        self.click_port("up")
        self.assertIn("QNX 게스트", self.window.details.toPlainText())
        self.assertIn("198.18.1.1/32", self.window.details.toPlainText())
        self.assertIn("조회하지 않음", self.window.details.toPlainText())

    def test_tree_keyboard_and_port_selection_across_platforms(self):
        self.window.tree.setCurrentItem(self.window.tree_items["windows"])
        self.window.tree.setFocus()
        QTest.keyClick(self.window.tree, Qt.Key.Key_Down)
        self.assertEqual(self.window.selected, 'wsl-client')
        QTest.keyClick(self.window.tree, Qt.Key.Key_Down)
        self.assertEqual(self.window.selected, "wsl")
        QTest.mouseClick(self.window.qnx_button, Qt.MouseButton.LeftButton)
        self.click_port("up")
        self.assertIn("게스트 NIC", self.window.details.toPlainText())
        QTest.mouseClick(self.window.linux_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.selected, "up")
        self.assertTrue(self.window.items["up"].isSelected())
        self.assertIn("상위 veth", self.window.details.toPlainText())
        self.assertNotIn("QEMU netdev", self.window.details.toPlainText())

    def test_qnx_mapping_stays_inside_guest_cards_and_follows_layout(self):
        self.window.change_view("qnx")
        self.assertEqual(set(self.window.tree_items), set(self.window.items))
        mappings = [link for link, wire in self.window.wires if link.get("label")]
        self.assertEqual(len(mappings), 2)
        for link in mappings:
            with self.subTest(link=link["label"]):
                card = self.window.items[link["b"]]
                self.assertIs(card.parentItem(), self.window.panels["dut"])
                self.assertTrue(card.parentItem().content_rect().contains(card.mapRectToParent(card.rect())))
                self.assertIn(link["label"], card.entity["role"])
                self.click_port(link["b"])
                self.assertEqual(self.window.link_combo.currentData(), (link["a"], link["b"]))
                self.window.pick_connection((link["a"], link["b"]))
                details = self.window.details.toPlainText()
                for field in link["fields"]:
                    self.assertIn(field["value"], details)
                self.assertIn("조회하지 않음", details)
                self.assertIn(QNX_VM, self.json_pointers())
                self.assertIn("연결:", details)
        card = self.window.items["up"]
        before = card.scenePos()
        self.window.panels["dut"].setPos(self.window.panels["dut"].pos() + QPointF(60, 0))
        self.app.processEvents()
        self.assertEqual(card.scenePos() - before, QPointF(60, 0))
        path = self.root / ENV
        path.write_text(path.read_text().replace('"netdev": "net0"', '"netdev": "uplink"'))
        self.window.reload()
        self.window.pick_connection(("router", "up"))
        self.assertIn("QEMU netdev: uplink", self.window.items["up"].entity["role"])
        self.assertIn("uplink", self.window.details.toPlainText())
        self.assertIn("uplink", self.window.link_combo.currentText())

    def test_reload_reflects_external_changes_in_both_views(self):
        self.click_port("up")
        path = self.root / ENV
        path.write_text(path.read_text().replace('"198.18.1.1"', '"192.0.2.60"').replace('"udp_port": 7000', '"udp_port": 15001'))
        QTest.mouseClick(self.window.reload_button, Qt.MouseButton.LeftButton)
        self.assertIn("192.0.2.60/32", self.window.details.toPlainText())
        self.assertIn("15001", self.window.service_label.text())
        QTest.mouseClick(self.window.qnx_button, Qt.MouseButton.LeftButton)
        self.assertIn("192.0.2.60/32", self.window.details.toPlainText())

    def test_missing_file_clears_previous_values_and_recovers(self):
        self.click_port("up")
        (self.root / ENV).unlink()
        QTest.mouseClick(self.window.reload_button, Qt.MouseButton.LeftButton)
        self.assertIsNone(self.window.snapshot)
        self.assertEqual(self.window.items, {})
        self.assertEqual(self.window.scene.items(), [])
        self.assertEqual(self.window.tree.topLevelItemCount(), 0)
        self.assertEqual(self.window.details.toPlainText(), "")
        self.assertEqual(self.json_pointers(), "")
        self.assertFalse(self.window.json_action.isEnabled())
        self.assertFalse(self.window.save_action.isEnabled())
        self.assertTrue(self.window.error.isVisible())
        shutil.copyfile(REFERENCE, self.root / ENV)
        QTest.mouseClick(self.window.reload_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.window.error.isVisible())
        self.assertEqual(len(self.window.items), 10)

    def test_malformed_file_and_explicit_invalid_path(self):
        with (self.root / ENV).open("a") as stream:
            stream.write("\nsource /never-execute\n")
        self.window.reload()
        self.assertIn("읽기 실패", self.window.error.text())
        self.assertIsNone(self.window.snapshot)
        self.window.root_input.setText(str(self.root / "missing"))
        QTest.keyClick(self.window.root_input, Qt.Key.Key_Return)
        self.assertIn("읽기 실패", self.window.error.text())
        self.window.root_input.clear()
        self.window.reload()
        self.assertIn("경로를 입력", self.window.error.text())

    def test_json_navigation_shows_current_definition_at_selected_pointer(self):
        self.window.snapshot['document']['name'] = '예제 🚙'
        self.window.render_view()
        self.window.select_entity('up')
        self.window.json_action.trigger()
        self.assertEqual(self.window.detail_tabs.currentIndex(), 1)
        self.assertIn(str(self.root / ENV), self.window.json_path.text())
        self.assertEqual(json.loads(self.window.json_view.toPlainText()), self.window.snapshot['document'])
        index = self.window.json_locations.findData('/network/addresses/dut_up')
        self.assertGreaterEqual(index, 0)
        self.window.json_locations.setCurrentIndex(index)
        self.assertIn('"dut_up": {', self.window.json_view.textCursor().selectedText())
        self.assertTrue(self.window.json_view.isReadOnly())
        self.window.change_view('qnx')
        self.window.pick_connection(('peer-port', 'down'))
        index = self.window.json_locations.findData('/network/qnx/down/netdev')
        self.assertGreaterEqual(index, 0)
        self.window.json_locations.setCurrentIndex(index)
        self.assertIn('"netdev": "net1"', self.window.json_view.textCursor().selectedText())

    def test_gui_edit_save_reopen_changes_definition_and_preserves_layout(self):
        before = (self.root / ENV).read_bytes()
        def edit():
            dialog = self.app.activeModalWidget()
            self.assertIsInstance(dialog, EnvironmentEditor)
            for pointer, value in ((('network', 'addresses', 'dut_up', 'ip'), '192.0.2.60'),
                                   (('network', 'linux', 'router'), 'gui-uplink'), (('execution', 'qnx', 'cpus'), '3'),
                                   (('execution', 'qnx', 'memory_mb'), '768')):
                item = dialog.fields[pointer][0]
                dialog.tree.scrollToItem(item)
                dialog.tree.setCurrentItem(item, 1)
                dialog.tree.editItem(item, 1)
                self.app.processEvents()
                widget = next(editor for editor in dialog.tree.findChildren(QLineEdit) if editor.isVisible())
                self.assertIsInstance(widget, QLineEdit)
                widget.setFocus()
                QTest.keyClick(widget, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClicks(widget, value)
                QTest.keyClick(widget, Qt.Key.Key_Return)
                self.app.processEvents()
                self.assertEqual(item.text(1), value)
            dialog.apply()
        QTimer.singleShot(0, edit)
        self.window.edit_action.trigger()
        self.assertTrue(self.window.dirty)
        self.assertEqual(before, (self.root / ENV).read_bytes())
        self.click_port('up')
        self.assertIn('192.0.2.60/32', self.window.details.toPlainText())
        self.window.panels['dut'].setPos(600, 400)
        self.app.processEvents()
        self.assertTrue(self.window.save())
        self.assertFalse(self.window.dirty)
        document = load_environment(self.root / ENV)
        self.assertEqual(document['execution']['qnx']['cpus'], 3)
        self.window.reload()
        self.assertEqual(self.window.panels['dut'].pos(), QPointF(600, 400))
        self.assertEqual(self.window.items['router'].entity['name'], 'gui-uplink')
        output = Path(__file__).resolve().parents[1] / 'build/qt-smoke'
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.root / ENV, output / 'gui-environment.json')

    def test_invalid_edit_is_rejected_and_cancel_keeps_document(self):
        original = self.window.snapshot['document']
        dialog = EnvironmentEditor(original, self.window)
        dialog.fields[('network', 'tcp_port')][0].setText(1, '65536')
        dialog.apply()
        self.assertIn('/network/tcp_port', dialog.error.text())
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.reject()
        self.assertEqual(self.window.snapshot['document'], original)

    def test_save_as_preserves_original_and_unsaved_reload_can_cancel(self):
        before = (self.root / ENV).read_bytes()
        self.window.panels['windows'].setPos(100, 100)
        self.app.processEvents()
        with patch('bjvnet.gui.app.QMessageBox.question', return_value=QMessageBox.StandardButton.Cancel):
            self.window.reload()
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.panels['windows'].pos(), QPointF(100, 100))
        path = self.root / 'other/environment.json'
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.assertTrue(self.window.save(save_as=True))
        self.assertEqual(before, (self.root / ENV).read_bytes())
        self.assertEqual(Path(self.window.snapshot['root']), path)
        self.assertEqual(load_environment(path)['layout']['linux']['boxes']['panel:windows'][:2], [100.0, 100.0])

    def test_bundled_example_opens_without_sibling_checkout(self):
        self.window.open_example()
        self.assertEqual(Path(self.window.snapshot['root']), TEMPLATE)
        self.assertEqual(load_environment(TEMPLATE),
                         load_environment(ROOT / 'examples/linux-veth/environment.json'))
        self.assertTrue(self.window.save_action.isEnabled())
        self.assertEqual(len(self.window.items), 4)

    def test_zoom_and_view_bounds_and_screenshots(self):
        output = Path(__file__).resolve().parents[1] / "build/qt-smoke"
        output.mkdir(parents=True, exist_ok=True)
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            self.window.canvas.fit()
            self.app.processEvents()
            self.assertTrue(all(self.window.routes.values()))
            for id, item in self.window.items.items():
                self.assertTrue(self.window.scene.sceneRect().contains(item.mapRectToScene(item.rect())), id)
            self.assertTrue(self.window.grab().save(str(output / f"{target}.png")))
        before = self.window.canvas.transform().m11()
        self.window.canvas.zoom(1.2)
        self.assertAlmostEqual(self.window.canvas.transform().m11(), before * 1.2)
        self.window.canvas.fit()
        self.assertAlmostEqual(self.window.canvas.transform().m11(), before)

    def drag_box(self, item, local_start, delta):
        canvas = self.window.canvas
        start = item.mapToScene(local_start)
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(start))
        QTest.mouseMove(canvas.viewport(), canvas.mapFromScene(start + delta), delay=15)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(start + delta))
        self.app.processEvents()

    def test_group_drag_moves_children_and_link_endpoints(self):
        self.window.align_action.setChecked(False)
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            panel = self.window.panels["windows"]
            child = self.window.items["windows"]
            child_before = child.scenePos()
            panel_before = panel.pos()
            wire = next(item for link, item in self.window.wires if link["a"] == "windows")
            self.drag_box(panel, QPointF(80, 15), QPointF(40, 25))
            delta = panel.pos() - panel_before
            self.assertGreater(delta.x(), 25)
            self.assertGreater(delta.y(), 5)
            self.assertEqual(panel.pos().x() % 20, 0)
            self.assertEqual(panel.pos().y() % 20, 0)
            self.assertAlmostEqual((child.scenePos() - child_before).x(), delta.x())
            route = self.window.routes[("windows", "host")]
            self.assertEqual(wire.path().pointAtPercent(0), connection_point(child.mapRectToScene(child.rect()), route["sides"][0]))

    def test_resize_and_move_port_preserve_membership_and_config(self):
        from copy import deepcopy
        original = deepcopy(self.window.snapshot)
        self.window.align_action.setChecked(False)
        panel = self.window.panels["dut"]
        width = panel.rect().width()
        self.drag_box(panel, panel.rect().bottomRight() - QPointF(4, 4), QPointF(100, 70))
        self.assertGreater(panel.rect().width(), width + 90)
        card = self.window.items["up"]
        before = card.pos()
        self.drag_box(card, card.rect().center(), QPointF(25, 20))
        self.assertGreater(card.pos().x(), before.x() + 20)
        self.assertGreater(card.pos().y(), before.y() + 15)
        old_width = card.rect().width()
        self.drag_box(card, card.rect().bottomRight() - QPointF(4, 4), QPointF(45, 20))
        self.assertGreater(card.rect().width(), old_width + 20)
        self.assertEqual(card.rect().width() % 20, 0)
        self.assertEqual(card.rect().height() % 20, 0)
        self.assertIs(card.parentItem(), panel)
        self.assertEqual(self.window.snapshot, original)
        wire = next(item for link, item in self.window.wires if link["a"] == "router" and link["b"] == "up")
        endpoint = wire.path().pointAtPercent(1)
        route = self.window.routes[("router", "up")]
        self.assertEqual(endpoint, connection_point(card.mapRectToScene(card.rect()), route["sides"][1]))

    def test_layout_survives_reload_and_view_switch_and_can_reset(self):
        panel = self.window.panels["windows"]
        default_pos = panel.pos()
        self.drag_box(panel, QPointF(80, 15), QPointF(40, 25))
        moved = panel.pos()
        self.window.change_view("qnx")
        self.assertEqual(self.window.panels["windows"].pos(), default_pos)
        self.window.change_view("linux")
        self.assertEqual(self.window.panels["windows"].pos(), moved)
        self.assertTrue(self.window.save())
        self.window.reload()
        self.assertEqual(self.window.panels["windows"].pos(), moved)
        self.window.reset_layout_action.trigger()
        self.assertEqual(self.window.panels["windows"].pos(), default_pos)

    def test_resize_minimum_and_scene_growth(self):
        panel = self.window.panels["dut"]
        self.drag_box(panel, panel.rect().bottomRight() - QPointF(4, 4), QPointF(-150, -160))
        for child in panel.childItems():
            self.assertTrue(panel.rect().contains(child.mapRectToParent(child.boundingRect())))
        self.window.panels["peer"].setPos(1500, 1000)
        self.assertTrue(self.window.scene.sceneRect().contains(self.window.panels["peer"].sceneBoundingRect()))

    def test_face_controls_and_clickable_attachment_points(self):
        self.window.source_side.setFocus()
        QTest.keyClick(self.window.source_side, Qt.Key.Key_End)
        self.assertEqual(self.window.source_side.currentData(), "right")
        self.assertEqual(self.window.routes[("windows", "host")]["sides"][0], "right")
        host = self.window.items["host"]
        point = host.mapToScene(connection_point(host.rect(), "left"))
        QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton,
                         pos=self.window.canvas.mapFromScene(point))
        self.assertEqual(self.window.target_side.currentData(), "left")
        self.assertEqual(self.window.attachments[("windows", "host")], ("right", "left"))
        self.assertIsNotNone(self.window.routes[("windows", "host")])

    def test_attachment_choices_survive_reload_and_view_switch(self):
        self.window.source_side.setCurrentIndex(self.window.source_side.findData("bottom"))
        self.window.target_side.setCurrentIndex(self.window.target_side.findData("left"))
        self.assertTrue(self.window.save())
        self.window.reload()
        self.assertEqual(self.window.attachments[("windows", "host")], ("bottom", "left"))
        self.window.change_view("qnx")
        self.assertEqual(self.window.attachments, {})
        self.window.change_view("linux")
        self.assertEqual(self.window.attachments[("windows", "host")], ("bottom", "left"))
        self.window.reset_layout_action.trigger()
        self.assertEqual(self.window.attachments, {})
        self.assertEqual(self.window.source_side.currentData(), "auto")

    def test_grid_step_applies_to_move_and_resize(self):
        self.window.align_action.setChecked(False)
        self.window.grid_combo.setCurrentIndex(self.window.grid_combo.findData(40))
        panel = self.window.panels["windows"]
        panel.setPos(-500, -100)
        self.window.canvas.fit()
        self.drag_box(panel, QPointF(80, 15), QPointF(40, 25))
        self.assertEqual(panel.pos().x() % 40, 0)
        self.assertEqual(panel.pos().y() % 40, 0)
        before = panel.pos()
        self.drag_box(panel, QPointF(80, 15), QPointF(3, 3))
        self.assertEqual(panel.pos(), before)
        self.drag_box(panel, panel.rect().bottomRight() - QPointF(4, 4), QPointF(80, 40))
        self.assertEqual(panel.rect().width() % 40, 0)
        self.assertEqual(panel.rect().height() % 40, 0)

    def test_large_grid_cannot_push_a_card_out_of_a_narrow_group(self):
        self.window.grid_combo.setCurrentIndex(self.window.grid_combo.findData(40))
        card = self.window.items["host"]
        before = card.pos()
        self.drag_box(card, card.rect().center(), QPointF(35, 0))
        self.assertEqual(card.pos().x(), before.x())
        self.assertTrue(card.parentItem().rect().contains(card.mapRectToParent(card.boundingRect())))

    def test_unroutable_overlap_shows_message_and_hides_crossing_line(self):
        host, cover = self.window.items["host"], self.window.items["router"]
        cover.setPos(host.pos() - QPointF(8, 8))
        cover.setRect(0, 0, 280, 130)
        self.window.update_routes()
        self.assertIsNone(self.window.routes[("windows", "host")])
        self.assertTrue(self.window.routing_status.isVisible())
        wire = next(item for link, item in self.window.wires if (link["a"], link["b"]) == ("windows", "host"))
        self.assertTrue(wire.path().isEmpty())
        self.window.reset_layout_action.trigger()
        self.assertIsNotNone(self.window.routes[("windows", "host")])
        self.assertFalse(self.window.routing_status.isVisible())

    def test_all_connected_ports_select_their_own_faces_without_the_line_dropdown(self):
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            ports = [id for id, box in self.window.items.items() if box.entity["kind"] == "port"]
            for id in ports:
                with self.subTest(target=target, id=id):
                    box = self.window.items[id]
                    self.assertTrue(box.connected)
                    point = box.mapToScene(connection_point(box.rect(), "right"))
                    QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton,
                                     pos=self.window.canvas.mapFromScene(point))
                    self.app.processEvents()
                    self.assertEqual(self.window.selected, id)
                    key = self.window.link_combo.currentData()
                    self.assertIn(id, key)
                    combo = self.window.source_side if key[0] == id else self.window.target_side
                    self.assertEqual(combo.currentData(), "right")

    def test_selecting_a_port_chooses_its_link_and_retains_an_explicit_incident_link(self):
        self.click_port("router")
        self.assertEqual(self.window.link_combo.currentData(), ("router", "up"))
        self.window.link_combo.setCurrentIndex(next(i for i in range(self.window.link_combo.count()) if self.window.link_combo.itemData(i) == ("host", "router")))
        self.click_port("router")
        self.assertEqual(self.window.link_combo.currentData(), ("host", "router"))
        self.click_port("up")
        self.assertEqual(self.window.link_combo.currentData(), ("router", "up"))

    def test_nearby_port_drag_snaps_to_one_horizontal_line(self):
        key = ("down", "peer-port")
        self.window.link_combo.setCurrentIndex(next(i for i in range(self.window.link_combo.count()) if self.window.link_combo.itemData(i) == key))
        self.window.source_side.setCurrentIndex(self.window.source_side.findData("right"))
        self.window.target_side.setCurrentIndex(self.window.target_side.findData("left"))
        card = self.window.items["down"]
        self.drag_box(card, card.rect().center(), QPointF(0, 10))
        a = card.mapRectToScene(card.rect())
        peer = self.window.items["peer-port"]
        b = peer.mapRectToScene(peer.rect())
        self.assertEqual(a.center().y(), b.center().y())
        self.assertEqual(len(self.window.routes[key]["points"]), 2)
        self.assertEqual(self.window.attachments[key], ("right", "left"))

    def test_nearby_group_drag_aligns_the_contained_port(self):
        panel = self.window.panels["peer"]
        self.drag_box(panel, QPointF(80, 15), QPointF(0, 5))
        a, b = (self.window.items[id] for id in ("down", "peer-port"))
        self.assertEqual(a.mapRectToScene(a.rect()).center().y(), b.mapRectToScene(b.rect()).center().y())
        self.assertEqual(len(self.window.routes[("down", "peer-port")]["points"]), 2)

    def test_nearby_port_drag_snaps_to_one_vertical_line(self):
        card = self.window.items["router"]
        card.setPos(22, card.pos().y())
        self.drag_box(card, card.rect().center(), QPointF(2, 0))
        peer = self.window.items["host"]
        self.assertEqual(card.mapRectToScene(card.rect()).center().x(), peer.mapRectToScene(peer.rect()).center().x())
        self.assertEqual(len(self.window.routes[("host", "router")]["points"]), 2)

    def test_resize_snaps_connected_centers_without_changing_configuration(self):
        from copy import deepcopy
        before = deepcopy(self.window.snapshot)
        panel = self.window.panels["dut"]
        panel.setRect(0, 0, panel.rect().width(), panel.rect().height() + 40)
        peer_panel = self.window.panels["peer"]
        peer_panel.setPos(peer_panel.pos() + QPointF(0, 10.5))
        card = self.window.items["down"]
        self.drag_box(card, card.rect().bottomRight() - QPointF(4, 4), QPointF(0, 16))
        peer = self.window.items["peer-port"]
        self.assertGreater(card.rect().height(), 100)
        self.assertEqual(card.mapRectToScene(card.rect()).center().y(), peer.mapRectToScene(peer.rect()).center().y())
        self.assertEqual(len(self.window.routes[("down", "peer-port")]["points"]), 2)
        self.assertEqual(before, self.window.snapshot)

    def test_group_notes_have_a_protected_header_and_no_floating_text(self):
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            for id in ("wsl", "dut"):
                panel = self.window.panels[id]
                self.assertTrue(panel.notes)
                for child in panel.childItems():
                    self.assertIsInstance(child, type(self.window.items["up"]))
                    self.assertGreater(child.mapRectToParent(child.boundingRect()).top(), panel.header_height)
                self.assertIs(self.window.items[id], panel)
                card = panel.childItems()[0]
                card.setPos(0, 0)
                self.assertGreater(card.mapRectToParent(card.boundingRect()).top(), panel.header_height)
                for caption in panel.caption_rects():
                    self.assertLessEqual(caption.bottom(), panel.header_height)

    def test_nodes_are_selectable_headers_without_nested_node_cards(self):
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            for id in ("windows", "wsl", "dut", "peer"):
                panel = self.window.panels[id]
                self.assertIsInstance(panel, NamespaceBox)
                self.assertIs(self.window.items[id], panel)
                self.assertTrue(all(child.entity["kind"] == "port" for child in panel.childItems()))
                point = panel.mapToScene(QPointF(80, 15))
                QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton,
                                 pos=self.window.canvas.mapFromScene(point))
                self.assertEqual(self.window.selected, id)
                self.assertIn(panel.entity["name"], self.window.details.toPlainText())
                self.assertIn("조회하지 않음", self.window.details.toPlainText())

    def test_bend_handle_drag_moves_the_rail_and_keeps_ports_attached(self):
        self.make_dogleg()
        from copy import deepcopy
        before = deepcopy(self.window.snapshot)
        key = ("windows", "host")
        original = self.window.routes[key]
        handle = self.window.bend_handles[1]
        coordinate = handle.coordinate
        self.drag_box(handle, QPointF(), QPointF(40, 0))
        self.assertIn(key, self.window.manual_routes)
        moved = self.window.routes[key]
        self.assertEqual(moved["points"][1][0], coordinate + 40)
        self.assertEqual(moved["points"][0], original["points"][0])
        self.assertEqual(moved["points"][-1], original["points"][-1])
        self.assertTrue(route_is_clear(moved, self.window.routing_rectangles(), *key))
        self.assertEqual(self.window.snapshot, before)

    def test_line_click_and_drag_can_add_a_detour_to_a_straight_connection(self):
        key = ("router", "up")
        wire = next(item for link, item in self.window.wires if (link["a"], link["b"]) == key)
        original = self.window.routes[key]
        self.assertEqual(len(original["points"]), 2)
        QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton,
                         pos=self.window.canvas.mapFromScene(wire.path().pointAtPercent(.5)))
        self.assertEqual(self.window.link_combo.currentData(), key)
        handle = self.window.bend_handles[0]
        self.drag_box(handle, QPointF(), QPointF(0, 40))
        self.assertIn(key, self.window.manual_routes)
        moved = self.window.routes[key]
        self.assertEqual(len(moved["points"]), 6)
        self.assertEqual(moved["points"][0], original["points"][0])
        self.assertEqual(moved["points"][-1], original["points"][-1])

    def test_manual_bend_survives_reload_and_view_switch_and_follows_ports(self):
        self.make_dogleg()
        key = ("windows", "host")
        self.drag_box(self.window.bend_handles[1], QPointF(), QPointF(40, 0))
        rail = self.window.routes[key]["points"][1][0]
        panel = self.window.panels["windows"]
        panel.setPos(panel.pos() + QPointF(0, 20))
        self.app.processEvents()
        self.assertEqual(self.window.routes[key]["points"][1][0], rail)
        self.assertTrue(self.window.save())
        self.window.reload()
        self.window.change_view("qnx")
        self.assertEqual(self.window.manual_routes, {})
        self.window.change_view("linux")
        self.assertIn(key, self.window.manual_routes)
        self.assertEqual(self.window.routes[key]["points"][1][0], rail)
        source = self.window.items["windows"]
        self.assertEqual(QPointF(*self.window.routes[key]["points"][0]),
                         connection_point(source.mapRectToScene(source.rect()), "right"))
        self.window.reset_bend_action.trigger()
        self.assertNotIn(key, self.window.manual_routes)

    def test_invalid_bend_is_rejected_and_stale_rail_uses_auto_route_with_notice(self):
        self.make_dogleg()
        key = ("windows", "host")
        self.drag_box(self.window.bend_handles[1], QPointF(), QPointF(40, 0))
        manual = self.window.manual_routes[key]
        self.assertFalse(self.window.move_bend(key, 1, 100, self.window.routes[key]))
        self.assertEqual(self.window.manual_routes[key], manual)
        panel = self.window.panels["windows"]
        before = panel.pos()
        panel.setPos(before + QPointF(400, 0))
        self.app.processEvents()
        self.assertIn("수동 꺾임", self.window.routing_status.text())
        self.assertIsNotNone(self.window.routes[key])
        panel.setPos(before)
        self.app.processEvents()
        self.assertFalse(self.window.routing_status.isVisible())

    def test_every_connection_keeps_its_entire_path_inside_its_paint_bounds(self):
        short_empty_hits = 0
        for target in ("linux", "qnx"):
            self.window.change_view(target)
            for link, wire in self.window.wires:
                key = (link["a"], link["b"])
                with self.subTest(target=target, key=key):
                    self.assertIsNotNone(self.window.routes[key])
                    for point in self.window.routes[key]["points"]:
                        self.assertTrue(wire.boundingRect().contains(QPointF(*point)),
                                        f"{key}: drawing bounds exclude {point}")
                    if wire.path().length() <= 24 and wire.shape().isEmpty():
                        short_empty_hits += 1
        self.assertGreater(short_empty_hits, 0, "Exercise paths whose endpoint hit exclusions cover the whole line")

    def test_short_connections_paint_visible_pixels_at_different_zooms(self):
        self.window.change_view("qnx")
        # Keep both horizontal TAP links only 12 units long, exercising the
        # endpoint exclusions that once culled configured but invisible lines.
        for source, destination, panel_id in (('router', 'up', 'dut'), ('down', 'peer-port', 'peer')):
            a, b = self.window.items[source], self.window.items[destination]
            rect = a.mapRectToScene(a.rect())
            self.window.panels[panel_id].setPos(rect.right() + 12 - b.pos().x(),
                                               rect.center().y() - b.pos().y() - b.rect().height() / 2)
        self.app.processEvents()
        short_links = [(link, wire) for link, wire in self.window.wires if wire.path().length() <= 24]
        self.assertEqual(len(short_links), 3)
        canvas = self.window.canvas
        for selected in (False, True):
            for scale in (.35, 1.0, 2.5):
                canvas.resetTransform()
                canvas.scale(scale, scale)
                for link, wire in short_links:
                    key = (link["a"], link["b"])
                    with self.subTest(key=key, scale=scale, selected=selected):
                        self.window.pick_connection(key if selected else ("windows", "host"))
                        midpoint = wire.path().pointAtPercent(.5)
                        canvas.centerOn(midpoint)
                        self.app.processEvents()
                        point = canvas.mapFromScene(midpoint)
                        wire.setVisible(False)
                        self.app.processEvents()
                        without_line = canvas.viewport().grab().toImage()
                        wire.setVisible(True)
                        self.app.processEvents()
                        with_line = canvas.viewport().grab().toImage()
                        ratio = with_line.devicePixelRatio()
                        x, y = round(point.x() * ratio), round(point.y() * ratio)
                        changed = any(
                            with_line.pixelColor(px, py) != without_line.pixelColor(px, py)
                            for px in range(max(0, x - 2), min(with_line.width(), x + 3))
                            for py in range(max(0, y - 2), min(with_line.height(), y + 3))
                        )
                        self.assertTrue(changed, "A configured connection must contribute visible line pixels between its ports")


if __name__ == "__main__":
    unittest.main()
