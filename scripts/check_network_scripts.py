"""Verify generated scripts inside disposable Linux namespaces."""
import argparse
import fcntl
from datetime import datetime, timezone
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import shutil
import signal
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from bjvnet.config import load_environment, save_environment


def inside(output, outer):
    current = {name: os.readlink('/proc/self/ns/' + name) for name in outer}
    assert os.getpid() == 1 and all(current[name] != value for name, value in outer.items())
    for command in (['mount', '--make-rprivate', '/'], ['mount', '-t', 'tmpfs', 'tmpfs', '/run'],
                    ['mount', '-t', 'sysfs', 'sysfs', '/sys']):
        subprocess.run(command, check=True)
    Path('/run/netns').mkdir()
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication
    from bjvnet.gui.app import MainWindow
    application = QApplication([])
    font = Path('/mnt/c/Windows/Fonts/malgun.ttf')
    if font.is_file():
        QFontDatabase.addApplicationFont(str(font))
        application.setFont(QFont('Malgun Gothic', 10))

    def run(*argv, check=True):
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        print(shlex.join(argv) + '\n' + result.stdout + result.stderr, flush=True)
        if check:
            assert result.returncode == 0, result.stderr + result.stdout
        return result

    def runtime_dir(script):
        return Path('/run/bjvnet') / sha256(os.fsencode(script.resolve())).hexdigest()[:32]

    def clean():
        assert json.loads(run('ip', '-j', 'netns', 'list').stdout) == []
        assert {row['ifname'] for row in json.loads(run('ip', '-j', 'link').stdout)} <= {'lo', 'eth0'}

    def query(window):
        deadline = time.monotonic() + 15
        while not window.shell.can_execute:
            application.processEvents()
            assert time.monotonic() < deadline
            time.sleep(.01)
        window.status_button.click()
        while window.status_query.pending or not window.shell.can_execute:
            application.processEvents()
            assert time.monotonic() < deadline, window.runtime_output.toPlainText()
            time.sleep(.01)
        application.processEvents()
        assert window.observation is not None, window.runtime_output.toPlainText()
        return window.observation['observation']['resources']

    def echo_check(namespace, bind_ip, checks, label, example='linux-veth'):
        log_path = output / ('echo-' + label + '.log')
        prefix = ['ip', 'netns', 'exec', namespace] if namespace else []
        with log_path.open('w') as log:
            binary = str(output / ('echo-' + example))
            server = subprocess.Popen([*prefix, binary, 'server', bind_ip, '7000'], stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 5
                while 'ECHO_READY' not in log_path.read_text():
                    assert server.poll() is None and time.monotonic() < deadline, log_path.read_text()
                    time.sleep(.02)
                for client_namespace, destination in checks:
                    client = ['ip', 'netns', 'exec', client_namespace] if client_namespace else []
                    result = run(*client, binary, 'check', destination, '7000', 'network echo check')
                    assert 'ECHO_OK tcp+udp' in result.stdout
            finally:
                server.send_signal(signal.SIGTERM)
                server.wait(timeout=5)
            assert server.returncode == 0 and 'ECHO_STOPPED' in log_path.read_text(), log_path.read_text()

    report = {'isolated': current, 'cases': [], 'passed': False}

    # A standalone project owns its relay processes; no GUI or installed package
    # is present in the generated support folder.
    from bjvnet.network_script import save_project
    from bjvnet.internal.udp_relay import _process
    relay_folder = output / 'udp-relay'
    relay_folder.mkdir()
    relay_path = relay_folder / 'environment.json'
    relay_document = {
        'schema_version': 2, 'name': 'UDP broadcast copies',
        'nodes': {name: {'name': name, 'kind': 'namespace', 'namespace': 'relay-' + name} for name in ('a', 'r', 'b')},
        'ports': {id: {'node': node, 'name': interface, 'addresses': [address]} for id, node, interface, address in
                  (('a-port', 'a', 'net0', '198.19.0.2/30'), ('r-in', 'r', 'rx', '198.19.0.1/30'),
                   ('r-out', 'r', 'out', '198.19.1.1/30'), ('b-port', 'b', 'net0', '198.19.1.2/30'))},
        'links': {'upper': {'kind': 'veth', 'a': 'a-port', 'b': 'r-in'},
                  'lower': {'kind': 'veth', 'a': 'r-out', 'b': 'b-port'}}, 'layout': {},
        'udp_relays': [{'target': 'linux', 'namespace': 'relay-r', 'interface': 'rx',
                        'destinations': ['198.19.1.1', '198.19.1.2']}]}
    relay_script = relay_folder / 'network.sh'
    relay_state = runtime_dir(relay_script)
    fixture = str(ROOT / 'tests/fixtures/udp_broadcast.py')
    save_project(relay_path, relay_document)
    run('bash', str(relay_script), 'start')
    record_path = relay_state / 'udp-relays/0.json'
    original_record = record_path.read_text()
    assert _process(json.loads(original_record)['pid']) is not None
    try:
        run('ip', '-n', 'relay-a', 'route', 'add', '198.19.1.0/30', 'via', '198.19.0.1')
        run('ip', '-n', 'relay-b', 'route', 'add', '198.19.0.0/30', 'via', '198.19.1.1')
        run('ip', 'netns', 'exec', 'relay-r', 'sysctl', '-qw', 'net.ipv4.ip_forward=1')
        receivers = []
        try:
            for name, address, reply in (('r', '198.19.1.1', False), ('b', '198.19.1.2', True)):
                received = relay_folder / (name + '.json')
                receiver = subprocess.Popen(['ip', 'netns', 'exec', 'relay-' + name, sys.executable, fixture,
                                             'receive', '--address', address, '--output', str(received), *(['--reply'] if reply else [])])
                receivers.append(receiver)
                deadline = time.monotonic() + 5
                while not received.with_suffix('.ready').exists():
                    assert receiver.poll() is None and time.monotonic() < deadline
                    time.sleep(.02)
            run('ip', 'netns', 'exec', 'relay-a', sys.executable, fixture, 'send', '--address', '198.19.0.2', '--interface', 'net0', '--reply')
            for name, address, interface, destination in (('a', '198.19.0.2', 'net0', '198.19.0.1'),
                                                         ('r', '198.19.0.1', 'rx', '255.255.255.255'),
                                                         ('b', '198.19.1.2', 'net0', '255.255.255.255')):
                run('ip', 'netns', 'exec', 'relay-' + name, sys.executable, fixture, 'noise', '--address', address,
                    '--interface', interface, '--destination', destination)
            for receiver in receivers:
                assert receiver.wait(timeout=10) == 0
            expected = [(41007, ''), (41019, b'\x00\xffbinary'.hex()), (49199, bytes(range(256)).hex()), (41007, b'again'.hex())]
            for name in ('r', 'b'):
                records = json.loads((relay_folder / (name + '.json')).read_text())
                assert [(row['destination_port'], row['hex']) for row in records] == expected, records
                assert all(row['source'] == ['198.19.0.2', 43210] for row in records), records
        finally:
            for receiver in receivers:
                if receiver.poll() is None:
                    receiver.terminate()
                receiver.wait(timeout=5)
        # An unrelated PID substituted into a record must survive stop.
        unrelated = subprocess.Popen(['sleep', '20'])
        try:
            forged = json.loads(original_record)
            forged.update(pid=unrelated.pid, start_ticks=_process(unrelated.pid)[0])
            record_path.write_text(json.dumps(forged))
            rejected = run('bash', str(relay_script), 'stop', check=False)
            assert rejected.returncode != 0 and unrelated.poll() is None
            assert Path('/run/netns/relay-a').exists()
        finally:
            record_path.write_text(original_record)
            unrelated.kill()
            unrelated.wait(timeout=5)
        # Saving away the feature removes current helpers; frozen copies still stop it.
        changed = json.loads(json.dumps(relay_document))
        changed.pop('udp_relays')
        save_project(relay_path, changed, overwrite=True)
        assert not (relay_folder / 'network-support/udp_relay.py').exists()
        relay_path.write_text('{invalid edited input')
    finally:
        run('bash', str(relay_script), 'stop')
    assert _process(json.loads(original_record)['pid']) is None
    assert not list((relay_state / 'udp-relays').glob('*.json'))
    clean()
    report['cases'].append({'case': 'UDP broadcast: all ports, binary/empty payload, two destinations, preserved sender, ordinary replies, ingress/direction filtering, PID guard and frozen cleanup'})

    # A second relay fails after the first is ready: roll back children and graph.
    broken = json.loads(json.dumps(relay_document))
    broken['udp_relays'].append({'target': 'linux', 'namespace': 'relay-r', 'interface': 'missing0', 'destinations': ['198.19.1.2']})
    save_project(relay_path, broken, overwrite=True)
    failed = run('bash', str(relay_script), 'start', check=False)
    assert failed.returncode != 0 and 'NETWORK_READY' not in failed.stdout
    assert not relay_state.exists()
    assert not list((relay_state / 'udp-relays').glob('*.json'))
    clean()
    report['cases'].append({'case': 'failed relay startup rolls back previously ready relays and network'})

    save_project(relay_path, relay_document, overwrite=True)
    run('bash', str(relay_script), 'start')
    attached = subprocess.Popen(['ip', 'netns', 'exec', 'relay-r', 'sleep', '20'])
    try:
        deadline = time.monotonic() + 5
        while str(attached.pid) not in run('ip', 'netns', 'pids', 'relay-r').stdout.split():
            assert time.monotonic() < deadline
            time.sleep(.02)
        blocked = run('bash', str(relay_script), 'stop', check=False)
        assert blocked.returncode != 0 and attached.poll() is None
        assert Path('/run/netns/relay-r').exists() and (relay_state / 'active').exists()
        assert not list((relay_state / 'udp-relays').glob('*.json'))
    finally:
        attached.kill()
        attached.wait(timeout=5)
        run('bash', str(relay_script), 'stop')
    clean()
    report['cases'].append({'case': 'stop owns only relay children; an attached application blocks network cleanup and survives until retry'})

    # The graph CLI consumes the same relay implementation and its frozen JSON.
    cli_state = relay_folder / 'cli-state'
    options = ['--environment', str(relay_path), '--state-dir', str(cli_state)]
    with (relay_folder / 'cli.log').open('w') as log:
        controller = subprocess.Popen([sys.executable, '-m', 'bjvnet', 'start', *options, '--events'], stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while '"phase": "ready"' not in (relay_folder / 'cli.log').read_text():
                assert controller.poll() is None and time.monotonic() < deadline, (relay_folder / 'cli.log').read_text()
                time.sleep(.02)
            child = json.loads((cli_state / 'udp-relays/0.json').read_text())['pid']
            assert _process(child) is not None
            controller.kill()
            controller.wait(timeout=5)
            relay_path.write_text('{invalid edited input')
            run(sys.executable, '-m', 'bjvnet', 'stop', *options)
            assert _process(child) is None
        finally:
            if controller.poll() is None:
                controller.kill()
                controller.wait(timeout=5)
                run(sys.executable, '-m', 'bjvnet', 'stop', *options)
    clean()
    report['cases'].append({'case': 'graph CLI relay cleanup recovers after controller crash and source corruption'})

    definition = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
    windows = IPv4Address(definition['host']['windows_ip'])
    ingress = next(address for address in IPv4Network(f'{windows}/24', strict=False).hosts() if address != windows)
    run('ip', 'link', 'add', 'eth0', 'type', 'dummy')
    run('ip', 'addr', 'add', f'{ingress}/24', 'dev', 'eth0')
    run('ip', 'link', 'set', 'eth0', 'up')
    initial_forward = Path('/proc/sys/net/ipv4/conf/eth0/forwarding').read_text()

    for kind, target in (('linux-veth', 'linux'), ('linux-qnx-routed', 'linux'), ('linux-qnx-routed', 'qnx')):
        folder = output / (kind + '-' + target)
        folder.mkdir()
        source = folder / 'environment.json'
        document = load_environment(ROOT / 'examples' / kind / 'environment.json')
        if document['schema_version'] == 1:
            document['udp_relays'] = [
                {'target': value, 'namespace': '', 'interface': interface,
                 'destinations': [document['network']['addresses']['snat']['ip'], document['host']['windows_ip']]}
                for value, interface in (('linux', document['network']['linux']['router']),
                                          ('qnx', document['network']['qnx']['up']['tap']))]
        # No server, Peer, VM images or build tree is supplied to the export.
        save_environment(document, source)
        script = folder / 'network export.sh'
        state = runtime_dir(script)
        window = MainWindow(source)
        window.show()
        if target == 'qnx':
            window.change_view('qnx')
        application.processEvents()
        from bjvnet.network_script import export_network_script
        export_network_script(window.snapshot['document'], source, target, script)
        application.processEvents()
        assert script.is_file()
        window.grab().save(str(folder / 'gui.png'))
        inventory = query(window)
        assert all(value['state'] == 'missing' for value in inventory.values() if value.get('expected_kind'))
        assert not (folder / 'build/bjvnet').exists()
        support = script.with_name(script.stem + '-support')
        checker = support / 'check.py'
        checker.rename(support / 'missing-check.py')
        missing = run('bash', str(script), 'start', check=False)
        assert missing.returncode != 0 and '보조 파일' in missing.stderr
        assert not state.exists()
        clean()
        (support / 'missing-check.py').rename(checker)
        original_source = source.read_bytes()
        # An obsolete on-disk marker must not block a fresh boot.
        legacy = folder / '.network export.state'
        legacy.mkdir()
        (legacy / 'active').touch()
        started = run('bash', str(script), 'start')
        assert list(legacy.iterdir()) == [legacy / 'active']
        descriptor = os.open(state, os.O_DIRECTORY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for action in ('start', 'stop'):
                blocked = run('bash', str(script), action, target, check=False)
                assert blocked.returncode and '진행 중' in blocked.stderr
            run('bash', str(script), 'check', target)
        finally:
            os.close(descriptor)
        assert 'NETWORK_READY' in started.stdout
        for helper in support.iterdir():
            assert (state / 'support' / helper.name).read_bytes() == helper.read_bytes()
        inventory = query(window)
        for value in inventory.values():
            if value.get('expected_kind'):
                assert value['state'] == 'present' and value['up'] and value['kind_match'] and value['address_match'], value
        if kind == 'linux-veth':
            assert window.items['left-port'].observed_label == 'UP'
            run('ip', '-n', 'bjvnet-net-a', 'link', 'set', 'net0', 'down')
            assert run('bash', str(script), 'check', target, check=False).returncode == 1
            query(window)
            assert window.items['left-port'].observed_label == 'DOWN'
            run('ip', '-n', 'bjvnet-net-a', 'link', 'set', 'net0', 'up')
            run('ip', '-n', 'bjvnet-net-a', 'addr', 'add', '198.18.0.9/30', 'dev', 'net0')
            query(window)
            assert window.items['left-port'].observed_label == '설정 다름'
            run('ip', '-n', 'bjvnet-net-a', 'addr', 'del', '198.18.0.9/30', 'dev', 'net0')
            query(window)
        elif target == 'qnx':
            assert window.items['router'].observed_label == 'UP'
            assert window.items['up'].observed_label == '게스트 미조회'
            assert window.panels['dut'].observed_label == '호스트 존재'
        window.detail_tabs.setCurrentWidget(window.details)
        window.grab().save(str(folder / 'observed.png'))
        assert source.read_bytes() == original_source
        if kind == 'linux-qnx-routed':
            active = Path((state / 'current-run').read_text().strip())
            assert load_environment(active / 'environment.json') == document
            assert (active / 'project-root').read_text().strip() == str(source.parent)
        observed = {}
        if kind == 'linux-veth':
            scopes = [(document['nodes'][port['node']]['namespace'], port['name'], port['addresses'])
                      for port in document['ports'].values()]
        else:
            network, addresses = document['network'], document['network']['addresses']
            scopes = [('', network['linux']['router'] if target == 'linux' else network['qnx']['up']['tap'],
                       ['{ip}/{prefix}'.format(**addresses[role]) for role in ('snat', 'probe')]),
                      (document['nodes']['peer'], network['linux']['peer'] if target == 'linux' else network['qnx']['down']['tap'],
                       ['{ip}/{prefix}'.format(**addresses['peer'])])]
            if target == 'linux':
                scopes += [(document['nodes']['linux'], network['linux'][side], ['{ip}/{prefix}'.format(**addresses[role])])
                           for side, role in (('up', 'dut_up'), ('down', 'dut_down'))]
        for namespace, interface, expected in scopes:
            rows = json.loads(run('ip', *(['-n', namespace] if namespace else []), '-j', 'addr', 'show', 'dev', interface).stdout)
            actual = sorted(f"{address['local']}/{address['prefixlen']}" for row in rows for address in row['addr_info'] if address['family'] == 'inet')
            assert actual == sorted(expected), (interface, actual, expected)
            assert 'UP' in rows[0]['flags']
            observed[namespace + '/' + interface] = actual
        namespaces = json.loads(run('ip', '-j', 'netns', 'list').stdout)
        for namespace in namespaces:
            assert not run('ip', 'netns', 'pids', namespace['name']).stdout.strip()
        assert not (state / 'vm.pid').exists()
        assert run('bash', str(script), 'start', check=False).returncode != 0
        if kind == 'linux-veth':
            echo_check('bjvnet-net-b', '198.18.0.2', [('bjvnet-net-a', '198.18.0.2')], kind + '-linux')
            manual = subprocess.Popen(['ip', 'netns', 'exec', 'bjvnet-net-a', 'sleep', '60'])
            try:
                deadline = time.monotonic() + 5
                while str(manual.pid) not in subprocess.check_output(['ip', 'netns', 'pids', 'bjvnet-net-a'], text=True).split():
                    assert time.monotonic() < deadline
                    time.sleep(.01)
                assert run('bash', str(script), 'stop', check=False).returncode != 0
                assert manual.poll() is None and Path('/run/netns/bjvnet-net-b').exists()
            finally:
                manual.kill()
                manual.wait(timeout=5)
        elif target == 'linux':
            echo_check(document['nodes']['linux'], '0.0.0.0', [('', document['network']['addresses']['dut_up']['ip']),
                       (document['nodes']['peer'], document['network']['addresses']['dut_down']['ip'])], kind + '-linux', example=kind)
        else:
            assert '미검증' in started.stdout
            command = started.stdout.splitlines()[-1]
            arguments = shlex.split(command)
            assert arguments[:3] == ['sudo', '--', 'python3']
            assert Path(arguments[3]).is_file()
            assert arguments[4] == '--' and '-kernel' in arguments
            assert '-netdev' not in arguments
            mapping = json.loads(Path(arguments[3]).with_name('qnx-network.json').read_text())
            for side in ('up', 'down'):
                link = mapping['vm']['links'][side]
                tap = mapping['nodes'][link['tap']['node']]['ports'][link['tap']['port']]['name']
                assert tap == document['network']['qnx'][side]['tap']
            assert not (state / 'vm.pid').exists()
            # Re-saving a different guest setup cannot change the running bundle's copy.
            from bjvnet.network_script import export_network_script
            saved_guest = (state / 'support/guest-network.sh').read_bytes()
            edited = json.loads(json.dumps(document))
            edited['network']['qnx']['up']['nic'] = 'edited-guest'
            export_network_script(edited, source, target, script)
            assert (support / 'guest-network.sh').read_bytes() != saved_guest
            assert (state / 'support/guest-network.sh').read_bytes() == saved_guest
        # Current bundle loss must not strand resources owned by its frozen definition.
        source.write_text('{bad JSON')
        missing_support = support.with_name(support.name + '-temporarily-missing')
        support.rename(missing_support)
        run('bash', str(script), 'stop')
        assert not state.exists()
        run('bash', str(script), 'stop')
        assert not state.exists()
        missing_support.rename(support)
        source.write_bytes(original_source)
        inventory = query(window)
        assert all(value['state'] == 'missing' for value in inventory.values() if value.get('expected_kind'))
        assert not (folder / 'build/bjvnet').exists()
        window.close()
        if kind == 'linux-veth':
            from bjvnet.network_script import export_network_script
            run('bash', str(script), 'start')
            document['nodes']['left']['namespace'] = 'edited-after-export'
            export_network_script(document, source, target, script)
            assert run('bash', str(script), 'start', check=False).returncode != 0
            assert Path('/run/netns/bjvnet-net-a').exists()
            run('bash', str(script), 'stop')
            assert not Path('/run/netns/bjvnet-net-a').exists()
            run('bash', str(script), 'start')
            assert Path('/run/netns/edited-after-export').exists()
            run('bash', str(script), 'stop')
            # Inject a real partial-start failure; cleanup must return peers/nodes.
            tools = folder / 'tools'
            tools.mkdir()
            ip = tools / 'ip'
            ip.write_text('#!/bin/bash\nif [[ " $* " == *" addr add "* ]]; then exit 42; fi\nexec ' + shlex.quote(shutil.which('ip')) + ' "$@"\n')
            ip.chmod(0o755)
            failed = subprocess.run(['bash', str(script), 'start'], capture_output=True, text=True,
                                    env={**os.environ, 'PATH': str(tools) + ':' + os.environ['PATH']}, timeout=15)
            print(failed.stdout + failed.stderr)
            assert failed.returncode == 42
            assert not state.exists()
        clean()
        assert Path('/proc/sys/net/ipv4/conf/eth0/forwarding').read_text() == initial_forward
        rules = run('iptables-save').stdout
        assert 'BJVNET_LAB' not in rules
        report['cases'].append({'definition': kind, 'target': target, 'observed': observed,
                                'network_did_not_start_apps': True, 'echo': 'passed' if target == 'linux' else 'not_run',
                                'missing_support_rejected': True, 'frozen_support_matches': True,
                                'resaved_guest_keeps_running_copy': 'passed' if target == 'qnx' else 'not_run',
                                'stop_without_current_support': True,
                                'configuration_observation_without_controller': True, 'cleanup': True})

    # Consumer experience: complete bundle, GUI edits, relocation, both platforms.
    from PySide6.QtCore import QTimer
    from bjvnet.gui.editor import EnvironmentEditor
    consumer = output / 'consumer-project'
    window = MainWindow(ROOT / 'examples/linux-veth/environment.json')
    window.show()
    application.processEvents()
    with patch('bjvnet.gui.app.QFileDialog.getExistingDirectory', return_value=str(consumer)):
        window.project_button.click()
    assert {path.name for path in consumer.iterdir()} == {
        'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support', 'endpoints.json', 'edit-network.sh'}
    errors = []
    def edit_project():
        dialog = application.activeModalWidget()
        try:
            assert isinstance(dialog, EnvironmentEditor)
            for pointer, value in ((('nodes', 'left', 'namespace'), 'edited-a'),
                                   (('ports', 'left-port', 'name'), 'edited0')):
                dialog.fields[pointer][0].setText(1, value)
            dialog.apply()
            assert not dialog.error.text(), dialog.error.text()
        except BaseException as exc:
            errors.append(exc)
            dialog.reject()
    QTimer.singleShot(0, edit_project)
    window.edit_action.trigger()
    if errors:
        raise errors[0]
    assert window.save()
    window.grab().save(str(output / 'linux-veth-project.png'))
    window.close()
    moved = output / 'relocated-project'
    consumer.rename(moved)
    script, definition = moved / 'network.sh', moved / 'environment.json'
    document = load_environment(definition)
    assert document['ports']['left-port']['name'] == 'edited0'
    run('bash', str(script), 'start', 'linux')
    run('ip', '-n', 'edited-a', 'link', 'show', 'dev', 'edited0')
    echo_check('bjvnet-net-b', '198.18.0.2', [('edited-a', '198.18.0.2')], 'linux-veth-edited')
    # Cleanup remains possible after source changes; stale starts are rejected.
    saved = definition.read_bytes()
    document['nodes']['left']['namespace'] = 'stale-edit'
    save_environment(document, definition)
    run('bash', str(script), 'stop')
    assert run('bash', str(script), 'start', 'linux', check=False).returncode != 0
    clean()
    definition.write_bytes(saved)
    report['cases'].append({'definition': 'linux-veth-consumer', 'platforms': ['linux'],
                            'gui_save_regenerated': True, 'relocated': True, 'stale_rejected': True, 'cleanup': True})

    # Network-only controllers must work without images or application binaries.
    for target in ('linux', 'qnx'):
        folder = output / ('controller-' + target)
        folder.mkdir()
        config = folder / 'environment.json'
        document = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        document['udp_relays'] = [
            {'target': value, 'namespace': '', 'interface': interface,
             'destinations': [document['network']['addresses']['snat']['ip']]}
            for value, interface in (('linux', document['network']['linux']['router']),
                                      ('qnx', document['network']['qnx']['up']['tap']))]
        save_environment(document, config)
        state = folder / 'state'
        command = [sys.executable, '-m', 'bjvnet']
        options = ['--environment', str(config), '--state-dir', str(state), '--target', target]
        log_path = folder / 'controller.log'
        with log_path.open('w') as log:
            controller = subprocess.Popen([*command, 'start', *options, '--events'], stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 10
                while '"phase": "ready"' not in log_path.read_text():
                    assert controller.poll() is None and time.monotonic() < deadline, log_path.read_text()
                    time.sleep(.02)
                status = json.loads(run(*command, 'status', *options).stdout)
                assert status['controller'] == 'running' and status['ports']
                for node in ('bjvnet-linux', 'bjvnet-qnx', 'bjvnet-peer'):
                    if Path('/run/netns/' + node).exists():
                        assert not run('ip', 'netns', 'pids', node).stdout.strip()
                config.write_text('{invalid edited input')
                run(*command, 'stop', *options)
                controller.wait(timeout=10)
            finally:
                if controller.poll() is None:
                    controller.send_signal(signal.SIGINT)
                    controller.wait(timeout=10)
            assert controller.returncode == 0, log_path.read_text()
        assert not (state / 'active').exists()
        clean()
    report['network_only_controllers_verified'] = True
    report['qnx_guest_echo'] = 'not_run: host TAP and QEMU command only'
    report['passed'] = True
    (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--outer', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inside:
        return inside(args.inside, json.loads(args.outer))
    output = ROOT / 'build' / ('network-scripts-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    output.mkdir(parents=True)
    for example in ('linux-veth', 'linux-qnx-routed'):
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-O2', str(ROOT / 'examples' / example / 'echo.c'),
                        '-o', str(output / ('echo-' + example))], check=True)
    outer = {name: os.readlink('/proc/self/ns/' + name) for name in ('user', 'net', 'mnt', 'pid')}
    sources = [*ROOT.joinpath('src').rglob('*.py'), *ROOT.joinpath('src/bjvnet/internal').glob('*.sh'),
               *ROOT.joinpath('src/bjvnet/templates').glob('*'),
               *ROOT.joinpath('examples').glob('*/environment.json'), *ROOT.joinpath('examples').glob('*/echo.c')]
    hashes = {str(path): sha256(path.read_bytes()).hexdigest() for path in sources}
    print('RESULTS=' + str(output), flush=True)
    command = ['unshare', '--user', '--map-root-user', '--net', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc',
               sys.executable, str(Path(__file__).resolve()), '--inside', str(output), '--outer', json.dumps(outer)]
    with (output / 'run.log').open('w') as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=150,
                                env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    evidence = {'exit_code': result.returncode,
                'outer_namespaces_unchanged': all(os.readlink('/proc/self/ns/' + name) == value for name, value in outer.items()),
                'source_files_unchanged': all(sha256(Path(path).read_bytes()).hexdigest() == digest for path, digest in hashes.items())}
    (output / 'execution.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(evidence))
    if result.returncode:
        print((output / 'run.log').read_text()[-7000:])
    return result.returncode or (0 if evidence['outer_namespaces_unchanged'] and evidence['source_files_unchanged'] else 1)


if __name__ == '__main__':
    raise SystemExit(main())
