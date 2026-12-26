"""
 @file
 @brief This file contains the add to timeline model
 @author Jonathan Thomas <jonathan@openshot.org>

 @section LICENSE

 Copyright (c) 2008-2018 OpenShot Studios, LLC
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

import os

from qt_api import Qt, QtCore

from classes.app import get_app


class TimelineModel(QtCore.QAbstractTableModel):
    """Ordered file references with live decorations from Project Files."""

    def __init__(self, parent=None):
        super().__init__(parent)
        app = get_app()
        self.headers = (app._tr("Thumb"), app._tr("Name"))
        self.files = []
        self.rows_by_id = {}
        self.source = app.window.files_model
        self.source.model.dataChanged.connect(self._source_changed)

    def update_model(self, files=None):
        self.beginResetModel()
        if files is not None:
            self.files = list(files)
        self.rows_by_id = {file.id: row for row, file in enumerate(self.files)}
        self.endResetModel()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.files)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole and 0 <= section < len(self.headers):
            return self.headers[section]

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.files):
            return None
        file = self.files[index.row()]
        if role == Qt.DecorationRole and index.column() == 0:
            source = self.source.model_ids.get(file.id)
            if source is not None and source.isValid():
                return self.source.model.index(source.row(), 0).data(Qt.DecorationRole)
        if role == Qt.ToolTipRole:
            return os.path.basename(file.data["path"])
        if role == Qt.DisplayRole and index.column() == 1:
            name = file.data.get("name", os.path.basename(file.data["path"]))
            return name[:20] + "..." if len(name) > 20 else name

    def _source_changed(self, first, last, roles):
        if first.column() != 0 or (roles and Qt.DecorationRole not in roles):
            return
        for row in range(first.row(), last.row() + 1):
            file_id = self.source.model.index(row, 5).data()
            target = self.rows_by_id.get(file_id)
            if target is not None:
                index = self.index(target, 0)
                self.dataChanged.emit(index, index, [Qt.DecorationRole])
