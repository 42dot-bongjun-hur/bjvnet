"""Configured resources are observable without an execution or ownership record."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from bjvnet.config import load_environment
from bjvnet.runtime import observe_environment

ROOT = Path(__file__).resolve().parents[1]


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.state = Path(self.folder.name) / 'unused-state'
        self.document = load_environment(ROOT / 'examples/linux-veth/environment.json')

    def observe(self, namespaces, interfaces, *, document=None, target='linux'):
        calls = []
        def read(argv, **kwargs):
            calls.append(argv)
            self.assertEqual(argv[0], 'ip')
            if argv[1:] == ['-j', 'netns', 'list']:
                value = [{'name': name} for name in namespaces] if isinstance(namespaces, list) else namespaces
            else:
                self.assertEqual(argv[-4:], ['-j', '-d', 'addr', 'show'])
                value = interfaces[argv[2] if argv[1] == '-n' else '']
            if isinstance(value, Exception):
                raise value
            if isinstance(value, str):
                return subprocess.CompletedProcess(argv, 1, '', value)
            return subprocess.CompletedProcess(argv, 0, json.dumps(value), '')
        with patch('bjvnet.runtime.subprocess.run', side_effect=read):
            result = observe_environment(self.state, document=document or self.document, target=target)
        return result, calls

    @staticmethod
    def port(name='net0', ip='198.18.0.1', *, up=True, kind='veth', prefix=30):
        return {'ifname': name, 'ifindex': 9, 'flags': ['UP', 'LOWER_UP'] if up else [],
                'addr_info': [{'family': 'inet', 'local': ip, 'prefixlen': prefix}],
                'linkinfo': {'info_kind': kind}}

    def test_preexisting_resources_are_visible_without_adopting_or_writing_them(self):
        result, calls = self.observe(['bjvnet-net-a', 'bjvnet-net-b'], {
            'bjvnet-net-a': [self.port()], 'bjvnet-net-b': [self.port(ip='198.18.0.2', up=False)]})
        resources = result['observation']['resources']
        self.assertEqual(result['controller'], 'stopped')
        self.assertEqual(resources['/nodes/left']['state'], 'present')
        self.assertTrue(resources['/ports/left-port']['up'])
        self.assertTrue(resources['/ports/left-port']['address_match'])
        self.assertTrue(resources['/ports/left-port']['kind_match'])
        self.assertFalse(resources['/ports/right-port']['up'])
        self.assertEqual(len(calls), 3)
        self.assertFalse(self.state.exists())
        self.assertEqual(list(Path(self.folder.name).iterdir()), [])

    def test_missing_namespaces_need_no_interface_query(self):
        result, calls = self.observe([], {})
        self.assertTrue(all(value['state'] == 'missing' for value in result['observation']['resources'].values()))
        self.assertEqual(len(calls), 1)

    def test_permissions_and_timeouts_are_not_reported_as_absence(self):
        for failure in ('Operation not permitted', subprocess.TimeoutExpired(['ip'], 3), {'bad': 'response'}, [{'bad': 'name'}]):
            with self.subTest(failure=failure):
                result, _ = self.observe(failure, {})
                self.assertTrue(all(value['state'] == 'unavailable' for value in result['observation']['resources'].values()))
        result, _ = self.observe(['bjvnet-net-a'], {'bjvnet-net-a': 'Permission denied'})
        resources = result['observation']['resources']
        self.assertEqual(resources['/nodes/left']['state'], 'present')
        self.assertEqual(resources['/ports/left-port']['state'], 'unavailable')
        self.assertEqual(resources['/ports/right-port']['state'], 'missing')

    def test_host_query_survives_namespace_listing_failure(self):
        document = deepcopy(self.document)
        document['nodes']['left'].update(kind='host', namespace='')
        result, _ = self.observe('Permission denied', {'': [self.port()]}, document=document)
        resources = result['observation']['resources']
        self.assertEqual(resources['/nodes/left']['state'], 'present')
        self.assertTrue(resources['/ports/left-port']['up'])
        self.assertEqual(resources['/nodes/right']['state'], 'unavailable')

    def test_extra_addresses_and_wrong_interface_kind_remain_visible(self):
        self.document['ports']['left-port']['addresses'] = []
        result, _ = self.observe(['bjvnet-net-a'], {'bjvnet-net-a': [self.port(kind='dummy')]})
        port = result['observation']['resources']['/ports/left-port']
        self.assertEqual(port['state'], 'present')
        self.assertFalse(port['address_match'])
        self.assertFalse(port['kind_match'])
        self.assertEqual(port['addresses'], ['198.18.0.1/30'])

    def test_each_namespace_is_read_once_for_multiple_ports(self):
        self.document['ports']['extra'] = {'node': 'left', 'name': 'net1', 'addresses': []}
        result, calls = self.observe(['bjvnet-net-a'], {'bjvnet-net-a': [self.port()]})
        self.assertEqual(result['observation']['resources']['/ports/extra']['state'], 'missing')
        self.assertEqual(len(calls), 2)

    def test_malformed_interface_output_is_unavailable_instead_of_missing(self):
        row = self.port()
        row['addr_info'] = [{'family': 'inet', 'prefixlen': 30}]
        result, _ = self.observe(['bjvnet-net-a'], {'bjvnet-net-a': [row]})
        self.assertEqual(result['observation']['resources']['/ports/left-port']['state'], 'unavailable')

    def test_qnx_host_taps_never_establish_guest_readiness(self):
        document = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        up = self.port('tap-uplink', '198.18.0.1', kind='tun', prefix=32)
        up['addr_info'].append({'family': 'inet', 'local': '198.18.0.2', 'prefixlen': 32})
        down = self.port('tap-downlink', '198.18.2.2', kind='tun', prefix=24)
        for port in (up, down):
            port['flags'] = ['UP', 'NO-CARRIER']
            port['linkinfo']['info_data'] = {'type': 'tap'}
        result, calls = self.observe(['bjvnet-qnx', 'bjvnet-peer'], {'': [up], 'bjvnet-peer': [down]}, document=document, target='qnx')
        resources = result['observation']['resources']
        self.assertTrue(resources['/network/qnx/up/tap']['kind_match'])
        self.assertTrue(resources['/network/qnx/up/tap']['up'])
        self.assertFalse(resources['/network/qnx/up/tap']['carrier'])
        self.assertEqual(resources['/nodes/qnx']['kind'], 'qemu_namespace')
        self.assertEqual(resources['/network/qnx/up']['state'], 'unobserved')
        self.assertEqual(resources['/network/qnx/down']['state'], 'unobserved')
        self.assertFalse(any('bjvnet-qnx' in argv for argv in calls))

    def test_broken_ownership_record_does_not_hide_configured_resources(self):
        self.state.mkdir()
        journal = self.state / 'graph.json'
        journal.write_text('{broken journal')
        result, _ = self.observe(['bjvnet-net-a'], {'bjvnet-net-a': [self.port()]})
        self.assertEqual(result['controller'], 'unavailable')
        self.assertEqual(result['observation']['resources']['/nodes/left']['state'], 'present')
        self.assertEqual(journal.read_text(), '{broken journal')


if __name__ == '__main__':
    unittest.main()
