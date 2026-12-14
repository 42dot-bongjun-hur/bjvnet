"""Attach the generated QNX network to a project's QEMU command."""
import argparse
from contextlib import ExitStack
import ctypes
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import struct
import sys


def _qemu_network_options(links, descriptors):
    options = []
    for link, descriptor in zip(links, descriptors, strict=True):
        options += ['-netdev', f"tap,id={link['netdev']},fd={descriptor}",
                    '-device', f"{link['model']},netdev={link['netdev']},mac={link['mac']}"]
    return options


def _validate_options(options):
    for index, option in enumerate(options):
        name, equals, value = option.partition('=')
        name = name.removeprefix('-') if name.startswith('--') else name
        if name in ('-net', '-netdev', '-nic', '-readconfig'):
            raise ValueError(f'{name}: QEMU 네트워크는 생성된 연결 설정에서 지정합니다')
        if name == '-device':
            if not equals:
                value = options[index + 1] if index + 1 < len(options) else ''
            properties = json.loads(value) if value.lstrip().startswith('{') else dict(
                entry.split('=', 1) for entry in value.split(',') if '=' in entry)
            if {'netdev', 'mac'} & properties.keys():
                raise ValueError('-device의 netdev/mac은 생성된 연결 설정에서 지정합니다')


def _enter_namespace(libc, name):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}', name):
        raise ValueError('Linux namespace 이름이 올바르지 않습니다')
    with (Path('/run/netns') / name).open('rb') as network:
        # Python 3.10 has no os.setns. Open TAP FDs survive the switch.
        if libc.setns(network.fileno(), 0x40000000) != 0:  # CLONE_NEWNET
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), name)


def _launch(network, command):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.setns.argtypes = [ctypes.c_int, ctypes.c_int]
    libc.setns.restype = ctypes.c_int
    vm = network['vm']
    links = [vm['links'][side] for side in ('up', 'down')]
    with ExitStack() as stack:
        descriptors = []
        for side, link in zip(('up', 'down'), links, strict=True):
            ref = link['tap']
            node = network['nodes'][ref['node']]
            if side == 'down':
                _enter_namespace(libc, node['namespace'])
            elif node['location'] != 'host':
                raise ValueError('상위 TAP은 기본 Linux namespace에 있어야 합니다')
            name = node['ports'][ref['port']]['name']
            ifindex = socket.if_nametoindex(name)
            descriptor = os.open('/dev/net/tun', os.O_RDWR | os.O_CLOEXEC)
            stack.callback(os.close, descriptor)
            # Attach to the existing persistent TAP without a packet information header.
            fcntl.ioctl(descriptor, 0x400454CA, struct.pack('16sH22x', name.encode(), 0x0002 | 0x1000))
            if socket.if_nametoindex(name) != ifindex:
                raise RuntimeError(f'TAP 장치가 조회 중 변경됐습니다: {name}')
            descriptors.append(descriptor)
        _enter_namespace(libc, vm['namespace'])
        command = [command[0], *_qemu_network_options(links, descriptors), *command[1:]]
        for descriptor in descriptors:
            os.set_inheritable(descriptor, True)
        try:
            os.execvp(command[0], command)
        except OSError as exc:
            raise OSError(f'{command[0]} 실행 실패: {exc}') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', nargs=argparse.REMAINDER, metavar='-- QEMU [OPTIONS ...]')
    arguments = parser.parse_args().command
    if len(arguments) < 2 or arguments[0] != '--' or not arguments[1] or arguments[1].startswith('-'):
        parser.error('사용법: qnx_vm.py -- QEMU [OPTIONS ...]')
    command = arguments[1:]
    try:
        _validate_options(command[1:])
        attachment = Path(__file__).with_name('qnx-network.json')
        _launch(json.loads(attachment.read_text(encoding='utf-8')), command)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(f'QNX TAP/VM 시작 실패: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
