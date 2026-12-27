"""Portable checks for the animated title picker and shared Blender helpers."""
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from classes.blender_font_fallback import _checksum
from qt_api import QApplication, QFont, QFormLayout, QRawFont, QScrollArea, QWidget
from tests.qt_test_app import get_or_create_app
from windows import blender_font

SRC = Path(__file__).resolve().parents[1]
FONT = SRC / "images/fonts/Ubuntu-R.ttf"
SCRIPTS = SRC / "blender/scripts"


class BlenderFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, _ = get_or_create_app(lambda: QApplication([]))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="Title 日本語 ")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_picker_default_selection_and_reset(self):
        picker = blender_font.BlenderFontPicker(str)
        self.assertEqual(picker.font_path(self.folder), "Bfont")
        self.assertGreater(picker.family.count(), 0)
        picker.family.setCurrentIndex(0)
        self.assertFalse(picker.reset_button.isHidden())
        picker.reset_button.click()
        self.assertEqual(picker.font_path(self.folder), "Bfont")

    def test_narrow_settings_form_keeps_font_controls_in_view(self):
        area = QScrollArea()
        self.addCleanup(area.close)
        area.setWidgetResizable(True)
        form = QWidget()
        area.setWidget(form)
        layout = QFormLayout(form)
        picker = blender_font.BlenderFontPicker(str)
        layout.addRow("Font Name", picker)
        area.resize(320, 180)
        area.show()
        self.app.processEvents()
        self.assertTrue(picker.style_box.isHidden())
        self.assertTrue(picker.reset_button.isHidden())
        picker.family.setCurrentIndex(0)
        picker.style_box.addItem("Extra Condensed Semi Bold Italic")
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(area.horizontalScrollBar().maximum(), 0)
        self.assertGreater(picker.style_box.y(), picker.family.geometry().bottom())
        self.assertLess(picker.reset_button.geometry().right(), picker.width())
        picker.reset_button.click()
        self.assertTrue(picker.style_box.isHidden())
        self.assertTrue(picker.reset_button.isHidden())

    def test_installed_family_resolves_and_is_cached(self):
        picker = blender_font.BlenderFontPicker(str)
        for family in ("Arial", "DejaVu Sans", "Liberation Sans", "Noto Sans"):
            if picker.family.findText(family) >= 0:
                break
        else:
            self.skipTest("No standard test family installed")
        picker.family.setCurrentFont(QFont(family))
        path = picker.font_path(self.folder)
        self.assertTrue(path)
        self.assertTrue(Path(path).is_file())
        with patch.object(blender_font, "resolve_font") as resolve:
            self.assertEqual(picker.font_path(self.folder), path)
            resolve.assert_not_called()

    def test_round_trip_selected_face_with_unicode_path(self):
        raw = QRawFont(str(FONT), 16)
        result = blender_font.resolve_font(raw, self.folder)
        self.assertEqual(Path(result).parent, self.folder)
        selected = QRawFont(result, 16)
        self.assertTrue(selected.isValid())
        for tag in ("name", "cmap", "glyf", "hmtx"):
            self.assertEqual(selected.fontTable(tag), raw.fontTable(tag))

    def test_original_file_is_preferred_and_fallback_is_readable(self):
        raw = QRawFont(str(FONT), 16)
        original = FONT.read_bytes()
        with patch.object(blender_font, "_original_font", return_value=original):
            path = blender_font.resolve_font(raw, self.folder)
            self.assertEqual(Path(path).read_bytes(), original)
        with patch.object(blender_font, "_original_font", return_value=None):
            path = blender_font.resolve_font(raw, self.folder)
            self.assertEqual(QRawFont(path, 16).fontTable("glyf"), raw.fontTable("glyf"))
            self.assertEqual(_checksum(Path(path).read_bytes()), 0xb1b0afba)

    def test_collection_only_swaps_face_offsets(self):
        # Minimal two-face directory with one name record per face.
        header = struct.pack(">4s4I", b"ttcf", 0x10000, 2, 20, 48)
        directory = b"".join(struct.pack(">IH6x4sIII", 0x10000, 1, b"name", 0, pos, 3)
                             for pos in (76, 80))
        data = header + directory + b"one\0two"
        raw = Mock()
        raw.fontTable.side_effect = lambda tag: b"two" if tag == "name" else data
        self.assertEqual(blender_font._original_font(raw),
                         data[:12] + struct.pack(">II", 48, 20) + data[20:])
        raw.fontTable.side_effect = lambda tag: b"absent" if tag == "name" else data
        self.assertIsNone(blender_font._original_font(raw))

    def test_variable_weights_collapse_but_static_styles_remain(self):
        picker = blender_font.BlenderFontPicker(str)
        picker.db = Mock()
        picker.db.styles.return_value = ["Thin", "Bold", "Italic", "Black"]
        picker.db.font.side_effect = lambda family, style, size: style

        def face(style):
            raw = Mock()
            raw.fontTable.return_value.isEmpty.return_value = style == "Black"
            head = bytes(45) + bytes([2 if style == "Italic" else 0])
            raw.fontTable.side_effect = lambda tag: head if tag == "head" else raw.fontTable.return_value
            return raw

        with patch.object(blender_font, "QRawFont") as fonts:
            fonts.fromFont.side_effect = face
            styles, _ = picker._styles("Example")
        self.assertEqual(set(styles), {"Default", "Default Italic", "Black"})

    def test_collection_faces_remain_distinct(self):
        picker = blender_font.BlenderFontPicker(str)
        families = ("Noto Sans CJK JP", "Noto Sans CJK SC")
        if any(picker.family.findText(f) < 0 for f in families):
            self.skipTest("Noto CJK collection unavailable")
        for family in families:
            picker.family.setCurrentFont(QFont(family))
            selected = QRawFont(picker.font_path(self.folder), 16)
            self.assertEqual(selected.familyName(), family)

    def test_invalid_face_and_missing_directory(self):
        self.assertIsNone(blender_font.resolve_font(QRawFont(), self.folder))
        raw = QRawFont(str(FONT), 16)
        self.assertIsNone(blender_font.resolve_font(raw, self.folder / "missing"))

    def test_loader_and_all_text_slots(self):
        bpy = Mock()
        with patch.dict(sys.modules, bpy=bpy):
            helpers = runpy.run_path(str(SCRIPTS / "base.py.in"))
        fonts = bpy.data.fonts
        load = helpers["load_font"]
        self.assertIs(load("Bfont"), fonts.get.return_value)
        fonts.load.assert_not_called()
        face = load(str(FONT))
        fonts.load.assert_called_once_with(str(FONT), check_existing=True)
        text = Mock()
        helpers["apply_text_font"](text, face)
        for slot in ("font", "font_bold", "font_italic", "font_bold_italic"):
            self.assertIs(getattr(text, slot), face)
        fonts.load.side_effect = RuntimeError("Invalid font")
        self.assertIs(load("missing.ttf"), fonts.get.return_value)

    def test_text_templates_use_shared_loader(self):
        base = (SCRIPTS / "base.py.in").read_text(encoding="utf-8")
        for xml in SCRIPTS.parent.glob("*.xml"):
            with self.subTest(template=xml.stem):
                script = (SCRIPTS / (xml.stem + ".py.in")).read_text(encoding="utf-8")
                compile(base + "\n" + script, xml.stem, "exec")
                if ".body =" in script:
                    param = ElementTree.parse(xml).find(".//param[@name='fontname']")
                    self.assertEqual(param.get("type"), "font")
                    self.assertEqual(param.findtext("default"), "Bfont")
                    self.assertNotIn("def load_font(", script)
                    self.assertIn("apply_text_font(", script)
