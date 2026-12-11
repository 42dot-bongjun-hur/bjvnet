"""Draw and execute a real veth network inside disposable Linux namespaces."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from bjvnet.config import load_environment, save_environment
from bjvnet import graph


def inside(output, outer):
    current = {name: os.readlink('/proc/self/ns/' + name) for name in outer}
    if os.getpid() != 1 or any(current[name] == value for name, value in outer.items()):
        raise RuntimeError('독립 user/net/mount/PID namespace에서만 실행합니다')
    subprocess.run(['mount', '--make-rprivate', '/'], check=True)
    subprocess.run(['mount', '-t', 'tmpfs', 'tmpfs', '/run/netns'], check=True)
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    from bjvnet.gui.app import MainWindow
    from bjvnet.gui.editor import NetworkItemEditor

    project = output / 'project'
    project.mkdir()
    definition = project / 'environment.json'
    save_environment(load_environment(ROOT / 'src/bjvnet/templates/network.json'), definition)
    state = project / '.network.state'
    application = QApplication([])
    font = Path('/mnt/c/Windows/Fonts/malgun.ttf')
    if font.is_file():
        QFontDatabase.addApplicationFont(str(font))
        application.setFont(QFont('Malgun Gothic', 10))
    window = MainWindow(definition)
    window.show()
    application.processEvents()
    report = {'isolated': current, 'cases': [], 'cleanup': False}

    def wait(predicate):
        deadline = time.monotonic() + 15
        while not predicate():
            application.processEvents()
            if time.monotonic() > deadline:
                raise RuntimeError('GUI 대기 시간 초과: ' + window.runtime_output.toPlainText())
            time.sleep(.02)
        application.processEvents()

    def add(category, name, *, namespace='', node=None, address=''):
        captured, failures = [], []
        def edit():
            dialog = application.activeModalWidget()
            try:
                assert isinstance(dialog, NetworkItemEditor)
                dialog.name_input.setText(name)
                if category == 'nodes':
                    dialog.namespace_input.setText(namespace)
                else:
                    dialog.node_input.setCurrentIndex(dialog.node_input.findData(node))
                    dialog.addresses_input.setText(address)
                captured.append(dialog.item_id)
                dialog.apply()
                assert not dialog.error.text(), dialog.error.text()
            except Exception as exc:
                failures.append(exc)
                dialog.reject()
        QTimer.singleShot(0, edit)
        (window.node_action if category == 'nodes' else window.port_action).trigger()
        application.processEvents()
        if failures:
            raise failures[0]
        return captured[0]

    def connect(a, b):
        window.canvas.fit()
        window.connect_action.trigger()
        for id in (a, b):
            item = window.items[id]
            point = window.canvas.mapFromScene(item.mapToScene(item.rect().center()))
            QTest.mouseClick(window.canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
            application.processEvents()
        assert len(window.snapshot['document']['links']) == 1
        assert window.save()

    def cli(action, *, check=True):
        result = subprocess.run([sys.executable, '-m', 'bjvnet', action, '--environment', str(definition),
                                 '--state-dir', str(state)], capture_output=True, text=True, timeout=25)
        print(result.stdout + result.stderr, flush=True)
        if check and result.returncode:
            raise RuntimeError(f'{action} 실패: {result.stderr}')
        return result

    def start():
        wait(lambda: window.shell.can_execute)
        window.run_button.click()
        wait(lambda: window.shell.can_execute)
        assert (state / 'active').exists(), window.shell.toPlainText()
        expected = load_environment(definition)
        observed = {}
        for id, port in expected['ports'].items():
            namespace = expected['nodes'][port['node']]['namespace']
            rows = json.loads(subprocess.check_output(['ip', *(['-n', namespace] if namespace else []),
                                                     '-j', 'addr', 'show', 'dev', port['name']]))
            addresses = [f"{value['local']}/{value['prefixlen']}" for row in rows
                         for value in row['addr_info'] if value['family'] == 'inet']
            assert addresses == port['addresses'] and 'UP' in rows[0]['flags']
            observed[id] = rows[0]
        window.status_button.click()
        wait(lambda: not window.status_query.pending and window.shell.can_execute)
        assert window.observation is not None, window.runtime_output.toPlainText()
        for id in expected['ports']:
            assert window.items[id].observed_label == 'UP'
        report['cases'].append({'case': 'GUI → PTY → generated network.sh → real namespaces/veth', 'observed': observed})

    def echo_check(client_namespace, server_namespace, address):
        log_path = output / ((server_namespace or 'host') + '-echo.log')
        with log_path.open('w') as log:
            prefix = ['ip', 'netns', 'exec', server_namespace] if server_namespace else []
            server = subprocess.Popen([*prefix, str(output / 'echo'), 'server', address, '7000'], stdout=log, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 5
                while 'ECHO_READY' not in log_path.read_text():
                    assert server.poll() is None and time.monotonic() < deadline, log_path.read_text()
                    time.sleep(.02)
                result = subprocess.run(['ip', 'netns', 'exec', client_namespace, str(output / 'echo'),
                                         'check', address, '7000', 'GUI network echo'], capture_output=True, text=True, timeout=10)
                assert result.returncode == 0 and 'ECHO_OK tcp+udp' in result.stdout, result.stderr
            finally:
                server.send_signal(signal.SIGTERM)
                server.wait(timeout=5)
            assert server.returncode == 0 and 'ECHO_STOPPED' in log_path.read_text()
        report['cases'].append({'case': 'TCP/UDP echo', 'from': client_namespace, 'to': address})

    def stopped():
        assert not json.loads(subprocess.check_output(['ip', '-j', 'netns', 'list']))
        assert {row['ifname'] for row in json.loads(subprocess.check_output(['ip', '-j', 'link']))} == {'lo'}
        assert not (state / 'active').exists()

    try:
        a = add('nodes', 'A', namespace='draw-a')
        b = add('nodes', 'B', namespace='draw-b')
        pa = add('ports', 'net0', node=a, address='198.18.0.1/30')
        pb = add('ports', 'net0', node=b, address='198.18.0.2/30')
        connect(pa, pb)
        window.canvas.fit()
        application.processEvents()
        window.grab().save(str(output / 'drawn-network.png'))
        start()
        echo_check('draw-a', 'draw-b', '198.18.0.2')
        original = definition.read_bytes()
        definition.write_text('{invalid JSON')
        assert (state / 'active').exists()
        window.stop_button.click()
        wait(lambda: window.shell.can_execute)
        stopped()
        definition.write_bytes(original)
        report['cases'].append({'case': 'stop uses frozen definition after source corruption'})

        # Rewire through the same controls and execute the changed definition.
        c = add('nodes', 'C', namespace='draw-c')
        pc = add('ports', 'net0', node=c, address='198.18.0.2/30')
        window.select_entity(b)
        window.delete_action.trigger()
        connect(pa, pc)
        start()
        assert not Path('/run/netns/draw-b').exists()
        echo_check('draw-a', 'draw-c', '198.18.0.2')
        window.stop_button.click()
        wait(lambda: window.shell.can_execute)
        stopped()
        report['cases'].append({'case': 'GUI rewires A–B to A–C and restarts the changed network'})

        start()
        subprocess.run(['bash', str(project / 'network.sh'), 'stop'], check=True)
        stopped()
        report['cases'].append({'case': 'GUI start and external network.sh stop share ownership'})

        start()
        window.close()
        assert Path('/run/netns/draw-a').exists() and (state / 'active').exists()
        window = MainWindow(definition)
        window.show()
        wait(lambda: window.shell.can_execute)
        window.stop_button.click()
        wait(lambda: window.shell.can_execute)
        stopped()
        report['cases'].append({'case': 'closing GUI keeps network; reopened GUI stops the same script-owned resources'})

        document = load_environment(definition)
        # Existing resources must survive a rejected start.
        subprocess.run(['ip', 'netns', 'add', 'draw-a'], check=True)
        try:
            before = graph._inode('draw-a')
            assert cli('start', check=False).returncode != 0
            assert graph._inode('draw-a') == before
        finally:
            subprocess.run(['ip', 'netns', 'del', 'draw-a'], check=True)
        report['cases'].append({'case': 'existing namespace collision rejected, resource preserved'})

        # Fail after link creation and check real partial-start rollback.
        command = graph._command
        def fail_address(argv, **options):
            if 'addr' in argv and 'add' in argv:
                raise RuntimeError('injected address failure')
            return command(argv, **options)
        try:
            with patch.object(graph, '_command', side_effect=fail_address):
                graph.start_network(definition, project / 'build/cli')
        except RuntimeError as exc:
            assert str(exc) == 'injected address failure', str(exc)
        else:
            raise AssertionError('실패 주입이 적용되지 않았습니다')
        stopped()
        report['cases'].append({'case': 'partial startup failure rolls back owned links/namespaces'})

        # A manually attached process blocks cleanup; retry after it exits.
        start()
        manual = subprocess.Popen(['ip', 'netns', 'exec', 'draw-a', 'sleep', '60'])
        try:
            wait(lambda: str(manual.pid) in subprocess.check_output(['ip', 'netns', 'pids', 'draw-a'], text=True).split())
            window.stop_button.click()
            wait(lambda: window.shell.can_execute)
            assert (state / 'active').exists()
            assert Path('/run/netns/draw-a').exists() and Path('/run/netns/draw-c').exists()
            assert manual.poll() is None
        finally:
            manual.kill()
            manual.wait(timeout=5)
        window.stop_button.click()
        wait(lambda: window.shell.can_execute)
        stopped()
        report['cases'].append({'case': 'attached process is preserved; cleanup retry succeeds after its exit'})

        # Host endpoint is new veth only; no reuse of existing physical NICs.
        host = json.loads(json.dumps(document))
        host['nodes'][a].update(kind='host', namespace='')
        host['ports'][pa]['name'] = 'draw-host'
        # Deliberately reverse endpoint order to exercise host-first creation.
        link = next(iter(host['links'].values()))
        link['a'], link['b'] = link['b'], link['a']
        save_environment(host, definition)
        window.reload()
        start()
        echo_check('draw-c', '', '198.18.0.1')
        window.stop_button.click()
        wait(lambda: window.shell.can_execute)
        stopped()
        report['cases'].append({'case': 'namespace↔host veth, reversed JSON endpoints, owned cleanup'})
        report['cleanup'] = True
        report['passed'] = True
    finally:
        (output / 'gui.log').write_text(window.runtime_output.toPlainText())
        if (state / 'active').exists():
            subprocess.run(['bash', str(project / 'network.sh'), 'stop'], check=True)
        wait(lambda: not window.shell.busy)
        with patch('bjvnet.gui.app.QMessageBox.question', return_value=QMessageBox.StandardButton.Discard):
            window.close()
        (output / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inside', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--outer', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inside:
        return inside(args.inside, json.loads(args.outer))
    output = ROOT / 'build' / ('network-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    output.mkdir(parents=True)
    subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror', '-O2', str(ROOT / 'examples/linux-veth/echo.c'), '-o', str(output / 'echo')], check=True)
    outer = {name: os.readlink('/proc/self/ns/' + name) for name in ('user', 'net', 'mnt', 'pid')}
    sources = [*ROOT.joinpath('src').rglob('*.py'), *ROOT.joinpath('src').rglob('*.sh'),
               *ROOT.joinpath('examples').glob('*/environment.json'), *ROOT.joinpath('examples').glob('*/echo.c')]
    hashes = {str(path): sha256(path.read_bytes()).hexdigest() for path in sources}
    print('RESULTS=' + str(output), flush=True)
    argv = ['unshare', '--user', '--map-root-user', '--net', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc',
            sys.executable, str(Path(__file__).resolve()), '--inside', str(output), '--outer', json.dumps(outer)]
    with (output / 'run.log').open('w') as log:
        result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=150,
                                env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    evidence = {'exit_code': result.returncode,
                'outer_namespaces_unchanged': all(os.readlink('/proc/self/ns/' + name) == value for name, value in outer.items()),
                'source_files_unchanged': all(sha256(Path(path).read_bytes()).hexdigest() == digest for path, digest in hashes.items())}
    (output / 'execution.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print((output / 'run.log').read_text(), end='', flush=True)
    print(json.dumps(evidence), flush=True)
    return result.returncode or (0 if evidence['outer_namespaces_unchanged'] and evidence['source_files_unchanged'] else 1)


if __name__ == '__main__':
    raise SystemExit(main())
