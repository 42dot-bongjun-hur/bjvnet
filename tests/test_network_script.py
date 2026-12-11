"""Exports contain readable shell commands and only start/stop entry points."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from bjvnet.config import load_environment
from bjvnet.network_script import export_network_script, guest_network, init_project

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
        source = ROOT / 'examples/golden/environment.json'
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
        source = ROOT / 'examples/platforms/environment.json'
        document = load_environment(source)
        text = self.export(document, source, 'linux')
        self.assertIn('LAB_PORT_ROUTER=veth-uplink', text)
        self.assertIn('ip link add "$uplink_nic" type veth', text)
        self.assertIn('iptables -w 5 -t nat -A ${LAB_NAT_PREFIX}_DNAT', text)
        self.assertIn('iptables -w 5 -t nat -D PREROUTING', text)
        self.assertNotIn('LAB_BINARY', text)
        self.assertNotIn('--bind-ip', text)

    def test_qnx_configuration_and_helper_are_readable_in_one_script(self):
        source = ROOT / 'examples/platforms/environment.json'
        document = load_environment(source)
        document['execution']['qnx'].update(cpus=3, memory_mb=768, kernel='missing/ifs.bin', disk='missing/disk.vmdk')
        document['network']['qnx']['down']['netdev'] = 'custom-net1'
        text = self.export(document, source, 'qnx')
        self.assertIn('qemu_command=(', text)
        self.assertIn('-smp\n    3', text)
        self.assertIn('-m\n    768', text)
        self.assertIn('"$project_dir"/missing/ifs.bin', text)
        self.assertIn('custom-net1', text)
        helper = self.path.with_name(self.path.stem + '-qemu.py')
        self.assertFalse(helper.exists())
        self.assertIn((ROOT / 'bjvnet/internal/qnx_vm.py').read_text(), text)
        self.assertIn('linux|qnx', text)
        self.assertIn('printf \'%q \' sudo -- "${qemu_command[@]}"', text)
        self.assertNotIn('exec "${qemu_command[@]}"', text)

    def test_removed_actions_are_rejected_before_privilege_or_state_creation(self):
        source = ROOT / 'examples/golden/environment.json'
        self.export(load_environment(source), source, 'linux')
        for action in ('start-server', 'status', 'check', 'plan', 'up', 'down', 'qemu-command'):
            result = subprocess.run(['bash', str(self.path), action], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('sudo', result.stderr)
        self.assertFalse((self.folder / ('.' + self.path.stem + '.state')).exists())

    def test_guest_network_settings_follow_the_same_json(self):
        document = load_environment(ROOT / 'examples/platforms/environment.json')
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

    def test_default_project_and_cli_have_no_application_contract(self):
        path = self.folder / 'network/environment.json'
        init_project(path)
        document = load_environment(path)
        self.assertEqual(set(document), {'schema_version', 'name', 'nodes', 'ports', 'links', 'layout'})
        import sys
        for action in ('test', 'check', 'seal-qnx-image'):
            result = subprocess.run([sys.executable, '-m', 'bjvnet', action, '--environment', str(path)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)

    def test_project_is_three_files_with_a_single_editable_definition(self):
        path = self.folder / 'project/environment.json'
        outputs = init_project(path)
        self.assertEqual({item.name for item in outputs}, {'environment.json', 'network.sh', 'ENVIRONMENT.md'})
        self.assertEqual({item.name for item in path.parent.iterdir()}, {'environment.json', 'network.sh', 'ENVIRONMENT.md'})
        text = path.with_name('network.sh').read_text()
        self.assertIn('# bjvnet: project network', text)
        self.assertIn('BJVNET_CONFIG_CHECK', text)
        self.assertNotIn(str(path.parent), text)
        before = {item.name: item.read_bytes() for item in outputs}
        with self.assertRaises(FileExistsError):
            init_project(path)
        self.assertEqual(before, {item.name: item.read_bytes() for item in outputs})

    def test_all_examples_follow_the_same_project_contract(self):
        for example in ('golden', 'platforms'):
            with self.subTest(example=example):
                source = ROOT / 'examples' / example
                path = self.folder / example / 'environment.json'
                path.parent.mkdir()
                path.write_bytes((source / 'environment.json').read_bytes())
                init_project(path)
                for name in ('environment.json', 'network.sh', 'ENVIRONMENT.md'):
                    self.assertEqual((path.parent / name).read_bytes(), (source / name).read_bytes(), name)


if __name__ == '__main__':
    unittest.main()
