"""
 @file
 @brief Cooperative progress for ordered project edits on the Qt thread.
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
 along with OpenShot Video Editor.  If not, see <http://www.gnu.org/licenses/>.
"""

from contextlib import nullcontext
from time import monotonic

from qt_api import QDialog, QEventLoop, QProgressBar, QPushButton, QTimer, QVBoxLayout
from classes.app import get_app


BULK_COUNT = 16


class _MoveProgress(QDialog):
    """Closing halfway through a group move would split the selection."""

    def reject(self):
        pass


def run_timeline_add(timeline, steps, total, transaction_id, *, parent=None):
    """Keep dialog and drop inserts in one transaction with one final refresh."""
    app = get_app()
    previous = app.updates.transaction_id
    bulk = total >= BULK_COUNT
    try:
        if bulk:
            timeline._batch_adding = True
            timeline.window.IgnoreUpdates.emit(True, False)
        app.updates.transaction_id = transaction_id
        table = getattr(app.window, "propertyTableView", None)
        model = getattr(table, "clip_properties_model", None)
        with model.defer_timeline_refresh() if bulk and model is not None else nullcontext():
            return run_batch(steps, total, app._tr("Adding to Timeline"), parent=parent)
    finally:
        app.updates.transaction_id = previous
        if bulk:
            timeline._batch_adding = False
            timeline.window.IgnoreUpdates.emit(False, False)


def run_batch(steps, total, title, *, cancellable=True, parent=None):
    """Consume a generator in short slices. None means waiting for a worker.

    Keep editing modal so unrelated user edits cannot join the undo transaction.
    A single-shot timer cannot re-enter the iterator during a sequence prompt.
    """
    if total is not None and total < BULK_COUNT:
        for _ in steps:
            pass
        return True

    dialog = (QDialog if cancellable else _MoveProgress)(parent if parent is not None else get_app().window)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    progress = QProgressBar(dialog)
    progress.setMinimumWidth(320)
    progress.setRange(0, total or 0)
    progress.setFormat(title + "  %v / %m")
    progress.setValue(0)
    layout.addWidget(progress)
    if cancellable:
        stop = QPushButton(get_app()._tr("Stop"), dialog)
        stop.setAutoDefault(False)
        stop.clicked.connect(dialog.reject)
        layout.addWidget(stop)
    timer = QTimer(dialog)
    timer.setSingleShot(True)
    errors = []
    completed = 0
    finished = False
    # Fast imports and directory scans should not flash a modal dialog.
    # Keep painting and servicing timers while deferring editor input.
    initial = QEventLoop()
    delay = QTimer(dialog)
    delay.setSingleShot(True)
    delay.timeout.connect(initial.quit)

    def advance():
        nonlocal completed, finished
        deadline = monotonic() + 0.012
        try:
            while True:
                count = next(steps)
                if count is not None:
                    completed = count
                if count is None or monotonic() >= deadline:
                    progress.setValue(completed)
                    timer.start(4 if count is None else 1)
                    return
        except StopIteration:
            finished = True
            initial.quit()
            dialog.accept()
        except Exception as error:
            errors.append(error)
            initial.quit()
            dialog.done(0)

    timer.timeout.connect(advance)
    timer.start(0)
    try:
        delay.start(150)
        initial.exec_(QEventLoop.ExcludeUserInputEvents)
        delay.stop()
        accepted = finished or (not errors and dialog.exec_())
    finally:
        timer.stop()
        steps.close()
        dialog.deleteLater()
    if errors:
        raise errors[0]
    return bool(accepted)
