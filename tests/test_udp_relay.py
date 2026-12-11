"""Broadcast transport, configuration, generated lifetime and GUI editing contracts."""
from copy import deepcopy
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog

from bjvnet.config import load_environment, validate_environment
from bjvnet.gui.editor import UdpRelayEditor
from bjvnet.internal.udp_relay import broadcast_datagram, start_relays, udp_copy
from bjvnet.network_script import save_project

ROOT = Path(__file__).resolve().parents[1]


class UdpRelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.document = load_environment(ROOT / 'examples/linux-veth/environment.json')
        self.relay = {'target': 'linux', 'namespace': 'bjvnet-net-b', 'interface': 'net0',
                      'destinations': ['198.18.0.2', '192.0.2.1']}

    def test_relays_are_optional_in_both_schemas_and_have_no_port_filter(self):
        for example in ('linux-veth', 'linux-qnx-routed'):
            document = load_environment(ROOT / f'examples/{example}/environment.json')
            document['udp_relays'] = [deepcopy(self.relay)]
            self.assertIs(validate_environment(document), document)
            document['udp_relays'][0]['port'] = 13400
            with self.assertRaises(ValueError):
                validate_environment(document)
        for change in ({'target': 'qnx'}, {'namespace': 'bad; name'}, {'interface': 'lo'},
                       {'destinations': []}, {'destinations': ['255.255.255.255']},
                       {'destinations': ['224.0.0.1']}, {'destinations': ['192.0.2.1', '192.0.2.1']}):
            document = deepcopy(self.document)
            document['udp_relays'] = [{**self.relay, **change}]
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_environment(document)
        self.document['udp_relays'] = [self.relay, deepcopy(self.relay)]
        with self.assertRaises(ValueError):
            validate_environment(self.document)

    def test_frame_transport_keeps_arbitrary_ports_and_binary_payload(self):
        for port, payload in ((7, b''), (13400, b'\0\xffarbitrary'), (49199, bytes(range(256)))):
            packet = udp_copy('198.18.0.1', '255.255.255.255', 43127, port, payload, 64)
            frame = b'\xff' * 6 + b'\x02\0\0\0\0\1' + b'\x08\x00' + packet
            value = broadcast_datagram(frame, {'255.255.255.255'})
            self.assertEqual(value, ('198.18.0.1', 43127, port, payload, 63))
            copied = udp_copy(value[0], '192.0.2.2', value[1], value[2], value[3], value[4])
            self.assertEqual(socket.inet_ntoa(copied[12:16]), value[0])
            self.assertEqual(socket.inet_ntoa(copied[16:20]), '192.0.2.2')
            self.assertEqual(copied[20:], packet[20:])
            self.assertEqual(copied[8], 63)

    def test_unsupported_process_management_fails_before_creating_children_or_state(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder) / 'relay-state'
            with patch('bjvnet.internal.udp_relay.os.pidfd_open', side_effect=OSError('unsupported')):
                with self.assertRaisesRegex(RuntimeError, 'pidfd'):
                    start_relays([self.relay], directory, 'linux')
            self.assertFalse(directory.exists())

    def test_nonbroadcast_fragments_truncation_tcp_and_expired_ttl_are_ignored(self):
        packet = udp_copy('198.18.0.1', '255.255.255.255', 43000, 48000, b'data', 64)
        frame = b'\xff' * 6 + b'\x02\0\0\0\0\1' + b'\x08\x00' + packet
        cases = [frame[:30], frame[:-1], b'\x02' + frame[1:], frame[:26] + b'\0' * 4 + frame[30:],
                 frame[:30] + socket.inet_aton('192.0.2.2') + frame[34:]]
        for offset, value in ((20, b'\x20\x00'), (20, b'\x00\x01'), (23, b'\x06'), (22, b'\x01'), (38, b'\x00\x07')):
            cases.append(frame[:offset] + value + frame[offset + len(value):])
        for value in cases:
            self.assertIsNone(broadcast_datagram(value, {'255.255.255.255'}))
        directed = frame[:30] + socket.inet_aton('198.18.0.255') + frame[34:]
        self.assertIsNotNone(broadcast_datagram(directed, {'198.18.0.255'}))

    def test_save_freezes_readable_relay_support_and_removal_cleans_only_owned_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'environment.json'
            self.document['udp_relays'] = [self.relay]
            save_project(path, self.document)
            support = path.with_name('network-support')
            self.assertEqual(json.loads((support / 'udp-relays.json').read_text()), [self.relay])
            self.assertEqual((support / 'udp_relay.py').read_text(), (ROOT / 'src/bjvnet/internal/udp_relay.py').read_text())
            script = path.with_name('network.sh').read_text()
            self.assertLess(script.index('udp_relay.py" start'), script.index("echo 'NETWORK_READY"))
            self.assertLess(script.index('udp_relay.py" stop'), script.index('namespace 프로세스를 먼저'))
            (support / 'notes.txt').write_text('user notes')
            del self.document['udp_relays']
            save_project(path, self.document, overwrite=True)
            self.assertFalse((support / 'udp_relay.py').exists())
            self.assertFalse((support / 'udp-relays.json').exists())
            self.assertEqual((support / 'notes.txt').read_text(), 'user notes')

    def test_gui_adds_validates_and_removes_optional_relays_without_mutating_original(self):
        dialog = UdpRelayEditor(self.document, 'linux')
        self.addCleanup(dialog.close)
        dialog.add_row(self.relay)
        dialog.apply()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertNotIn('udp_relays', self.document)
        self.assertEqual(dialog.document['udp_relays'], [self.relay])
        invalid = UdpRelayEditor(self.document, 'linux')
        self.addCleanup(invalid.close)
        invalid.add_row({**self.relay, 'destinations': ['255.255.255.255']})
        invalid.apply()
        self.assertTrue(invalid.error.text())
        empty = UdpRelayEditor(dialog.document, 'linux')
        self.addCleanup(empty.close)
        empty.tree.takeTopLevelItem(0)
        empty.apply()
        self.assertNotIn('udp_relays', empty.document)
