"""IPv4 UDP broadcast copies and their owned process lifetime. No application protocol."""
# SPDX-License-Identifier: MIT
import argparse
from contextlib import ExitStack
from ipaddress import IPv4Address, IPv4Interface
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from uuid import uuid4


def broadcast_datagram(frame, broadcasts):
    """Read complete, unfragmented IPv4/UDP from an Ethernet broadcast frame."""
    if len(frame) < 42 or frame[:6] != b'\xff' * 6 or frame[12:14] != b'\x08\x00':
        return None
    packet = frame[14:]
    ihl = (packet[0] & 15) * 4
    total = int.from_bytes(packet[2:4], 'big')
    if packet[0] >> 4 != 4 or ihl < 20 or total < ihl + 8 or total > len(packet):
        return None
    if packet[9] != socket.IPPROTO_UDP or int.from_bytes(packet[6:8], 'big') & 0x3fff or packet[8] <= 1:
        return None
    source, destination = socket.inet_ntoa(packet[12:16]), socket.inet_ntoa(packet[16:20])
    # IP_HDRINCL would choose a new source for 0.0.0.0; do not silently rewrite it.
    if destination not in broadcasts or source == '0.0.0.0':
        return None
    source_port, destination_port, size, _ = struct.unpack('!HHHH', packet[ihl:ihl + 8])
    if size < 8 or ihl + size != total:
        return None
    return source, source_port, destination_port, packet[ihl + 8:total], packet[8] - 1


def udp_copy(source, destination, source_port, destination_port, payload, ttl):
    # Linux IP_HDRINCL supplies IPv4 length/checksum. UDP checksum zero is valid
    # for IPv4; payload and both ports are unchanged. This is not a wire replay.
    size = 28 + len(payload)
    header = struct.pack('!BBHHHBBH4s4s', 0x45, 0, size, 0, 0, ttl, socket.IPPROTO_UDP, 0,
                         socket.inet_aton(source), socket.inet_aton(destination))
    return header + struct.pack('!HHHH', source_port, destination_port, 8 + len(payload), 0) + payload


def _write(path, value):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _process(pid):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        if fields[0] == 'Z':
            return None
        return fields[19], Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    except (FileNotFoundError, ProcessLookupError):
        return None


def _context():
    return {**{name: os.readlink('/proc/self/ns/' + name) for name in ('pid', 'net', 'mnt')},
            'boot': Path('/proc/sys/kernel/random/boot_id').read_text().strip()}


def stop_relays(directory):
    """Check every owner before signalling; never kill a PID from a bare PID file."""
    directory = Path(directory)
    with ExitStack() as stack:
        owned = []
        for path in sorted(directory.glob('*.json')):
            record = json.loads(path.read_text())
            if record['context'] != _context():
                raise RuntimeError('UDP 중계 실행 namespace/부팅 기록 불일치: ' + path.name)
            try:
                descriptor = os.pidfd_open(record['pid'])
            except ProcessLookupError:
                descriptor = None
            if descriptor is not None:
                stack.callback(os.close, descriptor)
                actual = _process(record['pid'])
                if actual is not None:
                    if actual[0] != record['start_ticks'] or record['token'].encode() not in actual[1]:
                        raise RuntimeError('UDP 중계 PID 소유 기록 불일치: ' + path.name)
                    owned.append((path, descriptor, record['pid']))
                    continue
            owned.append((path, None, record['pid']))
        for _, descriptor, _ in owned:
            if descriptor is not None:
                try:
                    signal.pidfd_send_signal(descriptor, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        for path, descriptor, pid in owned:
            if descriptor is not None and not select.select([descriptor], [], [], 5)[0]:
                raise RuntimeError('UDP 중계 정상 종료 대기 시간 초과: ' + path.name)
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
            path.unlink(missing_ok=True)
            path.with_suffix('.ready').unlink(missing_ok=True)


def start_relays(relays, directory, target):
    """Start only selected definitions, committing each child after recording ownership."""
    selected = [(index, value) for index, value in enumerate(relays) if value['target'] == target]
    if not selected:
        return
    try:
        descriptor = os.pidfd_open(os.getpid())
        try:
            signal.pidfd_send_signal(descriptor, 0)
        finally:
            os.close(descriptor)
    except (AttributeError, OSError) as exc:
        raise RuntimeError('UDP 중계 프로세스 관리에는 Linux pidfd 지원이 필요합니다') from exc
    directory = Path(directory).resolve()
    directory.mkdir(exist_ok=True, parents=True)
    if list(directory.glob('*.json')):
        raise RuntimeError('정리하지 않은 UDP 중계 기록이 있습니다. 먼저 stop 하세요.')
    try:
        for index, relay in selected:
            token = uuid4().hex
            record_path = directory / f'{index}.json'
            ready = record_path.with_suffix('.ready')
            ready.unlink(missing_ok=True)
            read_fd, write_fd = os.pipe()
            process = None
            try:
                prefix = ['ip', 'netns', 'exec', relay['namespace']] if relay['namespace'] else []
                command = [*prefix, sys.executable, str(Path(__file__).resolve()), 'serve', str(directory),
                           str(index), token, json.dumps(relay), str(read_fd)]
                with (directory / f'{index}.log').open('w') as log:
                    process = subprocess.Popen(command, pass_fds=(read_fd,), stdin=subprocess.DEVNULL,
                                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                actual = _process(process.pid)
                if actual is None:
                    raise RuntimeError('UDP 중계가 시작 중 종료됐습니다')
                _write(record_path, {'pid': process.pid, 'start_ticks': actual[0], 'token': token, 'context': _context()})
                deadline = time.monotonic() + 8
                while not ready.exists():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError('UDP 중계 시작 실패: ' + (directory / f'{index}.log').read_text()[-2000:])
                    time.sleep(.02)
                if json.loads(ready.read_text()) != token or process.poll() is not None:
                    raise RuntimeError('UDP 중계 준비 응답 불일치')
                os.write(write_fd, b'1')
                print(f"UDP_RELAY_READY {relay['namespace'] or 'host'}/{relay['interface']} -> "
                      + ','.join(relay['destinations']) + ' · 모든 UDP 포트', flush=True)
            except BaseException:
                os.close(write_fd)
                write_fd = None
                if process is not None and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                raise
            finally:
                os.close(read_fd)
                if write_fd is not None:
                    os.close(write_fd)
    except BaseException:
        stop_relays(directory)
        raise


def serve(directory, index, token, relay, acknowledgement):
    running = True
    def stop(signum, frame):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    link = json.loads(subprocess.check_output(['ip', '-j', 'link', 'show', 'dev', relay['interface']], text=True))
    if not link or 'UP' not in link[0]['flags'] or link[0].get('link_type') != 'ether':
        raise RuntimeError('UDP 중계에는 UP 상태의 Ethernet 인터페이스가 필요합니다')
    rows = json.loads(subprocess.check_output(['ip', '-j', '-4', 'addr', 'show', 'dev', relay['interface']], text=True))
    broadcasts = {'255.255.255.255'}
    for row in rows:
        for address in row['addr_info']:
            if address['family'] == 'inet' and address['prefixlen'] < 31:
                broadcasts.add(str(IPv4Interface(f"{address['local']}/{address['prefixlen']}").network.broadcast_address))
    for destination in relay['destinations']:
        address = IPv4Address(destination)
        route = json.loads(subprocess.check_output(['ip', '-j', 'route', 'get', destination], text=True))
        if (address.is_multicast or address.is_unspecified or destination in broadcasts or not route
                or route[0].get('type', 'unicast') not in ('unicast', 'local')):
            raise RuntimeError('UDP 중계 목적지는 경로가 있는 유니캐스트 IPv4여야 합니다: ' + destination)
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800)) as capture, \
            socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_RAW) as output:
        capture.bind((relay['interface'], 0))
        capture.settimeout(.2)
        ready = Path(directory) / f'{index}.ready'
        _write(ready, token)
        try:
            # A launcher crash before publication must not leave an orphan daemon.
            if not select.select([acknowledgement], [], [], 10)[0] or os.read(acknowledgement, 1) != b'1':
                raise RuntimeError('UDP 중계 실행 소유 기록 확정 실패')
        finally:
            os.close(acknowledgement)
        print('UDP_RELAY_RUNNING', flush=True)
        while running:
            try:
                frame, peer = capture.recvfrom(65575)
            except socket.timeout:
                continue
            if peer[2] == socket.PACKET_OUTGOING:
                continue
            datagram = broadcast_datagram(frame, broadcasts)
            if datagram is None:
                continue
            source, source_port, destination_port, payload, ttl = datagram
            for destination in relay['destinations']:
                packet = udp_copy(source, destination, source_port, destination_port, payload, ttl)
                output.sendto(packet, (destination, destination_port))
        print('UDP_RELAY_STOPPED', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'stop', 'serve'))
    parser.add_argument('directory', type=Path)
    parser.add_argument('arguments', nargs='*')
    args = parser.parse_args()
    try:
        if args.action == 'start':
            relays = json.loads(Path(__file__).with_name('udp-relays.json').read_text())
            start_relays(relays, args.directory, args.arguments[0])
        elif args.action == 'stop':
            stop_relays(args.directory)
        else:
            index, token, relay, descriptor = args.arguments
            serve(args.directory, int(index), token, json.loads(relay), int(descriptor))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print('UDP_RELAY_ERROR ' + str(exc), file=sys.stderr, flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
