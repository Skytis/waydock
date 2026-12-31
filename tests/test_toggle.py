"""Check hide and Plasma toggle modes and settings compatibility."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow

import waydock
from plasma_toggle import PlasmaToggle, PlasmaUnavailable


class ToggleWindow(waydock.Dashboard):
    """Use the actual toggle methods without browser or portal initialization."""
    def __init__(self):
        QMainWindow.__init__(self)
        self.cfg = {'toggle_mode': 'plasma'}
        self.ghost, self.ghosted = False, []
        self.plasma = PlasmaToggle()
        self.stub = Mock()
        self.activation_requests = 0
        self.panel = self.add_panel()

    def add_panel(self):
        panel = QDockWidget('Floating panel', self)
        panel.setWidget(QLabel('Content'))
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, panel)
        panel.setFloating(True)
        return panel

    def activateWindow(self):
        self.activation_requests += 1

    def closeEvent(self, event):
        QMainWindow.closeEvent(self, event)


class ToggleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = ToggleWindow()
        self.window.plasma = Mock(spec=PlasmaToggle)
        self.window.show()
        self.window.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_plasma_toggle_keeps_qt_windows_mapped_without_activation(self):
        self.window.toggle_ghost()
        self.window.plasma.run.assert_called_once_with(restore=False)
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.panel.isVisible())
        self.assertEqual(self.window.windowOpacity(), 1.0)
        self.assertEqual(self.window.activation_requests, 0)
        self.window.stub.show_minimized.assert_not_called()

    def test_default_mode_still_hides_both_windows(self):
        self.window.cfg = {}
        self.window.toggle_ghost()
        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.window.panel.isVisible())
        self.window.toggle_ghost()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.panel.isVisible())

    def test_explicit_show_requests_kwin_restore_then_focus(self):
        self.window.show_window()
        self.window.plasma.run.assert_called_once_with(restore=True)
        self.assertEqual(self.window.activation_requests, 1)

    def test_unavailable_plasma_does_not_fall_back_to_hiding(self):
        self.window.plasma.run.side_effect = PlasmaUnavailable('Not supported')
        self.window.toggle_ghost()
        self.assertFalse(self.window.ghost)
        self.assertTrue(self.window.isVisible())
        self.assertIn('Not supported', self.window.statusBar().currentMessage())

    def test_existing_configuration_keeps_hide_as_default(self):
        cfg = waydock.default_config()
        del cfg['toggle_mode']
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps(cfg))
            with patch.object(waydock, 'CONFIG', str(path)):
                loaded = waydock.load_config()
        self.assertEqual(loaded['toggle_mode'], 'hide')

    def test_old_transparency_configuration_falls_back_to_hide(self):
        cfg = waydock.default_config() | {'toggle_mode': 'transparency', 'toggle_opacity': 0}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps(cfg))
            with patch.object(waydock, 'CONFIG', str(path)):
                loaded = waydock.load_config()
        self.assertEqual(loaded['toggle_mode'], 'hide')
        self.assertNotIn('toggle_opacity', loaded)

    def test_settings_round_trip_preserves_original_until_saved(self):
        cfg = waydock.default_config()
        dialog = waydock.SettingsDialog(cfg)
        dialog.toggle_mode.setCurrentIndex(dialog.toggle_mode.findData('plasma'))
        saved = dialog.result()
        self.assertEqual(saved['toggle_mode'], 'plasma')
        self.assertEqual(cfg['toggle_mode'], 'hide')
        dialog.deleteLater()

    def test_kwin_skips_occupied_script_paths_and_unloads_only_its_helpers(self):
        helper = PlasmaToggle()
        names, runs, unloaded = [], [], []

        def call(path, interface, method, arguments):
            if method == 'Introspect':
                self.assertEqual(path, '/Scripting')
                return ['<node><node name="Script2"/><node name="Script3"/></node>']
            if method == 'loadScript':
                names.append(arguments[1])
                return [1 + len(names)]
            if method == 'run':
                runs.append(path)
            if method == 'unloadScript':
                unloaded.append(arguments[0])

        with patch.object(helper, 'ensure_available'), patch.object(helper, 'call', side_effect=call):
            helper.run()
        self.assertEqual(runs, ['/Scripting/Script4'])
        self.assertEqual(len(set(names)), 3)
        self.assertEqual(unloaded, names[::-1])

    def test_kwin_repeated_occupied_id_fails_without_running_another_script(self):
        helper = PlasmaToggle()
        calls = []

        def call(path, interface, method, arguments):
            calls.append(method)
            if method == 'Introspect':
                return ['<node><node name="Script1"/></node>']
            if method == 'loadScript':
                return [1]

        with patch.object(helper, 'ensure_available'), patch.object(helper, 'call', side_effect=call):
            with self.assertRaisesRegex(PlasmaUnavailable, 'free script ID'):
                helper.run()
        self.assertEqual(calls, ['Introspect', 'loadScript', 'loadScript', 'unloadScript', 'unloadScript'])

    def test_kwin_helper_is_unloaded_and_file_removed_after_run_failure(self):
        helper = PlasmaToggle()
        seen_paths = []
        calls = []
        def call(path, interface, method, arguments):
            calls.append(method)
            if method == 'Introspect':
                return ['<node/>']
            if method == 'loadScript':
                script_path = Path(arguments[0])
                seen_paths.append(script_path)
                self.assertEqual(script_path.stat().st_mode & 0o777, 0o600)
                return [7]
            if method == 'run':
                raise PlasmaUnavailable('Test failure')
            return [True]
        with patch.object(helper, 'ensure_available'), patch.object(helper, 'call', side_effect=call):
            with self.assertRaises(PlasmaUnavailable):
                helper.run()
        self.assertEqual(calls[-1], 'unloadScript')
        self.assertFalse(seen_paths[0].exists())


if __name__ == '__main__':
    unittest.main()
