"""Edit an executable graph through the actual Qt controls."""
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timezone
import os
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bjvnet.gui.app import MainWindow
from bjvnet.config import load_environment, save_environment
from bjvnet.graph import plan_network
from bjvnet.gui.editor import EnvironmentEditor, NetworkItemEditor, UdpRelayEditor

ROOT = Path(__file__).resolve().parents[1]


class GraphGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        font = Path('/mnt/c/Windows/Fonts/malgun.ttf')
        if font.is_file():
            QFontDatabase.addApplicationFont(str(font))
            cls.app.setFont(QFont('Malgun Gothic', 10))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'environment.json'
        save_environment(load_environment(ROOT / 'src/bjvnet/templates/network.json'), self.path)
        confirmations = patch('bjvnet.gui.app.QMessageBox.question', return_value=QMessageBox.StandardButton.Discard)
        confirmations.start()
        self.addCleanup(confirmations.stop)
        self.window = MainWindow(self.path)
        self.window.show()
        self.addCleanup(self.window.close)
        for _ in range(500):
            self.app.processEvents()
            if self.window.shell.can_execute:
                break
            QTest.qWait(10)
        self.assertTrue(self.window.shell.can_execute)

    def add(self, category, name, *, node=None, namespace=None, addresses=''):
        captured = []
        failures = []
        def edit():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, NetworkItemEditor)
                dialog.name_input.setText(name)
                if category == 'nodes':
                    dialog.namespace_input.setText(namespace)
                else:
                    dialog.node_input.setCurrentIndex(dialog.node_input.findData(node))
                    dialog.addresses_input.setText(addresses)
                captured.append(dialog.item_id)
                dialog.apply()
                self.assertFalse(dialog.error.text(), dialog.error.text())
            except Exception as exc:
                failures.append(exc)
                if dialog:
                    dialog.reject()
        QTimer.singleShot(0, edit)
        (self.window.node_action if category == 'nodes' else self.window.port_action).trigger()
        self.app.processEvents()
        if failures:
            raise failures[0]
        self.assertTrue(captured)
        return captured[0]

    def connect(self, a, b):
        self.window.canvas.fit()
        self.window.connect_action.trigger()
        for id in (a, b):
            item = self.window.items[id]
            point = self.window.canvas.mapFromScene(item.mapToScene(item.rect().center()))
            QTest.mouseClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
            self.app.processEvents()

    def pair(self):
        a = self.add('nodes', 'A', namespace='draw-a')
        b = self.add('nodes', 'B', namespace='draw-b')
        pa = self.add('ports', 'net0', node=a, addresses='198.18.0.1/30')
        pb = self.add('ports', 'net0', node=b, addresses='198.18.0.2/30')
        self.connect(pa, pb)
        return a, b, pa, pb

    def test_draw_save_reopen_and_plan_use_the_same_link(self):
        a, b, pa, pb = self.pair()
        self.assertEqual(len(self.window.snapshot['document']['links']), 1)
        self.assertIsNotNone(self.window.routes[(pa, pb)])
        self.window.pick_connection((pa, pb))
        self.assertIn('/links/l1', self.window.details.toPlainText())
        self.window.panels[a].setPos(60, 80)
        self.app.processEvents()
        self.assertTrue(self.window.save())
        self.window.reload()
        document = load_environment(self.path)
        self.assertEqual(document['links']['l1'], {'kind': 'veth', 'a': pa, 'b': pb})
        self.assertEqual(self.window.panels[a].pos(), QPointF(60, 80))
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.window.link_combo.currentText(), 'A/net0 ↔ B/net0')
        command = next(op['argv'] for op in plan_network(document)['operations'] if op['kind'] == 'link')
        self.assertIn('draw-a', command)
        self.assertIn('draw-b', command)

    def test_double_click_address_updates_the_definition_view_and_plan(self):
        a, b, pa, pb = self.pair()
        assert self.window.save()
        failures = []
        def edit():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, EnvironmentEditor)
                pointer = ('ports', pa, 'addresses')
                self.assertEqual(set(dialog.fields), {pointer})
                item = dialog.fields[pointer][0]
                dialog.tree.editItem(item, 1)
                # Exercise the active table editor, including commit-on-apply.
                from PySide6.QtWidgets import QLineEdit
                editor = next(widget for widget in dialog.tree.findChildren(QLineEdit) if widget.isVisible())
                editor.setText('["198.18.0.9/30"]')
                dialog.apply()
                self.assertFalse(dialog.error.text(), dialog.error.text())
            except Exception as exc:
                failures.append(exc)
                dialog.reject()
        QTimer.singleShot(0, edit)
        item = self.window.items[pa]
        point = self.window.canvas.mapFromScene(item.mapToScene(item.field_rects()['addresses'].center()))
        QTest.mouseDClick(self.window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.app.processEvents()
        if failures:
            raise failures[0]
        document = self.window.snapshot['document']
        self.assertEqual(document['ports'][pa]['addresses'], ['198.18.0.9/30'])
        self.assertEqual(load_environment(self.path)['ports'][pa]['addresses'], ['198.18.0.1/30'])
        self.assertEqual(document['links']['l1'], {'kind': 'veth', 'a': pa, 'b': pb})
        self.assertTrue(any('198.18.0.9/30' in op['argv'] for op in plan_network(document)['operations']))
        self.assertTrue(self.window.save())

    def test_deleting_node_removes_its_ports_links_and_saved_attachments(self):
        a, b, pa, pb = self.pair()
        self.window.attachments[(pa, pb)] = ('right', 'left')
        self.assertTrue(self.window.save())
        self.window.select_entity(b)
        self.window.delete_action.trigger()
        document = self.window.snapshot['document']
        self.assertNotIn(b, document['nodes'])
        self.assertNotIn(pb, document['ports'])
        self.assertFalse(document['links'])
        self.assertFalse(self.window.attachments)
        self.assertTrue(self.window.save())
        self.window.reload()
        self.assertEqual(set(self.window.items), {a, pa})

    def test_disconnected_graph_is_editable_and_execution_reports_missing_link(self):
        self.pair()
        self.window.disconnect_action.trigger()
        self.assertFalse(self.window.snapshot['document']['links'])
        self.assertTrue(self.window.save())
        with patch.object(self.window.shell, 'run_command') as execute:
            self.window.start_environment()
            execute.assert_called_once()
        self.assertIn('연결되지 않은', self.path.with_name('network.sh').read_text())

    def test_adding_ports_expands_saved_node_to_keep_all_cards_inside(self):
        a = self.add('nodes', 'A', namespace='draw-a')
        self.assertTrue(self.window.save())
        for index in range(3):
            self.add('ports', 'net' + str(index), node=a)
        parent = self.window.panels[a]
        for child in parent.childItems():
            self.assertTrue(parent.rect().contains(child.mapRectToParent(child.rect())))

    def test_moves_in_a_graph_without_links_are_unsaved_changes(self):
        a = self.add('nodes', 'A', namespace='draw-a')
        self.assertTrue(self.window.save())
        self.assertFalse(self.window.dirty)
        self.window.panels[a].setPos(50, 80)
        self.app.processEvents()
        self.assertTrue(self.window.dirty)

    def test_installed_template_is_saved_as_a_project_file(self):
        template = ROOT / 'src/bjvnet/templates/network.json'
        original = template.read_bytes()
        self.window.root_input.setText(str(template))
        self.window.reload()
        self.add('nodes', 'A', namespace='draw-a')
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(self.path), '')) as choose:
            self.assertTrue(self.window.save())
            choose.assert_called_once()
        self.assertEqual(template.read_bytes(), original)
        self.assertTrue(load_environment(self.path)['nodes'])

    def test_json_only_save_creates_the_project_bundle(self):
        self.assertTrue(self.window.save())
        self.assertEqual({item.name for item in self.path.parent.iterdir()},
                         {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support'})
        a, b, pa, pb = self.pair()
        self.assertTrue(self.window.save())
        self.assertIn('netns draw-a', self.path.with_name('network.sh').read_text())

    def observed_report(self, resources, *, error=None):
        return {'path': str(self.path), 'target': 'linux', 'document': deepcopy(self.window.snapshot['document']),
                'observation': {'observed_at': datetime.now(timezone.utc).isoformat(), 'target': 'linux',
                                'netns': os.readlink('/proc/self/ns/net'), 'mntns': os.readlink('/proc/self/ns/mnt'),
                                'resources': resources}, 'error': error}

    def test_status_queries_unsaved_configuration_in_the_terminal(self):
        self.assertTrue(self.window.status_button.isVisible())
        before = self.path.read_bytes()
        self.window.snapshot['document']['name'] = 'unsaved observation'
        self.window.mark_dirty()
        with patch.object(self.window.status_query, 'request') as query, patch.object(self.window.shell, 'run_command') as start:
            self.window.status_button.click()
        query.assert_called_once()
        self.assertEqual(query.call_args.args[2]['name'], 'unsaved observation')
        start.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.window.dirty)

    def test_udp_relay_dialog_applies_an_active_cell_and_saves_with_the_project(self):
        self.pair()
        before = self.path.read_bytes()
        failures = []
        def edit():
            dialog = self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog, UdpRelayEditor)
                dialog.add_row({'target': 'linux', 'namespace': 'draw-a', 'interface': 'net0',
                                'destinations': ['198.18.0.1']})
                item = dialog.tree.currentItem()
                dialog.tree.editItem(item, 3)
                from PySide6.QtWidgets import QLineEdit
                editor = next(value for value in dialog.tree.findChildren(QLineEdit) if value.isVisible())
                editor.setText('198.18.0.1, 192.0.2.1')
                dialog.apply()
                self.assertFalse(dialog.error.text(), dialog.error.text())
            except Exception as exc:
                failures.append(exc)
                if dialog:
                    dialog.reject()
        QTimer.singleShot(0, edit)
        self.window.relay_action.trigger()
        if failures:
            raise failures[0]
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.window.snapshot['document']['udp_relays'][0]['destinations'], ['198.18.0.1', '192.0.2.1'])
        self.assertIn('(1)', self.window.relay_action.text())
        self.assertTrue(self.window.save())
        self.assertTrue(self.path.with_name('network-support').joinpath('udp_relay.py').is_file())

    def test_observed_badges_are_ephemeral_and_layout_does_not_invalidate_them(self):
        a, b, pa, pb = self.pair()
        self.assertTrue(self.window.save())
        before = self.path.read_bytes()
        self.window.detail_tabs.setCurrentWidget(self.window.runtime_output)
        self.window.receive_observation(self.observed_report({
            '/nodes/' + a: {'state': 'present', 'kind': 'namespace'},
            '/ports/' + pa: {'state': 'present', 'kind': 'interface', 'up': True, 'addresses': ['198.18.0.1/30']},
            '/ports/' + pb: {'state': 'present', 'kind': 'interface', 'up': False}}))
        self.assertEqual(self.window.items[pa].observed_label, 'UP')
        self.assertEqual(self.window.tree_items[pb].text(1), 'DOWN')
        self.assertEqual(self.window.panels[a].observed_label, '존재')
        self.assertIs(self.window.detail_tabs.currentWidget(), self.window.details)
        self.assertFalse(self.window.dirty)
        self.window.select_entity(pa)
        self.assertIn('현재 IPv4: 198.18.0.1/30', self.window.details.toPlainText())
        self.window.panels[a].setPos(60, 80)
        self.app.processEvents()
        self.assertEqual(self.window.items[pa].observed_label, 'UP')
        self.assertEqual(self.path.read_bytes(), before)
        self.window.snapshot['document']['ports'][pa]['addresses'] = ['198.18.0.9/30']
        self.window.mark_dirty()
        self.assertIsNone(self.window.observation)
        self.assertEqual(self.window.items[pa].observed_label, '미조회')

    def test_missing_unavailable_and_mismatched_resources_have_distinct_states(self):
        a, b, pa, pb = self.pair()
        self.window.receive_observation(self.observed_report({
            '/nodes/' + a: {'state': 'missing', 'kind': 'namespace'},
            '/ports/' + pa: {'state': 'unavailable', 'kind': 'interface', 'reason': 'Permission denied'},
            '/ports/' + pb: {'state': 'present', 'kind': 'interface', 'up': True, 'address_match': False}}))
        self.assertEqual(self.window.panels[a].observed_label, '없음')
        self.assertEqual(self.window.items[pa].observed_label, '조회 불가')
        self.assertEqual(self.window.items[pb].observed_label, '설정 다름')
        self.window.select_entity(pa)
        self.assertIn('Permission denied', self.window.details.toPlainText())

    def test_late_results_and_failed_refresh_cannot_restore_old_green_badges(self):
        a, b, pa, pb = self.pair()
        report = self.observed_report({'/ports/' + pa: {'state': 'present', 'kind': 'interface', 'up': True}})
        self.window.receive_observation(report)
        self.assertEqual(self.window.items[pa].observed_label, 'UP')
        self.window.receive_observation(self.observed_report({}, error='authentication cancelled'))
        self.assertEqual(self.window.items[pa].observed_label, '미조회')
        self.window.snapshot['document']['ports'][pa]['name'] = 'renamed'
        self.window.mark_dirty()
        self.window.receive_observation(report)
        self.assertIsNone(self.window.observation)
        self.assertIn('다시 조회', self.window.observation_label.text())

    def test_results_from_a_different_namespace_are_not_applied(self):
        a, b, pa, pb = self.pair()
        report = self.observed_report({'/ports/' + pa: {'state': 'present', 'kind': 'interface', 'up': True}})
        for key in ('netns', 'mntns'):
            with self.subTest(key=key):
                changed = deepcopy(report)
                changed['observation'][key] = 'namespace:[other]'
                self.window.receive_observation(changed)
                self.assertIsNone(self.window.observation)
                self.assertEqual(self.window.items[pa].observed_label, '미조회')

    def test_save_as_creates_a_portable_project_and_preserves_the_original(self):
        self.pair()
        self.assertTrue(self.window.save())
        before = {item.relative_to(self.path.parent): item.read_bytes()
                  for item in self.path.parent.rglob('*') if item.is_file()}
        path = self.path.parent / 'copy/environment.json'
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.assertTrue(self.window.save(save_as=True))
        self.assertEqual(before, {item.relative_to(self.path.parent): item.read_bytes()
                                  for item in self.path.parent.rglob('*')
                                  if item.is_file() and path.parent not in item.parents})
        self.assertEqual({item.name for item in path.parent.iterdir()},
                         {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support'})
        self.assertEqual(load_environment(path), load_environment(self.path))
        self.assertNotIn(str(self.path.parent), path.with_name('network.sh').read_text())

    def test_export_button_saves_gui_graph_without_starting_a_process(self):
        self.pair()
        script = self.path.parent / 'network export.sh'
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(script), '')):
            with patch.object(self.window.shell, 'run_command') as start:
                self.window.script_button.click()
                start.assert_not_called()
        self.assertFalse(self.window.dirty)
        text = script.read_text()
        self.assertIn('ip link add name net0 netns draw-a type veth peer name net0 netns draw-b', text)
        self.assertIn(str(script), self.window.runtime_output.toPlainText())
        self.assertIn('start', self.window.runtime_output.toPlainText())
        self.assertIn('stop', self.window.runtime_output.toPlainText())
        self.assertTrue(self.window.run_button.isVisible())

    def test_project_creation_and_save_keep_generated_code_in_sync(self):
        self.pair()
        folder = self.path.parent / 'consumer'
        with patch('bjvnet.gui.app.QFileDialog.getExistingDirectory', return_value=str(folder)):
            self.window.project_button.click()
        self.assertEqual({path.name for path in folder.iterdir()}, {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support'})
        self.assertEqual(self.window.snapshot['root'], str(folder / 'environment.json'))
        # Existing projects retain their management contract across brand changes.
        script = folder / 'network.sh'
        script.write_text(script.read_text().replace('# bjvnet: project network', '# previous-tool: project network'))
        port = next(iter(self.window.snapshot['document']['ports']))
        self.window.snapshot['document']['ports'][port]['name'] = 'edited-port'
        self.window.mark_dirty()
        self.assertTrue(self.window.save())
        self.assertEqual(load_environment(folder / 'environment.json')['ports'][port]['name'], 'edited-port')
        self.assertIn('name edited-port', (folder / 'network.sh').read_text())
        self.assertIn('# bjvnet: project network', (folder / 'network.sh').read_text())
        self.assertIn('network.sh', self.window.statusBar().currentMessage())
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(folder / 'network.sh'), '')):
            self.window.script_button.click()
        self.assertIn('# bjvnet: project network', (folder / 'network.sh').read_text())


if __name__ == '__main__':
    unittest.main()
