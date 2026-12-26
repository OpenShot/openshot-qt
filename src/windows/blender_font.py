"""Give Blender the same font face Qt selected, including collection members."""
from array import array
import os
from pathlib import Path
import struct
import sys

from qt_api import (QT_VERSION_STR, QComboBox, QFontComboBox, QFontDatabase, QFontInfo,
                    QHBoxLayout, QPushButton, QRawFont, QTemporaryDir, QWidget)


def _checksum(data):
    """OpenType sums padded tables as unsigned big-endian words."""
    words = array("I", data)
    if sys.byteorder == "little":
        words.byteswap()
    return sum(words) & 0xffffffff


def resolve_font(raw, folder):
    """Write Qt's selected outline face as a standalone OpenType file for Blender.

    QRawFont exposes individual tables, not the file or collection index.
    Rebuild only the directory and checksums, keeping Qt's table data intact.
    """
    if not raw.isValid():
        return None
    tags = ("head hhea maxp OS/2 hmtx cmap loca glyf name post cvt fpgm prep gasp "
            "CFF CFF2 VORG BASE GDEF GPOS GSUB JSTF MATH kern vhea vmtx VVAR "
            "avar cvar fvar gvar HVAR MVAR STAT").split()
    tables = {}
    for tag in tags:
        tag = tag.ljust(4)  # OpenType tags are four bytes, space-padded.
        data = bytes(raw.fontTable(tag))
        if data:
            tables[tag] = data
    if not {"head", "hhea", "maxp", "hmtx", "cmap", "name", "post"} <= tables.keys():
        return None
    cff = "CFF " in tables or "CFF2" in tables
    if not cff and not {"glyf", "loca"} <= tables.keys():
        return None

    # The head checksum is calculated with checkSumAdjustment set to zero.
    head = tables["head"]
    if len(head) < 54:
        return None
    tables["head"] = head[:8] + bytes(4) + head[12:]
    count = len(tables)
    exponent = count.bit_length() - 1
    span = 16 << exponent
    header = struct.pack(">4s4H", b"OTTO" if cff else b"\x00\x01\x00\x00",
                         count, span, exponent, count * 16 - span)
    directory = bytearray(header)
    offset = len(header) + count * 16
    payload = bytearray()
    total = 0
    for tag, data in sorted(tables.items()):
        if tag == "head":
            adjustment = len(payload) + 8
        padded = data + bytes(-len(data) % 4)
        checksum = _checksum(padded)
        total += checksum
        directory.extend(struct.pack(">4sIII", tag.encode("ascii"), checksum, offset, len(data)))
        payload.extend(padded)
        offset += len(padded)
    # The OpenType specification requires this checksum for the whole file.
    correction = (0xB1B0AFBA - total - _checksum(directory)) & 0xffffffff
    struct.pack_into(">I", payload, adjustment, correction)
    target = Path(folder) / ("face.otf" if cff else "face.ttf")
    try:
        with target.open("wb") as output:
            output.write(directory)
            output.write(payload)
    except OSError:
        return None
    return str(target)


class BlenderFontPicker(QWidget):
    """Offer Qt families and styles while retaining Blender's built-in default."""

    def __init__(self, _, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.family = QFontComboBox()
        self.family.setMinimumContentsLength(12)
        policies = getattr(QComboBox, "SizeAdjustPolicy", QComboBox)
        self.family.setSizeAdjustPolicy(policies.AdjustToMinimumContentsLengthWithIcon)
        self.style_box = QComboBox()
        self.reset_button = QPushButton(_("Reset"))
        self.reset_button.setAutoDefault(False)
        self.family.lineEdit().setPlaceholderText(_("Blender Default"))
        self.style_box.setAccessibleName(_("Font Style"))
        layout.addWidget(self.family, 1)
        layout.addWidget(self.style_box)
        layout.addWidget(self.reset_button)
        self.db = QFontDatabase() if QT_VERSION_STR.startswith("5.") else QFontDatabase
        self._temp = None
        self.family.currentFontChanged.connect(self.update_styles)
        self.reset_button.clicked.connect(self.reset)
        self.reset()

    def reset(self):
        self.family.setCurrentIndex(-1)
        self.family.clearEditText()
        self.update_styles()

    def update_styles(self, *args):
        self.style_box.clear()
        family = self.family.currentText().strip()
        self.style_box.setEnabled(bool(family))
        self.reset_button.setEnabled(bool(family))
        if family:
            self.style_box.addItems(self.db.styles(family))
            self.style_box.setCurrentText(QFontInfo(self.family.currentFont()).styleName())
        self._selected = None

    def font_path(self, cache_dir):
        family = self.family.currentText().strip()
        if not family:
            return "Bfont"
        if self.family.findText(family) < 0:
            return None
        style = self.style_box.currentText()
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
