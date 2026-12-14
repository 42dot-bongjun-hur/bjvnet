"""Checks used by exported networks; requires only the Python standard library."""
# SPDX-License-Identifier: MIT
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import sys


def configuration_digest(document):
    configured = {key: value for key, value in document.items() if key not in ('layout', '_note')}
    return hashlib.sha256(json.dumps(configured, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    configuration = commands.add_parser('configuration')
    configuration.add_argument('path', type=Path)
    configuration.add_argument('expected')
    overlap = commands.add_parser('host-address')
    overlap.add_argument('address')
    args = parser.parse_args()
    try:
        if args.action == 'configuration':
            document = json.loads(args.path.read_text(encoding='utf-8'))
            if configuration_digest(document) != args.expected:
                raise ValueError('설정 해시 불일치')
        else:
            wanted = ipaddress.IPv4Interface(args.address).network
            if any(wanted.overlaps(ipaddress.IPv4Interface(line.strip()).network)
                   for line in sys.stdin if line.strip()):
                raise ValueError('기존 호스트 주소 대역과 겹칩니다: ' + args.address)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        if args.action == 'configuration':
            parser.exit(1, '설정이 변경됐거나 읽을 수 없습니다. GUI에서 이 프로젝트를 열고 저장해 network.sh를 갱신하세요.\n')
        parser.exit(1, str(exc) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
