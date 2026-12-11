"""Environment definitions, network plans and network-only execution."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from .config import TEMPLATE, load_environment, save_environment, shell_values
from .runtime import PACKAGE, observe_environment, start_environment, stop_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['init', 'validate', 'plan', 'start', 'stop', 'status', 'shell', 'command', 'export-network'])
    parser.add_argument('kind', nargs='?', choices=['qemu', 'guest-network'])
    parser.add_argument('--environment', type=Path, required=True)
    parser.add_argument('--target', choices=['linux', 'qnx'], default='linux')
    parser.add_argument('--state-dir', type=Path)
    parser.add_argument('--format', choices=['json', 'nul'], default='json')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--events', action='store_true')
    parser.add_argument('--expected-sha256')
    parser.add_argument('--with-script', action='store_true', help='init: 스크립트·보조 파일을 포함한 네트워크 프로젝트 생성')
    parser.add_argument('--network', action='store_true', help='init: 빈 Linux 네트워크 생성')
    args = parser.parse_args()
    path = args.environment.expanduser().resolve()
    state = (args.state_dir or path.parent / 'build/bjvnet').resolve()
    try:
        if args.action == 'init':
            template = PACKAGE / 'templates/network.json' if args.network else TEMPLATE
            if args.with_script:
                from .network_script import save_project
                document = load_environment(template) if args.network and not path.exists() else None
                outputs = save_project(path, document)
                print('프로젝트 준비 완료:\n' + '\n'.join(map(str, outputs)))
            else:
                if path.exists():
                    raise FileExistsError('기존 환경 파일은 덮어쓰지 않습니다')
                path.parent.mkdir(parents=True, exist_ok=True)
                save_environment(load_environment(template), path)
                print('환경 템플릿 생성: ' + str(path))
            return 0
        if args.action == 'status':
            try:
                document = load_environment(path)
                definition_error = None
            except ValueError as exc:
                document, definition_error = None, str(exc)
            result = observe_environment(state, document=document, target=args.target)
            if definition_error:
                result['definition_error'] = definition_error
            print(('BJVNET_STATUS ' + json.dumps(result, ensure_ascii=False)) if args.events
                  else json.dumps(result, ensure_ascii=False, indent=2), flush=True)
            return 0
        if args.action == 'stop':
            from .graph import pending_network, stop_network
            if pending_network(state) or ((state / 'graph.json').exists()
                    and not (state / 'active').exists() and not (state / 'supervisor.json').exists()):
                return stop_network(state)
            return stop_environment(path, args.target, state)
        document = load_environment(path)
        if args.action == 'validate':
            print(f"VALID environment.json v{document['schema_version']}: {document['name']}")
        elif args.action == 'export-network':
            if args.output is None:
                parser.error('export-network에는 --output이 필요합니다')
            from .network_script import export_network_script
            print(export_network_script(document, path, args.target, args.output))
        elif args.action == 'start':
            if document['schema_version'] == 2:
                if args.target != 'linux':
                    raise ValueError('자유 네트워크 실행은 Linux를 지원합니다')
                from .graph import start_network
                return start_network(path, state, events=args.events, expected_sha256=args.expected_sha256)
            from .graph import pending_network
            if pending_network(state):
                raise ValueError('미정리 네트워크가 있습니다. 먼저 stop을 수행하세요')
            return start_environment(path, args.target, state, events=args.events, expected_sha256=args.expected_sha256)
        elif args.action == 'plan':
            if document['schema_version'] == 2:
                from .graph import plan_network
                plan = plan_network(document)
            else:
                from .network_script import qemu_command
                plan = {'environment': str(path), 'target': args.target, 'network_only': True,
                        'interfaces': document['network'][args.target], 'addresses': document['network']['addresses'],
                        'qemu_command': qemu_command(document, path.parent, state) if args.target == 'qnx' else None}
                if document.get('udp_relays'):
                    plan['udp_relays'] = document['udp_relays']
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        elif args.action == 'shell':
            if document['schema_version'] != 1:
                raise ValueError('shell은 기존 v1 네트워크의 변수 변환입니다')
            print('\n'.join(f'{key}={shlex.quote(value)}' for key, value in shell_values(document, path.parent).items()))
        elif args.action == 'command':
            if args.kind == 'guest-network':
                from .network_script import guest_network
                print(guest_network(document), end='')
                return 0
            if args.kind != 'qemu' or document['schema_version'] != 1:
                raise ValueError('command qemu는 v1의 QEMU 네트워크 설정을 사용합니다')
            from .network_script import qemu_command
            command = qemu_command(document, path.parent, state)
            if args.format == 'nul':
                sys.stdout.buffer.write(('\0'.join(command) + '\0').encode())
            else:
                print(json.dumps(command, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print('ENVIRONMENT_ERROR ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
