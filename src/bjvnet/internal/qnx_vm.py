"""WSL/Peer의 TAP을 열어 QNX namespace에서 실행할 QEMU에 FD 수명을 넘긴다."""
import argparse
import ctypes
import fcntl
import os
from pathlib import Path
import socket
import struct
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qnx_namespace')
    parser.add_argument('peer_namespace')
    parser.add_argument('upper_tap')
    parser.add_argument('lower_tap')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error('QEMU 명령이 필요합니다.')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.setns.argtypes = [ctypes.c_int, ctypes.c_int]
    libc.setns.restype = ctypes.c_int
    taps = []
    try:
        for namespace, name in ((None, args.upper_tap), (args.peer_namespace, args.lower_tap),
                                (args.qnx_namespace, None)):
            if namespace is not None:
                with (Path('/run/netns') / namespace).open('rb') as network:
                    # Python 3.10에는 os.setns가 없다. 열린 TAP은 namespace 전환 후에도 유지된다.
                    if libc.setns(network.fileno(), 0x40000000) != 0:  # CLONE_NEWNET
                        error = ctypes.get_errno()
                        raise OSError(error, os.strerror(error), namespace)
            if name is not None:
                socket.if_nametoindex(name)  # 없는 장치를 TUNSETIFF가 새로 만들지 않도록 먼저 확인한다.
                descriptor = os.open('/dev/net/tun', os.O_RDWR | os.O_CLOEXEC)
                taps.append(descriptor)
                # 기존 persistent TAP에 접속한다. Ethernet 원문을 그대로 전달하며 PI 헤더는 사용하지 않는다.
                fcntl.ioctl(descriptor, 0x400454CA, struct.pack('16sH22x', name.encode(), 0x0002 | 0x1000))
                os.set_inheritable(descriptor, True)
        command = [value.replace('@UPPER_TAP_FD@', str(taps[0])).replace('@LOWER_TAP_FD@', str(taps[1]))
                   for value in args.command]
        # 별도 중계 프로세스를 남기지 않는다. QEMU가 두 FD와 VM PID의 수명을 직접 소유한다.
        os.execvp(command[0], command)
    except OSError as exc:
        print(f'QNX TAP/VM 시작 실패: {exc}', file=sys.stderr)
        return 1
    finally:
        # 두 번째 TAP 열기·namespace 진입·exec 실패 때도 먼저 연 TAP FD를 반환한다.
        for descriptor in taps:
            os.close(descriptor)


if __name__ == '__main__':
    sys.exit(main())
