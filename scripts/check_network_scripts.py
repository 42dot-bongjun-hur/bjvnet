"""Verify GUI-exported standalone scripts inside disposable Linux namespaces."""
import argparse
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
    for command in (['mount', '--make-rprivate', '/'], ['mount', '-t', 'tmpfs', 'tmpfs', '/run/netns'],
                    ['mount', '-t', 'sysfs', 'sysfs', '/sys']):
        subprocess.run(command, check=True)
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
        # No server, Peer, VM images or build tree is supplied to the export.
        save_environment(document, source)
        script = folder / 'network export.sh'
        state = folder / '.network export.state'
        window = MainWindow(source)
        window.show()
        if target == 'qnx':
            window.change_view('qnx')
        application.processEvents()
        with patch('bjvnet.gui.app.QFileDialog.getSaveFileName', return_value=(str(script), '')):
            window.script_button.click()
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
        started = run('bash', str(script), 'start')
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
            assert document['network']['qnx']['up']['tap'] in arguments
            assert document['network']['qnx']['down']['tap'] in arguments
            assert '-netdev' in arguments and '-kernel' in arguments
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
        run('bash', str(script), 'stop')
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
            assert not (state / 'active').exists()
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
    assert {path.name for path in consumer.iterdir()} == {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support'}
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
        save_environment(load_environment(ROOT / 'examples/linux-qnx-routed/environment.json'), config)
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
