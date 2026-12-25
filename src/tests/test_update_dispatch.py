"""Regression tests for update listener dispatch."""

import unittest
from unittest.mock import Mock, patch

from qt_api import QApplication, QEvent, QObject
from classes.updates import UpdateAction, UpdateManager


class UpdateDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_group_move_history_replays_only_timing_fields_in_order(self):
        manager = UpdateManager()
        app = Mock()
        replay = app.window.timeline.replay_clip_moves
        replay.side_effect = lambda transaction, steps, count: list(steps)
        observed = []
        listener = Mock()
        listener.changed.side_effect = lambda action: observed.append((action.key[1]["id"], action.values))
        manager.add_listener(listener)
        unrelated = UpdateAction("update", ["scale"], 3, 2)
        first, second = [
            UpdateAction("update", ["clips", {"id": cid}], {"position": 10},
                         {"id": cid, "position": 2, "reader": {"path": cid}}, "move")
            for cid in ("A", "B")
        ]
        manager.actionHistory = [first, unrelated, second]
        with patch("classes.updates.get_app", return_value=app):
            manager.undo()
            self.assertEqual(manager.actionHistory, [unrelated])
            self.assertEqual(manager.redoHistory, [second, first])
            manager.redo()
        self.assertEqual(replay.call_count, 2)
        self.assertEqual(observed, [("B", {"position": 2}), ("A", {"position": 2}),
                                    ("A", {"position": 10}), ("B", {"position": 10})])
        self.assertEqual(first.old_values["reader"], {"path": "A"})
        self.assertEqual(manager.redoHistory, [])

    def test_bulk_add_and_delete_history_round_trips(self):
        for kind in ("insert", "delete"):
            manager = UpdateManager()
            app = Mock()
            app.window.run_structural_edits.side_effect = lambda steps, *args: list(steps)
            listener = Mock()
            manager.add_listener(listener)
            for collection in ("clips", "effects"):
                item = {"id": collection}
                if kind == "insert":
                    manager.insert([collection], item)
                else:
                    manager.delete([collection, item])
                    manager.last_action.old_values = item
                manager.last_action.transaction = "batch"
            with patch("classes.updates.get_app", return_value=app):
                for _ in range(2):
                    manager.undo()
                    self.assertFalse(manager.actionHistory)
                    manager.redo()
                    self.assertFalse(manager.redoHistory)
                    self.assertEqual([a.key[0] for a in manager.actionHistory], ["clips", "effects"])
            self.assertEqual(app.window.run_structural_edits.call_count, 4)
            for call in listener.changed.call_args_list:
                action = call.args[0]
                if action.type == "delete":
                    self.assertEqual(action.key[1]["id"], action.key[0])
                else:
                    self.assertEqual(action.values["id"], action.key[0])

    def test_mixed_history_does_not_batch_as_movement(self):
        manager = UpdateManager()
        app = Mock()
        actions = [UpdateAction("update", ["clips", {"id": "A"}], {"layer": 2}, {"layer": 1}, "tx"),
                   UpdateAction("delete", ["clips", {"id": "B"}], None, {"id": "B"}, "tx")]
        with patch("classes.updates.get_app", return_value=app):
            self.assertFalse(manager._replay_clip_moves([0, 1], actions, undo=True))
        app.window.timeline.replay_clip_moves.assert_not_called()

    def test_deleted_qt_listener_does_not_block_live_listeners(self):
        manager = UpdateManager()
        deleted = QObject()
        deleted.changed = Mock(side_effect=lambda action: deleted.objectName())
        live = Mock()
        manager.add_listener(deleted)
        manager.add_listener(live)
        deleted.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

        action = UpdateAction("load", [], {})
        manager.dispatch_action(action)

        self.assertNotIn(deleted, manager.updateListeners)
        deleted.changed.assert_not_called()
        live.changed.assert_called_once_with(action)

    def test_failed_insert_retains_exception_and_action_path(self):
        manager = UpdateManager()
        failed = Mock()
        failed.changed.side_effect = MemoryError()
        following = Mock()
        manager.add_listener(failed)
        manager.add_listener(following)
        action = UpdateAction("insert", ["clips"], {"id": "new"})

        with self.assertLogs("OpenShot", level="ERROR") as logs:
            manager.dispatch_action(action)

        record = logs.records[0]
        self.assertIs(record.exc_info[0], MemoryError)
        self.assertIn("clips", record.getMessage())
        self.assertIn("insert", record.getMessage())
        # Do not notify later views of an insertion the project rejected.
        following.changed.assert_not_called()
