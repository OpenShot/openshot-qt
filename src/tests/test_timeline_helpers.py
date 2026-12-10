"""
 @file
 @brief This file contains unit tests for timeline helper logic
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
 along with OpenShot Library.  If not, see <http://www.gnu.org/licenses/>.
 """

import copy
import importlib
import json
import math
import os
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from fractions import Fraction
from unittest.mock import MagicMock, patch

import openshot


PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if PATH not in sys.path:
    sys.path.append(PATH)

from qt_api import QCoreApplication, QPointF, QRect, QRectF, Qt
from qt_api import QColor, QCursor, QImage, QPainter
from qt_api import QAction, QApplication, QWidget
from classes import info
from classes.updates import UpdateAction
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

    def set(self, key, value):
        self.values[key] = value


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


class TimelineHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app, cls._owns_app = get_or_create_app(DummyApp)
        cls.app = ensure_app_state(app)
        sys.modules.pop("windows.views.timeline", None)
        cls.timeline_module = importlib.import_module("windows.views.timeline")
        cls.qwidget_base_module = importlib.import_module("windows.views.timeline_backend.qwidget.base")
        cls.geometry_base_module = importlib.import_module("windows.views.timeline_backend.geometry.base")
        cls.geometry_clip_module = importlib.import_module("windows.views.timeline_backend.geometry.clip")
        cls.geometry_transition_module = importlib.import_module("windows.views.timeline_backend.geometry.transition")
        cls.clip_paint_module = importlib.import_module("windows.views.timeline_backend.paint.clip")
        cls.cache_paint_module = importlib.import_module("windows.views.timeline_backend.paint.cache")
        cls.ruler_paint_module = importlib.import_module("windows.views.timeline_backend.paint.ruler")
        cls.transition_paint_module = importlib.import_module("windows.views.timeline_backend.paint.transition")
        cls.qwidget_clip_module = importlib.import_module("windows.views.timeline_backend.qwidget.clip")
        cls.qwidget_transition_module = importlib.import_module("windows.views.timeline_backend.qwidget.transition")
        cls.qwidget_keyframe_module = importlib.import_module("windows.views.timeline_backend.qwidget.keyframe")
        cls.qwidget_keyframe_panel_module = importlib.import_module("windows.views.timeline_backend.qwidget.keyframe_panel")
        cls.qwidget_timecode_module = importlib.import_module("windows.views.timeline_backend.qwidget.timecode")
        cls.thumbnails_module = importlib.import_module("windows.views.timeline_backend.qwidget.thumbnails")
        cls.waveform_module = importlib.import_module("classes.waveform")
        cls.humanity_theme_module = importlib.import_module("themes.humanity.styles")
        cls.cosmic_theme_module = importlib.import_module("themes.cosmic.styles")

    def test_track_header_menu_takes_priority_over_scrolled_items(self):
        base = self.qwidget_base_module.TimelineWidgetBase
        track = types.SimpleNamespace(id="track", data={"number": 5})
        clip = types.SimpleNamespace(id="clip")
        transition = types.SimpleNamespace(id="transition")
        timeline = types.SimpleNamespace(
            ShowTrackMenu=MagicMock(), ShowClipMenu=MagicMock(),
            ShowTransitionMenu=MagicMock(),
        )
        for scroll in (0, 500):
            for item_type in ("clip", "transition"):
                with self.subTest(scroll=scroll, item_type=item_type):
                    timeline.ShowTrackMenu.reset_mock()
                    timeline.ShowClipMenu.reset_mock()
                    timeline.ShowTransitionMenu.reset_mock()
                    rect = QRectF(120 - scroll, 40, 1000, 72)
                    geometry = types.SimpleNamespace(
                        ensure=lambda: None,
                        iter_tracks=lambda: [(QRectF(0, 40, 1200, 72), track,
                                              QRectF(0, 40, 120, 72))],
                        iter_clips=lambda **kw: [(rect, clip, True)] if item_type == "clip" else [],
                        iter_transitions=lambda **kw: [(rect, transition, True)] if item_type == "transition" else [],
                    )
                    helper = types.SimpleNamespace(
                        geometry=geometry, win=types.SimpleNamespace(timeline=timeline),
                        _playhead_hit=lambda pos: False, _marker_at=lambda pos: None,
                        _is_timeline_content_pos=lambda pos: True,
                    )
                    with patch.object(self.qwidget_base_module, "show_menu_with_hover",
                                      side_effect=lambda widget, callback, *args: callback(*args)):
                        self.assertTrue(base._showContextMenu(helper, QPointF(60, 60)))
                        timeline.ShowTrackMenu.assert_called_once_with("track")
                        timeline.ShowClipMenu.assert_not_called()
                        timeline.ShowTransitionMenu.assert_not_called()
                        self.assertTrue(base._showContextMenu(helper, QPointF(200, 60)))
                        if item_type == "clip":
                            timeline.ShowClipMenu.assert_called_once_with("clip")
                        else:
                            timeline.ShowTransitionMenu.assert_called_once_with("transition")

    def test_playhead_head_opens_playhead_menu_for_shipped_icons(self):
        import re
        base = self.qwidget_base_module.TimelineWidgetBase
        playhead_mixin = importlib.import_module(
            "windows.views.timeline_backend.qwidget.playhead").PlayheadMixin
        for theme in ("cosmic", "humanity"):
            with self.subTest(theme=theme):
                svg_path = os.path.join(info.PATH, "themes", theme, "images", "playhead.svg")
                with open(svg_path, encoding="utf-8") as stream:
                    svg = stream.read()
                icon_w = float(re.search(r'\swidth="([\d.]+)"', svg).group(1))
                icon_h = float(re.search(r'\sheight="([\d.]+)"', svg).group(1))
                timeline = types.SimpleNamespace(ShowPlayheadMenu=MagicMock())
                helper = types.SimpleNamespace(
                    # Shipped theme layout: icon drawn 20px below the ruler top.
                    playhead_painter=types.SimpleNamespace(
                        icon_pix=object(), icon_offset_x=-6, icon_offset_y=20,
                        logical_size=lambda pix: (icon_w, icon_h)),
                    h_scroll_offset=0.0, fps_float=30.0, current_frame=151,
                    track_name_width=140, pixels_per_second=20.0,
                    scroll_bar_thickness=10, ruler_height=39, width=lambda: 1000,
                    geometry=types.SimpleNamespace(ensure=lambda: None),
                    win=types.SimpleNamespace(timeline=timeline),
                )
                for name in ("_playhead_icon_rect", "_playhead_handle_rect", "_playhead_hit"):
                    setattr(helper, name, types.MethodType(getattr(playhead_mixin, name), helper))

                icon_rect = helper._playhead_icon_rect()
                handle_rect = helper._playhead_handle_rect()
                self.assertFalse(handle_rect.isNull())
                self.assertEqual(handle_rect.left(), icon_rect.left())
                self.assertEqual(handle_rect.top(), icon_rect.top())
                self.assertLessEqual(handle_rect.bottom(), helper.ruler_height)
                self.assertTrue(base._showContextMenu(helper, handle_rect.center()))
                timeline.ShowPlayheadMenu.assert_called_once_with(5.0)

                # At the timeline start, the half hidden by track headers is not a target.
                helper.current_frame = 1
                self.assertEqual(helper._playhead_handle_rect().left(), helper.track_name_width)
                # No handle without a ruler or an icon.
                helper.ruler_height = 0
                self.assertTrue(helper._playhead_handle_rect().isNull())
                helper.ruler_height = 39
                helper.playhead_painter.icon_pix = None
                self.assertTrue(helper._playhead_handle_rect().isNull())

    def test_project_resize_uses_pointer_delta_despite_scroll_changes(self):
        mixin = self.qwidget_clip_module.ClipInteractionMixin
        helper = types.SimpleNamespace(
            cursors={}, fps_float=30.0, pixels_per_second=10.0, zoom_factor=10.0,
            _emit_zoom_signals=MagicMock(), scrollbar_position=[0, 1, 1000, 1000],
            _project_resize_timer=MagicMock(),
            _last_event=types.SimpleNamespace(position=lambda: QPointF(900, 0)),
            _current_project_duration=lambda: 100.0,
            _furthest_timeline_edge=lambda: 20.0,
            _is_view_right_aligned=lambda: True,
            _fix_cursor=lambda cursor: None, _release_cursor=lambda: None,
            _snap_time=lambda value: round(value * 30) / 30,
        )
        helper._set_project_duration_override = lambda value: setattr(
            helper, "_project_duration_override", value
        )
        resize = MagicMock()
        helper.win = types.SimpleNamespace(timeline=types.SimpleNamespace(resizeTimeline=resize))
        mixin._startProjectResize(helper)
        self.assertTrue(helper._thumbnail_zoom_with_clip)
        for x, expected in ((890, 99.0), (880, 98.0), (880, 98.0), (900, 100.0), (-100, 20.0)):
            helper._last_event = types.SimpleNamespace(position=lambda x=x: QPointF(x, 0))
            helper.h_scroll_offset = 500.0 + x
            mixin._projectResizeMove(helper)
            self.assertAlmostEqual(helper._project_duration_override, expected)
        mixin._finishProjectResize(helper)
        resize.assert_called_once_with(20.0)
        self.assertIsNone(helper._project_duration_override)
        # ResizeState.onExit and its exited signal both call the finalizer.
        # Releasing outside the viewport must not restore the initial duration.
        mixin._finishProjectResize(helper)
        resize.assert_called_once_with(20.0)

    def test_project_resize_keeps_fitted_view_and_overview_synchronized(self):
        from windows.views.timeline_backend.geometry import Geometry

        base = self.qwidget_base_module.TimelineWidgetBase
        slider = types.SimpleNamespace(setZoomFactor=MagicMock(),
                                       update_scrollbars=MagicMock(), changed=MagicMock())
        widget = types.SimpleNamespace(
            _project_duration_override=None, _project_resize_initial_zoom=10.0,
            _project_resize_keep_right=True, zoom_factor=10.0,
            pixels_per_second=10.0, track_name_width=140, ruler_height=40,
            scroll_bar_thickness=12, _project_handle_width=10.0,
            _resize_handle_width=6.0, track_height=48.0, vertical_factor=48.0,
            track_gap=8.0, track_margin_top=8.0,
            normalize_track_number=lambda value: value,
            get_track_panel_height=lambda value: 30.0,
            width=lambda: 1152, height=lambda: 500,
            scrollbar_position=[0.0, 1.0, 1000.0, 1000.0],
            v_scrollbar_position=[0.0, 1.0, 0.0, 0.0],
            win=types.SimpleNamespace(sliderZoomWidget=slider), update=MagicMock(),
        )
        widget._current_project_duration = lambda: base._current_project_duration(widget)
        widget._clamp_zoom_factor = lambda value: base._clamp_zoom_factor(widget, value)
        geometry = Geometry(widget)
        widget.geometry = geometry
        geometry.track_list = [types.SimpleNamespace(data={"number": 1})]
        def rebuild():
            ctx = geometry._calculate_view_context({1: 0})
            geometry._populate_track_rects({1: 0}, ctx)
        geometry.ensure = rebuild
        painter = self.make_clip_painter()
        painter.w = widget
        widget.clip_has_pending_override = lambda clip: False
        widget._thumbnail_zoom_with_clip = True
        clip = types.SimpleNamespace(id="resize-thumbnail", data={
            "position": 30.0, "start": 5.0, "end": 15.0})
        thumbnail_phase = None
        project = {"tick_pixels": 100.0, "duration": 100.0}
        app = types.SimpleNamespace(project=project)
        with patch.object(self.qwidget_base_module, "get_app", return_value=app), \
                patch.object(self.geometry_base_module, "get_app", return_value=app):
            for duration in [frame / 30.0 for frame in range(3000, 2400, -1)] + [110.0, 80.0]:
                base._set_project_duration_override(widget, duration)
                phase = painter._thumbnail_grid_phase(clip, 48.0)
                if thumbnail_phase is None:
                    thumbnail_phase = phase
                self.assertAlmostEqual(phase, thumbnail_phase)
                self.assertAlmostEqual(geometry.timeline_handle_rect().right(), 1140.0)
                self.assertAlmostEqual(next(geometry.iter_tracks())[0].right(), 1140.0)
                self.assertAlmostEqual(widget.zoom_factor, min(10.0, duration / 10.0))
                self.assertEqual(widget.scroll_bar_rect.isNull(), duration <= 100.0)
                self.assertAlmostEqual(widget.scrollbar_position[1], 1.0)
                slider.setZoomFactor.assert_called_with(widget.zoom_factor, emit=False)
                slider.update_scrollbars.assert_called_with(list(widget.scrollbar_position))
            previous = list(widget.scrollbar_position)
            project["duration"] = 80.0
            base._set_project_duration_override(widget, None)
            self.assertEqual(widget.scrollbar_position, previous)
            self.assertAlmostEqual(widget.zoom_factor, 8.0)

    def test_project_resize_edge_hold_continues_and_stops_without_jumping(self):
        mixin = self.qwidget_clip_module.ClipInteractionMixin
        for screen_right in (999, 799):
            with self.subTest(screen_right=screen_right):
                right = min(988, screen_right)
                helper = types.SimpleNamespace(
                    _project_duration_override=100.0,
                    _project_resize_initial_duration=100.0,
                    _project_resize_min_duration=20.0,
                    _project_resize_start_x=right - 10,
                    _project_resize_pixels_per_second=10.0,
                    _project_resize_extra_seconds=0.0,
                    _project_resize_edge_since=None,
                    _project_resize_tick_time=0.0,
                    _project_resize_timer=MagicMock(),
                    _project_resize_keep_right=False,
                    _snap_time=lambda value: round(value * 30) / 30,
                    width=lambda: 1000, scroll_bar_thickness=12,
                    mapFromGlobal=lambda point: point,
                )
                helper._set_project_duration_override = lambda value: setattr(
                    helper, "_project_duration_override", value
                )
                helper._projectResizeMove = lambda x: mixin._projectResizeMove(helper, x)
                screen = types.SimpleNamespace(geometry=lambda: QRectF(0, 0, screen_right, 600))
                with patch.object(self.qwidget_clip_module, "QApplication") as app, \
                        patch.object(self.qwidget_clip_module, "QCursor") as cursor, \
                        patch.object(self.qwidget_clip_module.time, "monotonic") as clock:
                    app.mouseButtons.return_value = Qt.LeftButton
                    app.screenAt.return_value = screen
                    cursor.pos.return_value = QPointF(right, 200)
                    clock.return_value = 0.1
                    mixin._projectResizeEdgeTick(helper)
                    self.assertEqual(helper._project_duration_override, 100.0)
                    clock.return_value = 0.5
                    mixin._projectResizeEdgeTick(helper)
                    self.assertAlmostEqual(helper._project_duration_override, 103.4)
                    clock.return_value = 0.6
                    mixin._projectResizeEdgeTick(helper)
                    self.assertAlmostEqual(helper._project_duration_override, 105.8)
                    self.assertTrue(helper._project_resize_keep_right)
                    # Both positions remain in the edge zone, but neither is
                    # to the right of the original press position.
                    for x, now in ((right - 10, 0.62), (right - 11, 0.64)):
                        cursor.pos.return_value = QPointF(x, 200)
                        clock.return_value = now
                        mixin._projectResizeEdgeTick(helper)
                        self.assertIsNone(helper._project_resize_edge_since)
                        self.assertAlmostEqual(helper._project_resize_extra_seconds, 4.8)
                    # Re-entering on the right must wait through a fresh dwell.
                    cursor.pos.return_value = QPointF(right, 200)
                    clock.return_value = 0.66
                    mixin._projectResizeEdgeTick(helper)
                    self.assertEqual(helper._project_resize_edge_since, 0.66)
                    self.assertAlmostEqual(helper._project_resize_extra_seconds, 4.8)
                    cursor.pos.return_value = QPointF(right - 50, 200)
                    clock.return_value = 0.7
                    mixin._projectResizeEdgeTick(helper)
                    self.assertIsNone(helper._project_resize_edge_since)
                    self.assertAlmostEqual(helper._project_resize_extra_seconds, 4.8)
                    helper._projectResizeMove(right - 50)
                    self.assertAlmostEqual(helper._project_duration_override, 100.8)
                    app.mouseButtons.return_value = Qt.NoButton
                    clock.return_value = 0.8
                    mixin._projectResizeEdgeTick(helper)
                    helper._project_resize_timer.stop.assert_called_once()

    def test_project_duration_only_grows_when_content_exceeds_chosen_end(self):
        for current, furthest, expected in (
            (60.0, 40.0, None), (40.0, 40.0, None),
            (400.0, 395.0, None), (40.0, 40.1, 50.1),
        ):
            with self.subTest(current=current, furthest=furthest):
                resize = MagicMock()
                helper = types.SimpleNamespace(
                    win=types.SimpleNamespace(timeline=types.SimpleNamespace(resizeTimeline=resize)),
                    _furthest_timeline_edge=lambda: furthest,
                )
                app = types.SimpleNamespace(project={"duration": current})
                with patch.object(self.qwidget_base_module, "get_app", return_value=app):
                    self.qwidget_base_module.TimelineWidgetBase._update_project_duration(helper)
                if expected is None:
                    resize.assert_not_called()
                else:
                    resize.assert_called_once_with(expected)

    def test_dense_top_clip_border_is_not_overpainted_by_cache_lane(self):
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for size in ("minimal", "compact"):
                for scale in (1.0, 1.25, 1.5, 2.0, 2.5):
                    with self.subTest(theme=theme_class.__name__, size=size, scale=scale):
                        helper = self.make_clip_painter()
                        self.addCleanup(helper.w.deleteLater)
                        widget = helper.w
                        widget.theme = theme_class().with_track_size(size)
                        widget.track_margin_top = widget.theme.track.margin_top
                        widget.ruler_height = 30
                        widget.track_name_width = 40
                        widget.scroll_bar_thickness = 6
                        widget.h_scroll_offset = 0
                        widget._playback_cache_ranges = [(0, 100)]
                        widget.resize(300, 160)
                        helper.update_theme()
                        rect = QRectF(60, widget.ruler_height + widget.track_margin_top,
                                      120, widget.theme.track.height)
                        image = QImage(int(300 * scale), int(160 * scale), QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        painter.scale(scale, scale)
                        helper._stroke_visible_border(painter, rect, helper.clip_pen)
                        # Compare the whole clip footprint before and after the cache overlay.
                        bounds = (int(rect.x() * scale), math.ceil(rect.y() * scale),
                                  int(rect.width() * scale), int(rect.height() * scale))
                        before = image.copy(*bounds)
                        self.cache_paint_module.PlaybackCachePainter(widget).paint(painter)
                        painter.end()
                        self.assertEqual(image.copy(*bounds), before)

    def test_playhead_spans_viewport_but_does_not_cover_horizontal_scrollbar(self):
        from windows.views.timeline_backend.paint.playhead import PlayheadPainter
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for track_bottom, viewport_height in ((None, 160), (70, 160), (500, 160),
                                                  (None, 320), (70, 320), (500, 320)):
                for scale in (1, 2):
                    with self.subTest(theme=theme_class.__name__, track_bottom=track_bottom, height=viewport_height, scale=scale):
                        theme = theme_class().with_track_size("minimal")
                        tracks = [(QRectF(40, 35, 200, track_bottom - 35), None, None)] if track_bottom else []
                        widget = types.SimpleNamespace(
                            theme=theme, fps_float=10, current_frame=21, pixels_per_second=10,
                            track_name_width=40, ruler_height=30, track_margin_top=theme.track.margin_top,
                            scroll_bar_thickness=6, width=lambda: 300, height=lambda: viewport_height,
                            geometry=types.SimpleNamespace(ensure=lambda: None, iter_tracks=lambda: tracks),
                        )
                        image = QImage(300 * scale, viewport_height * scale, QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        painter.scale(scale, scale)
                        PlayheadPainter(widget).paint(painter)
                        painter.end()
                        self.assertEqual(image.pixelColor(60 * scale, (viewport_height - 7) * scale), theme.playhead_color)
                        self.assertEqual(image.pixelColor(60 * scale, (viewport_height - 6) * scale).alpha(), 0)
                        self.assertEqual(image.pixelColor(60 * scale, (viewport_height - 1) * scale).alpha(), 0)

    def test_playhead_shaft_has_uniform_device_pixel_width(self):
        from windows.views.timeline_backend.paint.playhead import PlayheadPainter
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for scale in (1, 1.25, 1.5, 2):
                for x in (60, 60.25, 60.5, 61):
                    with self.subTest(theme=theme_class.__name__, scale=scale, x=x):
                        widget = types.SimpleNamespace(theme=theme_class())
                        image = QImage(int(120 * scale), int(320 * scale), QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        painter.scale(scale, scale)
                        PlayheadPainter(widget).paint_at(painter, x, 40, 120, 310, 39)
                        painter.end()
                        rows = [tuple(px for px in range(image.width())
                                      if image.pixelColor(px, int(y * scale)).alpha())
                                for y in (45, 100, 207, 209, 290)]
                        self.assertTrue(rows[0])
                        self.assertTrue(all(row == rows[0] for row in rows))
                        self.assertEqual(len(rows[0]), round(2 * scale))

    def test_clip_output_badges_only_show_disabled_outputs_and_fit_headers(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.effect import EffectInteractionMixin
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            helper = self.make_item_header_painter("clip")
            self.addCleanup(helper.w.deleteLater)
            helper.w.theme = theme_class()
            helper.w.track_painter = TrackPainter.__new__(TrackPainter)
            helper.w.track_painter.w = helper.w
            helper.w.track_painter.toolbar_pixmaps = {
                "mute-toggle": helper.w.track_painter.output_button_pixmaps("audio"),
                "visibility-toggle": helper.w.track_painter.output_button_pixmaps("video")}
            helper.w.track_painter.clip_output_pixmaps = {
                key: helper.w.track_painter.output_button_pixmaps(kind, QColor("white"))["active"]
                for key, kind in (("mute-toggle", "audio"), ("visibility-toggle", "video"))}
            helper.update_theme()
            for disabled in (False, True):
                for width in (20, 60, 240):
                    with self.subTest(theme=theme_class.__name__, disabled=disabled, width=width):
                        helper.w._effect_icon_rects = []
                        helper.w._clip_text_rects = []
                        clip = types.SimpleNamespace(id="C1", data={"title": "Test clip", "effects": [{"id": "FX1"}],
                            "has_audio": json.loads(openshot.Keyframe(0 if disabled else -1).Json()),
                            "has_video": json.loads(openshot.Keyframe(0 if disabled else -1).Json())})
                        rect = QRectF(0, 0, width, 60)
                        image = QImage(width, 60, QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        helper._draw_item_header(painter, clip, rect, rect)
                        painter.end()
                        badges = [entry for entry in helper.w._effect_icon_rects if entry.get("output_toggle")]
                        self.assertEqual(len(badges), (2 if width == 240 else 1 if width == 60 else 0) if disabled else 0)
                        for badge in badges:
                            self.assertTrue(rect.contains(badge["rect"]))
                            host = types.SimpleNamespace(win=types.SimpleNamespace(timeline=MagicMock()))
                            EffectInteractionMixin._handle_effect_icon_click(host, badge)
                            host.win.timeline._set_clip_output_disabled.assert_called_once_with(
                                ["C1"], badge["output_toggle"], False)
                        for first, second in zip(helper.w._effect_icon_rects, helper.w._effect_icon_rects[1:]):
                            self.assertFalse(first["rect"].intersects(second["rect"]))

    def test_minimal_clip_and_transition_headers_stay_inside_short_rows(self):
        from qt_api import QFont
        original_font = self.app.font()
        self.addCleanup(self.app.setFont, original_font)
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for font_size in (12, 24):
                self.app.setFont(QFont("Sans", font_size))
                for kind in ("clip", "transition"):
                    with self.subTest(theme=theme_class.__name__, font_size=font_size, kind=kind):
                        helper = self.make_item_header_painter(kind)
                        self.addCleanup(helper.w.deleteLater)
                        helper.w.theme = theme_class().with_track_size("minimal")
                        helper.update_theme()
                        helper.w._clip_text_rects = []
                        helper.w._transition_text_rects = []
                        helper.w._effect_icon_rects = []
                        helper.w._transition_label = lambda item: "A long transition title"
                        item = types.SimpleNamespace(id="item", data={"title": "A long clip title", "effects": []})
                        rect = QRectF(0, 0, 180, helper.w.theme.track.height)
                        image = QImage(180, int(rect.height()), QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        try:
                            helper._draw_item_header(painter, item, rect, rect)
                        finally:
                            painter.end()
                        entries = getattr(helper.w, "_" + kind + "_text_rects")
                        self.assertEqual(len(entries), 1)
                        self.assertTrue(rect.contains(entries[0]["rect"]))

    def test_track_size_preference_defaults_and_applies_without_restart(self):
        from windows.preferences import Preferences
        from qt_api import QComboBox
        with open(os.path.join(info.PATH, "settings", "_default.settings")) as settings_file:
            params = json.load(settings_file)
        param = next(p for p in params if p.get("setting") == "timeline-track-size")
        self.assertEqual(param["value"], "default")
        self.assertFalse(param["restart"])
        combo = QComboBox()
        self.addCleanup(combo.deleteLater)
        for option in param["values"]:
            combo.addItem(option["name"], option["value"])
        settings = DummySettings()
        dialog = types.SimpleNamespace(s=settings, check_for_restart=MagicMock())
        dialog._apply_timeline_track_size = types.MethodType(Preferences._apply_timeline_track_size, dialog)
        timeline = types.SimpleNamespace(set_track_size=MagicMock())
        app = types.SimpleNamespace(window=types.SimpleNamespace(timeline=timeline))
        with patch("windows.preferences.get_app", return_value=app):
            for index, expected in enumerate(("minimal", "compact", "default", "relaxed")):
                Preferences.dropdown_index_changed(dialog, combo, param, index)
                self.assertEqual(settings.get("timeline-track-size"), expected)
                timeline.set_track_size.assert_called_with(expected)

    def test_restore_timeline_defaults_applies_track_size(self):
        from windows.preferences import Preferences
        from qt_api import QMessageBox

        settings = DummySettings()
        settings.set("timeline-track-size", "minimal")
        settings.restore = MagicMock(side_effect=lambda **kwargs: settings.set("timeline-track-size", "default"))
        settings.get_all_settings = MagicMock(return_value=[])
        tabs = MagicMock()
        tabs.currentIndex.return_value = 2
        tabs.widget.return_value.objectName.return_value = "Timeline"
        dialog = types.SimpleNamespace(
            s=settings, tabCategories=tabs, Populate=MagicMock(),
            _apply_timeline_thumbnail_style=MagicMock(), check_shortcut_validity=MagicMock(),
        )
        dialog._apply_timeline_track_size = types.MethodType(Preferences._apply_timeline_track_size, dialog)
        timeline = types.SimpleNamespace(set_track_size=MagicMock())
        app = types.SimpleNamespace(
            _tr=lambda text: text,
            window=types.SimpleNamespace(timeline=timeline, initShortcuts=MagicMock()),
        )
        with patch("windows.preferences.get_app", return_value=app), \
                patch("windows.preferences.QMessageBox.question", return_value=QMessageBox.No) as question:
            Preferences.confirm_restore_defaults(dialog)
            settings.restore.assert_not_called()
            timeline.set_track_size.assert_not_called()

            question.return_value = QMessageBox.Yes
            Preferences.confirm_restore_defaults(dialog)

        settings.restore.assert_called_once_with(category_filter="Timeline")
        timeline.set_track_size.assert_called_once_with("default")
        tabs.setCurrentIndex.assert_called_once_with(2)

    def test_track_sizes_preserve_defaults_and_do_not_mutate_theme(self):
        for theme_class, heights in (
            (self.humanity_theme_module.HumanityDarkTimelineTheme, (28, 40, 72)),
            (self.humanity_theme_module.RetroTimelineTheme, (28, 40, 72)),
            (self.cosmic_theme_module.CosmicDuskTimelineTheme, (24, 36, 64)),
        ):
            theme = theme_class()
            original = {name: vars(getattr(theme, name)).copy() for name in ("track", "clip", "transition")}
            for size, height, gap in zip(("minimal", "compact", "relaxed"), heights, (2, 4, 8)):
                with self.subTest(theme=theme_class.__name__, size=size):
                    sized = theme.with_track_size(size)
                    self.assertEqual((sized.track.height, sized.track.gap, sized.track.margin_top),
                                     (height, gap, max(gap, theme.playback_cache_height)))
                    self.assertEqual(sized.clip.height, height)
                    self.assertEqual(sized.transition.height, height)
                    self.assertIsNot(sized.track, theme.track)
            for size in ("default", "unknown", None):
                default = theme.with_track_size(size)
                for name, values in original.items():
                    self.assertEqual(vars(getattr(default, name)), values)
                    self.assertEqual(vars(getattr(theme, name)), values)
                self.assertFalse(default.compact_track_headers)

    def test_track_size_live_switch_and_theme_change_restore_original_geometry(self):
        base = self.qwidget_base_module.TimelineWidgetBase
        helper = types.SimpleNamespace(
            track_size="default", track_height=0, track_name_width=0, ruler_height=0,
            track_gap=0, track_margin_top=0, changed=MagicMock(), _theme_changed=MagicMock(),
            _reset_thumbnail_requests=MagicMock(), updateGeometry=MagicMock(),
            _normalize_track_size=base._normalize_track_size,
        )
        helper.apply_theme = types.MethodType(base.apply_theme, helper)
        cosmic = self.cosmic_theme_module.CosmicDuskTimelineTheme()
        humanity = self.humanity_theme_module.HumanityDarkTimelineTheme()
        helper.apply_theme(cosmic)
        base.set_track_size(helper, "minimal")
        self.assertEqual((helper.track_height, helper.track_gap), (24, 2))
        helper.apply_theme(humanity)
        self.assertEqual((helper.track_height, helper.track_gap), (28, 2))
        base.set_track_size(helper, "relaxed")
        self.assertEqual((helper.track_height, helper.track_gap), (72, 8))
        base.set_track_size(helper, "default")
        self.assertEqual((helper.track_height, helper.track_gap, helper.track_margin_top),
                         (humanity.track.height, humanity.track.gap, humanity.track.gap))
        self.assertEqual(helper.theme.clip.height, humanity.clip.height)
        self.assertEqual(helper.theme.transition.height, humanity.transition.height)
        self.assertEqual(base._normalize_track_size(None), "default")
        self.assertEqual(base._normalize_track_size("bad-setting"), "default")
        self.assertEqual(helper._reset_thumbnail_requests.call_count, 3)
        self.assertEqual(helper.updateGeometry.call_count, 3)

    def test_keyframe_panel_density_follows_live_track_size(self):
        from windows.views.timeline_backend.qwidget.keyframe_panel import KeyframePanelMixin
        base = self.qwidget_base_module.TimelineWidgetBase
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            helper = types.SimpleNamespace(
                track_height=0, track_name_width=0, ruler_height=0,
                track_gap=0, track_margin_top=0, changed=MagicMock(), _theme_changed=MagicMock())
            theme = theme_class()
            for size, row, gap, padding, total in (
                ("minimal", 18, 2, 2, 82), ("compact", 22, 4, 4, 108),
                ("relaxed", 28, 8, 8, 152), ("default", 24, 4, 6, 120),
            ):
                with self.subTest(theme=theme_class.__name__, size=size):
                    helper.track_size = size
                    base.apply_theme(helper, theme)
                    self.assertEqual((helper.keyframe_panel_row_height, helper.keyframe_panel_row_spacing,
                                      helper.keyframe_panel_padding), (row, gap, padding))
                    self.assertEqual(KeyframePanelMixin._panel_height_for_properties(helper, 4), total)
                    self.assertEqual(KeyframePanelMixin._panel_height_for_properties(helper, 0), 0)
            self.assertEqual(theme.keyframe_panel_row_height, 24)


    def test_track_fx_badge_distinguishes_direct_effects_from_the_open_panel(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin

        class Widget(TrackInteractionMixin, QWidget):
            normalize_track_number = staticmethod(int)
            _track_display_label = staticmethod(lambda track: track.data.get("label", "Dialogue"))

        widget = Widget()
        self.addCleanup(widget.deleteLater)
        widget.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme().with_track_size("compact")
        widget.track_painter = TrackPainter(widget)
        widget.geometry = types.SimpleNamespace(clip_effect_counts_by_track={})
        widget._track_header_hover_id = "track"
        track = types.SimpleNamespace(id="track", data={"number": 1})
        name = QRectF(0, 0, 300, widget.theme.track.height)

        def fx_button():
            return next(button for button in widget._track_toolbar_buttons(track, name)
                        if button["key"] == "effects-tray")

        button = fx_button()
        self.assertIs(widget._toolbar_button_pixmap(track, button), button["pixmaps"]["disabled"])
        widget.geometry.clip_effect_counts_by_track[1] = 3
        self.assertIs(widget._toolbar_button_pixmap(track, button), button["pixmaps"]["disabled"])
        self.assertEqual(fx_button()["rect"], button["rect"])

        widget._effects_tray = types.SimpleNamespace(track_id=track.id)
        self.assertIs(widget._toolbar_button_pixmap(track, button), button["pixmaps"]["active"])
        widget._effects_tray = None
        track.data["effects"] = [{"id": "A"}]
        self.assertIs(widget._toolbar_button_pixmap(track, button), button["pixmaps"]["populated"])
        self.assertIs(widget._toolbar_button_pixmap(track, button, hovered=True), button["pixmaps"]["enabled"])
        idle = button["pixmaps"]["disabled"].toImage()
        populated = button["pixmaps"]["populated"].toImage()
        interior = idle.rect().adjusted(6, 6, -6, -6)
        self.assertEqual(populated.copy(interior), idle.copy(interior))
        self.assertGreater(populated.pixelColor(idle.width() // 2, 2).alpha(),
                           idle.pixelColor(idle.width() // 2, 2).alpha())
        track.data["effects"].append({"id": "B"})
        counted = fx_button()
        self.assertGreater(counted["rect"].width(), button["rect"].width())
        self.assertTrue(name.contains(counted["rect"]))
        self.assertIs(widget._toolbar_button_pixmap(track, counted), counted["pixmaps"]["populated"])
        widget._effects_tray = types.SimpleNamespace(track_id=track.id)
        self.assertIs(widget._toolbar_button_pixmap(track, counted), counted["pixmaps"]["active"])
        self.assertIs(widget._toolbar_button_pixmap(track, counted, hovered=True), counted["pixmaps"]["active-hovered"])
        active = counted["pixmaps"]["active"].toImage()
        active_hovered = counted["pixmaps"]["active-hovered"].toImage()
        self.assertEqual(active.pixelColor(4, active.height() // 2).alpha(), 0)
        self.assertGreater(active_hovered.pixelColor(4, active.height() // 2).alpha(), 0)

    def test_track_controls_stay_in_one_row_and_do_not_reveal_on_hover(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin

        class Widget(TrackInteractionMixin, QWidget):
            normalize_track_number = staticmethod(int)
            _track_display_label = staticmethod(lambda track: track.data.get("label", "Dialogue"))

        widget = Widget()
        self.addCleanup(widget.deleteLater)
        widget.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme().with_track_size("compact")
        widget.track_painter = TrackPainter(widget)
        widget.geometry = types.SimpleNamespace(clip_effect_counts_by_track={})
        widget._track_panel_enabled = {}
        track = types.SimpleNamespace(id="track", data={"number": 1})
        name = QRectF(0, 0, widget.theme.track.name_width, widget.theme.track.height)
        keys = lambda: [button["key"] for button in widget._track_toolbar_buttons(track, name)]
        self.assertEqual(keys(), ["mute-toggle", "visibility-toggle", "more-controls"])
        widget._track_header_hover_id = track.id
        self.assertEqual(keys(), ["mute-toggle", "visibility-toggle", "more-controls"])
        widget._track_header_hover_id = None
        track.data.update(lock=True, muted=True, hidden=True)
        widget._track_panel_enabled[1] = True
        track.data["effects"] = [{"id": "fx"}]
        self.assertEqual(len(keys()), 3)
        for button in widget._track_toolbar_buttons(track, name)[:2]:
            self.assertIs(widget._toolbar_button_pixmap(track, button), button["pixmaps"]["active"])
        widget.win = types.SimpleNamespace(timeline=types.SimpleNamespace(set_track_render_setting=MagicMock()))
        widget._activate_track_toolbar_button({"key": "mute-toggle", "track_id": track.id, "track": track})
        widget.win.timeline.set_track_render_setting.assert_called_once_with(track.id, "muted", False)
        widget.win.timeline.set_track_render_setting.reset_mock()
        widget._activate_track_toolbar_button({"key": "visibility-toggle", "track_id": track.id, "track": track})
        widget.win.timeline.set_track_render_setting.assert_called_once_with(track.id, "hidden", False)

    def test_track_width_moves_controls_to_overflow_before_eliding_name(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin

        class Widget(TrackInteractionMixin, QWidget):
            normalize_track_number = staticmethod(int)
            _track_display_label = staticmethod(lambda track: track.data["label"])

        widget = Widget()
        self.addCleanup(widget.deleteLater)
        widget.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme().with_track_size("compact")
        widget.track_painter = TrackPainter(widget)
        track = types.SimpleNamespace(id="track", data={"number": 1, "label": "Dialogue"})
        order = ["mute-toggle", "visibility-toggle", "effects-tray", "keyframe-panel", "lock-toggle"]
        from qt_api import QFont
        original_font = widget.font()
        for font_size in (8, 10, 12):
            font = QFont(original_font)
            font.setPointSize(font_size)
            widget.setFont(font)
            full = widget._track_toolbar_buttons(track, QRectF(0, 0, 1000, widget.theme.track.height))
            title_width = widget.track_painter.track_title_width(track) + 4.0
            # Exercise each reveal boundary using actual font and icon sizes,
            # rather than assuming a particular runner's font metrics.
            widths = [(40, 0)]
            for count in range(6):
                controls_width = sum(button["rect"].width() for button in full[:count])
                overflow_width = 12.0 if count < 5 else 0.0
                widths.append((title_width + controls_width + overflow_width + 6.5, count))
            for width, count in widths:
                with self.subTest(font_size=font_size, width=width):
                    rect = QRectF(0, 0, width, widget.theme.track.height)
                    buttons = widget._track_toolbar_buttons(track, rect)
                    visible = [button["key"] for button in buttons if button["key"] != "more-controls"]
                    self.assertEqual(visible, order[:count])
                    if count < 5:
                        self.assertEqual([b["key"] for b in buttons[-1]["overflow"]], order[count:])
                        self.assertAlmostEqual(buttons[-1]["rect"].right(), rect.right() - 6.0)
                        if visible:
                            self.assertLess(buttons[-1]["rect"].left() - buttons[-2]["rect"].right(), 20.0)
                    else:
                        self.assertNotIn("more-controls", [b["key"] for b in buttons])
                    if visible:
                        self.assertEqual(widget.track_painter.track_title_geometry(rect, track)[3], "Dialogue")
                    self.assertTrue(all(rect.contains(button["rect"]) for button in buttons))
        widget.setFont(original_font)
        widget.geometry = types.SimpleNamespace(track_list=[track])
        maximum = widget._track_header_max_width()
        full = widget._track_toolbar_buttons(track, QRectF(0, 0, maximum, widget.theme.track.height))
        self.assertEqual([b["key"] for b in full], order)
        self.assertAlmostEqual(full[-1]["rect"].right(), maximum - 6.0)
        rect = QRectF(0, 0, 180, widget.theme.track.height)
        title, _pixmap, _arrow, label = widget.track_painter.track_title_geometry(rect, track)
        buttons = widget._track_toolbar_buttons(track, rect)
        self.assertLessEqual(buttons[0]["rect"].left() - title.right(), 8.0)
        for width in (40, 50, 60):
            with self.subTest(tiny_width=width):
                rect.setWidth(width)
                title, pixmap, arrow, label = widget.track_painter.track_title_geometry(rect, track)
                self.assertEqual(label, "")
                self.assertIsNotNone(pixmap)
                self.assertFalse(arrow.isNull())
                self.assertTrue(rect.contains(title))
                self.assertAlmostEqual(arrow.center().y(), rect.top() + min(rect.height() / 2, 15.0), delta=0.5)
                self.assertFalse(title.intersects(widget._track_toolbar_buttons(track, rect)[0]["rect"]))
        track.data["label"] = "A longer translated track name"
        needed = widget.track_painter.track_title_width(track)
        rect = QRectF(0, 0, needed + 27, widget.theme.track.height)
        self.assertEqual([b["key"] for b in widget._track_toolbar_buttons(track, rect)], ["more-controls"])
        self.assertEqual(widget.track_painter.track_title_geometry(rect, track)[3], track.data["label"])
        rect.setWidth(120)
        self.assertEqual([b["key"] for b in widget._track_toolbar_buttons(track, rect)], ["more-controls"])
        self.assertNotEqual(widget.track_painter.track_title_geometry(rect, track)[3], track.data["label"])

    def test_track_chevron_opens_horizontal_controls_without_moving_header(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin
        from qt_api import QToolButton

        class Widget(TrackInteractionMixin, QWidget):
            normalize_track_number = staticmethod(int)
            _track_display_label = staticmethod(lambda track: track.data.get("label", "Dialogue"))
            _track_button_tooltip = self.qwidget_base_module.TimelineWidgetBase._track_button_tooltip

        widget = Widget()
        self.addCleanup(widget.deleteLater)
        widget.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme().with_track_size("compact")
        widget._track_panel_enabled = {}
        widget._toggle_track_panel = MagicMock()
        widget.track_painter = TrackPainter(widget)
        widget.win = types.SimpleNamespace(selected_tracks=[], actionLockTrack_trigger=MagicMock(),
                                          actionUnlockTrack_trigger=MagicMock())
        track = types.SimpleNamespace(id="track", data={"number": 1})
        rect = QRectF(0, 0, widget.theme.track.name_width, widget.theme.track.height)
        before = widget._track_toolbar_buttons(track, rect)
        chevron = dict(before[-1], track=track)
        widget._activate_track_toolbar_button(chevron)
        popup = widget._track_controls_popup
        self.addCleanup(popup.close)
        self.assertTrue(popup.isVisible())
        controls = popup.findChildren(QToolButton)
        self.assertEqual(len(controls), 3)
        self.assertEqual(controls[0].geometry().center().y(), controls[1].geometry().center().y())
        self.assertEqual([b["rect"] for b in before],
                         [b["rect"] for b in widget._track_toolbar_buttons(track, rect)])
        controls[1].click()
        widget._toggle_track_panel.assert_called_once_with(1)
        self.assertTrue(popup.isVisible())
        widget.geometry = types.SimpleNamespace(mark_dirty=MagicMock())
        controls[2].click()
        widget.win.actionLockTrack_trigger.assert_called_once_with()
        self.assertTrue(track.data["lock"])
        self.assertTrue(popup.isVisible())
        widget._activate_track_toolbar_button(chevron)
        self.assertFalse(popup.isVisible())
        widget._activate_track_toolbar_button(chevron)
        popup = widget._track_controls_popup
        self.addCleanup(popup.close)
        from qt_api import QKeyEvent, QEvent
        popup.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        self.assertFalse(popup.isVisible())

    def test_compact_track_headers_keep_titles_and_controls_in_separate_hit_targets(self):
        from windows.views.timeline_backend.paint.track import TrackPainter
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin
        from qt_api import QFont

        class Widget(TrackInteractionMixin, QWidget):
            normalize_track_number = staticmethod(float)
            _track_display_label = staticmethod(lambda track: track.data["label"])

        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for size in ("minimal", "compact", "default", "relaxed"):
                for font_size in (12, 24):
                    with self.subTest(theme=theme_class.__name__, size=size, font_size=font_size):
                        widget = Widget()
                        self.addCleanup(widget.deleteLater)
                        widget.theme = theme_class().with_track_size(size)
                        widget.track_name_width = widget.theme.track.name_width
                        widget.ruler_height = widget.scroll_bar_thickness = 0
                        widget.vertical_factor = widget.theme.track.height
                        widget._track_panel_enabled = {1: True}
                        widget.resize(widget.track_name_width, 200)
                        widget._track_header_hover_id = "track"
                        widget.track_painter = TrackPainter(widget)
                        track = types.SimpleNamespace(id="track", data={
                            "number": 1, "label": "Dialogue — a very long translated track name", "lock": True})
                        # Expanded keyframe panels must not move the header controls down.
                        name_rect = QRectF(0, 0, widget.track_name_width, widget.vertical_factor + 100)
                        widget.geometry = types.SimpleNamespace(
                            ensure=lambda: None, iter_tracks=lambda: [(QRectF(), track, name_rect)])
                        image = QImage(widget.width(), widget.height(), QImage.Format_ARGB32)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        painter.setFont(QFont("Sans", font_size))
                        widget.track_painter.paint_names(painter)
                        painter.end()
                        title = widget._track_title_rects[0]
                        buttons = widget._track_toolbar_buttons(track, name_rect)
                        self.assertEqual([b["key"] for b in buttons], ["more-controls"])
                        self.assertEqual(len(buttons[0]["overflow"]), 5)
                        self.assertEqual(len({b["rect"].center().y() for b in buttons}), 1)
                        self.assertAlmostEqual(buttons[0]["rect"].center().y(), min(widget.vertical_factor / 2, 15.0))
                        self.assertAlmostEqual(title["rect"].center().y(), buttons[0]["rect"].center().y())
                        row = QRectF(0, 0, widget.track_name_width, widget.vertical_factor)
                        self.assertTrue(row.contains(title["rect"]))
                        self.assertEqual(title["title"], track.data["label"])
                        for button in buttons:
                            self.assertTrue(row.contains(button["rect"]))
                            self.assertGreaterEqual(button["rect"].height(), min(20, widget.vertical_factor / 2))
                            self.assertFalse(title["rect"].intersects(button["rect"]))
                            hit = widget._track_toolbar_button_at(button["rect"].center())
                            self.assertEqual(hit["key"], button["key"])
                        for first, second in zip(buttons, buttons[1:]):
                            self.assertFalse(first["rect"].intersects(second["rect"]))
                        self.assertTrue(widget._track_menu_rect(name_rect, track).contains(title["rect"].center()))
                        # Adjacent icons have four logical pixels between them,
                        # while their hit targets retain the full row height.
                        self.assertGreaterEqual(buttons[0]["margin_x"], 1.0)

                        from qt_api import QBrush
                        from windows.views.timeline_backend.paint.keyframepanel import KeyframePanelPainter
                        from windows.views.timeline_backend.qwidget.keyframe_panel import KeyframePanelMixin
                        panel_rect = QRectF(widget.track_name_width, widget.vertical_factor, 200, 100)
                        widget.geometry.panel_rect = lambda number: panel_rect
                        widget.is_keyframe_panel_visible = lambda number: True
                        widget.get_track_panel_properties = lambda number: [{"display_name": "Location X", "placeholder": True}]
                        widget.get_track_panel_context = lambda number: {}
                        widget.keyframe_panel_padding = widget.theme.keyframe_panel_padding
                        widget.keyframe_panel_row_height = widget.theme.keyframe_panel_row_height
                        widget.keyframe_panel_row_spacing = widget.theme.keyframe_panel_row_spacing
                        widget._panel_lane_padding = types.MethodType(KeyframePanelMixin._panel_lane_padding, widget)
                        widget._panel_layout_constants = types.MethodType(KeyframePanelMixin._panel_layout_constants, widget)
                        widget._panel_property_context = lambda prop, context: context
                        panel = KeyframePanelPainter.__new__(KeyframePanelPainter)
                        panel.w = widget
                        panel.panel_brush = QBrush(widget.theme.track.name_background)
                        panel._paint_property_row = MagicMock()
                        painter = QPainter(image)
                        panel.paint(painter, mode="overlay")
                        painter.end()
                        painted_indent = panel._paint_property_row.call_args.args[6]
                        lane = next(KeyframePanelMixin._iter_panel_lanes(widget))
                        self.assertEqual(lane["indent"], painted_indent)
                        painted_label_rect = panel._paint_property_row.call_args.args[1]
                        self.assertEqual(lane["label_rect"], painted_label_rect)
                        self.assertEqual(lane["label_rect"].height(), widget.theme.keyframe_panel_row_height)
                        self.assertEqual(painted_indent, widget.theme.track.name_border_width + 12)
                        self.assertGreater(lane["label_rect"].width() - painted_indent, 100)


    def test_locked_item_context_menus(self):
        timeline_module = self.timeline_module

        class MenuHost(QWidget):
            def __getattr__(self, name):
                method = getattr(timeline_module.TimelineView, name)
                return method.__get__(self, type(self))

        host = MenuHost()
        from windows.views.timeline_backend.paint.track import TrackPainter
        host.track_painter = TrackPainter.__new__(TrackPainter)
        host.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme()
        host.track_painter.w = types.SimpleNamespace(theme=host.theme)
        host.window = QWidget()
        host.window.preview_thread = types.SimpleNamespace(current_frame=1)
        host.window.getShortcutByName = lambda name: []
        host.window.copyAll = MagicMock()
        host.window.cutAll = MagicMock()
        host.window.actionProperties = QAction("Properties", host.window)
        host._can_create_effect = lambda name: False
        clip = timeline_module.Clip()
        clip.id = "clip"
        clip.data = {
            "layer": 1, "start": 0, "end": 10, "position": 0,
            "reader": {"has_video": True, "has_audio": True},
        }
        transition = timeline_module.Transition()
        transition.id = "transition"
        transition.data = dict(clip.data)
        effect = types.SimpleNamespace(id="effect", data={"name": "Blur"}, parent={"layer": 1}, on_track=False)
        project = types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1})

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.app, "project", project, create=True))
            stack.enter_context(patch.object(timeline_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(timeline_module.Transition, "get", return_value=transition))
            stack.enter_context(patch.object(timeline_module.Effect, "get", return_value=effect))
            stack.enter_context(patch.object(
                timeline_module.StyledContextMenu, "show_at", lambda menu, pos: menu))
            for kind, item in (("Clip", clip), ("Transition", transition), ("Effect", effect)):
                shared_remove = QAction("Remove " + kind, host.window)
                remove_callback = MagicMock()
                setattr(host.window, "actionRemove" + kind, shared_remove)
                setattr(host.window, "actionRemove" + kind + "_trigger", remove_callback)
                for multiple in (False, True):
                    host.window.selected_clips = ["clip"] if kind == "Clip" else []
                    host.window.selected_transitions = ["transition"] if kind == "Transition" else []
                    if multiple:
                        host.window.selected_clips += ["other", "another"]
                    # Reopen unlocked after locked to catch leaked shared action state.
                    for locked in (True, False):
                        with self.subTest(kind=kind, multiple=multiple, locked=locked), \
                                patch.object(timeline_module.Track, "get", return_value=types.SimpleNamespace(
                                    id="track", data={"lock": locked})) as track_get, \
                                patch.object(timeline_module.ClipboardManager, "from_mime", return_value=item):
                            menu = getattr(host, "Show" + kind + "Menu")(kind.lower())
                            track_get.assert_called_with(number=1)
                            from qt_api import QToolButton
                            actions = [a for a in menu.actions() if not a.isSeparator() and a.text()]
                            actions += [button._context_action for button in menu.findChildren(QToolButton)
                                        if hasattr(button, "_context_action")]
                            labels = {a.text() for a in actions}
                            self.assertTrue({"Copy", "Properties", "Remove " + kind} <= labels, labels)
                            if kind == "Clip":
                                from qt_api import QToolButton
                                for name in ("has_video", "has_audio"):
                                    toggle = menu.findChild(QToolButton, name)
                                    self.assertIsNotNone(toggle)
                                    self.assertTrue(toggle.isCheckable())
                                    self.assertFalse(toggle.isChecked())
                                    self.assertFalse(toggle.icon().isNull())
                                    self.assertEqual(toggle.isEnabled(), not locked)
                            if kind == "Clip" and hasattr(openshot, "Distort"):
                                appearance = next(a.menu() for a in actions if a.text() == "Appearance")
                                motion = next(a.menu() for a in appearance.actions() if a.text() == "Motion")
                                zones = {a.text(): a.menu() for a in motion.actions() if a.menu()}
                                for zone in ("In", "Out"):
                                    names = {a.text() for a in zones[zone].actions()}
                                    self.assertTrue({name + " " + zone for name in
                                                     ("Lens Resolve", "Ribbon", "Wave")} <= names)
                                self.assertIn("Wave Pass", {a.text() for a in zones["Emphasis"].actions()})
                            if kind != "Effect":
                                self.assertTrue({"Cut", "Paste", "Slice"} <= labels)
                            for action in actions:
                                expected = not locked or action.text() in ("Copy", "Properties", "Keyframes")
                                self.assertEqual(action.isEnabled(), expected, action.text())
                            self.assertTrue(shared_remove.isEnabled())
                            remove_action = next(a for a in actions if a.text() == "Remove " + kind)
                            self.assertIsNot(remove_action, shared_remove)
                            if not locked:
                                remove_callback.reset_mock()
                                remove_action.trigger()
                                remove_callback.assert_called_once_with()
                            menu.deleteLater()
        host.deleteLater()

    def make_helper(self):
        timeline_module = self.timeline_module

        class Helper:
            def __init__(self):
                self.updated = []

            def update_clip_data(self, clip_data, **kwargs):
                self.updated.append((copy.deepcopy(clip_data), dict(kwargs)))

            def _transition_mask_reader(self, transition_data, fallback_data=None):
                return timeline_module.TimelineView._transition_mask_reader(
                    self,
                    transition_data,
                    fallback_data,
                )

            def _payload_contains_waveform(self, value):
                return timeline_module.TimelineView._payload_contains_waveform(self, value)

            def _collect_clip_ids_from_value(self, value, clip_ids):
                return timeline_module.TimelineView._collect_clip_ids_from_value(self, value, clip_ids)

        return Helper()

    def make_layout_clip(self, clip_id, position=0.0):
        def kf(value):
            return {"Points": [{"co": {"X": 1, "Y": value}, "interpolation": openshot.BEZIER}]}

        return types.SimpleNamespace(
            id=clip_id,
            data={
                "id": clip_id,
                "position": position,
                "scale": openshot.SCALE_FIT,
                "gravity": openshot.GRAVITY_CENTER,
                "scale_x": kf(1.0),
                "scale_y": kf(1.0),
                "location_x": kf(0.0),
                "location_y": kf(0.0),
            },
        )

    def test_timecode_editor_parses_blank_and_zero_as_timeline_start(self):
        edit = self.qwidget_timecode_module.TimecodeLineEdit()
        edit.set_context(30, 1, 31)

        self.assertEqual(edit.parse_text(""), 1)
        self.assertEqual(edit.parse_text("0"), 1)
        self.assertEqual(edit.parse_text("00:00:00,00"), 1)
        self.assertIsNone(edit.parse_text("bad"))

    def test_show_all_clips_maintain_ratio_uses_uniform_scale(self):
        helper = self.make_helper()
        clips = [self.make_layout_clip("C1"), self.make_layout_clip("C2")]

        with patch.object(self.timeline_module, "Clip", types.SimpleNamespace(filter=lambda: clips)):
            self.timeline_module.TimelineView.show_all_clips(helper, clips[0], stretch=False)

        for clip in clips:
            self.assertEqual(clip.data["scale"], openshot.SCALE_FIT)
            self.assertEqual(clip.data["gravity"], openshot.GRAVITY_TOP_LEFT)
            self.assertAlmostEqual(clip.data["scale_x"]["Points"][0]["co"]["Y"], 0.5)
            self.assertAlmostEqual(clip.data["scale_y"]["Points"][0]["co"]["Y"], 0.5)
        self.assertAlmostEqual(clips[0].data["location_x"]["Points"][0]["co"]["Y"], 0.0)
        self.assertAlmostEqual(clips[1].data["location_x"]["Points"][0]["co"]["Y"], 0.5)
        self.assertEqual(len(helper.updated), 2)

    def test_show_all_clips_distort_uses_cell_width_and_height(self):
        helper = self.make_helper()
        clips = [self.make_layout_clip("C1"), self.make_layout_clip("C2")]

        with patch.object(self.timeline_module, "Clip", types.SimpleNamespace(filter=lambda: clips)):
            self.timeline_module.TimelineView.show_all_clips(helper, clips[0], stretch=True)

        for clip in clips:
            self.assertEqual(clip.data["scale"], openshot.SCALE_STRETCH)
            self.assertAlmostEqual(clip.data["scale_x"]["Points"][0]["co"]["Y"], 0.5)
            self.assertAlmostEqual(clip.data["scale_y"]["Points"][0]["co"]["Y"], 1.0)

    def test_show_all_clips_uses_selected_clip_ids_when_available(self):
        helper = self.make_helper()
        clips = [
            self.make_layout_clip("C1"),
            self.make_layout_clip("C2"),
            self.make_layout_clip("C3"),
        ]

        with patch.object(self.timeline_module, "Clip", types.SimpleNamespace(filter=lambda: clips)):
            self.timeline_module.TimelineView.show_all_clips(
                helper,
                clips[0],
                stretch=False,
                clip_ids=["C1", "C2"],
            )

        self.assertAlmostEqual(clips[0].data["location_x"]["Points"][0]["co"]["Y"], 0.0)
        self.assertAlmostEqual(clips[1].data["location_x"]["Points"][0]["co"]["Y"], 0.5)
        self.assertAlmostEqual(clips[2].data["location_x"]["Points"][0]["co"]["Y"], 0.0)
        self.assertAlmostEqual(clips[2].data["scale_x"]["Points"][0]["co"]["Y"], 1.0)
        self.assertEqual(len(helper.updated), 2)

    def test_playhead_time_edit_commit_centers_on_new_playhead_frame(self):
        helper = types.SimpleNamespace()
        helper.current_frame = 1
        helper.playhead_time_editor = None
        helper.updated = 0
        helper.seeks = []
        helper.center_calls = 0
        helper.update = lambda: setattr(helper, "updated", helper.updated + 1)
        helper._emit_playhead_seek = lambda frame, start_preroll=True, force=False: helper.seeks.append(
            (frame, start_preroll, force)
        )
        helper.centerOnPlayhead = lambda: setattr(helper, "center_calls", helper.center_calls + 1)

        self.qwidget_base_module.TimelineWidgetBase._commit_playhead_time_edit(
            helper,
            301,
            start_preroll=False,
            force=False,
        )

        self.assertEqual(helper.current_frame, 301)
        self.assertEqual(helper.updated, 1)
        self.assertEqual(helper.seeks, [(301, False, False)])
        self.assertEqual(helper.center_calls, 1)

    def make_time_helper(self):
        timeline_module = self.timeline_module

        class Helper:
            def __init__(self):
                self.window = types.SimpleNamespace(
                    timeline_sync=types.SimpleNamespace(
                        timeline=types.SimpleNamespace(GetClip=lambda _clip_id: None)
                    )
                )
                self.updated = []

            def get_uuid(self):
                return "tx-1"

            def AddPoint(self, keyframe, new_point):
                return timeline_module.TimelineView.AddPoint(self, keyframe, new_point)

            def _remove_keypoints_in_range(self, points_data, frame_start, frame_end):
                return timeline_module.TimelineView._remove_keypoints_in_range(
                    self, points_data, frame_start, frame_end)

            def update_clip_data(self, clip_data, **_kwargs):
                self.updated.append(copy.deepcopy(clip_data))

            def Show_Waveform_Triggered(self, clip_ids, transaction_id=None):
                self.updated.append(
                    {"waveform_refresh": list(clip_ids), "transaction_id": transaction_id}
                )

        return Helper()

    def make_motion_helper(self):
        timeline_module = self.timeline_module

        class Helper:
            def __init__(self):
                self.updated = []
                self.show_wait_spinner = False
                self.window = types.SimpleNamespace(
                    timeline_sync=types.SimpleNamespace(
                        timeline=types.SimpleNamespace(GetClip=lambda _clip_id: None)
                    ),
                    preview_thread=types.SimpleNamespace(current_frame=None),
                )

            def get_uuid(self):
                return "tx-motion-1"

            def AddPoint(self, keyframe, new_point):
                return timeline_module.TimelineView.AddPoint(self, keyframe, new_point)

            def _remove_keypoints_in_range(self, points_data, frame_start, frame_end):
                return timeline_module.TimelineView._remove_keypoints_in_range(
                    self, points_data, frame_start, frame_end)

            def update_clip_data(self, clip_data, **kwargs):
                self.updated.append((copy.deepcopy(clip_data), dict(kwargs)))

            def _get_transition_reader_json(self, path):
                return {"path": path, "has_single_image": True}

        return Helper()

    def make_motion_clip(self):
        def kf(value):
            return {"Points": [{"co": {"X": 1, "Y": value}, "interpolation": openshot.BEZIER}]}

        data = {
            "id": "C1",
            "position": 0.0,
            "start": 0.0,
            "end": 3.0,
            "scale": openshot.SCALE_FIT,
            "scale_x": kf(1.0),
            "scale_y": kf(1.0),
            "location_x": kf(0.0),
            "location_y": kf(0.0),
            "rotation": kf(0.0),
            "shear_x": kf(0.0),
            "shear_y": kf(0.0),
            "alpha": kf(1.0),
            "origin_x": kf(0.5),
            "origin_y": kf(0.5),
            "effects": [],
        }
        return types.SimpleNamespace(id="C1", data=data)

    def make_motion_app(self):
        return types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None,
                generate_id=lambda: "FX1",
            ),
        )

    def make_finalize_keyframe_helper(self):
        timeline_module = self.timeline_module

        class Helper:
            def __init__(self):
                self.keyframe_transaction_id = "tx-kf-1"
                self.keyframe_drag_original = {}
                self.show_wait_spinner = False
                self.window = types.SimpleNamespace(
                    IgnoreUpdates=types.SimpleNamespace(emit=lambda *_args, **_kwargs: None)
                )
                self.updated = []

            def _clip_has_visible_waveform(self, clip):
                return timeline_module.TimelineView._clip_has_visible_waveform(self, clip)

            def _clip_volume_curve_changed(self, original_data, current_data):
                return timeline_module.TimelineView._clip_volume_curve_changed(
                    self,
                    original_data,
                    current_data,
                )

            def Show_Waveform_Triggered(self, clip_ids, transaction_id=None):
                self.updated.append(
                    {"waveform_refresh": list(clip_ids), "transaction_id": transaction_id}
                )

        return Helper()

    def make_qwidget_clip_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._pending_clip_overrides = {}
                self.enable_timing = False
                self.enable_snapping = False
                self.pixels_per_second = 24.0
                self.fps_float = 24.0
                self.track_name_width = 0.0
                self._resize_edge = "right"
                self._resize_clip_max_duration = None
                self._resize_allow_left_overflow = False
                self._resize_clip_is_single_image = False

            def _seconds_from_x(self, value):
                return float(value) / float(self.pixels_per_second or 1.0)

            def _snap_trim_delta(self, delta_seconds, edge=None, initial=None):
                return float(delta_seconds)

        return Helper()

    def test_waveform_window_uses_legacy_density_when_metadata_is_missing(self):
        helper = self.make_qwidget_clip_helper()
        clip = types.SimpleNamespace(data={
            "start": 0.5,
            "end": 1.5,
            "ui": {"audio_data": [0.25] * 40},
        })

        window = helper.clip_waveform_window(clip)

        self.assertAlmostEqual(window["start_ratio"], 0.25)
        self.assertAlmostEqual(window["end_ratio"], 0.75)

    def test_waveform_window_uses_stored_v2_density(self):
        helper = self.make_qwidget_clip_helper()
        clip = types.SimpleNamespace(data={
            "start": 0.5,
            "end": 1.5,
            "ui": {
                "audio_data": [0.25] * 400,
                "audio_data_format": "absolute_peak_v2",
                "audio_data_rate": 200,
            },
        })

        window = helper.clip_waveform_window(clip)

        self.assertAlmostEqual(window["start_ratio"], 0.25)
        self.assertAlmostEqual(window["end_ratio"], 0.75)

    def test_clip_recording_seeks_to_clip_start_and_selects_lower_track(self):
        helper = types.SimpleNamespace(
            PlayheadMoved=MagicMock(),
            _recording_track_for_clip=MagicMock(return_value=2),
            _show_recording_dock_deferred=MagicMock(),
        )
        clip = types.SimpleNamespace(data={"position": 3.25, "layer": 3})
        app = types.SimpleNamespace(project=types.SimpleNamespace(
            get=lambda key: {"num": 24, "den": 1} if key == "fps" else None
        ))

        with patch.object(self.timeline_module, "get_app", return_value=app):
            self.timeline_module.TimelineView._record_from_clip(helper, clip)

        helper.PlayheadMoved.assert_called_once_with(79, True)
        helper._recording_track_for_clip.assert_called_once_with(clip)
        helper._show_recording_dock_deferred.assert_called_once_with(
            start_time=3.25,
            track_number=2,
        )

    def test_clip_recording_chooses_first_unoccupied_unlocked_track_below(self):
        source = types.SimpleNamespace(data={
            "position": 5.0,
            "start": 0.0,
            "end": 3.0,
            "layer": 5,
        })
        tracks = [
            types.SimpleNamespace(data={"number": 5, "lock": False}),
            types.SimpleNamespace(data={"number": 4, "lock": False}),
            types.SimpleNamespace(data={"number": 3, "lock": True}),
            types.SimpleNamespace(data={"number": 2, "lock": False}),
        ]
        occupied = [types.SimpleNamespace(data={
            "position": 6.0,
            "start": 0.0,
            "end": 1.0,
            "layer": 4,
        })]

        with patch.object(self.timeline_module.Track, "filter", return_value=tracks), \
                patch.object(self.timeline_module.Clip, "filter", return_value=occupied):
            track_number = self.timeline_module.TimelineView._recording_track_for_clip(
                types.SimpleNamespace(), source
            )

        self.assertEqual(track_number, 2)

    def make_qwidget_finish_drag_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class GeometryStub:
            def __init__(self, helper):
                self.helper = helper

            def mark_dirty(self):
                self.helper.geometry_marked_dirty += 1

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._drag_scroll_timer = MagicMock()
                self.dragging_items = []
                self._drag_moved = True
                self._collapse_selection_on_release = False
                self._collapse_selection_target = None
                self._drag_transaction_id = "drag-tx-1"
                self._drag_commit_in_progress = False
                self._preserve_overrides_once = False
                self._pending_transition_overrides = {}
                self._pending_clip_overrides = {}
                self._last_event = None
                self.transition_updates = []
                self.clip_updates = []
                self.changed_calls = 0
                self.update_calls = 0
                self.release_calls = 0
                self.project_duration_updates = 0
                self.geometry_marked_dirty = 0
                self.cursor_updates = []
                self.snap_reset_calls = 0
                self.snap = types.SimpleNamespace(reset=self._reset_snap)
                self.geometry = GeometryStub(self)
                self.win = types.SimpleNamespace(addSelection=lambda *_args, **_kwargs: None)

            def _reset_snap(self):
                self.snap_reset_calls += 1

            def update_transition_data(self, transition_data, **kwargs):
                self.transition_updates.append((copy.deepcopy(transition_data), dict(kwargs)))

            def update_clip_data(self, clip_data, **kwargs):
                self.clip_updates.append((copy.deepcopy(clip_data), dict(kwargs)))

            def _update_project_duration(self):
                self.project_duration_updates += 1

            def changed(self, _value):
                self.changed_calls += 1

            def update(self):
                self.update_calls += 1

            def _release_cursor(self):
                self.release_calls += 1

            def _updateCursor(self, pos):
                self.cursor_updates.append(pos)

        return Helper()

    def make_qwidget_drag_move_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class GeometryStub:
            def __init__(self, helper):
                self.helper = helper
                self.updated_rects = {}

            def calc_item_rect(self, item):
                data = item.data if isinstance(item.data, dict) else {}
                position = float(data.get("position", 0.0) or 0.0)
                start = float(data.get("start", 0.0) or 0.0)
                end = float(data.get("end", start) or start)
                return QRectF(position * 24.0, 0.0, max(0.0, end - start) * 24.0, 10.0)

            def update_item_rect(self, item, rect):
                self.updated_rects[item.id] = QRectF(rect)

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._drag_commit_in_progress = False
                self._drag_scroll_timer = MagicMock()
                self.track_name_width = 0
                self.scroll_bar_thickness = 0
                self.width = lambda: 400
                self.h_scroll_offset = 0
                self._drag_start_scroll_offset = 0
                self.dragging_items = []
                self._drag_threshold_met = True
                self._drag_press_pos = QPointF()
                self._drag_layer_idx_start = 0
                self.drag_bbox = QRectF()
                self.drag_clip_offset = 0.0
                self.pixels_per_second = 24.0
                self.fps_float = 24.0
                self.enable_snapping = False
                self._pending_clip_overrides = {}
                self._pending_transition_overrides = {}
                self._drag_initial = {}
                self._drag_moved = False
                self.track_list = [types.SimpleNamespace(data={"number": 1})]
                self._track_num_from_index = {0: 1}
                self._last_event = types.SimpleNamespace(
                    pos=lambda: QPointF(0.0, 0.0),
                    modifiers=lambda: Qt.NoModifier,
                )
                self.geometry = GeometryStub(self)
                self.panel_shifts = []
                self.update_calls = 0

            def _track_index_at_viewport_y(self, *_args, **_kwargs):
                return 0

            def _nearest_unlocked_track_index(self, index):
                return index

            def _panel_shift_item(self, item, delta_sec, frame_delta):
                self.panel_shifts.append((item.id, float(delta_sec), int(frame_delta)))

            def update(self):
                self.update_calls += 1

        return Helper()

    def make_qwidget_finish_resize_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._resizing_item = None
                self._resize_items = []
                self._resize_initial_map = {}
                self._resize_results = {}
                self._resize_edge = "right"
                self._snap_keyframe_seconds = []
                self._suspend_changed_update = 0
                self._suspend_keyframe_rebuild = False
                self._pending_clip_overrides = {}
                self._pending_transition_overrides = {}
                self._preserve_overrides_once = False
                self._preserve_overrides_during_batch = False
                self._keyframes_dirty = False
                self._dragging_panel_keyframes = False
                self._dragging_keyframe = False
                self.enable_timing = False
                self.clip_updates = []
                self.transition_updates = []
                self.trim_preview_disabled = []
                self.refresh_calls = []
                self.waveform_refresh_calls = []
                self.refresh_keyframe_calls = 0
                self.snap_reset_calls = 0
                self.project_duration_updates = 0
                self.changed_calls = 0
                self.release_calls = 0
                self.cursor_updates = []
                self.geometry_mark_dirty_calls = 0
                self.update_calls = 0
                self.retime_calls = []
                self.win = types.SimpleNamespace(_trim_refresh_pending=False)
                self.snap = types.SimpleNamespace(reset=self._reset_snap)
                self._last_event = types.SimpleNamespace(pos=lambda: QPointF(10.0, 10.0))
                self.geometry = types.SimpleNamespace(mark_dirty=self._mark_geometry_dirty)

            def _reset_snap(self):
                self.snap_reset_calls += 1

            def _snap_time(self, value):
                return float(value)

            def update_clip_data(self, clip_data, **kwargs):
                self.clip_updates.append(
                    {
                        "id": clip_data.get("id"),
                        "override_keys": sorted(self._pending_clip_overrides.keys()),
                        "kwargs": dict(kwargs),
                    }
                )

            def update_transition_data(self, transition_data, **kwargs):
                self.transition_updates.append((copy.deepcopy(transition_data), dict(kwargs)))

            def _set_trim_thumbnail_suspension(self, enabled, clip_id=None):
                if not enabled:
                    self.trim_preview_disabled.append(str(clip_id))

            def RefreshTrimmedTimelineItem(self, payload, edge):
                self.refresh_calls.append((payload, edge))

            def Show_Waveform_Triggered(self, clip_ids, transaction_id=None):
                self.waveform_refresh_calls.append((list(clip_ids), transaction_id))

            def _restore_resize_snap_ignore_ids(self, resized_items):
                return None

            def _update_project_duration(self):
                self.project_duration_updates += 1

            def changed(self, _value):
                self.changed_calls += 1
                preserve_overrides = self._preserve_overrides_once or self._preserve_overrides_during_batch
                if self._preserve_overrides_once:
                    self._preserve_overrides_once = False
                if not preserve_overrides:
                    self._pending_clip_overrides.clear()
                    self._pending_transition_overrides.clear()

            def _release_cursor(self):
                self.release_calls += 1

            def _updateCursor(self, pos):
                self.cursor_updates.append(pos)

            def _mark_geometry_dirty(self):
                self.geometry_mark_dirty_calls += 1

            def update(self):
                self.update_calls += 1

            def _refresh_keyframe_markers(self):
                self.refresh_keyframe_calls += 1

            def _commit_resized_clip(self, clip, start, end, position, context, transaction_id, ignore_refresh):
                self.retime_calls.append(
                    {
                        "id": clip.id,
                        "start": start,
                        "end": end,
                        "position": position,
                        "transaction_id": transaction_id,
                        "ignore_refresh": ignore_refresh,
                        "timing": self.enable_timing,
                    }
                )
                return qwidget_clip_module.ClipInteractionMixin._commit_resized_clip(
                    self,
                    clip,
                    start,
                    end,
                    position,
                    context,
                    transaction_id,
                    ignore_refresh,
                )

        return Helper()

    def make_qwidget_ctrl_zoom_helper(self):
        qwidget_base_module = self.qwidget_base_module

        class TimerStub:
            def __init__(self):
                self.started = 0
                self.active = False

            def start(self, *_args):
                self.started += 1
                self.active = True

            def isActive(self):
                return self.active

        class DeltaStub:
            def __init__(self, x=0.0, y=0.0, is_null=False):
                self._x = float(x)
                self._y = float(y)
                self._is_null = bool(is_null)

            def x(self):
                return self._x

            def y(self):
                return self._y

            def isNull(self):
                return self._is_null

        class EventStub:
            def __init__(self, y, modifiers=Qt.ControlModifier, buttons=Qt.MiddleButton):
                self._pos = QPointF(20.0, float(y))
                self._modifiers = modifiers
                self._buttons = buttons
                self.accepted = False

            def modifiers(self):
                return self._modifiers

            def buttons(self):
                return self._buttons

            def pos(self):
                return self._pos

            def accept(self):
                self.accepted = True

        class WheelEventStub:
            def __init__(self, delta, modifiers=Qt.ControlModifier, pixel_delta=None, x_delta=0.0):
                self._modifiers = modifiers
                self._angle_delta = DeltaStub(x=x_delta, y=delta, is_null=False)
                if pixel_delta is None:
                    self._pixel_delta = DeltaStub(is_null=True)
                else:
                    self._pixel_delta = DeltaStub(y=pixel_delta, is_null=False)
                self.accepted = False
                self.ignored = False

            def modifiers(self):
                return self._modifiers

            def pixelDelta(self):
                return self._pixel_delta

            def angleDelta(self):
                return self._angle_delta

            def accept(self):
                self.accepted = True

            def ignore(self):
                self.ignored = True

        class Helper:
            def __init__(self):
                self._ctrl_zoom_anchor_y = None
                self._ctrl_zoom_step_pixels = 40.0
                self._ctrl_zooming = False
                self._zoom_playhead_anchor = None
                self._zoom_anchor_locked = False
                self._pending_hscroll_delta = 0.0
                self._pending_vscroll_delta = 0.0
                self._pending_zoom_emit = None
                self._hscroll_timer = TimerStub()
                self._vscroll_timer = TimerStub()
                self._zoom_emit_timer = TimerStub()
                self.zoom_factor = 15.0
                self.is_auto_center = False
                self.zoom_steps = []
                self.capture_calls = 0
                self.tooltip_values = []
                self.mouse_dragging = False
                self._middle_panning = False
                self.viewport_reset_calls = 0
                self.update_calls = 0
                self.scrollbar_position = [0.20, 0.60, 400.0, 100.0]
                self.v_scrollbar_position = [0.0, 0.0, 0.0, 0.0]
                self.h_scroll_offset = 80.0
                self.scrollbar_updates = 0
                self.timeline_scrolled = []
                self.geometry = types.SimpleNamespace(mark_dirty=self._mark_dirty)

            def _reset_ctrl_mouse_zoom(self):
                return qwidget_base_module.TimelineWidgetBase._reset_ctrl_mouse_zoom(self)

            def _start_ctrl_mouse_zoom(self, pos):
                return qwidget_base_module.TimelineWidgetBase._start_ctrl_mouse_zoom(self, pos)

            def _finish_ctrl_mouse_zoom(self):
                return qwidget_base_module.TimelineWidgetBase._finish_ctrl_mouse_zoom(self)

            def _capture_playhead_zoom_anchor(self):
                self.capture_calls += 1
                self._zoom_playhead_anchor = ("captured", 75.0)

            def _apply_zoom_steps(self, steps, emit):
                self.zoom_steps.append((steps, emit))
                self.zoom_factor = 12.0
                return True

            def _set_hover_tooltip(self, value):
                self.tooltip_values.append(value)

            def _schedule_viewport_thumbnail_reset(self):
                self.viewport_reset_calls += 1

            def _update_scrollbar_handles(self):
                self.scrollbar_updates += 1

            def _mark_dirty(self):
                self.geometry_marked_dirty = getattr(self, "geometry_marked_dirty", 0) + 1

            def update(self):
                self.update_calls += 1

        return Helper(), EventStub, WheelEventStub

    def make_qwidget_group_resize_preview_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class GeometryStub:
            def __init__(self, helper):
                self.helper = helper

            def update_item_rect(self, item, rect):
                self.helper.updated_rects.append((item.id, rect))

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._resize_items = []
                self._resize_initial_map = {}
                self._resize_results = {}
                self._resizing_item = None
                self._resize_edge = "right"
                self._press_hit = "clip-edge"
                self._keyframes_dirty = False
                self.enable_timing = False
                self.fps_float = 24.0
                self.updated_rects = []
                self.update_calls = 0
                self.preview_calls = []
                self.transition_preview_calls = []
                self.geometry = GeometryStub(self)
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        PreviewClipFrame=lambda clip_id, frame: self.preview_calls.append((clip_id, frame)),
                        PreviewTransitionFrame=lambda transition_id, frame: self.transition_preview_calls.append((transition_id, frame)),
                    )
                )

            def _compute_clip_resize(self, item, context=None, target_edge_seconds=None):
                return QRectF(), context["initial"]["start"], context["initial"]["end"] + 1.0, context["initial"]["position"]

            def _compute_transition_resize(self, item, context=None, target_edge_seconds=None):
                return QRectF(), context["initial"]["start"], context["initial"]["end"] + 1.0, context["initial"]["position"]

            def _apply_resize_preview_override(self, item, context, start, end, position):
                return None

            def _snap_time(self, seconds):
                return float(seconds)

            def update(self):
                self.update_calls += 1

            def _active_resize_items(self):
                return qwidget_clip_module.ClipInteractionMixin._active_resize_items(self)

            def _is_active_resize_item(self, item):
                return qwidget_clip_module.ClipInteractionMixin._is_active_resize_item(self, item)

        return Helper()

    def make_qwidget_shared_resize_math_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class GeometryStub:
            def __init__(self, helper):
                self.helper = helper

            def update_item_rect(self, item, rect):
                self.helper.updated_rects.append((item.id, rect))

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self):
                self._resize_items = []
                self._resize_initial_map = {}
                self._resize_results = {}
                self._resizing_item = None
                self._resize_edge = "left"
                self._press_hit = "clip-edge"
                self._keyframes_dirty = False
                self.enable_timing = False
                self.enable_snapping = False
                self.fps_float = 30.0
                self.pixels_per_second = 30.0
                self.track_name_width = 0.0
                self.updated_rects = []
                self.update_calls = 0
                self.preview_calls = []
                self.transition_preview_calls = []
                self._last_event = None
                self.geometry = GeometryStub(self)
                self.win = types.SimpleNamespace(timeline=None)

            def _seconds_from_x(self, value):
                return float(value) / float(self.pixels_per_second or 1.0)

            def _snap_trim_delta(self, delta_seconds, edge=None, initial=None):
                return float(delta_seconds)

            def _resize_preview_focus_item(self):
                return None

            def _apply_resize_preview_override(self, item, context, start, end, position):
                return None

            def update(self):
                self.update_calls += 1

        return Helper()

    def make_qwidget_resize_target_helper(self):
        qwidget_clip_module = self.qwidget_clip_module

        class GeometryStub:
            def __init__(self, items):
                self.items = list(items)

            def iter_items(self, reverse=False, viewport=True):
                items = list(self.items)
                if reverse:
                    items.reverse()
                return items

        class Helper(qwidget_clip_module.ClipInteractionMixin):
            def __init__(self, items):
                self.geometry = GeometryStub(items)
                self.fps_float = 24.0

            def _positive_float(self, value):
                try:
                    parsed = float(value)
                except (TypeError, ValueError):
                    return None
                return parsed if parsed > 0.0 else None

        return Helper

    def make_qwidget_assign_press_helper(self, resize_items=None):
        qwidget_base_module = self.qwidget_base_module

        class GeometryStub:
            def __init__(self):
                self.items = []

            def iter_items(self, reverse=False):
                items = list(self.items)
                if reverse:
                    items.reverse()
                return items

        class EventStub:
            def __init__(self, x, y):
                self._pos = QPointF(float(x), float(y))

            def pos(self):
                return self._pos

            def modifiers(self):
                return Qt.NoModifier

        class Helper:
            def __init__(self):
                self.geometry = GeometryStub()
                self.ruler_height = 0.0
                self._press_marker = None
                self.width = lambda: 900
                self.height = lambda: 250
                self.scroll_bar_thickness = 10
                self._press_keyframe = None
                self._active_keyframe_marker = None
                self._press_keyframe_clear = True
                self._panel_press_info = None
                self._press_effect_icon = None
                self._resizing_item = object()
                self._resize_items = ["stale"]
                self._resize_edge = "left"
                self._press_hit = None
                self.win = types.SimpleNamespace(selected_clips=[], selected_transitions=[])
                self.resize_items = list(resize_items or [])

            def _marker_at(self, pos):
                return None

            def _is_timeline_content_pos(self, pos):
                return qwidget_base_module.TimelineWidgetBase._is_timeline_content_pos(
                    self, pos
                )

            def _get_keyframe_at(self, pos):
                return None

            def _panel_add_button_at(self, pos):
                return None

            def _panel_marker_at(self, pos):
                return None

            def _panel_lane_at(self, pos):
                return None

            def _panel_track_at_pos(self, pos):
                return None

            def _effect_icon_at(self, pos):
                return None

            def _resize_targets_for_item(self, item, edge):
                return list(self.resize_items)

            def _hitTest(self, pos):
                return "ruler" if pos.y() <= self.ruler_height else "clip"

            def _item_resize_edge_at(self, rect, pos, edge=16):
                return qwidget_base_module.TimelineWidgetBase._item_resize_edge_at(
                    self, rect, pos, edge=edge
                )

        return Helper(), EventStub

    def make_qwidget_pending_clip_menu_helper(self):
        qwidget_base_module = self.qwidget_base_module

        class GeometryStub:
            def iter_clips(self, reverse=False):
                return []

        class Helper:
            def __init__(self):
                self._clip_text_rects = []
                self._pending_clip_menu_target = None
                self._pending_clip_menu_press_pos = None
                self._pending_clip_menu_dragged = False
                self.geometry = GeometryStub()
                self.clip_painter = types.SimpleNamespace(
                    menu_pix=None,
                    clip_pen=types.SimpleNamespace(widthF=lambda: 2.0),
                    menu_margin=0,
                    logical_size=lambda pix: (0.0, 0.0),
                )
                self.selected = []
                self.menu_calls = []
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        ShowClipMenu=lambda clip_id: self.menu_calls.append(clip_id)
                    )
                )

            def _clip_menu_rect(self, rect):
                return qwidget_base_module.TimelineWidgetBase._clip_menu_rect(self, rect)

            def _effect_icon_at(self, pos):
                return None

            def _select_timeline_item(self, item_id, item_type, clear_existing):
                self.selected.append((item_id, item_type, clear_existing))

            def _clear_pending_clip_menu_click(self):
                return qwidget_base_module.TimelineWidgetBase._clear_pending_clip_menu_click(self)

            def _clip_menu_target_at(self, pos):
                return qwidget_base_module.TimelineWidgetBase._clip_menu_target_at(self, pos)

            def _begin_pending_clip_menu_click(self, pos):
                return qwidget_base_module.TimelineWidgetBase._begin_pending_clip_menu_click(self, pos)

            def _update_pending_clip_menu_drag(self, pos):
                return qwidget_base_module.TimelineWidgetBase._update_pending_clip_menu_drag(self, pos)

            def _handle_pending_clip_menu_release(self, pos):
                return qwidget_base_module.TimelineWidgetBase._handle_pending_clip_menu_release(self, pos)

        return Helper()

    def make_qwidget_pending_transition_menu_helper(self):
        qwidget_base_module = self.qwidget_base_module
        qwidget_transition_module = self.qwidget_transition_module

        class GeometryStub:
            def __init__(self):
                self.transitions = []

            def iter_transitions(self, reverse=False):
                items = list(self.transitions)
                if reverse:
                    items.reverse()
                return items

        class Helper:
            def __init__(self):
                self._pending_transition_menu_target = None
                self._pending_transition_menu_press_pos = None
                self._pending_transition_menu_dragged = False
                self._transition_text_rects = []
                self.geometry = GeometryStub()
                self.selected = []
                self.menu_calls = []
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        ShowTransitionMenu=lambda tran_id: self.menu_calls.append(tran_id)
                    )
                )
                self.transition_painter = types.SimpleNamespace(
                    transition_menu_geometry=lambda rect, tran=None: (
                        QRectF(rect.x(), rect.y(), 18.0, min(rect.height(), 20.0)),
                        QRectF(rect.x(), rect.y(), 18.0, min(rect.height(), 20.0)),
                        None,
                        QRectF(rect.x() + 6.0, rect.y() + 4.0, 8.0, 8.0),
                        "",
                    )
                )

            def _transition_menu_rect(self, rect, tran=None):
                return qwidget_transition_module.TransitionInteractionMixin._transition_menu_rect(self, rect, tran)

            def _select_timeline_item(self, item_id, item_type, clear_existing):
                self.selected.append((item_id, item_type, clear_existing))

            def _transition_menu_target_at(self, pos):
                return qwidget_base_module.TimelineWidgetBase._transition_menu_target_at(self, pos)

            def _clear_pending_transition_menu_click(self):
                return qwidget_base_module.TimelineWidgetBase._clear_pending_transition_menu_click(self)

            def _begin_pending_transition_menu_click(self, pos):
                return qwidget_base_module.TimelineWidgetBase._begin_pending_transition_menu_click(self, pos)

            def _update_pending_transition_menu_drag(self, pos):
                return qwidget_base_module.TimelineWidgetBase._update_pending_transition_menu_drag(self, pos)

            def _handle_pending_transition_menu_release(self, pos):
                return qwidget_base_module.TimelineWidgetBase._handle_pending_transition_menu_release(self, pos)

        return Helper()

    def make_qwidget_cursor_helper(self):
        qwidget_base_module = self.qwidget_base_module

        class GeometryStub:
            def __init__(self):
                self.items = []

            def ensure(self):
                return None

            def iter_transitions(self, reverse=False):
                return []

            def iter_clips(self, reverse=False):
                return []

            def iter_items(self, reverse=False):
                items = list(self.items)
                if reverse:
                    items.reverse()
                return items

            def iter_tracks(self):
                return []

            def timeline_handle_rect(self):
                return QRectF()

        class Helper:
            def __init__(self):
                self._fixed_cursor = None
                self.enable_razor = False
                self.ruler_height = 0.0
                self.width = lambda: 900
                self.height = lambda: 250
                self.scroll_bar_thickness = 10
                self.geometry = GeometryStub()
                self.playhead_painter = types.SimpleNamespace(icon_pix=None)
                self.cursors = {
                    "hand": object(),
                    "resize_x": object(),
                    "razor": object(),
                }
                self.cursor_value = None
                self.unset_cursor_called = False

            def setCursor(self, cursor):
                self.cursor_value = cursor
                self.unset_cursor_called = False

            def unsetCursor(self):
                self.cursor_value = None
                self.unset_cursor_called = True

            def _playhead_handle_rect(self):
                return QRectF()

            def _is_timeline_content_pos(self, pos):
                return qwidget_base_module.TimelineWidgetBase._is_timeline_content_pos(
                    self, pos
                )

            def _effect_icon_at(self, pos):
                return None

            def _track_toolbar_button_at(self, pos):
                return None

            def _transition_menu_rect(self, rect, tran=None):
                return QRectF()

            def _marker_at(self, pos):
                return None

            def _get_keyframe_at(self, pos):
                return None

            def _panel_marker_at(self, pos):
                return None

            def _clip_menu_rect(self, rect):
                return QRectF()

            def _track_menu_rect(self, rect):
                return QRectF()

            def _item_resize_edge_at(self, rect, pos, edge=16):
                return qwidget_base_module.TimelineWidgetBase._item_resize_edge_at(
                    self, rect, pos, edge=edge
                )

        return Helper()

    def make_slice_helper(self):
        class Helper:
            def __init__(self):
                self.updated_transitions = []
                self.ripple_calls = []
                self.window = types.SimpleNamespace(
                    SeekSignal=types.SimpleNamespace(emit=lambda *_args, **_kwargs: None)
                )
                self.redraw_audio_timer = types.SimpleNamespace(start=lambda: None)

            def get_uuid(self):
                return "slice-tx-1"

            def update_transition_data(self, transition_json, **_kwargs):
                self.updated_transitions.append(copy.deepcopy(transition_json))

            def ripple_delete_gap(self, ripple_start, layer, ripple_gap):
                self.ripple_calls.append((ripple_start, layer, ripple_gap))

        return Helper()

    def make_qwidget_keyframe_drag_helper(self):
        class Helper:
            def __init__(self):
                self._dragging_panel_keyframes = None
                self.pixels_per_second = 24.0
                self.fps_float = 24.0
                self._keyframes_dirty = False
                self.update_calls = 0
                self.begin_calls = 0
                self.apply_calls = []
                self.seek_calls = []
                self.panel_preview_calls = []
                self.release_calls = 0
                self.click_calls = []
                self.finalize_calls = []
                self.show_property_calls = 0
                self.mouse_dragging = True
                self._dragging_keyframe = {
                    "marker": {
                        "clip_rect": QRectF(0.0, 0.0, 240.0, 12.0),
                        "clip_start": 0.0,
                        "clip_end": 10.0,
                        "object_type": "clip",
                        "object_id": "C1",
                    },
                    "current_frame": 25,
                    "pending_frame": 25,
                    "pending_seconds": 1.0,
                    "clip_start": 0.0,
                    "clip_end": 10.0,
                    "transaction_started": False,
                    "moved": False,
                    "object_type": "clip",
                    "object_id": "C1",
                }
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        FinalizeKeyframeDrag=lambda object_type, object_id: self.finalize_calls.append(
                            (object_type, object_id)
                        )
                    ),
                    show_property_timeout=lambda: setattr(
                        self,
                        "show_property_calls",
                        self.show_property_calls + 1,
                    ),
                )

            def _clamp_keyframe_seconds(self, seconds, clip_start, clip_end):
                return max(float(clip_start), min(float(seconds), float(clip_end)))

            def _apply_keyframe_snapping(self, drag, relative_seconds):
                return float(relative_seconds)

            def _snap_time(self, seconds):
                return float(seconds)

            def _keyframe_base_position(self, marker):
                return 0.0

            def _panel_preview_marker(self, *args, **kwargs):
                self.panel_preview_calls.append((args, kwargs))

            def _seek_to_marker_frame(self, marker, frame, start_preroll=True):
                self.seek_calls.append((frame, bool(start_preroll)))

            def _begin_keyframe_transaction(self):
                self.begin_calls += 1
                self._dragging_keyframe["transaction_started"] = True

            def _apply_keyframe_delta(self, drag, ignore_refresh=False, force=False):
                self.apply_calls.append((bool(ignore_refresh), bool(force)))

            def _handle_keyframe_click(self, marker, clear_existing=True):
                self.click_calls.append((marker, bool(clear_existing)))

            def _release_cursor(self):
                self.release_calls += 1

            def update(self):
                self.update_calls += 1

        return Helper()

    def make_qwidget_keyframe_position_helper(self):
        qwidget_keyframe_module = self.qwidget_keyframe_module

        class Helper(qwidget_keyframe_module.KeyframeMixin):
            def __init__(self):
                self._pending_clip_overrides = {}
                self._pending_transition_overrides = {}

        return Helper()

    def make_qwidget_panel_keyframe_drag_helper(self):
        class Helper:
            def __init__(self):
                entry = {
                    "original_seconds": 1.0,
                    "pending_seconds": 1.0,
                    "original_frame": 25,
                    "pending_frame": 25,
                }
                self._dragging_panel_keyframes = {
                    "lane_rect": QRectF(0.0, 0.0, 240.0, 20.0),
                    "entries": [entry],
                    "anchor": entry,
                    "fps": 24.0,
                    "context": {"position": 0.0, "clip_start": 0.0},
                    "base_position": 0.0,
                    "moved": False,
                    "transaction_started": False,
                    "owner_type": "clip",
                    "object_id": "C1",
                }
                self._panel_press_info = {}
                self.fps_float = 24.0
                self._keyframes_dirty = False
                self.mouse_dragging = True
                self.update_calls = 0
                self.update_property_calls = 0
                self.begin_calls = 0
                self.apply_calls = []
                self.seek_calls = []
                self.finalize_calls = []
                self.release_calls = 0
                self.track_panel_refresh_calls = 0
                self.geometry = types.SimpleNamespace(
                    mark_dirty=lambda: setattr(
                        self,
                        "track_panel_refresh_calls",
                        self.track_panel_refresh_calls + 1,
                    )
                )
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        FinalizeKeyframeDrag=lambda object_type, object_id: self.finalize_calls.append(
                            (object_type, object_id)
                        )
                    ),
                    SeekSignal=types.SimpleNamespace(
                        emit=lambda frame, preroll=True: self.seek_calls.append(
                            (int(frame), bool(preroll))
                        )
                    ),
                    show_property_timeout=lambda: None,
                )

            def _panel_x_to_seconds(self, x_pos):
                return float(x_pos) / 24.0

            def _panel_snap_seconds(self, drag, seconds):
                return float(seconds)

            def _panel_update_property_points(self, drag):
                self.update_property_calls += 1

            def _panel_begin_transaction(self, drag):
                self.begin_calls += 1
                drag["transaction_started"] = True

            def _apply_panel_keyframe_delta(self, drag, *, ignore_refresh=False, force=False):
                self.apply_calls.append((bool(ignore_refresh), bool(force)))

            def _release_cursor(self):
                self.release_calls += 1

            def _update_track_panel_properties(self):
                self.track_panel_refresh_calls += 1

            def update(self):
                self.update_calls += 1

        return Helper()

    def make_clip_painter(self, thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0):
        clip_paint_module = self.clip_paint_module

        class ThemeClip:
            border_width = 1
            border_radius = 0
            border_color = QColor("black")
            font_color = QColor("black")
            thumb_width = 48
            thumb_height = 36
            thumb_min_visible = 5
            thumb_clip_min_width = 24
            shadow_blur = 0
            shadow_color = QColor()
            background = QColor("white")
            background2 = QColor("white")
            top_overlay = QColor()
            top_overlay2 = QColor()

        class Theme:
            clip = ThemeClip()
            clip_selected = QColor("red")
            menu_icon = None
            menu_size = 0
            menu_margin = 0

        from qt_api import QWidget

        class Widget(QWidget):
            def __init__(self):
                super().__init__()
                self.theme = Theme()
                self.pixels_per_second = pixels_per_second
                self.thumbnail_style = thumbnail_style
                self.thumbnail_generation = 0
                self._resizing_item = None
                self._press_hit = ""
                self.thumbnail_manager = None
                self.fps_float = project_fps
                self._suspend_thumbnail_requests = False

            def clip_has_pending_override(self, clip):
                return False

            def clip_waveform_cache_token(self, clip):
                return None

        widget = Widget()
        painter = clip_paint_module.ClipPainter(widget)
        return painter

    def test_thumbnail_style_switch_refreshes_retro_colors_and_cached_clips(self):
        base = self.qwidget_base_module.TimelineWidgetBase
        for theme_class in (self.humanity_theme_module.RetroTimelineTheme,
                            self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            helper = self.make_clip_painter()
            widget = helper.w
            self.addCleanup(widget.deleteLater)
            theme = theme_class()
            widget.theme = theme
            widget.clip_painter = helper
            widget._normalize_thumbnail_style = types.MethodType(base._normalize_thumbnail_style, widget)
            widget._reset_thumbnail_requests = lambda: None
            helper.update_theme()
            selected_color = helper.sel_pen.color()
            for style in ("start", "entire", "start-end", "none", "entire"):
                with self.subTest(theme=theme_class.__name__, style=style):
                    helper.clip_cache["old-style"] = object()
                    helper._retime_preview_cache["old-style"] = object()
                    base.set_thumbnail_style(widget, style)
                    self.assertEqual(helper.clip_cache, {})
                    self.assertEqual(helper._retime_preview_cache, {})
                    image = QImage(80, 40, QImage.Format_ARGB32)
                    image.fill(0)
                    painter = QPainter(image)
                    helper._fill_clip_background(painter, QRectF(0, 0, 80, 40))
                    painter.end()
                    if theme_class is self.humanity_theme_module.RetroTimelineTheme:
                        background = "#30343B" if style == "entire" else "#F0DEA6"
                        border = "#D0A13A"
                        self.assertEqual(image.pixelColor(40, 20), QColor(background))
                        self.assertEqual(helper.clip_pen.color(), QColor(border))
                    else:
                        self.assertEqual(helper.clip_pen.color(), theme.clip.border_color)
                        # Other themes retain the same fill across thumbnail modes.
                        if style == "start":
                            original_fill = image.pixelColor(40, 20)
                        self.assertEqual(image.pixelColor(40, 20), original_fill)
                    self.assertEqual(helper.sel_pen.color(), selected_color)
            # Applying a theme again must honor the current thumbnail mode too.
            helper.update_theme()
            self.assertEqual(helper.clip_pen.color(), theme.clip.border_color)

    def make_item_header_painter(self, kind):
        helper = self.make_clip_painter()
        if kind == "transition":
            helper.w.theme.transition = types.SimpleNamespace(
                background=QColor("white"), background2=QColor("white"),
                border_width=1, border_radius=0, border_color=QColor("black"),
                background_image=None, font_color=QColor("black"),
            )
            helper = self.transition_paint_module.TransitionPainter(helper.w)
        return helper

    def make_timing_preview_painter(self, thumbnail_style="entire", current_width=144.0):
        painter = self.make_clip_painter(
            thumbnail_style=thumbnail_style,
            pixels_per_second=24.0,
            project_fps=24.0,
        )
        clip = types.SimpleNamespace(id="C1", data={"file_id": "F1"})
        painter.w._pending_clip_overrides = {
            "C1": {
                "start": 0.0,
                "end": 6.0,
                "initial_start": 0.0,
                "initial_end": 3.0,
                "scale": True,
            }
        }
        painter.w._resizing_item = clip
        painter.w._press_hit = "clip-edge"
        painter.w.clip_has_pending_override = lambda candidate: getattr(candidate, "id", None) == "C1"

        base_pix = self.clip_paint_module.QPixmap(72, 40)
        base_pix.fill(QColor("blue"))
        painter._retime_preview_cache["C1"] = {"pix": base_pix, "blur": 0.0}

        full_rect = self.clip_paint_module.QRectF(0, 0, current_width, 40)
        segment_rect = self.clip_paint_module.QRectF(0, 0, current_width, 40)
        return painter, clip, full_rect, segment_rect

    def collect_thumbnail_frames(
        self,
        clip,
        *,
        thumbnail_style="entire",
        inner_width=72.0,
        duration=3.0,
        pixels_per_second=24.0,
        project_fps=24.0,
    ):
        painter = self.make_clip_painter(
            thumbnail_style=thumbnail_style,
            pixels_per_second=pixels_per_second,
            project_fps=project_fps,
        )
        frames = []

        def fake_get_thumbnail_pixmap(_self, _clip, clip_key, file_id, frame, rect, generation, allow_request=True):
            frames.append(frame)
            return None

        painter._get_thumbnail_pixmap = types.MethodType(fake_get_thumbnail_pixmap, painter)
        inner = self.clip_paint_module.QRectF(0, 0, inner_width, 40)
        segment = {
            "segment_width": inner_width,
            "clip_width": inner_width,
            "offset_seconds": 0.0,
            "duration_seconds": duration,
            "clip_duration": duration,
            "includes_start": True,
            "includes_end": True,
        }
        painter._draw_thumbnails(None, clip, inner, segment)
        return frames

    def collect_thumbnail_frames_with_trim_preview(
        self,
        clip,
        *,
        thumbnail_style="entire",
        inner_width=60.0,
        duration=2.5,
        project_fps=24.0,
        initial_start=0.0,
        initial_end=3.0,
    ):
        painter = self.make_clip_painter(
            thumbnail_style=thumbnail_style,
            pixels_per_second=(inner_width / duration),
            project_fps=project_fps,
        )
        frames = []

        painter.w._pending_clip_overrides = {
            clip.id: {
                "start": clip.data.get("start"),
                "end": clip.data.get("end"),
                "initial_start": initial_start,
                "initial_end": initial_end,
                "scale": False,
            }
        }
        painter.w._resizing_item = clip
        painter.w._press_hit = "clip-edge"
        painter.w.clip_has_pending_override = lambda candidate: getattr(candidate, "id", None) == clip.id

        def fake_get_thumbnail_pixmap(_self, _clip, clip_key, file_id, frame, rect, generation, allow_request=True):
            frames.append(frame)
            return None

        painter._get_thumbnail_pixmap = types.MethodType(fake_get_thumbnail_pixmap, painter)
        inner = self.clip_paint_module.QRectF(0, 0, inner_width, 40)
        segment = {
            "segment_width": inner_width,
            "clip_width": inner_width,
            "offset_seconds": 0.0,
            "duration_seconds": duration,
            "clip_duration": duration,
            "includes_start": True,
            "includes_end": True,
        }
        painter._draw_thumbnails(None, clip, inner, segment)
        return frames

    def test_transition_reader_changed_detects_path_change(self):
        helper = self.make_helper()
        changed = self.timeline_module.TimelineView._transition_reader_changed(
            helper,
            {"reader": {"path": "/new.svg", "id": "R1", "has_single_image": True}},
            {"reader": {"path": "/old.svg", "id": "R1", "has_single_image": True}},
        )
        unchanged = self.timeline_module.TimelineView._transition_reader_changed(
            helper,
            {"reader": {"path": "/same.svg", "id": "R1", "has_single_image": True}},
            {"reader": {"path": "/same.svg", "id": "R1", "has_single_image": True}},
        )

        self.assertTrue(changed)
        self.assertFalse(unchanged)

    def test_transition_uses_static_mask_prefers_has_single_image_flag(self):
        helper = self.make_helper()

        self.assertTrue(
            self.timeline_module.TimelineView._transition_uses_static_mask(
                helper,
                {"reader": {"has_single_image": True}},
            )
        )
        self.assertFalse(
            self.timeline_module.TimelineView._transition_uses_static_mask(
                helper,
                {"reader": {"has_single_image": False}},
            )
        )

    def test_transition_trim_fits_simple_fades_and_preserves_custom_animation(self):
        helper = types.SimpleNamespace(
            _transition_uses_static_mask=lambda data, fallback=None: fallback["reader"]["has_single_image"],
            delete_invalid_timeline_item=lambda item: False,
            window=types.SimpleNamespace(IgnoreUpdates=types.SimpleNamespace(emit=lambda *args: None)),
            show_wait_spinner=False,
        )
        for kind in ("default", "reversed", "custom_brightness", "custom_contrast", "animated_mask"):
            for start, end in ((0., 5.), (0., 15.), (2., 10.)):
                with self.subTest(kind=kind, start=start, end=end):
                    brightness = openshot.Keyframe()
                    direction = -1 if kind == "reversed" else 1
                    brightness.AddPoint(1, direction, openshot.BEZIER)
                    brightness.AddPoint(301, -direction, openshot.BEZIER)
                    contrast = openshot.Keyframe(3.0)
                    if kind == "custom_brightness":
                        brightness.AddPoint(100, 0.5, openshot.LINEAR)
                    if kind == "custom_contrast":
                        contrast.AddPoint(100, 2.0, openshot.LINEAR)
                        contrast.AddPoint(301, 5.0, openshot.LINEAR)
                    old_data = dict(id="T1", start=0., end=10., duration=10., position=0.,
                                    reader={"has_single_image": kind != "animated_mask"},
                                    brightness=json.loads(brightness.Json()), contrast=json.loads(contrast.Json()))
                    existing = types.SimpleNamespace(data=copy.deepcopy(old_data), save=unittest.mock.Mock())
                    updated = copy.deepcopy(old_data)
                    updated.update(start=start, end=end)
                    updated.pop("reader")  # Basic timing updates can omit the reader.
                    with patch.object(self.timeline_module.Transition, "get", return_value=existing), \
                            patch.object(self.timeline_module, "get_app", return_value=types.SimpleNamespace(
                                project={"fps": {"num": 30, "den": 1}})):
                        self.timeline_module.TimelineView.update_transition_data(helper, updated)
                    existing.save.assert_called_once()
                    self.assertEqual(existing.data["duration"], end - start)
                    if kind.startswith("custom") or kind == "animated_mask":
                        for prop in ("brightness", "contrast"):
                            self.assertEqual(existing.data[prop], old_data[prop])
                    else:
                        result = openshot.Keyframe()
                        result.SetJson(json.dumps(existing.data["brightness"]))
                        self.assertEqual(result.GetValue(round(start * 30) + 1), direction)
                        self.assertAlmostEqual(result.GetValue(round((start + end) * 15) + 1), 0., places=2)
                        self.assertEqual(result.GetValue(round(end * 30) + 1), -direction)
                        self.assertEqual(existing.data["contrast"], old_data["contrast"])
                        expected = copy.deepcopy(old_data["brightness"])
                        expected["Points"][0]["co"]["X"] = round(start * 30) + 1
                        expected["Points"][-1]["co"]["X"] = round(end * 30) + 1
                        self.assertEqual(existing.data["brightness"], expected)

    def test_motion_wipe_mask_uses_high_static_contrast(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()

        with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.WIPE_IN_LEFT,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        self.assertEqual(len(clip.data["effects"]), 1)
        effect = clip.data["effects"][0]
        self.assertEqual(effect["class_name"], "Mask")
        self.assertEqual(effect["contrast"]["Points"][0]["co"]["Y"], 20.0)

    def test_motion_blur_wipe_in_produces_blur_then_mask_effects(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()

        with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_IN_LEFT,
                ["C1"],
                transaction_id="tx-blur-wipe-test",
            )

        self.assertEqual(len(clip.data["effects"]), 2)
        blur_fx, mask_fx = clip.data["effects"]
        self.assertEqual(blur_fx["class_name"], "Blur")
        self.assertEqual(blur_fx["horizontal_radius"]["Points"][0]["co"]["Y"], 50.0)
        self.assertEqual(blur_fx["horizontal_radius"]["Points"][-1]["co"]["Y"], 0.0)
        self.assertEqual(mask_fx["class_name"], "Mask")
        self.assertEqual(mask_fx["brightness"]["Points"][0]["co"]["Y"], 1.0)
        self.assertEqual(mask_fx["brightness"]["Points"][-1]["co"]["Y"], -1.0)
        self.assertEqual(mask_fx["contrast"]["Points"][0]["co"]["Y"], 10.0)

    def test_motion_blur_wipe_out_produces_blur_then_mask_effects(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()

        with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_OUT_LEFT,
                ["C1"],
                transaction_id="tx-blur-wipe-test",
            )

        self.assertEqual(len(clip.data["effects"]), 2)
        blur_fx, mask_fx = clip.data["effects"]
        self.assertEqual(blur_fx["class_name"], "Blur")
        self.assertEqual(blur_fx["horizontal_radius"]["Points"][0]["co"]["Y"], 0.0)
        self.assertEqual(blur_fx["horizontal_radius"]["Points"][-1]["co"]["Y"], 50.0)
        self.assertEqual(mask_fx["class_name"], "Mask")
        self.assertEqual(mask_fx["brightness"]["Points"][0]["co"]["Y"], -1.0)
        self.assertEqual(mask_fx["brightness"]["Points"][-1]["co"]["Y"], 1.0)
        self.assertEqual(mask_fx["contrast"]["Points"][0]["co"]["Y"], 10.0)

    def test_motion_focus_wipe_reuses_existing_blur_and_mask_effects(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        app = self.make_motion_app()

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_IN_LEFT,
                ["C1"],
                transaction_id="tx-focus-wipe-test",
            )
            first_effect_ids = [effect["id"] for effect in clip.data["effects"]]

            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_IN_TOP,
                ["C1"],
                transaction_id="tx-focus-wipe-test",
            )

        self.assertEqual(len(clip.data["effects"]), 2)
        self.assertEqual([effect["id"] for effect in clip.data["effects"]], first_effect_ids)
        blur_fx, mask_fx = clip.data["effects"]
        self.assertEqual(blur_fx["class_name"], "Blur")
        self.assertEqual(mask_fx["class_name"], "Mask")
        from windows.views.motion import MOTION_EFFECT_UI_MENU
        self.assertEqual(mask_fx["ui-menu"], MOTION_EFFECT_UI_MENU)
        self.assertEqual(
            os.path.basename(mask_fx["mask_reader"]["path"]),
            "wipe_top_to_bottom.svg",
        )

    def test_motion_focus_wipe_in_then_out_keeps_one_blur_and_one_mask(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()

        with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_IN_LEFT,
                ["C1"],
                transaction_id="tx-focus-wipe-test",
            )
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_OUT_LEFT,
                ["C1"],
                transaction_id="tx-focus-wipe-test",
            )

        self.assertEqual(len(clip.data["effects"]), 2)
        blur_fx, mask_fx = clip.data["effects"]
        self.assertEqual(blur_fx["class_name"], "Blur")
        self.assertEqual(mask_fx["class_name"], "Mask")
        self.assertEqual(
            [point["co"]["Y"] for point in blur_fx["horizontal_radius"]["Points"]],
            [50.0, 0.0, 0.0, 50.0],
        )
        self.assertEqual(
            [point["co"]["Y"] for point in mask_fx["brightness"]["Points"]],
            [1.0, -1.0, -1.0, 1.0],
        )

    def test_motion_focus_wipe_does_not_repurpose_manual_blur_or_mask_effects(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        clip.data["effects"] = [
            {
                "id": "USER_BLUR",
                "class_name": "Blur",
                "horizontal_radius": {"Points": [{"co": {"X": 1, "Y": 12.0}}]},
                "vertical_radius": {"Points": [{"co": {"X": 1, "Y": 12.0}}]},
            },
            {
                "id": "USER_MASK",
                "class_name": "Mask",
                "brightness": {"Points": [{"co": {"X": 1, "Y": 0.25}}]},
                "contrast": {"Points": [{"co": {"X": 1, "Y": 4.0}}]},
            },
        ]

        with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.FOCUS_WIPE_IN_LEFT,
                ["C1"],
                transaction_id="tx-focus-wipe-test",
            )

        self.assertEqual(len(clip.data["effects"]), 4)
        self.assertEqual(clip.data["effects"][0]["id"], "USER_BLUR")
        self.assertEqual(clip.data["effects"][1]["id"], "USER_MASK")
        self.assertNotIn("ui-menu", clip.data["effects"][0])
        self.assertNotIn("ui-menu", clip.data["effects"][1])
        self.assertEqual(clip.data["effects"][0]["horizontal_radius"]["Points"][0]["co"]["Y"], 12.0)
        self.assertEqual(clip.data["effects"][1]["brightness"]["Points"][0]["co"]["Y"], 0.25)

    def test_motion_wipe_out_circle_presets_use_visible_motion_direction(self):
        cases = (
            (self.timeline_module.MenuAnimate.WIPE_OUT_CIRCLE_EXPAND, "circle_out_to_in.svg"),
            (self.timeline_module.MenuAnimate.WIPE_OUT_CIRCLE_SHRINK, "circle_in_to_out.svg"),
            (self.timeline_module.MenuAnimate.FOCUS_WIPE_OUT_CIRCLE_EXPAND, "circle_out_to_in.svg"),
            (self.timeline_module.MenuAnimate.FOCUS_WIPE_OUT_CIRCLE_SHRINK, "circle_in_to_out.svg"),
        )

        for action, svg_filename in cases:
            with self.subTest(action=action):
                helper = self.make_motion_helper()
                clip = self.make_motion_clip()

                with patch.object(self.timeline_module, "get_app", return_value=self.make_motion_app()), \
                        patch.object(self.timeline_module.Clip, "get", return_value=clip):
                    self.timeline_module.TimelineView.Animate_Triggered(
                        helper,
                        action,
                        ["C1"],
                        transaction_id="tx-circle-wipe-test",
                    )

                mask_fx = [
                    effect for effect in clip.data["effects"]
                    if effect.get("class_name") == "Mask"
                ][0]
                self.assertEqual(
                    os.path.basename(mask_fx["mask_reader"]["path"]),
                    svg_filename,
                )
                self.assertEqual(mask_fx["brightness"]["Points"][0]["co"]["Y"], -1.0)
                self.assertEqual(mask_fx["brightness"]["Points"][-1]["co"]["Y"], 1.0)

    def test_motion_bounce_emphasis_uses_frame_relative_offsets(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None,
                generate_id=lambda: "FX1",
            ),
        )

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.BOUNCE,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        points = {
            point["co"]["X"]: point["co"]["Y"]
            for point in clip.data["location_y"]["Points"]
        }
        self.assertAlmostEqual(points[13], -0.25)
        self.assertAlmostEqual(points[14], -0.25)
        self.assertAlmostEqual(points[22], -0.125)
        self.assertAlmostEqual(points[28], -0.033333, places=6)
        self.assertAlmostEqual(points[31], 0.0)

    def test_motion_emphasis_uses_playhead_in_clip_local_frame_space(self):
        helper = self.make_motion_helper()
        helper.window.preview_thread.current_frame = 331
        clip = self.make_motion_clip()
        clip.data["position"] = 10.0
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None,
                generate_id=lambda: "FX1",
            ),
        )

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.BOUNCE,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        points = {
            point["co"]["X"]: point["co"]["Y"]
            for point in clip.data["location_y"]["Points"]
        }
        self.assertIn(31, points)
        self.assertIn(43, points)
        self.assertIn(61, points)
        self.assertNotIn(13, points)
        self.assertAlmostEqual(points[43], -0.25)
        self.assertAlmostEqual(points[61], 0.0)

    def test_motion_bounce_in_down_uses_frame_relative_rebound_offsets(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None,
                generate_id=lambda: "FX1",
            ),
        )

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.BOUNCE_IN_DOWN,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        points = {
            point["co"]["X"]: point["co"]["Y"]
            for point in clip.data["location_y"]["Points"]
        }
        self.assertAlmostEqual(points[1], -3.0)
        self.assertAlmostEqual(points[19], 0.25)
        self.assertAlmostEqual(points[24], -0.1)
        self.assertAlmostEqual(points[28], 0.05)
        self.assertAlmostEqual(points[31], 0.0)

    def test_motion_bounce_out_up_uses_frame_relative_rebound_offsets(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None,
                generate_id=lambda: "FX1",
            ),
        )

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.BOUNCE_OUT_UP,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        points = {
            point["co"]["X"]: point["co"]["Y"]
            for point in clip.data["location_y"]["Points"]
        }
        self.assertAlmostEqual(points[67], -0.125)
        self.assertAlmostEqual(points[73], 0.25)
        self.assertAlmostEqual(points[74], 0.25)
        self.assertAlmostEqual(points[91], -3.0)

    def test_motion_ken_burns_direction_sets_distinct_scale_and_location(self):
        helper = self.make_motion_helper()
        clip = self.make_motion_clip()
        clip.data["reader"] = {"width": 3840, "height": 1080}
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            project=types.SimpleNamespace(
                get=lambda key: {
                    "fps": {"num": 30, "den": 1},
                    "width": 1920,
                    "height": 1080,
                }.get(key),
                generate_id=lambda: "FX1",
            ),
        )

        with patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.timeline_module.TimelineView.Animate_Triggered(
                helper,
                self.timeline_module.MenuAnimate.KEN_BURNS_IN,
                ["C1"],
                transaction_id="tx-motion-test",
            )

        self.assertEqual(clip.data["scale"], openshot.SCALE_CROP)
        self.assertAlmostEqual(clip.data["scale_x"]["Points"][-1]["co"]["Y"], 1.22)
        self.assertAlmostEqual(clip.data["scale_y"]["Points"][-1]["co"]["Y"], 1.22)
        self.assertGreater(clip.data["location_x"]["Points"][0]["co"]["Y"], 0.0)
        self.assertLess(clip.data["location_x"]["Points"][-1]["co"]["Y"], 0.0)
        self.assertAlmostEqual(clip.data["location_y"]["Points"][-1]["co"]["Y"], 0.0)

    def test_find_missing_transition_details_returns_overlap(self):
        clip_data = {"id": "B", "layer": 1, "position": 4.0, "start": 0.0, "end": 6.0}
        existing_clip = types.SimpleNamespace(data={"id": "A", "position": 0.0, "start": 0.0, "end": 5.0})

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(self.timeline_module.Clip, "filter", return_value=[existing_clip])
            )
            stack.enter_context(
                patch.object(self.timeline_module.Transition, "filter", return_value=[])
            )
            details = self.timeline_module.TimelineView._find_missing_transition_details(
                types.SimpleNamespace(),
                clip_data,
            )

        self.assertEqual(
            details,
            {"position": 4.0, "layer": 1, "start": 0.0, "end": 1.0},
        )

    def test_find_missing_transition_details_ignores_existing_transition(self):
        clip_data = {"id": "B", "layer": 1, "position": 4.0, "start": 0.0, "end": 6.0}
        existing_clip = types.SimpleNamespace(data={"id": "A", "position": 0.0, "start": 0.0, "end": 5.0})
        existing_transition = types.SimpleNamespace(data={"position": 4.0, "start": 0.0, "end": 1.0})

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(self.timeline_module.Clip, "filter", return_value=[existing_clip])
            )
            stack.enter_context(
                patch.object(
                    self.timeline_module.Transition,
                    "filter",
                    return_value=[existing_transition],
                )
            )
            details = self.timeline_module.TimelineView._find_missing_transition_details(
                types.SimpleNamespace(),
                clip_data,
            )

        self.assertIsNone(details)

    def test_should_refresh_waveforms_true_for_clip_payload_with_audio_data(self):
        helper = self.make_helper()
        action = UpdateAction(
            type="update",
            key=["clips", {"id": "C1"}],
            values={"ui": {"audio_data": [0.1, 0.2]}},
        )

        self.assertTrue(self.timeline_module.TimelineView._should_refresh_waveforms(helper, action))

    def test_should_refresh_waveforms_checks_existing_clip_audio_when_payload_has_no_samples(self):
        helper = self.make_helper()
        action = UpdateAction(
            type="update",
            key=["clips", {"id": "C1"}],
            values={"position": 5.0},
        )
        clip = types.SimpleNamespace(data={"ui": {"audio_data": [0.5]}})

        with patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.assertTrue(self.timeline_module.TimelineView._should_refresh_waveforms(helper, action))

    def test_should_refresh_waveforms_false_for_non_clip_action(self):
        helper = self.make_helper()
        action = UpdateAction(
            type="update",
            key=["files", {"id": "F1"}],
            values={"path": "example.mp4"},
        )

        self.assertFalse(self.timeline_module.TimelineView._should_refresh_waveforms(helper, action))

    def test_should_refresh_waveforms_false_when_clip_has_no_audio_data(self):
        helper = self.make_helper()
        action = UpdateAction(
            type="update",
            key=["clips", {"id": "C1"}],
            values={"position": 5.0},
        )
        clip = types.SimpleNamespace(data={"ui": {"audio_data": []}})

        with patch.object(self.timeline_module.Clip, "get", return_value=clip):
            self.assertFalse(self.timeline_module.TimelineView._should_refresh_waveforms(helper, action))

    def test_clip_waveform_cache_token_includes_waveform_generation_token(self):
        helper = self.make_qwidget_clip_helper()
        clip = types.SimpleNamespace(
            data={"ui": {
                "audio_data": [0.1, 0.2, 0.3],
                "audio_data_format": "absolute_peak_v2",
                "waveform_token": "wf-2",
            }}
        )

        token = helper.clip_waveform_cache_token(clip)

        self.assertEqual(token, (3, 0, None, "wf-2", "absolute_peak_v2", None))

    def test_clip_waveform_cache_token_changes_when_only_rms_changes(self):
        helper = self.make_qwidget_clip_helper()
        clip = types.SimpleNamespace(data={"ui": {
            "audio_data": {"waveform_cache": "a" * 64, "count": 3},
            "audio_data_rms": {"waveform_cache": "b" * 64, "count": 3},
        }})
        before = helper.clip_waveform_cache_token(clip)
        clip.data["ui"]["audio_data_rms"]["waveform_cache"] = "c" * 64
        self.assertNotEqual(before, helper.clip_waveform_cache_token(clip))

    def test_find_missing_transition_details_ignores_tiny_overlap(self):
        clip_data = {"id": "B", "layer": 1, "position": 4.7, "start": 0.0, "end": 6.0}
        existing_clip = types.SimpleNamespace(data={"id": "A", "position": 0.0, "start": 0.0, "end": 5.0})

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(self.timeline_module.Clip, "filter", return_value=[existing_clip])
            )
            stack.enter_context(
                patch.object(self.timeline_module.Transition, "filter", return_value=[])
            )
            details = self.timeline_module.TimelineView._find_missing_transition_details(
                types.SimpleNamespace(),
                clip_data,
            )

        self.assertIsNone(details)

    def test_resolve_source_frame_uses_linear_trim_without_time_curve(self):
        clip = types.SimpleNamespace(
            data={
                "start": 2.0,
                "time": {"Points": [{"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR}]},
            }
        )

        frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=3.0,
            clip_fps=24.0,
        )

        self.assertEqual(frame, 73)

    def test_resolve_source_frame_honors_time_keyframes_for_freeze(self):
        clip = types.SimpleNamespace(
            data={
                "start": 0.0,
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 25, "Y": 25}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 49, "Y": 25}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 73, "Y": 49}, "interpolation": openshot.LINEAR},
                    ]
                },
            }
        )

        frozen_frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=1.5,
            clip_fps=24.0,
        )
        resumed_frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=2.5,
            clip_fps=24.0,
        )

        self.assertEqual(frozen_frame, 25)
        self.assertEqual(resumed_frame, 37)

    def test_resolve_source_frame_converts_project_time_curve_to_reader_frames(self):
        clip = types.SimpleNamespace(
            data={
                "start": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 52.2, "video_length": 1252},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1566}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 1567, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            }
        )

        start_frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=0.0,
            clip_fps=24.0,
            project_fps=30.0,
        )
        middle_frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=19.833333,
            clip_fps=24.0,
            project_fps=30.0,
        )
        end_frame = self.clip_paint_module.resolve_source_frame(
            clip,
            clip_time_seconds=49.583333,
            clip_fps=24.0,
            project_fps=30.0,
        )

        self.assertEqual(start_frame, 1252)
        self.assertEqual(middle_frame, 777)
        self.assertEqual(end_frame, 64)

    def test_freeze_uses_absolute_trim_end_for_right_side_split_clip(self):
        helper = self.make_time_helper()
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "position": 10.0,
                "start": 10.0,
                "end": 52.0,
                "duration": 42.0,
                "time": {"Points": [{"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR}]},
                "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}, "interpolation": openshot.LINEAR}]},
                "ui": {},
            },
        )
        app = types.SimpleNamespace(
            project=types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1} if key == "fps" else None),
            updates=types.SimpleNamespace(apply_last_action_to_history=lambda _data: None),
        )

        with patch.object(self.timeline_module.Clip, "get", return_value=clip), \
                patch.object(self.timeline_module, "get_app", return_value=app):
            self.timeline_module.TimelineView.Time_Triggered(
                helper,
                self.timeline_module.MenuTime.FREEZE,
                ["C1"],
                8,
                10.0,
            )

        self.assertEqual(clip.data["end"], 60.0)
        self.assertEqual(clip.data["duration"], 50.0)
        self.assertIn(
            {"co": {"X": 1801.0, "Y": 1561.0}, "interpolation": openshot.LINEAR},
            clip.data["time"]["Points"],
        )

    def test_clip_output_toggles_restore_keyframes_and_preserve_volume(self):
        view = self.timeline_module.TimelineView
        for property_name in ("has_video", "has_audio"):
            with self.subTest(property_name=property_name):
                curve = {"Points": [{"co": {"X": 1, "Y": -1}},
                                    {"co": {"X": 30, "Y": 1}}]}
                original = {"id": "C1", "layer": 1, property_name: curve,
                            "volume": {"Points": [{"co": {"X": 1, "Y": 0.4}}]}}
                clip = types.SimpleNamespace(id="C1", data=copy.deepcopy(original))
                helper = types.SimpleNamespace(get_uuid=lambda: "output-toggle", update_clip_data=MagicMock())
                app = types.SimpleNamespace(updates=types.SimpleNamespace(apply_last_action_to_history=MagicMock()))
                with patch.object(self.timeline_module.Clip, "get", return_value=clip),                         patch.object(self.timeline_module.Track, "get", return_value=None),                         patch.object(self.timeline_module, "get_app", return_value=app):
                    view._set_clip_output_disabled(helper, ["C1"], property_name, True)
                    self.assertTrue(view._clip_output_disabled(clip.data, property_name))
                    # Project serialization retains the previous enable curve.
                    clip.data = json.loads(json.dumps(clip.data))
                    view._set_clip_output_disabled(helper, ["C1"], property_name, False)
                self.assertEqual(clip.data, original)
                self.assertEqual(helper.update_clip_data.call_count, 2)
                self.assertEqual(app.updates.apply_last_action_to_history.call_args.args[0][property_name],
                                 json.loads(openshot.Keyframe(0).Json()))

    def test_clip_output_toggle_skips_locked_and_missing_clips(self):
        clip = types.SimpleNamespace(id="C1", data={"id": "C1", "layer": 1})
        helper = types.SimpleNamespace(get_uuid=lambda: "output-toggle", update_clip_data=MagicMock())
        with patch.object(self.timeline_module.Clip, "get", side_effect=[None, clip]),                 patch.object(self.timeline_module.Track, "get", return_value=types.SimpleNamespace(data={"lock": True})):
            self.timeline_module.TimelineView._set_clip_output_disabled(helper, ["missing", "C1"], "has_audio", True)
        helper.update_clip_data.assert_not_called()
        self.assertEqual(clip.data, {"id": "C1", "layer": 1})

    def test_volume_triggered_refreshes_waveforms_for_visible_waveform_clips(self):
        helper = self.make_time_helper()
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "start": 0.0,
                "end": 4.0,
                "duration": 4.0,
                "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}, "interpolation": openshot.LINEAR}]},
                "ui": {"audio_data": [0.1, 0.2, 0.3]},
            },
        )
        app = types.SimpleNamespace(
            project={"fps": {"num": 24, "den": 1}},
            updates=types.SimpleNamespace(transaction_id=None),
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            self.timeline_module.TimelineView.Volume_Triggered(
                helper,
                self.timeline_module.MenuVolume.LEVEL,
                [clip.id],
                "Entire Clip",
                75,
                transaction_id="tx-vol-1",
            )

        self.assertIn(
            {"waveform_refresh": [clip.id], "transaction_id": "tx-vol-1"},
            helper.updated,
        )

    def test_fast_fade_in_out_keeps_four_keyframes_on_four_second_clip(self):
        helper = self.make_time_helper()
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "start": 0.0,
                "end": 4.0,
                "duration": 4.0,
                "reader": {"has_video": True, "has_audio": False},
                "alpha": {"Points": [
                    {"co": {"X": 1, "Y": 1.0}, "interpolation": openshot.LINEAR}
                ]},
                "volume": {"Points": [
                    {"co": {"X": 1, "Y": 1.0}, "interpolation": openshot.LINEAR}
                ]},
                "ui": {},
            },
        )
        app = types.SimpleNamespace(
            project=types.SimpleNamespace(
                get=lambda key: {"num": 30, "den": 1} if key == "fps" else None),
            updates=types.SimpleNamespace(transaction_id=None),
        )

        with patch.object(self.timeline_module.Clip, "get", return_value=clip), \
                patch.object(self.timeline_module, "get_app", return_value=app):
            self.timeline_module.TimelineView.Fade_Triggered(
                helper,
                self.timeline_module.MenuFade.IN_OUT_FAST,
                [clip.id],
            )

        points = clip.data["alpha"]["Points"]
        self.assertEqual([point["co"]["X"] for point in points], [1.0, 31.0, 91.0, 121.0])
        self.assertEqual([point["co"]["Y"] for point in points], [0.0, 1.0, 1.0, 0.0])

    def test_fade_out_keyframe_immediately_snaps_to_neighbor_under_playhead(self):
        import json
        from classes.query import Clip
        from windows.views.timeline_backend.snap import SnapHelper

        clip = Clip()
        clip.id = "faded"
        clip.data = {
            "id": clip.id, "position": 2.0, "start": 1.0, "end": 6.0,
            "duration": 5.0, "layer": 1,
            "reader": {"has_video": True, "has_audio": True},
            "alpha": json.loads(openshot.Keyframe(1.0).Json()),
            "volume": json.loads(openshot.Keyframe(1.0).Json()),
        }
        fade = self.make_time_helper()
        app = types.SimpleNamespace(
            project=types.SimpleNamespace(get=lambda key:
                {"num": 30, "den": 1} if key == "fps" else 20.0),
            updates=types.SimpleNamespace(transaction_id=None),
        )
        with patch.object(self.timeline_module.Clip, "get", return_value=clip), \
                patch.object(self.timeline_module, "get_app", return_value=app):
            self.timeline_module.TimelineView.Fade_Triggered(
                fade, self.timeline_module.MenuFade.OUT_FAST, [clip.id], "End of Clip")
        self.assertEqual(len(fade.updated), 1)

        class DragHelper(self.qwidget_keyframe_module.KeyframeMixin):
            # Keep the real marker construction, snap target collection, and
            # drag movement; only rendering/selection side effects are omitted.
            def _ensure_keyframe_markers(self):
                pass

            def _selected_effect_ids(self):
                return set()

            def _panel_select_points_for_clip_marker(self, marker):
                pass

            def _fix_cursor(self, cursor):
                pass

            def _panel_preview_marker(self, *args, **kwargs):
                pass

            def _seek_to_marker_frame(self, *args, **kwargs):
                pass

            def update(self):
                pass

            def _snap_time(self, seconds):
                return round(seconds * self.fps_float) / self.fps_float

        drag = DragHelper()
        drag.pixels_per_second = 100.0
        drag.fps_float = 30.0
        drag.track_name_width = 100.0
        drag.current_frame = 151  # Playhead at the other clip's left edge (5s).
        drag.scrollbar_position = [0.0, 1.0, 1200.0, 1200.0]
        drag.enable_snapping = True
        drag._pending_clip_overrides = {}
        drag._snap_keyframe_seconds = []
        drag._dragging_panel_keyframes = None
        drag._press_hit = "keyframe"
        drag.cursors = {}
        drag.win = types.SimpleNamespace(selected_clips=[clip.id])
        drag.keyframe_painter = types.SimpleNamespace(size=10, fill=QColor("red"))
        clip_rect = QRectF(300, 0, 500, 50)
        neighbor = types.SimpleNamespace(id="neighbor")
        geometry = types.SimpleNamespace(
            ensure=lambda: None, marker_rects=[],
            iter_clips=lambda **kwargs: [(clip_rect, clip, True),
                                        (QRectF(600, 60, 300, 50), neighbor, False)],
            iter_transitions=lambda **kwargs: [],
        )
        drag.snap = SnapHelper(drag, geometry)
        drag._keyframe_markers = drag._build_clip_keyframes(
            clip_rect, clip, {"h_offset": 0.0, "v_offset": 0.0})
        drag._press_keyframe = next(marker for marker in drag._keyframe_markers if marker["frame"] == 151)
        with patch.object(drag.snap, "_project_duration", return_value=20.0):
            drag._startKeyframeDrag()
        drag._keyframeMove(types.SimpleNamespace(pos=lambda: QPointF(608, 49)))
        self.assertEqual(drag._dragging_keyframe["pending_seconds"], 3.0)
        self.assertEqual(drag._dragging_keyframe["pending_frame"], 121)

    def test_keyframe_snapping_excludes_playhead_without_losing_coincident_targets(self):
        from windows.views.timeline_backend.snap import SnapHelper

        widget = types.SimpleNamespace(
            track_name_width=100.0, pixels_per_second=100.0, fps_float=300.0,
            current_frame=1, scrollbar_position=[0.0, 1.0, 2400.0, 2400.0],
            _snap_keyframe_seconds=[15.0],
        )
        geometry = types.SimpleNamespace(
            ensure=lambda: None,
            iter_clips=lambda **kwargs: [(QRectF(300, 0, 500, 50), types.SimpleNamespace(id="C1"), False)],
            iter_transitions=lambda **kwargs: [(QRectF(1000, 60, 200, 50), types.SimpleNamespace(id="T1"), False)],
            marker_rects=[{"line_rect": QRectF(1400, 0, 1, 100)}],
        )
        snap = SnapHelper(widget, geometry)
        static_targets = {0.0, 2.0, 7.0, 9.0, 11.0, 13.0, 15.0, 20.0}

        def seconds(entries):
            return {entry["seconds"] if isinstance(entry, dict) else entry for entry in entries}

        with patch.object(snap, "_project_duration", return_value=20.0):
            # Test each target, empty space, and a playhead within the former
            # half-pixel rejection distance of another clip's boundary.
            for playhead in sorted(static_targets | {17.0, 2.0 + 1.0 / 300.0}):
                with self.subTest(playhead=playhead):
                    widget.current_frame = round(playhead * widget.fps_float) + 1
                    self.assertEqual(seconds(snap.keyframe_snap_seconds(include_playhead=False)), static_targets)
                    with_playhead = seconds(snap.keyframe_snap_seconds())
                    self.assertTrue(static_targets.issubset(with_playhead))
                    self.assertTrue(any(abs(target - playhead) < 1e-9 for target in with_playhead))

    def test_finalize_keyframe_drag_refreshes_waveform_for_volume_curve_changes(self):
        helper = self.make_finalize_keyframe_helper()
        original = {
            "id": "C1",
            "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}}]},
            "ui": {"audio_data": [0.1, 0.2]},
        }
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "volume": {"Points": [{"co": {"X": 10, "Y": 1.0}}]},
                "ui": {"audio_data": [0.1, 0.2]},
            },
            save=lambda: None,
        )
        helper.keyframe_drag_original["C1"] = copy.deepcopy(original)
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(
                transaction_id=None,
                ignore_history=False,
                apply_last_action_to_history=lambda *_args, **_kwargs: None,
            )
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            self.timeline_module.TimelineView.FinalizeKeyframeDrag(helper, "clip", "C1")

        self.assertIn(
            {"waveform_refresh": ["C1"], "transaction_id": "tx-kf-1"},
            helper.updated,
        )

    def test_finalize_keyframe_drag_does_not_refresh_waveform_for_non_volume_changes(self):
        helper = self.make_finalize_keyframe_helper()
        original = {
            "id": "C1",
            "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}}]},
            "alpha": {"Points": [{"co": {"X": 1, "Y": 1.0}}]},
            "ui": {"audio_data": [0.1, 0.2]},
        }
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "volume": {"Points": [{"co": {"X": 1, "Y": 1.0}}]},
                "alpha": {"Points": [{"co": {"X": 10, "Y": 1.0}}]},
                "ui": {"audio_data": [0.1, 0.2]},
            },
            save=lambda: None,
        )
        helper.keyframe_drag_original["C1"] = copy.deepcopy(original)
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(
                transaction_id=None,
                ignore_history=False,
                apply_last_action_to_history=lambda *_args, **_kwargs: None,
            )
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            self.timeline_module.TimelineView.FinalizeKeyframeDrag(helper, "clip", "C1")

        self.assertEqual(helper.updated, [])

    def test_keyframe_seek_preserves_properties_visibility(self):
        window = types.SimpleNamespace(SeekSignal=MagicMock(), actionProperties=MagicMock())
        helper = types.SimpleNamespace(window=window)
        self.timeline_module.TimelineView.SeekToKeyframe(helper, 73)
        window.SeekSignal.emit.assert_called_once_with(73, True)
        window.actionProperties.trigger.assert_not_called()

    def test_timeline_selection_does_not_open_properties(self):
        for kind in ("clip", "transition", "effect"):
            with self.subTest(kind=kind):
                window = types.SimpleNamespace(SelectionAdded=MagicMock(), actionProperties=MagicMock())
                self.timeline_module.TimelineView.addSelection(
                    types.SimpleNamespace(window=window), "item1", kind, True)
                window.SelectionAdded.emit.assert_called_once_with("item1", kind, True)
                window.actionProperties.trigger.assert_not_called()

    def test_double_click_timeline_margin_fits_last_content_edge(self):
        mixin = self.qwidget_clip_module.ClipInteractionMixin
        for edge in (20.0, 50.0, 0.0):
            with self.subTest(edge=edge):
                helper = types.SimpleNamespace(
                    enable_razor=False, cursors={}, fps_float=30.0,
                    pixels_per_second=10.0, zoom_factor=10.0,
                    _project_resize_timer=MagicMock(),
                    _current_project_duration=lambda: 100.0,
                    _furthest_timeline_edge=lambda: edge,
                    _is_view_right_aligned=lambda: True,
                    _fix_cursor=MagicMock(), _release_cursor=MagicMock(),
                    _snap_time=lambda value: round(value * 30) / 30,
                    _is_timeline_content_pos=lambda pos: True,
                    _emit_zoom_signals=MagicMock(),
                    scrollbar_position=[0, 1, 1000, 1000],
                    geometry=types.SimpleNamespace(ensure=lambda: None,
                        timeline_handle_rect=lambda: QRectF(990, 40, 10, 400)),
                    win=types.SimpleNamespace(timeline=types.SimpleNamespace(resizeTimeline=MagicMock())),
                )
                helper._set_project_duration_override = lambda value: setattr(
                    helper, "_project_duration_override", value)
                helper._startProjectResize = lambda: mixin._startProjectResize(helper)
                helper._finishProjectResize = lambda: mixin._finishProjectResize(helper)
                event = types.SimpleNamespace(button=lambda: Qt.LeftButton,
                    position=lambda: QPointF(995, 100), accept=MagicMock())
                self.qwidget_base_module.TimelineWidgetBase.mouseDoubleClickEvent(helper, event)
                helper.win.timeline.resizeTimeline.assert_called_once_with(max(edge, 1 / 30))
                self.assertIsNone(helper._project_duration_override)
                helper._project_resize_timer.stop.assert_called_once()
                event.accept.assert_called_once()

    def test_double_click_opens_properties_on_padded_icon_hits(self):
        for target in ("clip-keyframe", "panel-keyframe", "effect", "clip"):
            with self.subTest(target=target):
                pos = QPointF(50, 50)
                helper = types.SimpleNamespace(
                    enable_razor=False, track_name_width=0,
                    geometry=types.SimpleNamespace(
                        ensure=lambda: None,
                        timeline_handle_rect=lambda: QRectF(),
                        iter_items=lambda **_kwargs: [(QRectF(40, 40, 20, 20), None, False, "clip")]
                        if target == "clip" else []),
                    _is_timeline_content_pos=lambda _pos: True,
                    _get_keyframe_at=lambda _pos: {"frame": 25} if target == "clip-keyframe" else None,
                    _panel_marker_at=lambda _pos: {"point": {"frame": 25}} if target == "panel-keyframe" else None,
                    _effect_icon_at=lambda _pos: {"effect_id": "E1"} if target == "effect" else None,
                    win=types.SimpleNamespace(actionProperties=MagicMock()))
                event = types.SimpleNamespace(button=lambda: Qt.LeftButton, pos=lambda: pos,
                                              position=lambda: pos, accept=MagicMock())
                self.qwidget_base_module.TimelineWidgetBase.mouseDoubleClickEvent(helper, event)
                helper.win.actionProperties.trigger.assert_called_once_with()
                event.accept.assert_called_once_with()

    def test_keyframe_drag_preserves_padded_grab_offset(self):
        for kind in ("clip", "transition"):
            for offset in (-10.0, 0.0, 10.0):
                for modern_event in (False, True):
                    with self.subTest(kind=kind, offset=offset, modern_event=modern_event):
                        helper = self.make_qwidget_keyframe_drag_helper()
                        # A trimmed item, away from the timeline origin.
                        marker = dict(helper._dragging_keyframe["marker"],
                                      type=kind, frame=73, display_seconds=1.0,
                                      clip_start=2.0, clip_end=12.0,
                                      clip_rect=QRectF(100, 0, 240, 12))
                        helper._press_hit = "keyframe"
                        helper._press_keyframe = marker
                        helper.cursors = {}
                        helper._fix_cursor = lambda *_args: None
                        helper._panel_select_points_for_clip_marker = lambda *_args: None
                        helper._compute_keyframe_snap_targets = lambda *_args: []
                        event_key = "position" if modern_event else "pos"
                        helper._last_event = types.SimpleNamespace(**{
                            event_key: lambda: QPointF(124 + offset, 0)})
                        mixin = self.qwidget_keyframe_module.KeyframeMixin
                        mixin._startKeyframeDrag(helper)
                        for movement in (0, 1, -1, 12):
                            event = types.SimpleNamespace(**{
                                event_key: lambda: QPointF(124 + offset + movement, 0)})
                            mixin._keyframeMove(helper, event)
                            self.assertEqual(helper._dragging_keyframe["pending_frame"], 73 + movement)
                            self.assertAlmostEqual(helper._dragging_keyframe["pending_seconds"],
                                                   1.0 + movement / 24.0)

    def test_panel_keyframe_drag_preserves_group_grab_offset(self):
        for offset in (-8.0, 0.0, 8.0):
            with self.subTest(offset=offset):
                helper = self.make_qwidget_panel_keyframe_drag_helper()
                points = [{"frame": 25, "seconds": 1.0}, {"frame": 49, "seconds": 2.0}]
                prop = {"key": "alpha", "points": points}
                context = {"position": 0.0, "clip_start": 0.0}
                helper._panel_selected_keyframes = {1: {"alpha": {25, 49}}}
                helper.normalize_track_number = lambda track: track
                helper._panel_lane_padding = lambda: 0
                helper._panel_property_context = lambda *_args: context
                helper._panel_context_signature = lambda *_args: "clip:C1"
                helper._panel_selection_frames = lambda selector: selector
                helper._panel_selection_context = lambda *_args: None
                helper._iter_panel_lanes = lambda: []
                helper._panel_resolve_owner = lambda *_args, **_kwargs: {}
                helper._panel_compute_snap_targets = lambda *_args: []
                helper._panel_seconds_to_x = lambda seconds: 100 + seconds * 24
                helper._panel_x_to_seconds = lambda x: (x - 100) / 24
                helper.cursors = {}
                helper._fix_cursor = lambda *_args: None
                helper._last_event = types.SimpleNamespace(pos=lambda: QPointF(148 + offset, 0))
                mixin = self.qwidget_keyframe_panel_module.KeyframePanelMixin
                # Grab the second selected point; all points retain their spacing.
                mixin._start_panel_keyframe_drag(helper, {
                    "point": points[1], "property": prop, "track": 1,
                    "context": context, "lane_rect": QRectF(100, 0, 240, 20)})
                for movement in (0, 1, -1, 12):
                    mixin._panel_keyframe_move(helper, types.SimpleNamespace(
                        pos=lambda: QPointF(148 + offset + movement, 0)))
                    entries = helper._dragging_panel_keyframes["entries"]
                    self.assertEqual([entry["pending_frame"] for entry in entries],
                                     [25 + movement, 49 + movement])

    def test_qwidget_keyframe_move_keeps_drag_preview_local_until_release(self):
        helper = self.make_qwidget_keyframe_drag_helper()
        event = types.SimpleNamespace(pos=lambda: QPointF(120.0, 0.0))

        self.qwidget_keyframe_module.KeyframeMixin._keyframeMove(helper, event)

        self.assertEqual(helper.begin_calls, 0)
        self.assertEqual(helper.apply_calls, [])
        self.assertTrue(helper.panel_preview_calls)
        self.assertEqual(helper.seek_calls, [(121, False)])
        self.assertTrue(helper._dragging_keyframe["moved"])
        self.assertTrue(helper._keyframes_dirty)
        self.assertEqual(helper.update_calls, 1)

    def test_qwidget_keyframe_finish_commits_once_after_preview_drag(self):
        helper = self.make_qwidget_keyframe_drag_helper()
        helper._dragging_keyframe["pending_frame"] = 121
        helper._dragging_keyframe["pending_seconds"] = 5.0
        helper._dragging_keyframe["moved"] = True

        self.qwidget_keyframe_module.KeyframeMixin._finishKeyframeDrag(helper)

        self.assertEqual(helper.begin_calls, 1)
        self.assertEqual(helper.apply_calls, [(False, True)])
        self.assertEqual(helper.finalize_calls, [("clip", "C1")])
        self.assertEqual(helper.seek_calls, [(121, True)])
        self.assertIsNone(helper._dragging_keyframe)
        self.assertFalse(helper.mouse_dragging)
        self.assertEqual(helper.release_calls, 1)

    def test_qwidget_transition_keyframe_base_position_uses_pending_override(self):
        helper = self.make_qwidget_keyframe_position_helper()
        transition = types.SimpleNamespace(
            id="T1",
            data={"id": "T1", "position": 4.0, "start": 0.0, "end": 1.0},
        )
        helper._pending_transition_overrides["T1"] = {"position": 6.5}

        with patch.object(self.qwidget_keyframe_module, "Transition", type(transition)):
            position = self.qwidget_keyframe_module.KeyframeMixin._keyframe_base_position(
                helper,
                {"transition": transition},
            )

        self.assertEqual(position, 6.5)

    def test_qwidget_finish_clip_drag_single_transition_keeps_auto_direction(self):
        helper = self.make_qwidget_finish_drag_helper()

        class DummyTransition:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        transition = DummyTransition(
            "T1",
            {
                "id": "T1",
                "position": 4.0,
                "layer": 1,
                "start": 0.0,
                "end": 1.0,
                "reader": {"has_single_image": True},
            },
        )
        helper.dragging_items = [transition]

        with patch.object(self.qwidget_clip_module, "Transition", DummyTransition):
            self.qwidget_clip_module.ClipInteractionMixin._finishClipDrag(helper)

        self.assertEqual(helper.clip_updates, [])
        self.assertEqual(len(helper.transition_updates), 1)
        transition_payload, transition_kwargs = helper.transition_updates[0]
        self.assertTrue(transition_payload["_auto_direction"])
        self.assertEqual(transition_kwargs["transaction_id"], "drag-tx-1")

    def test_qwidget_finish_clip_drag_multi_selection_preserves_transition_direction(self):
        helper = self.make_qwidget_finish_drag_helper()

        class DummyClip:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        class DummyTransition:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip = DummyClip(
            "C1",
            {"id": "C1", "position": 4.0, "layer": 1, "start": 0.0, "end": 5.0},
        )
        transition = DummyTransition(
            "T1",
            {
                "id": "T1",
                "position": 8.0,
                "layer": 1,
                "start": 0.0,
                "end": 1.0,
                "reader": {"has_single_image": True},
            },
        )
        helper.dragging_items = [transition, clip]

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.qwidget_clip_module, "Clip", DummyClip))
            stack.enter_context(patch.object(self.qwidget_clip_module, "Transition", DummyTransition))
            self.qwidget_clip_module.ClipInteractionMixin._finishClipDrag(helper)

        self.assertEqual(len(helper.clip_updates), 1)
        self.assertEqual(len(helper.transition_updates), 1)
        clip_payload, _clip_kwargs = helper.clip_updates[0]
        transition_payload, _transition_kwargs = helper.transition_updates[0]
        self.assertEqual(clip_payload["id"], "C1")
        self.assertEqual(transition_payload["id"], "T1")
        self.assertNotIn("_auto_transition", clip_payload)
        self.assertNotIn("_auto_direction", transition_payload)

    def test_playback_follows_playhead_across_multiple_viewports(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin

        widget = types.SimpleNamespace(
            dragging_playhead=False, mouse_dragging=False, current_frame=1,
            fps_float=10, pixels_per_second=10, scrollbar_position=[0, 0.1, 1000, 100],
            h_scroll_offset=0, _is_playing=lambda: True, update=MagicMock(),
        )
        centers = []

        def center():
            x = (widget.current_frame - 1) / widget.fps_float * widget.pixels_per_second
            widget.h_scroll_offset = x - widget.scrollbar_position[3] / 2
            centers.append(widget.current_frame)

        widget.centerOnPlayhead = center
        for frame in (1, 100, 101, 150, 151, 200, 201):
            PlayheadMixin.update_playhead_pos(widget, frame)
        self.assertEqual(centers, [101, 151, 201])

    def test_manual_scroll_gestures_block_all_playback_centering_paths(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin

        for flag in ("_middle_panning", "scroll_bar_dragging", "v_scroll_bar_dragging"):
            with self.subTest(gesture=flag):
                widget = types.SimpleNamespace(
                    win=types.SimpleNamespace(), dragging_playhead=False, mouse_dragging=False,
                    current_frame=1, fps_float=10, pixels_per_second=10,
                    scrollbar_position=[.3, .4, 1000, 100], h_scroll_offset=300,
                    _is_playing=lambda: True, update=MagicMock(),
                    _center_on_seconds=MagicMock(return_value=False), centerOnPlayhead=MagicMock())
                setattr(widget, flag, True)
                PlayheadMixin.centerOnPlayhead(widget)
                widget._center_on_seconds.assert_not_called()
                PlayheadMixin.update_playhead_pos(widget, 2)
                self.assertEqual(widget.current_frame, 2)
                widget.centerOnPlayhead.assert_not_called()
                setattr(widget, flag, False)
                PlayheadMixin.update_playhead_pos(widget, 3)
                widget.centerOnPlayhead.assert_called_once_with()

    def test_middle_pan_keeps_selected_viewport_after_release(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin

        helper = types.SimpleNamespace(
            _middle_panning=True, mouse_dragging=True,
            scrollbar_position=[.3, .4, 1000, 100], _middle_pan_scroll_start=[0, .1, 1000, 100],
            _is_playing=lambda: True, _release_cursor=MagicMock())
        helper.hold_playhead_follow_until_visible = lambda: PlayheadMixin.hold_playhead_follow_until_visible(helper)
        self.qwidget_base_module.TimelineWidgetBase._finishMiddlePan(helper)
        self.assertFalse(helper._middle_panning)
        self.assertFalse(helper.mouse_dragging)
        self.assertTrue(helper._playhead_follow_held)
        helper.hold_playhead_follow_until_visible = MagicMock()
        helper._middle_panning = True
        helper._middle_pan_scroll_start = list(helper.scrollbar_position)
        self.qwidget_base_module.TimelineWidgetBase._finishMiddlePan(helper)
        helper.hold_playhead_follow_until_visible.assert_not_called()

    def test_center_signal_does_not_move_view_while_slider_is_held(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin

        slider = types.SimpleNamespace(mouse_pressed=True, mouse_dragging=True)
        widget = types.SimpleNamespace(
            win=types.SimpleNamespace(sliderZoomWidget=slider), fps_float=30,
            current_frame=3001, scrollbar_position=[0.1, 0.2, 1000, 100],
            _center_on_seconds=MagicMock(return_value=False),
        )
        PlayheadMixin.centerOnPlayhead(widget)
        widget._center_on_seconds.assert_not_called()
        slider.mouse_pressed = slider.mouse_dragging = False
        PlayheadMixin.centerOnPlayhead(widget)
        widget._center_on_seconds.assert_called_once()

    def test_playback_respects_zoom_slider_gesture_and_selected_viewport(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin

        slider = types.SimpleNamespace(mouse_pressed=True)
        widget = types.SimpleNamespace(
            win=types.SimpleNamespace(sliderZoomWidget=slider),
            dragging_playhead=False, mouse_dragging=False, current_frame=1,
            fps_float=10, pixels_per_second=10, scrollbar_position=[0.3, 0.4, 1000, 100],
            h_scroll_offset=300, _is_playing=lambda: True, update=MagicMock(),
            centerOnPlayhead=MagicMock(),
        )

        PlayheadMixin.update_playhead_pos(widget, 2)
        self.assertEqual(widget.current_frame, 2)
        widget.update.assert_called_once_with()
        widget.centerOnPlayhead.assert_not_called()

        PlayheadMixin.hold_playhead_follow_until_visible(widget)
        slider.mouse_pressed = False
        PlayheadMixin.update_playhead_pos(widget, 3)
        PlayheadMixin.update_playhead_pos(widget, 301)
        widget.centerOnPlayhead.assert_not_called()

        PlayheadMixin.update_playhead_pos(widget, 401)
        widget.centerOnPlayhead.assert_called_once_with()

        widget.centerOnPlayhead.reset_mock()
        PlayheadMixin.hold_playhead_follow_until_visible(widget)
        PlayheadMixin.handle_play(widget)
        PlayheadMixin.update_playhead_pos(widget, 402)
        widget.centerOnPlayhead.assert_called_once_with()

    def test_clip_drag_mouse_signal_converts_event_to_coordinates(self):
        helper = self.make_qwidget_drag_move_helper()
        helper._dragMove = MagicMock()
        position = QPointF(210.5, 68.0)
        event = types.SimpleNamespace(position=lambda: position, modifiers=lambda: Qt.ShiftModifier)

        helper._drag_mouse_move(event)

        helper._dragMove.assert_called_once_with(position, Qt.ShiftModifier)

    def test_clip_drag_edge_timer_scrolls_without_another_mouse_event(self):
        helper = self.make_qwidget_drag_move_helper()
        helper._drag_pointer = (QPointF(399, 0), Qt.NoModifier)
        helper._drag_scroll_delta = 10
        helper.scrollbar_position = [0, 0.4, 1000, 400]
        helper._dragMove = MagicMock()
        helper.win = types.SimpleNamespace(TimelineScrolled=MagicMock())

        def set_scroll_left(left):
            helper.scrollbar_position[0] = left
            helper.h_scroll_offset = left * 1000

        helper.set_scroll_left = set_scroll_left
        helper._scroll_clip_drag()
        helper._scroll_clip_drag()
        self.assertEqual(helper.h_scroll_offset, 20)
        self.assertEqual(helper._dragMove.call_count, 2)

    def test_qwidget_drag_move_preserves_shared_edge_alignment_for_off_frame_selection(self):
        helper = self.make_qwidget_drag_move_helper()

        clip_a = types.SimpleNamespace(
            id="A",
            data={"id": "A", "position": 0.01, "layer": 1, "start": 0.0, "end": 0.59},
        )
        clip_b = types.SimpleNamespace(
            id="B",
            data={"id": "B", "position": 0.49, "layer": 1, "start": 0.0, "end": 0.11},
        )
        helper.dragging_items = [clip_a, clip_b]
        helper._drag_initial = {
            "A": {"position": 0.01, "index": 0, "position_frames": 0},
            "B": {"position": 0.49, "index": 0, "position_frames": 12},
        }
        helper.drag_bbox = QRectF(clip_a.data["position"] * 24.0, 0.0, 0.59 * 24.0, 10.0)
        helper._last_event = types.SimpleNamespace(
            pos=lambda: QPointF(helper.drag_bbox.x() + 1.0, 0.0),
            modifiers=lambda: Qt.NoModifier,
        )

        initial_right_a = clip_a.data["position"] + (clip_a.data["end"] - clip_a.data["start"])
        initial_right_b = clip_b.data["position"] + (clip_b.data["end"] - clip_b.data["start"])
        self.assertAlmostEqual(initial_right_a, initial_right_b)

        self.qwidget_clip_module.ClipInteractionMixin._dragMove(helper)

        moved_right_a = clip_a.data["position"] + (clip_a.data["end"] - clip_a.data["start"])
        moved_right_b = clip_b.data["position"] + (clip_b.data["end"] - clip_b.data["start"])
        self.assertAlmostEqual(moved_right_a, moved_right_b)
        self.assertAlmostEqual(moved_right_a - initial_right_a, 1.0 / 24.0)

    def test_qwidget_cursor_uses_razor_cursor_for_items_when_enabled(self):
        helper = self.make_qwidget_cursor_helper()
        helper.enable_razor = True
        helper.track_name_width = 0
        helper._razor_in_track_area = lambda pos: True
        helper._razor_target_at = lambda pos: {"frame": 1}
        helper.geometry.items = [(QRectF(0.0, 0.0, 100.0, 20.0), object(), False, "clip")]

        self.qwidget_base_module.TimelineWidgetBase._updateCursor(helper, QPointF(10.0, 10.0))

        self.assertIs(helper.cursor_value, helper.cursors["razor"])
        self.assertFalse(helper.unset_cursor_called)

    def test_qwidget_razor_cursor_uses_scissors_hotspot(self):
        helper = types.SimpleNamespace(devicePixelRatioF=lambda: 1.0)

        cursor = self.qwidget_base_module.TimelineWidgetBase._load_razor_cursor(helper)

        self.assertIsInstance(cursor, QCursor)
        self.assertEqual(cursor.hotSpot().x(), 7)
        self.assertEqual(cursor.hotSpot().y(), 4)
        self.assertEqual(cursor.pixmap().height(), 24)

    def test_razor_cut_uses_preview_modifiers_instead_of_stale_global_state(self):
        calls = []
        helper = types.SimpleNamespace(Slice_Triggered=lambda *args: calls.append(args))
        for modifiers, expected in (
            (Qt.NoModifier, self.timeline_module.MenuSlice.KEEP_BOTH),
            (Qt.ShiftModifier, self.timeline_module.MenuSlice.KEEP_LEFT),
            (Qt.ControlModifier, self.timeline_module.MenuSlice.KEEP_RIGHT),
        ):
            with patch.object(QApplication, "keyboardModifiers", return_value=Qt.ShiftModifier), \
                    patch.object(self.timeline_module.QTimer, "singleShot", side_effect=lambda delay, fn: fn()):
                self.timeline_module.TimelineView.RazorSliceAtCursor(
                    helper, "C1", "", 3.0, modifiers
                )
            self.assertEqual(calls[-1], (expected, ["C1"], [], 3.0, False))

    def test_razor_alt_dispatches_existing_ripple_slice_for_clips_and_transitions(self):
        calls = []
        helper = types.SimpleNamespace(Slice_Triggered=lambda *args: calls.append(args))
        for clip_id, transition_id in (("C1", ""), ("", "T1")):
            for modifier, mode in ((Qt.ShiftModifier, self.timeline_module.MenuSlice.KEEP_LEFT),
                                   (Qt.ControlModifier, self.timeline_module.MenuSlice.KEEP_RIGHT)):
                with patch.object(self.timeline_module.QTimer, "singleShot", side_effect=lambda delay, fn: fn()):
                    self.timeline_module.TimelineView.RazorSliceAtCursor(
                        helper, clip_id, transition_id, 3.0, modifier | Qt.AltModifier
                    )
                self.assertEqual(calls[-1], (
                    mode, [clip_id] if clip_id else [], [transition_id] if transition_id else [], 3.0, True
                ))

    def test_razor_source_preview_reuses_trim_mapping_without_emitting_normal_seek(self):
        requests = []
        mapping = []
        curve = types.SimpleNamespace(
            GetCount=lambda: 2,
            GetValue=lambda frame: mapping.append(frame) or 480.0,
        )
        window = types.SimpleNamespace(
            timeline_sync=types.SimpleNamespace(timeline=types.SimpleNamespace(
                GetClip=lambda clip_id: types.SimpleNamespace(time=curve))),
            preview_thread=types.SimpleNamespace(
                queue_razor_preview=lambda *args: requests.append(args) or True),
        )
        helper = types.SimpleNamespace(window=window)
        helper._clip_preview_source = types.MethodType(self.timeline_module.TimelineView._clip_preview_source, helper)
        clip = types.SimpleNamespace(data={"file_id": "F1", "reader": {}})
        file = types.SimpleNamespace(absolute_path=lambda: "/media/hidden-lower.mp4")
        with patch.object(self.timeline_module.Clip, "get", return_value=clip), \
                patch.object(self.timeline_module.File, "get", return_value=file):
            accepted = self.timeline_module.TimelineView.PreviewRazorFrame(helper, "C1", 241, 61)
        self.assertTrue(accepted)
        self.assertEqual(mapping, [241])
        self.assertEqual(requests, [(480, 61, "/media/hidden-lower.mp4", False)])

    def test_trim_and_razor_prefer_available_optimized_media_without_changing_timing(self):
        with tempfile.TemporaryDirectory() as root:
            original_path = os.path.join(root, "original.mp4")
            optimized_path = os.path.join(root, "optimized.mp4")
            with open(optimized_path, "wb") as stream:
                stream.write(b"path-selection fixture")
            clip = types.SimpleNamespace(data={
                "file_id": "F1", "reader": {"path": original_path}, "start": 2.0})
            file = types.SimpleNamespace(id="F1", data={"path": original_path},
                                         absolute_path=lambda: original_path)
            original_clip = copy.deepcopy(clip.data)
            razor_requests, trim_requests = [], []
            curve = types.SimpleNamespace(GetCount=lambda: 2, GetValue=lambda frame: 480.0)
            window = types.SimpleNamespace(
                timeline_sync=types.SimpleNamespace(timeline=types.SimpleNamespace(
                    GetClip=lambda clip_id: types.SimpleNamespace(time=curve))),
                SpeedSignal=types.SimpleNamespace(emit=lambda speed: None),
                preview_thread=types.SimpleNamespace(
                    queue_razor_preview=lambda *args: razor_requests.append(args) or True,
                    queue_source_preview=lambda *args: trim_requests.append(args)),
            )
            helper = types.SimpleNamespace(window=window, current_frame=61)
            helper._clip_preview_source = types.MethodType(
                self.timeline_module.TimelineView._clip_preview_source, helper)
            cases = (
                ({"path": optimized_path}, optimized_path),
                ({"path": optimized_path, "missing": True}, original_path),
                ({"path": os.path.join(root, "removed.mp4")}, original_path),
                (None, original_path),
                ({"path": optimized_path}, optimized_path),
            )
            with patch.object(self.timeline_module.Clip, "get", return_value=clip), \
                    patch.object(self.timeline_module.File, "get", return_value=file):
                for proxy, expected in cases:
                    with self.subTest(proxy=proxy):
                        file.data["proxy_reader"] = proxy
                        before = copy.deepcopy(file.data)
                        self.assertTrue(self.timeline_module.TimelineView.PreviewRazorFrame(
                            helper, "C1", 241, 61))
                        self.timeline_module.TimelineView.PreviewClipFrame(helper, "C1", 241)
                        self.assertEqual(razor_requests[-1], (480, 61, expected, False))
                        self.assertEqual(trim_requests[-1], (480, 61, expected))
                        self.assertEqual(file.data, before)
                        self.assertEqual(clip.data, original_clip)

    def test_trim_previews_use_shared_source_queue_without_player_reader_switch(self):
        requests = []
        window = types.SimpleNamespace(
            SpeedSignal=types.SimpleNamespace(emit=lambda speed: None),
            preview_thread=types.SimpleNamespace(
                queue_source_preview=lambda *args: requests.append(args)),
        )
        helper = types.SimpleNamespace(
            window=window, current_frame=61,
            _clip_preview_source=lambda clip_id, frame: ("/media/clip.mp4", 480),
            _transition_mask_reader=lambda data: {"path": "/media/mask.svg"},
        )
        self.timeline_module.TimelineView.PreviewClipFrame(helper, "C1", 241)
        with patch.object(self.timeline_module.Transition, "get", return_value=types.SimpleNamespace(data={})), \
                patch.object(self.timeline_module, "absolute_media_path", side_effect=lambda path: path):
            self.timeline_module.TimelineView.PreviewTransitionFrame(helper, "T1", 25)
        self.assertEqual(requests, [(480, 61, "/media/clip.mp4"), (25, 61, "/media/mask.svg", True)])

    def make_hover_helper(self):
        from windows.views.timeline_backend.paint.hover import HoverFeedback
        helper = self.make_qwidget_cursor_helper()
        helper.update = MagicMock()
        helper.track_name_width = 100
        helper.ruler_height = 20
        helper.hover_feedback = HoverFeedback(helper)
        helper._updateCursor = lambda pos: self.qwidget_base_module.TimelineWidgetBase._updateCursor(helper, pos)
        return helper

    def test_visible_clip_and_transition_edges_still_trim_at_header_boundary(self):
        for kind in ("clip", "transition"):
            helper = self.make_hover_helper()
            item = object()
            rect = QRectF(100, 30, 80, 60)
            helper.resize_handle_rect = QRectF(97, 20, 6, 220)
            helper.geometry.items = [(rect, item, False, kind)]
            helper._resize_targets_for_item = lambda *args: [item]
            for x in (98, 100, 102):
                with self.subTest(kind=kind, x=x):
                    result = self.qwidget_base_module._resize_hit_at(helper, QPointF(x, 50))
                    self.assertIsNotNone(result)
                    self.assertIs(result[1], item)
                    self.assertEqual(result[2], "left")

    def test_scrolled_items_cannot_claim_fixed_track_header_cursor(self):
        for kind in ("clip", "transition"):
            helper = self.make_hover_helper()
            item = object()
            rect = QRectF(-30, 30, 100, 60)
            helper.geometry.items = [(rect, item, False, kind)]
            helper._resize_targets_for_item = lambda *args: [item]
            helper._effect_icon_at = lambda pos: {"rect": rect}
            helper._get_keyframe_at = lambda pos: {"rect": rect}
            setattr(helper, "_%s_text_rects" % kind, [{"rect": rect, "open_menu": True}])
            for x in (10, 30, 69, 70, 80):
                with self.subTest(kind=kind, x=x):
                    helper._updateCursor(QPointF(x, 50))
                    self.assertIsNone(helper.hover_feedback.target)
                    self.assertIsNone(self.qwidget_base_module._resize_hit_at(helper, QPointF(x, 50)))
            menu = QRectF(5, 30, 45, 25)
            helper.geometry.iter_tracks = lambda: [(menu, object(), menu)]
            helper._track_menu_rect = lambda *args: menu
            helper._updateCursor(menu.center())
            self.assertEqual(helper.hover_feedback.target, ("menu", menu, "track"))

    def test_hover_menu_targets_and_repaint_only_on_change(self):
        for kind in ("clip", "transition", "track"):
            with self.subTest(kind=kind):
                helper = self.make_hover_helper()
                rect = QRectF(120, 30, 80, 20)
                if kind == "track":
                    rect = QRectF(5, 30, 80, 20)
                    helper.geometry.iter_tracks = lambda: [(rect, object(), rect)]
                    helper._track_menu_rect = lambda *args: rect
                else:
                    setattr(helper, "_%s_text_rects" % kind,
                            [{"rect": rect, "open_menu": True}])
                helper._updateCursor(rect.center())
                self.assertEqual(helper.hover_feedback.target, ("menu", rect, kind))
                helper._updateCursor(rect.center() + QPointF(1, 0))
                helper.update.assert_called_once()
                helper._updateCursor(QPointF(800, 200))
                self.assertIsNone(helper.hover_feedback.target)
                self.assertEqual(helper.update.call_count, 2)

    def test_hover_edges_respect_resize_eligibility_and_keyframe_priority(self):
        for timing in (False, True):
            for edge, x in (("left", 120), ("right", 220)):
                with self.subTest(timing=timing, edge=edge):
                    helper = self.make_hover_helper()
                    helper.enable_timing = timing
                    item = object()
                    helper.geometry.items = [(QRectF(120, 30, 100, 60), item, False, "clip")]
                    helper._resize_targets_for_item = lambda *args: [item]
                    helper._updateCursor(QPointF(x, 60))
                    target = helper.hover_feedback.target
                    self.assertEqual(target[0], "edge-" + edge)
                    self.assertEqual(target[1], QRectF(120, 30, 100, 60))
                    self.assertEqual(target[1].left() if edge == "left" else target[1].right(), x)
                    helper._resize_targets_for_item = lambda *args: []
                    helper._updateCursor(QPointF(x, 60))
                    self.assertIsNone(helper.hover_feedback.target)
                    marker = {"rect": QRectF(x - 5, 55, 10, 10)}
                    helper._get_keyframe_at = lambda pos: marker
                    helper._updateCursor(QPointF(x, 60))
                    self.assertEqual(helper.hover_feedback.target[0], "keyframe")

    def test_hover_suppressed_by_other_controls_ruler_and_drag(self):
        for obstruction in ("effect", "toolbar", "ruler", "drag", "razor"):
            with self.subTest(obstruction=obstruction):
                helper = self.make_hover_helper()
                rect = QRectF(120, 30, 80, 20)
                helper._clip_text_rects = [{"rect": rect, "open_menu": True}]
                helper._updateCursor(rect.center())
                self.assertIsNotNone(helper.hover_feedback.target)
                if obstruction == "effect":
                    helper._effect_icon_at = lambda pos: {"rect": rect}
                elif obstruction == "toolbar":
                    helper._track_toolbar_button_at = lambda pos: {"rect": rect}
                elif obstruction == "ruler":
                    helper.ruler_height = 100
                elif obstruction == "drag":
                    helper._fixed_cursor = Qt.SizeHorCursor
                else:
                    helper.enable_razor = True
                    helper._razor_in_track_area = lambda pos: True
                    helper._razor_target_at = lambda pos: None
                helper._updateCursor(rect.center())
                self.assertIsNone(helper.hover_feedback.target)

    def test_menu_hover_survives_press_release_and_popup(self):
        from qt_api import QMenu, QTimer
        from windows.views.timeline_backend.paint.hover import show_menu_with_hover
        for kind in ("clip", "transition", "track"):
            with self.subTest(kind=kind):
                helper = self.make_hover_helper()
                rect = QRectF(120, 30, 80, 20)
                feedback = helper.hover_feedback
                feedback.begin(rect.center())
                feedback.set_target("menu", rect, kind)
                feedback.commit()
                target = feedback.target
                helper.mapFromGlobal = lambda pos: rect.center().toPoint()
                helper.rect = lambda: QRect(0, 0, 900, 250)
                if kind != "track":
                    setattr(helper, "_%s_text_rects" % kind, [{"rect": rect, "open_menu": True}])
                    setattr(helper, "_pending_%s_menu_target" % kind, {"rect": rect})
                    self.qwidget_base_module.TimelineWidgetBase._fix_cursor(helper, Qt.ClosedHandCursor)
                    helper._updateCursor(rect.center())
                    self.assertEqual(feedback.target, target)
                    self.qwidget_base_module.TimelineWidgetBase._release_cursor(helper)
                    setattr(helper, "_pending_%s_menu_target" % kind, None)
                else:
                    helper.geometry.iter_tracks = lambda: [(rect, object(), rect)]
                    helper._track_menu_rect = lambda *args: rect
                menu = QMenu()
                menu.addAction("Test")
                observed = []

                def during_popup():
                    feedback.leave()
                    helper._updateCursor(QPointF(800, 200))
                    observed.append(feedback.target)
                    menu.close()

                def open_menu():
                    QTimer.singleShot(0, during_popup)
                    (getattr(menu, "exec", None) or menu.exec_)(QCursor.pos())

                show_menu_with_hover(helper, open_menu)
                self.assertEqual(observed, [target])
                self.assertEqual(feedback.target, target)
                self.assertFalse(feedback.menu_open)
                helper.update.assert_called_once()  # No off/on repaints during the click.

    def test_menu_hover_clears_when_press_becomes_drag(self):
        helper = self.make_hover_helper()
        rect = QRectF(120, 30, 80, 20)
        helper._clip_text_rects = [{"rect": rect, "open_menu": True}]
        helper._updateCursor(rect.center())
        helper._pending_clip_menu_target = {"rect": rect}
        self.qwidget_base_module.TimelineWidgetBase._fix_cursor(helper, Qt.ClosedHandCursor)
        helper._pending_clip_menu_dragged = True
        helper._updateCursor(rect.center() + QPointF(20, 0))
        self.assertIsNone(helper.hover_feedback.target)

    def test_menu_hover_clears_outside_widget_even_if_menu_raises(self):
        from windows.views.timeline_backend.paint.hover import show_menu_with_hover
        helper = self.make_hover_helper()
        helper.hover_feedback.set_target("menu", QRectF(120, 30, 80, 20))
        helper.hover_feedback.commit()
        helper.mapFromGlobal = lambda pos: QPointF(-10, -10).toPoint()
        helper.rect = lambda: QRect(0, 0, 900, 250)
        with self.assertRaises(RuntimeError):
            show_menu_with_hover(helper, MagicMock(side_effect=RuntimeError("test")))
        self.assertFalse(helper.hover_feedback.menu_open)
        self.assertIsNone(helper.hover_feedback.target)

    def test_resize_hover_wins_over_full_width_title_on_both_inside_edges(self):
        for kind in ("clip", "transition"):
            for edge, x in (("left", 123), ("right", 217)):
                for selected in (False, True):
                    with self.subTest(kind=kind, edge=edge, selected=selected):
                        helper = self.make_hover_helper()
                        rect = QRectF(120, 30, 100, 60)
                        item = object()
                        helper.geometry.items = [(rect, item, selected, kind)]
                        helper._resize_targets_for_item = lambda *args: [item]
                        setattr(helper, "_%s_text_rects" % kind,
                                [{"rect": QRectF(122, 32, 96, 20), "open_menu": True}])
                        helper._updateCursor(QPointF(x, 40))
                        self.assertEqual(helper.hover_feedback.target, ("edge-" + edge, rect, kind))
                        self.assertIs(helper.cursor_value, helper.cursors["resize_x"])
                        hit = self.qwidget_base_module._resize_hit_at(helper, QPointF(x, 40))
                        self.assertIs(hit[1], item)
                        self.assertEqual(hit[2], edge)
                        helper._updateCursor(QPointF(170, 40))
                        self.assertEqual(helper.hover_feedback.target[0], "menu")

    def test_adjacent_clip_trim_hover_and_press_agree_on_owner(self):
        rects = (QRectF(120, 30, 100, 60), QRectF(220, 30, 100, 60))
        items = [object(), object()]
        for x, owner, edge in ((211, 0, "right"), (218, 0, "right"), (222, 1, "left"), (229, 1, "left")):
            with self.subTest(x=x):
                helper = self.make_hover_helper()
                helper.geometry.items = [(r, item, False, "clip") for r, item in zip(rects, items)]
                helper._resize_targets_for_item = lambda item, edge: [item]
                helper._updateCursor(QPointF(x, 60))
                self.assertEqual(helper.hover_feedback.target, ("edge-" + edge, rects[owner], "clip"))
                # Press routing uses the same edge test, so the highlighted clip
                # must also be the first eligible resize target.
                eligible = [(item, helper._item_resize_edge_at(r, QPointF(x, 60)))
                            for r, item, _, _ in helper.geometry.iter_items(reverse=True)]
                self.assertEqual(next((item, side) for item, side in eligible if side), (items[owner], edge))

    def test_selected_butted_clips_allow_both_inside_edges(self):
        Helper = self.make_qwidget_resize_target_helper()
        left = types.SimpleNamespace(id="L", data={"position": 0, "start": 0, "end": 10})
        right = types.SimpleNamespace(id="R", data={"position": 10, "start": 0, "end": 10})
        helper = Helper([(QRectF(), left, True, "clip"), (QRectF(), right, True, "clip")])
        for timing in (False, True):
            helper.enable_timing = timing
            self.assertEqual(helper._resize_targets_for_item(left, "right"), [left])
            self.assertEqual(helper._resize_targets_for_item(right, "left"), [right])

    def test_resize_grab_offset_prevents_first_move_jump(self):
        for kind in ("clip", "transition"):
            for timing in (False, True):
                for edge in ("left", "right"):
                    for offset in (-15.0, -8.0, 8.0, 15.0):
                        helper = self.make_qwidget_clip_helper()
                        helper.enable_timing = timing
                        helper._resize_edge = edge
                        rect = QRectF(240, 30, 240, 60)
                        edge_x = rect.left() if edge == "left" else rect.right()
                        helper._last_event = types.SimpleNamespace(pos=lambda: QPointF(edge_x + offset, 60))
                        helper._capture_resize_pointer(rect)
                        context = {"rect": rect, "world_rect": rect,
                                   "initial": {"start": 2.0, "end": 12.0, "position": 10.0, "duration": 10.0},
                                   "max_duration": 40.0, "static_mask": False}
                        compute = helper._compute_clip_resize if kind == "clip" else helper._compute_transition_resize
                        for movement in (0.0, 1.0, -1.0, 8.0):
                            with self.subTest(kind=kind, timing=timing, edge=edge, offset=offset, movement=movement):
                                helper._last_event = types.SimpleNamespace(pos=lambda: QPointF(edge_x + offset + movement, 60))
                                result, start, end, position = compute(object(), context)
                                self.assertAlmostEqual(result.left() if edge == "left" else result.right(), edge_x + movement)
                                self.assertAlmostEqual(start if edge == "left" else end,
                                                       (2.0 if edge == "left" else 12.0) + movement / 24.0)
                                # Group members receive an already resolved shared
                                # edge; the pointer offset must not be applied twice.
                                target = (edge_x + movement) / 24.0
                                shared, _, _, _ = compute(object(), context, target_edge_seconds=target)
                                self.assertEqual(result, shared)

    def test_resize_snapping_receives_motion_without_grab_offset(self):
        for kind in ("clip", "transition"):
            helper = self.make_qwidget_clip_helper()
            helper.enable_snapping = True
            helper._resize_edge = "right"
            rect = QRectF(240, 30, 240, 60)
            helper._last_event = types.SimpleNamespace(pos=lambda: QPointF(465, 60))
            helper._capture_resize_pointer(rect)
            helper._last_event = types.SimpleNamespace(pos=lambda: QPointF(466, 60))
            helper._snap_trim_delta = MagicMock(side_effect=lambda delta, **kwargs: delta)
            helper.snap = types.SimpleNamespace(snap_edge=MagicMock(side_effect=lambda edge, delta: delta))
            context = {"rect": rect, "world_rect": rect,
                       "initial": {"start": 2.0, "end": 12.0, "position": 10.0, "duration": 10.0},
                       "max_duration": 40.0, "static_mask": False}
            compute = helper._compute_clip_resize if kind == "clip" else helper._compute_transition_resize
            result, _, _, _ = compute(object(), context)
            self.assertAlmostEqual(result.right(), 481.0)
            snap = helper._snap_trim_delta if kind == "clip" else helper.snap.snap_edge
            args = snap.call_args[0]
            self.assertAlmostEqual(args[0] if kind == "clip" else args[1], 1.0 / 24.0)

    def test_keyframe_panel_overlay_preserves_expanded_track_border(self):
        from qt_api import QBrush
        from windows.views.timeline_backend.paint.keyframepanel import KeyframePanelPainter
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for panel_height in (0, 40, 100):
                with self.subTest(theme=theme_class.__name__, panel_height=panel_height):
                    theme = theme_class()
                    track = types.SimpleNamespace(data={"number": 1})
                    name_rect = QRectF(0, 20, 140, 50 + panel_height)
                    panel_rect = QRectF(140, 70, 160, panel_height)
                    widget = types.SimpleNamespace(
                        theme=theme, ruler_height=20, track_name_width=140, scroll_bar_thickness=0,
                        width=lambda: 300, height=lambda: 200,
                        geometry=types.SimpleNamespace(iter_tracks=lambda: [(QRectF(), track, name_rect)],
                                                       panel_rect=lambda number: panel_rect),
                        normalize_track_number=lambda number: number,
                        is_keyframe_panel_visible=lambda number: panel_height > 0,
                        get_track_panel_properties=lambda number: [{"display_name": "Opacity"}],
                        get_track_panel_context=lambda number: {},
                        _track_toggle_rect=lambda *args: QRectF())
                    panel = KeyframePanelPainter.__new__(KeyframePanelPainter)
                    panel.w = widget
                    panel.panel_brush = QBrush(theme.track.name_background)
                    panel._paint_property_row = MagicMock()
                    image = QImage(300, 200, QImage.Format_ARGB32_Premultiplied)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    # TrackPainter paints the header through the panel before
                    # this overlay; its border must remain intact afterward.
                    painter.fillRect(name_rect, theme.track.name_background)
                    width = max(1, int(theme.track.name_border_width))
                    painter.fillRect(QRectF(0, 20, width, 50 + panel_height), theme.track.name_border_color)
                    panel.paint(painter, mode="overlay")
                    painter.end()
                    for y in range(20, 70 + panel_height):
                        self.assertEqual(image.pixelColor(0, y), theme.track.name_border_color)
                    self.assertEqual(image.pixelColor(0, 70 + panel_height).alpha(), 0)
                    self.assertEqual(panel._paint_property_row.called, panel_height > 0)

    def test_edge_fade_uses_current_stroke_color_and_fades_inward(self):
        from qt_api import QPen
        for kind in ("clip", "transition"):
            for selected in (False, True):
                for color_name in ("red", "blue", "green"):
                    helper = self.make_hover_helper()
                    helper.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme()
                    rect = QRectF(130, 30, 100, 60)
                    helper.geometry.items = [(rect, object(), selected, kind)]
                    color = QColor(color_name)
                    pen_name = "sel_pen" if selected else ("clip_pen" if kind == "clip" else "pen")
                    setattr(helper, kind + "_painter", types.SimpleNamespace(**{pen_name: QPen(color)}))
                    feedback = helper.hover_feedback
                    self.assertEqual(feedback.edge_stroke_color(rect, kind), color)
                    feedback.set_target("edge-left", rect, kind)
                    feedback.commit()
                    image = QImage(300, 120, QImage.Format_ARGB32_Premultiplied)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    feedback.paint(painter)
                    painter.end()
                    near = image.pixelColor(134, 60)
                    far = image.pixelColor(142, 60)
                    self.assertGreater(near.alpha(), far.alpha())
                    self.assertGreater(far.alpha(), 0)
                    for channel in ("red", "green", "blue"):
                        self.assertLessEqual(abs(getattr(near, channel)() - getattr(color, channel)()), 3)

    def test_active_trim_grip_matches_hover_and_tracks_resized_geometry(self):
        helper = self.make_hover_helper()
        helper.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme()
        item = object()
        feedback = helper.hover_feedback
        for kind in ("clip", "transition"):
            for edge in ("left", "right"):
                for x in (140, 160):
                    rect = QRectF(x, 30, 100, 60)
                    helper.geometry.items = [(rect, item, True, kind)]
                    feedback.position = None
                    feedback.target = ("edge-" + edge, rect, kind)
                    helper._fixed_cursor = None
                    helper._resizing_item = None
                    renders = []
                    for active in (False, True):
                        if active:
                            helper._fixed_cursor = Qt.SizeHorCursor
                            helper._resizing_item = item
                            helper._resize_edge = edge
                            feedback.clear()
                        image = QImage(900, 250, QImage.Format_ARGB32_Premultiplied)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        feedback.paint(painter)
                        painter.end()
                        renders.append(image)
                    self.assertEqual(renders[0], renders[1])
        helper._resizing_item = None
        self.assertIsNone(feedback.active_resize_target())

    def test_resize_hitbox_extends_inside_and_into_empty_space(self):
        for timing in (False, True):
            helper = self.make_hover_helper()
            helper.enable_timing = timing
            rect = QRectF(120, 30, 100, 60)
            item = object()
            helper.geometry.items = [(rect, item, False, "clip")]
            helper._resize_targets_for_item = lambda *args: [item]
            for x, edge in ((110, "left"), (135, "left"), (205, "right"), (230, "right")):
                with self.subTest(timing=timing, x=x):
                    helper._updateCursor(QPointF(x, 60))
                    self.assertEqual(helper.hover_feedback.target, ("edge-" + edge, rect, "clip"))
            for x in (109, 137, 203, 231):
                self.assertIsNone(helper._item_resize_edge_at(rect, QPointF(x, 60)))

    def test_resize_hitbox_preserves_narrow_clip_move_target(self):
        helper = self.make_hover_helper()
        rect = QRectF(120, 30, 12, 60)
        helper.geometry.items = [(rect, object(), False, "clip")]
        self.assertIsNone(helper._item_resize_edge_at(rect, rect.center()))
        self.assertEqual(helper._item_resize_edge_at(rect, QPointF(123, 60)), "left")
        self.assertEqual(helper._item_resize_edge_at(rect, QPointF(129, 60)), "right")
        self.assertEqual(helper._item_resize_edge_at(rect, QPointF(110, 60)), "left")

    def test_resize_hitbox_prefers_nearest_edge_in_small_gap(self):
        helper = self.make_hover_helper()
        rects = (QRectF(120, 30, 100, 60), QRectF(232, 30, 100, 60))
        helper.geometry.items = [(r, object(), False, "clip") for r in rects]
        for x, expected in ((224, ("right", None)), (228, (None, "left"))):
            self.assertEqual(tuple(helper._item_resize_edge_at(r, QPointF(x, 60)) for r in rects), expected)

    def test_trim_grips_shorten_corners_and_stay_within_clip_height(self):
        from windows.views.timeline_backend.paint.hover import HoverFeedback
        for radius in (0, 8):
            for width in (2, 100):
                rect = QRectF(120, 30, width, 60)
                for left in (False, True):
                    with self.subTest(radius=radius, width=width, left=left):
                        path = HoverFeedback.edge_path(rect, radius, left)
                        bounds = path.boundingRect()
                        self.assertGreaterEqual(bounds.top(), rect.top())
                        self.assertLessEqual(bounds.bottom(), rect.bottom())
                        if left:
                            self.assertGreaterEqual(bounds.left(), rect.left())
                            self.assertGreaterEqual(path.elementAt(0).x, bounds.left())
                            self.assertLessEqual(bounds.right(), rect.left() + 4)
                            self.assertLessEqual(bounds.right(), rect.center().x())
                        else:
                            self.assertLessEqual(bounds.right(), rect.right())
                            self.assertLessEqual(path.elementAt(0).x, bounds.right())
                            self.assertGreaterEqual(bounds.left(), rect.right() - 4)
                            self.assertGreaterEqual(bounds.left(), rect.center().x())
                        self.assertEqual(any(path.elementAt(i).isCurveTo() for i in range(path.elementCount())), bool(radius and width > 3))

    def test_resize_feedback_never_paints_outside_clip(self):
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for ratio in (1, 2):
                for width in (2, 60):
                    for edge in ("left", "right"):
                        with self.subTest(theme=theme_class.__name__, ratio=ratio, width=width, edge=edge):
                            helper = self.make_hover_helper()
                            helper.theme = theme_class()
                            rect = QRectF(130, 30, width, 60)
                            helper.hover_feedback.set_target("edge-" + edge, rect)
                            helper.hover_feedback.commit()
                            image = QImage(220 * ratio, 110 * ratio, QImage.Format_ARGB32_Premultiplied)
                            image.setDevicePixelRatio(ratio)
                            image.fill(Qt.transparent)
                            painter = QPainter(image)
                            helper.hover_feedback.paint(painter)
                            painter.end()
                            visible = False
                            for y in range(27 * ratio, 93 * ratio):
                                for x in range(127 * ratio, (133 + width) * ratio):
                                    alpha = image.pixelColor(x, y).alpha()
                                    inside = 130 * ratio <= x < (130 + width) * ratio and 30 * ratio <= y < 90 * ratio
                                    if not inside:
                                        self.assertEqual(alpha, 0)
                                    elif alpha:
                                        visible = True
                            self.assertTrue(visible)

    def test_top_track_trim_grip_is_not_cut_off_by_ruler(self):
        # Compare the real clipped overlay with an unclipped rendering. A grip
        # on a clip flush with the ruler must have exactly the same pixels.
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for ratio in (1, 2):
                for edge in ("left", "right"):
                    with self.subTest(theme=theme_class.__name__, ratio=ratio, edge=edge):
                        helper = self.make_hover_helper()
                        helper.theme = theme_class()
                        helper.ruler_height = 30
                        rect = QRectF(140, 30, 100, 60)
                        feedback = helper.hover_feedback
                        feedback.set_target("edge-" + edge, rect)
                        feedback.commit()
                        renders = []
                        for clipped in (False, True):
                            image = QImage(900 * ratio, 250 * ratio, QImage.Format_ARGB32_Premultiplied)
                            image.setDevicePixelRatio(ratio)
                            image.fill(Qt.transparent)
                            painter = QPainter(image)
                            painter.setRenderHint(QPainter.Antialiasing, True)
                            if clipped:
                                feedback.paint(painter)
                            else:
                                feedback._paint_edge(painter, rect, helper.theme.clip, edge == "left")
                            painter.end()
                            renders.append(image)
                        self.assertEqual(renders[0], renders[1])

    def test_keyframe_hover_shades_glyph_without_changing_shape(self):
        from qt_api import QBrush, QPen
        from windows.views.timeline_backend.paint.keyframe import KeyframePainter
        from windows.views.timeline_backend.paint.keyframepanel import KeyframePanelPainter
        for style in ("clip", "transition", "track"):
            for interpolation in ("bezier", "linear", "constant"):
                for selected in (False, True):
                    with self.subTest(style=style, interpolation=interpolation, selected=selected):
                        helper = self.make_hover_helper()
                        helper.theme = self.cosmic_theme_module.CosmicDuskTimelineTheme()
                        rect = QRectF(140, 40, 10, 10)
                        helper._keyframe_markers = [{"rect": rect, "type": style,
                            "interpolation": interpolation, "selected": selected}]
                        glyph = KeyframePainter(helper)
                        panel = KeyframePanelPainter.__new__(KeyframePanelPainter)
                        panel.w = helper
                        panel.marker_size = 10
                        panel.marker_brush = QBrush(glyph.fill)
                        panel.marker_pen_selected = QPen(glyph.pen)
                        panel.marker_pen_unselected = QPen(Qt.NoPen)
                        renders = []
                        for hovered in (False, True):
                            if hovered:
                                helper.hover_feedback.set_target("keyframe", rect, style)
                                helper.hover_feedback.commit()
                            image = QImage(200, 100, QImage.Format_ARGB32_Premultiplied)
                            image.fill(Qt.transparent)
                            painter = QPainter(image)
                            painter.setRenderHint(QPainter.Antialiasing, True)
                            if style == "track":
                                panel._draw_marker(painter, 145, 45, interpolation, selected)
                            else:
                                glyph.paint(painter)
                            helper.hover_feedback.paint(painter)
                            painter.end()
                            renders.append(image)
                        # Hover changes the shade, never the shape or footprint.
                        self.assertNotEqual(renders[0].pixelColor(145, 45), renders[1].pixelColor(145, 45))
                        for y in range(35, 56):
                            for x in range(135, 156):
                                self.assertEqual(renders[0].pixelColor(x, y).alpha(),
                                                 renders[1].pixelColor(x, y).alpha())
                        self.assertEqual(renders[1].pixelColor(137, 37).alpha(), 0)

    def test_track_header_divider_hover_and_press_win_over_expanded_panels(self):
        hover = self.make_hover_helper()
        press, event_cls = self.make_qwidget_assign_press_helper()
        for helper in (hover, press):
            helper.resize_handle_rect = QRectF(97, 20, 6, 220)
            helper._panel_lane_at = lambda pos: {"property": "alpha"}
        hover._effects_tray = types.SimpleNamespace(cursor=MagicMock(), track_id=None)
        hover._updateCursor(QPointF(100, 80))
        self.assertEqual(hover.cursor_value, Qt.SplitHCursor)
        self.assertEqual(hover.hover_feedback.target[0], "track-divider")
        hover._effects_tray.cursor.assert_not_called()
        self.qwidget_base_module.TimelineWidgetBase._assign_press_target(press, event_cls(100, 80))
        self.assertEqual(press._press_hit, "handle")
        self.assertIsNone(press._resizing_item)
        self.assertIsNone(press._panel_press_info)

    def test_clip_edge_at_timeline_zero_wins_over_track_header_divider(self):
        hover = self.make_hover_helper()
        press, event_cls = self.make_qwidget_assign_press_helper(resize_items=["clip"])
        item = object()
        for helper in (hover, press):
            helper.resize_handle_rect = QRectF(97, 20, 6, 220)
            helper.geometry.items = [(QRectF(100, 30, 80, 60), item, False, "clip")]
            helper._resize_targets_for_item = lambda *_args: [item]
        for x in (98, 100, 102):
            with self.subTest(x=x):
                hover._updateCursor(QPointF(x, 50))
                self.assertIs(hover.cursor_value, hover.cursors["resize_x"])
                self.assertEqual(hover.hover_feedback.target[0], "edge-left")
                self.qwidget_base_module.TimelineWidgetBase._assign_press_target(press, event_cls(x, 50))
                self.assertEqual(press._press_hit, "clip-edge")
                self.assertIs(press._resizing_item, item)

    def test_track_header_divider_feedback_is_visible_in_every_theme_and_hidpi(self):
        for theme_class in (self.humanity_theme_module.HumanityDarkTimelineTheme,
                            self.humanity_theme_module.RetroTimelineTheme,
                            self.cosmic_theme_module.CosmicDuskTimelineTheme):
            for ratio in (1, 2):
                with self.subTest(theme=theme_class.__name__, ratio=ratio):
                    helper = self.make_hover_helper()
                    helper.theme = theme_class()
                    helper.resize_handle_rect = QRectF(97, 20, 6, 220)
                    helper._updateCursor(QPointF(100, 80))
                    image = QImage(900 * ratio, 250 * ratio, QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(ratio)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    from windows.views.timeline_backend.paint.track import paint_track_divider
                    paint_track_divider(painter, helper)
                    normal = image.pixelColor(97 * ratio, 80 * ratio)
                    helper.hover_feedback.paint(painter)
                    # The playhead is painted later, including at position zero.
                    from windows.views.timeline_backend.paint.playhead import PlayheadPainter
                    PlayheadPainter(helper).paint_at(painter, 100, 100, 890, 240, 20)
                    painter.end()
                    color = image.pixelColor(97 * ratio, 80 * ratio)
                    self.assertEqual(color.alpha(), 255)
                    for x in (96, 98, 99):
                        self.assertEqual(image.pixelColor(x * ratio, 80 * ratio), color)
                    self.assertLessEqual(max(abs(color.red() - normal.red()),
                                             abs(color.green() - normal.green()),
                                             abs(color.blue() - normal.blue())), 15)
                    self.assertEqual(image.pixelColor(103 * ratio, 80 * ratio).alpha(), 0)
                    self.assertEqual(image.pixelColor(97 * ratio, 19 * ratio).alpha(), 0)
                    self.assertEqual(image.pixelColor(97 * ratio, 241 * ratio).alpha(), 0)

    def test_hover_panel_keyframes_and_clear(self):
        helper = self.make_hover_helper()
        rect = QRectF(150, 55, 10, 10)
        helper._panel_marker_at = lambda pos: {"marker_rect": rect}
        helper._updateCursor(rect.center())
        self.assertEqual(helper.hover_feedback.target, ("keyframe", rect, "track"))
        helper.hover_feedback.clear()
        self.assertIsNone(helper.hover_feedback.target)
        self.assertIsNone(helper.hover_feedback.position)

    def test_hover_paint_all_themes_and_pixel_ratios(self):
        themes = (self.humanity_theme_module.HumanityDarkTimelineTheme,
                  self.humanity_theme_module.RetroTimelineTheme,
                  self.cosmic_theme_module.CosmicDuskTimelineTheme)
        for theme_class in themes:
            for ratio in (1, 2):
                for kind, style in (("menu", "clip"), ("menu", "transition"),
                                    ("menu", "track"), ("edge-left", "clip"),
                                    ("edge-right", "clip"), ("edge-left", "transition")):
                    with self.subTest(theme=theme_class.__name__, ratio=ratio, kind=kind, style=style):
                        helper = self.make_hover_helper()
                        helper.theme = theme_class()
                        feedback = helper.hover_feedback
                        track_menu = style == "track" and kind == "menu"
                        x = 10 if track_menu else 120
                        rect = QRectF(x, 15, 60 if kind == "menu" else 8, 50)
                        feedback.set_target(kind, rect, style)
                        feedback.commit()
                        image = QImage(900 * ratio, 250 * ratio, QImage.Format_ARGB32_Premultiplied)
                        image.setDevicePixelRatio(ratio)
                        image.fill(Qt.transparent)
                        painter = QPainter(image)
                        feedback.paint(painter)
                        painter.end()
                        # Feedback stays below the ruler and outside scrollbars.
                        self.assertEqual(image.pixelColor(int(x * ratio), 16 * ratio).alpha(), 0)
                        self.assertEqual(image.pixelColor(895 * ratio, 40 * ratio).alpha(), 0)
                        painted = any(image.pixelColor(px * ratio, py * ratio).alpha()
                                      for px in range(int(x - 4), int(x + rect.width() + 4))
                                      for py in range(20, 70))
                        self.assertTrue(painted)

    def test_hover_paint_rechecks_stationary_pointer_after_item_removed(self):
        helper = self.make_hover_helper()
        helper.theme = self.humanity_theme_module.HumanityDarkTimelineTheme()
        rect = QRectF(120, 30, 80, 20)
        helper._clip_text_rects = [{"rect": rect, "open_menu": True}]
        helper._updateCursor(rect.center())
        helper._clip_text_rects = []
        image = QImage(900, 250, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        helper.hover_feedback.paint(painter)
        painter.end()
        self.assertIsNone(helper.hover_feedback.target)

    def test_qwidget_cursor_keeps_hand_cursor_for_items_when_razor_disabled(self):
        helper = self.make_qwidget_cursor_helper()
        helper.geometry.items = [(QRectF(0.0, 0.0, 100.0, 20.0), object(), False, "clip")]

        self.qwidget_base_module.TimelineWidgetBase._updateCursor(helper, QPointF(50.0, 10.0))

        self.assertIs(helper.cursor_value, helper.cursors["hand"])
        self.assertFalse(helper.unset_cursor_called)

    def test_qwidget_cursor_uses_resize_cursor_on_exact_item_boundary(self):
        helper = self.make_qwidget_cursor_helper()
        helper.geometry.items = [(QRectF(10.0, 10.0, 40.0, 20.0), object(), True, "transition")]
        helper._resize_targets_for_item = lambda _item, _edge: ["selected"]

        self.qwidget_base_module.TimelineWidgetBase._updateCursor(helper, QPointF(50.0, 20.0))

        self.assertIs(helper.cursor_value, helper.cursors["resize_x"])
        self.assertFalse(helper.unset_cursor_called)

    def test_qwidget_keyframe_cursor_wins_over_clip_edges_and_body(self):
        for marker_type in ("clip", "effect", "transition", "panel"):
            for x in (10.0, 30.0, 50.0):
                with self.subTest(marker_type=marker_type, x=x):
                    helper = self.make_qwidget_cursor_helper()
                    helper.geometry.items = [
                        (QRectF(10, 10, 40, 20), object(), True, "clip")
                    ]
                    marker = {"rect": QRectF(x - 5, 25, 10, 10), "type": marker_type}
                    if marker_type == "panel":
                        helper._panel_marker_at = lambda pos: marker
                    else:
                        helper._keyframe_markers = [marker]
                        helper._ensure_keyframe_markers = lambda: None
                        helper._get_keyframe_at = lambda pos: (
                            self.qwidget_keyframe_module.KeyframeMixin._get_keyframe_at(helper, pos)
                        )
                    # Just outside the artwork, still inside the clip's edge/body.
                    self.qwidget_base_module.TimelineWidgetBase._updateCursor(
                        helper, QPointF(x, 23)
                    )
                    self.assertIs(helper.cursor_value, helper.cursors["resize_x"])

    def test_clip_keyframe_hit_reaches_inside_clip_for_hover_and_press(self):
        for x in (120, 170, 220):
            for y in (77, 81, 88, 93):
                with self.subTest(x=x, y=y):
                    marker = {"rect": QRectF(x - 5, 85, 10, 10), "type": "clip"}
                    hover = self.make_hover_helper()
                    press, event_cls = self.make_qwidget_assign_press_helper(resize_items=[object()])
                    for helper in (hover, press):
                        helper.geometry.items = [(QRectF(120, 30, 100, 60), object(), True, "clip")]
                        helper._keyframe_markers = [marker]
                        helper._ensure_keyframe_markers = lambda: None
                        helper._get_keyframe_at = lambda pos, helper=helper: (
                            self.qwidget_keyframe_module.KeyframeMixin._get_keyframe_at(helper, pos))
                    hover._updateCursor(QPointF(x, y))
                    self.assertEqual(hover.hover_feedback.target, ("keyframe", marker["rect"], "clip"))
                    press._select_marker_owner = MagicMock()
                    self.qwidget_base_module.TimelineWidgetBase._assign_press_target(press, event_cls(x, y))
                    self.assertEqual(press._press_hit, "keyframe")
                    self.assertIs(press._press_keyframe, marker)
                    self.assertIsNone(hover._get_keyframe_at(QPointF(x, 76)))

    def test_enlarged_keyframe_targets_keep_nearest_and_exact_priority(self):
        hit = self.qwidget_keyframe_module.keyframe_hit_at
        candidates = [(QRectF(140, 85, 10, 10), "first"), (QRectF(152, 85, 10, 10), "second")]
        self.assertEqual(hit(QPointF(145, 78), candidates, padding=5, top_padding=8), "first")
        self.assertEqual(hit(QPointF(156, 78), candidates, padding=5, top_padding=8), "second")
        self.assertEqual(hit(QPointF(153, 89), candidates, padding=5, top_padding=8), "second")

    def test_keyframe_hit_padding_preserves_exact_and_nearest_targets(self):
        hit = self.qwidget_keyframe_module.keyframe_hit_at
        left = (QRectF(10, 10, 10, 10), "left")
        right = (QRectF(22, 10, 10, 10), "right")
        self.assertEqual(hit(QPointF(20, 15), [right, left]), "left")
        self.assertEqual(hit(QPointF(21.5, 15), [left, right]), "right")
        self.assertEqual(hit(QPointF(8, 22), [left, right]), "left")
        self.assertIsNone(hit(QPointF(6, 15), [left, right]))

    def test_keyframe_hit_padding_boundaries_and_stacking(self):
        hit = self.qwidget_keyframe_module.keyframe_hit_at
        rect = QRectF(10, 10, 10, 10)
        for pos in (QPointF(7, 15), QPointF(23, 15), QPointF(15, 7), QPointF(15, 23)):
            with self.subTest(pos=pos):
                self.assertEqual(hit(pos, [(rect, "top"), (rect, "bottom")]), "top")
        for pos in (QPointF(6.9, 15), QPointF(23.1, 15), QPointF(15, 6.9), QPointF(15, 23.1)):
            self.assertIsNone(hit(pos, [(rect, "marker")]))
        self.assertIsNone(hit(QPointF(), [(None, "missing"), (QRectF(), "empty")]))
        self.assertEqual(hit(rect.center(), [(rect, "top"), (rect, "bottom")]), "top")

    def test_padded_keyframe_press_takes_priority_over_clip_resize(self):
        for x in (10, 50):
            with self.subTest(x=x):
                helper, event_cls = self.make_qwidget_assign_press_helper(resize_items=[object()])
                marker = {"rect": QRectF(x - 5, 25, 10, 10), "type": "clip"}
                helper.geometry.items = [(QRectF(10, 10, 40, 20), object(), True, "clip")]
                helper._keyframe_markers = [marker]
                helper._ensure_keyframe_markers = lambda: None
                helper._get_keyframe_at = lambda pos: (
                    self.qwidget_keyframe_module.KeyframeMixin._get_keyframe_at(helper, pos)
                )
                helper._select_marker_owner = MagicMock()
                self.qwidget_base_module.TimelineWidgetBase._assign_press_target(helper, event_cls(x, 23))
                self.assertEqual(helper._press_hit, "keyframe")
                self.assertIs(helper._press_keyframe, marker)

    def test_panel_marker_padding_preserves_point_context_and_lane_boundaries(self):
        mixin = self.qwidget_keyframe_panel_module.KeyframePanelMixin
        context = {"id": "effect1"}
        point = {"seconds": 15, "_panel_context": context}
        lane = {"lane_rect": QRectF(0, 0, 40, 20), "property": {"points": [point]}}
        helper = types.SimpleNamespace(
            _iter_panel_lanes=lambda: [lane],
            _panel_lane_padding=lambda: 2,
            keyframe_panel_painter=types.SimpleNamespace(marker_size=8),
            _panel_seconds_to_x=lambda seconds: seconds,
        )
        helper._panel_lane_at = lambda pos, include_label=False: mixin._panel_lane_at(helper, pos, include_label)
        helper._panel_marker_rect = lambda *args: mixin._panel_marker_rect(helper, *args)
        result = mixin._panel_marker_at(helper, QPointF(21, 10))
        self.assertIs(result["point"], point)
        self.assertIs(result["context"], context)
        self.assertIsNone(mixin._panel_marker_at(helper, QPointF(23, 10)))
        point["seconds"] = 40
        self.assertIsNone(mixin._panel_marker_at(helper, QPointF(41, 10)))

    def test_qwidget_cursor_ignores_item_occluded_by_ruler(self):
        helper = self.make_qwidget_cursor_helper()
        helper.ruler_height = 30.0
        helper.geometry.items = [
            (QRectF(10.0, 10.0, 40.0, 40.0), object(), True, "clip")
        ]

        self.qwidget_base_module.TimelineWidgetBase._updateCursor(
            helper, QPointF(10.0, 20.0)
        )

        self.assertIsNone(helper.cursor_value)
        self.assertTrue(helper.unset_cursor_called)

    def test_qwidget_resize_move_ignores_non_handle_press_hits(self):
        helper = types.SimpleNamespace(
            _press_hit="clip",
            _resizing_item=None,
            _last_event=types.SimpleNamespace(pos=lambda: QPointF(320.0, 20.0)),
            track_name_width=140.0,
            changed_calls=[],
            _itemResizeMove=lambda: (_ for _ in ()).throw(AssertionError("clip resize should not run")),
            _projectResizeMove=lambda: (_ for _ in ()).throw(AssertionError("project resize should not run")),
            changed=lambda value: helper.changed_calls.append(value),
        )

        self.qwidget_clip_module.ClipInteractionMixin._resizeMove(helper)

        self.assertEqual(helper.track_name_width, 140.0)
        self.assertEqual(helper.changed_calls, [])

    def test_clip_geometry_marks_string_selected_ids_for_numeric_clip_ids(self):
        module = self.geometry_clip_module

        class Helper(module.ClipGeometryMixin):
            def __init__(self):
                self.widget = types.SimpleNamespace(
                    track_name_width=140.0,
                    pixels_per_second=10.0,
                    ruler_height=40.0,
                    vertical_factor=48.0,
                    normalize_track_number=lambda value: value,
                )
                self.clip_entries = []
                self._clip_starts = []
                self._clip_max_rights = []

        clip = types.SimpleNamespace(id=42, data={"position": 1.0, "start": 0.0, "end": 3.0, "layer": 0})
        helper = Helper()
        ctx = {"track_offsets": {0: 0.0}, "spacing": 56.0, "top_margin": 0.0}
        win = types.SimpleNamespace(selected_clips=["42"])

        with patch.object(module.Clip, "filter", return_value=[clip]):
            helper._populate_clip_rects({0: 0}, ctx, win)

        self.assertEqual(len(helper.clip_entries), 1)
        self.assertTrue(helper.clip_entries[0].selected)

    def test_transition_geometry_marks_string_selected_ids_for_numeric_transition_ids(self):
        module = self.geometry_transition_module

        class Helper(module.TransitionGeometryMixin):
            def __init__(self):
                self.widget = types.SimpleNamespace(
                    track_name_width=140.0,
                    pixels_per_second=10.0,
                    ruler_height=40.0,
                    vertical_factor=48.0,
                    normalize_track_number=lambda value: value,
                )
                self.transition_entries = []
                self._transition_starts = []
                self._transition_max_rights = []

        transition = types.SimpleNamespace(id=7, data={"position": 2.0, "start": 0.0, "end": 2.0, "layer": 0})
        helper = Helper()
        ctx = {"track_offsets": {0: 0.0}, "spacing": 56.0, "top_margin": 0.0}
        win = types.SimpleNamespace(selected_transitions=["7"])

        with patch.object(module.Transition, "filter", return_value=[transition]):
            helper._populate_transition_rects({0: 0}, ctx, win)

        self.assertEqual(len(helper.transition_entries), 1)
        self.assertTrue(helper.transition_entries[0].selected)

    def test_clip_and_transition_themes_use_two_pixel_border_width(self):
        humanity = self.humanity_theme_module.HumanityDarkTimelineTheme()
        retro = self.humanity_theme_module.RetroTimelineTheme()
        cosmic = self.cosmic_theme_module.CosmicDuskTimelineTheme()

        for theme in (humanity, retro, cosmic):
            with self.subTest(theme=type(theme).__name__):
                self.assertEqual(theme.clip.border_width, 2.0)
                self.assertEqual(theme.transition.border_width, 2.0)

    def test_transition_selected_state_stays_translucent_but_brighter(self):
        painter_cls = self.transition_paint_module.TransitionPainter

        self.assertLess(painter_cls.DEFAULT_OPACITY, painter_cls.SELECTED_OPACITY)
        self.assertLess(painter_cls.SELECTED_OPACITY, 1.0)
        self.assertGreater(painter_cls.SELECTED_OVERLAY_ALPHA, 0)

    def test_transition_label_uses_friendly_resource_name(self):
        helper = types.SimpleNamespace()
        tran = types.SimpleNamespace(
            data={"reader": {"path": "/tmp/transitions/common/wipe_left_to_right.svg"}}
        )

        with patch.object(self.qwidget_base_module, "get_app", return_value=types.SimpleNamespace(_tr=lambda text: text)):
            label = self.qwidget_base_module.TimelineWidgetBase._transition_label(helper, tran)

        self.assertEqual(label, "Wipe left to right")

    def test_preview_transition_model_includes_reader_path_for_friendly_label(self):
        helper = types.SimpleNamespace()
        entry = {
            "type": "transition",
            "source_id": "/tmp/transitions/common/fade.svg",
            "position": 2.0,
            "duration": 1.5,
            "layer": 4,
        }

        model = self.qwidget_base_module.TimelineWidgetBase._preview_entry_model(helper, entry)

        self.assertEqual(model.data["reader"]["path"], "/tmp/transitions/common/fade.svg")
        self.assertEqual(model.data["position"], 2.0)
        self.assertEqual(model.data["end"], 1.5)

    def test_transition_menu_rect_uses_large_hit_target_for_dropdown_arrow(self):
        rect = QRectF(100.0, 40.0, 60.0, 24.0)
        widget = types.SimpleNamespace(
            theme=self.humanity_theme_module.HumanityDarkTimelineTheme(),
            clip_selected=QColor("red"),
        )
        painter = self.transition_paint_module.TransitionPainter(widget)

        class Helper(self.qwidget_transition_module.TransitionInteractionMixin):
            def __init__(self, transition_painter):
                self.transition_painter = transition_painter

        helper = Helper(painter)
        tran = types.SimpleNamespace(data={"title": "Fade"})
        hit_rect = helper._transition_menu_rect(rect, tran)
        container_rect, _hit_rect, _scaled_arrow, arrow_rect, _title = painter.transition_menu_geometry(rect, tran)

        self.assertFalse(hit_rect.isNull())
        self.assertFalse(container_rect.isNull())
        self.assertFalse(arrow_rect.isNull())
        self.assertAlmostEqual(hit_rect.x(), rect.x())
        self.assertAlmostEqual(hit_rect.center().y(), rect.center().y())
        self.assertAlmostEqual(hit_rect.width(), container_rect.width())
        self.assertAlmostEqual(hit_rect.height(), container_rect.height())
        self.assertGreater(hit_rect.width(), arrow_rect.width())
        self.assertGreaterEqual(hit_rect.height(), arrow_rect.height())

    def test_qwidget_pending_transition_menu_release_opens_without_drag_threshold(self):
        helper = self.make_qwidget_pending_transition_menu_helper()
        tran = types.SimpleNamespace(id="T1")
        helper._transition_text_rects = [
            {"rect": QRectF(10.0, 10.0, 36.0, 18.0), "transition": tran, "open_menu": True}
        ]

        self.assertTrue(helper._begin_pending_transition_menu_click(QPointF(20.0, 20.0)))
        helper._update_pending_transition_menu_drag(QPointF(21.0, 20.0))

        opened = helper._handle_pending_transition_menu_release(QPointF(20.0, 20.0))

        self.assertTrue(opened)
        self.assertEqual(helper.selected, [("T1", "transition", True)])
        self.assertEqual(helper.menu_calls, ["T1"])

    def test_qwidget_pending_transition_menu_release_ignores_drag_motion(self):
        helper = self.make_qwidget_pending_transition_menu_helper()
        tran = types.SimpleNamespace(id="T1")
        helper._transition_text_rects = [
            {"rect": QRectF(10.0, 10.0, 36.0, 18.0), "transition": tran, "open_menu": True}
        ]

        self.assertTrue(helper._begin_pending_transition_menu_click(QPointF(20.0, 20.0)))
        helper._update_pending_transition_menu_drag(
            QPointF(20.0 + QApplication.startDragDistance(), 20.0)
        )

        opened = helper._handle_pending_transition_menu_release(
            QPointF(20.0 + QApplication.startDragDistance(), 20.0)
        )

        self.assertFalse(opened)
        self.assertEqual(helper.selected, [])
        self.assertEqual(helper.menu_calls, [])

    def test_transition_painter_border_width_does_not_change_geometry_or_snap_edges(self):
        module = self.geometry_transition_module
        snap_module = importlib.import_module("windows.views.timeline_backend.snap")

        class GeometryHelper(module.TransitionGeometryMixin):
            def __init__(self, widget):
                self.widget = widget
                self.transition_entries = []
                self._transition_starts = []
                self._transition_max_rights = []

        widget = types.SimpleNamespace(
            theme=self.humanity_theme_module.HumanityDarkTimelineTheme(),
            track_name_width=140.0,
            pixels_per_second=10.0,
            ruler_height=40.0,
            vertical_factor=48.0,
            normalize_track_number=lambda value: value,
            scrollbar_position=(0.0, 1.0, 200.0, 200.0),
            _snap_ignore_ids=set(),
            _snap_active_targets={},
            snap_tolerance_px=12.0,
            current_frame=1.0,
            fps_float=24.0,
        )
        geometry = GeometryHelper(widget)
        transition = types.SimpleNamespace(
            id="T1",
            data={"position": 2.0, "start": 0.0, "end": 5.0, "layer": 0},
        )
        ctx = {"track_offsets": {0: 0.0}, "spacing": 56.0, "top_margin": 0.0}
        win = types.SimpleNamespace(selected_transitions=[])

        with patch.object(module.Transition, "filter", return_value=[transition]):
            geometry._populate_transition_rects({0: 0}, ctx, win)

        rect = geometry.transition_entries[0].rect

        class GeometryStub:
            marker_rects = []

            def ensure(self):
                return None

            def iter_clips(self, viewport=False):
                return []

            def iter_transitions(self, viewport=False):
                return [(rect, transition, False)]

        painter = self.transition_paint_module.TransitionPainter(widget)
        self.assertEqual(painter.border_width, 2.0)
        self.assertAlmostEqual(rect.left(), 160.0)
        self.assertAlmostEqual(rect.right(), 210.0)

        snap = snap_module.SnapHelper(widget, GeometryStub())
        targets = snap._target_edges_px(viewport=False)
        self.assertIn(rect.left(), targets)
        self.assertIn(rect.right(), targets)

    def test_panel_add_property_only_enables_for_an_available_hidden_row(self):
        from windows.views.timeline_backend.qwidget.keyframe_panel import KeyframePanelMixin

        panel = {"properties": [{"key": "alpha"}], "available_properties": [{"key": "alpha"}]}
        widget = types.SimpleNamespace(_panel_properties={1: panel})
        can_add = KeyframePanelMixin._panel_can_add_property
        self.assertFalse(can_add(widget, 2))
        self.assertFalse(can_add(widget, 1))
        panel["available_properties"].append({"key": "scale_x"})
        self.assertTrue(can_add(widget, 1))

    def test_vertical_scroll_anchor_keeps_its_pixel_offset_when_panels_resize(self):
        widget = types.SimpleNamespace(
            v_scrollbar_position=[0.25, 0.5, 400.0, 100.0],
            ruler_height=40.0, scroll_bar_thickness=12.0, width=lambda: 300,
        )
        geometry = self.geometry_base_module.GeometryBase(widget)

        geometry.preserve_vertical_scroll()
        self.assertEqual(geometry._update_vertical_scrollbar(500.0, 100.0), 100.0)
        self.assertAlmostEqual(widget.v_scrollbar_position[0], 0.2)
        self.assertAlmostEqual(widget.v_scrollbar_position[1], 0.4)

        geometry.preserve_vertical_scroll()
        self.assertAlmostEqual(geometry._update_vertical_scrollbar(160.0, 100.0), 60.0)
        # The anchor is consumed during layout, so later scrolling still works.
        widget.v_scrollbar_position[0] = 0.1
        self.assertEqual(geometry._update_vertical_scrollbar(500.0, 100.0), 50.0)

    def test_marker_icon_viewport_ignores_vertical_track_scroll(self):
        widget = types.SimpleNamespace(
            track_name_width=140.0,
            ruler_height=40.0,
            scroll_bar_thickness=15.0,
            scrollbar_position=[0.2, 0.7, 500.0, 250.0],
            v_scrollbar_position=[0.25, 0.5, 400.0, 100.0],
            width=lambda: 405.0,
            height=lambda: 155.0,
            h_scroll_offset=0.0,
        )
        geometry = self.geometry_base_module.GeometryBase(widget)
        geometry.marker_rects = [{
            "line_rect": QRectF(190.0, 40.0, 0.5, 400.0),
            "icon_rect": QRectF(184.0, 26.0, 12.0, 14.0),
            "hit_rect": QRectF(180.0, 22.0, 20.0, 22.0),
        }]

        marker = next(geometry.iter_markers())

        self.assertAlmostEqual(marker["icon_rect"].x(), 84.0)
        self.assertAlmostEqual(marker["icon_rect"].y(), 26.0)
        self.assertAlmostEqual(marker["hit_rect"].x(), 80.0)
        self.assertAlmostEqual(marker["hit_rect"].y(), 22.0)
        self.assertAlmostEqual(widget.h_scroll_offset, 100.0)

    def test_playback_cache_paints_fixed_lane_background(self):
        image = QImage(140, 80, QImage.Format_ARGB32)
        image.fill(QColor("#00ff00"))
        widget = types.SimpleNamespace(
            theme=types.SimpleNamespace(
                playback_cache_color=QColor("#0000ff"),
                playback_cache_height=5.0,
                track=types.SimpleNamespace(
                    background=QColor("#ff0000"),
                    background2=QColor(),
                ),
            ),
            _playback_cache_ranges=[(0.0, 50.0)],
            pixels_per_second=1.0,
            track_name_width=20.0,
            ruler_height=10.0,
            scroll_bar_thickness=0.0,
            track_margin_top=8.0,
            h_scroll_offset=0.0,
            width=lambda: 140,
            height=lambda: 80,
        )
        painter_obj = self.cache_paint_module.PlaybackCachePainter(widget)

        painter = QPainter(image)
        try:
            painter_obj.paint(painter)
        finally:
            painter.end()

        self.assertEqual(image.pixelColor(30, 12).name(), "#0000ff")
        self.assertEqual(image.pixelColor(90, 12).name(), "#ff0000")
        self.assertEqual(image.pixelColor(30, 16).name(), "#ff0000")
        self.assertEqual(image.pixelColor(30, 19).name(), "#00ff00")

    def test_retro_ruler_cache_seam_at_fractional_ui_scales(self):
        theme = self.humanity_theme_module.RetroTimelineTheme()
        project = {"duration": 300, "fps": {"num": 30, "den": 1}}
        app = types.SimpleNamespace(project=types.SimpleNamespace(get=project.get))
        widget = types.SimpleNamespace(
            theme=theme, track_name_width=140, ruler_height=39,
            hasFocus=lambda: False,
            track_margin_top=8, scroll_bar_thickness=6,
            pixels_per_second=10, current_frame=1, h_scroll_offset=0,
            width=lambda: 500, height=lambda: 100,
            _playback_cache_ranges=[],
        )
        with patch.object(self.ruler_paint_module, "get_app", return_value=app):
            for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
                for offset in (0.0, 1 / 3, 2 / 3):
                    with self.subTest(scale=scale, offset=offset):
                        image = QImage(1000, 200, QImage.Format_ARGB32)
                        image.fill(theme.background)
                        painter = QPainter(image)
                        try:
                            painter.scale(scale, scale)
                            painter.translate(0, offset)
                            painter.setRenderHint(QPainter.Antialiasing, True)
                            self.ruler_paint_module.RulerPainter(widget).paint(painter)
                            self.cache_paint_module.PlaybackCachePainter(widget).paint(painter)
                            self.assertTrue(painter.testRenderHint(QPainter.Antialiasing))
                        finally:
                            painter.end()
                        seam = int((widget.ruler_height + offset) * scale)
                        for x in (125, 293):  # time panel and ruler, away from ticks
                            for y in range(seam - 1, seam + 2):
                                pixel = image.pixelColor(round(x * scale), y)
                                self.assertLessEqual(pixel.red(), theme.ruler.background2.red() + 1)

    def test_qwidget_ctrl_mouse_zoom_starts_on_ctrl_middle_press(self):
        helper, _event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        pos = QPointF(20.0, 120.0)

        started = self.qwidget_base_module.TimelineWidgetBase._start_ctrl_mouse_zoom(helper, pos)

        self.assertTrue(started)
        self.assertTrue(helper._ctrl_zooming)
        self.assertTrue(helper.mouse_dragging)
        self.assertEqual(helper._ctrl_zoom_anchor_y, 120.0)
        self.assertEqual(helper._zoom_playhead_anchor, ("captured", 75.0))
        self.assertTrue(helper._zoom_anchor_locked)
        self.assertEqual(helper.zoom_steps, [])

    def test_qwidget_ctrl_mouse_zoom_moves_up_to_zoom_in(self):
        helper, event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        helper._ctrl_zooming = True
        helper._ctrl_zoom_anchor_y = 120.0
        event = event_cls(100.0)

        handled = self.qwidget_base_module.TimelineWidgetBase._handle_ctrl_mouse_zoom(helper, event)

        self.assertTrue(handled)
        self.assertTrue(event.accepted)
        self.assertEqual(helper._ctrl_zoom_anchor_y, 100.0)
        self.assertEqual(helper.capture_calls, 0)
        self.assertEqual(len(helper.zoom_steps), 1)
        self.assertAlmostEqual(helper.zoom_steps[0][0], 0.5)
        self.assertFalse(helper.zoom_steps[0][1])
        self.assertFalse(helper.is_auto_center)
        self.assertEqual(helper._pending_zoom_emit, 12.0)
        self.assertEqual(helper._zoom_emit_timer.started, 1)

    def test_qwidget_ctrl_mouse_zoom_requires_middle_button_and_ctrl(self):
        helper, event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        helper._ctrl_zooming = True
        helper._ctrl_zoom_anchor_y = 120.0
        event = event_cls(90.0, buttons=Qt.LeftButton)

        handled = self.qwidget_base_module.TimelineWidgetBase._handle_ctrl_mouse_zoom(helper, event)

        self.assertFalse(handled)
        self.assertFalse(event.accepted)
        self.assertIsNone(helper._ctrl_zoom_anchor_y)
        self.assertFalse(helper._ctrl_zooming)
        self.assertEqual(helper.zoom_steps, [])

    def test_qwidget_ctrl_mouse_zoom_finish_releases_cursor(self):
        helper, _event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        helper._ctrl_zooming = True
        helper._ctrl_zoom_anchor_y = 120.0
        helper.mouse_dragging = True

        self.qwidget_base_module.TimelineWidgetBase._finish_ctrl_mouse_zoom(helper)

        self.assertFalse(helper._ctrl_zooming)
        self.assertIsNone(helper._ctrl_zoom_anchor_y)
        self.assertIsNone(helper._zoom_playhead_anchor)
        self.assertFalse(helper._zoom_anchor_locked)
        self.assertFalse(helper.mouse_dragging)
        self.assertEqual(helper.viewport_reset_calls, 1)
        self.assertEqual(helper.update_calls, 1)

    def test_qwidget_ctrl_mouse_zoom_release_finishes_gesture(self):
        helper, _event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        helper._ctrl_zooming = True
        helper._ctrl_zoom_anchor_y = 120.0
        helper._zoom_playhead_anchor = ("captured", 75.0)
        helper._zoom_anchor_locked = True
        helper.mouse_dragging = True
        release = types.SimpleNamespace(
            button=lambda: Qt.MiddleButton,
            pos=lambda: QPointF(20.0, 100.0),
            accept=lambda: setattr(release, "accepted", True),
        )
        release.accepted = False

        self.qwidget_base_module.TimelineWidgetBase.mouseReleaseEvent(helper, release)

        self.assertTrue(release.accepted)
        self.assertFalse(helper._ctrl_zooming)
        self.assertIsNone(helper._ctrl_zoom_anchor_y)
        self.assertIsNone(helper._zoom_playhead_anchor)
        self.assertFalse(helper._zoom_anchor_locked)
        self.assertFalse(helper.mouse_dragging)
        self.assertEqual(helper.viewport_reset_calls, 1)

    def test_qwidget_pointer_snapshot_outlives_the_qt_event(self):
        import qt_api
        from qt_api import QEvent, QMouseEvent

        event = QMouseEvent(
            QEvent.MouseMove, QPointF(12.0, 40.0), Qt.LeftButton, Qt.LeftButton, Qt.ShiftModifier)
        snapshot = self.qwidget_base_module._PointerSnapshot(event)

        # Qt frees each event after its handler returns. A nested processEvents()
        # during batch clip updates used to leave _last_event pointing at one.
        _backend, sip_like = qt_api._load_sip_like()
        sip_like.delete(event)

        self.assertEqual(snapshot.position(), QPointF(12.0, 40.0))
        self.assertEqual(snapshot.pos().x(), 12)
        self.assertEqual(snapshot.button(), Qt.LeftButton)
        self.assertEqual(snapshot.buttons(), Qt.LeftButton)
        self.assertEqual(snapshot.modifiers(), Qt.ShiftModifier)

    def test_qwidget_release_stores_a_snapshot_not_the_qt_event(self):
        from qt_api import QEvent, QMouseEvent

        helper, _event_cls, _wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        helper._ctrl_zooming = True
        helper._ctrl_zoom_anchor_y = 120.0
        release = QMouseEvent(
            QEvent.MouseButtonRelease, QPointF(20.0, 100.0), Qt.MiddleButton, Qt.NoButton, Qt.NoModifier)

        self.qwidget_base_module.TimelineWidgetBase.mouseReleaseEvent(helper, release)

        self.assertIsNot(helper._last_event, release)
        self.assertEqual(helper._last_event.position(), QPointF(20.0, 100.0))
        self.assertEqual(helper._last_event.button(), Qt.MiddleButton)

    def test_qwidget_ctrl_wheel_zoom_preserves_viewport_anchor(self):
        helper, _event_cls, wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        event = wheel_event_cls(120.0)

        self.qwidget_base_module.TimelineWidgetBase.wheelEvent(helper, event)

        self.assertTrue(event.accepted)
        self.assertFalse(event.ignored)
        self.assertEqual(helper.capture_calls, 1)
        self.assertEqual(helper._zoom_playhead_anchor, ("captured", 75.0))
        self.assertTrue(helper._zoom_anchor_locked)
        self.assertEqual(helper.zoom_steps, [(1.0, False)])
        self.assertFalse(helper.is_auto_center)
        self.assertEqual(helper._pending_zoom_emit, 12.0)
        self.assertEqual(helper._zoom_emit_timer.started, 1)

    def test_qwidget_shift_wheel_scrolls_horizontally(self):
        helper, _event_cls, wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        event = wheel_event_cls(-120.0, modifiers=Qt.ShiftModifier)
        app = types.SimpleNamespace(
            window=types.SimpleNamespace(
                TimelineScrolled=types.SimpleNamespace(
                    emit=lambda positions: helper.timeline_scrolled.append(list(positions))
                )
            )
        )

        with patch.object(self.qwidget_base_module, "get_app", return_value=app):
            self.qwidget_base_module.TimelineWidgetBase.wheelEvent(helper, event)
            helper._hscroll_timer.active = False
            self.qwidget_base_module.TimelineWidgetBase._flush_pending_horizontal_scroll(helper)

        self.assertTrue(event.accepted)
        self.assertFalse(event.ignored)
        self.assertEqual(helper._hscroll_timer.started, 1)
        self.assertAlmostEqual(helper.scrollbar_position[0], 0.24)
        self.assertAlmostEqual(helper.scrollbar_position[1], 0.64)
        self.assertAlmostEqual(helper.h_scroll_offset, 96.0)
        self.assertFalse(helper.is_auto_center)
        self.assertEqual(helper.geometry_marked_dirty, 1)
        self.assertEqual(helper.scrollbar_updates, 1)
        self.assertEqual(helper.viewport_reset_calls, 1)
        self.assertEqual(helper.update_calls, 1)
        self.assertEqual(len(helper.timeline_scrolled), 1)
        self.assertAlmostEqual(helper.timeline_scrolled[0][0], 0.24)
        self.assertAlmostEqual(helper.timeline_scrolled[0][1], 0.64)
        self.assertEqual(helper.timeline_scrolled[0][2:], [400.0, 100.0])

    def test_qwidget_tilt_wheel_scrolls_horizontally_without_shift(self):
        helper, _event_cls, wheel_event_cls = self.make_qwidget_ctrl_zoom_helper()
        event = wheel_event_cls(0.0, modifiers=Qt.NoModifier, x_delta=-120.0)
        app = types.SimpleNamespace(
            window=types.SimpleNamespace(
                TimelineScrolled=types.SimpleNamespace(
                    emit=lambda positions: helper.timeline_scrolled.append(list(positions))
                )
            )
        )

        with patch.object(self.qwidget_base_module, "get_app", return_value=app):
            self.qwidget_base_module.TimelineWidgetBase.wheelEvent(helper, event)
            helper._hscroll_timer.active = False
            self.qwidget_base_module.TimelineWidgetBase._flush_pending_horizontal_scroll(helper)

        self.assertTrue(event.accepted)
        self.assertFalse(event.ignored)
        self.assertEqual(helper._hscroll_timer.started, 1)
        self.assertAlmostEqual(helper.scrollbar_position[0], 0.24)
        self.assertAlmostEqual(helper.scrollbar_position[1], 0.64)

    def test_qwidget_set_zoom_factor_keeps_playhead_at_existing_viewport_ratio(self):
        helper = types.SimpleNamespace()
        helper.zoom_factor = 10.0
        helper._zoom_playhead_anchor = (4.0, 75.0)
        helper._zoom_anchor_locked = False
        helper._external_zoom_span = None
        helper._suspend_changed_update = 0
        helper.scrollbar_position = [0.20, 0.60, 400.0, 100.0]
        helper.pixels_per_second = 20.0
        helper.is_auto_center = True
        helper.fps_float = 24.0
        helper.current_frame = 97
        helper.win = types.SimpleNamespace(sliderZoomWidget=None)
        helper.changed = lambda _value: None
        helper.update = lambda: None
        helper._emit_zoom_signals = lambda _positions: None
        helper._schedule_viewport_thumbnail_reset = lambda: None
        helper._clamp_zoom_factor = lambda value: self.qwidget_base_module.TimelineWidgetBase._clamp_zoom_factor(helper, value)
        helper._current_project_duration = lambda: 10.0
        helper._center_on_seconds = lambda *args, **kwargs: None

        app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: 100.0 if key == "tick_pixels" else None))
        with patch.object(self.qwidget_base_module, "get_app", return_value=app):
            self.qwidget_base_module.TimelineWidgetBase.setZoomFactor(helper, 5.0, emit=False)

        self.assertAlmostEqual(helper.scrollbar_position[0], 0.025)
        self.assertAlmostEqual(helper.scrollbar_position[1], 0.525)
        self.assertAlmostEqual(helper.h_scroll_offset, 5.0)
        self.assertIsNone(helper._zoom_playhead_anchor)

    def test_qwidget_set_zoom_factor_keeps_locked_playhead_anchor_for_gesture(self):
        helper = types.SimpleNamespace()
        helper.zoom_factor = 10.0
        helper._zoom_playhead_anchor = (4.0, 75.0)
        helper._zoom_anchor_locked = True
        helper._ctrl_zooming = False
        helper._external_zoom_span = None
        helper._suspend_changed_update = 0
        helper.scrollbar_position = [0.20, 0.60, 400.0, 100.0]
        helper.pixels_per_second = 20.0
        helper.is_auto_center = True
        helper.fps_float = 24.0
        helper.current_frame = 97
        helper.win = types.SimpleNamespace(sliderZoomWidget=None)
        helper.changed = lambda _value: None
        helper.update = lambda: None
        helper._emit_zoom_signals = lambda _positions: None
        helper._schedule_viewport_thumbnail_reset = lambda: None
        helper._clamp_zoom_factor = lambda value: self.qwidget_base_module.TimelineWidgetBase._clamp_zoom_factor(helper, value)
        helper._current_project_duration = lambda: 10.0
        helper._center_on_seconds = lambda *args, **kwargs: None

        app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: 100.0 if key == "tick_pixels" else None))
        with patch.object(self.qwidget_base_module, "get_app", return_value=app):
            self.qwidget_base_module.TimelineWidgetBase.setZoomFactor(helper, 5.0, emit=False)

        self.assertAlmostEqual(helper.scrollbar_position[0], 0.025)
        self.assertAlmostEqual(helper.scrollbar_position[1], 0.525)
        self.assertAlmostEqual(helper.h_scroll_offset, 5.0)
        self.assertEqual(helper._zoom_playhead_anchor, (4.0, 75.0))
        self.assertFalse(helper.is_auto_center)

    def test_ruler_tick_intervals_include_intermediate_common_steps(self):
        painter = object.__new__(self.ruler_paint_module.RulerPainter)

        self.assertEqual(
            painter._nice_frame_intervals(30.0)[:8],
            [1, 2, 3, 5, 6, 10, 15, 30],
        )
        self.assertIn(30, painter._nice_frame_intervals(30.0))
        self.assertIn(12, painter._nice_frame_intervals(24.0))

    def test_ruler_tick_picker_avoids_large_density_drop_near_threshold(self):
        painter = object.__new__(self.ruler_paint_module.RulerPainter)

        self.assertEqual(painter._frames_per_tick(210.0, 30.0), 10)
        self.assertEqual(painter._frames_per_tick(190.0, 30.0), 10)
        self.assertEqual(painter._frames_per_tick(110.0, 30.0), 15)
        self.assertEqual(painter._frames_per_tick(70.0, 30.0), 30)

    def test_playhead_scrub_snaps_to_effect_trims_in_scrolled_timeline_space(self):
        from windows.views.timeline_backend.qwidget.playhead import PlayheadMixin
        from windows.views.timeline_backend.snap import SnapHelper

        timeline = types.SimpleNamespace(
            _effects_tray=types.SimpleNamespace(track_id="track", trim_positions=lambda: {3.0, 5.0}),
            current_frame=1, fps_float=30, pixels_per_second=100,
            track_name_width=140, h_scroll_offset=240, enable_snapping=True,
            update=MagicMock(), _emit_playhead_seek=MagicMock(),
        )
        timeline.snap = SnapHelper(timeline, None)
        with patch("windows.views.timeline_backend.qwidget.playhead.get_app",
                   return_value=types.SimpleNamespace(project={"fps": {"num": 30, "den": 1}})):
            PlayheadMixin._move_playhead(timeline, 407)
            timeline._emit_playhead_seek.assert_called_with(151, start_preroll=True)
            timeline.enable_snapping = False
            PlayheadMixin._move_playhead(timeline, 407)
            timeline._emit_playhead_seek.assert_called_with(153, start_preroll=True)

    def test_qwidget_new_item_snap_uses_timeline_space_when_scrolled(self):
        recorded = {}
        helper = types.SimpleNamespace()
        helper.enable_snapping = True
        helper.track_name_width = 140.0
        helper.pixels_per_second = 10.0
        helper.drag_bbox = QRectF(0.0, 20.0, 10.0, 30.0)
        helper._snap_ignore_ids = set()
        helper.geometry = types.SimpleNamespace(ensure=lambda: None)
        helper._snap_time = lambda value: value
        helper._viewport_offsets = lambda: (80.0, 0.0)
        def snap_dx(delta):
            recorded["bbox_x"] = helper.drag_bbox.x()
            return delta
        helper.snap = types.SimpleNamespace(snap_dx=snap_dx)

        result = self.qwidget_base_module.TimelineWidgetBase._snap_new_item_start(helper, 5.0, 2.0)

        self.assertAlmostEqual(result, 5.0)
        self.assertAlmostEqual(recorded["bbox_x"], 190.0)

    def test_qwidget_group_resize_preview_updates_all_resize_items(self):
        helper = self.make_qwidget_group_resize_preview_helper()
        class DummyClip:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip_a = DummyClip("A", {"position": 1.0, "start": 0.0, "end": 2.0, "layer": 2})
        clip_b = DummyClip("B", {"position": 4.0, "start": 0.0, "end": 3.0, "layer": 5})
        helper._resize_items = [clip_a, clip_b]
        helper._resizing_item = clip_a
        helper._resize_initial_map = {
            "A": {"initial": {"position": 1.0, "start": 0.0, "end": 2.0}},
            "B": {"initial": {"position": 4.0, "start": 0.0, "end": 3.0}},
        }

        with patch.object(self.qwidget_clip_module, "Clip", DummyClip):
            self.qwidget_clip_module.ClipInteractionMixin._itemResizeMove(helper)

        self.assertEqual(sorted(helper._resize_results.keys()), ["A", "B"])
        self.assertEqual(helper.preview_calls, [("A", 73)])
        self.assertEqual(helper.transition_preview_calls, [])
        self.assertEqual(helper.update_calls, 1)

    def test_qwidget_resize_preview_focus_item_prefers_primary_resizing_item(self):
        helper = self.make_qwidget_group_resize_preview_helper()
        clip = types.SimpleNamespace(id="C1", data={"layer": 2})
        transition = types.SimpleNamespace(id="T1", data={"layer": 5})
        helper._resize_items = [transition, clip]
        helper._resizing_item = clip

        focus = self.qwidget_clip_module.ClipInteractionMixin._resize_preview_focus_item(helper)

        self.assertIs(focus, clip)

    def test_qwidget_group_resize_preview_uses_shared_left_edge_for_mixed_items(self):
        helper = self.make_qwidget_shared_resize_math_helper()
        class DummyTransition:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip = types.SimpleNamespace(id="C1", data={"position": 55.0, "start": 0.0, "end": 2.0})
        transition = DummyTransition("T1", {"position": 55.0, "start": 0.5, "end": 2.5})
        helper._resize_items = [transition, clip]
        helper._resizing_item = transition
        helper._resize_initial_map = {
            "T1": {
                "initial": {"position": 55.0, "start": 0.5, "end": 2.5, "duration": 2.0},
                "world_rect": QRectF(55.0 * 30.0, 0.0, 60.0, 40.0),
                "rect": QRectF(55.0 * 30.0, 0.0, 60.0, 40.0),
                "static_mask": False,
            },
            "C1": {
                "initial": {"position": 55.0, "start": 0.0, "end": 2.0, "duration": 2.0},
                "world_rect": QRectF(55.0 * 30.0, 50.0, 60.0, 40.0),
                "rect": QRectF(55.0 * 30.0, 50.0, 60.0, 40.0),
                "max_duration": 10.0,
                "allow_left_overflow": True,
                "clip_is_single_image": True,
            },
        }
        helper._last_event = types.SimpleNamespace(pos=lambda: QPointF((54.766666666666666 * 30.0), 10.0))

        with patch.object(self.qwidget_clip_module, "Transition", DummyTransition):
            self.qwidget_clip_module.ClipInteractionMixin._itemResizeMove(helper)

        self.assertAlmostEqual(helper._resize_results["T1"]["position"], 54.766666666666666)
        self.assertAlmostEqual(helper._resize_results["C1"]["position"], 54.766666666666666)

    def test_qwidget_finish_item_resize_preserves_group_overrides_until_final_refresh(self):
        helper = self.make_qwidget_finish_resize_helper()

        class DummyClip:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip_a = DummyClip("A", {"id": "A", "position": 1.0, "start": 0.0, "end": 2.0})
        clip_b = DummyClip("B", {"id": "B", "position": 4.0, "start": 0.0, "end": 3.0})
        helper._resizing_item = clip_a
        helper._resize_items = [clip_a, clip_b]
        helper._resize_initial_map = {
            "A": {"initial": {"start": 0.0}},
            "B": {"initial": {"start": 0.0}},
        }
        helper._resize_results = {
            "A": {"start": 0.0, "end": 2.5, "position": 1.0},
            "B": {"start": 0.0, "end": 3.5, "position": 4.0},
        }
        helper._resize_new_start = 0.0
        helper._resize_new_end = 2.5
        helper._resize_new_position = 1.0
        helper._pending_clip_overrides = {"A": {"position": 1.0}, "B": {"position": 4.0}}

        with patch.object(self.qwidget_clip_module, "Clip", DummyClip):
            self.qwidget_clip_module.ClipInteractionMixin._finishItemResize(helper)

        self.assertEqual([entry["id"] for entry in helper.clip_updates], ["A", "B"])
        self.assertEqual(helper.clip_updates[0]["override_keys"], ["A", "B"])
        self.assertEqual(helper.clip_updates[1]["override_keys"], ["A", "B"])
        self.assertFalse(helper._preserve_overrides_once)
        self.assertEqual(helper._pending_clip_overrides, {})
        self.assertEqual(helper.changed_calls, 1)
        self.assertEqual(helper.refresh_keyframe_calls, 1)

    def test_qwidget_finish_item_resize_batches_multi_retime_commits(self):
        helper = self.make_qwidget_finish_resize_helper()
        helper.enable_timing = True

        class DummyClip:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip_a = DummyClip("A", {"id": "A", "position": 1.0, "start": 0.0, "end": 2.0, "ui": {"audio_data": [0.1]}})
        clip_b = DummyClip("B", {"id": "B", "position": 4.0, "start": 0.0, "end": 3.0, "ui": {"audio_data": [0.2]}})
        helper._resizing_item = clip_a
        helper._resize_items = [clip_a, clip_b]
        helper._resize_initial_map = {
            "A": {"initial": {"start": 0.0}},
            "B": {"initial": {"start": 0.0}},
        }
        helper._resize_results = {
            "A": {"start": -1.0, "end": 2.5, "position": 0.0},
            "B": {"start": -1.0, "end": 3.5, "position": 3.0},
        }
        helper._resize_new_start = -1.0
        helper._resize_new_end = 2.5
        helper._resize_new_position = 0.0
        helper._pending_clip_overrides = {"A": {"position": 0.0}, "B": {"position": 3.0}}

        retime_invocations = []

        def fake_retime_clip(clip, new_end, new_position, direction=1):
            retime_invocations.append((clip.id, new_end, new_position, direction))
            clip.data["end"] = new_end
            clip.data["position"] = new_position
            clip.data["duration"] = new_end - float(clip.data.get("start", 0.0) or 0.0)
            return True

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.qwidget_clip_module, "Clip", DummyClip))
            stack.enter_context(patch.object(self.qwidget_clip_module, "retime_clip", side_effect=fake_retime_clip))
            self.qwidget_clip_module.ClipInteractionMixin._finishItemResize(helper)

        self.assertEqual(retime_invocations, [("A", 3.5, 0.0, 1), ("B", 4.5, 3.0, 1)])
        self.assertEqual([call["id"] for call in helper.retime_calls], ["A", "B"])
        self.assertEqual(len(helper.clip_updates), 2)
        self.assertEqual(helper.clip_updates[0]["kwargs"]["ignore_refresh"], True)
        self.assertEqual(helper.clip_updates[1]["kwargs"]["ignore_refresh"], False)
        self.assertEqual(
            helper.clip_updates[0]["kwargs"]["transaction_id"],
            helper.clip_updates[1]["kwargs"]["transaction_id"],
        )
        self.assertEqual(
            helper.waveform_refresh_calls,
            [(["A", "B"], helper.clip_updates[0]["kwargs"]["transaction_id"])],
        )
        self.assertEqual(helper.changed_calls, 1)
        self.assertEqual(helper.refresh_keyframe_calls, 1)

    def test_qwidget_finish_item_resize_preserves_shared_right_edge_after_snapping(self):
        helper = self.make_qwidget_finish_resize_helper()
        frame = 1.0 / 24.0

        class DummyClip:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        class DummyTransition:
            def __init__(self, item_id, data):
                self.id = item_id
                self.data = data

        clip = DummyClip("C1", {"id": "C1", "position": 0.0, "start": 0.0, "end": frame, "ui": {}})
        transition = DummyTransition(
            "T1",
            {"id": "T1", "position": 0.0, "start": frame / 2.0, "end": frame * 1.5, "duration": frame},
        )
        helper._resizing_item = clip
        helper._resize_edge = "left"
        helper._resize_items = [clip, transition]
        helper._resize_initial_map = {
            "C1": {"initial": {"start": 0.0, "end": frame, "position": 0.0}},
            "T1": {"initial": {"start": frame / 2.0, "end": frame * 1.5, "position": 0.0}, "static_mask": False},
        }
        helper._resize_results = {
            "C1": {"start": 0.0, "end": frame, "position": 0.0},
            "T1": {"start": frame / 2.0, "end": frame * 1.5, "position": 0.0},
        }
        helper._snap_time = lambda value: round(value * 24.0) / 24.0

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.qwidget_clip_module, "Clip", DummyClip))
            stack.enter_context(patch.object(self.qwidget_clip_module, "Transition", DummyTransition))
            self.qwidget_clip_module.ClipInteractionMixin._finishItemResize(helper)

        clip_right = clip.data["position"] + (clip.data["end"] - clip.data["start"])
        transition_right = transition.data["position"] + (transition.data["end"] - transition.data["start"])
        self.assertAlmostEqual(clip_right, transition_right)
        self.assertEqual(clip_right, frame)

    def test_qwidget_active_resize_item_helper_matches_group_members(self):
        helper = self.make_qwidget_group_resize_preview_helper()
        clip_a = types.SimpleNamespace(id="A", data={})
        clip_b = types.SimpleNamespace(id="B", data={})
        helper._resize_items = [clip_a]
        helper._resizing_item = clip_a

        self.assertTrue(self.qwidget_clip_module.ClipInteractionMixin._is_active_resize_item(helper, clip_a))
        self.assertFalse(self.qwidget_clip_module.ClipInteractionMixin._is_active_resize_item(helper, clip_b))

    def test_clip_painter_trim_preview_helper_accepts_group_resize_items(self):
        painter = self.make_clip_painter()
        clip = types.SimpleNamespace(id="C1", data={})
        painter.w._pending_clip_overrides = {
            "C1": {"start": 0.0, "end": 2.0, "position": 1.0, "scale": False}
        }
        painter.w._press_hit = "clip-edge"
        painter.w.clip_has_pending_override = lambda candidate: getattr(candidate, "id", None) == "C1"
        painter.w._is_active_resize_item = lambda candidate: getattr(candidate, "id", None) == "C1"

        self.assertTrue(painter._is_trim_preview_active(clip))

    def test_qwidget_resize_targets_only_include_shared_outer_edge_items(self):
        Helper = self.make_qwidget_resize_target_helper()
        item_a = types.SimpleNamespace(id="A", data={"position": 2.0, "start": 0.0, "end": 3.0})
        item_b = types.SimpleNamespace(id="B", data={"position": 2.0, "start": 0.0, "end": 5.0})
        item_c = types.SimpleNamespace(id="C", data={"position": 5.0, "start": 0.0, "end": 2.0})
        helper = Helper([
            (QRectF(), item_a, True, "clip"),
            (QRectF(), item_b, True, "clip"),
            (QRectF(), item_c, True, "clip"),
        ])

        left_targets = self.qwidget_clip_module.ClipInteractionMixin._resize_targets_for_item(
            helper, item_a, "left"
        )
        right_targets = self.qwidget_clip_module.ClipInteractionMixin._resize_targets_for_item(
            helper, item_b, "right"
        )

        self.assertEqual([item.id for item in left_targets], ["A", "B"])
        self.assertEqual([item.id for item in right_targets], ["B", "C"])

    def test_qwidget_resize_targets_include_mixed_clip_and_transition_on_shared_edge(self):
        Helper = self.make_qwidget_resize_target_helper()
        transition_a = types.SimpleNamespace(id="T1", data={"position": 2.0, "start": 0.0, "end": 3.0})
        clip = types.SimpleNamespace(id="C1", data={"position": 2.0, "start": 1.0, "end": 4.0})
        transition_b = types.SimpleNamespace(id="T2", data={"position": 2.0, "start": 0.0, "end": 5.0})
        helper = Helper([
            (QRectF(), transition_a, True, "transition"),
            (QRectF(), clip, True, "clip"),
            (QRectF(), transition_b, True, "transition"),
        ])

        targets = self.qwidget_clip_module.ClipInteractionMixin._resize_targets_for_item(
            helper, transition_a, "left"
        )

        self.assertEqual([item.id for item in targets], ["T1", "C1", "T2"])

    def test_qwidget_resize_targets_tolerate_one_frame_mixed_edge_drift(self):
        Helper = self.make_qwidget_resize_target_helper()
        helper = Helper([
            (
                QRectF(),
                types.SimpleNamespace(id="T1", data={"position": 0.0, "start": 0.0, "end": 5.0}),
                True,
                "transition",
            ),
            (
                QRectF(),
                types.SimpleNamespace(id="C1", data={"position": 0.0, "start": 0.0, "end": 5.0 + (1.0 / 30.0)}),
                True,
                "clip",
            ),
        ])
        helper.fps_float = 30.0

        targets = self.qwidget_clip_module.ClipInteractionMixin._resize_targets_for_item(
            helper, helper.geometry.items[0][1], "right"
        )

        self.assertEqual([item.id for item in targets], ["T1", "C1"])

    def test_qwidget_resize_targets_allow_grabbed_interior_edge_in_multi_selection(self):
        Helper = self.make_qwidget_resize_target_helper()
        left = types.SimpleNamespace(id="L", data={"position": 1.0, "start": 0.0, "end": 3.0})
        middle = types.SimpleNamespace(id="M", data={"position": 3.0, "start": 0.0, "end": 2.0})
        right = types.SimpleNamespace(id="R", data={"position": 6.0, "start": 0.0, "end": 2.0})
        helper = Helper([
            (QRectF(), left, True, "clip"),
            (QRectF(), middle, True, "clip"),
            (QRectF(), right, True, "clip"),
        ])

        targets = self.qwidget_clip_module.ClipInteractionMixin._resize_targets_for_item(
            helper, middle, "left"
        )

        self.assertEqual(targets, [middle])

    def test_qwidget_assign_press_target_falls_back_to_drag_for_invalid_multi_edge(self):
        helper, event_cls = self.make_qwidget_assign_press_helper(resize_items=[])
        item = types.SimpleNamespace(id="A", data={"position": 1.0, "start": 0.0, "end": 3.0})
        helper.geometry.items = [(QRectF(10.0, 10.0, 40.0, 20.0), item, True, "clip")]

        self.qwidget_base_module.TimelineWidgetBase._assign_press_target(helper, event_cls(10.0, 20.0))

        self.assertEqual(helper._press_hit, "clip")
        self.assertIsNone(helper._resize_edge)
        self.assertEqual(helper._resize_items, [])

    def test_qwidget_assign_press_target_keeps_group_resize_for_valid_outer_edge(self):
        target_a = types.SimpleNamespace(id="A")
        target_b = types.SimpleNamespace(id="B")
        helper, event_cls = self.make_qwidget_assign_press_helper(resize_items=[target_a, target_b])
        item = types.SimpleNamespace(id="A", data={"position": 1.0, "start": 0.0, "end": 3.0})
        helper.geometry.items = [(QRectF(10.0, 10.0, 40.0, 20.0), item, True, "clip")]

        self.qwidget_base_module.TimelineWidgetBase._assign_press_target(helper, event_cls(10.0, 20.0))

        self.assertEqual(helper._press_hit, "clip-edge")
        self.assertEqual(helper._resize_edge, "left")
        self.assertEqual([item.id for item in helper._resize_items], ["A", "B"])

    def test_qwidget_assign_press_target_accepts_exact_right_boundary_edge_hit(self):
        target = types.SimpleNamespace(id="A")
        helper, event_cls = self.make_qwidget_assign_press_helper(resize_items=[target])
        item = types.SimpleNamespace(id="A", data={"position": 1.0, "start": 0.0, "end": 3.0})
        helper.geometry.items = [(QRectF(10.0, 10.0, 40.0, 20.0), item, True, "clip")]

        self.qwidget_base_module.TimelineWidgetBase._assign_press_target(helper, event_cls(50.0, 20.0))

        self.assertEqual(helper._press_hit, "clip-edge")
        self.assertEqual(helper._resize_edge, "right")
        self.assertEqual([item.id for item in helper._resize_items], ["A"])

    def test_qwidget_assign_press_target_ignores_item_occluded_by_ruler(self):
        helper, event_cls = self.make_qwidget_assign_press_helper(resize_items=[object()])
        helper.ruler_height = 30.0
        item = types.SimpleNamespace(
            id="A", data={"position": 1.0, "start": 0.0, "end": 3.0}
        )
        helper.geometry.items = [
            (QRectF(10.0, 10.0, 40.0, 40.0), item, True, "clip")
        ]

        self.qwidget_base_module.TimelineWidgetBase._assign_press_target(
            helper, event_cls(10.0, 20.0)
        )

        self.assertEqual(helper._press_hit, "ruler")
        self.assertIsNone(helper._resizing_item)
        self.assertEqual(helper._resize_items, [])

    def test_scrollbar_handles_win_over_obscured_items_and_keyframes(self):
        base = self.qwidget_base_module.TimelineWidgetBase
        for kind in ("clip", "transition"):
            for pos, expected in ((QPointF(400, 245), "h-scroll"),
                                  (QPointF(895, 100), "v-scroll")):
                with self.subTest(kind=kind, scrollbar=expected):
                    helper, event_cls = self.make_qwidget_assign_press_helper([object()])
                    helper.track_name_width = 100
                    helper.ruler_height = 30
                    helper.scroll_bar_rect = QRectF(100, 240, 500, 10)
                    helper.v_scroll_bar_rect = QRectF(890, 30, 10, 150)
                    helper.scrollbar_position = [0.0, 0.5, 1580.0, 790.0]
                    helper.v_scrollbar_position = [0.0, 0.5, 420.0, 210.0]
                    helper.scroll_bar_dragging = False
                    helper.v_scroll_bar_dragging = False
                    # The hidden item edge and a padded keyframe both overlap
                    # the scrollbar. Neither may claim this press.
                    helper.geometry.items = [
                        (QRectF(pos.x(), pos.y() - 20, 100, 80), object(), True, kind)
                    ]
                    helper._get_keyframe_at = lambda pos: self.fail("Hidden keyframe hit")
                    helper.geometry.widget = helper
                    helper.geometry.ensure = lambda: None
                    helper.geometry.iter_tracks = lambda: []
                    helper._hitTest = lambda pos: self.geometry_base_module.GeometryBase.hit(
                        helper.geometry, pos)

                    self.assertEqual(helper._hitTest(pos), expected)
                    base._assign_press_target(helper, event_cls(pos.x(), pos.y()))
                    self.assertEqual(helper._press_hit, expected)
                    self.assertIsNone(helper._resizing_item)
                    self.assertEqual(helper._resize_items, [])
                    self.assertTrue(base._start_scroll_drag_if_needed(helper, pos))
                    self.assertEqual(helper.scroll_bar_dragging, expected == "h-scroll")
                    self.assertEqual(helper.v_scroll_bar_dragging, expected == "v-scroll")

    def test_scrollbar_tracks_and_corner_do_not_hit_hidden_clips(self):
        helper, _ = self.make_qwidget_assign_press_helper()
        helper.track_name_width = 100
        helper.ruler_height = 30
        helper.scroll_bar_rect = QRectF(100, 240, 200, 10)
        helper.v_scroll_bar_rect = QRectF(890, 30, 10, 80)
        helper.geometry.widget = helper
        helper.geometry.ensure = lambda: None
        helper.geometry.items = [(QRectF(100, 30, 900, 250), object(), True, "clip")]
        for pos in (QPointF(500, 245), QPointF(895, 200), QPointF(895, 245)):
            with self.subTest(pos=pos):
                self.assertFalse(helper._is_timeline_content_pos(pos))
                self.assertEqual(
                    self.geometry_base_module.GeometryBase.hit(helper.geometry, pos), "background")
        self.assertTrue(helper._is_timeline_content_pos(QPointF(500, 100)))
        self.assertEqual(self.geometry_base_module.GeometryBase.hit(
            helper.geometry, QPointF(500, 100)), "clip")

    def test_qwidget_pending_clip_menu_release_opens_without_drag_threshold(self):
        helper = self.make_qwidget_pending_clip_menu_helper()
        clip = types.SimpleNamespace(id="C1")
        helper._clip_text_rects = [
            {"rect": QRectF(10.0, 10.0, 48.0, 18.0), "clip": clip, "open_menu": True}
        ]

        self.assertTrue(helper._begin_pending_clip_menu_click(QPointF(20.0, 20.0)))
        helper._update_pending_clip_menu_drag(QPointF(21.0, 20.0))

        opened = helper._handle_pending_clip_menu_release(QPointF(20.0, 20.0))

        self.assertTrue(opened)
        self.assertEqual(helper.selected, [("C1", "clip", True)])
        self.assertEqual(helper.menu_calls, ["C1"])

    def test_qwidget_pending_clip_menu_release_ignores_drag_motion(self):
        helper = self.make_qwidget_pending_clip_menu_helper()
        clip = types.SimpleNamespace(id="C1")
        helper._clip_text_rects = [
            {"rect": QRectF(10.0, 10.0, 48.0, 18.0), "clip": clip, "open_menu": True}
        ]

        self.assertTrue(helper._begin_pending_clip_menu_click(QPointF(20.0, 20.0)))
        helper._update_pending_clip_menu_drag(
            QPointF(20.0 + QApplication.startDragDistance(), 20.0)
        )

        opened = helper._handle_pending_clip_menu_release(
            QPointF(20.0 + QApplication.startDragDistance(), 20.0)
        )

        self.assertFalse(opened)
        self.assertEqual(helper.selected, [])
        self.assertEqual(helper.menu_calls, [])

    def test_ripple_slice_only_cuts_items_crossing_playhead(self):
        for model_name in ('Clip', 'Transition'):
            for reverse in (False, True):
                with self.subTest(model=model_name, reverse=reverse):
                    helper = self.make_slice_helper()
                    items = {
                        name: types.SimpleNamespace(
                            id=name, data=dict(id=name, position=position, layer=1,
                                               start=0.0, end=5.0, duration=5.0),
                            save=lambda: None)
                        for name, position in (('left', 0.0), ('right', 5.0))
                    }
                    updated = []
                    helper.update_clip_data = lambda data, **kwargs: updated.append(copy.deepcopy(data))
                    helper.update_transition_data = helper.update_clip_data
                    helper.ripple_delete_gap = lambda *args: self.timeline_module.TimelineView.ripple_delete_gap(helper, *args)
                    app = types.SimpleNamespace(
                        project=types.SimpleNamespace(get=lambda key: {
                            'fps': {'num': 24, 'den': 1}, 'layers': []}[key]),
                        updates=types.SimpleNamespace(transaction_id=None),
                        window=types.SimpleNamespace(IgnoreUpdates=types.SimpleNamespace(emit=lambda *args: None)))
                    ids = list(items)
                    if reverse:
                        ids.reverse()
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(self.timeline_module, 'get_app', return_value=app))
                        for name in ('Clip', 'Transition'):
                            model = getattr(self.timeline_module, name)
                            stack.enter_context(patch.object(model, 'get', side_effect=lambda id: items[id]))
                            stack.enter_context(patch.object(model, 'filter', return_value=list(items.values()) if name == model_name else []))
                        self.timeline_module.TimelineView.Slice_Triggered(
                            helper, self.timeline_module.MenuSlice.KEEP_LEFT,
                            ids if model_name == 'Clip' else [],
                            ids if model_name == 'Transition' else [], 3.0, True)
                    self.assertEqual([data['id'] for data in updated], ['left'])
                    self.assertAlmostEqual(updated[0]['end'], 3.0 + 1/24)
                    self.assertAlmostEqual(items['right'].data['position'], 3.0 + 1/24)
                    self.assertEqual(items['right'].data['duration'], 5.0)
                    self.assertEqual(items['right'].data['end'], 5.0)

    def test_slice_triggered_keep_both_splits_transition_and_updates_duration(self):
        helper = self.make_slice_helper()
        left_transition = types.SimpleNamespace(
            id="T1",
            type="update",
            key=["effects", {"id": "T1"}],
            data={"id": "T1", "position": 10.0, "layer": 2, "start": 0.0, "end": 4.0, "duration": 4.0},
        )
        right_transition = types.SimpleNamespace(
            id="T1",
            type="update",
            key=["effects", {"id": "T1"}],
            data={"id": "T1", "position": 10.0, "layer": 2, "start": 0.0, "end": 4.0, "duration": 4.0},
        )
        saved_right = []
        right_transition.save = lambda: saved_right.append(copy.deepcopy(right_transition.data))
        left_transition.save = lambda: None
        app = types.SimpleNamespace(
            project=types.SimpleNamespace(
                get=lambda key: {"fps": {"num": 24, "den": 1}, "layers": []}[key]
            ),
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(
                IgnoreUpdates=types.SimpleNamespace(emit=lambda *_args, **_kwargs: None)
            ),
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=None))
            stack.enter_context(
                patch.object(
                    self.timeline_module.Transition,
                    "get",
                    side_effect=[left_transition, right_transition],
                )
            )
            self.timeline_module.TimelineView.Slice_Triggered(
                helper,
                self.timeline_module.MenuSlice.KEEP_BOTH,
                [],
                ["T1"],
                12.0,
            )

        self.assertEqual(helper.updated_transitions, [{"id": "T1", "position": 10.0, "layer": 2, "start": 0.0, "end": 2.0, "duration": 2.0}])
        self.assertEqual(saved_right, [{"position": 12.0, "layer": 2, "start": 2.0, "end": 4.0, "duration": 2.0}])

    def test_slice_triggered_keep_right_updates_transition_duration(self):
        helper = self.make_slice_helper()
        transition = types.SimpleNamespace(
            id="T1",
            type="update",
            key=["effects", {"id": "T1"}],
            data={"id": "T1", "position": 10.0, "layer": 2, "start": 0.0, "end": 4.0, "duration": 4.0},
            save=lambda: None,
        )
        app = types.SimpleNamespace(
            project=types.SimpleNamespace(
                get=lambda key: {"fps": {"num": 24, "den": 1}, "layers": []}[key]
            ),
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(
                IgnoreUpdates=types.SimpleNamespace(emit=lambda *_args, **_kwargs: None)
            ),
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=None))
            stack.enter_context(
                patch.object(self.timeline_module.Transition, "get", return_value=transition)
            )
            self.timeline_module.TimelineView.Slice_Triggered(
                helper,
                self.timeline_module.MenuSlice.KEEP_RIGHT,
                [],
                ["T1"],
                12.0,
            )

        self.assertEqual(
            helper.updated_transitions,
            [{"id": "T1", "position": 12.0, "layer": 2, "start": 2.0, "end": 4.0, "duration": 2.0}],
        )

    def test_qwidget_panel_keyframe_move_keeps_updates_off_timeline(self):
        helper = self.make_qwidget_panel_keyframe_drag_helper()
        event = types.SimpleNamespace(pos=lambda: QPointF(120.0, 0.0))

        self.qwidget_keyframe_panel_module.KeyframePanelMixin._panel_keyframe_move(helper, event)

        self.assertEqual(helper.update_property_calls, 1)
        self.assertEqual(helper.begin_calls, 0)
        self.assertEqual(helper.apply_calls, [])
        self.assertEqual(helper.seek_calls, [(121, False)])
        self.assertTrue(helper._dragging_panel_keyframes["moved"])
        self.assertTrue(helper._keyframes_dirty)
        self.assertEqual(helper.update_calls, 1)

    def test_qwidget_panel_keyframe_finish_commits_once_after_preview_drag(self):
        helper = self.make_qwidget_panel_keyframe_drag_helper()
        helper._dragging_panel_keyframes["moved"] = True
        helper._dragging_panel_keyframes["entries"][0]["pending_frame"] = 121
        helper._dragging_panel_keyframes["entries"][0]["pending_seconds"] = 5.0

        self.qwidget_keyframe_panel_module.KeyframePanelMixin._finish_panel_keyframe_drag(helper)

        self.assertEqual(helper.begin_calls, 1)
        self.assertEqual(helper.apply_calls, [(False, True)])
        self.assertEqual(helper.finalize_calls, [("clip", "C1")])
        self.assertEqual(helper.seek_calls, [(121, True)])
        self.assertIsNone(helper._dragging_panel_keyframes)
        self.assertFalse(helper.mouse_dragging)
        self.assertEqual(helper.release_calls, 1)

    def test_qwidget_panel_keyframe_release_keeps_absolute_drag_position(self):
        helper = self.make_qwidget_panel_keyframe_drag_helper()
        drag = helper._dragging_panel_keyframes
        drag["base_position"] = 10.0
        drag["context"] = {"position": 10.0, "clip_start": 2.0}
        drag["entries"][0].update(original_seconds=11.0, original_frame=73)
        event = types.SimpleNamespace(pos=lambda: QPointF(288.0, 0.0))

        self.qwidget_keyframe_panel_module.KeyframePanelMixin._panel_keyframe_move(helper, event)
        preview_frame = helper.seek_calls[-1][0]
        self.assertNotEqual(preview_frame, drag["anchor"]["pending_frame"])
        self.qwidget_keyframe_panel_module.KeyframePanelMixin._finish_panel_keyframe_drag(helper)

        self.assertEqual(helper.seek_calls[-1], (preview_frame, True))

    def test_panel_keyframe_release_uses_selected_anchor_at_timeline_fps(self):
        for fps in (24.0, 30000.0 / 1001.0, 60.0):
            for seconds in (0.0, 12.5):
                with self.subTest(fps=fps, seconds=seconds):
                    helper = self.make_qwidget_panel_keyframe_drag_helper()
                    drag = helper._dragging_panel_keyframes
                    drag["fps"] = fps
                    drag["moved"] = True
                    anchor = {"pending_seconds": seconds, "pending_frame": 73}
                    drag["entries"].append(anchor)
                    drag["anchor"] = anchor
                    self.qwidget_keyframe_panel_module.KeyframePanelMixin._finish_panel_keyframe_drag(helper)
                    self.assertEqual(helper.seek_calls, [(int(round(seconds * fps)) + 1, True)])
                    self.assertEqual(helper.finalize_calls, [("clip", "C1")])

    def test_panel_keyframe_release_without_movement_does_not_commit_or_seek(self):
        helper = self.make_qwidget_panel_keyframe_drag_helper()
        self.qwidget_keyframe_panel_module.KeyframePanelMixin._finish_panel_keyframe_drag(helper)
        self.assertEqual(helper.begin_calls, 0)
        self.assertEqual(helper.finalize_calls, [])
        self.assertEqual(helper.seek_calls, [])
        self.assertIsNone(helper._dragging_panel_keyframes)

    def test_frame_rounding_increment_caps_to_nearby_frames(self):
        painter = self.make_clip_painter(project_fps=30.0)

        wide_increment = painter._frame_rounding_increment(30.0, 9.917)
        medium_increment = painter._frame_rounding_increment(24.0, 2.0)
        zoomed_increment = painter._frame_rounding_increment(24.0, 0.02)

        self.assertEqual(wide_increment, 15)
        self.assertEqual(medium_increment, 12)
        self.assertEqual(zoomed_increment, 1)

    def test_frame_rounding_increment_doubles_local_rounding_before_cap(self):
        painter = self.make_clip_painter(project_fps=24.0)
        increment = painter._frame_rounding_increment(24.0, 0.2)

        self.assertEqual(increment, 10)

    def test_frame_rounding_increment_keeps_tighter_rounding_for_time_mapped_clips(self):
        painter = self.make_clip_painter(project_fps=30.0)
        clip = types.SimpleNamespace(
            data={
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 52.2, "video_length": 1252},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1566}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 1567, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            }
        )

        increment = painter._frame_rounding_increment(24.0, 2.0, clip=clip, project_fps=30.0)

        self.assertEqual(increment, 6)

    def test_timing_resize_preview_stretches_cached_clip_render(self):
        painter, clip, full_rect, segment_rect = self.make_timing_preview_painter()

        result = painter._clip_pixmap(full_rect, segment_rect, clip)

        self.assertIsNotNone(result)
        pix, blur, icons, pending, text_entry = result
        self.assertEqual(blur, 0.0)
        self.assertEqual(pix.width(), 144)
        self.assertEqual(pix.height(), 40)
        self.assertEqual(icons, [])
        self.assertFalse(pending)
        self.assertIsNone(text_entry)

    def test_timing_resize_preview_preserves_logical_height_on_hidpi_pixmaps(self):
        painter, clip, full_rect, segment_rect = self.make_timing_preview_painter(current_width=144.0)
        hidpi_pix = self.clip_paint_module.QPixmap(144, 80)
        hidpi_pix.fill(QColor("green"))
        hidpi_pix.setDevicePixelRatio(2.0)
        painter._retime_preview_cache["C1"] = {"pix": hidpi_pix, "blur": 0.0}

        result = painter._clip_pixmap(full_rect, segment_rect, clip)

        self.assertIsNotNone(result)
        pix = result[0]
        logical_w, logical_h = painter.logical_size(pix)
        self.assertEqual((logical_w, logical_h), (144.0, 40.0))

    def test_timing_resize_preview_freezes_thumbnail_generation_for_all_styles(self):
        for style in ("entire", "start", "start-end"):
            with self.subTest(style=style):
                painter, clip, full_rect, segment_rect = self.make_timing_preview_painter(
                    thumbnail_style=style,
                    current_width=168.0,
                )

                def fail_draw_contents(*_args, **_kwargs):
                    raise AssertionError("thumbnail contents should not be regenerated during timing resize")

                painter._draw_clip_contents = types.MethodType(fail_draw_contents, painter)
                result = painter._clip_pixmap(full_rect, segment_rect, clip)

                self.assertIsNotNone(result)

    def test_waveform_time_curve_generation_still_applies_volume_curve(self):
        captured = []
        file_obj = types.SimpleNamespace(
            id="F1",
            data={
                "id": "F1",
                "path": "/project/example.wav",
                "has_audio": True,
                "ui": {
                    "audio_data": [1.0, 1.0, 1.0, 1.0, 1.0],
                    "audio_data_rms": [0.4, 0.4, 0.4, 0.4, 0.4],
                    "audio_data_format": "absolute_peak_v2",
                    "audio_data_rate": 20,
                },
            },
        )
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "id": "C1",
                "file_id": "F1",
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 5, "Y": 5}, "interpolation": openshot.LINEAR},
                    ]
                },
                "channel_filter": {"Points": [{"co": {"X": 1, "Y": -1}}]},
            },
        )
        clip_instance = types.SimpleNamespace(
            info=types.SimpleNamespace(duration=0.2, video_length=4, fps=types.SimpleNamespace(num=24, den=1)),
            time=openshot.Keyframe(),
            volume=openshot.Keyframe(0.5),
        )
        clip_instance.time.AddPoint(1, 1, openshot.LINEAR)
        clip_instance.time.AddPoint(5, 5, openshot.LINEAR)
        app = types.SimpleNamespace(
            window=types.SimpleNamespace(
                timeline_sync=types.SimpleNamespace(
                    timeline=types.SimpleNamespace(GetClip=lambda clip_id: clip_instance)
                ),
                timeline=types.SimpleNamespace(
                    fileAudioDataReady=types.SimpleNamespace(emit=lambda *args, **kwargs: None),
                    clipAudioDataReady=types.SimpleNamespace(
                        emit=lambda clip_id, ui_data, tid: captured.append((clip_id, ui_data, tid))
                    ),
                ),
            ),
            setOverrideCursor=lambda *_args, **_kwargs: None,
            restoreOverrideCursor=lambda *_args, **_kwargs: None,
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.waveform_module.File, "get", return_value=file_obj))
            stack.enter_context(patch.object(self.waveform_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(self.waveform_module, "get_app", return_value=app))
            stack.enter_context(patch.object(self.waveform_module, "project_fps_fraction", return_value=Fraction(24, 1)))
            self.waveform_module.get_waveform_thread("F1", ["C1"], "wf-time-1")

        self.assertTrue(captured)
        self.assertEqual(captured[-1][0], "C1")
        self.assertEqual(captured[-1][2], "wf-time-1")
        from classes.waveform_cache import samples
        # Identity time curve over 5 frames at 24 fps spans ceil(5 / 24 * 20) samples
        self.assertEqual(list(samples(captured[-1][1]["ui"]["audio_data"])), [0.5] * 5)
        for value in samples(captured[-1][1]["ui"]["audio_data_rms"]):
            self.assertAlmostEqual(value, 0.2)
        self.assertEqual(captured[-1][1]["ui"]["audio_data_rate"], 20)
        self.assertEqual(
            captured[-1][1]["ui"]["audio_data_format"],
            self.waveform_module.ABSOLUTE_WAVEFORM_FORMAT,
        )

    def test_legacy_waveform_format_is_default_and_keeps_linear_amplitude(self):
        waveform = self.waveform_module

        self.assertEqual(
            waveform.waveform_data_format({"audio_data": [0.1, 1.0]}),
            waveform.LEGACY_WAVEFORM_FORMAT,
        )
        self.assertEqual(
            waveform.waveform_display_amplitude(0.1, waveform.LEGACY_WAVEFORM_FORMAT),
            0.1,
        )

    def _render_test_waveform(self, audio_data, rms_data=None, width=24, height=24):
        theme = types.SimpleNamespace(
            waveform_color=QColor("#2A82DA"),
            waveform_peak_color=QColor(42, 130, 218, 128),
        )
        widget = types.SimpleNamespace(
            theme=theme,
            clip_waveform_window=lambda _clip: {
                "start_ratio": 0.0,
                "end_ratio": 1.0,
                "scale": False,
            },
        )
        ui_data = {
            "audio_data": list(audio_data),
            "audio_data_format": "absolute_peak_v2",
        }
        if rms_data is not None:
            ui_data["audio_data_rms"] = list(rms_data)
        clip = types.SimpleNamespace(data={"ui": ui_data})
        clip_painter = self.clip_paint_module.ClipPainter.__new__(
            self.clip_paint_module.ClipPainter
        )
        clip_painter.w = widget
        image = QImage(width, height, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        try:
            self.assertTrue(
                clip_painter._draw_waveform(
                    painter, clip, QRectF(0.0, 0.0, float(width), float(height))
                )
            )
        finally:
            painter.end()
        return image

    def test_waveform_silence_draws_a_visible_center_line(self):
        image = self._render_test_waveform([0.0] * 24)
        center_y = image.height() // 2

        self.assertGreater(image.pixelColor(image.width() // 2, center_y).alpha(), 0)
        self.assertEqual(image.pixelColor(image.width() // 2, center_y - 3).alpha(), 0)

    def test_waveform_uses_solid_fill_without_artificial_peak_border(self):
        image = self._render_test_waveform([0.5] * 24)
        visible_colors = {
            image.pixelColor(x, y).rgb()
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).alpha() == 255
        }

        self.assertEqual(visible_colors, {QColor("#2A82DA").rgb()})

    def test_waveform_renders_peak_and_rms_as_distinct_envelopes(self):
        image = self._render_test_waveform([0.8] * 24, [0.2] * 24)
        alphas = {
            image.pixelColor(x, y).alpha()
            for y in range(image.height())
            for x in range(image.width())
            if image.pixelColor(x, y).alpha() > 0
        }

        self.assertIn(255, alphas)
        self.assertTrue(any(120 < alpha < 255 for alpha in alphas))

    def test_recording_preview_paints_without_edit_targets(self):
        helper = self.make_clip_painter()
        widget = helper.w
        widget.resize(640, 120)
        widget.track_name_width = 100
        widget.ruler_height = 0
        widget.scroll_bar_thickness = 10
        widget._is_track_locked = lambda _layer: False
        helper._draw_thumbnails = lambda *_args: False
        helper._draw_waveform = lambda *_args: False
        clip = types.SimpleNamespace(id="preview-mic", is_recording_preview=True, data={
            "title": "Recording", "position": 0, "start": 0, "end": 5, "duration": 5,
        })
        full = QRectF(110, 10, 300, 70)
        widget.geometry = types.SimpleNamespace(
            iter_clips=lambda **kwargs: [(full, clip, False)] if kwargs.get("include_previews") else [])
        image = QImage(640, 120, QImage.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            helper.paint(painter)
        finally:
            painter.end()
        self.assertGreater(image.pixelColor(200, 50).alpha(), 0)
        self.assertEqual(widget._clip_text_rects, [])
        self.assertEqual(widget._effect_icon_rects, [])

    def test_waveform_clip_keeps_full_height_and_uses_transparent_title(self):
        clip_painter = self.clip_paint_module.ClipPainter.__new__(
            self.clip_paint_module.ClipPainter
        )
        clip_painter.border_width = 0.0
        clip_painter.menu_margin = 4.0
        clip_painter.w = types.SimpleNamespace(_effect_icon_rects=[], _clip_text_rects=[])
        captured = {}

        def draw_waveform(_self, _painter, _clip, inner, _segment):
            captured["waveform_rect"] = QRectF(inner)
            return True

        def draw_text(_self, _painter, _clip, inner, _x, _right, **kwargs):
            captured["title_transparent"] = kwargs.get("transparent_container")
            return {"rect": QRectF(inner)}

        clip_painter._draw_waveform = types.MethodType(draw_waveform, clip_painter)
        clip_painter._draw_item_text = types.MethodType(draw_text, clip_painter)
        clip_painter._draw_thumbnails = lambda *_args, **_kwargs: False

        image = QImage(120, 60, QImage.Format_ARGB32)
        painter = QPainter(image)
        inner = QRectF(2.0, 3.0, 116.0, 54.0)
        try:
            clip_painter._draw_clip_contents(
                painter,
                types.SimpleNamespace(data={"title": "Audio"}),
                inner,
                {"includes_start": True, "segment_width": inner.width()},
            )
            self.assertNotIn("title_transparent", captured)
            clip_painter._draw_item_header(
                painter,
                types.SimpleNamespace(data={"title": "Audio", "ui": {"audio_data": [0, 1]}}),
                inner, inner,
            )
        finally:
            painter.end()

        self.assertEqual(captured["waveform_rect"], inner)
        self.assertTrue(captured["title_transparent"])

    def test_clip_effect_lanes_share_matching_bars_and_keep_stack_order(self):
        from windows.effects_tray import clip_effect_lanes

        first, second, overlap, reversed_stack = (
            types.SimpleNamespace(id=clip_id) for clip_id in ("A", "B", "C", "D")
        )
        rows = [
            ("clip", first, {"type": "Blur"}, 0, 5),
            ("clip", first, {"type": "Crop"}, 0, 5),
            ("clip", second, {"type": "Blur"}, 5, 9),
            ("clip", second, {"type": "Crop"}, 5, 9),
            ("clip", overlap, {"type": "Blur"}, 7, 9),
            ("clip", reversed_stack, {"type": "Crop"}, 11, 15),
            ("clip", reversed_stack, {"type": "Blur"}, 11, 15),
        ]
        self.assertEqual(clip_effect_lanes(rows), [[0, 2, 5], [1, 3, 6], [4]])

    def test_opposite_clip_effect_orders_share_two_stack_slots(self):
        from windows.effects_tray import clip_effect_lanes
        first, second = types.SimpleNamespace(id="A"), types.SimpleNamespace(id="B")
        rows = [("clip", first, {"type": "Bars"}, 0, 10),
                ("clip", first, {"type": "Blur"}, 0, 10),
                ("clip", second, {"type": "Blur"}, 10, 20),
                ("clip", second, {"type": "Bars"}, 10, 20)]
        self.assertEqual(clip_effect_lanes(rows), [[0, 2], [1, 3]])

    def test_effect_labels_have_readable_palette_contrast(self):
        from windows.effects_tray import effect_bar_colors
        from windows.views.timeline_backend.colors import _EFFECT_COLORS
        def luminance(color):
            values = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
                      for value in (color.redF(), color.greenF(), color.blueF())]
            return sum(value * weight for value, weight in zip(values, (0.2126, 0.7152, 0.0722)))
        for name, color in _EFFECT_COLORS.items():
            for selected in (False, True):
                with self.subTest(effect=name, selected=selected):
                    fill, ink = effect_bar_colors(QColor(color), selected)
                    high, low = sorted((luminance(fill), luminance(ink)), reverse=True)
                    self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5)
        self.assertEqual(effect_bar_colors(QColor(_EFFECT_COLORS["Blur"]))[1].name(), "#ffffff")

    def test_shared_slot_bar_grip_targets_its_own_effect(self):
        from windows.effects_tray import EffectsTray
        tray = EffectsTray.__new__(EffectsTray)
        tray.locked = False
        tray._preview = None
        tray.timeline = types.SimpleNamespace(pixels_per_second=20, h_scroll_offset=0,
                                             _pending_clip_overrides={})
        clips = [types.SimpleNamespace(id=name) for name in ("A", "B")]
        tray.rows = [("clip", clips[0], {"id": "Bars", "type": "Bars"}, 0, 5),
                     ("clip", clips[1], {"id": "Blur", "type": "Blur"}, 5, 10)]
        tray.sections = []
        tray.lane_rows = {0: [0, 1]}
        lane = QRectF(100, 50, 400, 24)
        tray._bounds = lambda: (QRectF(0, 50, 500, 24), lane, QRectF(0, 50, 500, 24))
        tray._slot_at = lambda pos, lane: 0
        tray._row_rect = lambda index, lane: lane
        for index in (0, 1):
            grip = tray._row_controls(index, lane)[0][2]
            self.assertEqual(tray._hit(grip.center()), ("reorder", index))
            self.assertEqual(tray._hit(tray._bar_rect(index, lane).center()), ("row", index))
        self.assertEqual(tray._hit(QPointF(40, 60)), ("blank", None))

    def test_switching_from_fx_to_keyframes_uses_only_the_keyframe_rows(self):
        from windows.views.timeline_backend.qwidget.keyframe_panel import KeyframePanelMixin
        from windows.views.timeline_backend.qwidget.track import TrackInteractionMixin

        tray = types.SimpleNamespace(
            track_id="track", track_number=1, clip_id=None, selected_id=None,
            height=lambda _: 175, close=MagicMock(),
        )
        timeline = types.SimpleNamespace(
            _effects_tray=tray, _fx_return_rows={}, _track_panel_enabled={},
            _panel_heights={1: 36}, panel_header_height=31, normalize_track_number=int,
            _update_track_panel_properties=MagicMock(), geometry=MagicMock(), update=MagicMock(),
        )
        TrackInteractionMixin._set_track_keyframes(timeline, 1, True)
        tray.close.assert_called_once_with()
        timeline.geometry.preserve_vertical_scroll.assert_called_once_with()
        self.assertEqual(KeyframePanelMixin.get_track_panel_height(timeline, 1), 67)

    def test_clip_effect_bar_uses_pending_clip_position_and_trim(self):
        from windows.effects_tray import EffectsTray

        # Dragging updates the shared Clip data before the tray has rebuilt its rows.
        clip = types.SimpleNamespace(id="clip", data={"position": 10.0, "start": 2.0, "end": 12.0, "layer": 1})
        lane = QRectF(100, 50, 1000, 20)
        effect = {"id": "fx", "clip_range": {"start": 4.0, "end": 9.0}}
        timeline = types.SimpleNamespace(
            pixels_per_second=100, h_scroll_offset=20, normalize_track_number=int,
            _pending_clip_overrides={"clip": {"position": 10.0, "start": 2.0, "end": 12.0, "layer": 1}},
        )
        tray = types.SimpleNamespace(
            timeline=timeline, track_number=1, rows=[("clip", clip, effect, 5.0, 10.0)],
            _preview=None, _row_rect=lambda *_: lane,
        )
        tray._bar_range = lambda index: EffectsTray._bar_range(tray, index)
        self.assertEqual(EffectsTray._bar_rect(tray, 0, lane), QRectF(1280, 50, 500, 20))
        timeline._pending_clip_overrides["clip"].update(position=13.0, start=5.0, end=7.0)
        self.assertEqual(EffectsTray._bar_rect(tray, 0, lane), QRectF(1380, 50, 200, 20))
        timeline._pending_clip_overrides["clip"]["layer"] = 2
        self.assertTrue(EffectsTray._bar_rect(tray, 0, lane).isEmpty())

    def test_transition_bar_follows_pending_move_trim_and_track(self):
        from windows.effects_tray import EffectsTray

        transition = types.SimpleNamespace(id="mask", data={
            "id": "mask", "position": 2., "start": 1., "end": 5., "layer": 1})
        pending = {"position": 8., "layer": 1}
        timeline = types.SimpleNamespace(_pending_transition_overrides={"mask": pending},
                                         normalize_track_number=int)
        tray = types.SimpleNamespace(timeline=timeline, track_number=1, _preview=None,
                                     rows=[("transition", transition, transition.data, 2., 6.)])
        self.assertEqual(EffectsTray._bar_range(tray, 0), (8., 12.))
        pending.update(start=2., end=4.)
        self.assertEqual(EffectsTray._bar_range(tray, 0), (8., 10.))
        pending["layer"] = 2
        self.assertIsNone(EffectsTray._bar_range(tray, 0))
        timeline._pending_transition_overrides.clear()
        self.assertEqual(EffectsTray._bar_range(tray, 0), (2., 6.))

    def test_all_clip_effects_follow_multi_clip_drag_while_track_effect_stays(self):
        from windows.effects_tray import EffectsTray

        clips = [types.SimpleNamespace(id=name, data={"position": position, "start": 0.,
                 "end": 10., "layer": 1}) for name, position in (("A", 0.), ("B", 10.))]
        effect = {"id": "clip-fx"}
        timeline = types.SimpleNamespace(
            normalize_track_number=int,
            _pending_clip_overrides={clip.id: {"position": clip.data["position"] + 5.}
                                     for clip in clips},
        )
        tray = types.SimpleNamespace(timeline=timeline, track_number=1, _preview=None, rows=[
            ("clip", clips[0], effect, 0., 10.), ("clip", clips[1], effect, 10., 20.),
            ("track", None, {"id": "track-fx"}, 10., 20.),
        ])
        self.assertEqual([EffectsTray._bar_range(tray, i) for i in range(3)],
                         [(5., 15.), (15., 25.), (10., 20.)])

    def test_effect_bar_groups_curves_and_projects_source_frames_through_trim(self):
        from windows.effects_tray import EffectsTray
        from windows.views.timeline_backend.qwidget.keyframe import KeyframeMixin

        timeline = KeyframeMixin()
        timeline.fps_float = 10
        timeline.pixels_per_second = 20
        timeline.h_scroll_offset = 40
        timeline.keyframe_painter = types.SimpleNamespace(size=8, fill=QColor("blue"))
        timeline._pending_clip_overrides = timeline._pending_transition_overrides = {}
        curve = {"Points": [{"co": {"X": frame}, "interpolation": 1} for frame in (1, 51)]}
        effect = {"id": "fx", "sigma": curve, "horizontal_radius": curve}
        clip = types.SimpleNamespace(id="clip", data={"position": 8, "start": 2, "effects": [effect]})
        lane = QRectF(100, 50, 600, 30)
        tray = EffectsTray.__new__(EffectsTray)
        tray.timeline = timeline
        tray.locked = False
        tray.rows = [("clip", clip, effect, 10, 14)]
        tray._preview = None
        tray._transfer = tray._press = None
        tray._bounds = lambda: (lane, lane, lane)
        tray._row_rect = lambda *_: lane

        marker, = tray.keyframe_markers({"h_offset": 40, "v_offset": 15})
        self.assertEqual(marker["key"], ("effect", "fx", 51))
        self.assertEqual(marker["rect"].center().x(), 280)
        self.assertEqual(marker["base_position"], 10)
        self.assertEqual(marker["clip_start"], 4)
        self.assertEqual(len(marker["data_paths"]), 2)
        self.assertTrue(all(path[:2] == (("dict", "effects"), ("list", 0)) for path in marker["data_paths"]))

    def test_keyframe_panel_projects_clip_trim_and_retime_from_source_frames(self):
        from windows.views.timeline_backend.paint.keyframepanel import KeyframePanelPainter

        context = {"clip_id": "clip", "fps": 30, "position": 4.0, "clip_start": 2.0, "clip_end": 10.0}
        point = {"frame": 181, "seconds": 8.0}
        resize = {"position": 6.0, "start": 3.0, "end": 8.0, "initial_start": 2.0, "initial_end": 10.0}
        projected, override = KeyframePanelPainter._clip_preview_context(context, {"clip": resize})
        self.assertEqual((projected["range_start_seconds"], projected["range_end_seconds"]), (6.0, 11.0))
        self.assertEqual(KeyframePanelPainter._preview_point_seconds(point, projected, override), 9.0)
        resize["scale"] = True
        self.assertEqual(KeyframePanelPainter._preview_point_seconds(point, projected, override), 8.5)
        self.assertEqual(point["seconds"], 8.0)

    def test_new_track_effect_uses_last_trimmed_clip_end_on_its_track(self):
        from windows.effects_tray import EffectsTray

        track = types.SimpleNamespace(id="T", data={"number": 5})
        clips = [types.SimpleNamespace(data=data) for data in (
            {"position": 0, "start": 0, "end": 20},
            {"position": 40, "start": 12, "end": 17},
            {"position": 5, "start": 0, "end": 3},
        )]
        tray = types.SimpleNamespace(
            _track=lambda: track, _can_add=lambda name: True,
            app=types.SimpleNamespace(project=types.SimpleNamespace(generate_id=lambda: "new-fx")),
            _stack=lambda *args: [{"id": "existing"}], _save_stack=MagicMock(),
            _set_selection=MagicMock(), active=False,
        )
        effect = types.SimpleNamespace(Json=lambda: '{"type": "Blur"}')
        with patch("windows.effects_tray.Clip.filter", return_value=clips) as query, \
                patch("windows.effects_tray.openshot.EffectInfo") as info:
            info.return_value.CreateEffect.return_value = effect
            EffectsTray._add_effect(tray, "Blur")
            query.assert_called_once_with(layer=5)
            saved = tray._save_stack.call_args.args[1]
            self.assertEqual(saved, [{"id": "existing"}, {
                "id": "new-fx", "type": "Blur", "clip_range": {"start": 0.0, "end": 45.0},
            }])
            # This is an initial editable range, rather than a live constraint.
            clips[1].data["position"] = 100
            self.assertEqual(saved[-1]["clip_range"]["end"], 45.0)
            query.return_value = []
            EffectsTray._add_effect(tray, "Blur")
            self.assertNotIn("clip_range", tray._save_stack.call_args.args[1][-1])

    def test_effect_plus_menu_opens_video_audio_and_adds_only_to_track(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        tray.timeline = QWidget()
        self.addCleanup(tray.timeline.deleteLater)
        tray.translate = lambda text: text
        tray.catalog = {
            "Blur": {"name": "Blur", "has_video": True},
            "Volume": {"name": "Volume", "has_audio": True},
            "Tracker": {"name": "Tracker", "has_video": True, "has_tracked_object": True},
        }
        tray._add_effect = MagicMock()
        menu = tray._make_add_menu()
        self.addCleanup(menu.deleteLater)
        self.assertEqual([action.text() for action in menu.actions()], ["Video", "Audio"])
        video = menu.actions()[0].menu()
        self.assertEqual([action.text() for action in video.actions()], ["Blur"])
        video.actions()[0].trigger()
        tray._add_effect.assert_called_once_with("Blur")
        tray._add_to_selected_clips = MagicMock()
        clip_menu = tray._make_add_menu("clip")
        self.addCleanup(clip_menu.deleteLater)
        clip_menu.actions()[0].menu().actions()[0].trigger()
        tray._add_to_selected_clips.assert_called_once_with("Blur")

    def test_clip_effect_plus_requires_selection_and_applies_to_each_selected_clip(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        tray.locked = False
        tray.catalog = {"Blur": {"name": "Blur"}}
        clips = {name: types.SimpleNamespace(id=name, data={"layer": layer})
                 for name, layer in (("A", 1), ("B", 2), ("C", 1))}
        track = types.SimpleNamespace(data={"number": 1})
        tray._track = lambda: track
        tray.clip_id = "C"  # Last-used clip must not act as an implicit target.
        tray.active = True
        updates = types.SimpleNamespace(transaction_id=None)
        tray.app = types.SimpleNamespace(updates=updates)
        window = types.SimpleNamespace(selected_clips=[])
        applied = []
        def apply(clip, name):
            applied.append((clip.id, name, updates.transaction_id))
            window.selected_clips = []  # Changing UI selection cannot truncate this operation.
        tray.timeline = types.SimpleNamespace(window=window, _apply_effect_to_clip=apply)
        with patch("windows.effects_tray.Clip.get", side_effect=lambda id: clips.get(id)), \
                patch("windows.effects_tray.Track.get", return_value=track):
            self.assertFalse(tray._can_add_effect("clip"))
            tray._add_to_selected_clips("Blur")
            self.assertEqual(applied, [])
            window.selected_clips = ["A", "B"]
            self.assertTrue(tray._can_add_effect("clip"))
            tray._add_to_selected_clips("Blur")
        self.assertEqual([(clip, name) for clip, name, _ in applied], [("A", "Blur"), ("B", "Blur")])
        self.assertTrue(applied[0][2])
        self.assertEqual(applied[0][2], applied[1][2])
        self.assertIsNone(updates.transaction_id)

    def test_effect_body_drop_previews_clip_hop_and_rejects_heading_drop(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        first = types.SimpleNamespace(id="C1", data={"position": 0., "start": 2., "end": 12.})
        second = types.SimpleNamespace(id="C2", data={"position": 10., "start": 4., "end": 14.})
        effect = {"id": "E", "type": "Blur", "sigma": {"Points": [
            {"co": {"X": 51, "Y": 1}}, {"co": {"X": 101, "Y": 2}}]}}
        first.data["effects"] = [effect]
        tray.clips = [first, second]
        track = types.SimpleNamespace(id="T", data={"effects": []})
        tray._track = lambda: track
        tray.rows = [("clip", first, effect, 0., 10.)]
        tray.row_slots = [1]
        tray.sections = [(0, "clip", None, "Clip Effects"), (3, "track", track, "Track Effects")]
        tray.lane_rows = {1: [0], 2: [], 4: []}
        tray.locked = False
        tray.translate = lambda text: text
        tray.catalog = {"Blur": {"name": "Blur", "has_video": True}}
        tray.app = types.SimpleNamespace(project={"fps": {"num": 25, "den": 1}})
        tray.timeline = types.SimpleNamespace(
            panel_header_height=40, keyframe_panel_row_height=28, keyframe_panel_row_spacing=4,
            keyframe_panel_padding=4, h_scroll_offset=0, pixels_per_second=10,
            _seconds_from_x=lambda x: (x - 100) / 10, _current_project_duration=lambda: 20.,
            update=MagicMock(), _release_cursor=MagicMock(), geometry=MagicMock())
        lane = QRectF(100, 0, 400, 230)
        tray._bounds = lambda: (QRectF(0, 0, 500, 230), lane, QRectF(0, 0, 500, 230))
        pointer = QPointF(250, tray._row_top(lane, 1) + 10)
        tray.track_id, tray.track_number = "T", 1
        tray._press = (("row", 0), QPointF(150, pointer.y()), None, list(tray.rows), False)
        tray._preview = tray._marquee = tray._transfer = tray._transfer_hint = None
        tray._snap_frame = tray._razor_line = tray._reorder_drop = None
        tray._set_drag_cursor = MagicMock()
        original_height = tray.height(1)
        tray.move(pointer)
        self.assertEqual(tray.height(1), original_height)
        self.assertFalse(tray.__dict__.get("_insertion_open", False))
        self.assertIs(tray._transfer[1], second)
        tray._clear_gesture()
        target = tray._transfer_target("clip", tray.rows, pointer)
        self.assertIs(target[1], second)
        self.assertEqual(target[2][0].left(), 200)
        self.assertEqual(target[2][0].width(), 100)
        moved = tray._effect_for_scope(tray.rows[0], "clip", second)
        self.assertEqual([p["co"]["X"] for p in moved["sigma"]["Points"]], [101, 151])
        self.assertEqual([p["co"]["X"] for p in effect["sigma"]["Points"]], [51, 101])
        heading = QPointF(50, tray._section_rect(tray.sections[0], lane).center().y())
        self.assertEqual(tray._drop_section(heading), (None, None))
        tray._apply_to_scope = MagicMock()
        tray.drop_target = None
        self.assertTrue(tray.drop(heading, "Blur"))
        tray._apply_to_scope.assert_not_called()

    def test_effect_transfer_preview_preserves_destination_names_and_matches_saved_packing(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        effect = {"id": "B", "type": "Blur", "name": "Blur"}
        existing = [{"id": "P", "type": "Pixelate", "name": "Pixelate"},
                    {"id": "N", "type": "Negate", "name": "Negative"}]
        first = types.SimpleNamespace(id="A", data={"position": 0., "start": 0., "end": 10.,
                                                    "layer": 1, "effects": [effect]})
        second = types.SimpleNamespace(id="Z", data={"position": 10., "start": 0., "end": 10.,
                                                     "layer": 1, "effects": existing})
        track = types.SimpleNamespace(id="T", data={"number": 1, "effects": []})
        tray.clips = [first, second]
        tray._track = lambda: track
        tray.translate = lambda text: text
        tray.catalog = {"Blur": {"name": "Blur"}}
        tray.app = types.SimpleNamespace(project={"fps": {"num": 25, "den": 1}},
                                        updates=types.SimpleNamespace(transaction_id=None))
        tray.timeline = types.SimpleNamespace(
            keyframe_panel_padding=4, keyframe_panel_row_height=24, keyframe_panel_row_spacing=4,
            h_scroll_offset=0, pixels_per_second=10, geometry=MagicMock(), update=MagicMock(),
            _current_project_duration=lambda: 20., window=types.SimpleNamespace(refreshFrameSignal=MagicMock()))
        tray.selected_id = "B"
        tray._set_selection = MagicMock()
        tray._save_stack = lambda owner, stack, **kwargs: owner.data.update(effects=stack)
        for key, value in tray._layout_for(track, tray.clips, [], []).items():
            setattr(tray, key, value)
        lane = QRectF(100, 0, 400, 300)
        tray._bounds = lambda: (QRectF(0, 0, 500, 300), lane, QRectF(0, 0, 500, 300))
        source = tray.rows[0]
        tray._placement_feedback("clip", second, "Blur", [source])
        planned = tray._placement_layout
        self.assertEqual([entry[2]["name"] for entry in planned["rows"]], ["Pixelate", "Negative", "Blur"])
        self.assertEqual(len(first.data["effects"]), 1)
        self.assertEqual(len(second.data["effects"]), 2)
        with patch("windows.effects_tray.Clip.get", side_effect=lambda id: {"A": first, "Z": second}[id]):
            tray._transfer_effects([source], "clip", second)
        committed = tray._layout_for(track, tray.clips, [], [])
        def signature(layout):
            return [(row[0], row[1].id, row[2]["id"], row[2]["name"], row[3:], slot)
                    for row, slot in zip(layout["rows"], layout["row_slots"])]
        self.assertEqual(signature(planned), signature(committed))
        for destination in (first, second, first):
            source = next(row for row in committed["rows"] if row[2]["id"] == "B")
            tray.rows = committed["rows"]
            tray._placement_feedback("clip", destination, "Blur", [source])
            preview = tray._placement_layout
            expected = ["Blur", "Pixelate", "Negative"] if destination is first else ["Pixelate", "Negative", "Blur"]
            self.assertEqual([row[2]["name"] for row in preview["rows"]], expected)
            with patch("windows.effects_tray.Clip.get", side_effect=lambda id: {"A": first, "Z": second}[id]):
                tray._transfer_effects([source], "clip", destination)
            committed = tray._layout_for(track, tray.clips, [], [])
            self.assertEqual(signature(preview), signature(committed))

    def test_effect_null_state_contains_only_two_compact_headers(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        tray.track_id, tray.track_number = "T", 1
        tray.sections = [(0, "clip", None, "Clip Effects"), (2, "track", None, "Track Effects")]
        tray.lane_rows = {1: [0], 3: [1]}
        for height in (22, 28, 36):
            with self.subTest(height=height):
                tray.timeline = types.SimpleNamespace(
                    panel_header_height=30, keyframe_panel_row_height=height,
                    keyframe_panel_row_spacing=4, keyframe_panel_padding=4,
                    _panel_height_for_properties=lambda count: count * (height + 4) + 8,
                )
                lane = QRectF(100, 50, 400, 300)
                for slot in range(4):
                    top = tray._row_top(lane, slot)
                    stride = tray.section_stride if slot in (0, 2) else tray.row_stride
                    self.assertEqual(tray._slot_at(QPointF(120, top + 0.5), lane), slot)
                    self.assertEqual(tray._slot_at(QPointF(120, top + stride - 0.5), lane), slot)
                self.assertEqual(tray._section_rect(tray.sections[0], lane).height(), 22)
                self.assertEqual(tray.height(1), 44 + 8 + 2 * tray.row_stride)
        tray.lane_rows = {1: [], 3: []}
        self.assertEqual(tray.height(1), 44 + 8)
        tray._insertion_open = True
        self.assertEqual(tray.height(1), 44 + 8)

    def test_effect_grip_drag_reorders_once_without_changing_timing(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        effects = [{"id": name, "clip_range": {"start": i, "end": i + 10}}
                   for i, name in enumerate(("A", "B", "C"))]
        owner = types.SimpleNamespace(id="T", data={"effects": effects})
        tray.rows = [("track", owner, effect, i, i + 10) for i, effect in enumerate(effects)]
        tray.locked = False
        tray.timeline = types.SimpleNamespace(update=MagicMock(), _release_cursor=MagicMock())
        tray._press = (("reorder", 0), QPointF(20, 20), None, [], False)
        tray._preview = tray._marquee = tray._transfer = tray._transfer_hint = None
        tray._snap_frame = tray._razor_line = tray._reorder_drop = None
        lane = QRectF(100, 0, 300, 120)
        tray._bounds = lambda: (QRectF(0, 0, 400, 120), lane, QRectF(0, 0, 400, 120))
        tray._slot_at = lambda pos, lane: 2
        tray.lane_rows = {2: [2]}
        tray._row_rect = lambda index, lane: QRectF(100, 80, 300, 20)
        tray._set_drag_cursor = MagicMock()
        tray._save_stack = MagicMock()
        with patch("windows.effects_tray.Track.get", return_value=owner):
            tray.move(QPointF(20, 95))
            tray._save_stack.assert_not_called()
            self.assertEqual(tray._reorder_drop, (2, True, 102))
            tray.release(QPointF(20, 95))
        tray._save_stack.assert_called_once_with(owner, [effects[1], effects[2], effects[0]])
        self.assertEqual([effect["clip_range"] for effect in effects],
                         [{"start": i, "end": i + 10} for i in range(3)])
        self.assertIsNone(tray._reorder_drop)
        tray.timeline._release_cursor.assert_called()

    def test_effect_grip_cannot_reorder_between_owners_or_transform_phases(self):
        from windows.effects_tray import EffectsTray

        tray = EffectsTray.__new__(EffectsTray)
        tray.locked = False
        tray._save_reordered_stack = MagicMock()
        first = types.SimpleNamespace(id="C1", data={})
        second = types.SimpleNamespace(id="C2", data={})
        tray.rows = [
            ("clip", first, {"id": "A", "apply_before_clip": True}, 0, 10),
            ("clip", second, {"id": "B", "apply_before_clip": True}, 0, 10),
            ("clip", first, {"id": "C", "apply_before_clip": False}, 0, 10),
        ]
        tray._reorder_effect(0, 1, True)
        tray._reorder_effect(0, 2, True)
        tray._save_reordered_stack.assert_not_called()

    def test_effect_trim_edges_are_only_active_inside_the_visible_lane(self):
        from windows.effects_tray import EffectsTray

        visible = QRectF(100, 50, 150, 20)
        bar = QRectF(97, 50, 156, 20)
        tray = types.SimpleNamespace(rows=[("clip", None, {}, 0, 1)], locked=False)
        tray._bounds = lambda: (QRectF(), visible, visible)
        tray._row_rect = lambda index, lane: visible
        tray._bar_rect = lambda index, lane: bar
        self.assertIsNone(EffectsTray._trim_edge(tray, 0, QPointF(101, 60)))
        self.assertIsNone(EffectsTray._trim_edge(tray, 0, QPointF(249, 60)))

        bar = QRectF(102, 50, 145, 20)
        self.assertEqual(EffectsTray._trim_edge(tray, 0, QPointF(103, 60)), 0)
        self.assertEqual(EffectsTray._trim_edge(tray, 0, QPointF(246, 60)), 1)

    def test_effect_transfers_preserve_range_and_rebase_keyframes(self):
        from windows.effects_tray import EffectsTray

        timeline = types.SimpleNamespace(_current_project_duration=lambda: 30.0)
        tray = types.SimpleNamespace(_frame_rate=lambda: 10, timeline=timeline)
        tray._row_frames = lambda row: EffectsTray._row_frames(tray, row)
        clip = types.SimpleNamespace(data={"position": 8.0, "start": 3.0, "end": 10.0})
        track = types.SimpleNamespace()
        effect = {
            "id": "E1",
            "clip_range": {"start": 4.0, "end": 6.0},
            "strength": {"Points": [
                {"co": {"X": 41, "Y": 0.2}},
                {"co": {"X": 60, "Y": 0.6}},
            ]},
        }
        clip_row = ("clip", clip, effect, 9.0, 11.0)
        moved = EffectsTray._effect_for_scope(tray, clip_row, "track", track)
        self.assertEqual(moved["id"], "E1")
        self.assertEqual(moved["clip_range"], {"start": 9.0, "end": 11.0})
        self.assertEqual([p["co"]["X"] for p in moved["strength"]["Points"]], [91, 110])
        track_row = ("track", track, moved, 9.0, 11.0)
        self.assertEqual(EffectsTray._effect_for_scope(tray, track_row, "clip", clip), effect)
        late = types.SimpleNamespace(data={"position": 17.0, "start": 2.0, "end": 3.0})
        result = EffectsTray._effect_for_scope(tray, track_row, "clip", late)
        self.assertEqual(result["clip_range"], {"start": 2.0, "end": 3.0})
        self.assertEqual([p["co"]["X"] for p in result["strength"]["Points"]], [21, 40])

    def test_group_effect_edits_share_the_tightest_range_limit(self):
        from windows.effects_tray import EffectsTray

        first = ("clip", types.SimpleNamespace(
            data={"position": 2.0, "start": 4.0, "end": 9.0}), {"id": "E1"}, 3.0, 6.0)
        second = ("clip", types.SimpleNamespace(
            data={"position": 12.0, "start": 0.0, "end": 4.0}), {"id": "E2"}, 13.0, 15.5)
        tray = types.SimpleNamespace(_frame_rate=lambda: 10)
        tray._row_frames = lambda row: EffectsTray._row_frames(tray, row)

        # E2 has only five spare frames. Both effects move those same five frames.
        self.assertEqual(EffectsTray._adjust_ranges(tray, [first, second], 10, None), {
            "E1": (3.5, 6.5), "E2": (13.5, 16.0),
        })
        self.assertEqual(EffectsTray._adjust_ranges(tray, [first, second], 10, 1), {
            "E1": (3.0, 6.5), "E2": (13.0, 16.0),
        })
        # The same minimum one-frame result limits the two right edges.
        self.assertEqual(EffectsTray._adjust_ranges(tray, [first, second], -50, 1), {
            "E1": (3.0, 3.6), "E2": (13.0, 13.1),
        })

    def test_moving_effect_animation_preserves_its_curve(self):
        from windows.effects_tray import shift_effect_keyframes

        effect = {
            "levels": {"brightness": {"Points": [
                {"co": {"X": 1, "Y": 0.2}, "interpolation": 0},
                {"co": {"X": 26, "Y": 0.6}, "interpolation": 1},
            ]}},
            "contrast": {"Points": [{"co": {"X": 1, "Y": 0.2}}]},
        }
        moved = shift_effect_keyframes(effect, 10)
        points = moved["levels"]["brightness"]["Points"]
        self.assertEqual([point["co"]["X"] for point in points], [11, 36])
        self.assertEqual([point["co"]["Y"] for point in points], [0.2, 0.6])
        self.assertEqual([point["interpolation"] for point in points], [0, 1])
        self.assertEqual(moved["contrast"], effect["contrast"])
        self.assertEqual(effect["levels"]["brightness"]["Points"][0]["co"]["X"], 1)

    def test_item_header_sticks_inside_viewport_and_preserves_hit_targets(self):
        from windows.views.timeline_backend.qwidget.effect import EffectInteractionMixin

        for kind in ("clip", "transition"):
            helper = self.make_item_header_painter(kind)
            widget = helper.w
            widget._effect_color = lambda _effect: QColor("blue")
            clip = types.SimpleNamespace(id="C1", data={
                "title": "A long clip with effects.mp4",
                "effects": [{"id": "E1", "type": "Blur"}, {"id": "E2", "type": "Crop"}],
            })
            area = QRectF(100, 0, 500, 100)
            image = QImage(640, 100, QImage.Format_ARGB32)
            # Includes the cache overdraw region, deep zoom, and the departing right edge.
            for left, right in [(150, 580), (99, 1200), (-20, 1200),
                                (-10000, 1200), (-10000, 230), (150, 580)]:
                with self.subTest(kind=kind, left=left, right=right):
                    image.fill(0)
                    widget._effect_icon_rects = []
                    setattr(widget, "_" + kind + "_text_rects", [])
                    full = QRectF(left, 10, right - left, 70)
                    original = QRectF(full)
                    painter = QPainter(image)
                    try:
                        helper._draw_item_header(painter, clip, full, area)
                    finally:
                        painter.end()
                    self.assertEqual(full, original)
                    self.assertEqual(len(getattr(widget, "_" + kind + "_text_rects")), 1)
                    entry = getattr(widget, "_" + kind + "_text_rects")[0]
                    expected_left = left + 1 if left + 1 >= area.left() else 106
                    self.assertEqual(entry["rect"].left(), expected_left)
                    self.assertLessEqual(entry["rect"].right(), min(right - 1, area.right()))
                    self.assertTrue(entry["open_menu"])
                    self.assertEqual(len(widget._effect_icon_rects), 1 if kind == "clip" else 0)
                    for badge in widget._effect_icon_rects:
                        hit = EffectInteractionMixin._effect_icon_at(widget, badge["rect"].center())
                        self.assertIs(hit["clip"], clip)
                        self.assertEqual(hit["effects"], clip.data["effects"])
                        self.assertEqual(hit["label"], "FX 2")
                        self.assertTrue(entry["rect"].contains(badge["rect"]))
                    menu = getattr(self, "make_qwidget_pending_%s_menu_helper" % kind)()
                    setattr(menu, "_" + kind + "_text_rects", getattr(widget, "_" + kind + "_text_rects"))
                    if kind == "transition":
                        menu.geometry.transitions = [(full, clip, False)]
                    pos = QPointF(entry["rect"].right() - 3, entry["rect"].center().y())
                    self.assertTrue(getattr(menu, "_begin_pending_%s_menu_click" % kind)(pos))
                    self.assertTrue(getattr(menu, "_handle_pending_%s_menu_release" % kind)(pos))
                    self.assertEqual(menu.menu_calls, ["C1"])
                    if left < 0:
                        # Header only: no false full-height clip boundary at the pin.
                        self.assertEqual(image.pixelColor(106, 65).alpha(), 0)

    def test_clip_fx_and_title_follow_inset_control_line_at_each_height(self):
        from windows.views.timeline_backend.paint.header import header_control_center

        helper = self.make_item_header_painter("clip")
        widget = helper.w
        clip = types.SimpleNamespace(id="C1", data={
            "title": "Goblin", "effects": [{"id": "E1", "type": "Blur"}],
        })
        for height in (24, 40, 72, 120):
            for ratio in (1, 2):
                with self.subTest(height=height, ratio=ratio):
                    widget._clip_text_rects = []
                    widget._effect_icon_rects = []
                    full = QRectF(10, 10, 300, height)
                    image = QImage(400 * ratio, 160 * ratio, QImage.Format_ARGB32)
                    image.fill(0)
                    painter = QPainter(image)
                    painter.scale(ratio, ratio)
                    try:
                        helper._draw_item_header(painter, clip, full, QRectF(0, 0, 400, 160))
                    finally:
                        painter.end()
                    title = widget._clip_text_rects[0]["rect"]
                    badge = widget._effect_icon_rects[0]["rect"]
                    expected = full.top() + header_control_center(height)
                    self.assertAlmostEqual(title.center().y(), expected)
                    self.assertAlmostEqual(badge.center().y(), expected)
                    self.assertEqual(badge.height(), 16)
                    self.assertTrue(full.contains(title))
                    self.assertTrue(title.contains(badge))

    def test_item_headers_render_identically_across_widths(self):
        item = types.SimpleNamespace(data={"title": "A shared title"})
        area = QRectF(100, 0, 500, 100)
        for left, right in [(150, 580), (-10000, 1200), (-10000, 230),
                            (-10000, 140), (-10000, 125), (-10000, 110),
                            (150, 154), (700, 900), (-100, 90)]:
            with self.subTest(left=left, right=right):
                results = []
                for kind in ("clip", "transition"):
                    helper = self.make_item_header_painter(kind)
                    setattr(helper.w, "_" + kind + "_text_rects", [])
                    image = QImage(640, 100, QImage.Format_ARGB32)
                    image.fill(0)
                    painter = QPainter(image)
                    try:
                        helper._draw_item_header(
                            painter, item, QRectF(left, 10, right - left, 70), area,
                        )
                    finally:
                        painter.end()
                    entries = getattr(helper.w, "_" + kind + "_text_rects")
                    results.append((image, [entry["rect"] for entry in entries]))
                self.assertEqual(results[0], results[1])

    def test_floating_clip_header_matches_original_cached_rendering(self):
        from qt_api import QFont

        helper = self.make_clip_painter()
        widget = helper.w
        widget._effect_color = lambda _effect: QColor("blue")
        helper.menu_margin = 4.0
        clip = types.SimpleNamespace(id="C1", data={
            "title": "Clip title.mp4",
            "effects": [{"id": "E1", "type": "Blur"}, {"id": "E2", "type": "Crop"}],
        })
        full = QRectF(10, 10, 500, 70)
        inner = full.adjusted(1, 1, -1, -1)
        area = QRectF(0, 0, 640, 100)
        for ratio in (1, 2):
            for font_size in (9, 18):
                with self.subTest(ratio=ratio, font_size=font_size):
                    original = QImage(640 * ratio, 100 * ratio, QImage.Format_ARGB32)
                    original.fill(0)
                    painter = QPainter(original)
                    painter.scale(ratio, ratio)
                    painter.setRenderHint(QPainter.Antialiasing, True)
                    icons = []
                    try:
                        # The old cache used a fresh image painter's default font.
                        old_title = helper._draw_item_text(
                            painter, clip, inner, inner.left(), inner.right(),
                            visible_width=full.width(), icon_entries=icons,
                        )
                    finally:
                        painter.end()
                    floating = QImage(original.size(), original.format())
                    floating.fill(0)
                    painter = QPainter(floating)
                    painter.scale(ratio, ratio)
                    painter.setRenderHint(QPainter.Antialiasing, True)
                    widget_font = QFont()
                    widget_font.setPointSize(font_size)
                    painter.setFont(widget_font)
                    widget._clip_text_rects = []
                    widget._effect_icon_rects = []
                    try:
                        helper._draw_item_header(painter, clip, full, area)
                        self.assertEqual(painter.font(), widget_font)
                    finally:
                        painter.end()
                    self.assertEqual(
                        [entry["rect"] for entry in widget._effect_icon_rects],
                        [entry["rect"] for entry in icons],
                    )
                    self.assertEqual(widget._clip_text_rects[0]["rect"], old_title["rect"])
                    self.assertEqual(floating, original)

    def test_scrolling_items_paint_one_shared_header_without_false_trim_edge(self):
        for kind in ("clip", "transition"):
            helper = self.make_item_header_painter(kind)
            widget = helper.w
            widget.resize(640, 120)
            widget.track_name_width = 100
            widget.ruler_height = 0
            widget.scroll_bar_thickness = 10
            widget._is_track_locked = lambda _layer: False
            widget._effect_color = lambda _effect: QColor("blue")
            helper._draw_thumbnails = lambda *_args: False
            helper._draw_waveform = lambda *_args: False
            clip = types.SimpleNamespace(id="C1", data={
                "title": "Long video.mp4", "position": 0, "start": 0,
                "end": 100, "duration": 100,
                "effects": [{"id": "E1", "type": "Blur"}],
            })
            widget._effect_icon_rects = []
            image = QImage(640, 120, QImage.Format_ARGB32)
            for left in [150, 80, -5000, -5010, -5010, 700]:
                with self.subTest(kind=kind, left=left):
                    full = QRectF(left, 10, 10000, 70)
                    widget.geometry = types.SimpleNamespace(**{
                        "iter_" + kind + "s": lambda **kwargs: [(full, clip, True)]
                    })
                    image.fill(0)
                    painter = QPainter(image)
                    try:
                        helper.paint(painter)
                    finally:
                        painter.end()
                    if left == 700:
                        self.assertEqual(getattr(widget, "_" + kind + "_text_rects"), [])
                        self.assertEqual(widget._effect_icon_rects, [])
                        continue
                    self.assertEqual(len(getattr(widget, "_" + kind + "_text_rects")), 1)
                    self.assertEqual(len(widget._effect_icon_rects), 1 if kind == "clip" else 0)
                    expected = 151 if left == 150 else 106
                    self.assertEqual(getattr(widget, "_" + kind + "_text_rects")[0]["rect"].left(), expected)
                    # Cached media must not carry a second title or stale hit boxes.
                    if kind == "clip":
                        self.assertEqual(widget._effect_icon_rects[0]["label"], "FX")
                        cached = helper._retime_preview_cache["C1"]
                        self.assertEqual(cached["icons"], [])
                        self.assertIsNone(cached["text_entry"])
                    if left < 100:
                        self.assertNotEqual(image.pixelColor(100, 60), QColor("red"))
                        self.assertNotEqual(image.pixelColor(106, 60), QColor("red"))

    def test_waveform_density_defaults_to_legacy_rate_when_missing(self):
        waveform = self.waveform_module

        self.assertEqual(waveform.waveform_sample_rate({}), 20)
        self.assertEqual(waveform.waveform_sample_rate({"audio_data_rate": 200}), 200)

    def test_new_waveform_density_uses_timeline_preference(self):
        waveform = self.waveform_module
        app = types.SimpleNamespace(
            get_settings=lambda: types.SimpleNamespace(
                get=lambda key: 400 if key == "timeline-waveform-samples-per-second" else None
            )
        )

        with patch.object(waveform, "get_app", return_value=app):
            self.assertEqual(waveform.configured_waveform_sample_rate(), 400)

    def test_absolute_waveform_uses_fixed_root_scale_without_clip_normalization(self):
        waveform = self.waveform_module
        def display(value):
            return waveform.waveform_display_amplitude(
                value, waveform.ABSOLUTE_WAVEFORM_FORMAT
            )

        self.assertEqual(display(0.0), 0.0)
        self.assertAlmostEqual(display(1.0), 1.0)
        self.assertAlmostEqual(display(0.1), math.sqrt(0.1), places=2)
        self.assertLess(display(0.01), display(0.1))
        self.assertEqual(display(2.0), 1.0)

    def test_new_waveform_extraction_is_absolute_and_tagged(self):
        emitted = []
        extracted = types.SimpleNamespace(
            vectors=lambda: ([0.05, 0.1], [0.02, 0.04]),
            clear=lambda: None,
        )
        waveformer = types.SimpleNamespace(ExtractSamples=MagicMock(return_value=extracted))
        reader = types.SimpleNamespace(info=types.SimpleNamespace(has_audio=True))
        source_clip = types.SimpleNamespace(Reader=lambda: reader)
        file_obj = types.SimpleNamespace(
            id="F1",
            data={
                "id": "F1",
                "path": "/project/new.wav",
                "has_audio": True,
                "ui": {},
            },
        )
        app = types.SimpleNamespace(
            window=types.SimpleNamespace(
                WaitCursorSignal=types.SimpleNamespace(emit=lambda *_args: None),
                timeline=types.SimpleNamespace(
                    fileAudioDataReady=types.SimpleNamespace(
                        emit=lambda file_id, ui_data, tid: emitted.append(
                            (file_id, ui_data, tid)
                        )
                    )
                ),
            )
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.waveform_module.File, "get", return_value=file_obj))
            stack.enter_context(patch.object(self.waveform_module, "get_app", return_value=app))
            stack.enter_context(patch.object(self.waveform_module.openshot, "Clip", return_value=source_clip))
            stack.enter_context(patch.object(self.waveform_module.openshot, "AudioWaveformer", return_value=waveformer))
            self.waveform_module.get_waveform_thread("F1", [], "wf-new-1")

        waveformer.ExtractSamples.assert_called_once_with(
            -1, self.waveform_module.SAMPLES_PER_SECOND, False
        )
        completed = [payload for _, payload, _ in emitted if payload["ui"].get("audio_data")]
        from classes.waveform_cache import samples
        for key, expected in (("audio_data", [0.05, 0.1]), ("audio_data_rms", [0.02, 0.04])):
            actual = samples(completed[0]["ui"][key])
            self.assertEqual(len(actual), len(expected))
            for value, reference in zip(actual, expected):
                self.assertAlmostEqual(value, reference)
        self.assertEqual(completed[0]["ui"]["audio_data_rate"], 200)
        self.assertEqual(
            completed[0]["ui"]["audio_data_format"],
            self.waveform_module.ABSOLUTE_WAVEFORM_FORMAT,
        )

    def test_clip_audio_data_ready_preserves_existing_waveform_when_pending_samples_are_none(self):
        helper = types.SimpleNamespace(
            clip_painter=types.SimpleNamespace(clear_cache=lambda: None),
            update=lambda: None,
            get_uuid=lambda: "wf-new",
        )
        clip = types.SimpleNamespace(
            id="C1",
            data={"ui": {
                "audio_data": [0.2, 0.4],
                "audio_data_format": "normalized_peak_v1",
                "waveform_token": "wf-old",
            }},
            save=lambda: None,
        )
        app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(
                actionClearWaveformData=types.SimpleNamespace(setEnabled=lambda _value: None)
            ),
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module.Clip, "get", return_value=clip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            stack.enter_context(patch.object(self.timeline_module.QTimer, "singleShot", side_effect=lambda *_args, **_kwargs: None))
            self.timeline_module.TimelineView.clipAudioDataReady_Triggered(
                helper,
                "C1",
                {"ui": {"audio_data": None}},
                "wf-pending-1",
            )

        self.assertEqual(clip.data["ui"]["audio_data"], [0.2, 0.4])
        self.assertEqual(clip.data["ui"]["audio_data_format"], "normalized_peak_v1")
        self.assertEqual(clip.data["ui"]["waveform_token"], "wf-old")

    def test_draw_thumbnails_entire_style_uses_expected_linear_frames(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 3.0,
                "duration": 3.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
            },
        )

        frames = self.collect_thumbnail_frames(clip)

        self.assertEqual(frames, [25, 61])

    def test_draw_thumbnails_entire_style_freeze_curve_maps_to_reader_frames(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 3.0,
                "duration": 3.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 25, "Y": 25}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 49, "Y": 25}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 73, "Y": 49}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(clip)

        self.assertEqual(frames, [25, 37])

    def test_draw_thumbnails_entire_style_reverse_curve_uses_reversed_reader_frames(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 3.0,
                "duration": 3.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 72}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 73, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(clip)

        self.assertEqual(frames, [48, 13])

    def test_draw_thumbnails_entire_style_reverse_curve_with_trimmed_start_uses_trimmed_reader_frames(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 1.0,
                "end": 4.0,
                "duration": 3.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 10.0},
                "time": {
                    "Points": [
                        {"co": {"X": 25, "Y": 96}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 97, "Y": 25}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(clip)

        self.assertEqual(frames, [84, 49])

    def test_draw_thumbnails_entire_style_reverse_curve_uses_reader_frame_range_in_mixed_fps_project(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 52.2,
                "duration": 52.2,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 52.2, "video_length": 1252},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1566}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 1567, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(
            clip,
            duration=52.2,
            inner_width=345.6,
            pixels_per_second=(345.6 / 52.2),
            project_fps=30.0,
        )

        self.assertEqual(frames[:2], [1169, 989])
        self.assertEqual(frames, sorted(frames, reverse=True))
        self.assertTrue(all(1 <= frame <= 1252 for frame in frames))

    def test_draw_thumbnails_entire_style_mixed_fps_reverse_curve_returns_reader_frames(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 52.2,
                "duration": 52.2,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 52.2, "video_length": 1252},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1566}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 1567, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(
            clip,
            duration=52.2,
            inner_width=396.6,
            pixels_per_second=(396.6 / 52.2),
            project_fps=30.0,
        )

        # Sample the actual pixel-slot centers before mapping to reader frames.
        self.assertEqual(frames, [1175, 1025, 875, 725, 570, 420, 270, 114, 18])

    def test_draw_thumbnails_entire_style_long_retimed_clip_generates_tail_slots(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 400.0,
                "duration": 400.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0, "video_length": 72},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 1}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 9601, "Y": 72}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(
            clip,
            duration=400.0,
            inner_width=9600.0,
            pixels_per_second=24.0,
            project_fps=24.0,
        )

        self.assertGreater(len(frames), 150)
        self.assertEqual(frames[-1], 72)

    def test_build_thumbnail_slots_entire_style_keeps_world_anchored_partial_tail(self):
        painter = self.make_clip_painter(thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0)
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 1.7,
                "end": 8.2,
                "duration": 6.5,
                "position": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 20.0},
            },
        )
        clip_duration = 6.5
        inner = self.clip_paint_module.QRectF(0.0, 0.0, clip_duration * 24.0, 40.0)
        segment = {
            "offset_seconds": 0.0,
            "duration_seconds": clip_duration,
            "clip_duration": clip_duration,
            "segment_width": clip_duration * 24.0,
            "clip_width": clip_duration * 24.0,
            "includes_start": True,
            "includes_end": True,
        }
        timing = painter._segment_timing(segment, clip_duration)

        slots, interval = painter._build_thumbnail_slots(clip, inner, segment, "entire", timing)
        starts = [round(float(slot_start), 3) for slot_start, _ in slots]

        self.assertEqual(interval, 2.0)
        self.assertIn(6.3, starts)
        self.assertNotIn(4.5, starts)

    def test_build_thumbnail_slots_entire_style_time_stretch_keeps_tail_slots_past_raw_media_end(self):
        painter = self.make_clip_painter(thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0)
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 8.0,
                "end": 18.0,
                "duration": 10.0,
                "position": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 12.0, "video_length": 288},
                "time": {
                    "Points": [
                        {"co": {"X": 193, "Y": 193}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 433, "Y": 288}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )
        clip_duration = 10.0
        inner = self.clip_paint_module.QRectF(0.0, 0.0, clip_duration * 24.0, 40.0)
        segment = {
            "offset_seconds": 0.0,
            "duration_seconds": clip_duration,
            "clip_duration": clip_duration,
            "segment_width": clip_duration * 24.0,
            "clip_width": clip_duration * 24.0,
            "includes_start": True,
            "includes_end": True,
        }
        timing = painter._segment_timing(segment, clip_duration)

        slots, interval = painter._build_thumbnail_slots(clip, inner, segment, "entire", timing)
        starts = [round(float(slot_start), 3) for slot_start, _ in slots]

        self.assertEqual(interval, 2.0)
        self.assertIn(8.0, starts)

    def test_build_thumbnail_slots_entire_style_uses_pixel_stable_geometry(self):
        pixels_per_second = 23.8
        painter = self.make_clip_painter(
            thumbnail_style="entire",
            pixels_per_second=pixels_per_second,
            project_fps=24.0,
        )
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 12.0,
                "duration": 12.0,
                "position": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 12.0},
            },
        )
        inner = self.clip_paint_module.QRectF(
            0.0,
            0.0,
            12.0 * pixels_per_second,
            40.0,
        )
        segment = {
            "offset_seconds": 0.0,
            "duration_seconds": 12.0,
            "clip_duration": 12.0,
            "segment_width": 12.0 * pixels_per_second,
            "clip_width": 12.0 * pixels_per_second,
            "includes_start": True,
            "includes_end": True,
        }
        timing = painter._segment_timing(segment, 12.0)

        slots, _interval = painter._build_thumbnail_slots(clip, inner, segment, "entire", timing)
        rects = [
            rect
            for _slot_start, rect in slots
            if rect.x() >= 0.0 and rect.right() <= inner.right()
        ]
        spacings = [
            round(rects[index + 1].x() - rects[index].x(), 6)
            for index in range(len(rects) - 1)
        ]

        self.assertGreaterEqual(len(spacings), 2)
        self.assertTrue(
            all(
                math.isclose(spacing, rects[0].width(), abs_tol=1e-6)
                for spacing in spacings
            )
        )

    def test_slider_zoom_keeps_thumbnails_attached_to_clips_and_scale_consistent(self):
        base = self.qwidget_base_module.TimelineWidgetBase
        for edge in ("left", "right"):
            for factors in ((1.0, 0.9, 0.8, 0.9, 1.0), (0.06, 0.05, 0.04, 0.03, 0.06)):
                with self.subTest(edge=edge, factors=factors):
                    painter = self.make_clip_painter()
                    helper = painter.w
                    slider = types.SimpleNamespace(
                        _syncing_backend=True, zoom_factor=1.0,
                        left_handle_dragging=edge == "left",
                        right_handle_dragging=edge == "right",
                        scrollbar_position=[0.0, 1.0, 0.0, 1000.0],
                        setZoomFactor=lambda *args, **kwargs: None,
                        update_scrollbars=lambda *args: None,
                    )
                    helper.win = types.SimpleNamespace(sliderZoomWidget=slider)
                    helper.scrollbar_position = [0.0, 1.0, 10000.0, 1000.0]
                    helper._external_zoom_span = None
                    helper._suspend_changed_update = 0
                    helper.is_auto_center = False
                    helper.changed = lambda _action: None
                    helper._schedule_viewport_thumbnail_reset = lambda: None
                    helper._clamp_zoom_factor = lambda value: base._clamp_zoom_factor(helper, value)
                    helper._current_project_duration = lambda: 100.0
                    helper._center_on_seconds = lambda *args, **kwargs: base._center_on_seconds(helper, *args, **kwargs)
                    helper.setZoomFactor = lambda *args, **kwargs: base.setZoomFactor(helper, *args, **kwargs)
                    clip = types.SimpleNamespace(id="still", data={
                        "position": 0.0, "start": 0.0, "end": 100.0,
                        "reader": {"type": "QtImageReader", "duration": 100.0},
                    })
                    phases = []
                    app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: 100.0))
                    with patch.object(self.qwidget_base_module, "get_app", return_value=app):
                        for factor in factors:
                            requested_width = factor / 10.0
                            left = 0.5 - requested_width if edge == "left" else 0.5
                            slider.scrollbar_position[:2] = [left, left + requested_width]
                            base._apply_external_zoom(helper, factor)
                            self.assertAlmostEqual(helper.scrollbar_position[2], 100.0 * helper.pixels_per_second)
                            self.assertAlmostEqual(
                                (helper.scrollbar_position[1] - helper.scrollbar_position[0]) *
                                helper.scrollbar_position[2], 1000.0)
                            fixed = helper.scrollbar_position[1 if edge == "left" else 0]
                            self.assertAlmostEqual(fixed, 0.5)
                            phase = painter._thumbnail_grid_phase(clip, 48.0)
                            # Slider resizing must preserve the clip-local tile
                            # offset, not pin the strip behind moving clip edges.
                            phases.append(phase)
                    for phase in phases[1:]:
                        self.assertAlmostEqual(phase, phases[0], places=6)

                    # Release/repaint must not snap the strip to another grid.
                    slider.left_handle_dragging = slider.right_handle_dragging = False
                    self.assertAlmostEqual(painter._thumbnail_grid_phase(clip, 48.0), phases[-1])

                    # Switching back to playhead-anchored zoom retains the
                    # established viewport phase, without an initial jump.
                    screen_phase = (phases[-1] - helper.h_scroll_offset) % 48.0
                    helper._zoom_playhead_anchor = (50.0, 500.0)
                    with patch.object(self.qwidget_base_module, "get_app", return_value=app):
                        base.setZoomFactor(helper, helper.zoom_factor * 1.1, emit=False)
                    phase = painter._thumbnail_grid_phase(clip, 48.0)
                    self.assertAlmostEqual((phase - helper.h_scroll_offset) % 48.0, screen_phase)

    def test_thumbnail_grid_stays_fixed_during_anchored_smooth_zoom(self):
        # Exercise the tail of a still image and five-frame cuts, including
        # repositioned media. A media-zero grid slips faster at later times.
        for position, start, duration, anchor in (
            (0.0, 0.0, 10.0, 0.0),
            (0.0, 0.0, 10.0, 9.5),
            (9.5, 9.5, 5.0 / 30.0, 9.6),
            (109.5, 9.5, 5.0 / 30.0, 109.6),
        ):
            with self.subTest(position=position, start=start):
                painter = self.make_clip_painter(pixels_per_second=1600.0, project_fps=30.0)
                clip = types.SimpleNamespace(id="C1", data={
                    "position": position, "start": start, "end": start + duration,
                    "duration": duration, "reader": {"duration": 10.0},
                })
                phases = []
                for pps in (1600.0, 1600.3, 1601.1, 1610.0, 1800.0, 2000.0, 1800.0, 1600.0):
                    painter.w.pixels_per_second = pps
                    painter.w.h_scroll_offset = max(0.0, anchor * pps - 100.0)
                    left = max(0.0, (painter.w.h_scroll_offset - position * pps) / pps)
                    span = min(duration - left, 200.0 / pps)
                    segment = {
                        "offset_seconds": left, "duration_seconds": span,
                        "clip_duration": duration, "clip_width": duration * pps,
                        "segment_width": span * pps,
                    }
                    slots, interval = painter._build_thumbnail_slots(
                        clip, QRectF(0, 0, span * pps, 40), segment, "entire", {}
                    )
                    self.assertGreater(len(slots), 1)
                    for slot_time, rect in slots:
                        self.assertAlmostEqual(slot_time, left + rect.left() / pps)
                        self.assertAlmostEqual(interval, rect.width() / pps)
                    screen_x = position * pps - painter.w.h_scroll_offset + left * pps + slots[0][1].left()
                    phases.append(screen_x % slots[0][1].width())
                for phase in phases[1:]:
                    self.assertAlmostEqual(phase, phases[0], places=6)

                # Panning at a fixed zoom must still move the strip with media.
                phase_before = painter._thumbnail_grid_phase(clip, 48.0)
                painter.w.h_scroll_offset += 17.0
                self.assertEqual(painter._thumbnail_grid_phase(clip, 48.0), phase_before)

    def test_clip_render_cache_distinguishes_subpixel_pan_at_extreme_zoom(self):
        painter = self.make_clip_painter(pixels_per_second=2000.0)
        clip = types.SimpleNamespace(id="C1", data={
            "position": 0.0, "start": 0.0, "end": 10.0, "duration": 10.0,
        })
        # The old four-decimal time key maps both offsets to the same cache
        # entry, despite different pixel geometry. Identical views still reuse it.
        painter._draw_clip_contents = MagicMock(return_value=([], False, None))
        segment = QRectF(0, 0, 300, 40)
        for offset in (18000.0, 18000.0, 18000.08, 18000.08):
            painter.w.h_scroll_offset = offset
            result = painter._clip_pixmap(QRectF(-offset, 0, 20000, 40), segment, clip)
            self.assertIsNotNone(result)
        self.assertEqual(painter._draw_clip_contents.call_count, 2)

    def test_frame_bands_overlay_media_at_eighth_opacity_and_preserve_headers(self):
        painter = self.make_clip_painter()
        widget = painter.w
        widget.track_name_width = 0
        widget.ruler_height = 0
        widget.scroll_bar_thickness = 0
        widget._is_track_locked = lambda _layer: False
        clip = types.SimpleNamespace(id="C1", data={"layer": 1})
        widget.geometry = types.SimpleNamespace(iter_clips=lambda **kwargs: [(QRectF(0, 0, 100, 40), clip, False)])
        cfg = {"pps": 600.0, "fps": 30.0, "offset_px": 15.0}
        widget.track_painter = types.SimpleNamespace(_frame_banding_config=lambda: cfg)
        painter._draw_item_header = lambda canvas, *_args: canvas.fillRect(QRectF(0, 0, 10, 10), QColor("red"))
        for background in ("white", "black"):
            for banding in (True, False):
                with self.subTest(background=background, banding=banding):
                    widget.track_painter._frame_banding_config = lambda: cfg if banding else None
                    painter._draw_clip = lambda canvas, *_args: canvas.fillRect(QRectF(0, 0, 100, 40), QColor(background))
                    image = QImage(100, 40, QImage.Format_ARGB32)
                    image.fill(Qt.transparent)
                    canvas = QPainter(image)
                    try:
                        painter.paint(canvas)
                    finally:
                        canvas.end()
                    # Titles stay above the overlay, and the media stays opaque.
                    self.assertEqual(image.pixelColor(5, 5), QColor("red"))
                    for x in (3, 10, 30, 50, 70, 90):
                        frame = (x + 15) // 20
                        original = 255 if background == "white" else 0
                        expected = original
                        if banding:
                            expected = min(255, original + 32) if frame % 2 == 0 else max(0, original - 32)
                        pixel = image.pixelColor(x, 20)
                        self.assertEqual(pixel.alpha(), 255)
                        self.assertAlmostEqual(pixel.red(), expected, delta=1)
                        self.assertEqual(pixel.red(), pixel.green())
                        self.assertEqual(pixel.red(), pixel.blue())
                    self.assertEqual(image.pixelColor(25, 0), QColor(background))

    def test_frame_bands_align_with_fractional_fps_and_scroll(self):
        painter = self.make_clip_painter()
        painter.w.track_name_width = 17
        cfg = {"pps": 997.0, "fps": 30000.0 / 1001.0, "offset_px": 26731.25}
        canvas = MagicMock()
        painter._draw_frame_bands(canvas, QRectF(-100, 0, 1000, 40), QRectF(17, 0, 300, 40), cfg)
        self.assertGreater(canvas.fillRect.call_count, 5)
        for call in canvas.fillRect.call_args_list:
            rect = call.args[0]
            frame = (rect.left() - 17 + cfg["offset_px"]) / cfg["pps"] * cfg["fps"]
            self.assertAlmostEqual(frame, round(frame), places=8)
            self.assertAlmostEqual(rect.width(), cfg["pps"] / cfg["fps"])
            color = call.args[1]
            self.assertEqual(color.alpha(), 32)
            self.assertEqual(color.red(), 255 if round(frame) % 2 == 0 else 0)

    def test_thumbnail_strip_samples_visible_positions_across_zoom_levels(self):
        # Fractional frames per slot must not accumulate into source-time drift,
        # even far from the media origin or with a trimmed, repositioned clip.
        for fps_num, fps_den in ((30, 1), (24000, 1001), (30000, 1001), (60000, 1001)):
            for trim_start in (0.0, 120.37):
                for pixels_per_second in (609.0, 676.7, 751.9, 2400.0):
                    with self.subTest(fps=fps_num / fps_den, trim_start=trim_start, zoom=pixels_per_second):
                        painter = self.make_clip_painter(
                            pixels_per_second=pixels_per_second, project_fps=30.0
                        )
                        painter.w.theme.clip.thumb_width = 116
                        clip = types.SimpleNamespace(id="C1", data={
                            "file_id": "F1", "start": trim_start,
                            "end": trim_start + 60.0, "duration": 60.0,
                            "position": 7.0,
                            "reader": {"fps": {"num": fps_num, "den": fps_den}, "duration": 200.0},
                        })
                        inner = QRectF(42.0, 0.0, 1100.0, 65.0)
                        segment = {
                            "segment_width": inner.width(),
                            "clip_width": 60.0 * pixels_per_second,
                            "offset_seconds": 22.0,
                            "duration_seconds": inner.width() / pixels_per_second,
                            "clip_duration": 60.0,
                            "includes_start": False, "includes_end": False,
                        }
                        slots, interval = painter._build_thumbnail_slots(
                            clip, inner, segment, "entire", painter._segment_timing(segment, 60.0)
                        )
                        for slot_start, rect in slots:
                            self.assertAlmostEqual(
                                slot_start, 22.0 + (rect.left() - inner.left()) / pixels_per_second
                            )
                            self.assertAlmostEqual(interval, rect.width() / pixels_per_second)
                        requests = []

                        def capture(_clip, clip_key, file_id, frame, rect, generation, **kwargs):
                            requests.append((frame, rect))
                            return None

                        painter._get_thumbnail_pixmap = capture
                        painter._draw_thumbnails(None, clip, inner, segment)
                        self.assertGreater(len(requests), 5)
                        for frame, rect in requests:
                            visible_center = (
                                max(rect.left(), inner.left()) + min(rect.right(), inner.right())
                            ) / 2.0
                            expected_time = trim_start + 22.0 + (
                                visible_center - inner.left()
                            ) / pixels_per_second
                            # Allow local cache rounding, but never cumulative drift.
                            self.assertAlmostEqual(
                                (frame - 1) / (fps_num / fps_den), expected_time, delta=0.26
                            )

    def test_direct_text_thumbnails_paint_clip_owned_png_and_follow_history(self):
        from classes.direct_text import default_text, render_text

        with tempfile.TemporaryDirectory() as folder:
            painter = self.make_clip_painter()
            self.addCleanup(painter.w.deleteLater)
            requests = []
            painter.w.thumbnail_manager = types.SimpleNamespace(
                request_thumbnail=lambda *args: requests.append(args)
            )
            style = default_text(320, 180)
            style.update(text="Hello", font_size=32, width=160, height=64)
            white_path = render_text(style, folder)
            style["color"] = "#ff0000"
            red_path = render_text(style, folder)
            clip = types.SimpleNamespace(id="TEXT", data={
                "direct_text": style, "position": 0.0, "start": 0.0,
                "end": 5.0, "duration": 5.0,
                "reader": {"path": white_path, "width": 160, "height": 64},
            })
            inner = QRectF(0, 0, 120, 48)

            def render(path):
                clip.data["reader"]["path"] = path
                image = QImage(120, 48, QImage.Format_ARGB32)
                image.fill(QColor("black"))
                canvas = QPainter(image)
                try:
                    self.assertFalse(painter._draw_thumbnails(canvas, clip, inner, None))
                finally:
                    canvas.end()
                return image

            first = render(white_path)
            self.assertGreater(sum(first.pixelColor(x, y).green() > 20
                                   for x in range(120) for y in range(48)), 100)
            edited = render(red_path)
            self.assertGreater(sum(edited.pixelColor(x, y).red() > 20
                                   for x in range(120) for y in range(48)), 100)
            self.assertEqual(sum(edited.pixelColor(x, y).green()
                                 for x in range(120) for y in range(48)), 0)
            self.assertEqual(render(white_path), first)  # undo
            self.assertEqual(render(red_path), edited)  # redo

            # A saved project resolves clip-owned assets without a File object.
            from classes.assets import get_assets_path
            from qt_api import QApplication
            project_file = os.path.join(folder, "saved.osp")
            title_folder = os.path.join(get_assets_path(project_file), "title")
            saved_path = render_text(style, title_folder)
            token = "@assets/title/" + os.path.basename(saved_path)
            with patch.object(QApplication.instance(), "project",
                              types.SimpleNamespace(current_filepath=project_file), create=True):
                self.assertEqual(render(token), edited)
            self.assertEqual(requests, [])
            painter.invalidate_clip_thumbnails(clip.id)
            self.assertEqual(painter.thumb_cache, {})

    def test_text_source_thumbnails_render_off_the_gui_thread(self):
        from classes.direct_text import default_text
        from qt_api import QApplication

        with tempfile.TemporaryDirectory() as folder:
            painter = self.make_clip_painter()
            self.addCleanup(painter.w.deleteLater)
            painter.w.thumbnail_manager = types.SimpleNamespace(request_thumbnail=lambda *args: None)
            style = default_text(320, 180)
            style.update(text="Async", font_size=32, width=160, height=64)
            clip = types.SimpleNamespace(id="ASYNC", data={
                "direct_text": style, "position": 0.0, "start": 0.0, "end": 5.0, "duration": 5.0,
                "file_id": "F1", "reader": {"type": "QtTextReader", "width": 160, "height": 64},
            })
            inner = QRectF(0, 0, 120, 48)

            def paint():
                image = QImage(120, 48, QImage.Format_ARGB32)
                image.fill(QColor("black"))
                canvas = QPainter(image)
                try:
                    pending = painter._draw_thumbnails(canvas, clip, inner, None)
                finally:
                    canvas.end()
                lit = sum(image.pixelColor(x, y).lightness() > 128 for x in range(120) for y in range(48))
                return pending, lit

            def finish_workers():
                painter._text_thumb_pool.waitForDone()
                QApplication.processEvents()  # deliver the queued finished signal

            with patch.object(info, "THUMBNAIL_PATH", folder):
                # First paint never renders on the GUI thread: pending, nothing drawn.
                self.assertEqual(paint(), (True, 0))
                self.assertEqual(len(painter._text_thumb_jobs), 1)
                self.assertEqual(paint()[0], True)  # no duplicate job while rendering
                finish_workers()
                self.assertEqual(painter._text_thumb_jobs, set())
                pending, lit = paint()
                self.assertFalse(pending)
                self.assertGreater(lit, 20)

                # Cleared thumbnails are rendered again rather than staying blank.
                path = next(iter(painter._text_thumb_ready))
                os.remove(path)
                painter.thumb_cache.clear()
                self.assertEqual(paint(), (True, 0))
                self.assertEqual(paint(), (True, 0))
                finish_workers()
                self.assertTrue(os.path.exists(path))
                self.assertFalse(paint()[0])
                painter.shutdown_text_thumbnails()

    def test_text_clip_thumbnails_tile_like_media_thumbnails(self):
        from classes.direct_text import default_text
        from classes import info

        with tempfile.TemporaryDirectory() as folder:
            painter = self.make_clip_painter(pixels_per_second=24.0)
            self.addCleanup(painter.w.deleteLater)
            # Use the source aspect ratio, as clips without a theme width do.
            painter.w.theme.clip.thumb_width = 0
            style = default_text(1280, 720)
            # A wide text box must not widen the slots: the thumbnail image
            # has the media thumbnail shape, so tiles would leave gaps.
            style.update(text="Text", width=1280, height=180)
            clip = types.SimpleNamespace(id="TILES", data={
                "direct_text": style, "position": 0.0, "start": 0.0, "end": 20.0, "duration": 20.0,
                "file_id": "F1", "reader": {"type": "QtTextReader", "width": 1280, "height": 180},
            })
            inner = QRectF(0, 0, 400, 48)

            def paint():
                image = QImage(400, 48, QImage.Format_ARGB32)
                image.fill(QColor("magenta"))
                canvas = QPainter(image)
                try:
                    pending = painter._draw_thumbnails(canvas, clip, inner, None)
                finally:
                    canvas.end()
                return pending, image

            with patch.object(info, "THUMBNAIL_PATH", folder):
                paint()
                painter._text_thumb_pool.waitForDone()
                QApplication.processEvents()
                pending, image = paint()
                painter.shutdown_text_thumbnails()
            self.assertFalse(pending)
            gaps = [x for x in range(400) if image.pixelColor(x, 24) == QColor("magenta")]
            self.assertEqual(gaps, [], "Text thumbnails tile across the clip like media thumbnails")

    def test_thumbnail_strip_renders_correct_cached_frames_during_repeated_zoom(self):
        # Encode source frame numbers in solid-color PNGs so we can verify the
        # actual painted pixels through the normal request, load, and cache path.
        for fps_num in (24000, 30000, 60000):
            with self.subTest(fps=fps_num / 1001.0), tempfile.TemporaryDirectory() as folder:
                fps = fps_num / 1001.0
                painter = self.make_clip_painter(project_fps=30.0)
                painter.w.theme.clip.thumb_width = 116
                clip = types.SimpleNamespace(id="C1", data={
                    "file_id": "F1", "start": 120.37, "end": 180.37,
                    "duration": 60.0, "position": 7.0,
                    "reader": {"fps": {"num": fps_num, "den": 1001}, "duration": 200.0},
                })
                requests = []
                painter.w.thumbnail_manager = types.SimpleNamespace(
                    request_thumbnail=lambda *args: requests.append(args)
                )
                painter._existing_thumb_path = lambda *args: ""
                inner = QRectF(42.0, 0.0, 1100.0, 65.0)
                snapshots = {}
                stale_requests = []

                def render(segment):
                    image = QImage(1200, 65, QImage.Format_ARGB32)
                    image.fill(QColor("magenta"))
                    canvas = QPainter(image)
                    try:
                        pending = painter._draw_thumbnails(canvas, clip, inner, segment)
                    finally:
                        canvas.end()
                    return image, pending

                def deliver(request):
                    clip_id, file_id, frame, generation = request
                    path = os.path.join(folder, f"{frame}.png")
                    thumbnail = QImage(116, 65, QImage.Format_ARGB32)
                    thumbnail.fill(QColor((frame >> 16) & 255, (frame >> 8) & 255, frame & 255))
                    self.assertTrue(thumbnail.save(path))
                    painter.handle_thumbnail_ready(clip_id, frame, path, generation)

                zooms = (609.0, 676.7, 751.9, 2400.0, 751.9, 676.7, 609.0, 2400.0, 609.0)
                for generation, zoom in enumerate(zooms, 1):
                    painter.w.pixels_per_second = zoom
                    painter.w.thumbnail_generation = generation
                    painter.expire_thumbnail_requests(generation)
                    painter.clear_render_cache()
                    # Keep a fixed playhead time at the same screen position.
                    offset = 22.25 - (206.0 - inner.left()) / zoom
                    segment = {
                        "segment_width": inner.width(), "clip_width": 60.0 * zoom,
                        "offset_seconds": offset, "duration_seconds": inner.width() / zoom,
                        "clip_duration": 60.0, "includes_start": False, "includes_end": False,
                    }
                    requests.clear()
                    render(segment)
                    if generation == 1:
                        # Leave one old-generation request outstanding during zoom.
                        self.assertGreater(len(requests), 1)
                        stale_requests.append(requests.pop())
                    if generation == 2:
                        cache_before = dict(painter.thumb_cache)
                        pending_before = dict(painter._thumb_pending)
                        for request in stale_requests:
                            deliver(request)
                        self.assertEqual(painter.thumb_cache, cache_before)
                        self.assertEqual(painter._thumb_pending, pending_before)
                    if zoom in snapshots:
                        self.assertEqual(requests, [], "Returning to a populated zoom should reuse its frames")
                    for request in requests:
                        deliver(request)
                    if generation == 1:
                        # Zoom away with a partially populated cache and work
                        # still in flight. Its result will arrive at generation 2.
                        self.assertTrue(painter.thumb_cache)
                        self.assertTrue(painter._thumb_pending)
                        continue
                    image, pending = render(segment)
                    self.assertFalse(pending)
                    self.assertTrue(painter.thumb_cache)
                    # Read rendered pixels independently of the slot builder.
                    for x in range(50, 1135, 17):
                        color = image.pixelColor(x, 32)
                        frame = (color.red() << 16) | (color.green() << 8) | color.blue()
                        expected_time = 120.37 + offset + (x - inner.left()) / zoom
                        self.assertAlmostEqual(
                            (frame - 1) / fps, expected_time,
                            delta=0.26 + 58.0 / zoom,
                        )
                    if zoom in snapshots:
                        self.assertEqual(image, snapshots[zoom])
                    else:
                        snapshots[zoom] = image

    def test_expire_thumbnail_requests_clears_edge_slot_fallback_cache(self):
        painter = self.make_clip_painter(thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0)
        painter._thumb_pending = {
            ("C1", 1): 3,
            ("C1", 30): 4,
        }
        painter._thumb_regions = {
            ("C1", 1): self.clip_paint_module.QRectF(0.0, 0.0, 48.0, 36.0),
            ("C1", 30): self.clip_paint_module.QRectF(48.0, 0.0, 48.0, 36.0),
        }
        painter._thumb_missing_logged = {("C1", 1), ("C1", 30)}
        painter._slot_fallback_cache = {
            ("C1", "edge-start"): object(),
            ("C1", "edge-end"): object(),
        }

        painter.expire_thumbnail_requests(4)

        self.assertNotIn(("C1", 1), painter._thumb_pending)
        self.assertIn(("C1", 30), painter._thumb_pending)
        self.assertEqual(painter._slot_fallback_cache, {})

    def test_draw_thumbnails_start_style_reverse_curve_uses_last_reader_frame(self):
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 3.0,
                "duration": 3.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
                "time": {
                    "Points": [
                        {"co": {"X": 1, "Y": 72}, "interpolation": openshot.LINEAR},
                        {"co": {"X": 73, "Y": 1}, "interpolation": openshot.LINEAR},
                    ]
                },
            },
        )

        frames = self.collect_thumbnail_frames(clip, thumbnail_style="start")

        self.assertEqual(frames, [72])

    def test_draw_thumbnails_entire_style_trim_preview_keeps_static_center_samples(self):
        painter = self.make_clip_painter(thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0)
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.5,
                "end": 2.5,
                "duration": 2.0,
                "position": 0.5,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
            },
        )
        painter.w._pending_clip_overrides = {
            "C1": {
                "start": 0.5,
                "end": 2.5,
                "position": 0.5,
                "initial_start": 0.0,
                "initial_end": 3.0,
                "initial_position": 0.0,
                "scale": False,
            }
        }
        painter.w._resizing_item = clip
        painter.w._press_hit = "clip-edge"
        painter.w.clip_has_pending_override = lambda candidate: getattr(candidate, "id", None) == "C1"
        cached = self.clip_paint_module.QPixmap(72, 40)
        cached.fill(QColor("yellow"))
        painter._retime_preview_cache["C1"] = {"pix": cached, "blur": 0.0}

        drawn = []

        class FakePainter:
            def save(self):
                pass

            def restore(self):
                pass

            def setClipRect(self, rect, mode):
                drawn.append(("clip", rect, mode))

            def drawPixmap(self, offset, pix):
                drawn.append(("pix", offset, pix))

            def setBrush(self, *_args, **_kwargs):
                pass

            def setPen(self, *_args, **_kwargs):
                pass

            def setRenderHint(self, *_args, **_kwargs):
                pass

            def drawPath(self, *_args, **_kwargs):
                pass

            def drawRoundedRect(self, *_args, **_kwargs):
                pass

            def drawRect(self, *_args, **_kwargs):
                pass

        painter._draw_clip(FakePainter(), self.clip_paint_module.QRectF(12, 0, 48, 40), self.clip_paint_module.QRectF(12, 0, 48, 40), clip, None, False)

        pix_call = next(item for item in drawn if item[0] == "pix")
        offset = pix_call[1]
        self.assertEqual(offset.x(), 0.0)

    def test_draw_thumbnails_entire_style_partial_leading_slot_uses_visible_center_sampling(self):
        painter = self.make_clip_painter(thumbnail_style="entire", pixels_per_second=24.0, project_fps=24.0)
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 4.0,
                "duration": 4.0,
                "position": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 4.0},
            },
        )
        frames = []

        def fake_get_thumbnail_pixmap(_self, _clip, clip_key, file_id, frame, rect, generation, allow_request=True):
            frames.append(frame)
            return None

        painter._get_thumbnail_pixmap = types.MethodType(fake_get_thumbnail_pixmap, painter)
        painter._frame_rounding_increment = lambda *args, **kwargs: 1
        inner = self.clip_paint_module.QRectF(0, 0, 72.0, 40)
        segment = {
            "segment_width": 72.0,
            "clip_width": 96.0,
            "offset_seconds": 0.25,
            "duration_seconds": 3.0,
            "clip_duration": 4.0,
            "includes_start": False,
            "includes_end": False,
        }

        painter._draw_thumbnails(None, clip, inner, segment)

        self.assertGreaterEqual(len(frames), 1)
        self.assertEqual(frames[0], 28)

    def test_trim_preview_freezes_edge_thumbnail_styles(self):
        for style in ("start", "start-end"):
            with self.subTest(style=style):
                painter = self.make_clip_painter(
                    thumbnail_style=style,
                    pixels_per_second=24.0,
                    project_fps=24.0,
                )
                clip = types.SimpleNamespace(
                    id="C1",
                    data={
                        "file_id": "F1",
                        "start": 0.5,
                        "end": 2.5,
                        "duration": 2.0,
                        "position": 0.5,
                        "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
                    },
                )
                painter.w._pending_clip_overrides = {
                    "C1": {
                        "start": 0.5,
                        "end": 2.5,
                        "position": 0.5,
                        "initial_start": 0.0,
                        "initial_end": 3.0,
                        "initial_position": 0.0,
                        "scale": False,
                    }
                }
                painter.w._resizing_item = clip
                painter.w._press_hit = "clip-edge"
                painter.w.clip_has_pending_override = (
                    lambda candidate: getattr(candidate, "id", None) == "C1"
                )
                cached = self.clip_paint_module.QPixmap(72, 40)
                cached.fill(QColor("yellow"))
                painter._retime_preview_cache["C1"] = {"pix": cached, "blur": 0.0}

                def fail_clip_pixmap(*_args, **_kwargs):
                    raise AssertionError(
                        "edge thumbnail styles should not regenerate during trim"
                    )

                painter._clip_pixmap = types.MethodType(fail_clip_pixmap, painter)

                class FakePainter:
                    def save(self):
                        pass

                    def restore(self):
                        pass

                    def setClipRect(self, *_args, **_kwargs):
                        pass

                    def drawPixmap(self, *_args, **_kwargs):
                        pass

                    def setBrush(self, *_args, **_kwargs):
                        pass

                    def setPen(self, *_args, **_kwargs):
                        pass

                    def setRenderHint(self, *_args, **_kwargs):
                        pass

                    def drawPath(self, *_args, **_kwargs):
                        pass

                    def drawRoundedRect(self, *_args, **_kwargs):
                        pass

                    def drawRect(self, *_args, **_kwargs):
                        pass

                painter._draw_clip(
                    FakePainter(),
                    self.clip_paint_module.QRectF(12, 0, 48, 40),
                    self.clip_paint_module.QRectF(12, 0, 48, 40),
                    clip,
                    None,
                    False,
                )

    def test_clip_pixmap_preserves_partial_thumbnail_render_for_trim_freeze(self):
        painter = self.make_clip_painter(
            thumbnail_style="entire",
            pixels_per_second=24.0,
            project_fps=24.0,
        )
        clip = types.SimpleNamespace(
            id="C1",
            data={
                "file_id": "F1",
                "start": 0.0,
                "end": 3.0,
                "duration": 3.0,
                "position": 0.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 3.0},
            },
        )

        def fake_draw_contents(_self, _painter, _clip, _inner, _segment):
            return [], True, None

        painter._draw_clip_contents = types.MethodType(fake_draw_contents, painter)
        full_rect = self.clip_paint_module.QRectF(0.0, 0.0, 72.0, 40.0)
        segment_rect = self.clip_paint_module.QRectF(0.0, 0.0, 72.0, 40.0)

        result = painter._clip_pixmap(full_rect, segment_rect, clip)

        self.assertIsNotNone(result)
        self.assertTrue(result[3])
        self.assertIn("C1", painter._retime_preview_cache)
        cached = painter._retime_preview_cache["C1"]
        self.assertIsInstance(cached.get("pix"), self.clip_paint_module.QPixmap)
        self.assertFalse(cached.get("pix").isNull())

    def test_invalidate_clip_thumbnails_can_preserve_trim_preview_cache(self):
        painter = self.make_clip_painter()
        cached = self.clip_paint_module.QPixmap(72, 40)
        cached.fill(QColor("yellow"))
        painter._retime_preview_cache["C1"] = {"pix": cached, "blur": 0.0}

        painter.invalidate_clip_thumbnails(
            "C1",
            drop_cache=False,
            drop_pending=True,
            drop_fallback=False,
            drop_preview=False,
            invalidate_render_cache=False,
        )

        self.assertIn("C1", painter._retime_preview_cache)

    def test_clear_render_cache_preserves_loaded_thumbnail_pixmaps(self):
        painter = self.make_clip_painter()
        thumb = self.clip_paint_module.QPixmap(48, 36)
        thumb.fill(QColor("blue"))
        painter.thumb_cache[("C1", 25)] = thumb
        painter.clip_cache[("C1", 72, 40, None, 1.0, 0.0, 3.0, True, True)] = ("cached", 0.0, [], False, None)
        painter._retime_preview_cache["C1"] = {"pix": thumb, "blur": 0.0}

        painter.clear_render_cache()

        self.assertEqual(painter.clip_cache, {})
        self.assertIn(("C1", 25), painter.thumb_cache)
        self.assertEqual(painter._retime_preview_cache, {})

    def test_existing_thumb_path_reuses_rounded_cached_thumbnail(self):
        painter = self.make_clip_painter()
        thumbnail_root = "/project_assets/thumbs"
        rounded_path = os.path.join(thumbnail_root, "F1", "19.png")

        with ExitStack() as stack:
            stack.enter_context(patch.object(info, "THUMBNAIL_PATH", thumbnail_root))
            # Keep the cache id independent of whichever project an earlier test loaded.
            stack.enter_context(patch.object(self.clip_paint_module, "ThumbnailCacheId", side_effect=str))
            stack.enter_context(
                patch.object(
                    self.clip_paint_module.os.path,
                    "exists",
                    side_effect=lambda path: path == rounded_path,
                )
            )
            path = painter._existing_thumb_path("F1", 20, fps=24.0)

        self.assertEqual(path, rounded_path)

    def test_qwidget_changed_preserves_loaded_thumbnail_pixmaps(self):
        helper = types.SimpleNamespace()
        helper.fps_float = 24.0
        helper.win = types.SimpleNamespace(_trim_refresh_pending=False)
        thumb = self.clip_paint_module.QPixmap(48, 36)
        thumb.fill(QColor("green"))
        helper.clip_painter = self.make_clip_painter()
        helper.clip_painter.thumb_cache[("C1", 1)] = thumb
        helper.transition_painter = types.SimpleNamespace(clear_cache=lambda: None)
        helper.geometry = types.SimpleNamespace(mark_dirty=lambda: None, ensure=lambda: None, track_list=[])
        helper._dragging_panel_keyframes = False
        helper._dragging_keyframe = False
        helper._update_track_panel_properties = lambda: None
        helper._keyframes_dirty = False
        helper._snap_keyframe_seconds = []
        helper._pending_clip_overrides = {}
        helper._pending_transition_overrides = {}
        helper._preserve_overrides_once = False
        helper._preserve_overrides_during_batch = False
        helper._suspend_changed_update = 1
        helper.update = lambda: None

        app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: {"num": 24, "den": 1} if key == "fps" else None))
        with patch.object(self.qwidget_base_module, "get_app", return_value=app):
            self.qwidget_base_module.TimelineWidgetBase.changed(helper, None)

        self.assertIn(("C1", 1), helper.clip_painter.thumb_cache)

    def test_drop_updates_stale_preview_from_final_mouse_position(self):
        order = []
        helper = types.SimpleNamespace(
            _drag_preview_items=[{"position": 0.0}],
            _event_seconds_track=lambda event: (12.5, 3, 0),
            _update_drag_preview_position=lambda seconds, track: order.append((seconds, track)),
            _finalize_drag_preview=lambda: order.append("commit"),
        )
        event = types.SimpleNamespace(accept=MagicMock())
        self.qwidget_base_module.TimelineWidgetBase.dropEvent(helper, event)
        self.assertEqual(order, [(12.5, 3), "commit"])

    def test_drop_without_valid_coordinates_does_not_fall_back_to_time_zero(self):
        mime = types.SimpleNamespace(html=lambda: "clip", text=lambda: '["emoji"]')
        helper = types.SimpleNamespace(
            _drag_preview_items=[], _event_seconds_track=lambda event: None,
            _reset_drag_preview=MagicMock(), addClip=MagicMock(),
        )
        event = types.SimpleNamespace(accept=MagicMock(), ignore=MagicMock(), mimeData=lambda: mime)
        self.qwidget_base_module.TimelineWidgetBase.dropEvent(helper, event)
        helper.addClip.assert_not_called()
        helper._reset_drag_preview.assert_called_once()
        event.ignore.assert_called_once()

    def test_drop_coordinates_refresh_geometry_before_using_scale(self):
        helper = types.SimpleNamespace(
            pixels_per_second=0, ruler_height=20, track_name_width=100,
            track_list=[types.SimpleNamespace(data={"number": 3})],
            rect=lambda: QRectF(0, 0, 800, 300), _viewport_offsets=lambda: (200, 0),
            _track_index_at_viewport_y=lambda *args, **kwargs: 0,
            _nearest_unlocked_track_index=lambda index: index,
        )
        helper.geometry = types.SimpleNamespace(ensure=lambda: setattr(helper, "pixels_per_second", 40))
        event = types.SimpleNamespace(position=lambda: QPointF(500, 100))
        self.assertEqual(self.qwidget_base_module.TimelineWidgetBase._event_seconds_track(helper, event), (15.0, 3, 0))

    def test_reset_drag_preview_invalidates_preview_clip_cache(self):
        invalidated = []

        def invalidate_clip_thumbnails(clip_id):
            invalidated.append(clip_id)

        helper = types.SimpleNamespace(
            clip_painter=types.SimpleNamespace(
                invalidate_clip_thumbnails=invalidate_clip_thumbnails
            ),
            _drag_preview_items=[
                {"type": "clip", "source_id": "F1"},
                {"type": "clip", "model": types.SimpleNamespace(id="preview-clip-F2")},
                {"type": "transition", "source_id": "T1"},
            ],
            _drag_payload={"type": "clip", "ids": ["F1"]},
            item_ids=["preview-1"],
            new_item=True,
            item_type="clip",
            drag_bbox=self.clip_paint_module.QRectF(1.0, 2.0, 3.0, 4.0),
            _set_drag_preview_thumbnail_suspension=lambda enabled: None,
            update=lambda: None,
        )
        helper._invalidate_drag_preview_cache = lambda: self.qwidget_base_module.TimelineWidgetBase._invalidate_drag_preview_cache(helper)

        self.qwidget_base_module.TimelineWidgetBase._reset_drag_preview(helper)

        self.assertEqual(invalidated, ["preview-clip-F1", "preview-clip-F2"])
        self.assertEqual(helper._drag_preview_items, [])
        self.assertEqual(helper._drag_payload, None)
        self.assertEqual(helper.item_ids, [])
        self.assertFalse(helper.new_item)
        self.assertIsNone(helper.item_type)
        self.assertTrue(helper.drag_bbox.isNull())

    def test_thumbnail_updated_invalidates_only_qwidget_clip_cache(self):
        invalidated = []
        thumb_requests = []
        updates = []
        run_js_calls = []

        def invalidate_clip_thumbnails(clip_id):
            invalidated.append(clip_id)

        def run_js(code):
            run_js_calls.append(code)

        clip = types.SimpleNamespace(id="C1", data={"file_id": "F1"})
        helper = types.SimpleNamespace(
            clip_painter=types.SimpleNamespace(
                invalidate_clip_thumbnails=invalidate_clip_thumbnails
            ),
            update=lambda: updates.append(True),
            run_js=run_js,
        )

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module, "ViewClass", self.timeline_module.TimelineWidget))
            stack.enter_context(patch.object(self.timeline_module.Clip, "filter", return_value=[clip]))
            stack.enter_context(
                patch.object(
                    self.timeline_module,
                    "GetThumbPath",
                    side_effect=lambda file_id, frame, clear_cache=False: thumb_requests.append(
                        (file_id, frame, clear_cache)
                    ),
                )
            )
            self.timeline_module.TimelineView.Thumbnail_Updated(helper, "C1", 1)

        self.assertEqual(thumb_requests, [("F1", 1, True)])
        self.assertEqual(invalidated, ["C1"])
        self.assertEqual(updates, [True])
        self.assertEqual(run_js_calls, [])

    def test_compute_clip_resize_timing_left_edge_allows_growth_past_timeline_zero(self):
        helper = self.make_qwidget_clip_helper()
        helper.enable_timing = True
        helper._resize_edge = "left"
        helper._last_event = types.SimpleNamespace(pos=lambda: types.SimpleNamespace(x=lambda: -48.0))
        helper._resize_initial_rect = self.clip_paint_module.QRectF(24.0, 0.0, 72.0, 40.0)
        helper._resize_initial_world_rect = self.clip_paint_module.QRectF(24.0, 0.0, 72.0, 40.0)
        helper._resize_initial = {
            "start": 0.0,
            "end": 3.0,
            "position": 1.0,
            "duration": 3.0,
        }

        rect, start, end, position = helper._compute_clip_resize(types.SimpleNamespace())

        self.assertEqual(position, -2.0)
        self.assertEqual(start, -3.0)
        self.assertEqual(end, 3.0)
        self.assertEqual(rect.x(), -48.0)
        self.assertEqual(rect.width(), 144.0)

    def test_clip_reader_duration_uses_time_curve_domain_when_longer_than_reader(self):
        helper = self.make_qwidget_clip_helper()
        helper.fps_float = 30.0
        clip = types.SimpleNamespace(
            data={
                "start": 2.0,
                "end": 7.0,
                "duration": 5.0,
                "reader": {"fps": {"num": 24, "den": 1}, "duration": 8.0, "video_length": 192},
                "time": {
                    "Points": [
                        {"co": {"X": 61, "Y": 61}},
                        {"co": {"X": 361, "Y": 210}},
                    ]
                },
            }
        )

        self.assertEqual(helper._clip_reader_duration_seconds(clip), 12.0)

    def test_compute_clip_resize_non_timing_right_edge_can_expand_to_time_curve_duration(self):
        helper = self.make_qwidget_clip_helper()
        helper.enable_timing = False
        helper._resize_edge = "right"
        helper._last_event = types.SimpleNamespace(pos=lambda: types.SimpleNamespace(x=lambda: 288.0))
        helper._resize_initial_rect = self.clip_paint_module.QRectF(0.0, 0.0, 120.0, 40.0)
        helper._resize_initial_world_rect = self.clip_paint_module.QRectF(0.0, 0.0, 120.0, 40.0)
        helper._resize_initial = {
            "start": 2.0,
            "end": 7.0,
            "position": 0.0,
            "duration": 5.0,
        }
        helper._resize_clip_max_duration = 12.0

        rect, start, end, position = helper._compute_clip_resize(types.SimpleNamespace())

        self.assertEqual(start, 2.0)
        self.assertEqual(end, 12.0)
        self.assertEqual(position, 0.0)
        self.assertEqual(rect.width(), 240.0)

    def test_qwidget_snap_trim_delta_accepts_explicit_initial_context(self):
        helper = self.make_qwidget_clip_helper()
        snap_calls = []
        helper.snap = types.SimpleNamespace(
            snap_edge=lambda edge_sec, delta: snap_calls.append((edge_sec, delta)) or (delta + 0.25)
        )

        result = self.qwidget_clip_module.ClipInteractionMixin._snap_trim_delta(
            helper,
            1.5,
            edge="right",
            initial={"position": 2.0, "start": 1.0, "end": 4.0},
        )

        self.assertEqual(snap_calls, [(5.0, 1.5)])
        self.assertEqual(result, 1.75)

    def test_thumbnail_worker_cancels_backlog_during_slow_decode(self):
        from threading import Event

        started, release, finished = Event(), Event(), Event()
        decoded = []

        def decode(file_id, frame):
            decoded.append(frame)
            if frame == 100:
                started.set()
                release.wait(3)
            if frame == 900:
                finished.set()
            return f"{file_id}:{frame}"

        with patch.object(self.thumbnails_module, "GetThumbPath", side_effect=decode):
            manager = self.thumbnails_module.TimelineThumbnailManager()
            try:
                for frame in (100, 200, 300):
                    manager.request_thumbnail("C1", "F1", frame, 1)
                self.assertTrue(started.wait(2))
                # Simulate zooming while the old viewport's first decode blocks.
                manager.clear_pending()
                manager.request_thumbnail("C1", "F1", 900, 2)
                release.set()
                self.assertTrue(finished.wait(2))
            finally:
                release.set()
                manager.shutdown()
        self.assertEqual(decoded, [100, 900])

    def test_thumbnail_worker_clear_before_callback_keeps_single_wakeup(self):
        worker = self.thumbnails_module._ThumbnailWorker()
        scheduled = []
        with patch.object(self.thumbnails_module.QTimer, "singleShot",
                          side_effect=lambda _delay, callback: scheduled.append(callback)), \
                patch.object(self.thumbnails_module, "GetThumbPath", return_value="thumb") as decode:
            worker.request_thumbnail("C1", "F1", 100, 1)
            worker.clear_pending()
            worker.clear_pending()
            worker.request_thumbnail("C1", "F1", 900, 3)
            self.assertEqual(len(scheduled), 1)
            scheduled.pop(0)()
            decode.assert_called_once_with("F1", 900)
            self.assertEqual(scheduled, [])

    def test_viewport_thumbnail_reset_is_immediate_and_expires_old_results(self):
        from windows.views.timeline_backend.qwidget.base import TimelineWidgetBase

        painter = self.make_clip_painter()
        widget = painter.w
        manager = MagicMock()
        widget.thumbnail_manager = manager
        widget.clip_painter = painter
        widget._reset_thumbnail_requests = lambda: TimelineWidgetBase._reset_thumbnail_requests(widget)
        painter._thumb_pending[("C1", 100)] = 0
        painter._thumb_regions[("C1", 100)] = QRectF(0, 0, 20, 20)
        TimelineWidgetBase._schedule_viewport_thumbnail_reset(widget)
        manager.clear_pending.assert_called_once_with()
        self.assertEqual(widget.thumbnail_generation, 1)
        self.assertEqual(painter._thumb_pending, {})
        painter.handle_thumbnail_ready("C1", 100, "", 0)
        self.assertNotIn(("C1", 100), painter.thumb_cache)

    def test_thumbnail_paint_cancels_slots_after_clip_moves_or_leaves_view(self):
        from windows.views.timeline_backend.qwidget.base import TimelineWidgetBase

        helper = self.make_clip_painter(pixels_per_second=2400)
        widget = helper.w
        widget.resize(640, 120)
        widget.track_name_width = 100
        widget.ruler_height = 0
        widget.scroll_bar_thickness = 10
        widget._is_track_locked = lambda _layer: False
        widget.clip_painter = helper
        widget.thumbnail_manager = MagicMock()
        widget._reset_thumbnail_requests = lambda: TimelineWidgetBase._reset_thumbnail_requests(widget)
        helper._existing_thumb_path = lambda *_args: None
        helper._draw_waveform = lambda *_args: False
        clip = types.SimpleNamespace(id="C1", data={
            "file_id": "F1", "position": 0, "start": 0,
            "end": 100, "duration": 100,
        })
        full = QRectF(-5000, 10, 240000, 70)
        widget.geometry = types.SimpleNamespace(iter_clips=lambda **kwargs: [(full, clip, False)])
        image = QImage(640, 120, QImage.Format_ARGB32)

        def paint():
            canvas = QPainter(image)
            try:
                helper.paint(canvas)
            finally:
                canvas.end()

        paint()
        self.assertTrue(helper._thumb_pending)
        initial = dict(helper._thumb_pending)
        slot_width = helper._thumbnail_slot_width(clip, 70 - 2 * helper.border_width)
        self.assertLessEqual(len(initial), math.ceil(530 / slot_width) + 1)
        paint()
        widget.thumbnail_manager.clear_pending.assert_not_called()
        self.assertEqual(dict(helper._thumb_pending), initial)

        # Geometry can change independently of the scroll and zoom handlers.
        full.translate(-2400, 0)
        paint()
        widget.thumbnail_manager.clear_pending.assert_called_once_with()
        self.assertTrue(helper._thumb_pending)
        self.assertEqual(set(helper._thumb_pending.values()), {1})
        full.translate(0, 200)
        paint()
        self.assertEqual(widget.thumbnail_manager.clear_pending.call_count, 2)
        self.assertEqual(helper._thumb_pending, {})

    def test_thumbnail_slots_exclude_render_overdraw_at_extreme_zoom(self):
        for pps in (10.0, 2400.0, 100000.0):
            with self.subTest(pixels_per_second=pps):
                painter = self.make_clip_painter(pixels_per_second=pps)
                clip = types.SimpleNamespace(id="C1", data={
                    "file_id": "F1", "start": 0, "end": 1000,
                    "duration": 1000, "position": 0,
                })
                inner = QRectF(1, 1, 1000, 60)
                segment = {
                    "segment_width": 1000, "clip_width": 1000 * pps,
                    "offset_seconds": 50, "duration_seconds": 1000 / pps,
                    "clip_duration": 1000,
                    "includes_start": False, "includes_end": False,
                    "thumbnail_view_left": 250, "thumbnail_view_right": 750,
                }
                slots, _ = painter._build_thumbnail_slots(clip, inner, segment, "entire", segment)
                self.assertTrue(slots)
                for _, rect in slots:
                    self.assertGreater(rect.right() - inner.left(), 250)
                    self.assertLess(rect.left() - inner.left(), 750)
                # Partially visible edge slots must still be filled.
                self.assertLessEqual(slots[0][1].left() - inner.left(), 250)
                self.assertGreaterEqual(slots[-1][1].right() - inner.left(), 750)

    def test_thumbnail_worker_sorts_requests_and_yields_after_each_decode(self):
        worker = self.thumbnails_module._ThumbnailWorker()
        ready = []
        worker.thumbnail_ready.connect(lambda clip_id, frame, path, generation: ready.append((clip_id, frame, path, generation)))
        scheduled = []
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(self.thumbnails_module, "GetThumbPath", side_effect=lambda file_id, frame: f"{file_id}:{frame}")
            )
            stack.enter_context(
                patch.object(self.thumbnails_module.QTimer, "singleShot", side_effect=lambda _delay, callback: scheduled.append(callback))
            )
            worker.request_thumbnail("C1", "F1", 400, 1)
            worker.request_thumbnail("C1", "F1", 100, 1)
            worker.request_thumbnail("C1", "F1", 300, 1)
            self.assertEqual(len(scheduled), 1)
            scheduled.pop(0)()
            self.assertEqual([item[1] for item in ready], [100])
            self.assertEqual(len(scheduled), 1)
            while scheduled:
                scheduled.pop(0)()

        self.assertEqual([item[1] for item in ready], [100, 300, 400])
        self.assertEqual([item[2] for item in ready], ["F1:100", "F1:300", "F1:400"])

    def test_qwidget_drag_enter_prefers_internal_clip_mime_over_urls(self):
        helper = types.SimpleNamespace(
            _drag_payload=None,
            item_type=None,
            new_item=None,
        )
        preimport_calls = []

        def _preimport(urls):
            preimport_calls.append(list(urls))
            return {"type": "clip", "ids": ["wrong"]}

        helper._preimport_os_drop_urls = _preimport

        mime = types.SimpleNamespace(
            html=lambda: "clip",
            text=lambda: '["F1","F2","F3","F4"]',
            hasUrls=lambda: True,
            urls=lambda: ["file:///mock-media/a.mp4", "file:///mock-media/b.mp4"],
        )
        accepted = []
        event = types.SimpleNamespace(
            mimeData=lambda: mime,
            accept=lambda: accepted.append(True),
            ignore=lambda: accepted.append(False),
        )

        self.qwidget_base_module.TimelineWidgetBase.dragEnterEvent(helper, event)

        self.assertEqual(preimport_calls, [])
        self.assertEqual(helper.item_type, "clip")
        self.assertTrue(helper.new_item)
        self.assertEqual(helper._drag_payload, {"type": "clip", "ids": ["F1", "F2", "F3", "F4"]})
        self.assertEqual(accepted, [True])

    def test_qwidget_ensure_drag_payload_prefers_internal_clip_mime_over_urls(self):
        helper = types.SimpleNamespace(
            _drag_payload=None,
            item_type=None,
            new_item=None,
        )
        preimport_calls = []

        def _preimport(urls):
            preimport_calls.append(list(urls))
            return {"type": "clip", "ids": ["wrong"]}

        helper._preimport_os_drop_urls = _preimport

        mime = types.SimpleNamespace(
            html=lambda: "clip",
            text=lambda: '["F1","F2"]',
            hasUrls=lambda: True,
            urls=lambda: ["file:///mock-media/a.mp4"],
        )
        event = types.SimpleNamespace(mimeData=lambda: mime)

        payload = self.qwidget_base_module.TimelineWidgetBase._ensure_drag_payload_from_event(helper, event)

        self.assertEqual(preimport_calls, [])
        self.assertEqual(payload, {"type": "clip", "ids": ["F1", "F2"]})
        self.assertEqual(helper._drag_payload, {"type": "clip", "ids": ["F1", "F2"]})

    def test_qwidget_paste_uses_saved_timeline_context_menu_target(self):
        pasted = []
        helper = types.SimpleNamespace(
            _context_menu_paste_data={"position": 12.5, "track": 4},
            _handle_paste_callback=lambda clip_ids, tran_ids, data: pasted.append(
                (list(clip_ids), list(tran_ids), dict(data))
            ),
            context_menu_cursor_position=None,
        )

        self.timeline_module.TimelineView.Paste_Triggered(helper, "paste", [], [])

        self.assertEqual(pasted, [([], [], {"position": 12.5, "track": 4})])
        self.assertIsNone(helper._context_menu_paste_data)

    def test_paste_rejects_mixed_incomplete_batch_before_any_insertion(self):
        from classes.query import Clip
        valid, invalid = Clip(), Clip()
        valid.id, invalid.id = "valid", "invalid"
        valid.data = {"id": "valid", "position": 0, "start": 0, "end": 5,
                      "layer": 1000000, "reader": {"type": "QtImageReader"}}
        invalid.data = {"id": "invalid", "scale_x": {"Points": []}}
        app = types.SimpleNamespace(clipboard=lambda: types.SimpleNamespace(mimeData=lambda: None),
            updates=types.SimpleNamespace(transaction_id=None), _tr=lambda text: text)
        helper = types.SimpleNamespace(get_uuid=lambda: "paste-test")
        with patch.object(self.timeline_module.ClipboardManager, "from_mime", return_value=[valid, invalid]), \
                patch.object(self.timeline_module, "get_app", return_value=app), \
                patch.object(Clip, "save") as save, \
                patch.object(self.timeline_module.QMessageBox, "warning") as warning:
            self.timeline_module.TimelineView._handle_paste_callback(helper, [], [], {})
            save.assert_not_called()
            warning.assert_called_once()
        self.assertEqual(valid.data["id"], "valid")
        self.assertIsNone(app.updates.transaction_id)

    def test_handle_paste_callback_extends_project_duration_for_inserted_items(self):
        saved = []
        inserted_clip = None

        class FakeClip:
            def __init__(self, clip_id, data):
                self.id = clip_id
                self.type = "copy"
                self.data = data

        def save_inserted_clip():
            inserted_clip.id = "C1-copy"
            inserted_clip.data["id"] = "C1-copy"
            saved.append(copy.deepcopy(inserted_clip.data))

        def clipboard_stub():
            return types.SimpleNamespace(mimeData=object)

        inserted_clip = FakeClip(
            "C1",
            {"id": "C1", "position": 5.0, "layer": 2, "start": 0.0, "end": 4.0, "reader": {"type": "QtImageReader"}},
        )
        inserted_clip.save = save_inserted_clip
        copied_objects = [inserted_clip]
        ensured_layers = []
        app = types.SimpleNamespace(
            clipboard=clipboard_stub,
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(ensure_tracks_for_layers=lambda layers: ensured_layers.extend(layers)),
        )
        helper = types.SimpleNamespace(
            get_uuid=lambda: "tx-paste-1",
            _assign_new_effect_ids=lambda data: self.timeline_module.TimelineView._assign_new_effect_ids(helper, data),
            _extend_timeline_to_fit_items_calls=[],
            _select_inserted_paste_items_calls=[],
        )
        helper._extend_timeline_to_fit_items = lambda: helper._extend_timeline_to_fit_items_calls.append(True)
        helper._select_inserted_paste_items = lambda items: helper._select_inserted_paste_items_calls.append(list(items))

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    self.timeline_module.ClipboardManager,
                    "from_mime",
                    return_value=copied_objects,
                )
            )
            stack.enter_context(patch.object(self.timeline_module, "Clip", FakeClip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            self.timeline_module.TimelineView._handle_paste_callback(
                helper,
                [],
                [],
                {"position": 20.0, "track": 4},
            )

        self.assertEqual(saved, [{"id": "C1-copy", "position": 20.0, "layer": 4, "start": 0.0, "end": 4.0, "reader": {"type": "QtImageReader"}}])
        self.assertEqual(ensured_layers, [4])
        self.assertEqual(helper._extend_timeline_to_fit_items_calls, [True])
        self.assertEqual(helper._select_inserted_paste_items_calls, [[("C1-copy", "clip")]])
        self.assertIsNone(app.updates.transaction_id)

    def test_handle_paste_callback_detaches_text_asset(self):
        saved = []
        inserted_clip = None

        class FakeClip:
            def __init__(self, clip_id, data):
                self.id = clip_id
                self.type = "copy"
                self.data = data

        def save_inserted_clip():
            inserted_clip.id = "C1-copy"
            inserted_clip.data["id"] = "C1-copy"
            saved.append(copy.deepcopy(inserted_clip.data))

        def clipboard_stub():
            return types.SimpleNamespace(mimeData=object)

        inserted_clip = FakeClip(
            "C1",
            {"id": "C1", "position": 5.0, "layer": 2, "start": 0.0, "end": 4.0,
             "file_id": "original-text", "direct_text": {"text": "Copied words"},
             "reader": {"type": "QtTextReader", "text_animation": {"font_size": [12, 24]}},
             "text_font_size": [12, 24], "text_style_overrides": ["font_size"]},
        )
        inserted_clip.save = save_inserted_clip
        copied_objects = [inserted_clip]
        ensured_layers = []
        app = types.SimpleNamespace(
            clipboard=clipboard_stub,
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(ensure_tracks_for_layers=lambda layers: ensured_layers.extend(layers)),
        )
        helper = types.SimpleNamespace(
            get_uuid=lambda: "tx-paste-1",
            _assign_new_effect_ids=lambda data: self.timeline_module.TimelineView._assign_new_effect_ids(helper, data),
            _extend_timeline_to_fit_items_calls=[],
            _select_inserted_paste_items_calls=[],
        )
        helper._extend_timeline_to_fit_items = lambda: helper._extend_timeline_to_fit_items_calls.append(True)
        helper._select_inserted_paste_items = lambda items: helper._select_inserted_paste_items_calls.append(list(items))

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    self.timeline_module.ClipboardManager,
                    "from_mime",
                    return_value=copied_objects,
                )
            )
            stack.enter_context(patch.object(self.timeline_module, "Clip", FakeClip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            new_asset = stack.enter_context(patch.object(
                self.timeline_module, "save_text_asset",
                return_value=types.SimpleNamespace(id="independent-text")))
            self.timeline_module.TimelineView._handle_paste_callback(
                helper,
                [],
                [],
                {"position": 20.0, "track": 4},
            )

        new_asset.assert_called_once_with({"text": "Copied words"})
        self.assertEqual(saved[0]["file_id"], "independent-text")
        self.assertEqual(saved[0]["reader"]["text_animation"], {"font_size": [12, 24]})
        self.assertEqual(saved[0]["text_font_size"], [12, 24])
        self.assertEqual(saved[0]["text_style_overrides"], ["font_size"])
        self.assertEqual(saved[0]["position"], 20.0)
        self.assertEqual(ensured_layers, [4])
        self.assertEqual(helper._extend_timeline_to_fit_items_calls, [True])
        self.assertEqual(helper._select_inserted_paste_items_calls, [[("C1-copy", "clip")]])
        self.assertIsNone(app.updates.transaction_id)

    def test_handle_paste_callback_maps_multitrack_selection_downward(self):
        saved = []

        class FakeClip:
            def __init__(self, clip_id, data):
                self.id = clip_id
                self.type = "copy"
                self.data = data

            def save(self):
                self.id = "%s-copy" % self.data["title"]
                self.data["id"] = self.id
                saved.append(copy.deepcopy(self.data))

        def clipboard_stub():
            return types.SimpleNamespace(mimeData=object)

        copied_objects = [
            FakeClip("top", {"id": "top", "title": "top", "position": 5.0, "layer": 3000000, "start": 0.0, "end": 4.0, "reader": {"type": "QtImageReader"}}),
            FakeClip("mid", {"id": "mid", "title": "mid", "position": 5.0, "layer": 2000000, "start": 0.0, "end": 4.0, "reader": {"type": "QtImageReader"}}),
            FakeClip("bot", {"id": "bot", "title": "bot", "position": 5.0, "layer": 1000000, "start": 0.0, "end": 4.0, "reader": {"type": "QtImageReader"}}),
        ]
        ensured_layers = []
        app = types.SimpleNamespace(
            clipboard=clipboard_stub,
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(
                track_stack_from=lambda layer, count: [1000000, 500000, 250000][:count],
                ensure_tracks_for_layers=lambda layers: ensured_layers.extend(layers),
            ),
        )
        helper = types.SimpleNamespace(
            get_uuid=lambda: "tx-paste-2",
            _assign_new_effect_ids=lambda data: self.timeline_module.TimelineView._assign_new_effect_ids(helper, data),
            _extend_timeline_to_fit_items_calls=[],
            _select_inserted_paste_items_calls=[],
        )
        helper._extend_timeline_to_fit_items = lambda: helper._extend_timeline_to_fit_items_calls.append(True)
        helper._select_inserted_paste_items = lambda items: helper._select_inserted_paste_items_calls.append(list(items))

        with ExitStack() as stack:
            stack.enter_context(patch.object(self.timeline_module.ClipboardManager, "from_mime", return_value=copied_objects))
            stack.enter_context(patch.object(self.timeline_module, "Clip", FakeClip))
            stack.enter_context(patch.object(self.timeline_module, "get_app", return_value=app))
            self.timeline_module.TimelineView._handle_paste_callback(
                helper,
                [],
                [],
                {"position": 20.0, "track": 1000000},
            )

        self.assertEqual([item["layer"] for item in saved], [1000000, 500000, 250000])
        self.assertEqual(ensured_layers, [1000000, 500000, 250000])
        self.assertEqual(helper._extend_timeline_to_fit_items_calls, [True])
        self.assertIsNone(app.updates.transaction_id)

    def test_qwidget_paste_coordinates_uses_viewport_adjusted_tracks(self):
        helper = types.SimpleNamespace(
            _seconds_from_x=lambda x: float(x) / 10.0,
            geometry=types.SimpleNamespace(
                ensure=lambda: None,
                iter_tracks=lambda: iter(
                    [
                        (
                            QRectF(0.0, 0.0, 500.0, 40.0),
                            types.SimpleNamespace(data={"number": 7}),
                            QRectF(),
                        ),
                        (
                            QRectF(0.0, 40.0, 500.0, 40.0),
                            types.SimpleNamespace(data={"number": 6}),
                            QRectF(),
                        ),
                    ]
                ),
                track_rects=[
                    (
                        QRectF(0.0, 120.0, 500.0, 40.0),
                        types.SimpleNamespace(data={"number": 7}),
                        QRectF(),
                    ),
                    (
                        QRectF(0.0, 160.0, 500.0, 40.0),
                        types.SimpleNamespace(data={"number": 6}),
                        QRectF(),
                    ),
                ],
            ),
            window=types.SimpleNamespace(selected_tracks=[]),
        )

        seconds, track_number = self.timeline_module.TimelineView._qwidget_paste_coordinates(
            helper,
            QPointF(150.0, 20.0),
            [],
            [],
        )

        self.assertEqual(seconds, 15.0)
        self.assertEqual(track_number, 7)

    # ---------------------------------------------------------------------------
    # Keyframe context menu helpers (_set_keyframe_interpolation_at_path,
    # _apply_keyframe_interpolation, _apply_keyframe_remove)
    # ---------------------------------------------------------------------------

    def make_keyframe_interp_helper(self):
        """Minimal KeyframeMixin subclass for interpolation/remove tests."""
        qwidget_keyframe_module = self.qwidget_keyframe_module

        class Helper(qwidget_keyframe_module.KeyframeMixin):
            def __init__(self):
                self._pending_clip_overrides = {}
                self._pending_transition_overrides = {}
                self._panel_selected_keyframes = {}
                self._active_keyframe_marker = None
                self._press_keyframe = None
                self._dragging_keyframe = None
                self._dragging_panel_keyframes = None
                self._snap_keyframe_seconds = []
                self._keyframes_dirty = False
                self.update_calls = 0
                self.cleanup_calls = 0
                self.geometry = types.SimpleNamespace(
                    mark_dirty=lambda: None,
                )
                self.win = types.SimpleNamespace(
                    timeline=types.SimpleNamespace(
                        update_clip_data=lambda data, **_kw: self.clip_updates.append(
                            copy.deepcopy(data)
                        ),
                        update_transition_data=lambda data, **_kw: self.transition_updates.append(
                            copy.deepcopy(data)
                        ),
                    )
                )
                self.clip_updates = []
                self.transition_updates = []

            def _clear_panel_selection(self, arg):
                self.cleanup_calls += 1

            def _update_track_panel_properties(self):
                pass

            def update(self):
                self.update_calls += 1

        return Helper()

    def _make_clip_data_with_keyframe(self, frame=25, interpolation=0):
        return {
            "id": "C1",
            "volume": {
                "Points": [
                    {
                        "co": {"X": frame, "Y": 1.0},
                        "interpolation": interpolation,
                        "handle_left": {"X": 0.25, "Y": 0.1},
                        "handle_right": {"X": 0.25, "Y": 1.0},
                    }
                ]
            },
        }

    def test_set_keyframe_interpolation_at_path_bezier_sets_handles(self):
        helper = self.make_keyframe_interp_helper()
        data = self._make_clip_data_with_keyframe(frame=25, interpolation=1)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))
        preset = (0.42, 0.0, 0.58, 1.0, "Ease In/Out")

        result = helper._set_keyframe_interpolation_at_path(data, path, 0, preset)

        self.assertTrue(result)
        pt = data["volume"]["Points"][0]
        self.assertEqual(pt["interpolation"], 0)
        self.assertAlmostEqual(pt["handle_right"]["X"], 0.42)
        self.assertAlmostEqual(pt["handle_right"]["Y"], 0.0)
        self.assertAlmostEqual(pt["handle_left"]["X"], 0.58)
        self.assertAlmostEqual(pt["handle_left"]["Y"], 1.0)

    def test_set_keyframe_interpolation_at_path_linear_removes_handles(self):
        helper = self.make_keyframe_interp_helper()
        data = self._make_clip_data_with_keyframe(frame=25, interpolation=0)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))

        result = helper._set_keyframe_interpolation_at_path(data, path, 1, None)

        self.assertTrue(result)
        pt = data["volume"]["Points"][0]
        self.assertEqual(pt["interpolation"], 1)
        self.assertNotIn("handle_left", pt)
        self.assertNotIn("handle_right", pt)

    def test_set_keyframe_interpolation_at_path_constant_removes_handles(self):
        helper = self.make_keyframe_interp_helper()
        data = self._make_clip_data_with_keyframe(frame=25, interpolation=0)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))

        result = helper._set_keyframe_interpolation_at_path(data, path, 2, None)

        self.assertTrue(result)
        pt = data["volume"]["Points"][0]
        self.assertEqual(pt["interpolation"], 2)
        self.assertNotIn("handle_left", pt)
        self.assertNotIn("handle_right", pt)

    def test_set_keyframe_interpolation_at_path_returns_false_for_invalid_path(self):
        helper = self.make_keyframe_interp_helper()
        data = {"volume": {"Points": []}}
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))

        result = helper._set_keyframe_interpolation_at_path(data, path, 1, None)

        self.assertFalse(result)

    def test_apply_keyframe_interpolation_updates_clip_from_marker(self):
        helper = self.make_keyframe_interp_helper()
        clip_data = self._make_clip_data_with_keyframe(frame=25, interpolation=0)
        clip = types.SimpleNamespace(id="C1", data=clip_data)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))
        marker = {
            "type": "clip",
            "object_type": "clip",
            "object_id": "C1",
            "clip": clip,
            "data_paths": (path,),
        }

        helper._apply_keyframe_interpolation(1, None, marker, [])

        self.assertEqual(len(helper.clip_updates), 1)
        pt = helper.clip_updates[0]["volume"]["Points"][0]
        self.assertEqual(pt["interpolation"], 1)
        self.assertNotIn("handle_left", pt)

    def test_apply_keyframe_interpolation_updates_clip_from_panel_targets(self):
        helper = self.make_keyframe_interp_helper()
        clip_data = self._make_clip_data_with_keyframe(frame=25, interpolation=0)
        clip = types.SimpleNamespace(id="C1", data=clip_data)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))
        panel_targets = [{
            "owner_type": "clip",
            "object_id": "C1",
            "clip": clip,
            "transition": None,
            "paths": {path},
        }]

        helper._apply_keyframe_interpolation(2, None, None, panel_targets)

        self.assertEqual(len(helper.clip_updates), 1)
        pt = helper.clip_updates[0]["volume"]["Points"][0]
        self.assertEqual(pt["interpolation"], 2)

    def test_apply_keyframe_interpolation_updates_transition_from_panel_targets(self):
        helper = self.make_keyframe_interp_helper()
        trans_data = {
            "id": "T1",
            "brightness": {
                "Points": [
                    {
                        "co": {"X": 10, "Y": 0.5},
                        "interpolation": 1,
                    }
                ]
            },
        }
        trans = types.SimpleNamespace(id="T1", data=trans_data)
        path = (("dict", "brightness"), ("dict", "Points"), ("list", 0))
        panel_targets = [{
            "owner_type": "transition",
            "object_id": "T1",
            "clip": None,
            "transition": trans,
            "paths": {path},
        }]
        preset = (0.42, 0.0, 0.58, 1.0, "Ease In/Out")

        helper._apply_keyframe_interpolation(0, preset, None, panel_targets)

        self.assertEqual(len(helper.transition_updates), 1)
        pt = helper.transition_updates[0]["brightness"]["Points"][0]
        self.assertEqual(pt["interpolation"], 0)
        self.assertAlmostEqual(pt["handle_right"]["X"], 0.42)

    def test_apply_keyframe_remove_panel_targets_updates_clip_and_cleans_up(self):
        helper = self.make_keyframe_interp_helper()
        clip_data = self._make_clip_data_with_keyframe(frame=25, interpolation=1)
        clip = types.SimpleNamespace(id="C1", data=clip_data)
        path = (("dict", "volume"), ("dict", "Points"), ("list", 0))
        panel_targets = [{
            "owner_type": "clip",
            "object_id": "C1",
            "clip": clip,
            "transition": None,
            "paths": {path},
        }]

        original = copy.deepcopy(clip.data)
        helper._apply_keyframe_remove(None, panel_targets)
        self.assertEqual(clip.data, original)

        self.assertEqual(len(helper.clip_updates), 1)
        # Removing the last point retains the base value for subsequent animation.
        self.assertEqual(helper.clip_updates[0]["volume"]["Points"],
                         original["volume"]["Points"])
        self.assertIsNone(helper._active_keyframe_marker)
        self.assertEqual(helper.cleanup_calls, 1)
        self.assertTrue(helper._keyframes_dirty)

    def test_keyframe_bezier_presets_returns_28_entries(self):
        helper = self.make_keyframe_interp_helper()
        presets = helper._keyframe_bezier_presets()
        self.assertEqual(len(presets), 28)
        for preset in presets:
            self.assertEqual(len(preset), 5)
            self.assertIsInstance(preset[4], str)

    def test_video_clip_with_audio_can_toggle_waveform(self):
        helper = types.SimpleNamespace()
        clip = types.SimpleNamespace(data={"reader": {"has_video": True, "has_audio": True}})

        self.assertTrue(self.timeline_module.TimelineView._clip_has_audio(helper, clip))

    def test_video_clip_without_audio_cannot_toggle_waveform(self):
        helper = types.SimpleNamespace()
        clip = types.SimpleNamespace(data={"reader": {"has_video": True, "has_audio": False}})

        self.assertFalse(self.timeline_module.TimelineView._clip_has_audio(helper, clip))

    def test_film_grain_trigger_adds_preset_effect(self):
        from functools import partial
        from qt_api import QMenu

        timeline_module = self.timeline_module
        clip = types.SimpleNamespace(id="C1", data={
            "id": "C1",
            "reader": {"has_video": True},
            "effects": [],
        })

        class Helper:
            def __init__(self):
                self.updates = []

            def _clip_has_video(self, candidate):
                return timeline_module.TimelineView._clip_has_video(self, candidate)

            def _clip_has_visual(self, candidate):
                return timeline_module.TimelineView._clip_has_visual(self, candidate)

            def _apply_effect_preset(self, *args):
                return timeline_module.TimelineView._apply_effect_preset(self, *args)

            def _create_effect_json(self, _class_name):
                return {"class_name": "FilmGrain", "id": "FG-1", "seed": 77}

            def update_clip_data(self, clip_data, **kwargs):
                self.updates.append((copy.deepcopy(clip_data), dict(kwargs)))

        history = []
        fake_app = types.SimpleNamespace(
            updates=types.SimpleNamespace(
                apply_last_action_to_history=lambda original: history.append(copy.deepcopy(original))
            )
        )
        helper = Helper()

        # Exercise QAction.triggered(bool), not just a direct Python call.
        menu = QMenu()
        action = menu.addAction("Super 8")
        handler = types.MethodType(timeline_module.TimelineView.Film_Grain_Triggered, helper)
        action.triggered.connect(partial(handler, timeline_module.FILM_GRAIN_PRESET_SUPER_8, ["C1"]))
        with patch.object(timeline_module.Clip, "get", return_value=clip), \
             patch.object(timeline_module, "get_app", return_value=fake_app), \
             patch.object(sys, "excepthook") as errors:
            action.trigger()
        errors.assert_not_called()

        self.assertEqual(len(clip.data["effects"]), 1)
        effect = clip.data["effects"][0]
        self.assertEqual(effect["class_name"], "FilmGrain")
        self.assertEqual(effect["id"], "FG-1")
        self.assertEqual(effect["seed"], 77)
        self.assertEqual(effect["amount"]["Points"][0]["co"]["Y"], 0.62)
        self.assertEqual(effect["size"]["Points"][0]["co"]["Y"], 0.72)
        self.assertEqual(len(helper.updates), 1)
        self.assertEqual(helper.updates[0][1], {"only_basic_props": False, "ignore_reader": True})
        self.assertEqual(len(history), 1)

    def test_film_grain_trigger_replaces_duplicate_existing_effects(self):
        timeline_module = self.timeline_module
        clip = types.SimpleNamespace(id="C1", data={
            "id": "C1",
            "reader": {"has_video": True},
            "effects": [
                {"class_name": "FilmGrain", "id": "KEEP", "order": 3, "seed": 222},
                {"class_name": "FilmGrain", "id": "DROP", "seed": 333},
            ],
        })

        class Helper:
            def __init__(self):
                self.updates = []

            def _clip_has_video(self, candidate):
                return timeline_module.TimelineView._clip_has_video(self, candidate)

            def _clip_has_visual(self, candidate):
                return timeline_module.TimelineView._clip_has_visual(self, candidate)

            def _apply_effect_preset(self, *args):
                return timeline_module.TimelineView._apply_effect_preset(self, *args)

            def update_clip_data(self, clip_data, **kwargs):
                self.updates.append(copy.deepcopy(clip_data))

        fake_app = types.SimpleNamespace(
            updates=types.SimpleNamespace(apply_last_action_to_history=lambda _original: None)
        )
        helper = Helper()

        with patch.object(timeline_module.Clip, "get", return_value=clip), \
             patch.object(timeline_module, "get_app", return_value=fake_app):
            timeline_module.TimelineView.Film_Grain_Triggered(
                helper,
                timeline_module.FILM_GRAIN_PRESET_35MM_FINE,
                ["C1"],
            )

        self.assertEqual(len(clip.data["effects"]), 1)
        effect = clip.data["effects"][0]
        self.assertEqual(effect["id"], "KEEP")
        self.assertEqual(effect["order"], 3)
        self.assertEqual(effect["seed"], 222)
        self.assertEqual(effect["amount"]["Points"][0]["co"]["Y"], 0.14)

    def test_film_grain_trigger_none_removes_existing_effects(self):
        timeline_module = self.timeline_module
        clip = types.SimpleNamespace(id="C1", data={
            "id": "C1",
            "reader": {"has_video": True},
            "effects": [
                {"class_name": "FilmGrain", "id": "FG-1"},
                {"class_name": "Brightness", "id": "B-1"},
                {"class_name": "FilmGrain", "id": "FG-2"},
            ],
        })

        class Helper:
            def __init__(self):
                self.updates = []

            def _clip_has_video(self, candidate):
                return timeline_module.TimelineView._clip_has_video(self, candidate)

            def _clip_has_visual(self, candidate):
                return timeline_module.TimelineView._clip_has_visual(self, candidate)

            def _apply_effect_preset(self, *args):
                return timeline_module.TimelineView._apply_effect_preset(self, *args)

            def update_clip_data(self, clip_data, **kwargs):
                self.updates.append((copy.deepcopy(clip_data), dict(kwargs)))

        history = []
        fake_app = types.SimpleNamespace(
            updates=types.SimpleNamespace(
                apply_last_action_to_history=lambda original: history.append(copy.deepcopy(original))
            )
        )
        helper = Helper()

        with patch.object(timeline_module.Clip, "get", return_value=clip), \
             patch.object(timeline_module, "get_app", return_value=fake_app):
            timeline_module.TimelineView.Film_Grain_Triggered(
                helper,
                timeline_module.FILM_GRAIN_PRESET_NONE,
                ["C1"],
            )

        self.assertEqual(clip.data["effects"], [{"class_name": "Brightness", "id": "B-1"}])
        self.assertEqual(len(helper.updates), 1)
        self.assertEqual(len(history), 1)
