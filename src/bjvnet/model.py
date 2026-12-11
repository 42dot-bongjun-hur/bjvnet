"""The GUI projection of the shared environment, with JSON Pointer provenance."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from .config import validate_environment


def build_snapshot(document, path):
    validate_environment(document)
    document = deepcopy(document)
    path = Path(path).expanduser().resolve()
    views = {}
    if document['schema_version'] == 2:
        from .graph import graph_view
        views['linux'] = graph_view(document, path)
    else:
        network = document['network']
        addresses = network['addresses']

    def ref(pointer):
        value = document
        for key in pointer.strip('/').split('/'):
            value = value[key]
        return {'file': path.name, 'pointer': pointer, 'text': json.dumps(value, ensure_ascii=False)}

    def field(label, value, *pointers):
        return {'label': label, 'value': str(value), 'sources': [ref(pointer) for pointer in pointers]}

    for target in (() if document['schema_version'] == 2 else ('linux', 'qnx')):
        qnx = target == 'qnx'
        ns, peer = document['nodes'][target], document['nodes']['peer']
        entities, links = [], []

        def entity(id, name, kind, space, role, pointers, fields=()):
            item = {'id': id, 'name': name, 'kind': kind, 'namespace': space, 'role': role,
                    'state': '조회하지 않음', 'fields': list(fields), 'sources': [ref(pointer) for pointer in pointers]}
            entities.append(item)
            return item

        def port(id, name, space, role, ip_roles, pointer):
            return entity(id, name, 'port', space, role, [pointer], [
                field('설정된 IP/마스크', f"{addresses[key]['ip']}/{addresses[key]['prefix']}", '/network/addresses/' + key)
                for key in ip_roles])

        entity('windows', 'Windows', 'node', 'Windows 호스트', '외부 클라이언트 · WSL IP로 접속', ['/host/windows_ip'], [
            field('설정된 Windows IP', document['host']['windows_ip'], '/host/windows_ip'),
            field('접속할 WSL IP', '실행 시 host_nic에서 조회 · 현재 조회하지 않음', '/host/interface')])
        entity('wsl-client', 'WSL 클라이언트', 'client', '기본 namespace',
               '로컬 클라이언트 접속 경로', ['/network/addresses/snat'], [
                   field('송신 IP', addresses['snat']['ip'], '/network/addresses/snat/ip'),
                   field('시험 대상 DUT IP', addresses['dut_up']['ip'], '/network/addresses/dut_up/ip'),
                   field('대상 DUT', ns, '/nodes/' + target),
                   field('접속 경로', 'WSL 기본 namespace → 상위 링크', '/network/' + target)])
        entity('wsl', 'WSL', 'node', '기본 namespace', '라우팅 · DNAT/SNAT', ['/network'], [
            field('SNAT', addresses['snat']['ip'] + ' · 비등록 프로브는 제외', '/network/addresses/snat', '/network/addresses/probe'),
            field('DNAT 목적지', addresses['dut_up']['ip'], '/network/addresses/dut_up')])
        entity('host', document['host']['interface'], 'port', '기본 namespace', 'Windows 진입 NIC', ['/host/interface'], [
            field('설정된 IP/마스크', '동적 조회값 · 현재 조회하지 않음', '/host/interface')])
        nic = network['qnx'] if qnx else network['linux']
        router_name = nic['up']['tap'] if qnx else nic['router']
        peer_name = nic['down']['tap'] if qnx else nic['peer']
        port('router', router_name, '기본 namespace',
             'WSL TAP · QEMU 직접 연결 · SNAT / 비등록 프로브' if qnx else 'DUT 상위 직결 veth · SNAT / 비등록 프로브',
             ['snat', 'probe'], '/network/qnx/up/tap' if qnx else '/network/linux/router')
        node = entity('dut', ns, 'node', ns, 'QNX · QEMU 게스트 OS' if qnx else 'Linux namespace', ['/nodes/' + target], [
            field('노드 방식', 'QEMU 게스트 OS · 별도 QNX 커널' if qnx else 'namespace 프로세스 · WSL 커널 공유', '/nodes/' + target),
            field('실행 공간', 'QEMU 가상 머신 내부의 QNX 게스트 OS' if qnx else f'WSL과 같은 Linux 커널 / namespace {ns}', '/nodes/' + target),
            field('연결 방식', 'TAP · QEMU 가상 NIC 연결' if qnx else 'veth · namespace 직접 연결', '/network/' + target)])
        if qnx:
            node['fields'].append(field('QEMU 설정', f"CPU={document['execution']['qnx']['cpus']} RAM={document['execution']['qnx']['memory_mb']} MiB", '/execution/qnx'))
        entity('peer', peer, 'node', peer, '하위 Linux namespace', ['/nodes/peer'])
        port('peer-port', peer_name, peer, 'Peer TAP · QEMU 직접 연결' if qnx else 'Peer 직결 veth', ['peer'],
             '/network/qnx/down/tap' if qnx else '/network/linux/peer')
        links += [
            {'a': 'windows', 'b': 'host', 'kind': 'Windows → WSL IP (앱 경로)', 'sources': [ref('/host')]},
            {'a': 'host', 'b': 'router', 'kind': 'IP 전달 · DNAT/SNAT (veth peer 아님)', 'sources': [ref('/network/addresses'), ref('/network/nat_prefix')]},
            {'a': 'wsl-client', 'b': 'router', 'kind': 'WSL 클라이언트 → DUT (앱 경로 · eth0 우회)',
             'fields': [field('송신 IP', addresses['snat']['ip'], '/network/addresses/snat/ip'),
                        field('시험 대상 DUT IP', addresses['dut_up']['ip'], '/network/addresses/dut_up/ip'),
                        field('상위 송신 NIC', router_name, '/network/qnx/up/tap' if qnx else '/network/linux/router')],
             'sources': [ref('/network/addresses/snat'), ref('/network/addresses/dut_up')]}]
        for side, address in (('up', 'dut_up'), ('down', 'dut_down')):
            if qnx:
                value = nic[side]
                prefix = '/network/qnx/' + side
                guest = value['nic']
                port(side, guest, ns + ' / QNX 게스트', f"게스트 NIC · 모델 {value['model']}\nQEMU netdev: {value['netdev']}", [address], prefix)
                tap_id = 'router' if side == 'up' else 'peer-port'
                links.append({'a': tap_id, 'b': side, 'kind': 'QEMU TAP 직접 연결', 'label': 'QEMU netdev: ' + value['netdev'],
                              'fields': [field('QEMU netdev', value['netdev'], prefix + '/netdev'),
                                         field('호스트 TAP', value['tap'], prefix + '/tap'),
                                         field('TAP namespace', '기본 namespace' if side == 'up' else peer, prefix + '/tap', '/nodes/peer'),
                                         field('QEMU 실행 namespace', ns, '/nodes/qnx'),
                                         field('FD 전달', ('@UPPER_TAP_FD@' if side == 'up' else '@LOWER_TAP_FD@') + ' · 실행 시 열린 TAP FD', prefix),
                                         field('가상 NIC 모델', value['model'], prefix + '/model'),
                                         field('MAC', value['mac'], prefix + '/mac'),
                                         field('게스트 초기 NIC', 'vmx0' if side == 'up' else 'vmx1', prefix),
                                         field('게스트 NIC', guest, prefix + '/nic')],
                              'sources': [ref(prefix), ref('/nodes/qnx')]})
            else:
                port(side, nic[side], ns, 'Linux DUT 상위 veth' if side == 'up' else 'Linux DUT 하위 veth', [address], '/network/linux/' + side)
        if not qnx:
            links += [{'a': 'router', 'b': 'up', 'kind': 'veth', 'sources': [ref('/network/linux')]},
                      {'a': 'down', 'b': 'peer-port', 'kind': 'veth', 'sources': [ref('/network/linux')]}]
        for item in entities:
            item['fields'] += [field('UDP 서비스 포트', network['udp_port'], '/network/udp_port'),
                               field('TCP 서비스 포트', network['tcp_port'], '/network/tcp_port'),
                               field('UDP 방송 목적지', network['broadcast_ip'], '/network/broadcast_ip')]
            if item['kind'] == 'node':
                for child in entities:
                    if child['kind'] == 'port' and (child['namespace'] == item['namespace'] or
                                                   (item['id'] == 'dut' and child['namespace'].startswith(ns + ' /'))):
                        item['fields'] += [dict(value, label=child['name'] + ' · ' + child['role'])
                                           for value in child['fields'] if value['label'] == '설정된 IP/마스크']
        views[target] = {'entities': entities, 'links': links}
    encoded = json.dumps(document, ensure_ascii=False, sort_keys=True).encode()
    return {'root': str(path), 'read_at': datetime.now(timezone.utc).isoformat(), 'state': '조회하지 않음',
            'document': document, 'views': views,
            'sources': [{'file': path.name, 'sha256': sha256(encoded).hexdigest()}],
            'notes': ['환경 정의 파일의 구성입니다. 실제 인터페이스·프로세스·통신 상태는 조회하지 않음.',
                      'QNX 게스트 NIC와 실제 통신은 별도 검증이 필요합니다.']}
