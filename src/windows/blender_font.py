"""Resolve the actual face selected by Qt for Blender's file-based font API."""
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys

from fontTools.ttLib import TTCollection, TTFont, TTLibError
from qt_api import (QT_VERSION_STR, QComboBox, QFontComboBox, QFontDatabase, QFontInfo, QHBoxLayout,
                    QPushButton, QRawFont, QStandardPaths, QTemporaryDir, QWidget)

log = logging.getLogger(__name__)


def font_files(raw):
    """Include fontconfig's custom directories and platform/user font locations."""
    yield Path(__file__).resolve().parents[1] / "images/fonts/Ubuntu-R.ttf"
    if sys.platform.startswith("linux"):
        try:
            # Check fontconfig's best match first, then verify against Qt below.
            pattern = "%s:style=%s" % (raw.familyName(), raw.styleName())
            match = subprocess.check_output(
                ["fc-match", "--format=%{file}", "--", pattern], timeout=3)
            if match:
                yield Path(os.fsdecode(match))
            output = subprocess.check_output(
                ["fc-list", "--format=%{file}\\n"], timeout=3)
            yield from map(Path, os.fsdecode(output).splitlines())
        except (OSError, subprocess.SubprocessError):
            pass

    locations = getattr(QStandardPaths, "StandardLocation", QStandardPaths)
    roots = list(map(Path, QStandardPaths.standardLocations(locations.FontsLocation)))
    if sys.platform == "win32":
        roots.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        if os.environ.get("LOCALAPPDATA"):
            roots.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts")
    elif sys.platform == "darwin":
        roots.extend([Path("/System/Library/Fonts"), Path("/Library/Fonts"),
                      Path.home() / "Library/Fonts"])
    else:
        roots.extend([Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
                      Path.home() / ".fonts"])
    for root in dict.fromkeys(roots):
        for folder, _, files in os.walk(root):
            for filename in files:
                yield Path(folder) / filename


def resolve_font(raw, folder):
    """Match OpenType tables directly, independent of translated names and filenames."""
    if not raw.isValid():
        return None
    name = bytes(raw.fontTable("name"))
    if not name:
        return None
    seen = set()
    for path in font_files(raw):
        suffix = path.suffix.lower()
        if suffix not in (".ttf", ".otf", ".ttc", ".otc") or path in seen:
            continue
        seen.add(path)
        collection = suffix in (".ttc", ".otc")
        try:
            reader = TTCollection if collection else TTFont
            with path.open("rb") as stream, reader(stream, lazy=True) as source:
                for face in source.fonts if collection else [source]:
                    if face.getTableData("name") != name:
                        continue
                    if not collection:
                        return str(path)
                    # Blender has no face index parameter. Save only the chosen
                    # face in the title's private render folder.
                    target = Path(folder) / ("face.otf" if face.sfntVersion == "OTTO" else "face.ttf")
                    face.save(str(target))
                    return str(target)
        except (OSError, TTLibError, KeyError, ValueError, struct.error, AssertionError) as error:
            log.debug("Skipping font %s: %s", path, error)
    return None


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
