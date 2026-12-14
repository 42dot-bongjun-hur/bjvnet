"""Render inspectable Bash network start, read-only check and stop commands."""
from ipaddress import IPv4Interface
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import os

from .config import TEMPLATE, _environment_json, load_environment, shell_values, validate_environment
from .graph import plan_network
from .internal.check import configuration_digest
from .internal.qnx_vm import _qemu_network_options
PACKAGE = Path(__file__).resolve().parent
_PROJECT_MARKER = re.compile(r'^# [^\n]+: project network$', re.MULTILINE)


def _section(name):
    """Render the canonical network template, independent of numbered entries."""
    text = (PACKAGE / 'templates/network.sh').read_text()
    begin, end = '# BEGIN ' + name + '\n', '# END ' + name + '\n'
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError('공통 네트워크 명령 구간 오류: ' + name)
    return text.split(begin, 1)[1].split(end, 1)[0].rstrip()


def _expect(command, reason):
    return command + ' || { printf \'%s\\n\' ' + shlex.quote('NETWORK_CHECK_FAILED · ' + reason) + ' >&2; return 1; }'


def _verify_ports(scopes, namespaces=()):
    lines = ['# Verify actual link flags and addresses before reporting ready.']
    for namespace in dict.fromkeys([*namespaces, *(scope[0] for scope in scopes)]):
        if namespace:
            command = "ip netns list | awk '{print $1}' | grep -Fx -- " + shlex.quote(namespace) + ' >/dev/null'
            lines.append(_expect(command, 'namespace 없음 또는 조회 불가: ' + namespace))
    for namespace, interface, addresses in scopes:
        prefix = ['ip', *(['-n', namespace] if namespace else [])]
        link = shlex.join([*prefix, '-o', 'link', 'show', 'dev', interface])
        addr = shlex.join([*prefix, '-o', '-4', 'addr', 'show', 'dev', interface])
        name = (namespace or 'host') + '/' + interface
        lines.append(_expect(link + " | grep -Eq '<([^>]*,)?UP(,[^>]*)?>'", '인터페이스 없음·DOWN 또는 조회 불가: ' + name))
        for address in addresses:
            lines.append(_expect(addr + ' | grep -F -- ' + shlex.quote('inet ' + str(IPv4Interface(address)) + ' ') + ' >/dev/null',
                                 'IPv4/prefix 불일치: ' + name + ' · ' + address))
        lines.append(_expect(shlex.join([*prefix, '-br', 'addr', 'show', 'dev', interface]), '인터페이스 조회 실패: ' + name))
    return '\n'.join(lines)


def _routed_network(document, source, target):
    select = _section('NETWORK_SELECT')
    preflight = _section('NETWORK_PREFLIGHT')
    apply = _section('NETWORK_APPLY')
    apply = apply.replace('# CONFIGURATION_SNAPSHOT',
                          'cat > "$run_dir/environment.json" <<\'BJVNET_DEFINITION\'\n'
                          + json.dumps(document, ensure_ascii=False, indent=2)
                          + '\nBJVNET_DEFINITION')
    ownership = _section('NETWORK_OWNERSHIP')
    release = _section('NETWORK_RELEASE')
    used = set(re.findall(r'\$\{?(LAB_[A-Z0-9_]+)', '\n'.join((select, preflight, apply, ownership, release))))
    values = shell_values(document, source.parent)
    settings = '\n'.join(key + '=' + shlex.quote(value) for key, value in sorted(values.items()) if key in used)
    settings += '\n' + select + '\n'
    network, addresses = document['network'], document['network']['addresses']
    upper = network['linux']['router'] if target == 'linux' else network['qnx']['up']['tap']
    lower = network['linux']['peer'] if target == 'linux' else network['qnx']['down']['tap']
    scopes = [('', document['host']['interface'], []),
              ('', upper, ['{ip}/{prefix}'.format(**addresses[role]) for role in ('snat', 'probe')]),
              (document['nodes']['peer'], lower, ['{ip}/{prefix}'.format(**addresses['peer'])])]
    if target == 'linux':
        scopes += [(document['nodes']['linux'], network['linux'][port], ['{ip}/{prefix}'.format(**addresses[role])])
                   for port, role in (('up', 'dut_up'), ('down', 'dut_down'))]
    verify = _verify_ports(scopes, [document['nodes'][target]])
    verify += '\n' + _expect(_section('NETWORK_HOST_ADDRESS'), '호스트 IPv4 조회 불가: ' + document['host']['interface'])
    verify += '\n' + _expect('[[ -n $host_ip && $host_ip != *$\'\\n\'* ]]', '호스트 NIC의 IPv4 하나가 필요합니다')
    verify += '\n' + _expect('ip -4 route get "$windows_ip" | grep -E -- '
                              + shlex.quote(r'(^|[[:space:]])dev ' + re.escape(document['host']['interface']) + r'([[:space:]]|$)') + ' >/dev/null',
                              '외부 클라이언트 경로 불일치: ' + document['host']['windows_ip'])
    routes = [('', addresses['dut_up']['ip'], upper, addresses['snat']['ip']),
              ('', network['broadcast_ip'], upper, addresses['snat']['ip']),
              (document['nodes']['peer'], network['broadcast_ip'], lower, addresses['peer']['ip'])]
    if target == 'linux':
        routes += [(document['nodes']['linux'], addresses[role]['ip'], network['linux']['up'], None) for role in ('snat', 'probe')]
    for namespace, address, interface, source_ip in routes:
        command = shlex.join(['ip', *(['-n', namespace] if namespace else []), '-4', 'route', 'show', 'exact', address + '/32'])
        for key, value in [('dev', interface), *([('src', source_ip)] if source_ip else [])]:
            command += ' | grep -E -- ' + shlex.quote(r'(^|[[:space:]])' + key + ' ' + re.escape(value) + r'([[:space:]]|$)')
        verify += '\n' + _expect(command + ' >/dev/null', '경로 불일치: ' + (namespace or 'host') + ' ' + address + '/32 → ' + interface)
    for interface in (document['host']['interface'], upper):
        verify += '\n' + _expect('[[ $(cat ' + shlex.quote('/proc/sys/net/ipv4/conf/' + interface + '/forwarding') + ') == 1 ]]',
                                  'IPv4 forwarding 꺼짐: ' + interface)
    # Derive read-only rule checks from the canonical creation commands.
    for line in _section('NETWORK_APPLY').splitlines():
        if line.startswith('iptables ') and re.search(r' -(?:A|I) ', line):
            command = re.sub(r' -(?:A|I) (\S+)(?: 1(?= |$))?', r' -C \1', line, count=1)
            chain = re.search(r' -C (\S+)', command)[1].replace('${LAB_NAT_PREFIX}', network['nat_prefix'])
            verify += '\n' + _expect(command, '필수 NAT/전달 규칙 없음 또는 조회 불가: ' + chain)
    return {'settings': settings, 'preflight': 'command -v iptables >/dev/null\n' + preflight,
            'apply': apply, 'verify': verify, 'release': ownership + '\n' + release}


def _graph(document):
    plan = plan_network(document)
    preflight, apply, checks, remove, delete = [], [], [], [], []
    for id, node in document['nodes'].items():
        if node['kind'] != 'namespace':
            continue
        namespace = node['namespace']
        path = shlex.quote('/run/netns/' + namespace)
        preflight.append(f'[[ ! -e {path} ]] || {{ echo ' + shlex.quote('기존 namespace: ' + namespace) + ' >&2; exit 1; }')
        checks.append(f'if [[ -e {path} ]]; then\n    [[ -f "$lab/{id}.id" && $(stat -Lc \'%d:%i\' {path}) == "$(cat "$lab/{id}.id")" ]] || {{ echo \'namespace 소유 기록 불일치\' >&2; exit 1; }}\n    [[ -z $(ip netns pids {shlex.quote(namespace)}) ]] || {{ echo \'namespace 프로세스를 먼저 종료하세요\' >&2; exit 1; }}\nfi')
        delete.append(f'if [[ -e {path} ]]; then ip netns del {shlex.quote(namespace)}; fi\nrm -f "$lab/{id}.id"')
    for id, port in document['ports'].items():
        if document['nodes'][port['node']]['kind'] == 'host':
            command = shlex.join(['ip', 'link', 'show', 'dev', port['name']])
            preflight.append(f'if {command} >/dev/null 2>&1; then echo \'기존 호스트 포트와 충돌합니다\' >&2; exit 1; fi')
            for address in port['addresses']:
                preflight.append("ip -o -4 addr show | awk '{print $4}' | "
                                 + 'python3 "$support_dir/check.py" host-address ' + shlex.quote(address))
    for operation in plan['operations']:
        apply.append(shlex.join(operation['argv']))
        if operation['kind'] == 'node':
            id = operation['id']
            path = shlex.quote('/run/netns/' + document['nodes'][id]['namespace'])
            apply.append(f'stat -Lc \'%d:%i\' {path} > "$lab/{id}.id"')
        elif operation['kind'] == 'link':
            for end in ('a', 'b'):
                id = document['links'][operation['id']][end]
                port = document['ports'][id]
                namespace = document['nodes'][port['node']]['namespace']
                command = shlex.join(['ip', *(['-n', namespace] if namespace else []), '-o', 'link', 'show', 'dev', port['name']])
                apply += [f'index=$({command})', f'printf \'%s\\n\' "${{index%%:*}}" > "$lab/{id}.ifindex"']
    for id, link in document['links'].items():
        endpoints = []
        for end in ('a', 'b'):
            port_id = link[end]
            port = document['ports'][port_id]
            namespace = document['nodes'][port['node']]['namespace']
            prefix = ['ip', *(['-n', namespace] if namespace else [])]
            show = shlex.join([*prefix, '-o', 'link', 'show', 'dev', port['name']])
            checks.append(f'if index=$({show} 2>/dev/null); then\n    [[ -f "$lab/{port_id}.ifindex" && ${{index%%:*}} == "$(cat "$lab/{port_id}.ifindex")" ]] || {{ echo \'포트 소유 기록 불일치\' >&2; exit 1; }}\nfi')
            endpoints.append((show, shlex.join([*prefix, 'link', 'del', 'dev', port['name']])))
        remove.append(f'if {endpoints[0][0]} >/dev/null 2>&1; then {endpoints[0][1]};\nelif {endpoints[1][0]} >/dev/null 2>&1; then {endpoints[1][1]}; fi')
        remove.append(f'rm -f "$lab/{link["a"]}.ifindex" "$lab/{link["b"]}.ifindex"')
    scopes = [(document['nodes'][port['node']]['namespace'], port['name'], port['addresses']) for port in document['ports'].values()]
    return {'settings': '', 'preflight': '\n'.join(preflight), 'apply': '\n'.join(apply),
            'verify': _verify_ports(scopes, [node['namespace'] for node in document['nodes'].values()]),
            'release': '\n'.join([*checks, *remove, *reversed(delete)])}


def _qemu_options(document, base, state, network_options=()):
    values = shell_values(document, base)
    execution = document['execution']['qnx']
    state = Path(state)
    command = [execution['emulator'], '-name', document['nodes']['qnx'], '-accel', execution['accel'],
               '-smp', str(execution['cpus']), '-m', str(execution['memory_mb']), '-display', 'none', '-no-reboot',
               '-kernel', values['LAB_QNX_KERNEL'], '-drive', f"file={values['LAB_QNX_DISK']},if=ide"]
    run = state / 'current-run'
    run_dir = Path(run.read_text().strip()) if run.exists() else state / '<run>'
    return [*command, *network_options, '-monitor', f'unix:{state}/monitor.sock,server=on,wait=off',
                      '-chardev', f'socket,id=console,path={state}/console.sock,server=on,wait=off,logfile={run_dir}/console.log',
                      '-serial', 'chardev:console', '-daemonize', '-pidfile', str(state / 'vm.pid')]


def qemu_command(document, base, state):
    # Keep the tool CLI's reference output. The bundle launcher supplies real FDs.
    ports = document['network']['qnx']
    return _qemu_options(document, base, state, _qemu_network_options(
        (ports['up'], ports['down']), ('@UPPER_TAP_FD@', '@LOWER_TAP_FD@')))


def guest_network(document):
    """Render NIC/address setup for a prepared QNX vmxnet3 guest."""
    validate_environment(document)
    if document['schema_version'] != 1 or any(
            port['model'] != 'vmxnet3' for port in document['network']['qnx'].values()):
        raise ValueError('게스트 설정 생성은 v1 vmxnet3 매핑을 지원합니다')
    values = shell_values(document, Path.cwd())
    lines = ['#!/bin/sh', '# Generated guest network settings. Run after NIC drivers are ready.', 'set -eu']
    for side, initial, address in (('up', 'vmx0', 'DUT'), ('down', 'vmx1', 'DUT_PEER')):
        nic = document['network']['qnx'][side]['nic']
        if nic != initial:
            lines += [f'if ! ifconfig {shlex.quote(nic)} >/dev/null 2>&1; then',
                      '    ' + shlex.join(['ifconfig', initial, 'name', nic]), 'fi']
        lines.append(shlex.join(['ifconfig', nic, 'inet', values['LAB_' + address + '_IP'],
                                 'netmask', values['LAB_' + address + '_NETMASK'], 'up']))
    for role in ('SNAT', 'PROBE'):
        lines.append(shlex.join(['route', 'add', '-host', values['LAB_' + role + '_IP'],
                                 '-iface', document['network']['qnx']['up']['nic']]))
    lines += ['ifconfig -a', 'netstat -rn', 'echo GUEST_NETWORK_CONFIGURED']
    return '\n'.join(lines) + '\n'


def _qemu(document):
    qemu = _qemu_options(document, Path('/@PROJECT@'), Path('/@STATE@'))
    emulator = document['execution']['qnx']['emulator']
    if '/' in emulator and not Path(emulator).is_absolute():
        qemu[0] = '@PROJECT@/' + emulator
    command = ['python3', '@STATE@/support/qnx_vm.py', '--', *qemu]
    arguments = []
    for argument in command:
        argument = argument.replace('/@STATE@/<run>', '@RUN@').replace('/@STATE@', '@STATE@').replace('/@PROJECT@', '@PROJECT@')
        pieces = re.split(r'(@STATE@|@RUN@|@PROJECT@)', argument)
        arguments.append(''.join('"$lab"' if piece == '@STATE@' else '"$run_dir"' if piece == '@RUN@' else '"$project_dir"' if piece == '@PROJECT@' else shlex.quote(piece) for piece in pieces if piece))
    output = ['# QEMU configuration / command reference. This array is only printed.', 'qemu_command=(',
              *('    ' + argument for argument in arguments), ')',
              "echo 'QNX_HOST_READY · 게스트 NIC는 VM 미기동으로 미검증입니다.'",
              "echo 'QEMU 참고 명령입니다. 기존 이미지가 서버를 자동 실행할 수 있습니다.'",
              'printf \'%q \' sudo -- "${qemu_command[@]}"', "printf '\\n'"]
    if all(port['model'] == 'vmxnet3' for port in document['network']['qnx'].values()):
        output.insert(0, 'echo "QNX 게스트 설정: $lab/support/guest-network.sh (NIC 드라이버 준비 후 게스트에서 실행)"')
    return '\n'.join(output)


def _write(path, text, mode):
    fd, pending = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(pending, mode)
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


def _endpoint_node(namespace, ports, version):
    if version == 1:
        location = {'namespace': namespace}
    elif namespace:
        location = {'location': 'linux_namespace', 'namespace': namespace}
    else:
        location = {'location': 'qnx_guest' if namespace is None else 'host'}
    if version == 3:
        return {**location, 'ports': ports}
    return {**location, 'interfaces': {port['name']: port['addresses'] for port in ports.values()}}


def _routed_endpoints(document, target, version):
    network = document['network']
    ports = network[target]
    addresses = network['addresses']
    if target == 'linux':
        upper, lower, dut_up, dut_down = (ports[key] for key in ('router', 'peer', 'up', 'down'))
        namespace = document['nodes']['linux']
    else:
        upper, lower = (ports[side]['tap'] for side in ('up', 'down'))
        dut_up, dut_down = (ports[side]['nic'] for side in ('up', 'down'))
        namespace = None

    def port(name, address):
        return {'name': name, 'addresses': [addresses[address]['ip']]}

    data = {'nodes': {
        'host': _endpoint_node('', {'router': port(upper, 'snat')}, version),
        'dut': _endpoint_node(namespace, {'up': port(dut_up, 'dut_up'), 'down': port(dut_down, 'dut_down')}, version),
        'peer': _endpoint_node(document['nodes']['peer'], {'peer-port': port(lower, 'peer')}, version),
    }, 'forwarded_ports': {'tcp': network['tcp_port'], 'udp': network['udp_port']}}
    if target == 'qnx' and version == 3:
        data['vm'] = {
            'namespace': document['nodes']['qnx'],
            'links': {
                side: {
                    'tap': {'node': node_id, 'port': port_id},
                    'guest': {'node': 'dut', 'port': side},
                    **{key: ports[side][key] for key in ('netdev', 'model', 'mac')},
                }
                for side, node_id, port_id in (('up', 'host', 'router'), ('down', 'peer', 'peer-port'))
            },
        }
    return data


def _project_endpoints(document):
    output = document.get('endpoint_output', {'target': 'all', 'version': 1})
    version = output['version']
    data = {
        '_note': ('자동 생성한 접속 정보입니다. environment.json을 수정한 뒤 GUI에서 저장하면 '
                  '이 파일과 network.sh, network-support/가 함께 갱신됩니다. 이 파일은 읽기 전용으로 사용하세요.'),
        'format': f'bjvnet-endpoints-v{version}',
    }
    if document['schema_version'] == 2:
        ports = {key: {} for key in document['nodes']}
        for port_id, port in document['ports'].items():
            ports[port['node']][port_id] = {'name': port['name'], 'addresses': [
                str(IPv4Interface(address).ip) for address in port['addresses']
            ]}
        data['linux'] = {'nodes': {
            node_id: _endpoint_node(node['namespace'], ports[node_id], version)
            for node_id, node in document['nodes'].items()
        }}
    else:
        targets = ('linux', 'qnx') if output['target'] == 'all' else (output['target'],)
        for target in targets:
            data[target] = _routed_endpoints(document, target, version)
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def _render_network(document, source, target, destination, *, endpoints=None):
    validate_environment(document)
    project = endpoints is not None
    if target not in ('linux', 'qnx') or (document['schema_version'] == 2 and target != 'linux'):
        raise ValueError('이 정의에서 지원하지 않는 네트워크 대상입니다')
    unavailable = ''
    if document['schema_version'] == 2:
        try:
            sections = _graph(document)
        except ValueError as exc:
            if not project:
                raise
            unavailable = 'if [[ $action != stop ]]; then printf \'%s\\n\' ' + shlex.quote(str(exc)) + ' >&2; exit 1; fi'
            sections = dict.fromkeys(('settings', 'preflight', 'apply', 'verify', 'release'), '')
    else:
        sections = _routed_network(document, source, target)
        sections['verify'] = ('if [[ $target == linux ]]; then\n'
                              + _routed_network(document, source, 'linux')['verify'] + '\nelse\n'
                              + _routed_network(document, source, 'qnx')['verify'] + '\nfi')
    support = {'check.py': (PACKAGE / 'internal/check.py').read_text()}
    check = sections['verify']
    sections['verify'] = 'check_network'
    if document.get('udp_relays'):
        support['udp_relay.py'] = (PACKAGE / 'internal/udp_relay.py').read_text()
        support['udp-relays.json'] = json.dumps(document['udp_relays'], ensure_ascii=False, indent=2) + '\n'
        sections['verify'] += '\npython3 "$support_dir/udp_relay.py" start "$lab/udp-relays" "$target"'
        sections['release'] = 'python3 "$lab/support/udp_relay.py" stop "$lab/udp-relays"\n' + sections['release']
    qemu = ''
    if document['schema_version'] == 1:
        support['qnx_vm.py'] = (PACKAGE / 'internal/qnx_vm.py').read_text()
        qnx = _routed_endpoints(document, 'qnx', 3)
        support['qnx-network.json'] = json.dumps({key: qnx[key] for key in ('nodes', 'vm')}, indent=2) + '\n'
        if all(port['model'] == 'vmxnet3' for port in document['network']['qnx'].values()):
            support['guest-network.sh'] = guest_network(document)
        qemu = 'if [[ $target == qnx ]]; then\n' + _qemu(document) + '\nfi'
    support['.bjvnet-generated'] = json.dumps({'generator': 'bjvnet', 'files': sorted(support)}, indent=2) + '\n'
    configuration = '    python3 "$support_dir/check.py" configuration "$project_dir"/' \
                    + shlex.quote(source.name) + ' ' + configuration_digest(document)
    start_configuration = ''
    if project:
        configuration = '\n'.join((
            '    check_support_file endpoints.json ' + sha256(endpoints.encode()).hexdigest() + ' "$project_dir"',
            '    if [[ -e $project_dir/environment.json || -L $project_dir/environment.json ]]; then',
            '    ' + configuration,
            '    fi',
        ))
        start_configuration = configuration
    values = {name.upper(): content for name, content in sections.items()}
    values.update(DEFAULT_TARGET=target, TARGETS='linux' if document['schema_version'] == 2 else 'linux|qnx',
                  STATE_NAME=shlex.quote('.' + destination.stem + '.state'),
                  PROJECT_DIRECTORY=shlex.quote(os.path.relpath(source.parent, destination.parent)),
                  SUPPORT_DIRECTORY=shlex.quote(destination.stem + '-support'),
                  SUPPORT_FILES=shlex.join(list(support)),
                  SUPPORT_CHECKS='\n'.join('    check_support_file ' + shlex.quote(name) + ' '
                                           + sha256(content.encode()).hexdigest() for name, content in support.items()),
                  CONFIGURATION_CHECK=start_configuration, UNAVAILABLE=unavailable, QEMU=qemu, CHECK=check,
                  CHECK_SUPPORT='    check_support_file check.py ' + sha256(support['check.py'].encode()).hexdigest(),
                  CHECK_CONFIGURATION=configuration)
    template = (PACKAGE / 'templates/network-script.sh').read_text()
    # One substitution pass leaves user values containing template-like text intact.
    text = re.sub(r'__([A-Z_]+)__', lambda match: values[match[1]], template)
    if project:
        text = text.replace('# Generated by', '# bjvnet: project network\n# Generated by', 1)
    return text, support


def _publish(parent, files, support_name):
    """Publish a generated bundle, restoring every changed file on failure."""
    support = parent / support_name
    marker = support / '.bjvnet-generated'
    known = {'check.py', 'qnx_vm.py', 'qnx-network.json', 'guest-network.sh', 'udp_relay.py', 'udp-relays.json'}
    previous = set()
    if support.is_symlink() or (support.exists() and not support.is_dir()):
        raise FileExistsError('기존 보조 경로를 변경하지 않습니다: ' + str(support))
    if support.exists():
        try:
            if marker.is_symlink():
                raise ValueError('symbolic link')
            record = json.loads(marker.read_text())
            owned = record['files']
            if (record['generator'] != 'bjvnet' or not isinstance(owned, list)
                    or any(not isinstance(name, str) or name not in known for name in owned)):
                raise ValueError('unmanaged support files')
            previous = set(owned)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise FileExistsError('기존 보조 폴더는 bjVNet 생성물이 아닙니다: ' + str(support)) from exc
    for name in sorted(known):
        relative = Path(support_name) / name
        current = parent / relative
        if name not in previous and (current.exists() or current.is_symlink()):
            raise FileExistsError('직접 작성한 보조 파일을 변경하지 않습니다: ' + str(current))
        if name in previous and relative not in files:
            files[relative] = None
    for relative in files:
        current = parent / relative
        if current.is_symlink() or (current.exists() and not current.is_file()):
            raise FileExistsError('일반 파일만 갱신할 수 있습니다: ' + str(current))
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.bjvnet-', dir=parent) as folder:
        pending = Path(folder)
        backups = pending / 'backups'
        for relative, value in files.items():
            if value is not None:
                (pending / relative).parent.mkdir(parents=True, exist_ok=True)
                _write(pending / relative, *value)
            if (parent / relative).exists():
                (backups / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(parent / relative, backups / relative)
        replaced, created = [], []
        try:
            for relative, value in files.items():
                current = parent / relative
                if not current.parent.exists():
                    current.parent.mkdir()
                    created.append(current.parent)
                if value is None:
                    current.unlink(missing_ok=True)
                else:
                    os.replace(pending / relative, current)
                replaced.append(relative)
        except BaseException:
            for relative in reversed(replaced):
                current, backup = parent / relative, backups / relative
                if backup.exists():
                    os.replace(backup, current)
                else:
                    current.unlink(missing_ok=True)
            for directory in reversed(created):
                directory.rmdir()
            raise


def export_network_script(document, source, target, destination):
    source = Path(source).resolve()
    destination = Path(destination).expanduser()
    destination = destination.parent.resolve() / destination.name
    if source == destination or destination.suffix != '.sh':
        raise ValueError('환경 JSON과 다른 .sh 파일을 선택하세요')
    text, support = _render_network(document, source, target, destination)
    name = destination.stem + '-support'
    files = {Path(name) / key: (value, 0o644) for key, value in support.items()}
    files[Path(destination.name)] = (text, 0o755)
    _publish(destination.parent, files, name)
    return destination


def save_project(path, document=None, *, overwrite=False):
    """Save the editable JSON and all generated files, preserving existing guides."""
    path = Path(path).expanduser()
    path = path.parent.resolve() / path.name
    if path.name != 'environment.json':
        raise ValueError('프로젝트 설정 파일 이름은 environment.json입니다')
    script, guide = path.with_name('network.sh'), path.with_name('ENVIRONMENT.md')
    endpoints_path = path.with_name('endpoints.json')
    editor = path.with_name('edit-network.sh')
    if not overwrite and (any(item.exists() for item in (script, endpoints_path, guide, editor))
                          or (path.exists() and document is not None)):
        raise FileExistsError('기존 프로젝트 파일은 덮어쓰지 않습니다. GUI의 파일 열기로 기존 environment.json을 여세요')
    if script.is_symlink() or (script.exists() and not _PROJECT_MARKER.search(script.read_text()[:200])):
        raise FileExistsError('기존 network.sh는 bjVNet 생성물이 아닙니다. 다른 폴더에 프로젝트를 저장하세요')
    if editor.is_symlink() or (editor.exists() and (
            not editor.is_file() or '# bjvnet: project editor' not in editor.read_text()[:200].splitlines())):
        raise FileExistsError('기존 edit-network.sh는 bjVNet 생성물이 아닙니다. 기존 파일 이름을 변경한 뒤 저장하세요')
    if endpoints_path.is_symlink():
        raise FileExistsError('endpoints.json의 심볼릭 링크는 갱신하지 않습니다')
    if endpoints_path.exists():
        try:
            if json.loads(endpoints_path.read_text())['format'] not in (
                    'bjvnet-endpoints-v1', 'bjvnet-endpoints-v2', 'bjvnet-endpoints-v3'):
                raise ValueError('unknown endpoint format')
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise FileExistsError('기존 endpoints.json은 bjVNet 생성물이 아닙니다') from exc
    document = document if document is not None else load_environment(path if path.exists() else TEMPLATE)
    validate_environment(document)
    endpoints = _project_endpoints(document)
    text, support = _render_network(document, path, 'linux', script, endpoints=endpoints)
    files = {}
    if overwrite or not path.exists():
        files[Path(path.name)] = (_environment_json(document), 0o600)
    files.update({Path('network-support') / key: (value, 0o644) for key, value in support.items()})
    if not guide.exists():
        files[Path(guide.name)] = ((PACKAGE / 'templates/ENVIRONMENT.md').read_text(), 0o644)
    files[Path(editor.name)] = ((PACKAGE / 'templates/edit-network.sh').read_text(), 0o755)
    files[Path(script.name)] = (text, 0o755)
    files[Path(endpoints_path.name)] = (endpoints, 0o644)
    _publish(path.parent, files, 'network-support')
    return [path, script, endpoints_path, guide, path.with_name('network-support'), editor]
