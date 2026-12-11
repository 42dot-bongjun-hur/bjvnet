"""Execute explicit Linux namespace/veth graphs; no generated shell scripts."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from ipaddress import IPv4Interface
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import tempfile
import time
from uuid import uuid4

from .config import load_environment, save_environment, validate_environment


def _ip(document, node_id, *args):
    namespace = document['nodes'][node_id]['namespace']
    return ['ip', *(['-n', namespace] if namespace else []), *args]


def plan_network(document):
    validate_environment(document)
    if document['schema_version'] != 2:
        raise ValueError('자유 네트워크 정의 v2가 필요합니다')
    if not document['nodes']:
        raise ValueError('실행하려면 노드를 추가하세요')
    connected = {link[end] for link in document['links'].values() for end in ('a', 'b')}
    missing = set(document['ports']) - connected
    if missing:
        raise ValueError('연결되지 않은 포트가 있습니다: ' + ', '.join(sorted(missing)))
    operations = []
    for id, node in document['nodes'].items():
        if node['kind'] == 'namespace':
            operations += [{'kind': 'node', 'id': id, 'argv': ['ip', 'netns', 'add', node['namespace']]},
                           {'kind': 'configure', 'id': id, 'argv': _ip(document, id, 'link', 'set', 'lo', 'up')}]
    for id, link in document['links'].items():
        a, b = (document['ports'][link[end]] for end in ('a', 'b'))
        # Keep the default-namespace endpoint first when only one end is host.
        if not document['nodes'][b['node']]['namespace']:
            a, b = b, a
        command = ['ip', 'link', 'add', 'name', a['name']]
        if document['nodes'][a['node']]['namespace']:
            command += ['netns', document['nodes'][a['node']]['namespace']]
        command += ['type', 'veth', 'peer', 'name', b['name']]
        if document['nodes'][b['node']]['namespace']:
            command += ['netns', document['nodes'][b['node']]['namespace']]
        operations.append({'kind': 'link', 'id': id, 'argv': command})
    for id, port in document['ports'].items():
        for address in port['addresses']:
            operations.append({'kind': 'configure', 'id': id,
                               'argv': _ip(document, port['node'], 'addr', 'add', address, 'dev', port['name'])})
        operations.append({'kind': 'configure', 'id': id,
                           'argv': _ip(document, port['node'], 'link', 'set', 'dev', port['name'], 'up')})
    plan = {'schema_version': 2, 'name': document['name'], 'operations': operations,
            'links': deepcopy(document['links']), 'execution': 'iproute2'}
    if document.get('udp_relays'):
        plan['udp_relays'] = deepcopy(document['udp_relays'])
    return plan


def _command(argv, *, log=True):
    if log:
        print('COMMAND ' + shlex.join(argv), flush=True)
    result = subprocess.run(argv, capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'{argv[0]} exited {result.returncode}')
    return result.stdout


def _read(argv):
    return json.loads(_command(argv, log=False))


def _inode(namespace):
    try:
        stat = os.stat('/run/netns/' + namespace)
        return f'{stat.st_dev}:{stat.st_ino}'
    except FileNotFoundError:
        return None


def _port(document, id):
    port = document['ports'][id]
    node = document['nodes'][port['node']]
    if node['namespace'] and _inode(node['namespace']) is None:
        return None
    rows = _read(_ip(document, port['node'], '-j', 'addr', 'show'))
    return next((row for row in rows if row['ifname'] == port['name']), None)


def _write(path, value):
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _preflight(document):
    existing = {row['name'] for row in _read(['ip', '-j', 'netns', 'list'])}
    host = _read(['ip', '-j', 'addr', 'show'])
    names = {row['ifname'] for row in host}
    networks = [IPv4Interface(f"{address['local']}/{address['prefixlen']}").network
                for row in host for address in row['addr_info'] if address['family'] == 'inet']
    for node in document['nodes'].values():
        if node['namespace'] in existing:
            raise RuntimeError('기존 namespace를 변경하지 않습니다: ' + node['namespace'])
    for port in document['ports'].values():
        if document['nodes'][port['node']]['kind'] == 'host':
            if port['name'] in names:
                raise RuntimeError('기존 호스트 인터페이스를 변경하지 않습니다: ' + port['name'])
            for address in port['addresses']:
                if any(IPv4Interface(address).network.overlaps(network) for network in networks):
                    raise RuntimeError('기존 호스트 주소 대역과 겹칩니다: ' + address)


def _cleanup(state, journal, document):
    if any(os.readlink('/proc/self/ns/' + name) != value for name, value in journal['context'].items()):
        raise RuntimeError('생성 당시의 network/mount namespace에서만 정리할 수 있습니다')
    from .internal.udp_relay import stop_relays
    stop_relays(state / 'udp-relays')
    # Check the complete ownership set before deleting any part of the graph.
    for id, inode in journal['nodes'].items():
        node = document['nodes'][id]
        actual = _inode(node['namespace'])
        if actual is not None and actual != inode:
            raise RuntimeError('namespace 소유 기록 불일치: ' + node['namespace'])
        if actual is not None:
            pids = _command(['ip', 'netns', 'pids', node['namespace']]).strip()
            if pids:
                raise RuntimeError('namespace의 프로세스를 먼저 종료하세요: ' + node['namespace'] + ' PID=' + pids)
    for records in journal['links'].values():
        for id, index in records.items():
            actual = _port(document, id)
            if actual is not None and actual['ifindex'] != index:
                raise RuntimeError('포트 소유 기록 불일치: ' + id)
    for id, records in reversed(list(journal['links'].items())):
        for port_id in records:
            if _port(document, port_id) is not None:
                port = document['ports'][port_id]
                _command(_ip(document, port['node'], 'link', 'del', 'dev', port['name']))
                break
        del journal['links'][id]
        _write(state / 'graph.json', journal)
    for id in reversed(list(journal['nodes'])):
        namespace = document['nodes'][id]['namespace']
        if _inode(namespace) is not None:
            _command(['ip', 'netns', 'del', namespace])
        del journal['nodes'][id]
        _write(state / 'graph.json', journal)
    journal['phase'] = 'stopped'
    _write(state / 'graph.json', journal)


def pending_network(state):
    path = Path(state) / 'graph.json'
    return path.is_file() and json.loads(path.read_text())['phase'] != 'stopped'


def _new_journal(document, state):
    run = state / ('network-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex[:10])
    run.mkdir()
    frozen = run / 'environment.json'
    save_environment(document, frozen)
    return {'phase': 'starting', 'environment': str(frozen), 'owner_token': uuid4().hex, 'nodes': {}, 'links': {},
            'context': {name: os.readlink('/proc/self/ns/' + name) for name in ('net', 'mnt')}}


def _apply_operations(document, state, journal, operations, stopping):
    for operation in operations:
        if stopping():
            return False
        _command(operation['argv'])
        if operation['kind'] == 'node':
            journal['nodes'][operation['id']] = _inode(document['nodes'][operation['id']]['namespace'])
        elif operation['kind'] == 'link':
            link = document['links'][operation['id']]
            journal['links'][operation['id']] = {link[end]: None for end in ('a', 'b')}
            _write(state / 'graph.json', journal)
            for end in ('a', 'b'):
                journal['links'][operation['id']][link[end]] = _port(document, link[end])['ifindex']
        _write(state / 'graph.json', journal)
    journal['phase'] = 'running'
    _write(state / 'graph.json', journal)
    return True


def start_network(path, state, *, events=False, expected_sha256=None):
    from .runtime import _identity
    if os.geteuid() != 0:
        raise PermissionError('네트워크 실행에는 root 또는 격리 user/network namespace가 필요합니다')
    document = load_environment(path)
    digest = sha256(json.dumps(document, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError('실행 요청 후 JSON이 변경됐습니다. 다시 읽고 실행하세요')
    plan = plan_network(document)
    state = Path(state).resolve()
    state.mkdir(parents=True, exist_ok=True)
    if pending_network(state) or (state / 'supervisor.json').exists() or (state / 'active').exists():
        raise RuntimeError('기존 환경의 실행/정리 기록이 있습니다. 먼저 환경 종료를 수행하세요')
    _preflight(document)
    journal = _new_journal(document, state)
    owner = journal['owner_token']
    record = {'kind': 'network', 'pid': os.getpid(), 'identity': _identity(os.getpid()), 'environment': journal['environment'],
              'target': 'linux', 'owner_token': owner, 'project_root': str(Path(path).resolve().parent)}
    # Reserve this state without replacing another controller's ownership.
    fd = os.open(state / 'supervisor.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(record, stream)
    _write(state / 'graph.json', journal)
    stopping = False
    def stop(signum, frame):
        nonlocal stopping
        stopping = True
    previous = {signum: signal.signal(signum, stop) for signum in (signal.SIGINT, signal.SIGTERM)}
    event = {'kind': 'network', 'target': 'linux', 'pid': os.getpid(), 'sha256': digest, 'phase': 'starting'}
    try:
        if events:
            print('BJVNET_RUN ' + json.dumps(event), flush=True)
        if not _apply_operations(document, state, journal, plan['operations'], lambda: stopping):
            return 0
        from .internal.udp_relay import start_relays
        start_relays(document.get('udp_relays', []), state / 'udp-relays', 'linux')
        print('NETWORK_READY · 구성 완료 · 통신 판정은 별도 검사', flush=True)
        if events:
            print('BJVNET_RUN ' + json.dumps(dict(event, phase='ready')), flush=True)
        while not stopping:
            time.sleep(.1)
        return 0
    finally:
        try:
            _cleanup(state, journal, document)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            journal['phase'] = 'cleanup_failed'
            journal['error'] = str(exc)
            _write(state / 'graph.json', journal)
            raise
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
            supervisor = state / 'supervisor.json'
            if supervisor.is_file() and json.loads(supervisor.read_text()).get('owner_token') == owner:
                supervisor.unlink()


def stop_network(state):
    from .runtime import _identity
    state = Path(state).resolve()
    path = state / 'graph.json'
    if not path.is_file():
        if (state / 'supervisor.json').is_file():
            raise RuntimeError('네트워크 초기화 중입니다. 실행 정보가 준비된 뒤 다시 종료하세요')
        return 0
    journal = json.loads(path.read_text())
    if any(os.readlink('/proc/self/ns/' + name) != value for name, value in journal['context'].items()):
        raise RuntimeError('생성 당시의 network/mount namespace에서만 종료할 수 있습니다')
    supervisor = state / 'supervisor.json'
    if supervisor.exists():
        record = json.loads(supervisor.read_text())
        if record.get('owner_token') != journal['owner_token']:
            raise RuntimeError('다른 환경의 실행기 기록입니다. 종료하지 않습니다')
        try:
            identity = _identity(record['pid'])
        except (FileNotFoundError, ProcessLookupError):
            identity = None
        if identity is not None:
            if identity != record['identity'] or identity['netns'] != os.readlink('/proc/self/ns/net'):
                raise RuntimeError('실행기 PID/명령/namespace 소유 기록 불일치')
            os.kill(record['pid'], signal.SIGINT)
            deadline = time.monotonic() + 20
            while supervisor.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            if supervisor.exists():
                raise RuntimeError('네트워크 정상 종료를 확인하지 못했습니다')
            if json.loads(path.read_text())['phase'] != 'stopped':
                raise RuntimeError('네트워크 정리 실패. 사용 중인 프로세스/소유 기록을 확인하세요')
            return 0
        supervisor.unlink()
    if journal['phase'] != 'stopped':
        _cleanup(state, journal, load_environment(journal['environment']))
    return 0


def observe_network(state):
    from .runtime import _identity
    path = Path(state) / 'graph.json'
    if not path.is_file():
        return {'controller': '조회 대상 없음', 'nodes': {}, 'ports': {}}
    journal = json.loads(path.read_text())
    if any(os.readlink('/proc/self/ns/' + name) != value for name, value in journal['context'].items()):
        return {'recorded_phase': journal['phase'], 'controller': 'namespace_mismatch', 'nodes': {}, 'ports': {}}
    document = load_environment(journal['environment'])
    result = {'recorded_phase': journal['phase'], 'controller': 'stopped', 'nodes': {}, 'ports': {}}
    supervisor = Path(state) / 'supervisor.json'
    if supervisor.is_file():
        record = json.loads(supervisor.read_text())
        try:
            actual = _identity(record['pid'])
            result['controller'] = 'running' if actual == record['identity'] and record.get('owner_token') == journal['owner_token'] else 'identity_mismatch'
        except (FileNotFoundError, ProcessLookupError):
            pass
    for id, inode in journal['nodes'].items():
        actual = _inode(document['nodes'][id]['namespace'])
        result['nodes'][id] = 'owned' if actual == inode else 'missing' if actual is None else 'identity_mismatch'
    for records in journal['links'].values():
        for id, index in records.items():
            row = _port(document, id)
            result['ports'][id] = {'state': 'owned' if row and row['ifindex'] == index else 'missing' if row is None else 'identity_mismatch',
                                   'addresses': [f"{a['local']}/{a['prefixlen']}" for a in row['addr_info'] if a['family'] == 'inet'] if row else [],
                                   'flags': row.get('flags', []) if row else []}
    return result


def graph_view(document, path):
    def ref(pointer):
        value = document
        for key in pointer.strip('/').split('/'):
            value = value[key]
        return {'file': Path(path).name, 'pointer': pointer, 'text': json.dumps(value, ensure_ascii=False)}
    entities = []
    for id, node in document['nodes'].items():
        space = node['namespace'] or '기본 namespace'
        entities.append({'id': id, 'name': node['name'], 'kind': 'node', 'namespace': space,
                         'role': 'Linux namespace' if node['kind'] == 'namespace' else '기존 Linux 호스트 공간',
                         'state': '조회하지 않음', 'fields': [], 'sources': [ref('/nodes/' + id)]})
    for id, port in document['ports'].items():
        node = document['nodes'][port['node']]
        entities.append({'id': id, 'name': port['name'], 'kind': 'port', 'namespace': node['namespace'] or '기본 namespace',
                         'role': 'veth 포트 · ' + node['name'], 'state': '조회하지 않음',
                         'fields': [{'label': '설정된 IP/마스크', 'value': ' · '.join(port['addresses']) or '주소 없음',
                                     'sources': [ref('/ports/' + id + '/addresses')]}], 'sources': [ref('/ports/' + id)]})
    links = [{'a': link['a'], 'b': link['b'], 'kind': 'veth', 'id': id,
              'fields': [{'label': '연결 정의', 'value': '/links/' + id, 'sources': [ref('/links/' + id)]}],
              'sources': [ref('/links/' + id), ref('/ports/' + link['a']), ref('/ports/' + link['b'])]}
             for id, link in document['links'].items()]
    return {'entities': entities, 'links': links}
