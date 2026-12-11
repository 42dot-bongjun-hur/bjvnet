"""WSLg scaling follows Windows without multiplying an existing native scale."""
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from bjvnet.gui.app import _match_windows_scale


class DisplayScaleTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'WSL_DISTRO_NAME': 'test'}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.app = Mock()
        self.app.platformName.return_value = 'wayland'
        self.app.primaryScreen.return_value.devicePixelRatio.return_value = 1.0
        for name, value in (
                ('shutil.which', '/windows/powershell.exe'),
                ('subprocess.run', SimpleNamespace(stdout=b'150')),
                ('os.execv', None)):
            patched = patch(f'bjvnet.gui.app.{name}', return_value=value)
            setattr(self, name.rsplit('.', 1)[1], patched.start())
            self.addCleanup(patched.stop)

    def test_matches_windows_and_keeps_launch_arguments(self):
        with patch('bjvnet.gui.app.sys.argv', ['bjvnet-gui', '--environment', '/tmp/a b.json']):
            _match_windows_scale(self.app)
        self.assertEqual(os.environ['QT_SCALE_FACTOR'], '1.5')
        self.assertEqual(self.execv.call_args.args[1],
                         [sys.executable, '-m', 'bjvnet.gui.app', '--environment', '/tmp/a b.json'])
        # Replaced process inherits this setting and must not restart again.
        self.execv.reset_mock()
        _match_windows_scale(self.app)
        self.execv.assert_not_called()

    def test_accounts_for_native_scaling(self):
        self.app.primaryScreen.return_value.devicePixelRatio.return_value = 2
        _match_windows_scale(self.app)
        self.assertEqual(os.environ['QT_SCALE_FACTOR'], '0.75')

    def test_matching_native_scale_needs_no_restart(self):
        self.app.primaryScreen.return_value.devicePixelRatio.return_value = 1.5
        _match_windows_scale(self.app)
        self.execv.assert_not_called()

    def test_explicit_qt_settings_take_precedence(self):
        for key in ('QT_SCALE_FACTOR', 'QT_SCREEN_SCALE_FACTORS', 'QT_FONT_DPI',
                    'QT_ENABLE_HIGHDPI_SCALING'):
            with self.subTest(key=key), patch.dict(os.environ, {key: '1'}):
                _match_windows_scale(self.app)
        self.run.assert_not_called()

    def test_only_wsl_wayland_is_affected(self):
        with patch.dict(os.environ, {}, clear=True):
            _match_windows_scale(self.app)
        self.app.platformName.return_value = 'offscreen'
        _match_windows_scale(self.app)
        self.run.assert_not_called()

    def test_windows_query_failure_preserves_qt_behavior(self):
        for failure in (OSError(), subprocess.TimeoutExpired('powershell', 5),
                        subprocess.CalledProcessError(1, 'powershell')):
            with self.subTest(failure=failure):
                self.run.side_effect = failure
                _match_windows_scale(self.app)
        self.execv.assert_not_called()

    def test_invalid_scale_is_ignored(self):
        for value in (b'', b'error', b'0', b'900'):
            with self.subTest(value=value):
                self.run.return_value = SimpleNamespace(stdout=value)
                _match_windows_scale(self.app)
        self.execv.assert_not_called()

    def test_missing_windows_interop_is_ignored(self):
        self.which.return_value = None
        _match_windows_scale(self.app)
        self.run.assert_not_called()
