"""Exercise notification wiring in a real application with an isolated profile."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


class NotificationStartupTests(unittest.TestCase):
    def test_banner_icons_fit_and_keep_menu_artwork_at_display_scales(self):
        # Scaling is fixed when QApplication starts, so each scale needs a process.
        script = r'''
from types import SimpleNamespace
from qt_api import QApplication, Qt, QColor
# Qt6 is always high-DPI and newer bindings drop these attributes.
for name in ('AA_EnableHighDpiScaling', 'AA_UseHighDpiPixmaps'):
    if hasattr(Qt, name):
        QApplication.setAttribute(getattr(Qt, name))
app = QApplication([])
from windows.notifications import NotificationBanner, banner_colors, notification_icon
for kind in ('feedback', 'rating', 'update'):
    banner = NotificationBanner(None, kind, 'Open', lambda: None, lambda: None,
                                str, icon_name=kind)
    for name in ('Cosmic Dusk', 'Humanity: Dark', 'Retro'):
        theme = SimpleNamespace(name=name)
        colors = banner_colors(banner, theme, kind)
        banner.apply_colors(colors, theme)
        assert banner.close_button.text() == ""
        close = banner.close_button.icon().pixmap(banner.close_button.iconSize())
        assert not close.isNull(), (kind, name)
        assert close.width() / close.devicePixelRatioF() == 14
        assert close.height() / close.devicePixelRatioF() == 14
        close_image = close.toImage()
        assert any(close_image.pixelColor(x, y).alpha() > 128
                   for y in range(close_image.height()) for x in range(close_image.width()))
        pixmap = banner.symbol.pixmap()
        assert not pixmap.isNull(), (kind, name)
        ratio = pixmap.devicePixelRatioF()
        assert pixmap.width() / ratio == banner.symbol.width(), (kind, name, ratio)
        assert pixmap.height() / ratio == banner.symbol.height(), (kind, name, ratio)
        source = notification_icon(banner, kind, theme).pixmap(banner.symbol.size()).toImage()
        actual = pixmap.toImage()
        assert source.size() == actual.size()
        expected = QColor(colors.get('icon', colors['text']))
        visible = 0
        for y in range(actual.height()):
            for x in range(actual.width()):
                pixel = actual.pixelColor(x, y)
                assert pixel.alpha() == source.pixelColor(x, y).alpha()
                if pixel.alpha() > 128:
                    visible += 1
                    for channel in ('red', 'green', 'blue'):
                        assert abs(getattr(pixel, channel)() - getattr(expected, channel)()) <= 2
        assert visible > 0, (kind, name)
'''
        # Preserve explicitly selected engine bindings alongside LD_LIBRARY_PATH.
        source = str(Path(__file__).resolve().parents[1])
        for scale in ('1', '1.5', '2'):
            with self.subTest(scale=scale):
                env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (source, os.environ.get("PYTHONPATH")))), QT_QPA_PLATFORM='offscreen',
                           QT_SCALE_FACTOR=scale)
                result = subprocess.run([sys.executable, '-c', script], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        universal_newlines=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_help_shortcuts_and_three_themes(self):
        # A subprocess isolates OpenShotApp from other tests' QApplication stubs.
        script = r'''
import importlib
import os
import tempfile
import traceback
from unittest.mock import patch
from classes import info, version

profile_dir = tempfile.TemporaryDirectory(prefix="openshot-notification-test-")
original = info.USER_PATH
profile = os.path.join(profile_dir.name, ".openshot_qt")
for key, value in list(vars(info).items()):
    if isinstance(value, str) and value.startswith(original):
        setattr(info, key, profile + value[len(original):])
info._path_defaults = {key: profile + value[len(original):]
                       for key, value in info._path_defaults.items()}
info.setup_userdirs()
info.FEEDBACK_PREVIEW = os.environ["TEST_STORE_INSTALL"] == "0"
info.RATING_PREVIEW = os.environ["TEST_STORE_INSTALL"] == "1"
info.UPDATE_PREVIEW = True
version.get_current_Version = lambda: None
from classes.app import OpenShotApp
from qt_api import QTimer, Qt, QT_API
binding = {"pyqt5": "PyQt5", "pyqt6": "PyQt6", "pyside6": "PySide6"}[QT_API]
QTest = importlib.import_module(binding + ".QtTest").QTest
app = OpenShotApp([], mode="unittest")
app.settings.set("tutorial_enabled", False)
app.settings.set("unique_install_id", "preview-only")
app.settings.set("send_metrics", False)
passed = False

def verify():
    global passed
    try:
        window = app.window
        area = window.notification_area
        assert set(area.banners) == {"feedback", "update"}
        assert window.actionShareFeedback.shortcut().toString() == "F8"
        assert window.actionUpdate.shortcut().toString() == "F9"
        actions = window.menuHelp.actions()
        start = actions.index(window.actionShareFeedback)
        assert actions[start - 1].isSeparator()
        store = os.environ["TEST_STORE_INSTALL"] == "1"
        if store:
            assert actions[start + 1] is window.actionLeaveRating
            assert window.actionLeaveRating.shortcut().toString() == "F10"
        else:
            assert not hasattr(window, "actionLeaveRating")
        update = actions.index(window.actionUpdate)
        assert update == start + (2 if store else 1)
        assert actions[update + 1].isSeparator()
        assert actions[update + 2] is window.actionAbout
        for theme in ("Cosmic Dusk", "Humanity: Dark", "Retro"):
            app.theme_manager.apply_theme(theme)
            app.processEvents()
            app.processEvents()
            assert area.toolbar.width() >= window.width() * .95, theme
            assert area.toolbar.y() >= window.toolBar.geometry().bottom(), theme
            for action in (window.actionShareFeedback, window.actionUpdate):
                assert not action.icon().pixmap(24, 24).isNull(), theme
        window.activateWindow()
        app.processEvents()
        if store:
            with patch("windows.feedback.QDesktopServices.openUrl", return_value=True) as opened:
                QTest.keyClick(window, Qt.Key_F10)
                app.processEvents()
                opened.assert_called_once()
                assert opened.call_args[0][0].toString() == "ms-windows-store://review/?ProductId=9P6R2PMH4C04"
                assert set(area.banners) == {"feedback", "update"}
        with patch("windows.feedback.QDesktopServices.openUrl", return_value=True) as opened:
            QTest.keyClick(window, Qt.Key_F8)
            app.processEvents()
            assert opened.call_count == 1
            assert set(area.banners) == {"feedback", "update"}
            area.banners["feedback"].primary.click()
            assert opened.call_count == 2
        assert set(area.banners) == {"update"}
        with patch("windows.main_window.webbrowser.open", return_value=True) as opened:
            QTest.keyClick(window, Qt.Key_F9)
            app.processEvents()
            assert opened.call_count == 1
        assert not area.banners
        assert area.toolbar.isHidden()
        assert not app.settings.get("feedback-shown")
        assert not app.settings.get("dismissed-update-version")
        passed = True
    except Exception:
        traceback.print_exc()
    finally:
        app.quit()

from classes.distribution import get_distribution_info
distribution = get_distribution_info()
if os.environ["TEST_STORE_INSTALL"] == "1":
    distribution.update(platform="windows", package_type="msix", official=True)
with patch("windows.feedback.get_distribution_info", return_value=distribution):
    # Wait for the invitation timer and queued update banner, even on slow builders.
    from tests.gui_test_helpers import run_gui_workflow
    run_gui_workflow(app, verify, ready=lambda: (
        app.window.feedback_controller.presented
        and "update" in app.window.notification_area.banners))
assert passed, "Notification startup checks failed"
'''
        source = str(Path(__file__).resolve().parents[1])
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (source, os.environ.get("PYTHONPATH")))), QT_QPA_PLATFORM="offscreen",
                   QT_QUICK_BACKEND="software")
        for store in ("0", "1"):
            with self.subTest(store=store):
                env["TEST_STORE_INSTALL"] = store
                result = subprocess.run([sys.executable, "-c", script], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        universal_newlines=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout[-16000:])
