"""
 @file
 @brief This file contains unit tests for selected main window flows
 @author Jonathan Thomas <jonathan@openshot.org>

 @section LICENSE

 Copyright (c) 2008-2026 OpenShot Studios, LLC
 (http://www.openshotstudios.com). This file is part of
 OpenShot Video Editor (http://www.openshot.org), an open-source project
 dedicated to delivering high quality video editing and animation solutions
 to the world.

 OpenShot Video Editor is free software: you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.

 OpenShot Video Editor is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

 You should have received a copy of the GNU General Public License
 along with OpenShot Library.  If not, see <http://www.gnu.org/licenses/>.
 """

import importlib
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from contextlib import ExitStack
from datetime import datetime, timedelta
from unittest.mock import MagicMock, Mock, patch

import openshot

PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if PATH not in sys.path:
    sys.path.append(PATH)

from qt_api import QByteArray, QCoreApplication, QEvent, QKeySequence, Qt
from qt_api import QContextMenuEvent, QMouseEvent, QPoint, QPointF, QRect, QTabBar
from qt_api import QApplication, QDialog, QDockWidget, QMainWindow, QMenu, QStandardItem, QStandardItemModel, QUrl
from qt_api import QObject, pyqtSignal, pyqtSlot

from classes import qt_types
from classes.project_data import ProjectDataStore
from classes.settings import SettingStore
from classes.updates import UpdateManager
from tests.qt_test_app import ensure_app_state as ensure_qt_app_state, get_or_create_app

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)


class DummySettings:
    actionType = types.SimpleNamespace(LOAD="load", SAVE="save")

    def __init__(self):
        self.values = {
            "recent_projects": [],
            "history-limit": 20,
            "recovery-limit": 10,
            "default-profile": "HD 720p 30 fps",
            "default-samplerate": 48000,
            "default-channels": 2,
        }
        self.default_paths = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def getDefaultPath(self, action):
        return self.default_paths.get(action, "")

    def setDefaultPath(self, action, path):
        self.default_paths[action] = path


class DummyApp(QApplication):
    def __init__(self):
        super().__init__([])
        self.settings = DummySettings()
        self.project = None
        self.updates = None
        self.window = None
        self.logger_libopenshot = None

    def get_settings(self):
        return self.settings

    def _tr(self, text):
        return text


def ensure_app_state(app):
    return ensure_qt_app_state(
        app,
        DummySettings,
        project_factory=ProjectDataStore,
        updates_factory=UpdateManager,
        extra_attrs={"window": None, "logger_libopenshot": None},
    )


class SignalRecorder:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


class FakeDock:
    def __init__(self, name="", height=100, width=200, area=Qt.TopDockWidgetArea):
        self._name = name
        self._height = height
        self._width = width
        self._area = area
        self._minimum_height = 0
        self._maximum_height = 16777215
        self._minimum_width = 0
        self._maximum_width = 16777215
        self.fixed_heights = []
        self.fixed_widths = []

    def objectName(self):
        return self._name

    def height(self):
        return self._height

    def width(self):
        return self._width

    def minimumHeight(self):
        return self._minimum_height

    def maximumHeight(self):
        return self._maximum_height

    def minimumWidth(self):
        return self._minimum_width

    def maximumWidth(self):
        return self._maximum_width

    def setFixedHeight(self, height):
        self.fixed_heights.append(height)
        self._height = height
        self._minimum_height = height
        self._maximum_height = height

    def setFixedWidth(self, width):
        self.fixed_widths.append(width)
        self._width = width
        self._minimum_width = width
        self._maximum_width = width

    def setMinimumHeight(self, height):
        self._minimum_height = height

    def setMaximumHeight(self, height):
        self._maximum_height = height

    def setMinimumWidth(self, width):
        self._minimum_width = width

    def setMaximumWidth(self, width):
        self._maximum_width = width


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app, cls._owns_app = get_or_create_app(DummyApp)
        cls.app = ensure_app_state(app)
        metrics = types.ModuleType("classes.metrics")
        metrics.track_metric_session = lambda *args, **kwargs: None
        metrics.track_metric_screen = lambda *args, **kwargs: None
        metrics.track_metric_error = lambda *args, **kwargs: None
        previous_metrics = sys.modules.get("classes.metrics")

        def restore_metrics():
            if previous_metrics is None:
                sys.modules.pop("classes.metrics", None)
            else:
                sys.modules["classes.metrics"] = previous_metrics

        cls.addClassCleanup(restore_metrics)
        sys.modules["classes.metrics"] = metrics
        sys.modules.pop("windows.views.timeline", None)
        sys.modules.pop("windows.main_window", None)
        sys.modules.pop("windows.views.properties_tableview", None)
        sys.modules.pop("windows.models.properties_model", None)
        cls.main_window_module = importlib.import_module("windows.main_window")
        cls.properties_tableview_module = importlib.import_module("windows.views.properties_tableview")
        cls.properties_model_module = importlib.import_module("windows.models.properties_model")

    def test_close_does_not_discard_project_after_failed_or_cancelled_save(self):
        self.app.project = types.SimpleNamespace(needs_save=lambda: True)
        event = types.SimpleNamespace(accept=Mock(), ignore=Mock())
        window = types.SimpleNamespace(actionSave_trigger=Mock(), shutting_down=False)
        with patch.object(self.main_window_module.QMessageBox, "question", return_value=self.main_window_module.QMessageBox.Yes), \
                patch.object(self.main_window_module.MainWindow, "_shutdown") as shutdown:
            self.main_window_module.MainWindow.closeEvent(window, event)
            shutdown.assert_not_called()
        event.ignore.assert_called_once()
        event.accept.assert_not_called()

    def test_recovery_pruning_preserves_same_basename_from_another_folder(self):
        from classes.project_recovery import archive_previous_version
        with tempfile.TemporaryDirectory() as directory:
            recovery = os.path.join(directory, "recovery")
            projects = []
            for name in ("first", "second"):
                folder = os.path.join(directory, name)
                os.mkdir(folder)
                path = os.path.join(folder, "project.osp")
                with open(path, "w") as stream:
                    stream.write('{}')
                projects.append(path)
            first = archive_previous_version(projects[0], recovery, 100)
            second = archive_previous_version(projects[1], recovery, 200)
            with patch.object(self.main_window_module.info, "RECOVERY_PATH", recovery):
                self.main_window_module.MainWindow.manage_recovery_files(
                    types.SimpleNamespace(), 0, 0, "project", source_path=projects[0])
            self.assertFalse(os.path.exists(first))
            self.assertTrue(os.path.exists(second))

    def test_disabled_recovery_does_not_create_or_prune_archives(self):
        with patch("classes.project_recovery.archive_previous_version") as archive:
            self.main_window_module.MainWindow.save_recovery(types.SimpleNamespace(), "existing.osp", 0)
        archive.assert_not_called()

    def test_save_stops_when_previous_version_cannot_be_archived(self):
        self.app.project = types.SimpleNamespace(save=Mock())
        self.app.updates = types.SimpleNamespace(save_history=Mock())
        window = types.SimpleNamespace(lock=threading.Lock(),
            save_recovery=Mock(side_effect=OSError("disk full")),
            ProjectSaved=SignalRecorder(), ProjectSaveFailed=SignalRecorder())
        result = self.main_window_module.MainWindow.save_project(window, "existing.osp")
        self.assertFalse(result)
        self.app.project.save.assert_not_called()
        self.assertFalse(window._saving_project)

    def test_failed_open_offers_recovery_before_touching_active_project(self):
        active = {"keep": "active project"}
        self.app.project = types.SimpleNamespace(
            _data=active, read_project_candidate=Mock(side_effect=ValueError("line 4, column 2")))
        window = types.SimpleNamespace(clear_temporary_files=Mock())
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "broken.osp")
            with open(path, "w") as stream:
                stream.write('{"clips": [')
            with patch.object(self.main_window_module.MainWindow, "_offer_project_recovery") as offer:
                self.main_window_module.MainWindow.open_project(window, path)
            offer.assert_called_once()
            self.assertEqual(offer.call_args[0][1], path)
        window.clear_temporary_files.assert_not_called()
        self.assertIs(self.app.project._data, active)

    def test_recovery_copy_chooses_filename_and_attempts_open_without_a_file_dialog(self):
        data = {"clips": [], "files": [], "layers": []}
        window = types.SimpleNamespace(open_project=Mock(return_value=True))
        module = self.main_window_module
        with patch.object(module, "show_save_file_dialog") as picker, \
                patch("classes.project_recovery.save_recovery_automatically", return_value="/tmp/recovered.osp") as save:
            self.assertTrue(module.MainWindow._save_recovered_project(window, "/tmp/broken.osp", data))
            save.assert_called_once_with(data, "/tmp/broken.osp")
            window.open_project.assert_called_once_with("/tmp/recovered.osp", recovering=True)
            picker.assert_not_called()

    def test_failed_recovery_write_does_not_attempt_to_open_the_destination(self):
        window = types.SimpleNamespace(open_project=Mock())
        with patch("classes.project_recovery.save_recovery_automatically", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.main_window_module.MainWindow._save_recovered_project(window, "/tmp/broken.osp", {})
        window.open_project.assert_not_called()

    def test_failed_open_connects_inline_backup_choice_to_archive_validation(self):
        module = self.main_window_module
        with tempfile.TemporaryDirectory() as directory:
            original = os.path.join(directory, "broken.osp")
            archive = os.path.join(directory, "123-broken.zip")
            data = {"clips": [], "files": [], "layers": []}
            with zipfile.ZipFile(archive, "w") as stream:
                stream.writestr("broken.osp", json.dumps(data))
            with patch("windows.project_recovery.ProjectRecoveryDialog") as dialog, \
                    patch("classes.project_recovery.previous_versions", return_value=[archive]):
                dialog.return_value.exec_.return_value = False
                window = types.SimpleNamespace()
                module.MainWindow._offer_project_recovery(window, original, ValueError("Invalid JSON"))
                self.assertEqual(dialog.call_args.kwargs['restore'](archive), (data, []))
            self.assertFalse(os.path.exists(original))

    def test_project_loading_blocks_autosave_and_scope_dispatch(self):
        module = self.main_window_module
        window = types.SimpleNamespace(_project_loading=True)
        with patch.object(module, "get_app") as get_app:
            module.MainWindow.auto_save_project(window)
            module.MainWindow._run_scope_analysis(window)
            get_app.assert_not_called()

    def test_project_loading_blocks_preview_refresh(self):
        from windows.preview_thread import PlayerWorker
        worker = types.SimpleNamespace(parent=types.SimpleNamespace(_project_loading=True))
        PlayerWorker.refreshFrame(worker)

    def _autosave_fixture(self, path):
        project = self.app.project
        project.current_filepath = path
        project.has_unsaved_changes = True
        project._data["extra"] = {"title": "日本語", "points": [{"x": 1, "y": 2}]}
        updates = types.SimpleNamespace(data_version=7, export_history=MagicMock(
            return_value={"undo": [{"value": {"nested": [1, 2]}}], "redo": []}))
        app = types.SimpleNamespace(project=project, updates=updates,
                                    get_settings=DummySettings, _tr=lambda text: text)
        window = types.SimpleNamespace(
            last_auto_save_data_version=6, save_recovery=MagicMock(),
            ProjectSaved=MagicMock(), ProjectSaveFailed=MagicMock(), AutoSaveFinished=SignalRecorder())
        return app, window

    def _start_autosave(self, app, window):
        module = self.main_window_module
        backup = (os.path.join(os.path.dirname(app.project.current_filepath), "backup.osp")
                  if app.project.current_filepath else module.info.BACKUP_FILE)
        with patch.object(module, "get_app", return_value=app), patch.object(module.threading, "Thread"), patch.object(
                module.info, "BACKUP_FILE", backup):
            module.MainWindow.auto_save_project(window)
        return getattr(window, "_autosave_job", None)

    def _finish_autosave(self, app, window, job, error=""):
        with patch.object(self.main_window_module, "get_app", return_value=app):
            self.main_window_module.MainWindow._on_autosave_finished(window, job, error)

    def test_autosave_failures_preserve_backup_and_retry_without_an_edit(self):
        module = self.main_window_module
        for named in (False, True):
            for stage in ("capture", "start", "write"):
                with self.subTest(named=named, stage=stage), tempfile.TemporaryDirectory() as directory:
                    path = os.path.join(directory, "project.osp") if named else None
                    backup = os.path.join(directory, "backup.osp")
                    for filename in [backup] + ([path] if path else []):
                        with open(filename, "w") as stream:
                            stream.write('{"last_good": true}')
                    app, window = self._autosave_fixture(path)
                    with patch.object(module.info, "BACKUP_FILE", backup):
                        if stage == "capture":
                            with patch.object(app.project, "capture_save_snapshot", side_effect=MemoryError()):
                                self._start_autosave(app, window)
                        elif stage == "start":
                            with patch.object(module, "get_app", return_value=app), patch.object(
                                    module.threading.Thread, "start", side_effect=RuntimeError("cannot start")):
                                module.MainWindow.auto_save_project(window)
                        else:
                            job = self._start_autosave(app, window)
                            self.assertEqual(window.last_auto_save_data_version, 6)
                            with patch.object(ProjectDataStore, "write_save_snapshot", side_effect=OSError("disk full")):
                                module.MainWindow._write_autosave(window, job)
                            completed_job, error = window.AutoSaveFinished.calls[-1]
                            self._finish_autosave(app, window, completed_job, error)
                        self.assertIsNone(window._autosave_job)
                        self.assertEqual(window.last_auto_save_data_version, 6)
                        window.ProjectSaveFailed.emit.assert_called_once()
                        window.ProjectSaved.emit.assert_not_called()
                        for filename in [backup] + ([path] if path else []):
                            with open(filename) as stream:
                                self.assertEqual(json.load(stream), {"last_good": True})
                        job = self._start_autosave(app, window)
                        self.assertIsNotNone(job)
                        self._finish_autosave(app, window, job)
                        self.assertEqual(window.last_auto_save_data_version, 7)
                        self.assertEqual(os.path.exists(backup), not named)
                        self.assertIsNone(self._start_autosave(app, window))

    def test_autosave_owns_project_and_history_and_does_not_clear_new_edits(self):
        module = self.main_window_module
        with tempfile.TemporaryDirectory() as directory:
            app, window = self._autosave_fixture(os.path.join(directory, "project.osp"))
            job = self._start_autosave(app, window)
            self.assertIs(self._start_autosave(app, window), job)  # one in flight
            app.project._data["extra"]["points"][0]["y"] = 99  # no revision notification
            app.updates.export_history.return_value["undo"][0]["value"]["nested"].append(3)
            snapshot = job.snapshot.decode()
            self.assertEqual(snapshot["extra"]["points"][0]["y"], 2)
            self.assertEqual(snapshot["history"]["undo"][0]["value"]["nested"], [1, 2])
            # Exercise real serialization and atomic replacement on detached data.
            module.MainWindow._write_autosave(window, job)
            completed_job, error = window.AutoSaveFinished.calls[-1]
            self.assertEqual(error, "")
            with open(job.file_path) as stream:
                self.assertEqual(json.load(stream)["extra"], snapshot["extra"])
            self._finish_autosave(app, window, completed_job, error)
            self.assertTrue(app.project.has_unsaved_changes)
            next_job = self._start_autosave(app, window)
            self.assertIsNotNone(next_job)
            self.assertEqual(next_job.version, job.version)
            self.assertEqual(next_job.snapshot.decode()["extra"]["points"][0]["y"], 99)
            app.updates.data_version += 1
            self._finish_autosave(app, window, next_job)
            self.assertEqual(window.last_auto_save_data_version, 7)
            self.assertIsNotNone(self._start_autosave(app, window))

    def test_stale_autosave_completion_cannot_acknowledge_a_different_project(self):
        for change in ("root", "path", "project"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                app, window = self._autosave_fixture(os.path.join(directory, "project.osp"))
                backup = os.path.join(directory, "backup.osp")
                with open(backup, "w") as stream:
                    stream.write("backup")
                with patch.object(self.main_window_module.info, "BACKUP_FILE", backup):
                    job = self._start_autosave(app, window)
                if change == "root":
                    app.project._data = dict(app.project._data)
                elif change == "path":
                    app.project.current_filepath = "other.osp"
                else:
                    app.project = types.SimpleNamespace()
                self._finish_autosave(app, window, job)
                self.assertEqual(window.last_auto_save_data_version, 6)
                self.assertTrue(os.path.exists(backup))
                window.ProjectSaved.emit.assert_not_called()
                self.assertIsNone(window._autosave_job)

    def test_project_changes_defer_while_autosave_finishes(self):
        module = self.main_window_module
        window = types.SimpleNamespace(_autosave_job=object())
        callback = MagicMock()
        with patch.object(module.QTimer, "singleShot") as timer:
            self.assertTrue(module.MainWindow._defer_during_autosave(window, callback))
            timer.assert_called_once_with(50, callback)
            callback.assert_not_called()
            with patch.object(module, "get_app") as app:
                module.MainWindow.open_project(window, "other.osp")
                app.assert_not_called()
                event = MagicMock()
                module.MainWindow.closeEvent(window, event)
                event.ignore.assert_called_once()
            window._autosave_job = None
            self.assertFalse(module.MainWindow._defer_during_autosave(window, callback))

    def test_autosave_skips_while_a_save_is_in_progress(self):
        module = self.main_window_module
        window = types.SimpleNamespace(_saving_project=True)
        with patch.object(module, "get_app") as app:
            module.MainWindow.auto_save_project(window)
            self.assertFalse(module.MainWindow.save_project(window, "project.osp"))
            app.assert_not_called()

        window = types.SimpleNamespace(_manual_save_thread=MagicMock())
        window._manual_save_thread.is_alive.return_value = True
        with patch.object(module, "get_app") as app:
            module.MainWindow.auto_save_project(window)
            app.assert_not_called()

    def test_autosave_worker_completion_runs_on_ui_thread_and_keeps_edits_dirty(self):
        module = self.main_window_module
        ui_thread = threading.get_ident()
        entered, release = threading.Event(), threading.Event()
        observed = []

        class Harness(QObject):
            AutoSaveFinished = pyqtSignal(object, str)
            ProjectSaved = pyqtSignal(str)
            ProjectSaveFailed = pyqtSignal(str, str)

            def __init__(self):
                super().__init__()
                self.last_auto_save_data_version = 6
                self.save_recovery = MagicMock()
                self.AutoSaveFinished.connect(self.finished, Qt.QueuedConnection)

            @pyqtSlot(object, str)
            def finished(self, job, error):
                observed.append(("completion", threading.get_ident(), error))
                module.MainWindow._on_autosave_finished(self, job, error)

        def write(*args, **kwargs):
            observed.append(("worker", threading.get_ident()))
            entered.set()
            if not release.wait(5):
                raise RuntimeError("Test did not release worker")

        with tempfile.TemporaryDirectory() as directory:
            app, _ = self._autosave_fixture(os.path.join(directory, "project.osp"))
            window = Harness()
            with patch.object(module, "get_app", return_value=app), patch.object(
                    module.info, "BACKUP_FILE", os.path.join(directory, "backup.osp")), patch.object(
                    ProjectDataStore, "write_save_snapshot", side_effect=write):
                module.MainWindow.auto_save_project(window)
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertEqual(window.last_auto_save_data_version, 6)
                    app.project._data["extra"]["title"] = "edited during write"
                    app.updates.data_version = 8
                    job = window._autosave_job
                    module.MainWindow.auto_save_project(window)
                    self.assertIs(window._autosave_job, job)
                finally:
                    release.set()
                    job.thread.join(5)
                deadline = time.monotonic() + 5
                while window._autosave_job is not None and time.monotonic() < deadline:
                    QCoreApplication.processEvents()
                self.assertIsNone(window._autosave_job)
                self.assertNotEqual(observed[0][1], ui_thread)
                self.assertEqual(observed[1], ("completion", ui_thread, ""))
                self.assertEqual(window.last_auto_save_data_version, 7)
                self.assertTrue(app.project.has_unsaved_changes)

    def test_save_as_waits_for_autosave_and_keeps_background_save_behavior(self):
        module = self.main_window_module
        window = types.SimpleNamespace(save_project=MagicMock())
        settings = MagicMock()
        app = types.SimpleNamespace(project=types.SimpleNamespace(current_filepath=None),
                                    get_settings=lambda: settings, _tr=lambda text: text)
        with patch.object(module, "get_app", return_value=app), patch.object(
                module, "show_save_file_dialog") as dialog, patch.object(
                module.threading, "Thread") as thread, patch.object(module.QTimer, "singleShot") as timer:
            module.MainWindow.actionSaveAs_trigger(window)
            callback = dialog.call_args[0][4]
            callback("")
            thread.assert_not_called()
            window._autosave_job = object()  # timer fired while the dialog was open
            callback("copy")
            thread.assert_not_called()
            window._autosave_job = None
            timer.call_args[0][1]()
            thread.assert_called_once_with(target=window.save_project, args=("copy.osp",), daemon=True)
            thread.return_value.start.assert_called_once()

    def test_track_stack_preserves_selected_track_across_renumbering(self):
        module = self.main_window_module
        layers = [
            {"id": "selected", "number": 1},
            {"id": "upper", "number": 1000000},
        ]

        class FakeTrack:
            def __init__(self, layer):
                self.id = layer["id"]
                self.data = layer

            @classmethod
            def get(cls, number=None, id=None):
                for layer in layers:
                    if number is not None and layer["number"] == number:
                        return cls(layer)
                    if id is not None and layer["id"] == id:
                        return cls(layer)
                return None

        helper = types.SimpleNamespace()
        helper._track_numbers = lambda: sorted(layer["number"] for layer in layers)
        helper.ensure_tracks_for_layers = lambda _layers: None

        def create_track_below(number):
            if min(helper._track_numbers()) <= 2:
                layers[0]["number"] = 2000000
                layers[1]["number"] = 3000000
                layers.append({"id": "lower-1", "number": 1000000})
                return 1000000
            new_number = int(number / 2)
            layers.append({"id": "lower-2", "number": new_number})
            return new_number

        helper.create_track_below = create_track_below

        with patch.object(module, "Track", FakeTrack):
            tracks = module.MainWindow.track_stack_from(helper, 1, 3)

        self.assertEqual(tracks, [2000000, 1000000, 500000])
        self.assertNotIn(1, tracks)

    def test_cosmic_play_toggle_uses_hidpi_svg_renderer_for_both_states(self):
        from themes.cosmic.theme import CosmicTheme

        button = types.SimpleNamespace(setIcon=MagicMock())
        icon_size = object()
        action_play = MagicMock()
        toolbar = types.SimpleNamespace(
            widgetForAction=lambda action: button if action is action_play else None,
            iconSize=lambda: icon_size,
        )
        theme = CosmicTheme.__new__(CosmicTheme)
        theme.app = types.SimpleNamespace(
            window=types.SimpleNamespace(videoToolbar=toolbar, actionPlay=action_play),
            _tr=lambda text: text,
        )
        theme.create_svg_icon = MagicMock(side_effect=["pause-icon", "play-icon"])

        theme.togglePlayIcon(True)
        pause_path, pause_size = theme.create_svg_icon.call_args[0]
        self.assertEqual(os.path.basename(pause_path), "tool-media-pause.svg")
        self.assertIs(pause_size, icon_size)
        button.setIcon.assert_called_with("pause-icon")
        action_play.setText.assert_called_with("Pause")
        action_play.setToolTip.assert_called_with("Pause")

        theme.togglePlayIcon(False)
        play_path, play_size = theme.create_svg_icon.call_args[0]
        self.assertEqual(os.path.basename(play_path), "tool-media-play.svg")
        self.assertIs(play_size, icon_size)
        button.setIcon.assert_called_with("play-icon")
        action_play.setText.assert_called_with("Play")
        action_play.setToolTip.assert_called_with("Play")

    def setUp(self):
        ensure_app_state(self.app)
        self.app.settings = DummySettings()
        self.app.window = None

    def tearDown(self):
        ensure_app_state(self.app)

    def test_manage_recovery_files_keeps_daily_and_historical_limits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recovery_dir = os.path.join(tmpdir, "recovery")
            os.mkdir(recovery_dir)

            with patch.object(self.main_window_module.info, "RECOVERY_PATH", recovery_dir):
                # Freeze the module clock so the retention logic and fixture
                # timestamps use the same notion of "today".
                now = datetime(2026, 3, 21, 12, 0, 0)

                class FixedDateTime(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        if tz is not None:
                            return tz.fromutc(now.replace(tzinfo=tz))
                        return now

                files = [
                    ("100-project.zip", now),
                    ("090-project.zip", now - timedelta(hours=1)),
                    ("080-project.zip", now - timedelta(days=1)),
                    ("070-project.zip", now - timedelta(days=2)),
                ]
                for name, dt in files:
                    path = os.path.join(recovery_dir, name)
                    with open(path, "w", encoding="utf-8") as handle:
                        handle.write("x")
                    ts = dt.timestamp()
                    os.utime(path, (ts, ts))

                fake_window = types.SimpleNamespace()
                with patch.object(self.main_window_module, "datetime", FixedDateTime):
                    self.main_window_module.MainWindow.manage_recovery_files(fake_window, 1, 1, "project")

                remaining = sorted(os.listdir(recovery_dir))
                self.assertEqual(remaining, ["080-project.zip", "100-project.zip"])

    def test_dock_style_scheduler_ignores_signal_payloads(self):
        starts = []
        callbacks = []

        class FakeSignal:
            def connect(self, callback):
                callbacks.append(callback)

        class FakeTimer:
            def __init__(self, parent=None):
                self.timeout = FakeSignal()

            def setSingleShot(self, enabled):
                pass

            def start(self, delay):
                starts.append(delay)

        fake_window = types.SimpleNamespace(
            _apply_scheduled_dock_style_update=lambda: None,
        )

        with patch.object(self.main_window_module, "QTimer", FakeTimer):
            self.main_window_module.MainWindow._schedule_dock_style_update(
                fake_window,
                True,
            )
            self.assertFalse(fake_window._dock_style_theme_changed)
            self.assertEqual(starts[-1], 150)

            self.main_window_module.MainWindow._schedule_dock_style_update(
                fake_window,
                theme_changed=True,
                delay=0,
            )
            self.assertTrue(fake_window._dock_style_theme_changed)
            self.assertEqual(starts[-1], 0)

    def test_dock_top_level_change_marks_interaction_and_restyles_immediately(self):
        calls = []
        fake_window = types.SimpleNamespace(
            _mark_dock_interaction_active=lambda: calls.append("interaction"),
            _schedule_dock_style_update=lambda **kwargs: calls.append(("style", kwargs)),
        )

        self.main_window_module.MainWindow._on_dock_top_level_changed(fake_window, True)

        self.assertEqual(calls, ["interaction", ("style", {"delay": 0})])

    def test_save_settings_uses_serialized_qt_state(self):
        timeline_dock = FakeDock("dockTimeline", height=240, area=Qt.BottomDockWidgetArea)
        video_dock = FakeDock("dockVideo", height=360, width=520, area=Qt.TopDockWidgetArea)
        fake_window = types.SimpleNamespace(
            dockTimeline=timeline_dock,
            dockVideo=video_dock,
            saveState=lambda: QByteArray(b"state"),
            saveGeometry=lambda: QByteArray(b"geometry"),
            getDocks=lambda: [timeline_dock, video_dock],
            dockWidgetArea=lambda dock: dock._area,
        )

        self.main_window_module.MainWindow.save_settings(fake_window)

        saved = qt_types.str_to_bytes(
            self.app.settings.values["window_state_v2"])
        self.assertEqual(bytes(saved), b"state")
        self.assertEqual(self.app.settings.values["video_dock_width"], 520)

    def test_save_settings_prefers_geometry_captured_before_close_dialog(self):
        fake_window = types.SimpleNamespace(
            _pending_close_geometry=QByteArray(b"maximized-geometry"),
            dockTimeline=None,
            dockVideo=None,
            saveState=lambda: QByteArray(b"state"),
            saveGeometry=lambda: QByteArray(b"dialog-altered-geometry"),
            getDocks=lambda: [],
            dockWidgetArea=lambda dock: Qt.NoDockWidgetArea,
        )

        self.main_window_module.MainWindow.save_settings(fake_window)

        saved = qt_types.str_to_bytes(
            self.app.settings.values["window_geometry_v2"])
        self.assertEqual(bytes(saved), b"maximized-geometry")
        self.assertIsNone(fake_window._pending_close_geometry)

    def test_default_settings_include_video_dock_width(self):
        with open(os.path.join(PATH, "settings", "_default.settings"), encoding="utf-8") as fh:
            settings = json.load(fh)

        values = {item.get("setting"): item.get("value") for item in settings}

        self.assertIn("video_dock_width", values)
        self.assertEqual(values["active_builtin_view"], "simple")

    def test_setting_store_invalid_key_warns_without_crashing(self):
        store = SettingStore()
        store._data = [{"setting": "known", "value": 1}]

        store.set("unknown", 2)

        self.assertEqual(store.get("known"), 1)

    def test_project_files_focus_blocks_properties_shortcut_for_keyboard_search(self):
        event = types.SimpleNamespace(
            type=lambda: QEvent.ShortcutOverride,
            modifiers=lambda: Qt.NoModifier,
            key=lambda: Qt.Key_U,
            accept=MagicMock(),
        )
        inactive_view = types.SimpleNamespace(hasFocus=lambda: False)
        window = types.SimpleNamespace(
            focusWidget=lambda: object(),
            _blocks_timeline_shortcuts=lambda _widget: False,
            emojiListView=inactive_view,
            filesView=types.SimpleNamespace(hasFocus=lambda: True),
            transitionsView=inactive_view,
            effectsView=inactive_view,
            getShortcutByName=lambda name: (
                [QKeySequence("U")] if name == "actionProperties" else []
            ),
        )
        self.app.window = window

        handled = self.main_window_module.MainWindow.eventFilter(window, None, event)

        self.assertTrue(handled)
        event.accept.assert_called_once_with()

    def test_dock_tab_event_filter_checks_mouse_event_class(self):
        window = self.main_window_module.MainWindow.__new__(self.main_window_module.MainWindow)
        QMainWindow.__init__(window)
        tab_bar = QTabBar()
        close_tab = MagicMock(return_value=True)
        window._close_dock_tab_from_middle_click = close_tab
        try:
            # Reproduce an event wrapper with a release type but no button().
            class MismatchedContextEvent(QContextMenuEvent):
                def type(self):
                    return QEvent.MouseButtonRelease

            context = MismatchedContextEvent(QContextMenuEvent.Mouse, QPoint(0, 0))
            self.assertFalse(window.eventFilter(tab_bar, context))
            close_tab.assert_not_called()

            for button in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
                event = QMouseEvent(QEvent.MouseButtonRelease, QPointF(0, 0),
                                    button, Qt.NoButton, Qt.NoModifier)
                self.assertEqual(window.eventFilter(tab_bar, event), button == Qt.MiddleButton)
            close_tab.assert_called_once()
        finally:
            window.deleteLater()
            tab_bar.deleteLater()

    def test_startup_restore_uses_qt_state_without_scalar_dock_overrides(self):
        calls = []
        fake_window = types.SimpleNamespace(
            _restored_saved_window=False,
            saved_state=QByteArray(b"state"),
            restoreState=lambda state: calls.append(("state", state)),
            _restore_hidden_docks=lambda names: calls.append(("hidden", names)),
            _restore_saved_video_dock_width=lambda: calls.append(("video",)),
        )

        with patch.object(
                self.main_window_module.QTimer,
                "singleShot",
                lambda delay, callback: calls.append(("timer", delay, callback))):
            self.main_window_module.MainWindow._restore_saved_window_state(
                fake_window)

        self.assertEqual(calls[:2], [
            ("state", QByteArray(b"state")),
            ("hidden", []),
        ])
        self.assertEqual(calls[2][:2], ("timer", 0))

    def test_video_width_correction_resizes_one_horizontal_group(self):
        files = FakeDock("dockFiles", width=700)
        video = FakeDock("dockVideo", width=300)
        calls = []
        fake_window = types.SimpleNamespace(
            dockFiles=files,
            dockVideo=video,
            saved_video_dock_width=450,
            resizeDocks=lambda docks, sizes, orientation:
                calls.append((docks, sizes, orientation)),
        )
        fake_window._positive_int = self.main_window_module.MainWindow._positive_int

        self.main_window_module.MainWindow._restore_saved_video_dock_width(
            fake_window)

        self.assertEqual(calls, [
            ([files, video], [550, 450], Qt.Horizontal),
        ])

    def test_geometry_is_restored_before_show(self):
        calls = []
        fake_window = types.SimpleNamespace(
            saved_geometry=QByteArray(b"geometry"),
            restoreGeometry=lambda value: calls.append(value),
        )

        with patch.object(QApplication, "platformName", return_value="xcb"):
            self.main_window_module.MainWindow._restore_saved_geometry_before_show(
                fake_window)

        self.assertEqual(calls, [QByteArray(b"geometry")])

    def test_wayland_restores_size_and_state_without_stale_position(self):
        # Working 4.2 and failing 4.1 -> 4.2 geometry from the menu-position report.
        geometries = (
            b"AdnQywADAAAAAAd9AAAAbwAAC8gAAAOrAAAHgAAAAI0AAAvFAAADqAAAAAAAAAAACgAAAAeAAAAAjQAAC8UAAAOo",
            b"AdnQywADAAAAABB9AAAAkAAAFMIAAAPQAAAQfQAAALUAABTCAAAD0AAAAAAAAAAACgAAABB9AAAAtQAAFMIAAAPQ",
            b"AdnQywADAAAAABB6AAAAlwAAFMUAAAPTAAAQfQAAALUAABTCAAAD0AAAAAAAAAAACgAAABB9AAAAtQAAFMIAAAPQ",
        )
        for platform in ("wayland", "wayland-egl"):
            for encoded in geometries:
                with self.subTest(platform=platform, geometry=encoded):
                    window = QMainWindow()
                    baseline = QMainWindow()
                    try:
                        geometry = bytearray(QByteArray.fromBase64(encoded))
                        # Qt rejects geometry saved at over twice the test screen's
                        # width. Adapt only that metadata, keeping Raffi's positions.
                        geometry[46:50] = QApplication.primaryScreen().geometry().width().to_bytes(4, "big")
                        window.saved_geometry = QByteArray(bytes(geometry))
                        self.assertTrue(baseline.restoreGeometry(window.saved_geometry))
                        with patch.object(QApplication, "platformName", return_value=platform):
                            self.main_window_module.MainWindow._restore_saved_geometry_before_show(
                                window)
                        self.assertEqual(window.pos(), QApplication.primaryScreen().geometry().topLeft())
                        self.assertEqual(window.size(), baseline.size())
                        self.assertEqual(window.windowState(), baseline.windowState())
                    finally:
                        window.deleteLater()
                        baseline.deleteLater()

    def test_wayland_geometry_keeps_maximized_and_fullscreen_state(self):
        for state in (Qt.WindowMaximized, Qt.WindowFullScreen):
            with self.subTest(state=state):
                window = QMainWindow()
                try:
                    window.resize(640, 480)
                    window.setWindowState(state)
                    window.saved_geometry = window.saveGeometry()
                    window.setWindowState(Qt.WindowNoState)
                    with patch.object(QApplication, "platformName", return_value="wayland"):
                        self.main_window_module.MainWindow._restore_saved_geometry_before_show(
                            window)
                    self.assertEqual(window.windowState(), state)
                finally:
                    window.deleteLater()

    def test_wayland_geometry_uses_screen_origin_and_primary_fallback(self):
        origin = QPoint(-1920, 120)
        screen = types.SimpleNamespace(geometry=lambda: QRect(origin, QPoint(-1, 1199)))
        for selected_screen in (screen, None):
            with self.subTest(selected_screen=selected_screen):
                window = types.SimpleNamespace(
                    saved_geometry=QByteArray(b"geometry"),
                    restoreGeometry=MagicMock(),
                    pos=lambda: QPoint(4221, 181),
                    move=MagicMock(),
                    windowState=lambda: Qt.WindowNoState,
                    setWindowState=MagicMock(),
                )
                with patch.object(QApplication, "platformName", return_value="wayland"), \
                        patch.object(QApplication, "screenAt", return_value=selected_screen), \
                        patch.object(QApplication, "primaryScreen", return_value=screen):
                    self.main_window_module.MainWindow._restore_saved_geometry_before_show(window)
                window.move.assert_called_once_with(origin)

    def test_active_custom_view_setter_does_not_shadow_reader(self):
        fake_window = types.SimpleNamespace()
        fake_window._active_custom_view_id = types.MethodType(
            self.main_window_module.MainWindow._active_custom_view_id,
            fake_window)
        fake_window._set_active_custom_view_id = types.MethodType(
            self.main_window_module.MainWindow._set_active_custom_view_id,
            fake_window)

        fake_window._set_active_custom_view_id("view-1")

        self.assertTrue(callable(fake_window._active_custom_view_id))
        self.assertEqual(fake_window._active_custom_view_id(), "view-1")
        self.assertEqual(self.app.settings.values["active_custom_view"], "view-1")
        self.assertEqual(self.app.settings.values["active_builtin_view"], "")

    def test_builtin_and_custom_view_identity_are_mutually_exclusive(self):
        fake_window = types.SimpleNamespace(_active_custom_view_id_value="view-1")

        self.main_window_module.MainWindow._set_active_builtin_view(fake_window, "recording")

        self.assertEqual(self.app.settings.values["active_builtin_view"], "recording")
        self.assertEqual(self.app.settings.values["active_custom_view"], "")
        self.assertEqual(fake_window._active_custom_view_id_value, "")

        self.main_window_module.MainWindow._set_active_custom_view_id(fake_window, "custom-1")

        self.assertEqual(self.app.settings.values["active_builtin_view"], "")
        self.assertEqual(self.app.settings.values["active_custom_view"], "custom-1")

    def test_scheduled_dock_style_update_waits_for_mouse_release(self):
        starts = []
        styles = []
        fake_window = types.SimpleNamespace(
            _dock_style_theme_changed=False,
            _dock_style_timer=types.SimpleNamespace(start=starts.append),
            style_dock_widgets=lambda theme_changed=False: styles.append(theme_changed),
        )

        with patch.object(
            self.main_window_module.QApplication,
            "mouseButtons",
            return_value=Qt.LeftButton,
        ):
            self.main_window_module.MainWindow._apply_scheduled_dock_style_update(fake_window)

        self.assertEqual(starts, [50])
        self.assertEqual(styles, [])

        fake_window._dock_style_theme_changed = True
        with patch.object(
            self.main_window_module.QApplication,
            "mouseButtons",
            return_value=Qt.NoButton,
        ):
            self.main_window_module.MainWindow._apply_scheduled_dock_style_update(fake_window)

        self.assertEqual(styles, [True])
        self.assertFalse(fake_window._dock_style_theme_changed)

    def test_save_project_emits_saved_signal_on_success(self):
        saved = SignalRecorder()
        failed = SignalRecorder()
        history_calls = []
        save_calls = []

        self.app.project = types.SimpleNamespace(save=save_calls.append)
        self.app.updates = types.SimpleNamespace(
            save_history=lambda project, limit: history_calls.append((project, limit))
        )
        self.app.settings.values["history-limit"] = 42

        fake_window = types.SimpleNamespace(
            lock=threading.Lock(),
            save_recovery=lambda path: save_calls.append(f"recovery:{path}"),
            ProjectSaved=saved,
            ProjectSaveFailed=failed,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = os.path.join(tmpdir, "project.osp")
            self.main_window_module.MainWindow.save_project(fake_window, project_path)

            self.assertEqual(history_calls, [(self.app.project, 42)])
            self.assertEqual(save_calls, [f"recovery:{project_path}", project_path])
            self.assertEqual(saved.calls, [(project_path,)])
            self.assertEqual(failed.calls, [])

    def test_optimized_preview_actions_use_cached_menu_targets_when_selection_is_empty(self):
        proxy_calls = []
        file_obj = types.SimpleNamespace(id="F1", data={"id": "F1", "media_type": "video"})
        fake_window = types.SimpleNamespace(
            selected_files=lambda: [],
            _optimized_preview_target_file_ids=["F1"],
            proxy_service=types.SimpleNamespace(
                remove_for_files=lambda files: proxy_calls.append(("remove", [getattr(f, "id", None) for f in files])),
                create_for_files=lambda files: proxy_calls.append(("create", [getattr(f, "id", None) for f in files])),
                use_existing_for_files=lambda files: proxy_calls.append(("locate", [getattr(f, "id", None) for f in files])),
                cancel_for_files=lambda files: proxy_calls.append(("cancel", [getattr(f, "id", None) for f in files])),
                delete_and_unlink_for_files=lambda files: proxy_calls.append(("delete", [getattr(f, "id", None) for f in files])),
            ),
        )
        fake_window._optimized_preview_files_for_action = lambda: self.main_window_module.MainWindow._optimized_preview_files_for_action(fake_window)

        with patch.object(self.main_window_module.File, "get", return_value=file_obj):
            files = self.main_window_module.MainWindow._optimized_preview_files_for_action(fake_window)
            self.assertEqual([f.id for f in files], ["F1"])

            self.main_window_module.MainWindow.actionOptimizedPreviewRemove_trigger(fake_window)
            self.main_window_module.MainWindow.actionOptimizedPreviewCreate_trigger(fake_window)
            self.main_window_module.MainWindow.actionOptimizedPreviewDeleteAndUnlink_trigger(fake_window)

        self.assertEqual(proxy_calls, [("remove", ["F1"]), ("create", ["F1"]), ("delete", ["F1"])])

    def test_optimized_preview_cancel_targets_current_file_only(self):
        proxy_calls = []
        file_obj = types.SimpleNamespace(id="F1", data={"id": "F1", "media_type": "video"})
        fake_window = types.SimpleNamespace(
            current_file_id=lambda: "F1",
            selected_files=lambda: [
                types.SimpleNamespace(id="F1", data={"id": "F1", "media_type": "video"}),
                types.SimpleNamespace(id="F2", data={"id": "F2", "media_type": "video"}),
                types.SimpleNamespace(id="F3", data={"id": "F3", "media_type": "video"}),
            ],
            _optimized_preview_target_file_ids=["F1", "F2", "F3"],
            proxy_service=types.SimpleNamespace(
                cancel_for_files=lambda files: proxy_calls.append(("cancel", [getattr(f, "id", None) for f in files])),
            ),
        )
        fake_window._optimized_preview_files_for_action = lambda: self.main_window_module.MainWindow._optimized_preview_files_for_action(fake_window)
        fake_window._optimized_preview_file_for_cancel_action = lambda: self.main_window_module.MainWindow._optimized_preview_file_for_cancel_action(fake_window)

        with patch.object(self.main_window_module.File, "get", return_value=file_obj):
            self.main_window_module.MainWindow.actionOptimizedPreviewCancel_trigger(fake_window)

        self.assertEqual(proxy_calls, [("cancel", ["F1"])])

    def test_open_project_rejects_media_before_modifying_current_project(self):
        window = types.SimpleNamespace(
            SpeedSignal=MagicMock(), PauseSignal=MagicMock(),
            videoPreview=MagicMock(), clearSelections=MagicMock(),
            clear_temporary_files=MagicMock(),
        )
        with patch.object(self.main_window_module.QMessageBox, "warning") as warning, \
                patch.object(self.app.project, "load") as load:
            for filename in (
                    "video.mp4", "video.mkv", "image.JPG", "project.osp.mp4",
                    "project.osp.bak.mp4", "project.osp.bak.1.mp4",
                    "project.osp.bak.extra", "project.osp.bak.",
                    "project.osp.folder/video.mp4"):
                with self.subTest(filename=filename):
                    self.main_window_module.MainWindow.open_project(window, filename)
            self.assertEqual(warning.call_count, 9)
            load.assert_not_called()
        window.SpeedSignal.emit.assert_not_called()
        window.PauseSignal.emit.assert_not_called()
        window.videoPreview.clearTransformState.assert_not_called()
        window.clearSelections.assert_not_called()
        window.clear_temporary_files.assert_not_called()

    def test_open_project_missing_file_removes_recent_project_and_seeks_start(self):
        status_messages = []
        removed = []
        loaded_recent = []
        move_calls = []
        restore_cursor = []
        speed_calls = SignalRecorder()
        pause_calls = SignalRecorder()

        player = types.SimpleNamespace(Seek=lambda frame: move_calls.append(("seek", frame)))
        preview_thread = types.SimpleNamespace(player=player)
        video_preview = types.SimpleNamespace(
            clearTransformState=lambda: move_calls.append(("clear_transform",)),
            size=lambda: "preview-size",
        )

        fake_window = types.SimpleNamespace(
            SpeedSignal=speed_calls,
            PauseSignal=pause_calls,
            videoPreview=video_preview,
            clearSelections=lambda: move_calls.append(("clear_selections",)),
            statusBar=types.SimpleNamespace(showMessage=lambda text, ms: status_messages.append((text, ms))),
            remove_recent_project=removed.append,
            load_recent_menu=lambda: loaded_recent.append(True),
            movePlayhead=lambda frame: move_calls.append(("playhead", frame)),
            preview_thread=preview_thread,
            SetWindowTitle=lambda: None,
            refreshFilesSignal=SignalRecorder(),
            refreshFrameSignal=SignalRecorder(),
            MaxSizeChanged=SignalRecorder(),
            actionSave_trigger=lambda: None,
        )

        self.app.project = types.SimpleNamespace(needs_save=lambda: False)
        self.app.updates = types.SimpleNamespace(load_history=lambda project: None)
        self.app.window = fake_window
        self.app.setOverrideCursor = lambda cursor: None
        self.app.restoreOverrideCursor = lambda: restore_cursor.append(True)
        settings = openshot.Settings.Instance()
        previous_caching = settings.ENABLE_PLAYBACK_CACHING
        settings.ENABLE_PLAYBACK_CACHING = True

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                missing_path = os.path.join(tmpdir, "missing.osp")
                with patch.object(self.main_window_module.QCoreApplication, "processEvents", lambda: None):
                    self.main_window_module.MainWindow.open_project(
                        fake_window,
                        missing_path,
                        clear_thumbnails=True,
                    )

                self.assertEqual(removed, [missing_path])
                self.assertEqual(loaded_recent, [True])
                self.assertTrue(status_messages)
                self.assertIn("missing", status_messages[0][0].lower())
                self.assertIn(("seek", 1), move_calls)
                self.assertIn(("playhead", 1), move_calls)
                self.assertEqual(speed_calls.calls, [(0,)])
                self.assertEqual(pause_calls.calls, [()])
                self.assertEqual(restore_cursor, [True])
                self.assertTrue(settings.ENABLE_PLAYBACK_CACHING)
        finally:
            settings.ENABLE_PLAYBACK_CACHING = previous_caching

    def test_save_recovery_creates_zip_and_calls_retention(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_path = os.path.join(tmpdir, "demo.osp")
            with open(project_path, "w", encoding="utf-8") as handle:
                handle.write("project-data")

            recovery_dir = os.path.join(tmpdir, "recovery")
            os.mkdir(recovery_dir)
            self.app.settings.values["recovery-limit"] = 10

            managed = []
            fake_window = types.SimpleNamespace(
                manage_recovery_files=lambda daily, historical, name, source_path=None: managed.append((daily, historical, name))
            )

            with ExitStack() as stack:
                stack.enter_context(
                    patch.object(self.main_window_module.info, "RECOVERY_PATH", recovery_dir)
                )
                stack.enter_context(
                    patch.object(self.main_window_module, "time", lambda: 1234567890)
                )
                self.main_window_module.MainWindow.save_recovery(fake_window, project_path)

            zip_path = os.path.join(recovery_dir, "1234567890-demo.zip")
            self.assertTrue(os.path.exists(zip_path))
            with zipfile.ZipFile(zip_path, "r") as archive:
                self.assertEqual(archive.namelist(), ["demo.osp"])
                self.assertEqual(archive.read("demo.osp").decode("utf-8"), "project-data")
            self.assertEqual(managed, [(7, 3, "demo")])

    def test_close_event_cancel_keeps_window_open(self):
        tutorial_calls = []
        save_calls = []
        event_calls = []

        fake_window = types.SimpleNamespace(
            tutorial_manager=types.SimpleNamespace(
                re_show_dialog=lambda: tutorial_calls.append("reshow"),
            ),
            actionSave_trigger=lambda: save_calls.append("save"),
            shutting_down=False,
        )
        self.app.project = types.SimpleNamespace(needs_save=lambda: True)

        event = types.SimpleNamespace(
            accept=lambda: event_calls.append("accept"),
            ignore=lambda: event_calls.append("ignore"),
        )

        with patch.object(self.main_window_module.MainWindow, "_shutdown") as shutdown, patch.object(
            self.main_window_module.QMessageBox,
            "question",
            return_value=self.main_window_module.QMessageBox.Cancel,
        ):
            self.main_window_module.MainWindow.closeEvent(fake_window, event)

        self.assertEqual(save_calls, [])
        self.assertEqual(tutorial_calls, ["reshow"])
        self.assertEqual(event_calls, ["ignore"])
        self.assertFalse(fake_window.shutting_down)
        shutdown.assert_not_called()

    def test_preview_reuses_same_file_but_allows_other_files_and_reopening(self):
        class Preview(QDialog):
            def __init__(self, file, preview=False, clip_id=None):
                super().__init__()
                self.file = file
                self.range_clip_id = clip_id
                self.is_preview_mode = preview
                self._shutdown_in_progress = False
                self.raise_ = MagicMock()
                self.activateWindow = MagicMock()
                created.append(self)

        created = []
        selected = types.SimpleNamespace(id="first")
        files_view = object()
        fake_window = types.SimpleNamespace(
            files_model=types.SimpleNamespace(current_file=lambda: selected),
            filesView=files_view, focusWidget=lambda: files_view,
        )
        open_preview = self.main_window_module.MainWindow.actionPreview_File_trigger
        try:
            with patch("windows.cutting.Cutting", Preview):
                open_preview(fake_window)
                first = created[0]
                first.showMinimized()
                # Model lookups can return a fresh object for the same file.
                selected = types.SimpleNamespace(id="first")
                open_preview(fake_window)
                self.assertEqual(len(created), 1)
                self.assertFalse(first.isMinimized())
                self.assertEqual(first.raise_.call_count, 2)
                self.assertEqual(first.activateWindow.call_count, 2)

                selected = types.SimpleNamespace(id="second")
                open_preview(fake_window)
                self.assertEqual(len(created), 2)
                self.assertTrue(first.isVisible())

                first.close()
                selected = types.SimpleNamespace(id="first")
                open_preview(fake_window)
                self.assertEqual(len(created), 3)
                self.assertTrue(created[-1].isVisible())
        finally:
            for window in created:
                window.close()
                window.deleteLater()

    def test_preview_uses_focused_timeline_anchor_and_repositions_existing_source(self):
        from classes.query import Clip, Transition
        from windows.views.timeline_backend.qwidget.keyboard import KeyboardMixin
        created = []

        class Preview(QDialog):
            def __init__(self, file, preview=False, clip_id=None):
                super().__init__()
                self.file = file
                self.range_clip_id = clip_id
                self.is_preview_mode = preview
                self._shutdown_in_progress = False
                self.preview_source_at = MagicMock()
                created.append(self)

        clips = [Clip(), Clip()]
        for index, clip in enumerate(clips):
            clip.id = str(index)
            clip.data = dict(id=clip.id, file_id='source', start=index + 2.5)
        timeline = types.SimpleNamespace(
            _keyboard_item_id='1', _keyboard_items=lambda: clips,
            win=types.SimpleNamespace(selected_clips=['0', '1'], selected_transitions=[]))
        timeline._keyboard_anchor = types.MethodType(KeyboardMixin._keyboard_anchor, timeline)
        focused = timeline
        window = types.SimpleNamespace(filesView=object(), timeline=timeline,
                                       files_model=MagicMock(), focusWidget=lambda: focused)
        source = types.SimpleNamespace(id='source')
        open_preview = self.main_window_module.MainWindow.actionPreview_File_trigger
        try:
            with patch('windows.cutting.Cutting', Preview), patch.object(
                    self.main_window_module.File, 'get', return_value=source) as lookup:
                open_preview(window)
                self.assertEqual(len(created), 1)
                self.assertIs(created[0].file, source)
                created[0].preview_source_at.assert_called_once_with(3.5)
                lookup.assert_called_once_with(id='source')
                window.files_model.current_file.assert_not_called()

                timeline._keyboard_item_id = '0'
                open_preview(window)
                self.assertEqual(len(created), 2)
                created[1].preview_source_at.assert_called_with(2.5)

                # Context menus must use the clicked clip even when focus is elsewhere.
                focused = object()
                with patch.object(self.main_window_module.Clip, 'get', return_value=clips[0]):
                    open_preview(window, clip_id='0')
                self.assertEqual(len(created), 2)
                created[1].preview_source_at.assert_called_with(2.5)

                # Another panel, a missing source, no selection, or an active
                # transition must never fall back to the stale browser selection.
                focused = object()
                open_preview(window)
                focused = timeline
                lookup.return_value = None
                open_preview(window)
                timeline.win.selected_clips = []
                open_preview(window)
                transition = Transition()
                transition.id = 'transition'
                transition.data = dict(id=transition.id)
                clips.append(transition)
                timeline._keyboard_item_id = transition.id
                timeline.win.selected_transitions = [transition.id]
                open_preview(window)
                self.assertEqual(len(created), 2)
                self.assertEqual(created[0].preview_source_at.call_count, 1)
                window.files_model.current_file.assert_not_called()
        finally:
            for dialog in created:
                dialog.close()
                dialog.deleteLater()

    def test_close_event_yes_saves_and_continues_shutdown(self):
        calls = []
        tracker = []
        event_calls = []

        fake_window = types.SimpleNamespace(
            tutorial_manager=None,
            actionSave_trigger=lambda: calls.append("save"),
            shutting_down=False,
            save_settings=lambda: calls.append("settings"),
            StopSignal=SignalRecorder(),
            http_server_thread=None,
            generation_queue=None,
            generation_service=None,
            preview_thread=None,
            preview_parent=None,
            videoPreview=None,
            timeline_sync=None,
            destroy_lock_file=lambda: calls.append("destroy_lock"),
        )
        self.app.project = types.SimpleNamespace(needs_save=Mock(side_effect=[True, False]))
        self.app.logger_libopenshot = None
        event = types.SimpleNamespace(
            accept=lambda: event_calls.append("accept"),
            ignore=lambda: event_calls.append("ignore"),
        )

        from windows.cutting import Cutting
        previews = []
        for visible in (True, False):
            preview = Cutting.__new__(Cutting)
            QDialog.__init__(preview)
            preview._shutdown_in_progress = not visible
            preview._shutdown_preview = MagicMock(side_effect=lambda **kwargs: calls.append("preview"))
            preview.setVisible(visible)
            previews.append(preview)
            self.addCleanup(preview.deleteLater)
        auxiliary = QDialog()
        auxiliary.show()
        self.addCleanup(auxiliary.deleteLater)

        with ExitStack() as stack:
            stack.enter_context(patch.object(
                self.main_window_module.QApplication, "topLevelWidgets",
                return_value=[fake_window, *previews, auxiliary],
            ))
            stack.enter_context(
                patch.object(
                    self.main_window_module.QMessageBox,
                    "question",
                    return_value=self.main_window_module.QMessageBox.Yes,
                )
            )
            stack.enter_context(
                patch.object(
                    self.main_window_module,
                    "track_metric_session",
                    tracker.append,
                )
            )
            stack.enter_context(
                patch.object(self.main_window_module.QCoreApplication, "processEvents", lambda: None)
            )
            self.main_window_module.MainWindow.closeEvent(fake_window, event)

        self.assertEqual(event_calls, ["accept"])
        self.assertIn("save", calls)
        self.assertIn("settings", calls)
        self.assertIn("destroy_lock", calls)
        self.assertEqual(tracker, [False])
        self.assertTrue(fake_window.shutting_down)
        for preview in previews:
            preview._shutdown_preview.assert_called_once_with(close_dialog=True, wait_for_thread=True)
            self.assertFalse(preview.isVisible())
        self.assertFalse(auxiliary.isVisible())
        self.assertLess(calls.index("settings"), calls.index("preview"))
        self.assertLess(calls.index("preview"), calls.index("destroy_lock"))

    def test_clear_optimized_files_cancel_does_nothing(self):
        proxy_calls = []
        fake_window = types.SimpleNamespace(
            proxy_service=types.SimpleNamespace(
                delete_internal_project_proxy_files=lambda: proxy_calls.append("delete"),
            ),
        )

        with patch.object(
            self.main_window_module.QMessageBox,
            "question",
            return_value=self.main_window_module.QMessageBox.No,
        ):
            self.main_window_module.MainWindow.actionClearOptimizedFiles_trigger(fake_window)

        self.assertEqual(proxy_calls, [])

    def test_clear_optimized_files_yes_deletes_project_optimized_files(self):
        proxy_calls = []
        fake_window = types.SimpleNamespace(
            proxy_service=types.SimpleNamespace(
                delete_internal_project_proxy_files=lambda: proxy_calls.append("delete"),
            ),
        )

        with patch.object(
            self.main_window_module.QMessageBox,
            "question",
            return_value=self.main_window_module.QMessageBox.Yes,
        ):
            self.main_window_module.MainWindow.actionClearOptimizedFiles_trigger(fake_window)

        self.assertEqual(proxy_calls, ["delete"])

    def test_refresh_clear_menu_action_states_enables_action_only_when_internal_optimized_files_exist(self):
        enabled_calls = []
        fake_window = types.SimpleNamespace(
            proxy_service=types.SimpleNamespace(
                has_internal_project_proxy_files=lambda: True,
            ),
            actionClearOptimizedFiles=types.SimpleNamespace(
                setEnabled=enabled_calls.append,
            ),
        )

        self.main_window_module.MainWindow._refresh_clear_menu_action_states(fake_window)

        self.assertEqual(enabled_calls, [True])

        enabled_calls = []
        fake_window = types.SimpleNamespace(
            proxy_service=types.SimpleNamespace(
                has_internal_project_proxy_files=lambda: False,
            ),
            actionClearOptimizedFiles=types.SimpleNamespace(
                setEnabled=enabled_calls.append,
            ),
        )

        self.main_window_module.MainWindow._refresh_clear_menu_action_states(fake_window)

        self.assertEqual(enabled_calls, [False])

    def test_close_event_no_skips_save_but_shuts_down(self):
        calls = []

        fake_window = types.SimpleNamespace(
            tutorial_manager=None,
            actionSave_trigger=lambda: calls.append("save"),
            shutting_down=False,
            save_settings=lambda: calls.append("settings"),
            StopSignal=SignalRecorder(),
            http_server_thread=None,
            generation_queue=None,
            generation_service=None,
            preview_thread=None,
            preview_parent=None,
            videoPreview=None,
            timeline_sync=None,
            destroy_lock_file=lambda: calls.append("destroy_lock"),
        )
        self.app.project = types.SimpleNamespace(needs_save=lambda: True)
        self.app.logger_libopenshot = None
        event = types.SimpleNamespace(accept=lambda: None, ignore=lambda: None)

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    self.main_window_module.QMessageBox,
                    "question",
                    return_value=self.main_window_module.QMessageBox.No,
                )
            )
            stack.enter_context(
                patch.object(self.main_window_module, "track_metric_session", lambda value: None)
            )
            stack.enter_context(
                patch.object(self.main_window_module.QCoreApplication, "processEvents", lambda: None)
            )
            self.main_window_module.MainWindow.closeEvent(fake_window, event)

        self.assertNotIn("save", calls)
        self.assertIn("settings", calls)
        self.assertIn("destroy_lock", calls)
        self.assertTrue(fake_window.shutting_down)

    def test_open_project_success_loads_project_and_refreshes_ui(self):
        self._check_open_project_success()

    def test_open_project_menu_confirms_discard_once(self):
        module = self.main_window_module

        for autosave_pending in (False, True):
            with self.subTest(autosave_pending=autosave_pending):
                project = types.SimpleNamespace(
                    needs_save=lambda: True, read_project_candidate=Mock(return_value={}), load=Mock())
                window = MagicMock(_autosave_job=object() if autosave_pending else None)
                window.open_project.side_effect = lambda *args, **kwargs: module.MainWindow.open_project(
                    window, *args, **kwargs)
                window.OpenProjectSignal.emit.side_effect = window.open_project

                with tempfile.TemporaryDirectory() as directory:
                    path = os.path.join(directory, "selected.osp")
                    with open(path, "w", encoding="utf-8") as stream:
                        stream.write("{}")

                    def select_project(_window, _caption, _directory, _filter, on_complete, **_kwargs):
                        on_complete([QUrl.fromLocalFile(path)])

                    with patch.object(self.app, "project", project), \
                            patch.object(self.app, "updates", Mock()), \
                            patch.object(module, "show_open_file_dialog", side_effect=select_project), \
                            patch.object(module.QMessageBox, "question", return_value=module.QMessageBox.No) as question, \
                            patch.object(module.QTimer, "singleShot") as timer:
                        module.MainWindow.actionOpen_trigger(window)
                        if autosave_pending:
                            project.load.assert_not_called()
                            delay, resume = timer.call_args.args
                            self.assertEqual(delay, 50)
                            window._autosave_job = None
                            resume()

                self.assertEqual(question.call_count, 1)
                project.load.assert_called_once_with(
                    QUrl.fromLocalFile(path).toLocalFile(), True, interactive=True, candidate={})
                window.actionSave_trigger.assert_not_called()


    def test_open_project_menu_opens_picker_only_after_successful_save(self):
        module = self.main_window_module
        cases = (
            ("cancel", "", "", False, False),
            ("untitled failure", "", "chosen.osp", False, False),
            ("untitled success", "", "chosen.osp", True, False),
            ("save waits for autosave", "", "chosen.osp", True, True),
            ("named failure", "current.osp", "", False, False),
            ("named success", "current.osp", "", True, False),
        )
        for case, current_path, chosen_path, saved, autosave_pending in cases:
            with self.subTest(case=case):
                project = types.SimpleNamespace(current_filepath=current_path, needs_save=lambda: True)
                window = MagicMock(_autosave_job=None)
                window.actionSave_trigger.side_effect = lambda **kwargs: module.MainWindow.actionSave_trigger(
                    window, **kwargs)
                window.save_project.return_value = saved
                saves_before_picker = []

                with patch.object(self.app, "project", project), \
                        patch.object(module, "show_save_file_dialog") as save_dialog, \
                        patch.object(module, "show_open_file_dialog") as open_dialog, \
                        patch.object(module.QMessageBox, "question", return_value=module.QMessageBox.Yes) as question, \
                        patch.object(module.QTimer, "singleShot") as timer:
                    open_dialog.side_effect = lambda *args, **kwargs: saves_before_picker.append(
                        window.save_project.call_count)
                    module.MainWindow.actionOpen_trigger(window)
                    if not current_path:
                        open_dialog.assert_not_called()
                        save_dialog.assert_called_once()
                        if autosave_pending:
                            window._autosave_job = object()
                        save_dialog.call_args.args[4](chosen_path)
                        if autosave_pending:
                            open_dialog.assert_not_called()
                            window.save_project.assert_not_called()
                            timer.assert_called_once()
                            window._autosave_job = None
                            timer.call_args.args[1]()
                    else:
                        save_dialog.assert_not_called()

                    question.assert_called_once()
                    if current_path or chosen_path:
                        window.save_project.assert_called_once_with(current_path or chosen_path)
                    else:
                        window.save_project.assert_not_called()
                    self.assertEqual(saves_before_picker, [1] if saved else [])


    def test_direct_open_project_still_confirms_unsaved_changes(self):
        module = self.main_window_module
        project = types.SimpleNamespace(
            needs_save=lambda: True, read_project_candidate=Mock(return_value={}), load=Mock())
        window = MagicMock(_autosave_job=None)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "selected.osp")
            with open(path, "w", encoding="utf-8") as stream:
                stream.write("{}")
            with patch.object(self.app, "project", project), \
                    patch.object(module.QMessageBox, "question", return_value=module.QMessageBox.Cancel) as question:
                self.assertFalse(module.MainWindow.open_project(window, path))

        question.assert_called_once()
        project.load.assert_not_called()


    def test_open_project_accepts_uppercase_extension(self):
        self._check_open_project_success("existing.OSP")

    def test_open_project_accepts_repair_backup_names(self):
        for filename in ("existing.osp.bak", "existing.osp.bak.1",
                         "existing.osp.bak.999", "existing.OSP.BAK.2"):
            with self.subTest(filename=filename):
                self._check_open_project_success(filename)

    def test_open_project_accepts_android_document_uri(self):
        self._check_open_project_success("content://documents/document/123")

    def test_open_project_accepts_validated_legacy_candidate(self):
        from classes.legacy_project import read_legacy_project
        from tests.source_tree import source_path
        candidate = read_legacy_project(source_path('src/tests/fixtures/legacy/native-1-4-3.osp'))
        self._check_open_project_success(prepared_candidate=candidate)

    def test_rejected_project_preserves_temporary_assets_and_backup(self):
        for interactive in (True, False):
            with self.subTest(interactive=interactive):
                self._check_open_project_success(failure=ValueError("Invalid project"), interactive=interactive)

    def _check_open_project_success(self, path=None, failure=None, interactive=True, prepared_candidate=None):
        refresh_files = SignalRecorder()
        refresh_frame = SignalRecorder()
        max_size = SignalRecorder()
        recent_calls = []
        clear_temp = []
        move_calls = []

        player = types.SimpleNamespace(Seek=lambda frame: move_calls.append(("seek", frame)))
        preview_thread = types.SimpleNamespace(player=player)
        video_preview = types.SimpleNamespace(
            clearTransformState=lambda: move_calls.append(("clear_transform",)),
            size=lambda: "preview-size",
        )

        fake_window = types.SimpleNamespace(
            SpeedSignal=SignalRecorder(),
            PauseSignal=SignalRecorder(),
            videoPreview=video_preview,
            clearSelections=lambda: move_calls.append(("clear_selections",)),
            preview_thread=preview_thread,
            SetWindowTitle=lambda: recent_calls.append("title"),
            refreshFilesSignal=refresh_files,
            refreshFrameSignal=refresh_frame,
            MaxSizeChanged=max_size,
            load_recent_menu=lambda: recent_calls.append("recent"),
            clear_temporary_files=lambda: clear_temp.append(True),
            movePlayhead=lambda frame: move_calls.append(("playhead", frame)),
            actionSave_trigger=lambda: None,
            statusBar=types.SimpleNamespace(showMessage=lambda *args: None),
            remove_recent_project=lambda path: None,
        )
        load_calls = []
        history_calls = []
        if prepared_candidate is None:
            prepared_candidate = {"clips": [], "files": [], "layers": []}

        def load(path, clear_thumbnails, interactive=True, candidate=None):
            self.assertIs(candidate, prepared_candidate)
            load_calls.append((path, clear_thumbnails, interactive))
            if failure:
                raise failure

        self.app.project = types.SimpleNamespace(
            needs_save=lambda: False, load=load,
            read_project_candidate=lambda path: prepared_candidate)
        self.app.updates = types.SimpleNamespace(load_history=history_calls.append)
        self.app.window = fake_window
        self.app.setOverrideCursor = lambda cursor: None
        self.app.restoreOverrideCursor = lambda: recent_calls.append("restore")
        scheduled = []
        settings = openshot.Settings.Instance()
        previous_caching = settings.ENABLE_PLAYBACK_CACHING
        settings.ENABLE_PLAYBACK_CACHING = True

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                project_path = path or os.path.join(tmpdir, "existing.osp")
                with ExitStack() as stack:
                    stack.enter_context(
                        patch.object(self.main_window_module.os.path, "exists", return_value=True)
                    )
                    stack.enter_context(
                        patch.object(self.main_window_module.QCoreApplication, "processEvents", lambda: None)
                    )
                    stack.enter_context(
                        patch.object(
                            self.main_window_module.QTimer,
                            "singleShot",
                            side_effect=lambda delay, callback: scheduled.append((delay, callback)),
                        )
                    )
                    warning = stack.enter_context(patch.object(self.main_window_module.QMessageBox, "warning"))
                    if failure and not interactive:
                        with self.assertRaises(ValueError):
                            self.main_window_module.MainWindow.open_project(
                                fake_window, project_path, clear_thumbnails=True, interactive=False)
                    else:
                        self.main_window_module.MainWindow.open_project(
                            fake_window, project_path, clear_thumbnails=True, interactive=interactive)

                if failure:
                    self.assertEqual(clear_temp, [])
                    self.assertEqual(history_calls, [])
                    self.assertEqual(refresh_files.calls, [])
                    self.assertEqual(warning.call_count, int(interactive))
                    self.assertTrue(settings.ENABLE_PLAYBACK_CACHING)
                    self.assertIn("restore", recent_calls)
                    return
                self.assertEqual(load_calls, [(project_path, True, True)])
                self.assertEqual(history_calls, [self.app.project])
                self.assertEqual(clear_temp, [True])
                self.assertEqual(refresh_files.calls, [()])
                self.assertEqual(refresh_frame.calls, [])
                self.assertEqual(max_size.calls, [("preview-size",)])
                self.assertIn(("seek", 1), move_calls)
                self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
                self.assertEqual([delay for delay, _callback in scheduled], [0])
                scheduled[0][1]()
                self.assertEqual(refresh_frame.calls, [()])
        finally:
            settings.ENABLE_PLAYBACK_CACHING = previous_caching
        self.assertIn(("playhead", 1), move_calls)
        self.assertIn("recent", recent_calls)
        self.assertIn("restore", recent_calls)

    def test_bulk_delete_keeps_locked_items_and_refreshes_once(self):
        window = MagicMock()
        cls = self.main_window_module.MainWindow
        window.selected_items = [{"id": str(i), "type": "clip"} for i in range(100)]
        window.run_structural_edits.side_effect = lambda *args: cls.run_structural_edits(window, *args)
        self.app.project = {"clips": [{"id": str(i), "layer": i % 2} for i in range(100)]}
        self.app.updates = Mock()
        cls._remove_timeline_items(window, [str(i) for i in range(100)], "clips", [1])
        self.assertEqual([s["id"] for s in window.selected_items], [str(i) for i in range(1, 100, 2)])
        self.assertEqual(self.app.updates.delete.call_count, 50)
        window.emit_selection_signal.assert_called_once()
        window.show_property_timeout.assert_called_once()
        window.timeline.changed.assert_called_once_with(None)

    def test_action_remove_clip_skips_locked_tracks(self):
        deleted = []
        removed = []
        refreshed = SignalRecorder()

        locked_clip = types.SimpleNamespace(data={"layer": 2}, delete=lambda: deleted.append("locked"))
        unlocked_clip = types.SimpleNamespace(data={"layer": 1}, delete=lambda: deleted.append("unlocked"))

        self.app.project = types.SimpleNamespace(get=lambda key: [{"number": 2, "lock": True}])
        self.app.updates = types.SimpleNamespace(transaction_id=None)
        self.app.window = types.SimpleNamespace(refreshFrameSignal=refreshed)

        fake_window = types.SimpleNamespace(
            selected_clips=["C1"],
            removeSelection=lambda item_id, item_type: removed.append((item_id, item_type)),
            emit_selection_signal=lambda: None,
            show_property_timeout=lambda: None,
        )

        with patch.object(self.main_window_module.Clip, "filter", return_value=[locked_clip, unlocked_clip]):
            self.main_window_module.MainWindow.actionRemoveClip_trigger(fake_window, refresh=True)

        self.assertEqual(deleted, ["unlocked"])
        self.assertEqual(removed, [("C1", "clip")])
        self.assertEqual(refreshed.calls, [()])
        self.assertIsNone(self.app.updates.transaction_id)

    def test_action_remove_transition_skips_locked_tracks(self):
        deleted = []
        removed = []
        refreshed = SignalRecorder()

        locked_tran = types.SimpleNamespace(data={"layer": 3}, delete=lambda: deleted.append("locked"))
        unlocked_tran = types.SimpleNamespace(data={"layer": 1}, delete=lambda: deleted.append("unlocked"))

        self.app.project = types.SimpleNamespace(get=lambda key: [{"number": 3, "lock": True}])
        self.app.updates = types.SimpleNamespace(transaction_id=None)
        self.app.window = types.SimpleNamespace(refreshFrameSignal=refreshed)

        fake_window = types.SimpleNamespace(
            selected_transitions=["T1"],
            removeSelection=lambda item_id, item_type: removed.append((item_id, item_type)),
            emit_selection_signal=lambda: None,
            show_property_timeout=lambda: None,
            refreshFrameSignal=refreshed,
        )

        with patch.object(self.main_window_module.Transition, "filter", return_value=[locked_tran, unlocked_tran]):
            self.main_window_module.MainWindow.actionRemoveTransition_trigger(fake_window, refresh=True)

        self.assertEqual(deleted, ["unlocked"])
        self.assertEqual(removed, [("T1", "transition")])
        self.assertEqual(refreshed.calls, [()])
        self.assertIsNone(self.app.updates.transaction_id)

    def test_delete_item_removes_selected_effects(self):
        calls = []
        refreshed = SignalRecorder()

        self.app.updates = types.SimpleNamespace(transaction_id=None)

        fake_window = types.SimpleNamespace(
            filesView=types.SimpleNamespace(hasFocus=lambda: False),
            timeline=None,
            refreshFrameSignal=refreshed,
            actionRemoveEffect_trigger=lambda: calls.append("effect"),
            actionRemoveClip_trigger=lambda refresh=False: calls.append(("clip", refresh)),
            actionRemoveTransition_trigger=lambda refresh=False: calls.append(("transition", refresh)),
        )

        self.main_window_module.MainWindow.deleteItem(fake_window)

        self.assertEqual(calls, ["effect", ("clip", False), ("transition", False)])
        self.assertEqual(refreshed.calls, [()])
        self.assertIsNone(self.app.updates.transaction_id)

    def test_delete_item_does_not_remove_effect_after_keyframe_error(self):
        def failed_delete():
            raise RuntimeError("Keyframe update failed")

        calls = []
        self.app.updates = types.SimpleNamespace(transaction_id=None)
        window = types.SimpleNamespace(
            filesView=types.SimpleNamespace(hasFocus=lambda: False),
            timeline=types.SimpleNamespace(delete_selected_keyframes=failed_delete),
            actionRemoveEffect_trigger=lambda: calls.append("effect"),
            actionRemoveClip_trigger=lambda **kwargs: calls.append("clip"),
            actionRemoveTransition_trigger=lambda **kwargs: calls.append("transition"))
        self.main_window_module.MainWindow.deleteItem(window)
        self.assertEqual(calls, [])
        self.assertIsNone(self.app.updates.transaction_id)

    def test_add_and_show_docks_keep_default_dock_features(self):
        fake_window = QMainWindow()
        normal_dock = QDockWidget("Normal", fake_window)
        normal_dock.setObjectName("dockNormal")

        self.main_window_module.MainWindow.addDocks(fake_window, [normal_dock], Qt.RightDockWidgetArea)
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetClosable)
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetMovable)
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetFloatable)

        normal_dock.hide()
        fake_window.showDocks = lambda docks: self.main_window_module.MainWindow.showDocks(fake_window, docks)
        self.main_window_module.MainWindow.showDocks(fake_window, [normal_dock])
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetClosable)
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetMovable)
        self.assertTrue(normal_dock.features() & QDockWidget.DockWidgetFloatable)

    def test_properties_dock_reanchors_to_files_when_shown_after_view_removed_it(self):
        fake_window = QMainWindow()
        fake_window.dockFiles = QDockWidget("Project Files", fake_window)
        fake_window.dockFiles.setObjectName("dockFiles")
        fake_window.dockProperties = QDockWidget("Properties", fake_window)
        fake_window.dockProperties.setObjectName("dockProperties")
        fake_window.style_dock_widgets = lambda: None

        fake_window.addDockWidget(Qt.LeftDockWidgetArea, fake_window.dockFiles)
        fake_window.removeDockWidget(fake_window.dockProperties)

        self.main_window_module.MainWindow._anchor_and_show_properties_dock(fake_window)

        self.assertEqual(fake_window.dockWidgetArea(fake_window.dockProperties), Qt.LeftDockWidgetArea)
        self.assertIn(fake_window.dockProperties, fake_window.tabifiedDockWidgets(fake_window.dockFiles))
        self.assertFalse(fake_window.dockProperties.isFloating())
        self.assertFalse(fake_window.dockProperties.isHidden())

    def test_properties_dock_preserves_existing_simple_view_position(self):
        fake_window = QMainWindow()
        fake_window.dockFiles = QDockWidget("Project Files", fake_window)
        fake_window.dockFiles.setObjectName("dockFiles")
        fake_window.dockProperties = QDockWidget("Properties", fake_window)
        fake_window.dockProperties.setObjectName("dockProperties")
        fake_window.style_dock_widgets = lambda: None

        fake_window.addDockWidget(Qt.TopDockWidgetArea, fake_window.dockFiles)
        fake_window.addDockWidget(Qt.LeftDockWidgetArea, fake_window.dockProperties)
        fake_window.dockProperties.hide()

        self.main_window_module.MainWindow._anchor_and_show_properties_dock(fake_window)

        self.assertEqual(fake_window.dockWidgetArea(fake_window.dockProperties), Qt.LeftDockWidgetArea)
        self.assertNotIn(fake_window.dockProperties, fake_window.tabifiedDockWidgets(fake_window.dockFiles))
        self.assertFalse(fake_window.dockProperties.isHidden())

    def test_gpu_inspector_and_new_docks_reopen_in_all_builtin_views(self):
        from unittest.mock import Mock
        from windows.views.gpu_metrics import GpuPreviewSegments
        window = QMainWindow()
        for name in ('Files', 'Transitions', 'Effects', 'Emojis', 'Properties', 'Video',
                     'Timeline', 'LumaWaveform', 'Histogram', 'Vectorscope', 'AudioRecording'):
            dock = QDockWidget(name, window)
            dock.setObjectName('dock' + name)
            setattr(window, 'dock' + name, dock)
        for name in ('getDocks', 'removeDocks', 'addDocks', 'floatDocks', 'showDocks'):
            setattr(window, name, types.MethodType(getattr(self.main_window_module.MainWindow, name), window))
        window._set_active_custom_view_id = Mock()
        window._set_active_builtin_view = Mock()
        window.style_dock_widgets = Mock()
        window._ensure_audio_recording_dock_content = Mock()
        window._apply_simple_view_layout = types.MethodType(
            self.main_window_module.MainWindow._apply_simple_view_layout, window)
        optional = QDockWidget('New optional panel', window)
        optional.setObjectName('dockNewOptionalPanel')
        window.addDockWidget(Qt.RightDockWidgetArea, optional)
        measurements = Mock()
        measurements.snapshot.return_value = {}
        badge = GpuPreviewSegments(measurements, lambda text: text, window, window)
        window.setCentralWidget(badge)
        window.show()
        event = QMouseEvent(QEvent.MouseButtonRelease, QPointF(2, 2),
                            Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        try:
            badge.mouseReleaseEvent(event)
            dock = window.gpuMetricsDock
            window.style_dock_widgets.assert_called()
            badge.mouseReleaseEvent(event)
            self.assertTrue(dock.isHidden())
            badge.mouseReleaseEvent(event)
            self.assertFalse(dock.isHidden())
            for layout in (self.main_window_module.MainWindow._apply_simple_view_layout,
                           self.main_window_module.MainWindow.actionColor_Grade_View_trigger,
                           self.main_window_module.MainWindow.actionAudio_Recording_View_trigger):
                for reopen in (lambda: badge.mouseReleaseEvent(event), dock.toggleViewAction().trigger):
                    optional.setFloating(True)
                    layout(window)
                    self.assertTrue(dock.isHidden())
                    reopen()
                    self.app.processEvents()
                    self.assertEqual(window.dockWidgetArea(dock), Qt.RightDockWidgetArea)
                    self.assertFalse(dock.isFloating())
                    self.assertFalse(dock.isHidden())
                    self.assertTrue(optional.isHidden())
                    optional.toggleViewAction().trigger()
                    self.assertFalse(optional.isHidden())
                    self.assertNotEqual(window.dockWidgetArea(optional), Qt.NoDockWidgetArea)
            dock.setFloating(True)
            dock.hide()
            badge.mouseReleaseEvent(event)
            self.assertTrue(dock.isFloating())  # Preserve deliberate user undocking.
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_recording_view_matches_simple_layout_with_recording_on_right(self):
        fake_window = QMainWindow()
        fake_window.dockFiles = QDockWidget("Project Files", fake_window)
        fake_window.dockFiles.setObjectName("dockFiles")
        fake_window.dockTransitions = QDockWidget("Transitions", fake_window)
        fake_window.dockTransitions.setObjectName("dockTransitions")
        fake_window.dockEffects = QDockWidget("Effects", fake_window)
        fake_window.dockEffects.setObjectName("dockEffects")
        fake_window.dockEmojis = QDockWidget("Emojis", fake_window)
        fake_window.dockEmojis.setObjectName("dockEmojis")
        fake_window.dockProperties = QDockWidget("Properties", fake_window)
        fake_window.dockProperties.setObjectName("dockProperties")
        fake_window.dockVideo = QDockWidget("Video Preview", fake_window)
        fake_window.dockVideo.setObjectName("dockVideo")
        fake_window.dockTimeline = QDockWidget("Timeline", fake_window)
        fake_window.dockTimeline.setObjectName("dockTimeline")
        fake_window.dockAudioRecording = QDockWidget("Recording", fake_window)
        fake_window.dockAudioRecording.setObjectName("dockAudioRecording")
        fake_window._set_active_custom_view_id = lambda _view_id: None
        fake_window._set_active_builtin_view = lambda _view_id: None
        fake_window._ensure_audio_recording_dock_content = lambda: None
        fake_window._apply_simple_view_layout = lambda: (
            self.main_window_module.MainWindow._apply_simple_view_layout(fake_window)
        )
        fake_window.getDocks = lambda: fake_window.findChildren(QDockWidget)
        fake_window.removeDocks = lambda: self.main_window_module.MainWindow.removeDocks(fake_window)
        fake_window.addDocks = lambda docks, area: self.main_window_module.MainWindow.addDocks(fake_window, docks, area)
        fake_window.floatDocks = lambda is_floating: self.main_window_module.MainWindow.floatDocks(fake_window, is_floating)
        fake_window.showDocks = lambda docks: self.main_window_module.MainWindow.showDocks(fake_window, docks)
        fake_window.style_dock_widgets = lambda: None

        self.main_window_module.MainWindow.actionAudio_Recording_View_trigger(fake_window)

        self.assertEqual(fake_window.dockWidgetArea(fake_window.dockAudioRecording), Qt.RightDockWidgetArea)
        self.assertIn(fake_window.dockTransitions, fake_window.tabifiedDockWidgets(fake_window.dockFiles))
        self.assertIn(fake_window.dockEffects, fake_window.tabifiedDockWidgets(fake_window.dockFiles))
        self.assertIn(fake_window.dockEmojis, fake_window.tabifiedDockWidgets(fake_window.dockFiles))
        self.assertFalse(fake_window.dockFiles.isHidden())
        self.assertFalse(fake_window.dockVideo.isHidden())
        self.assertFalse(fake_window.dockTimeline.isHidden())

    def test_scope_menu_keeps_conditional_show_and_close_all_actions(self):
        fake_window = QMainWindow()
        fake_window.scopes_menu = QMenu(fake_window)
        fake_window.dockAudio = QDockWidget("Audio Levels", fake_window)
        fake_window.dockAudio.setObjectName("dockAudio")
        fake_window.dockHistogram = QDockWidget("Histogram", fake_window)
        fake_window.dockHistogram.setObjectName("dockHistogram")
        fake_window.dockLumaWaveform = QDockWidget("Luma Waveform", fake_window)
        fake_window.dockLumaWaveform.setObjectName("dockLumaWaveform")
        fake_window.dockVectorscope = QDockWidget("Vectorscope", fake_window)
        fake_window.dockVectorscope.setObjectName("dockVectorscope")
        for dock in [
                fake_window.dockAudio,
                fake_window.dockHistogram,
                fake_window.dockLumaWaveform,
                fake_window.dockVectorscope]:
            fake_window.addDockWidget(Qt.RightDockWidgetArea, dock)
            dock.hide()

        open_docks = set()
        fake_window._scope_docks = lambda: self.main_window_module.MainWindow._scope_docks(fake_window)
        fake_window._dock_is_open = lambda dock: dock in open_docks
        fake_window.closeDocks = lambda docks: self.main_window_module.MainWindow.closeDocks(fake_window, docks)
        fake_window.show_all_scope_docks = lambda: None
        fake_window._add_dock_visibility_actions = (
            lambda menu, docks, show_text, close_text, show_callback=None:
            self.main_window_module.MainWindow._add_dock_visibility_actions(
                fake_window, menu, docks, show_text, close_text, show_callback))

        self.main_window_module.MainWindow._rebuild_scopes_menu(fake_window)
        action_texts = [action.text() for action in fake_window.scopes_menu.actions() if not action.isSeparator()]
        self.assertIn("Show All Scopes", action_texts)
        self.assertNotIn("Close All Scopes", action_texts)
        self.assertNotIn("Lock Scopes", action_texts)

        open_docks.add(fake_window.dockAudio)
        self.main_window_module.MainWindow._rebuild_scopes_menu(fake_window)
        action_texts = [action.text() for action in fake_window.scopes_menu.actions() if not action.isSeparator()]
        self.assertIn("Show All Scopes", action_texts)
        self.assertIn("Close All Scopes", action_texts)
        self.assertNotIn("Unlock Scopes", action_texts)

    def test_live_property_resume_keeps_cache_disabled_until_seek_or_play(self):
        settings = openshot.Settings.Instance()
        previous = settings.ENABLE_PLAYBACK_CACHING
        try:
            settings.ENABLE_PLAYBACK_CACHING = False
            fake_view = types.SimpleNamespace(live_property_cache_paused=True)

            self.properties_tableview_module.PropertiesTableView.resume_live_property_caching(fake_view)

            self.assertFalse(fake_view.live_property_cache_paused)
            self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
        finally:
            settings.ENABLE_PLAYBACK_CACHING = previous

    def test_live_property_cache_restores_playback_state_after_drag(self):
        view_type = self.properties_tableview_module.PropertiesTableView
        settings = openshot.Settings.Instance()
        original = settings.ENABLE_PLAYBACK_CACHING
        try:
            for initial in (True, False):
                for playing_at_start, playing_at_end in ((True, True), (True, False), (False, False)):
                    with self.subTest(initial=initial, start=playing_at_start, end=playing_at_end):
                        settings.ENABLE_PLAYBACK_CACHING = initial
                        playing = [playing_at_start]
                        view = types.SimpleNamespace(
                            live_property_cache_paused=False, _is_playing=lambda: playing[0])
                        view_type.pause_live_property_caching(view)
                        self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
                        # Repeated mouse movements must not overwrite the original state.
                        view_type.pause_live_property_caching(view)
                        playing[0] = playing_at_end
                        view_type.resume_live_property_caching(view)
                        expected = initial if playing_at_start and playing_at_end else False
                        self.assertEqual(settings.ENABLE_PLAYBACK_CACHING, expected)
                        self.assertFalse(view.live_property_cache_paused)
                        self.assertIsNone(view.live_property_playback_cache_state)
                        view_type.resume_live_property_caching(view)
                        self.assertEqual(settings.ENABLE_PLAYBACK_CACHING, expected)
        finally:
            settings.ENABLE_PLAYBACK_CACHING = original

    def test_live_color_curve_records_nodes_and_handles_at_playhead(self):
        from windows.color_grade_editor import CurvePreviewWidget

        widget = CurvePreviewWidget()
        widget.resize(300, 300)
        self.addCleanup(widget.deleteLater)
        model = self.properties_model_module.PropertiesModel.__new__(
            self.properties_model_module.PropertiesModel)
        model.selected = [(object(), "effect")]
        model.selected_parent = types.SimpleNamespace(
            Position=lambda: 1.0, Start=lambda: 2.0, End=lambda: 10.0)
        model.frame_number = 1
        model.update_model = MagicMock()
        preview = types.SimpleNamespace(current_frame=49)
        playing = [True]
        view = types.SimpleNamespace(_is_playing=lambda: playing[0], clip_properties_model=model)
        fake_app = types.SimpleNamespace(
            project=types.SimpleNamespace(get=lambda key: {"num": 24, "den": 1}),
            window=types.SimpleNamespace(preview_thread=preview))
        widget.editFrameRequested.connect(
            lambda: self.properties_tableview_module.PropertiesTableView._sync_curve_edit_frame(view, widget))
        event = types.SimpleNamespace(position=lambda: QPointF(120, 150),
                                      button=lambda: Qt.LeftButton, modifiers=lambda: Qt.NoModifier)
        with patch.object(self.properties_tableview_module, "get_app", return_value=fake_app), \
             patch.object(self.properties_model_module, "get_app", return_value=fake_app):
            widget.mousePressEvent(event)
            node_id = widget._drag_target["node_id"]
            for frame, y in ((50, 130), (51, 110), (51, 100)):
                preview.current_frame = frame
                event.position = lambda y=y: QPointF(120, y)
                widget.mouseMoveEvent(event)
            node = widget._get_node(node_id)
            for key in ("x", "y"):
                frames = [int(p["co"]["X"]) for p in node[key]["Points"]]
                self.assertTrue({73, 74, 75}.issubset(set(frames)))
                self.assertEqual(frames.count(75), 1)
            # Exercise the same live-time path for a Bezier handle.
            widget._drag_target = {"type": "handle", "node_id": 0, "side": "right"}
            for frame, x in ((52, 70), (53, 80)):
                preview.current_frame = frame
                event.position = lambda x=x: QPointF(x, 200)
                widget.mouseMoveEvent(event)
            playing[0] = False
            widget.set_frame_number(90)
            preview.current_frame = 60
            widget.mouseMoveEvent(event)
            for key in ("right_handle_x", "right_handle_y"):
                frames = {int(p["co"]["X"]) for p in widget._get_node(0)[key]["Points"]}
                self.assertTrue({76, 77, 90}.issubset(frames))
        model.update_model.assert_not_called()

    def test_live_color_wheel_records_advancing_clip_frames(self):
        from windows.color_grade_editor import ColorGradeWheelsPanel

        panel = ColorGradeWheelsPanel()
        self.addCleanup(panel.deleteLater)
        model = self.properties_model_module.PropertiesModel.__new__(
            self.properties_model_module.PropertiesModel)
        model.selected = [(object(), "effect")]
        # A clip at timeline second 1, trimmed to source second 2.
        model.selected_parent = types.SimpleNamespace(
            Position=lambda: 1.0, Start=lambda: 2.0, End=lambda: 10.0)
        model.frame_number = 1
        model.update_model = MagicMock()
        preview = types.SimpleNamespace(current_frame=49)
        playing = [True]
        view = types.SimpleNamespace(
            _is_playing=lambda: playing[0], clip_properties_model=model,
            color_grade_wheels_panel=panel)
        fake_app = types.SimpleNamespace(
            project=types.SimpleNamespace(get=lambda key: {"num": 24, "den": 1}),
            window=types.SimpleNamespace(preview_thread=preview))
        panel.editFrameRequested.connect(
            lambda: self.properties_tableview_module.PropertiesTableView._sync_wheels_edit_frame(view))
        emitted = []
        panel.wheelsChanged.connect(emitted.append)
        row = panel.rows["global"]
        with patch.object(self.properties_tableview_module, "get_app", return_value=fake_app), \
             patch.object(self.properties_model_module, "get_app", return_value=fake_app):
            for frame, amount, color in ((49, 0.2, "#ff0000"), (50, 0.4, "#00ff00"),
                                         (51, 0.6, "#0000ff"), (51, 0.8, "#0000ff")):
                preview.current_frame = frame
                row.wheel_control.set_wheel_data({"color": color, "amount": amount, "luma": 0.0})
            preview.current_frame = 52
            row._on_input_changed("luma", 0.3)
            # Paused edits remain on the explicitly selected frame.
            playing[0] = False
            panel.set_frame_number(90, update_controls=False)
            preview.current_frame = 60
            row._on_input_changed("luma", 0.5)

        points = emitted[-1]["global"]["amount_keyframes"]["Points"]
        recorded = {int(p["co"]["X"]): p["co"]["Y"] for p in points}
        self.assertEqual({f: recorded[f] for f in (73, 74, 75)}, {73: 0.2, 74: 0.4, 75: 0.8})
        self.assertEqual(len([p for p in points if p["co"]["X"] == 75]), 1)
        red = emitted[-1]["global"]["color_keyframes"]["red"]["Points"]
        self.assertTrue({73, 74, 75}.issubset({int(p["co"]["X"]) for p in red}))
        luma = {int(p["co"]["X"]): p["co"]["Y"]
                for p in emitted[-1]["global"]["luma_keyframes"]["Points"]}
        self.assertEqual(luma[76], 0.3)
        self.assertEqual(luma[90], 0.5)
        model.update_model.assert_not_called()

    def test_numeric_property_drag_suspends_cache_through_final_save(self):
        view_type = self.properties_tableview_module.PropertiesTableView
        settings = openshot.Settings.Instance()
        original = settings.ENABLE_PLAYBACK_CACHING
        calls = []
        recorded = []
        preview = types.SimpleNamespace(current_frame=49)
        playing = [True]
        model = QStandardItemModel()
        label, value = QStandardItem("Location X"), QStandardItem("0")
        label.setData(("location_x", {"name": "Location X", "type": "float",
                                     "min": -1.0, "max": 1.0, "readonly": False}))
        model.appendRow([label, value])
        viewport = types.SimpleNamespace(setCursor=lambda cursor: None,
                                         unsetCursor=lambda: None, update=lambda: None)
        view = types.SimpleNamespace(
            live_property_cache_paused=False, _is_playing=lambda: playing[0],
            mouse_pressed=True, lock_selection=False, previous_x=10, diff_length=0,
            transaction_id=None, update_in_progress=False, selected_label=label,
            selected_item=value, new_value=None, viewport=lambda: viewport,
            indexAt=lambda pos: model.index(0, 1), columnViewportPosition=lambda col: 0,
            columnWidth=lambda col: 100,
            clip_properties_model=types.SimpleNamespace(
                model=model, ignore_update_signal=False, frame_number=1,
                selected=[(types.SimpleNamespace(Position=lambda: 1.0, Start=lambda: 2.0,
                                                End=lambda: 10.0), "clip")],
                update_model=MagicMock()))

        def record_value(item, interpolation, value):
            calls.append(("edit", settings.ENABLE_PLAYBACK_CACHING))
            recorded.append((view.clip_properties_model.frame_number, value))

        view.clip_properties_model.value_updated = record_value
        view.clip_properties_model.update_frame = types.MethodType(
            self.properties_model_module.PropertiesModel.update_frame, view.clip_properties_model)
        view.pause_live_property_caching = lambda: view_type.pause_live_property_caching(view)
        view.resume_live_property_caching = lambda: view_type.resume_live_property_caching(view)
        view.start_transaction = lambda item: setattr(view, "transaction_id", "numeric-drag")
        view.finalize_transaction = lambda: calls.append(("save", settings.ENABLE_PLAYBACK_CACHING))
        event = types.SimpleNamespace(position=lambda: QPointF(50, 10), accept=lambda: None)
        try:
            settings.ENABLE_PLAYBACK_CACHING = True
            with patch.object(self.properties_tableview_module, "get_app",
                              return_value=types.SimpleNamespace(
                                  updates=types.SimpleNamespace(ignore_history=False),
                                  window=types.SimpleNamespace(preview_thread=preview))), \
                 patch.object(self.properties_model_module, "get_app",
                              return_value=types.SimpleNamespace(project=types.SimpleNamespace(
                                  get=lambda key: {"num": 24, "den": 1}))):
                for frame, x in ((49, 50), (50, 60), (51, 70), (51, 80)):
                    preview.current_frame = frame
                    event.position = lambda x=x: QPointF(x, 10)
                    view_type.mouseMoveEvent(view, event)
                    self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
                view_type.mouseReleaseEvent(view, event)
                # Paused dragging must use the explicitly selected property frame.
                playing[0] = False
                view.clip_properties_model.frame_number = 90
                preview.current_frame = 60
                view.mouse_pressed = True
                view.previous_x = 10
                view.diff_length = 0
                view_type.mouseMoveEvent(view, event)
                view_type.mouseReleaseEvent(view, event)
            self.assertEqual([frame for frame, value in recorded], [73, 74, 75, 75, 90])
            self.assertEqual(len(calls), 7)
            self.assertTrue(all(cache is False for action, cache in calls))
            view.clip_properties_model.update_model.assert_not_called()
            self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
        finally:
            settings.ENABLE_PLAYBACK_CACHING = original

    def test_color_wheel_drag_keeps_cache_suspended_through_final_save(self):
        view_type = self.properties_tableview_module.PropertiesTableView
        settings = openshot.Settings.Instance()
        original = settings.ENABLE_PLAYBACK_CACHING
        updates = types.SimpleNamespace(ignore_history=False)
        calls = []
        view = types.SimpleNamespace(
            live_property_cache_paused=False, _is_playing=lambda: True,
            live_property_session={"property_type": "colorgrade_wheels", "item": object()},
            transaction_id=None)
        view.pause_live_property_caching = lambda: view_type.pause_live_property_caching(view)
        view.resume_live_property_caching = lambda: view_type.resume_live_property_caching(view)

        def start(item):
            calls.append(("start", settings.ENABLE_PLAYBACK_CACHING))
            view.transaction_id = "wheel-drag"

        def finish():
            calls.append(("save", settings.ENABLE_PLAYBACK_CACHING))
            view.transaction_id = None

        view.start_transaction = start
        view.finalize_transaction = finish
        try:
            settings.ENABLE_PLAYBACK_CACHING = True
            with patch.object(self.properties_tableview_module, "get_app",
                              return_value=types.SimpleNamespace(updates=updates)):
                view_type._wheels_drag_started(view)
                self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
                view_type._wheels_drag_finished(view)
            self.assertEqual(calls, [("start", False), ("save", False)])
            self.assertTrue(settings.ENABLE_PLAYBACK_CACHING)
            self.assertFalse(updates.ignore_history)
        finally:
            settings.ENABLE_PLAYBACK_CACHING = original

    def test_insert_keyframe_adds_current_color_property_frame(self):
        saved = []
        refreshed = SignalRecorder()
        self.app.window = types.SimpleNamespace(refreshFrameSignal=refreshed)

        effect = types.SimpleNamespace(
            data={
                "wave_color": {
                    "red": {"Points": [{"co": {"X": 1.0, "Y": 0.0}, "interpolation": openshot.LINEAR}]},
                    "green": {"Points": [{"co": {"X": 1.0, "Y": 123.0}, "interpolation": openshot.LINEAR}]},
                    "blue": {"Points": [{"co": {"X": 1.0, "Y": 255.0}, "interpolation": openshot.LINEAR}]},
                    "alpha": {"Points": [{"co": {"X": 1.0, "Y": 255.0}, "interpolation": openshot.LINEAR}]},
                }
            },
        )
        effect.save = lambda: saved.append(effect.data)

        model = QStandardItemModel()
        label = QStandardItem("Wave Color")
        label.setData((
            "wave_color",
            {
                "type": "color",
                "red": {"value": 0},
                "green": {"value": 123},
                "blue": {"value": 255},
                "alpha": {"value": 255},
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": None,
                "max": 255.0,
            },
        ))
        value = QStandardItem("")
        value.setData([("effect-1", "effect")])
        model.appendRow([label, value])

        parent = types.SimpleNamespace(
            currentIndex=lambda: model.index(0, 0),
            clearSelection=lambda: None,
            setCurrentIndex=lambda index: None,
        )
        helper = self.properties_model_module.PropertiesModel.__new__(
            self.properties_model_module.PropertiesModel)
        helper.model = model
        helper.parent = parent
        helper.frame_number = 30
        helper._trim_preview_mode = False

        with patch.object(self.properties_model_module.Effect, "get", return_value=effect):
            helper.insert_keyframe(value)

        self.assertEqual(len(saved), 1)
        color = effect.data["wave_color"]
        self.assertIn(30, [point["co"]["X"] for point in color["red"]["Points"]])
        self.assertIn(30, [point["co"]["X"] for point in color["green"]["Points"]])
        self.assertIn(30, [point["co"]["X"] for point in color["blue"]["Points"]])
        self.assertIn(30, [point["co"]["X"] for point in color["alpha"]["Points"]])
        self.assertEqual(refreshed.calls, [()])

    def test_ripple_delete_gap_shifts_only_later_items_on_same_layer(self):
        saved = []
        clips = [
            types.SimpleNamespace(data={"position": 4.0}, save=lambda: saved.append("clip-before")),
            types.SimpleNamespace(data={"position": 9.0}, save=lambda: saved.append("clip-after")),
        ]
        transitions = [
            types.SimpleNamespace(data={"position": 8.0}, save=lambda: saved.append("tran-before")),
            types.SimpleNamespace(data={"position": 12.0}, save=lambda: saved.append("tran-after")),
        ]

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.main_window_module.Clip, "filter", return_value=clips))
            stack.enter_context(
                patch.object(self.main_window_module.Transition, "filter", return_value=transitions)
            )
            self.main_window_module.MainWindow.ripple_delete_gap(
                types.SimpleNamespace(),
                ripple_start=8.0,
                layer=1,
                total_gap=2.5,
            )

        self.assertEqual(clips[0].data["position"], 4.0)
        self.assertEqual(clips[1].data["position"], 6.5)
        self.assertEqual(transitions[0].data["position"], 8.0)
        self.assertEqual(transitions[1].data["position"], 9.5)
        self.assertEqual(saved, ["clip-after", "tran-after"])
