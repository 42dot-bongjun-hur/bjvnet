"""Network graph (v2) and compatible routed-network (v1) data contracts."""
from ipaddress import IPv4Address, IPv4Network, IPv4Interface
import json
import math
import os
from pathlib import Path
import re
import tempfile

TEMPLATE = Path(__file__).with_name('templates') / 'environment.json'
_ENVIRONMENT_NOTE = (
    '이 파일이 편집 원본입니다. GUI에서 저장하면 endpoints.json, network.sh, network-support/가 함께 갱신됩니다. '
    '텍스트 편집기로 수정했다면 GUI에서 다시 열고 저장한 뒤 같은 저장에서 나온 파일을 배포하세요.'
)


def _keys(value, names, pointer):
    if not isinstance(value, dict) or set(value) != set(names.split()):
        raise ValueError(f"{pointer}: 필요한 필드: {names}")


def _text(value, pointer, pattern=None):
    if not isinstance(value, str) or not value or any(char in value for char in '\n\r\0'):
        raise ValueError(f"{pointer}: 비어 있지 않은 한 줄 문자열이 필요합니다")
    if pattern and not re.fullmatch(pattern, value):
        raise ValueError(f"{pointer}: 형식 오류: {value}")


def _integer(value, low, high, pointer):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{pointer}: 정수 범위 {low}..{high}")


def validate_environment(document):
    if isinstance(document, dict):
        _validate_udp_relays(document)
        if 'endpoint_output' in document:
            output = document['endpoint_output']
            _keys(output, 'target version', '/endpoint_output')
            targets = ('all', 'linux') if document.get('schema_version') == 2 else ('all', 'linux', 'qnx')
            if output['target'] not in targets:
                raise ValueError('/endpoint_output/target: 지원하는 값은 ' + ', '.join(targets))
            _integer(output['version'], 1, 2, '/endpoint_output/version')
    base = ({key: value for key, value in document.items() if key not in ('udp_relays', 'endpoint_output')}
            if isinstance(document, dict) else document)
    if isinstance(document, dict) and type(document.get('schema_version')) is int and document['schema_version'] == 2:
        _validate_graph(base)
        return document
    _keys(base, 'schema_version name host nodes network execution layout', '/')
    if type(document['schema_version']) is not int or document['schema_version'] != 1:
        raise ValueError('/schema_version: 지원하는 버전은 1입니다')
    _text(document['name'], '/name')
    _keys(document['host'], 'interface windows_ip', '/host')
    _keys(document['nodes'], 'linux qnx peer', '/nodes')
    for key, value in document['nodes'].items():
        _text(value, '/nodes/' + key, r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}')
    if len(set(document['nodes'].values())) != 3:
        raise ValueError('/nodes: namespace 이름이 중복됩니다')
    _text(document['host']['interface'], '/host/interface', r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
    network = document['network']
    _keys(network, 'broadcast_ip udp_port tcp_port nat_prefix addresses linux qnx', '/network')
    for key in ('udp_port', 'tcp_port'):
        _integer(network[key], 1, 65535, '/network/' + key)
    _text(network['nat_prefix'], '/network/nat_prefix', r'[A-Z][A-Z0-9_]{0,19}')
    _keys(network['addresses'], 'snat probe dut_up dut_down peer', '/network/addresses')
    addresses = [('/host/windows_ip', document['host']['windows_ip']), ('/network/broadcast_ip', network['broadcast_ip'])]
    for key, value in network['addresses'].items():
        pointer = '/network/addresses/' + key
        _keys(value, 'ip prefix', pointer)
        addresses.append((pointer + '/ip', value['ip']))
        _integer(value['prefix'], 0, 32, pointer + '/prefix')
    for pointer, value in addresses:
        _text(value, pointer)
        try:
            IPv4Address(value)
        except ValueError as exc:
            raise ValueError(f'{pointer}: IPv4 오류: {value}') from exc
    if len({value['ip'] for value in network['addresses'].values()}) != 5:
        raise ValueError('/network/addresses: 각 역할의 IPv4는 서로 달라야 합니다')
    _keys(network['linux'], 'router peer up down', '/network/linux')
    for key, value in network['linux'].items():
        _text(value, '/network/linux/' + key, r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
    _keys(network['qnx'], 'up down', '/network/qnx')
    for side, value in network['qnx'].items():
        pointer = '/network/qnx/' + side
        _keys(value, 'tap nic netdev model mac', pointer)
        for key in ('tap', 'nic'):
            _text(value[key], pointer + '/' + key, r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
        for key in ('netdev', 'model'):
            _text(value[key], pointer + '/' + key, r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}')
        _text(value['mac'], pointer + '/mac', r'[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}')
        if int(value['mac'][:2], 16) & 1:
            raise ValueError(pointer + '/mac: unicast MAC이 필요합니다')
    linux, qnx, host = network['linux'], network['qnx'], document['host']['interface']
    # Linux interface names are scoped by namespace; the two guest NICs share
    # a separate QNX OS. Equal names in different scopes remain valid.
    for scope, names in (('WSL/Linux', [host, linux['router']]), ('Linux DUT', [linux['up'], linux['down']]),
                         ('WSL/QNX', [host, qnx['up']['tap']]), ('QNX guest', [qnx['up']['nic'], qnx['down']['nic']]),
                         ('QEMU netdev', [qnx['up']['netdev'], qnx['down']['netdev']]),
                         ('QEMU MAC', [qnx['up']['mac'].lower(), qnx['down']['mac'].lower()])):
        if len(set(names)) != len(names):
            raise ValueError(f'{scope}: 같은 공간의 이름/식별자가 중복됩니다')
    execution = document['execution']
    _keys(execution, 'qnx', '/execution')
    qnx_vm = execution['qnx']
    required = {'emulator', 'accel', 'cpus', 'memory_mb', 'kernel', 'disk'}
    if not isinstance(qnx_vm, dict) or set(qnx_vm) != required:
        raise ValueError('/execution/qnx: 필요한 QEMU 필드: ' + ', '.join(sorted(required)))
    for key in ('emulator', 'accel', 'kernel', 'disk'):
        _text(qnx_vm[key], '/execution/qnx/' + key)
    _text(qnx_vm['accel'], '/execution/qnx/accel', r'[A-Za-z0-9_-]+')
    _integer(qnx_vm['cpus'], 1, 256, '/execution/qnx/cpus')
    _integer(qnx_vm['memory_mb'], 64, 1048576, '/execution/qnx/memory_mb')
    boxes = {'panel:windows', 'panel:wsl-client', 'panel:wsl', 'panel:dut', 'panel:peer', 'host', 'router', 'up', 'down', 'peer-port'}
    links = {target: {('windows', 'host'), ('wsl-client', 'router'), ('host', 'router'), ('router', 'up'),
                      ('peer-port', 'down') if target == 'qnx' else ('down', 'peer-port')} for target in ('linux', 'qnx')}
    return _validate_layout(document, boxes, links)


def _validate_udp_relays(document):
    relays = document.get('udp_relays', [])
    if not isinstance(relays, list) or len(relays) > 32:
        raise ValueError('/udp_relays: 최대 32개의 중계 설정 목록이 필요합니다')
    captures = set()
    for index, relay in enumerate(relays):
        pointer = '/udp_relays/' + str(index)
        _keys(relay, 'target namespace interface destinations', pointer)
        if relay['target'] not in ('linux', 'qnx') or (document.get('schema_version') == 2 and relay['target'] != 'linux'):
            raise ValueError(pointer + '/target: 이 정의가 지원하는 linux/qnx 대상이 필요합니다')
        if relay['namespace'] != '':
            _text(relay['namespace'], pointer + '/namespace', r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}')
        _text(relay['interface'], pointer + '/interface', r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
        if relay['interface'] == 'lo':
            raise ValueError(pointer + '/interface: Ethernet 인터페이스가 필요합니다')
        key = (relay['target'], relay['namespace'], relay['interface'])
        if key in captures:
            raise ValueError(pointer + ': 같은 대상·namespace·인터페이스의 중계는 하나로 합치세요')
        captures.add(key)
        destinations = relay['destinations']
        if not isinstance(destinations, list) or not 1 <= len(destinations) <= 32:
            raise ValueError(pointer + '/destinations: 1~32개의 IPv4 목적지가 필요합니다')
        seen = set()
        for value in destinations:
            _text(value, pointer + '/destinations')
            address = IPv4Address(value)
            if address.is_multicast or address.is_unspecified or int(address) == 0xffffffff or value in seen:
                raise ValueError(pointer + '/destinations: 중복 없는 유니캐스트 IPv4가 필요합니다')
            seen.add(value)


def _validate_graph(document):
    _keys(document, 'schema_version name nodes ports links layout', '/')
    _text(document['name'], '/name')
    for category in ('nodes', 'ports', 'links'):
        values = document[category]
        if not isinstance(values, dict) or len(values) > 512:
            raise ValueError('/' + category + ': 최대 512개의 ID 객체가 필요합니다')
        for id in values:
            _text(id, '/' + category, r'[a-z][a-z0-9_-]{0,31}')
    nodes, ports, links = document['nodes'], document['ports'], document['links']
    if set(nodes) & set(ports):
        raise ValueError('노드와 포트의 ID는 서로 달라야 합니다')
    spaces = set()
    for id, node in nodes.items():
        pointer = '/nodes/' + id
        _keys(node, 'name kind namespace', pointer)
        _text(node['name'], pointer + '/name')
        if node['kind'] not in ('host', 'namespace'):
            raise ValueError(pointer + '/kind: host/namespace를 지원합니다')
        if node['kind'] == 'host':
            if node['namespace'] != '':
                raise ValueError(pointer + ': host는 기본 namespace를 사용합니다')
        else:
            _text(node['namespace'], pointer + '/namespace', r'[A-Za-z_][A-Za-z0-9_.-]{0,62}')
        if node['namespace'] in spaces:
            raise ValueError(pointer + ': 실행 namespace가 중복됩니다')
        spaces.add(node['namespace'])
    names, addresses = set(), set()
    for id, port in ports.items():
        pointer = '/ports/' + id
        _keys(port, 'node name addresses', pointer)
        if not isinstance(port['node'], str) or port['node'] not in nodes:
            raise ValueError(pointer + ': 소속 노드가 없습니다')
        _text(port['name'], pointer + '/name', r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}')
        key = (port['node'], port['name'])
        if port['name'] == 'lo' or key in names:
            raise ValueError(pointer + ': 인터페이스 이름이 예약되었거나 중복됩니다')
        names.add(key)
        if not isinstance(port['addresses'], list) or len(port['addresses']) > 16:
            raise ValueError(pointer + '/addresses: 최대 16개의 IPv4 CIDR 목록이 필요합니다')
        for address in port['addresses']:
            if not isinstance(address, str) or '/' not in address:
                raise ValueError(pointer + '/addresses: IPv4/prefix가 필요합니다')
            try:
                ip = IPv4Interface(address)
            except ValueError as exc:
                raise ValueError(pointer + '/addresses: IPv4 CIDR 오류') from exc
            key = (port['node'], str(ip.ip))
            if ip.ip.is_multicast or ip.ip.is_unspecified or key in addresses:
                raise ValueError(pointer + '/addresses: 중복되거나 유효하지 않은 인터페이스 주소')
            addresses.add(key)
    used, pairs = set(), set()
    for id, link in links.items():
        pointer = '/links/' + id
        _keys(link, 'kind a b', pointer)
        if link['kind'] != 'veth':
            raise ValueError(pointer + '/kind: 현재 그래프 실행은 veth를 지원합니다')
        if any(not isinstance(link[end], str) or link[end] not in ports for end in ('a', 'b')):
            raise ValueError(pointer + ': 연결 끝점 포트가 없습니다')
        if link['a'] == link['b'] or link['a'] in used or link['b'] in used:
            raise ValueError(pointer + ': veth 포트는 서로 다른 peer 하나와 연결해야 합니다')
        used.update((link['a'], link['b']))
        pairs.add((link['a'], link['b']))
    return _validate_layout(document, {'panel:' + id for id in nodes} | set(ports), {'linux': pairs})


def _validate_layout(document, allowed_boxes, links_by_target):
    layout = document['layout']
    if not isinstance(layout, dict) or set(layout) - set(links_by_target):
        raise ValueError('/layout: 지원하지 않는 보기입니다')
    # Layout is declarative data; never evaluate paths, expressions or classes.
    def layout_values(value):
        if isinstance(value, dict):
            if not all(isinstance(key, str) for key in value):
                raise ValueError('/layout: 문자열 키가 필요합니다')
            for child in value.values():
                layout_values(child)
        elif isinstance(value, list):
            for child in value:
                layout_values(child)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if abs(value) > 1000000 or not math.isfinite(value):
                raise ValueError('/layout: 유한한 도면 좌표가 필요합니다')
        elif value is not None and not isinstance(value, (str, bool)):
            raise ValueError('/layout: 지원하지 않는 값')
    layout_values(layout)
    for target, view in layout.items():
        _keys(view, 'boxes attachments manual_routes', '/layout/' + target)
        if not isinstance(view['boxes'], dict) or not isinstance(view['attachments'], list) or not isinstance(view['manual_routes'], list):
            raise ValueError('/layout: boxes는 객체, attachments/manual_routes는 배열이어야 합니다')
        for key, value in view['boxes'].items():
            if key not in allowed_boxes or not isinstance(value, list) or len(value) != 4 or any(type(number) not in (int, float) for number in value):
                raise ValueError('/layout/boxes: 지원하는 박스의 [x, y, width, height]가 필요합니다')
            if value[2] < 160 or value[3] < 100:
                raise ValueError('/layout/boxes: 박스 최소 크기는 160×100입니다')
        links = links_by_target[target]
        for category in ('attachments', 'manual_routes'):
            seen = set()
            for item in view[category]:
                _keys(item, 'a b sides' if category == 'attachments' else 'a b route', '/layout/' + category)
                if not isinstance(item['a'], str) or not isinstance(item['b'], str):
                    raise ValueError('/layout: 연결 ID는 문자열이어야 합니다')
                key = (item['a'], item['b'])
                if key not in links or key in seen:
                    raise ValueError('/layout: 잘못되었거나 중복된 연결')
                seen.add(key)
                if category == 'manual_routes':
                    _keys(item['route'], 'points sides', '/layout/manual_routes/route')
                    points = item['route']['points']
                    if not isinstance(points, list) or not 2 <= len(points) <= 128 or any(
                            not isinstance(point, list) or len(point) != 2 or any(type(number) not in (int, float) for number in point) for point in points):
                        raise ValueError('/layout: 경로 좌표 형식 오류')
                    sides = item['route']['sides']
                else:
                    sides = item['sides']
                allowed = {'top', 'bottom', 'left', 'right'} | ({'auto'} if category == 'attachments' else set())
                if not isinstance(sides, list) or len(sides) != 2 or any(not isinstance(side, str) or side not in allowed for side in sides):
                    raise ValueError('/layout: 접점 면 형식 오류')
    return document


def load_environment(path):
    path = Path(path).expanduser().resolve()
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'중복 JSON 키: {key}')
            result[key] = value
        return result
    try:
        with path.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('환경 파일 크기 제한 1 MiB 초과')
        document = json.loads(raw.decode('utf-8'), object_pairs_hook=unique,
                              parse_constant=lambda value: (_ for _ in ()).throw(ValueError('유한하지 않은 JSON 값: ' + value)))
        if isinstance(document, dict):
            document.pop('_note', None)
        return validate_environment(document)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'{path.name}: 읽기 실패 ({exc})') from exc


def _environment_json(document):
    return json.dumps({'_note': _ENVIRONMENT_NOTE, **document}, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def save_environment(document, path):
    validate_environment(document)
    path = Path(path).expanduser().resolve()
    raw = _environment_json(document).encode('utf-8')
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def shell_values(document, base):
    """Translate the shared contract to the existing runners' variable contract."""
    validate_environment(document)
    base = Path(base).resolve()
    network, execution = document['network'], document['execution']
    values = {'LAB_NODE_' + key.upper(): value for key, value in document['nodes'].items()}
    values.update({'LAB_PORT_' + key: network['linux'][role] for key, role in
                   (('ROUTER', 'router'), ('PEER', 'peer'), ('DUT_UP', 'up'), ('DUT_DOWN', 'down'))})
    for key, role in (('SNAT', 'snat'), ('PROBE', 'probe'), ('DUT', 'dut_up'), ('DUT_PEER', 'dut_down'), ('PEER', 'peer')):
        value = network['addresses'][role]
        values['LAB_' + key + '_IP'] = value['ip']
        values['LAB_' + key + '_PREFIX'] = str(value['prefix'])
        values['LAB_' + key + '_NETMASK'] = str(IPv4Network('0.0.0.0/' + str(value['prefix'])).netmask)
    for side in ('up', 'down'):
        for key in ('tap', 'nic', 'netdev', 'model', 'mac'):
            values['LAB_QNX_' + ('NET' if key == 'netdev' else key.upper()) + '_' + side.upper()] = network['qnx'][side][key]
    values.update(LAB_BROADCAST_IP=network['broadcast_ip'], LAB_UDP_PORT=str(network['udp_port']),
                  LAB_TCP_PORT=str(network['tcp_port']), LAB_NAT_PREFIX=network['nat_prefix'],
                  LAB_HOST_NIC=document['host']['interface'], LAB_WINDOWS_IP=document['host']['windows_ip'])
    for variable, key in (('LAB_QNX_KERNEL', 'kernel'), ('LAB_QNX_DISK', 'disk')):
        values[variable] = str((base / execution['qnx'][key]).resolve())
    return values
