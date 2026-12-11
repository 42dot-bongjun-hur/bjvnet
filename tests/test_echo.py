"""Compile and exercise the portable diagnostic using local sockets only."""
from pathlib import Path
import select
import shutil
import signal
import socket
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which('cc'), 'echo C tests require a C compiler')
class EchoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.binary = Path(cls.folder.name) / 'echo'
        source = Path(__file__).resolve().parents[1] / 'examples/linux-veth/echo.c'
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-O2', str(source), '-o', str(cls.binary)], check=True)

    def setUp(self):
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            self.port = reserved.getsockname()[1]
        self.server = subprocess.Popen([str(self.binary), 'server', '127.0.0.1', str(self.port)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_server)
        ready, _, _ = select.select([self.server.stdout], [], [], 3)
        self.assertTrue(ready, 'echo server did not announce readiness')
        self.assertEqual(self.server.stdout.readline().strip(), 'ECHO_READY tcp+udp')

    def stop_server(self):
        if self.server.poll() is None:
            self.server.send_signal(signal.SIGTERM)
        try:
            output, error = self.server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.server.kill()
            self.server.communicate()
            self.fail('echo server did not stop normally')
        self.assertEqual(self.server.returncode, 0, error)
        self.assertIn('ECHO_STOPPED', output)

    def test_checker_verifies_both_transports(self):
        result = subprocess.run([str(self.binary), 'check', '127.0.0.1', str(self.port), 'echo µ'],
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ECHO_OK tcp+udp payload matched', result.stdout)

    def test_tcp_stream_preserves_fragmented_binary_data_and_half_close(self):
        payload = bytes(range(256)) * 512
        with socket.create_connection(('127.0.0.1', self.port), timeout=3) as client:
            for begin in range(0, len(payload), 1237):
                client.sendall(payload[begin:begin + 1237])
            client.shutdown(socket.SHUT_WR)
            received = bytearray()
            while True:
                part = client.recv(8192)
                if not part:
                    break
                received.extend(part)
        self.assertEqual(received, payload)

    def test_udp_preserves_datagram_boundaries_while_tcp_client_is_idle(self):
        with socket.create_connection(('127.0.0.1', self.port), timeout=3), \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(3)
            for payload in (b'', b'\0binary\xff', bytes(range(256)) * 200):
                client.sendto(payload, ('127.0.0.1', self.port))
                received, peer = client.recvfrom(65536)
                self.assertEqual(peer, ('127.0.0.1', self.port))
                self.assertEqual(received, payload)

    def test_checker_reports_connection_failure(self):
        with socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            unused = reserved.getsockname()[1]
            # Bound but not listening: no other process can take this port.
            result = subprocess.run([str(self.binary), 'check', '127.0.0.1', str(unused)],
                                    capture_output=True, text=True, timeout=8)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('ECHO_OK', result.stdout)

    def test_server_rejects_bind_conflict_without_claiming_readiness(self):
        result = subprocess.run([str(self.binary), 'server', '127.0.0.1', str(self.port)],
                                capture_output=True, text=True, timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('ECHO_READY', result.stdout)
