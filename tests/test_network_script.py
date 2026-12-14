"""Exports contain readable shell commands and portable start/check/stop entry points."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from bjvnet.config import load_environment
from bjvnet.network_script import export_network_script, guest_network, save_project

ROOT = Path(__file__).resolve().parents[1]


class NetworkScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.path = self.folder / "network ' sample.sh"

    def export(self, document, source, target):
        export_network_script(document, source, target, self.path)
        result = subprocess.run(['bash', '-n', str(self.path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = self.path.read_text()
        for obsolete in ('base64', 'zipfile', 'run_export', 'import bjvnet', 'nohup'):
            self.assertNotIn(obsolete, text)
        self.assertTrue(os.access(self.path, os.X_OK))
        return text

    def test_export_renders_the_actual_gui_endpoints_and_addresses(self):
        source = ROOT / 'examples/linux-veth/environment.json'
        document = load_environment(source)
        document['nodes']['left']['namespace'] = 'edited-a'
        document['ports']['left-port']['addresses'] = ['198.18.0.9/30']
        original = source.read_bytes()
        text = self.export(document, source, 'linux')
        self.assertIn('ip link add name net0 netns edited-a type veth peer name net0 netns bjvnet-net-b', text)
        self.assertIn('ip -n edited-a addr add 198.18.0.9/30 dev net0', text)
        self.assertIn('ip -n edited-a link del dev net0', text)
        self.assertEqual(source.read_bytes(), original)

    def test_linux_export_reuses_existing_setup_and_cleanup_commands(self):
        source = ROOT / 'examples/linux-qnx-routed/environment.json'
        document = load_environment(source)
        text = self.export(document, source, 'linux')
        self.assertIn('LAB_PORT_ROUTER=veth-uplink', text)
        self.assertIn('ip link add "$uplink_nic" type veth', text)
        self.assertIn('iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_DNAT', text)
        self.assertIn('iptables -w 5 -t nat -D PREROUTING', text)
        self.assertNotIn('LAB_BINARY', text)
        self.assertNotIn('--bind-ip', text)

    def test_qnx_export_includes_readable_support_files(self):
        source = ROOT / 'examples/linux-qnx-routed/environment.json'
        document = load_environment(source)
        document['execution']['qnx'].update(cpus=3, memory_mb=768, kernel='missing/ifs.bin', disk='missing/disk.vmdk')
        document['network']['qnx']['down']['netdev'] = 'custom-net1'
        text = self.export(document, source, 'qnx')
        self.assertIn('qemu_command=(', text)
        self.assertIn('-smp\n    3', text)
        self.assertIn('-m\n    768', text)
        self.assertIn('"$project_dir"/missing/ifs.bin', text)
        self.assertIn('custom-net1', text)
        support = self.path.with_name(self.path.stem + '-support')
        attachment = json.loads((support / 'qnx-network.json').read_text())
        self.assertEqual(attachment['vm']['links']['down']['netdev'], 'custom-net1')
        reference = text.split('qemu_command=(', 1)[1].split('\n)', 1)[0]
        self.assertIn('/support/qnx_vm.py\n    --\n', reference)
        self.assertNotIn('@LOWER_TAP_FD@', reference)
        self.assertNotIn('-netdev', reference)
        self.assertEqual((support / 'qnx_vm.py').read_text(),
                         (ROOT / 'src/bjvnet/internal/qnx_vm.py').read_text())
        self.assertEqual((support / 'guest-network.sh').read_text(), guest_network(document))
        self.assertNotIn('import ctypes', text)
        self.assertNotIn("<<'BJVNET_QNX_TAP_HELPER'", text)
        self.assertIn('linux|qnx', text)
        self.assertIn('printf \'%q \' sudo -- "${qemu_command[@]}"', text)
        self.assertNotIn('exec "${qemu_command[@]}"', text)

    def test_removed_actions_are_rejected_before_privilege_or_state_creation(self):
        source = ROOT / 'examples/linux-veth/environment.json'
        self.export(load_environment(source), source, 'linux')
        for action in ('start-server', 'status', 'plan', 'up', 'down', 'qemu-command'):
            result = subprocess.run(['bash', str(self.path), action], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('sudo', result.stderr)
        self.assertFalse((self.folder / ('.' + self.path.stem + '.state')).exists())

    def test_check_rejects_stale_json_before_privilege_or_state_creation(self):
        path = self.folder / 'environment.json'
        save_project(path)
        document = json.loads(path.read_text())
        self.assertEqual(next(iter(document)), '_note')
        document['ports']['left-port']['addresses'] = ['198.18.0.9/30']
        path.write_text(json.dumps(document))
        result = subprocess.run(['bash', str(path.with_name('network.sh')), 'check', 'linux'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('설정이 변경됐거나', result.stderr)
        self.assertNotIn('sudo', result.stderr)
        self.assertFalse(path.with_name('.network.state').exists())
        save_project(path, overwrite=True)
        endpoints = json.loads(path.with_name('endpoints.json').read_text())
        self.assertEqual(next(iter(endpoints)), '_note')
        self.assertEqual(endpoints['linux']['nodes']['left']['ports']['left-port'],
                         {'name': 'net0', 'addresses': ['198.18.0.9']})

    def test_runtime_bundle_checks_endpoints_without_authoring_json(self):
        path = self.folder / 'environment.json'
        save_project(path)
        path.unlink()
        endpoints = self.folder / 'endpoints.json'
        endpoints.write_text(endpoints.read_text() + '\n')
        script = self.folder / 'network.sh'
        for action in ('start', 'check'):
            result = subprocess.run(['bash', str(script), action, 'linux'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('endpoints.json', result.stderr)
        self.assertFalse((self.folder / '.network.state').exists())

    def test_endpoint_output_can_filter_targets_and_use_explicit_locations(self):
        path = self.folder / 'environment.json'
        source = ROOT / 'examples/linux-qnx-routed/environment.json'
        document = load_environment(source)

        def save_endpoints():
            save_project(path, document, overwrite=True)
            return json.loads(path.with_name('endpoints.json').read_text())

        document['endpoint_output'] = {'target': 'linux', 'version': 1}
        compatible = save_endpoints()
        self.assertEqual(compatible['format'], 'bjvnet-endpoints-v1')
        self.assertNotIn('qnx', compatible)
        self.assertEqual(compatible['linux']['nodes']['host']['namespace'], '')
        self.assertEqual(compatible['linux']['nodes']['dut']['namespace'], document['nodes']['linux'])

        document['endpoint_output']['version'] = 2
        explicit = save_endpoints()
        self.assertEqual(explicit['format'], 'bjvnet-endpoints-v2')
        self.assertNotIn('qnx', explicit)
        nodes = explicit['linux']['nodes']
        self.assertEqual(nodes['host']['location'], 'host')
        self.assertNotIn('namespace', nodes['host'])
        self.assertEqual(nodes['dut']['location'], 'linux_namespace')
        self.assertEqual(nodes['dut']['namespace'], document['nodes']['linux'])

        document['endpoint_output']['target'] = 'all'
        guest = save_endpoints()['qnx']['nodes']['dut']
        self.assertEqual(guest['location'], 'qnx_guest')
        self.assertNotIn('namespace', guest)

    def test_guest_network_settings_follow_the_same_json(self):
        document = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        document['network']['qnx']['up']['nic'] = 'guest-upper'
        document['network']['addresses']['dut_up'] = {'ip': '192.0.2.5', 'prefix': 28}
        text = guest_network(document)
        self.assertIn('ifconfig vmx0 name guest-upper', text)
        self.assertIn('ifconfig guest-upper inet 192.0.2.5 netmask 255.255.255.240 up', text)
        self.assertIn('route add -host 198.18.0.1 -iface guest-upper', text)
        self.assertNotIn('echo-qnx', text)
        result = subprocess.run(['sh', '-n'], input=text, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        document['network']['qnx']['up']['model'] = 'e1000'
        with self.assertRaisesRegex(ValueError, 'vmxnet3'):
            guest_network(document)

    def test_graph_endpoint_port_id_survives_interface_rename(self):
        path = self.folder / 'environment.json'
        document = load_environment(ROOT / 'examples/linux-veth/environment.json')
        save_project(path, document)
        document['ports']['right-port']['name'] = 'app-link'
        save_project(path, document, overwrite=True)
        output = json.loads(path.with_name('endpoints.json').read_text())
        self.assertEqual(output['format'], 'bjvnet-endpoints-v3')
        self.assertEqual(output['linux']['nodes']['right']['ports']['right-port'],
                         {'name': 'app-link', 'addresses': ['198.18.0.2']})

    def test_qnx_launcher_closes_taps_on_attach_or_exec_failure(self):
        path = self.folder / 'environment.json'
        save_project(path, load_environment(ROOT / 'examples/linux-qnx-routed/environment.json'))
        support = self.folder / 'network-support'
        launch = runpy.run_path(str(support / 'qnx_vm.py'))['_launch']
        attachment = json.loads((support / 'qnx-network.json').read_text())
        for failure in ('attach', 'exec'):
            with self.subTest(failure=failure):
                system = SimpleNamespace(
                    O_RDWR=os.O_RDWR, O_CLOEXEC=os.O_CLOEXEC,
                    open=Mock(side_effect=[11, 12]), close=Mock(), set_inheritable=Mock(),
                    execvp=Mock(side_effect=FileNotFoundError('missing QEMU')),
                )
                io = Mock(side_effect=[None, OSError('TAP busy')] if failure == 'attach' else None)
                enter = Mock()
                with patch.dict(launch.__globals__, {
                    'os': system, 'fcntl': SimpleNamespace(ioctl=io),
                    'socket': SimpleNamespace(if_nametoindex=lambda _: 2), '_enter_namespace': enter,
                }):
                    with self.assertRaises(OSError):
                        launch(attachment, ['qemu', '-m', '512'])
                self.assertEqual(system.close.call_args_list, [call(12), call(11)])
                if failure == 'attach':
                    system.execvp.assert_not_called()
                    system.set_inheritable.assert_not_called()
                else:
                    self.assertEqual(enter.call_args.args[1], attachment['vm']['namespace'])
                    self.assertEqual(system.set_inheritable.call_args_list, [call(11, True), call(12, True)])
                    self.assertEqual(system.execvp.call_args.args[1][-2:], ['-m', '512'])

    def test_default_project_and_cli_have_no_application_contract(self):
        path = self.folder / 'network/environment.json'
        save_project(path)
        document = load_environment(path)
        self.assertEqual(set(document), {'schema_version', 'name', 'nodes', 'ports', 'links', 'layout', 'endpoint_output'})
        import sys
        for action in ('test', 'check', 'seal-qnx-image'):
            result = subprocess.run([sys.executable, '-m', 'bjvnet', action, '--environment', str(path)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)

    def test_project_includes_support_with_a_single_editable_definition(self):
        path = self.folder / 'project/environment.json'
        outputs = save_project(path)
        self.assertEqual({item.name for item in outputs}, {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support', 'endpoints.json', 'edit-network.sh'})
        self.assertEqual({item.name for item in path.parent.iterdir()}, {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support', 'endpoints.json', 'edit-network.sh'})
        text = path.with_name('network.sh').read_text()
        self.assertIn('# bjvnet: project network', text)
        self.assertIn('"$support_dir/check.py" configuration', text)
        self.assertNotIn(str(path.parent), text)
        before = {str(item.relative_to(path.parent)): item.read_bytes() for item in path.parent.rglob('*') if item.is_file()}
        with self.assertRaises(FileExistsError):
            save_project(path)
        self.assertEqual(before, {str(item.relative_to(path.parent)): item.read_bytes() for item in path.parent.rglob('*') if item.is_file()})

    def test_all_examples_follow_the_same_project_contract(self):
        for example in ('linux-veth', 'linux-qnx-routed'):
            with self.subTest(example=example):
                source = ROOT / 'examples' / example
                path = self.folder / example / 'environment.json'
                path.parent.mkdir()
                path.write_bytes((source / 'environment.json').read_bytes())
                save_project(path)
                for name in ('environment.json', 'network.sh', 'ENVIRONMENT.md', 'endpoints.json', 'edit-network.sh'):
                    self.assertEqual((path.parent / name).read_bytes(), (source / name).read_bytes(), name)
                for item in (source / 'network-support').iterdir():
                    self.assertEqual((path.parent / 'network-support' / item.name).read_bytes(), item.read_bytes())

    def test_editor_launcher_opens_the_moved_project_from_another_directory(self):
        path = self.folder / 'original/environment.json'
        save_project(path)
        moved = self.folder / 'project with spaces'
        path.parent.rename(moved)
        gui = self.folder / 'test gui'
        gui.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        gui.chmod(0o755)
        result = subprocess.run([str(moved / 'edit-network.sh')], cwd=self.folder,
                                env={**os.environ, 'BJVNET_GUI': str(gui)}, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), ['--environment', str(moved / path.name)])
        self.assertFalse((moved / '.network.state').exists())

    def test_save_updates_generated_script_and_preserves_project_guide(self):
        path = self.folder / 'project/environment.json'
        save_project(path)
        guide = path.with_name('ENVIRONMENT.md')
        guide.write_text('Project-specific instructions\n')
        document = load_environment(path)
        document['ports']['left-port']['name'] = 'edited-port'
        save_project(path, document, overwrite=True)
        self.assertEqual(load_environment(path), document)
        self.assertIn('name edited-port', path.with_name('network.sh').read_text())
        self.assertEqual(guide.read_text(), 'Project-specific instructions\n')

    def test_save_preserves_unmanaged_scripts_and_json_on_conflict(self):
        path = self.folder / 'project/environment.json'
        save_project(path)
        script = path.with_name('network.sh')
        script.write_text('#!/bin/bash\necho user-managed\n')
        before = {str(item.relative_to(path.parent)): item.read_bytes() for item in path.parent.rglob('*') if item.is_file()}
        document = load_environment(path)
        document['name'] = 'unsaved change'
        with self.assertRaisesRegex(FileExistsError, '생성물이 아닙니다'):
            save_project(path, document, overwrite=True)
        self.assertEqual(before, {str(item.relative_to(path.parent)): item.read_bytes() for item in path.parent.rglob('*') if item.is_file()})

    def test_save_restores_all_files_when_publishing_fails(self):
        replace = os.replace
        for existing in (False, True):
            for failed_name in ('environment.json', 'network.sh', 'ENVIRONMENT.md', 'endpoints.json', 'edit-network.sh'):
                with self.subTest(existing=existing, failed_name=failed_name):
                    folder = self.folder / (str(existing) + failed_name)
                    path = folder / 'environment.json'
                    folder.mkdir()
                    if existing:
                        save_project(path)
                        path.with_name('ENVIRONMENT.md').unlink()
                    before = {str(item.relative_to(folder)): (item.read_bytes(), item.stat().st_mode)
                              for item in folder.rglob('*') if item.is_file()}
                    document = load_environment(ROOT / 'examples/linux-veth/environment.json')
                    document['name'] = 'changed project'
                    def fail(source, destination):
                        if Path(destination) == folder / failed_name:
                            raise OSError('injected publish failure')
                        return replace(source, destination)
                    with patch('bjvnet.network_script.os.replace', side_effect=fail):
                        with self.assertRaisesRegex(OSError, 'injected publish failure'):
                            save_project(path, document, overwrite=True)
                    self.assertEqual(before, {str(item.relative_to(folder)): (item.read_bytes(), item.stat().st_mode)
                                              for item in folder.rglob('*') if item.is_file()})

    def test_drafts_save_but_start_is_rejected_before_privilege_or_state(self):
        for empty in (False, True):
            with self.subTest(empty=empty):
                document = load_environment(ROOT / 'src/bjvnet/templates/network.json' if empty
                                            else ROOT / 'examples/linux-veth/environment.json')
                document['links'] = {}
                path = self.folder / str(empty) / 'environment.json'
                save_project(path, document)
                script = path.with_name('network.sh')
                subprocess.run(['bash', '-n', str(script)], check=True)
                result = subprocess.run(['bash', str(script), 'start'], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('노드' if empty else '연결되지 않은', result.stderr)
                self.assertNotIn('sudo', result.stderr)
                self.assertNotIn('NETWORK_READY', result.stdout)
                self.assertEqual({item.name for item in path.parent.iterdir()},
                                 {'environment.json', 'network.sh', 'ENVIRONMENT.md', 'network-support', 'endpoints.json', 'edit-network.sh'})

    def test_support_is_checked_before_privilege_or_network_commands(self):
        path = self.folder / 'project/environment.json'
        document = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        save_project(path, document)
        tools = self.folder / 'tools'
        tools.mkdir()
        for name in ('ip', 'sudo'):
            tool = tools / name
            tool.write_text('#!/bin/sh\necho UNEXPECTED_COMMAND >&2\nexit 99\n')
            tool.chmod(0o755)
        for name in ('check.py', 'qnx_vm.py', 'qnx-network.json', 'guest-network.sh', '.bjvnet-generated'):
            helper = path.parent / 'network-support' / name
            original = helper.read_bytes()
            for modified in (False, True):
                if modified:
                    helper.write_bytes(original + b'\n# edited\n')
                else:
                    helper.unlink()
                result = subprocess.run(['bash', str(path.with_name('network.sh')), 'start'],
                                        env={**os.environ, 'PATH': str(tools) + ':' + os.environ['PATH']},
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('보조 파일', result.stderr)
                self.assertNotIn('UNEXPECTED_COMMAND', result.stderr)
                self.assertFalse(path.with_name('.network.state').exists())
                helper.write_bytes(original)

    def test_saves_preserve_unmanaged_support_and_remove_obsolete_generated_files(self):
        path = self.folder / 'project/environment.json'
        path.parent.mkdir()
        support = path.parent / 'network-support'
        support.mkdir()
        user = support / 'qnx_vm.py'
        user.write_text('user code\n')
        with self.assertRaisesRegex(FileExistsError, '생성물이 아닙니다'):
            save_project(path)
        self.assertEqual(user.read_text(), 'user code\n')
        self.assertFalse(path.exists())
        user.unlink()
        support.rmdir()
        qnx = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        save_project(path, qnx)
        user = support / 'notes.txt'
        user.write_text('keep this file\n')
        qnx['network']['qnx']['up']['model'] = 'e1000'
        save_project(path, qnx, overwrite=True)
        self.assertFalse((support / 'guest-network.sh').exists())
        self.assertTrue((support / 'qnx_vm.py').exists())
        linux = load_environment(ROOT / 'examples/linux-veth/environment.json')
        save_project(path, linux, overwrite=True)
        self.assertFalse((support / 'qnx_vm.py').exists())
        self.assertFalse((support / 'qnx-network.json').exists())
        self.assertEqual(user.read_text(), 'keep this file\n')
        self.assertTrue((support / 'check.py').is_file())

    def test_support_symlinks_are_not_followed(self):
        path = self.folder / 'project/environment.json'
        save_project(path)
        helper = path.parent / 'network-support/check.py'
        other = self.folder / 'other.py'
        other.write_text('unmanaged\n')
        helper.unlink()
        helper.symlink_to(other)
        with self.assertRaises(FileExistsError):
            save_project(path, overwrite=True)
        self.assertEqual(other.read_text(), 'unmanaged\n')
        self.assertTrue(helper.is_symlink())

    def test_every_support_publication_failure_restores_the_whole_bundle(self):
        qnx = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        linux = load_environment(ROOT / 'examples/linux-veth/environment.json')
        for existing in (False, True):
            for failed_name in ('check.py', 'qnx_vm.py', 'qnx-network.json', 'guest-network.sh', '.bjvnet-generated'):
                folder = self.folder / (str(existing) + failed_name)
                path = folder / 'environment.json'
                folder.mkdir()
                if existing:
                    save_project(path, linux)
                before = {str(item.relative_to(folder)): (item.read_bytes(), item.stat().st_mode)
                          for item in folder.rglob('*') if item.is_file()}
                replace = os.replace
                def fail(source, destination):
                    if Path(destination) == folder / 'network-support' / failed_name:
                        raise OSError('injected support publish failure')
                    return replace(source, destination)
                with patch('bjvnet.network_script.os.replace', side_effect=fail):
                    with self.assertRaisesRegex(OSError, 'support publish failure'):
                        save_project(path, qnx, overwrite=True)
                self.assertEqual(before, {str(item.relative_to(folder)): (item.read_bytes(), item.stat().st_mode)
                                         for item in folder.rglob('*') if item.is_file()})
                self.assertEqual((folder / 'network-support').exists(), existing)

    def test_host_overlap_check_remains_active_with_python_optimization(self):
        import sys
        helper = ROOT / 'src/bjvnet/internal/check.py'
        for existing, code in (('198.18.0.1/30\n', 1), ('192.0.2.1/24\n', 0)):
            result = subprocess.run([sys.executable, '-O', str(helper), 'host-address', '198.18.0.2/30'],
                                    input=existing, text=True, capture_output=True)
            self.assertEqual(result.returncode, code, result.stderr)

    def test_failed_obsolete_file_removal_restores_the_previous_qnx_bundle(self):
        path = self.folder / 'project/environment.json'
        qnx = load_environment(ROOT / 'examples/linux-qnx-routed/environment.json')
        save_project(path, qnx)
        before = {str(item.relative_to(path.parent)): item.read_bytes()
                  for item in path.parent.rglob('*') if item.is_file()}
        unlink = Path.unlink
        def fail(item, *args, **kwargs):
            if item == path.parent / 'network-support/guest-network.sh':
                raise OSError('injected obsolete removal failure')
            return unlink(item, *args, **kwargs)
        with patch.object(Path, 'unlink', fail):
            with self.assertRaisesRegex(OSError, 'obsolete removal failure'):
                save_project(path, load_environment(ROOT / 'examples/linux-veth/environment.json'), overwrite=True)
        self.assertEqual(before, {str(item.relative_to(path.parent)): item.read_bytes()
                                  for item in path.parent.rglob('*') if item.is_file()})



if __name__ == '__main__':
    unittest.main()
