"""Tests for main-window startup state handling."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from qt_api import QObject, Qt, isdeleted

from classes.app import OpenShotApp, destroy_main_window


class FakeWindow:
    def __init__(self, state):
        self.state = state
        self.calls = []

    def windowState(self):
        return self.state

    def show(self):
        self.calls.append("show")

    def showMaximized(self):
        self.calls.append("showMaximized")

    def showFullScreen(self):
        self.calls.append("showFullScreen")

    def showNormal(self):
        self.calls.append("showNormal")

    def _restore_saved_window_state(self):
        self.calls.append("restoreState")


class AppWindowStateTests(unittest.TestCase):
    def test_restored_maximized_window_is_shown_maximized(self):
        window = FakeWindow(Qt.WindowMaximized)

        with patch(
                "classes.app.QTimer.singleShot",
                lambda _delay, callback: callback()):
            OpenShotApp._show_main_window(window)

        self.assertEqual(
            window.calls,
            ["show", "showNormal", "showMaximized", "restoreState"])

    def test_restored_fullscreen_window_is_shown_fullscreen(self):
        window = FakeWindow(Qt.WindowFullScreen)

        with patch(
                "classes.app.QTimer.singleShot",
                lambda _delay, callback: callback()):
            OpenShotApp._show_main_window(window)

        self.assertEqual(
            window.calls,
            ["show", "showNormal", "showFullScreen", "restoreState"])

    def test_normal_window_uses_plain_show(self):
        window = FakeWindow(Qt.WindowNoState)

        with patch(
                "classes.app.QTimer.singleShot",
                lambda _delay, callback: callback()):
            OpenShotApp._show_main_window(window)

        self.assertEqual(window.calls, ["show", "restoreState"])


class AppExitTests(unittest.TestCase):
    def run_exit_handler(self, binding, app):
        with patch("classes.app.QT_API", binding), patch("classes.app.get_app", return_value=app):
            destroy_main_window()

    def test_pyqt5_exit_destroys_the_main_window_once(self):
        window = QObject()
        app = SimpleNamespace(window=window)

        self.run_exit_handler("pyqt5", app)
        self.assertTrue(isdeleted(window))
        # A second exit handler run, or a window Qt already destroyed, is harmless.
        self.run_exit_handler("pyqt5", app)

    def test_exit_without_a_window_is_harmless(self):
        self.run_exit_handler("pyqt5", SimpleNamespace())
        self.run_exit_handler("pyqt5", None)

    def test_other_bindings_keep_their_own_exit_order(self):
        window = QObject()

        self.run_exit_handler("pyqt6", SimpleNamespace(window=window))
        self.assertFalse(isdeleted(window))


if __name__ == "__main__":
    unittest.main()
