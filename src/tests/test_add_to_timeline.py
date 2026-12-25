"""
 @file
 @brief Regression tests for Add to Timeline dialog helpers
"""

import os
import sys
import types
import unittest
from unittest.mock import Mock, patch


PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if PATH not in sys.path:
    sys.path.append(PATH)

from qt_api import QCoreApplication, Qt
from qt_api import QApplication

from tests.qt_test_app import ensure_app_state as ensure_qt_app_state, get_or_create_app

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)


class DummySettings:
    def __init__(self):
        self.values = {
            "default-profile": "HD 720p 30 fps",
            "default-samplerate": 48000,
            "default-channels": 2,
        }

    def get(self, key):
        return self.values.get(key)


class DummyApp(QApplication):
    def __init__(self):
        super().__init__([])
        self.settings = DummySettings()

    def get_settings(self):
        return self.settings

    def _tr(self, text):
        return text


def ensure_app_state(app):
    return ensure_qt_app_state(app, DummySettings)


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class AddToTimelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app, cls._owns_app = get_or_create_app(DummyApp)
        cls.app = ensure_app_state(app)
        import windows.add_to_timeline as add_to_timeline_module
        cls.add_to_timeline_module = add_to_timeline_module

    def test_large_list_reuses_live_project_thumbnails_after_reordering(self):
        from qt_api import QIcon, QPixmap, QStandardItemModel
        from windows.models.add_to_timeline_model import TimelineModel

        files = [types.SimpleNamespace(id=str(i), data={"path": f"{i}.jpg"}) for i in range(1000)]
        source = QStandardItemModel(1, 6)
        source.setData(source.index(0, 5), "0")
        project_files = types.SimpleNamespace(model=source, model_ids={"0": source.index(0, 5)},
                                              request_thumbnail=Mock())
        app = types.SimpleNamespace(window=types.SimpleNamespace(files_model=project_files), _tr=str)
        with patch("windows.models.add_to_timeline_model.get_app", return_value=app):
            model = TimelineModel()
            model.update_model(files)
            self.assertEqual(model.rowCount(), 1000)
            model.files.reverse()
            model.update_model()
            self.assertEqual(model.index(999, 1).data(), "0.jpg")
            project_files.request_thumbnail.assert_not_called()
            changed = Recorder()
            model.dataChanged.connect(changed)
            icon = QIcon(QPixmap(8, 8))
            source.setData(source.index(0, 0), icon, Qt.DecorationRole)
            self.assertEqual(changed.calls[0][0][0].row(), 999)
            self.assertEqual(model.index(999, 0).data(Qt.DecorationRole).cacheKey(), icon.cacheKey())
            model.update_model([])
            self.assertEqual(model.rowCount(), 0)

    def test_cancel_removes_only_current_stage_and_preserves_redo(self):
        from classes.updates import UpdateAction, UpdateManager
        from windows import import_progress

        updates = UpdateManager()
        updates.transaction_id = "drop"
        updates.insert(["files"], {"id": "existing"})
        redo = UpdateAction("insert", ["clips"], {"id": "other"})
        updates.redoHistory.append(redo)
        listener = Mock()
        updates.add_listener(listener)

        def run(steps, total, title, **kwargs):
            list(steps)
            return not kwargs.get("cancellable", True)

        def add():
            updates.insert(["clips"], {"id": "new"})
            updates.insert(["effects"], {"id": "fade"})
            yield 1

        app = types.SimpleNamespace(updates=updates, _tr=str)
        with patch.object(import_progress, "get_app", return_value=app), \
                patch.object(import_progress, "run_batch", side_effect=run):
            self.assertFalse(import_progress.run_insert_batch(add(), 100, "Adding"))
        self.assertEqual([a.values["id"] for a in updates.actionHistory], ["existing"])
        self.assertEqual(updates.redoHistory, [redo])
        self.assertEqual([call.args[0].key for call in listener.changed.call_args_list[-2:]],
                         [["effects", {"id": "fade"}], ["clips", {"id": "new"}]])

    def test_stopped_timeline_add_restores_outer_transaction_and_updates(self):
        from windows import import_progress

        app = types.SimpleNamespace(window=None, updates=types.SimpleNamespace(transaction_id="previous", actionHistory=[], redoHistory=[]), _tr=str)
        timeline = Mock()
        def stop(steps, total, title, **kwargs):
            self.assertTrue(timeline._batch_adding)
            self.assertEqual(app.updates.transaction_id, "dialog")
            return False

        with patch.object(import_progress, "get_app", return_value=app), \
                patch.object(import_progress, "run_batch", side_effect=stop):
            self.assertFalse(import_progress.run_timeline_add(timeline, iter(()), 1000, "dialog"))
        self.assertEqual(app.updates.transaction_id, "previous")
        self.assertFalse(timeline._batch_adding)
        self.assertEqual([call.args for call in timeline.window.IgnoreUpdates.emit.call_args_list],
                         [(True, False), (False, False)])

    def test_select_added_items_uses_timeline_selection_api_and_clears_file_selection(self):
        add_selection_js = Recorder()
        set_focus = Recorder()
        update = Recorder()
        mark_dirty = Recorder()
        file_clear = Recorder()
        list_clear = Recorder()

        win = types.SimpleNamespace(
            timeline=types.SimpleNamespace(
                AddSelectionJS=add_selection_js,
                setFocus=set_focus,
                update=update,
                geometry=types.SimpleNamespace(mark_dirty=mark_dirty),
            ),
            files_model=types.SimpleNamespace(
                selection_model=types.SimpleNamespace(clearSelection=file_clear),
                list_selection_model=types.SimpleNamespace(clearSelection=list_clear),
            ),
            addSelection=Recorder(),
        )

        self.add_to_timeline_module.AddToTimeline._select_added_items(
            object(),
            win,
            ["C1", "C2", "C3"],
        )

        self.assertEqual(
            add_selection_js.calls,
            [
                (("C1", "clip", True), {}),
                (("C2", "clip", False), {}),
                (("C3", "clip", False), {}),
            ],
        )
        self.assertEqual(file_clear.calls, [((), {})])
        self.assertEqual(list_clear.calls, [((), {})])
        self.assertEqual(set_focus.calls, [((), {})])
        self.assertEqual(mark_dirty.calls, [((), {})])
        self.assertEqual(update.calls, [((), {})])


if __name__ == "__main__":
    unittest.main()
