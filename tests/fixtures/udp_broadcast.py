"""Isolated relay checks: arbitrary UDP ports, binary payloads and ordinary replies."""
import argparse
import json
from pathlib import Path
import select
import socket
import time

PORTS = (41007, 41019, 49199)
MESSAGES = ((PORTS[0], b''), (PORTS[1], b'\x00\xffbinary'),
            (PORTS[2], bytes(range(256))), (PORTS[0], b'again'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('receive', 'send', 'noise'))
    parser.add_argument('--address', required=True)
    parser.add_argument('--interface')
    parser.add_argument('--destination', default='255.255.255.255')
    parser.add_argument('--reply', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.action == 'receive':
        sockets, records = [], []
        try:
            for port in PORTS:
                value = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                value.bind((args.address, port))
                sockets.append(value)
            args.output.with_suffix('.ready').write_text('ready')
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                readable, _, _ = select.select(sockets, [], [], max(0, deadline - time.monotonic()))
                if not readable:
                    break
                for value in readable:
                    data, peer = value.recvfrom(65535)
                    records.append({'source': list(peer), 'destination_port': value.getsockname()[1], 'hex': data.hex()})
                    if args.reply:
                        value.sendto(b'ack:' + data, peer)
                if len(records) >= len(MESSAGES):
                    deadline = time.monotonic() + 1
            args.output.write_text(json.dumps(records))
        finally:
            for value in sockets:
                value.close()
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as value:
            value.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if args.interface:
                value.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, args.interface.encode())
            value.bind((args.address, 43210))
            value.settimeout(3)
            messages = MESSAGES if args.action == 'send' else ((PORTS[0], b'must not be relayed'),)
            for port, data in messages:
                value.sendto(data, (args.destination, port))
                if args.reply:
                    response, peer = value.recvfrom(65535)
                    assert response == b'ack:' + data and peer == ('198.19.1.2', port), (response, peer)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
