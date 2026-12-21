"""Check actual Qt dock geometry, including placement from floating windows."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QMainWindow

from waydock import Dashboard


class ArrangementWindow(QMainWindow):
    move_dock = Dashboard.move_dock
    place_dock = Dashboard.place_dock
    fill_arrange = Dashboard.fill_arrange
    add = Dashboard.add

    def __init__(self):
        super().__init__()
        self.setDockNestingEnabled(True)
        self.setAnimated(False)
        self.resize(1200, 800)
        self.page = 1
        self.docks = []
        self.m_arr = self.menuBar().addMenu('Arrange panels')
        for i in range(4):
            dock = QDockWidget(f'Panel {i}', self)
            dock.setObjectName(f'panel-{i}')
            dock.setWidget(QLabel('Panel content'))
            self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea if i == 0 else
                               Qt.DockWidgetArea.RightDockWidgetArea, dock)
            self.docks.append(dock)

    def page_docks(self, _):
        return self.docks


class DockingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = ArrangementWindow()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def settle(self):
        self.app.processEvents()

    def test_new_right_column_spans_the_existing_stack(self):
        left, top, bottom, moved = self.window.docks
        self.window.move_dock(moved, Qt.DockWidgetArea.RightDockWidgetArea, Qt.Orientation.Horizontal)
        self.settle()
        self.assertEqual(top.x(), bottom.x())
        self.assertLess(top.geometry().bottom(), bottom.y())
        self.assertLess(top.geometry().right(), moved.x())
        self.assertEqual(moved.y(), top.y())
        self.assertEqual(moved.geometry().bottom(), bottom.geometry().bottom())
        self.assertEqual(moved.height(), left.height())

    def test_new_left_column_from_floating_panel(self):
        left, top, bottom, moved = self.window.docks
        moved.setFloating(True)
        self.settle()
        self.window.move_dock(moved, Qt.DockWidgetArea.LeftDockWidgetArea, Qt.Orientation.Horizontal)
        self.settle()
        self.assertFalse(moved.isFloating())
        self.assertEqual(self.window.dockWidgetArea(moved), Qt.DockWidgetArea.LeftDockWidgetArea)
        self.assertEqual(moved.y(), left.y())
        self.assertEqual(moved.height(), left.height())
        self.assertFalse(moved.geometry().intersects(left.geometry()))
        self.assertEqual(top.x(), bottom.x())

    def test_repeating_new_column_creates_four_columns(self):
        left, top, third, fourth = self.window.docks
        for dock in (fourth, third):
            self.window.move_dock(dock, Qt.DockWidgetArea.RightDockWidgetArea, Qt.Orientation.Horizontal)
            self.settle()
        columns = sorted(self.window.docks, key=lambda dock: dock.x())
        for a, b in zip(columns, columns[1:]):
            self.assertLess(a.geometry().right(), b.x())
            self.assertEqual(a.height(), b.height())

    def test_move_to_existing_area_docks_floating_panel(self):
        moved = self.window.docks[-1]
        moved.setFloating(True)
        self.settle()
        self.window.move_dock(moved, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.settle()
        left = self.window.docks[0]
        self.assertFalse(moved.isFloating())
        self.assertEqual(moved.x(), left.x())
        self.assertLess(left.geometry().bottom(), moved.y())

    def test_relative_placement_docks_floating_source_and_target(self):
        target, source = self.window.docks[1], self.window.docks[-1]
        for mode in ('right', 'left', 'above', 'below', 'tab'):
            with self.subTest(mode=mode):
                target.setFloating(True)
                source.setFloating(True)
                self.settle()
                self.window.place_dock(source, target, mode)
                self.settle()
                self.assertFalse(source.isFloating())
                self.assertFalse(target.isFloating())
                if mode == 'right':
                    self.assertGreater(source.x(), target.geometry().right())
                elif mode == 'left':
                    self.assertLess(source.geometry().right(), target.x())
                elif mode == 'above':
                    self.assertLess(source.geometry().bottom(), target.y())
                elif mode == 'below':
                    self.assertGreater(source.y(), target.geometry().bottom())
                else:
                    self.assertIn(source, self.window.tabifiedDockWidgets(target))

    def test_new_column_saved_layout_restores(self):
        moved = self.window.docks[-1]
        self.window.move_dock(moved, Qt.DockWidgetArea.RightDockWidgetArea, Qt.Orientation.Horizontal)
        self.settle()
        expected = [dock.geometry() for dock in self.window.docks]
        state = self.window.saveState()
        self.window.move_dock(moved, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.settle()
        self.assertTrue(self.window.restoreState(state))
        self.settle()
        self.assertEqual([dock.geometry() for dock in self.window.docks], expected)

    def test_menu_action_creates_new_column(self):
        self.window.fill_arrange()
        panel_menu = self.window.m_arr.actions()[-1].menu()
        action = next(a for a in panel_menu.actions() if a.text() == 'New column in right dock area')
        action.trigger()
        self.settle()
        top, moved = self.window.docks[1], self.window.docks[-1]
        self.assertLess(top.geometry().right(), moved.x())
        self.assertGreater(moved.height(), top.height())


if __name__ == '__main__':
    unittest.main()
