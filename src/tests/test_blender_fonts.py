"""Portable checks for the animated title picker and shared Blender helpers."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from fontTools.ttLib import TTCollection, TTFont
from qt_api import QApplication, QFont, QRawFont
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
        self.assertTrue(picker.reset_button.isEnabled())
        picker.reset_button.click()
        self.assertEqual(picker.font_path(self.folder), "Bfont")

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

    def test_collection_selects_second_face_and_preserves_unicode_paths(self):
        raw = QRawFont(str(FONT), 16)
        self.assertTrue(raw.isValid())
        collection = TTCollection()
        collection.fonts = [TTFont(FONT), TTFont(FONT)]
        self.addCleanup(collection.close)
        collection.fonts[0]["name"].setName("Other face", 1, 3, 1, 0x409)
        path = self.folder / "多言語.TTC"
        collection.save(str(path))
        with patch.object(blender_font, "font_files", return_value=[path]):
            result = blender_font.resolve_font(raw, self.folder)
        self.assertEqual(Path(result).parent, self.folder)
        with TTFont(result) as selected:
            self.assertEqual(selected.getTableData("name"), bytes(raw.fontTable("name")))

    def test_skip_unreadable_fonts_and_use_original_single_font(self):
        raw = QRawFont(str(FONT), 16)
        invalid = self.folder / "bad.otf"
        invalid.write_bytes(b"invalid")
        with patch.object(blender_font, "font_files", return_value=[invalid, FONT]):
            self.assertEqual(blender_font.resolve_font(raw, self.folder), str(FONT))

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
