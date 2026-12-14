"""Explicit graph definition, validation, projection, and operation planning."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bjvnet.config import load_environment, save_environment, validate_environment
from bjvnet.graph import _cleanup, _preflight, plan_network
from bjvnet.model import build_snapshot

ROOT = Path(__file__).resolve().parents[1]


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.document = load_environment(ROOT / 'examples/linux-veth/environment.json')

    def test_graph_needs_only_nodes_ports_and_links(self):
        document = {key: value for key, value in self.document.items() if key != 'endpoint_output'}
        self.assertEqual(set(document), {'schema_version', 'name', 'nodes', 'ports', 'links', 'layout'})
        self.assertTrue(plan_network(document)['operations'])
        blank = load_environment(ROOT / 'src/bjvnet/templates/network.json')
        with self.assertRaisesRegex(ValueError, '노드'):
            plan_network(blank)

    def test_connections_in_json_drive_both_view_and_executable_plan(self):
        self.document['nodes']['third'] = {'name': 'C', 'kind': 'namespace', 'namespace': 'bjvnet-net-c'}
        self.document['ports']['right-port']['node'] = 'third'
        view = build_snapshot(self.document, ROOT / 'graph.json')['views']['linux']
        self.assertEqual([(link['a'], link['b']) for link in view['links']], [('left-port', 'right-port')])
        self.assertEqual(view['links'][0]['sources'][0]['pointer'], '/links/wire')
        command = next(op['argv'] for op in plan_network(self.document)['operations'] if op['kind'] == 'link')
        self.assertIn('bjvnet-net-c', command)
        self.assertNotIn('bjvnet-net-b', command)
        self.assertEqual(plan_network(self.document)['execution'], 'iproute2')

    def test_saved_graph_and_layout_roundtrip(self):
        self.document['layout'] = {'linux': {'boxes': {'panel:left': [10, 20, 320, 220]},
                                           'attachments': [{'a': 'left-port', 'b': 'right-port', 'sides': ['right', 'left']}],
                                           'manual_routes': []}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'network.json'
            save_environment(self.document, path)
            self.assertEqual(load_environment(path), self.document)
        view = build_snapshot(self.document, ROOT / 'network.json')['views']['linux']
        for link in view['links']:
            for source in link['sources']:
                value = self.document
                for key in source['pointer'].strip('/').split('/'):
                    value = value[key]
                self.assertEqual(json.loads(source['text']), value)

    def test_namespace_scoped_interface_names_are_allowed(self):
        self.assertEqual(self.document['ports']['left-port']['name'], self.document['ports']['right-port']['name'])
        validate_environment(self.document)
        self.document['ports']['right-port']['node'] = 'left'
        with self.assertRaisesRegex(ValueError, '중복'):
            validate_environment(self.document)

    def test_dangling_ports_are_editable_but_not_executable(self):
        self.document['links'] = {}
        validate_environment(self.document)
        self.assertFalse(build_snapshot(self.document, ROOT / 'draft.json')['views']['linux']['links'])
        with self.assertRaisesRegex(ValueError, '연결되지 않은'):
            plan_network(self.document)

    def test_invalid_references_types_and_addresses_are_rejected(self):
        cases = [
            ('node', lambda doc: doc['ports']['left-port'].update(node='missing')),
            ('endpoint', lambda doc: doc['links']['wire'].update(a='missing')),
            ('self', lambda doc: doc['links']['wire'].update(b='left-port')),
            ('kind', lambda doc: doc['links']['wire'].update(kind='tap')),
            ('address', lambda doc: doc['ports']['left-port'].update(addresses=['300.0.0.1/24'])),
            ('prefix', lambda doc: doc['ports']['left-port'].update(addresses=['198.18.0.1'])),
            ('reserved', lambda doc: doc['ports']['left-port'].update(name='lo')),
            ('command', lambda doc: doc['nodes']['left'].update(namespace='$(touch foo)')),
            ('shared-space', lambda doc: doc['nodes']['right'].update(namespace='bjvnet-net-a')),
            ('duplicate-peer', lambda doc: doc['links'].update(extra=deepcopy(doc['links']['wire']))),
        ]
        for name, modify in cases:
            with self.subTest(name=name):
                document = deepcopy(self.document)
                modify(document)
                with self.assertRaises(ValueError):
                    validate_environment(document)

    def test_host_endpoint_is_created_in_default_namespace(self):
        self.document['nodes']['right'].update(kind='host', namespace='')
        command = next(op['argv'] for op in plan_network(self.document)['operations'] if op['kind'] == 'link')
        self.assertEqual(command[:5], ['ip', 'link', 'add', 'name', 'net0'])
        self.assertEqual(command.count('netns'), 1)

    def test_preflight_refuses_existing_namespace_without_mutating_it(self):
        with patch('bjvnet.graph._read', side_effect=[[{'name': 'bjvnet-net-a'}], []]), patch('bjvnet.graph._command') as mutate:
            with self.assertRaisesRegex(RuntimeError, '기존 namespace'):
                _preflight(self.document)
            mutate.assert_not_called()

    def test_rollback_refuses_foreign_namespace_before_deleting_any_link(self):
        journal = {'context': {name: os.readlink('/proc/self/ns/' + name) for name in ('net', 'mnt')},
                   'nodes': {'left': 'original'}, 'links': {'wire': {'left-port': 2, 'right-port': 3}}}
        with patch('bjvnet.graph._inode', return_value='replaced'), patch('bjvnet.graph._command') as mutate:
            with self.assertRaisesRegex(RuntimeError, '소유 기록'):
                _cleanup(Path('/unused'), journal, self.document)
            mutate.assert_not_called()

    def test_cleanup_refuses_a_different_execution_namespace(self):
        with patch('bjvnet.graph._command') as mutate:
            with self.assertRaisesRegex(RuntimeError, 'network/mount namespace'):
                _cleanup(Path('/unused'), {'context': {'net': 'another namespace'}}, self.document)
            mutate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
