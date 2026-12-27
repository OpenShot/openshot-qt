"""Give Blender the same font face Qt selected, including collection members."""
import os
from pathlib import Path
import struct

from classes.blender_font_fallback import standalone_face
from qt_api import (QT_VERSION_STR, QComboBox, QFont, QFontComboBox, QFontDatabase, QFontInfo,
                    QGridLayout, QPushButton, QRawFont, QSizePolicy, QTemporaryDir, QWidget)


def _original_font(raw):
    """Some Qt backends return the whole file for a zero tag."""
    tag = QFont.Tag() if hasattr(QFont, "Tag") else "\0" * 4
    try:
        data = bytes(raw.fontTable(tag))
    except (TypeError, ValueError):
        return None
    if len(data) < 12:
        return None
    if data[:4] in (b"OTTO", b"\x00\x01\x00\x00", b"true"):
        return data
    if data[:4] != b"ttcf":
        return None

    # Blender reads the first face. Swap only the two directory offsets,
    # leaving every table (including shared glyph data) in its original place.
    name = bytes(raw.fontTable("name"))
    if not name:
        return None
    try:
        count, first = struct.unpack_from(">II", data, 8)
        if 12 + count * 4 > len(data):
            return None
        for index in range(count):
            slot = 12 + index * 4
            offset, = struct.unpack_from(">I", data, slot)
            size, = struct.unpack_from(">H", data, offset + 4)
            for pos in range(offset + 12, offset + 12 + size * 16, 16):
                tag, _, start, length = struct.unpack_from(">4sIII", data, pos)
                if tag == b"name" and length == len(name) and data.startswith(name, start):
                    if index == 0:
                        return data
                    result = bytearray(data)
                    struct.pack_into(">I", result, 12, offset)
                    struct.pack_into(">I", result, slot, first)
                    return result
    except struct.error:
        return None
    return None


def resolve_font(raw, folder):
    """Give Blender a local file for the physical face selected in Qt."""
    if not raw.isValid():
        return None
    data = _original_font(raw) or standalone_face(raw)
    if not data:
        return None
    suffix = {b"ttcf": ".ttc", b"OTTO": ".otf"}.get(bytes(data[:4]), ".ttf")
    target = Path(folder) / ("face" + suffix)
    try:
        target.write_bytes(data)
    except OSError:
        return None
    return str(target)


class BlenderFontPicker(QWidget):
    """Offer Qt families and styles while retaining Blender's built-in default."""

    def __init__(self, _, parent=None):
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.family = QFontComboBox()
        self.style_box = QComboBox()
        # Long family and style names must not widen the entire settings form.
        for combo in (self.family, self.style_box):
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.variable_labels = (_("Default"), _("Default Italic"))
        self.reset_button = QPushButton(_("Reset"))
        self.reset_button.setAutoDefault(False)
        self.family.lineEdit().setPlaceholderText(_("Blender Default"))
        self.style_box.setAccessibleName(_("Font Style"))
        layout.setColumnStretch(0, 1)
        layout.addWidget(self.family, 0, 0, 1, 2)
        layout.addWidget(self.style_box, 1, 0)
        layout.addWidget(self.reset_button, 1, 1)
        self.db = QFontDatabase() if QT_VERSION_STR.startswith("5.") else QFontDatabase
        self._temp = None
        self.family.currentFontChanged.connect(self.update_styles)
        self.reset_button.clicked.connect(self.reset)
        self.reset()

    def reset(self):
        self.family.setCurrentIndex(-1)
        self.family.clearEditText()
        self.update_styles()

    def _styles(self, family):
        """Map each renderable label to the corresponding Qt style."""
        styles = {}
        preferred = QFontInfo(self.family.currentFont()).styleName()
        for style in self.db.styles(family):
            raw = QRawFont.fromFont(self.db.font(family, style, 12))
            if not raw.isValid():
                continue
            label = style
            if not raw.fontTable("fvar").isEmpty():
                # Blender only renders default variation coordinates. Use the
                # physical font's macStyle italic bit, not Qt's requested axes.
                head = bytes(raw.fontTable("head"))
                italic = len(head) >= 46 and bool(head[45] & 2)
                label = self.variable_labels[italic]
            if label not in styles or style == preferred:
                styles[label] = style
        return styles, preferred

    def update_styles(self, *args):
        self.style_box.clear()
        family = self.family.currentText().strip()
        self.reset_button.setVisible(bool(family))
        self.style_box.setVisible(bool(family))
        if family:
            styles, preferred = self._styles(family)
            for label, style in styles.items():
                self.style_box.addItem(label, style)
            index = self.style_box.findData(preferred)
            if index < 0:
                index = self.style_box.findText(self.variable_labels[0])
            if index >= 0:
                self.style_box.setCurrentIndex(index)
        self.style_box.setEnabled(self.style_box.count() > 1)
        self._selected = None

    def font_path(self, cache_dir):
        family = self.family.currentText().strip()
        if not family:
            return "Bfont"
        if self.family.findText(family) < 0:
            return None
        style = self.style_box.currentData() or ""
        key = (family, style)
        if self._selected == key and os.path.isfile(self._path):
            return self._path
        font = self.db.font(family, style, 12)
        # Keep extracted faces out of saved project assets. The Qt directory
        # is removed with the picker and is visible to sandboxed Blender builds.
        if self._temp is None:
            self._temp = QTemporaryDir(os.path.join(str(cache_dir), "title-font-XXXXXX"))
        if not self._temp.isValid():
            return None
        self._path = resolve_font(QRawFont.fromFont(font), self._temp.path())
        self._selected = key if self._path else None
        return self._path
