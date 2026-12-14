"""Shared JSON contract, baseline reproduction, command construction and ownership."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bjvnet.config import TEMPLATE, load_environment, save_environment, shell_values, validate_environment
from bjvnet.model import build_snapshot
from bjvnet.network_script import qemu_command
from bjvnet.runtime import (observe_environment, recorded_environment, stop_environment,
                               start_environment, validate_execution)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples/linux-qnx-routed/environment.json'


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.document = load_environment(EXAMPLE)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_platform_views_preserve_network_endpoints_without_application_settings(self):
        views = build_snapshot(self.document, EXAMPLE)['views']
        for target, view in views.items():
            entities = {entity['id']: entity for entity in view['entities']}
            self.assertEqual(entities['dut']['namespace'], self.document['nodes'][target])
            self.assertEqual(entities['peer']['namespace'], self.document['nodes']['peer'])
            self.assertEqual(entities['up']['fields'][0]['value'], '198.18.1.1/32')
            self.assertEqual(entities['down']['fields'][0]['value'], '198.18.2.1/24')
            ends = {(link['a'], link['b']) for link in view['links']}
            self.assertIn(('router', 'up'), ends)
            self.assertIn(('peer-port', 'down') if target == 'qnx' else ('down', 'peer-port'), ends)
        self.assertNotIn('server', self.document)
        self.assertEqual(set(self.document['execution']), {'qnx'})

    def test_local_tester_projection_matches_the_existing_check_command(self):
        document = deepcopy(self.document)
        document['network']['addresses']['snat']['ip'] = '198.51.100.5'
        path = self.folder / 'environment.json'
        save_environment(document, path)
        for view in build_snapshot(document, path)['views'].values():
            client = next(entity for entity in view['entities'] if entity['id'] == 'wsl-client')
            fields = {field['label']: field['value'] for field in client['fields']}
            self.assertEqual(fields['송신 IP'], '198.51.100.5')
            self.assertNotIn('Tester 실행 파일', fields)
            self.assertNotIn('기본 프로토콜', fields)

    def test_start_rejects_changed_definition_before_creating_resources(self):
        path = self.folder / 'environment.json'
        save_environment(self.document, path)
        state = self.folder / 'state'
        with patch('bjvnet.runtime.os.geteuid', return_value=0), patch('bjvnet.runtime.subprocess.Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'JSON이 변경'):
                start_environment(path, 'linux', state, expected_sha256='wrong')
            spawn.assert_not_called()
        self.assertFalse(state.exists())

    def test_template_creates_a_new_file_and_does_not_overwrite(self):
        path = self.folder / 'environment.json'
        result = subprocess.run([sys.executable, '-m', 'bjvnet', 'init', '--environment', str(path)], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(load_environment(path), load_environment(TEMPLATE))
        before = path.read_bytes()
        result = subprocess.run([sys.executable, '-m', 'bjvnet', 'init', '--environment', str(path)], cwd=ROOT, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    def test_atomic_save_reload_and_invalid_save_preserves_file(self):
        path = self.folder / 'environment.json'
        save_environment(self.document, path)
        self.assertEqual(load_environment(path), self.document)
        before = path.read_bytes()
        self.document['network']['tcp_port'] = 65536
        with self.assertRaisesRegex(ValueError, 'tcp_port'):
            save_environment(self.document, path)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_unknown_and_missing_fields_and_unsupported_version(self):
        for change in ('unknown', 'missing', 'version'):
            with self.subTest(change=change):
                document = deepcopy(self.document)
                if change == 'unknown': document['typo'] = 'value'
                elif change == 'missing': del document['host']['interface']
                else: document['schema_version'] = 2
                with self.assertRaises(ValueError):
                    validate_environment(document)

    def test_ip_masks_ports_names_macs_and_identifiers(self):
        cases = [
            (('network', 'addresses', 'dut_up', 'ip'), '300.0.0.1'),
            (('network', 'addresses', 'dut_up', 'prefix'), 33),
            (('network', 'udp_port'), 0), (('network', 'tcp_port'), True),
            (('network', 'linux', 'router'), 'too-long-interface-name'),
            (('network', 'qnx', 'up', 'mac'), '01:00:00:00:00:01'),
            (('network', 'qnx', 'up', 'netdev'), 'net id'),
            (('execution', 'qnx', 'cpus'), 0),
        ]
        for pointer, value in cases:
            with self.subTest(pointer=pointer):
                document = deepcopy(self.document)
                target = document
                for key in pointer[:-1]: target = target[key]
                target[pointer[-1]] = value
                with self.assertRaises(ValueError): validate_environment(document)

    def test_duplicate_names_are_scoped_not_globally_rejected(self):
        self.document['network']['qnx']['down']['tap'] = self.document['network']['qnx']['up']['tap']
        validate_environment(self.document)  # WSL/Peer are separate namespaces.
        self.document['network']['qnx']['down']['nic'] = self.document['network']['qnx']['up']['nic']
        with self.assertRaisesRegex(ValueError, 'QNX guest'):
            validate_environment(self.document)

    def test_same_udp_and_tcp_port_are_valid(self):
        self.assertEqual(self.document['network']['udp_port'], self.document['network']['tcp_port'])
        validate_environment(self.document)

    def test_duplicate_json_keys_invalid_encoding_and_nan(self):
        path = self.folder / 'environment.json'
        for raw in (b'{"name":"a","name":"b"}', b'\xff', b'{"name":NaN}'):
            path.write_bytes(raw)
            with self.assertRaises(ValueError): load_environment(path)

    def test_provenance_points_to_actual_json_values(self):
        snapshot = build_snapshot(self.document, EXAMPLE)
        for view in snapshot['views'].values():
            for entity in view['entities']:
                self.assertEqual(entity['state'], '조회하지 않음')
                for field in entity['fields']:
                    for source in field['sources']:
                        value = self.document
                        for key in source['pointer'].strip('/').split('/'): value = value[key]
                        self.assertEqual(json.loads(source['text']), value)

    def test_edited_settings_drive_gui_shell_and_actual_commands(self):
        self.document['nodes']['linux'] = 'new-server'
        self.document['network']['linux']['router'] = 'new-uplink'
        self.document['network']['addresses']['dut_up'] = {'ip': '192.0.2.50', 'prefix': 24}
        snapshot = build_snapshot(self.document, EXAMPLE)
        values = shell_values(self.document, self.folder)
        from bjvnet.network_script import export_network_script
        script = export_network_script(self.document, EXAMPLE, 'linux', self.folder / 'network.sh').read_text()
        entities = {e['id']: e for e in snapshot['views']['linux']['entities']}
        self.assertEqual(entities['dut']['name'], values['LAB_NODE_LINUX'])
        self.assertEqual(entities['router']['name'], values['LAB_PORT_ROUTER'])
        self.assertEqual(entities['up']['fields'][0]['value'], '192.0.2.50/24')
        self.assertIn('LAB_DUT_IP=192.0.2.50', script)
        self.assertIn('LAB_PORT_ROUTER=new-uplink', script)

    def test_qemu_command_uses_each_tap_mapping_model_mac_and_vm_settings(self):
        self.document['network']['qnx']['down']['netdev'] = 'lower-backend'
        self.document['network']['qnx']['down']['mac'] = '02:00:00:00:00:22'
        self.document['execution']['qnx']['memory_mb'] = 1024
        command = qemu_command(self.document, self.folder, self.folder / 'state')
        self.assertIn('tap,id=net0,fd=@UPPER_TAP_FD@', command)
        self.assertIn('tap,id=lower-backend,fd=@LOWER_TAP_FD@', command)
        self.assertIn('vmxnet3,netdev=lower-backend,mac=02:00:00:00:00:22', command)
        self.assertEqual(command[command.index('-m') + 1], '1024')
        self.assertIn(str(self.folder / self.document['execution']['qnx']['kernel']), command)

    def test_layout_does_not_change_execution(self):
        before = qemu_command(self.document, self.folder, self.folder / 'state')
        self.document['layout']['linux'] = {'boxes': {'panel:dut': [600, 400, 355, 350]}, 'attachments': [], 'manual_routes': []}
        self.assertEqual(before, qemu_command(self.document, self.folder, self.folder / 'state'))
        self.document['layout']['linux']['boxes']['up'] = 'eval()'
        with self.assertRaises(ValueError): validate_environment(self.document)

    def test_shell_contract_quotes_paths_without_executing_them(self):
        marker = self.folder / 'executed'
        self.document['execution']['qnx']['kernel'] = 'a path/$(touch ' + str(marker) + ')'
        path = self.folder / 'environment.json'
        save_environment(self.document, path)
        rendered = subprocess.check_output([sys.executable, '-m', 'bjvnet', 'shell', '--environment', str(path)], cwd=ROOT, text=True)
        result = subprocess.check_output(['bash', '-c', rendered + '\nprintf "%s" "$LAB_QNX_KERNEL"'], text=True)
        self.assertIn('$(touch ', result)
        self.assertFalse(marker.exists())

    def test_stop_refuses_a_foreign_pid_identity(self):
        record = {'pid': 123, 'identity': {'start_ticks': '1', 'netns': 'original', 'command_sha256': 'a'}}
        (self.folder / 'supervisor.json').write_text(json.dumps(record))
        with patch('bjvnet.runtime._identity', return_value={'start_ticks': '2', 'netns': 'other', 'command_sha256': 'b'}), patch('bjvnet.runtime.os.kill') as kill:
            with self.assertRaisesRegex(RuntimeError, '소유 기록'):
                stop_environment(EXAMPLE, 'linux', self.folder)
            kill.assert_not_called()

    def test_status_does_not_observe_a_different_network_namespace(self):
        (self.folder / 'netns').write_text('different network namespace')
        with patch('bjvnet.runtime.subprocess.run') as commands:
            result = observe_environment(self.folder)
        self.assertEqual(result['controller'], 'namespace_mismatch')
        self.assertEqual(result['ports'], {})
        commands.assert_not_called()

    def test_cleanup_uses_recorded_definition_when_editable_file_is_invalid(self):
        state = self.folder / 'state'
        run = state / 'run-owned'
        run.mkdir(parents=True)
        frozen = run / 'environment.json'
        save_environment(self.document, frozen)
        (run / 'project-root').write_text(str(self.folder))
        (run / 'target').write_text('linux')
        (state / 'current-run').write_text(str(run))
        edited = self.folder / 'environment.json'
        edited.write_text('{ invalid JSON')
        document, base, environment = recorded_environment(edited, 'qnx', state)
        self.assertEqual(document, self.document)
        self.assertEqual(environment['BJVNET_CONFIG'], str(frozen))
        self.assertEqual(environment['BJVNET_TARGET'], 'linux')

    def test_project_initialization_includes_generated_support(self):
        path = self.folder / 'project/environment.json'
        result = subprocess.run([sys.executable, '-m', 'bjvnet', 'init', '--environment', str(path), '--with-script'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({item.name for item in path.parent.iterdir()}, {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support', 'endpoints.json', 'edit-network.sh'})
        result = subprocess.run(['bash', str(path.with_name('network.sh')), 'invalid-action'], capture_output=True)
        self.assertEqual(result.returncode, 2)


if __name__ == '__main__':
    unittest.main()
