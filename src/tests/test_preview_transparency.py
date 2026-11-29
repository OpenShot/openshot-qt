"""Display-only checkerboard composition and metadata-driven opaque fast path."""
import types
import unittest
from unittest.mock import Mock, patch
import openshot
from qt_api import QApplication, QColor, QImage, QPainter, QRect
from tests.qt_test_app import get_or_create_app

app, _owns_app = get_or_create_app(lambda: QApplication([]))
from windows.video_widget import VideoWidget


class PreviewTransparencyTests(unittest.TestCase):
    def test_alpha_curve_controls_grid_without_materializing_frame_pixels(self):
        timeline = openshot.Timeline(64, 64, openshot.Fraction(30, 1), 48000, 2, openshot.LAYOUT_STEREO)
        project = dict(effects=[], clips=[], layers=[])
        project_get = Mock(side_effect=project.get)
        clock = types.SimpleNamespace(current_frame=1)
        application = types.SimpleNamespace(project=types.SimpleNamespace(get=project_get),
            window=types.SimpleNamespace(timeline_sync=types.SimpleNamespace(timeline=timeline), preview_thread=clock))
        widget = types.SimpleNamespace()
        with patch('windows.video_widget.get_app', return_value=application):
            self.assertFalse(VideoWidget._show_transparency_grid(widget))  # Legacy alpha.
            timeline.color = openshot.Color(255, 0, 0, 255)
            timeline.color.alpha.AddPoint(3, 0, openshot.LINEAR)
            self.assertFalse(VideoWidget._show_transparency_grid(widget))
            clock.current_frame = 2
            self.assertTrue(VideoWidget._show_transparency_grid(widget))
            clock.current_frame = 3
            self.assertTrue(VideoWidget._show_transparency_grid(widget))
            self.assertEqual(project_get.call_count, 3)  # Effects scanned once, not every paint.
            project['clips'] = [dict(effects=[dict(type='ChromaKey')])]
            widget._checker_effects_dirty = True
            timeline.color = openshot.Color(0, 0, 0, 255)
            self.assertTrue(VideoWidget._show_transparency_grid(widget))

    def test_cached_cpu_grid_handles_alpha_and_hidpi_without_modifying_source(self):
        for dpr in (1, 2):
            widget = types.SimpleNamespace()
            for alpha in (0, 64, 255):
                with self.subTest(dpr=dpr, alpha=alpha):
                    target = QImage(64 * dpr, 64 * dpr, QImage.Format_ARGB32_Premultiplied)
                    target.setDevicePixelRatio(dpr)
                    target.fill(QColor('black'))
                    source = QImage(64, 64, QImage.Format_ARGB32_Premultiplied)
                    source.fill(QColor(255, 0, 0, alpha))
                    original = source.copy()
                    painter = QPainter(target)
                    if alpha < 255:
                        VideoWidget._paint_transparency_grid(widget, painter, QRect(0, 0, 64, 64))
                        brush = widget._checker_brush
                        VideoWidget._paint_transparency_grid(widget, painter, QRect(0, 0, 64, 64))
                        self.assertIs(widget._checker_brush, brush)
                    painter.drawImage(QRect(0, 0, 64, 64), source)
                    painter.end()
                    for x, background in ((4, 160), (20, 208)):
                        pixel = target.pixelColor(x * dpr, 4 * dpr)
                        expected_red = round(alpha + background * (1 - alpha / 255))
                        expected_other = round(background * (1 - alpha / 255))
                        self.assertLessEqual(abs(pixel.red() - expected_red), 1)
                        self.assertLessEqual(abs(pixel.green() - expected_other), 1)
                        self.assertEqual(pixel.alpha(), 255)
                    self.assertEqual(source, original)
