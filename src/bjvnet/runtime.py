"""Network-only supervision and recorded resource ownership."""
from hashlib import sha256
from datetime import datetime, timezone
from ipaddress import IPv4Interface
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from .config import load_environment, save_environment, validate_environment

PACKAGE = Path(__file__).resolve().parent


def execution_environment(path, target, state, base=None):
    path, state = Path(path).resolve(), Path(state).resolve()
    document = load_environment(path)
    base = Path(base or path.parent).resolve()
    env = dict(os.environ)
    env.update(BJVNET_CONFIG=str(path), BJVNET_PROJECT_ROOT=str(base), BJVNET_STATE=str(state),
               BJVNET_TARGET=target, BJVNET_PYTHON=sys.executable,
               BJVNET_NETWORK_STATE=str(state))
    env['PYTHONPATH'] = str(PACKAGE.parent) + os.pathsep + env.get('PYTHONPATH', '')
    return document, base, env


def recorded_environment(path, target, state):
    """Shutdown/status use the configuration captured when resources were made."""
    state = Path(state).resolve()
    current = state / 'current-run'
    if current.is_file():
        run = Path(current.read_text().strip())
        if run.is_symlink() or not run.is_dir() or run.parent != state or not run.name.startswith('run-'):
            raise ValueError('실행 폴더 소유 기록이 올바르지 않습니다')
        return execution_environment(run / 'environment.json', (run / 'target').read_text().strip(),
                                     state, (run / 'project-root').read_text().strip())
    return execution_environment(path, target, state)


def _identity(pid):
    status = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    if status[0] == 'Z':
        raise ProcessLookupError(pid)
    return {'start_ticks': status[19], 'netns': os.readlink(f'/proc/{pid}/ns/net'),
            'command_sha256': sha256(Path(f'/proc/{pid}/cmdline').read_bytes()).hexdigest()}


def validate_execution(document, base, target):
    validate_environment(document)
    if document['schema_version'] == 2:
        if target != 'linux':
            raise ValueError('자유 네트워크 실행은 Linux를 지원합니다')
        from .graph import plan_network
        plan_network(document)
    elif target not in ('linux', 'qnx'):
        raise ValueError('지원하지 않는 플랫폼입니다')


def start_environment(path, target, state, *, events=False, expected_sha256=None):
    if os.geteuid() != 0:
        raise PermissionError('망 기동에는 root 또는 격리 user/network namespace가 필요합니다')
    document, base, env = execution_environment(path, target, state, os.environ.get('BJVNET_PROJECT_ROOT'))
    digest = sha256(json.dumps(document, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError('실행 요청 후 JSON이 변경됐습니다. 다시 읽고 실행하세요')
    validate_execution(document, base, target)
    state = Path(state).resolve()
    state.mkdir(parents=True, exist_ok=True)
    supervisor = state / 'supervisor.json'
    if supervisor.exists():
        previous = json.loads(supervisor.read_text())
        try:
            identity = _identity(previous['pid'])
        except (FileNotFoundError, ProcessLookupError):
            identity = None
        if identity is not None and identity != previous['identity']:
            raise RuntimeError('기존 실행기 PID 소유 기록 불일치. 상태 폴더를 덮어쓰지 않습니다')
        if identity is not None:
            raise RuntimeError('이 상태 폴더의 실행기가 이미 동작 중입니다')
        supervisor.unlink()
    # Each start gets an immutable definition. Concurrent edits to the GUI file
    # cannot redirect its running children or the normal shutdown procedure.
    fd, frozen = tempfile.mkstemp(prefix='definition-', suffix='.json', dir=state)
    os.close(fd)
    save_environment(document, frozen)
    env['BJVNET_CONFIG'] = frozen
    owner = os.environ.get('BJVNET_OWNER_TOKEN') or uuid4().hex
    env['BJVNET_OWNER_TOKEN'] = owner
    record = {'pid': os.getpid(), 'identity': _identity(os.getpid()), 'environment': frozen,
              'project_root': str(base), 'target': target, 'owner_token': owner}
    fd, record_file = tempfile.mkstemp(prefix='supervisor-', suffix='.json', dir=state)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(record, stream)
        # Publish a complete record atomically without replacing another start.
        os.link(record_file, supervisor)
    finally:
        Path(record_file).unlink(missing_ok=True)
    stopping = False
    network_started = False
    def stop(signum, frame):
        nonlocal stopping
        stopping = True
    previous_int = signal.signal(signal.SIGINT, stop)
    previous_term = signal.signal(signal.SIGTERM, stop)
    try:
        if events:
            print('BJVNET_RUN ' + json.dumps({'kind': 'network', 'pid': os.getpid(), 'target': target,
                                                'sha256': digest, 'state_dir': str(state)}, ensure_ascii=False), flush=True)
        if stopping:
            return 0
        from .network_script import export_network_script
        network = export_network_script(document, base / 'environment.json', target, state / 'network.sh')
        subprocess.run(['bash', str(network), 'start', target], env=env, check=True)
        network_started = True
        print('NETWORK_READY · 네트워크 구성 확인 완료 · 통신/앱 미검증', flush=True)
        if events:
            print('BJVNET_RUN ' + json.dumps({'kind': 'network', 'pid': os.getpid(), 'target': target,
                                                'phase': 'ready', 'sha256': digest}), flush=True)
        while not stopping:
            time.sleep(0.1)
        return 0
    finally:
        try:
            if network_started:
                subprocess.run(['bash', str(state / 'definition.sh'), 'stop'], env=env, check=True)
            supervisor.unlink(missing_ok=True)
        finally:
            signal.signal(signal.SIGINT, previous_int)
            signal.signal(signal.SIGTERM, previous_term)


def stop_environment(path, target, state):
    record_path = Path(state) / 'supervisor.json'
    stale_record = None
    if record_path.is_file():
        record = json.loads(record_path.read_text())
        try:
            identity = _identity(record['pid'])
        except (FileNotFoundError, ProcessLookupError):
            identity = None
            stale_record = record
        if identity is not None:
            if identity != record['identity'] or identity['netns'] != os.readlink('/proc/self/ns/net'):
                raise RuntimeError('PID/명령/namespace 소유 기록 불일치. 종료하지 않습니다')
            os.kill(record['pid'], signal.SIGINT)
            deadline = time.monotonic() + 20
            while record_path.exists() and time.monotonic() < deadline:
                try:
                    _identity(record['pid'])
                except (FileNotFoundError, ProcessLookupError):
                    break
                time.sleep(0.05)
            if record_path.exists():
                raise RuntimeError('실행기의 정상 종료를 확인하지 못했습니다')
            return 0
    document, base, env = recorded_environment(path, target, state)
    code = 0
    if (Path(state) / 'active').exists():
        code = subprocess.run(['bash', str(Path(state) / 'definition.sh'), 'stop'], env=env).returncode
    if code == 0 and stale_record is not None and record_path.is_file():
        if json.loads(record_path.read_text()) == stale_record:
            record_path.unlink()
    return code



def _observe_recorded_environment(state):
    state = Path(state).resolve()
    result = {'controller': 'stopped', 'recorded_target': None, 'ports': {}}
    for name, record in (('net', 'netns'), ('mnt', 'mntns')):
        context = state / record
        if context.is_file() and context.read_text().strip() != os.readlink('/proc/self/ns/' + name):
            result['controller'] = 'namespace_mismatch'
            return result
    supervisor = state / 'supervisor.json'
    if supervisor.is_file():
        record = json.loads(supervisor.read_text())
        try:
            actual = _identity(record['pid'])
            result['controller'] = 'running' if actual == record['identity'] else 'identity_mismatch'
        except (FileNotFoundError, ProcessLookupError):
            pass
    if not (state / 'current-run').is_file():
        return result
    document, _, env = recorded_environment(state / 'unused.json', 'linux', state)
    target = env['BJVNET_TARGET']
    result['recorded_target'] = target
    network = document['network']
    ports = [('', network['linux']['router'] if target == 'linux' else network['qnx']['up']['tap']),
             (document['nodes']['peer'], network['linux']['peer'] if target == 'linux' else network['qnx']['down']['tap'])]
    if target == 'linux':
        ports += [(document['nodes']['linux'], network['linux'][side]) for side in ('up', 'down')]
    for namespace, nic in ports:
        observed = subprocess.run(['ip', *(['-n', namespace] if namespace else []), '-j', 'addr', 'show', 'dev', nic],
                                  capture_output=True, text=True, timeout=5)
        rows = json.loads(observed.stdout) if observed.returncode == 0 else []
        result['ports'][namespace + '/' + nic] = [
            {'addresses': [f"{address['local']}/{address['prefixlen']}" for address in row['addr_info'] if address['family'] == 'inet'],
             'flags': row['flags']} for row in rows]
    return result


def _observe_configuration(document, target, *, ip_command=('ip',)):
    """Read configured resources without relying on ownership journals."""
    validate_environment(document)
    if target not in ('linux', 'qnx') or (document['schema_version'] == 2 and target != 'linux'):
        raise ValueError('이 정의에서 지원하지 않는 네트워크 대상입니다')
    resources = {}
    def namespace(pointer, name, kind='namespace'):
        resources[pointer] = {'kind': kind, 'namespace': name}
    def interface(pointer, name, scope, addresses=None, kind=None):
        resources[pointer] = {'kind': 'interface', 'namespace': scope, 'interface': name,
                              'expected_addresses': [str(IPv4Interface(value)) for value in addresses] if addresses is not None else None,
                              'expected_kind': kind}
    if document['schema_version'] == 2:
        for id, node in document['nodes'].items():
            namespace('/nodes/' + id, node['namespace'])
        for id, port in document['ports'].items():
            interface('/ports/' + id, port['name'], document['nodes'][port['node']]['namespace'], port['addresses'], 'veth')
    else:
        network, nodes = document['network'], document['nodes']
        address = lambda role: '{ip}/{prefix}'.format(**network['addresses'][role])
        namespace('/network', '')
        namespace('/nodes/' + target, nodes[target], 'qemu_namespace' if target == 'qnx' else 'namespace')
        namespace('/nodes/peer', nodes['peer'])
        resources['/host/windows_ip'] = {'kind': 'external', 'state': 'unobserved', 'reason': '외부 Windows 노드는 조회하지 않습니다'}
        resources['/network/addresses/snat'] = {'kind': 'application', 'state': 'unobserved', 'reason': '응용 프로그램은 조회하지 않습니다'}
        interface('/host/interface', document['host']['interface'], '')
        if target == 'linux':
            for key, scope, roles in (('router', '', ('snat', 'probe')), ('peer', nodes['peer'], ('peer',)),
                                      ('up', nodes['linux'], ('dut_up',)), ('down', nodes['linux'], ('dut_down',))):
                interface('/network/linux/' + key, network['linux'][key], scope, map(address, roles), 'veth')
        else:
            for side, scope, roles in (('up', '', ('snat', 'probe')), ('down', nodes['peer'], ('peer',))):
                pointer = '/network/qnx/' + side
                interface(pointer + '/tap', network['qnx'][side]['tap'], scope, map(address, roles), 'tap')
                resources[pointer] = {'kind': 'guest', 'state': 'unobserved', 'reason': 'QNX 게스트 NIC는 호스트에서 조회하지 않습니다'}

    deadline = time.monotonic() + 10
    def read(arguments):
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, '전체 조회 시간 초과'
            result = subprocess.run([*ip_command, *arguments], capture_output=True, text=True, timeout=min(3, remaining))
            if result.returncode:
                return None, result.stderr.strip() or 'ip 조회 실패'
            rows = json.loads(result.stdout)
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError('ip 조회 결과 형식 오류')
            return rows, None
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return None, str(exc)

    rows, namespace_error = read(['-j', 'netns', 'list'])
    spaces = set()
    if rows is not None and not all(isinstance(row.get('name'), str) for row in rows):
        namespace_error = 'namespace 조회 결과 형식 오류'
    elif rows is not None:
        spaces = {row['name'] for row in rows}
    inventories = {}
    for resource in resources.values():
        if 'state' in resource:
            continue
        scope = resource['namespace']
        if scope and namespace_error:
            resource.update(state='unavailable', reason=namespace_error)
        elif scope and scope not in spaces:
            resource.update(state='missing', reason='namespace가 존재하지 않습니다')
        elif resource['kind'] != 'interface':
            resource['state'] = 'present'
        else:
            if scope not in inventories:
                inventories[scope] = read([*(['-n', scope] if scope else []), '-j', '-d', 'addr', 'show'])
            interfaces, error = inventories[scope]
            if error:
                resource.update(state='unavailable', reason=error)
                continue
            row = next((row for row in interfaces if row.get('ifname') == resource['interface']), None)
            if row is None:
                resource.update(state='missing', reason='인터페이스가 존재하지 않습니다')
                continue
            flags = row.get('flags')
            addresses = row.get('addr_info')
            if not isinstance(flags, list) or not isinstance(addresses, list):
                resource.update(state='unavailable', reason='인터페이스 조회 결과 형식 오류')
                continue
            try:
                addresses = [str(IPv4Interface(f"{item['local']}/{item['prefixlen']}")) for item in addresses if item.get('family') == 'inet']
                info = row.get('linkinfo', {})
                kind = info.get('info_kind')
                if kind == 'tun':
                    kind = info.get('info_data', {}).get('type', kind)
            except (AttributeError, KeyError, TypeError, ValueError):
                resource.update(state='unavailable', reason='인터페이스 조회 결과 형식 오류')
                continue
            resource.update(state='present', flags=flags, addresses=addresses, ifindex=row.get('ifindex'),
                            up='UP' in flags, carrier='LOWER_UP' in flags and 'NO-CARRIER' not in flags, actual_kind=kind,
                            address_match=set(addresses) == set(resource['expected_addresses']) if resource['expected_addresses'] is not None else None,
                            kind_match=kind == resource['expected_kind'] if resource['expected_kind'] else None)
    return {'observed_at': datetime.now(timezone.utc).isoformat(), 'target': target,
            'netns': os.readlink('/proc/self/ns/net'), 'mntns': os.readlink('/proc/self/ns/mnt'), 'resources': resources}


def observe_environment(state, *, document=None, target='linux'):
    """Observe recorded ownership and, optionally, the current configured resources.

    Resource presence is independent of controller state and does not claim
    ownership, application readiness or communication success.
    """
    from .graph import pending_network, observe_network
    state = Path(state)
    try:
        if pending_network(state) or ((state / 'graph.json').exists()
                and not (state / 'active').exists() and not (state / 'supervisor.json').exists()):
            result = observe_network(state)
        else:
            result = _observe_recorded_environment(state)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        if document is None:
            raise
        result = {'controller': 'unavailable', 'record_error': str(exc)}
    if document is not None:
        result['observation'] = _observe_configuration(document, target)
    return result
