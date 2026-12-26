"""
 @file
 @brief This file contains unit tests for VideoWidget transform and location geometry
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

import json
import os
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import openshot
from qt_api import QApplication, QColor, QImage, QLabel, QPainter, QPoint, QPointF, QPushButton, QRect, QRectF, QSize, QStandardItem, QTransform, Qt, QWidget


PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if PATH not in sys.path:
    sys.path.append(PATH)

from tests.qt_test_app import ensure_app_state, get_or_create_app


class DummySettings:
    def __init__(self):
        self.values = {}

    def get(self, key):
        return self.values.get(key, False)

    def set(self, key, value):
        self.values[key] = value


class DummyApp(QApplication):
    def __init__(self):
        super().__init__([])
        self.settings = DummySettings()


app, _owns_app = get_or_create_app(DummyApp)
ensure_app_state(app, DummySettings, extra_attrs={"window": types.SimpleNamespace()})

from windows.video_widget import VideoWidget
from windows.models.properties_model import ClipStandardItemModel, PropertiesModel
from windows.process_effect import (
    ProcessEffect,
    CUTIE_MODELS_PATH,
    EFFICIENT_SAM_MODELS_PATH,
    compact_model_label,
    load_model_manifest,
    load_yolo_models_manifest,
    object_mask_quality_label,
    yolo_classes_path,
    yolo_download_button_label,
    yolo_model_label,
    yolo_model_path,
)
from classes import http_client
from classes.effect_init import effect_options


def clip_with(scale_mode, gravity=openshot.GRAVITY_CENTER):
    return types.SimpleNamespace(data={"scale": scale_mode, "gravity": gravity})


def props(location_x=0.0, location_y=0.0, scale_x=1.0, scale_y=1.0, margin=0.0):
    return {
        "scale_x": {"value": scale_x},
        "scale_y": {"value": scale_y},
        "rotation": {"value": 0.0},
        "shear_x": {"value": 0.0},
        "shear_y": {"value": 0.0},
        "origin_x": {"value": 0.5},
        "origin_y": {"value": 0.5},
        "location_x": {"value": location_x},
        "location_y": {"value": location_y},
        "margin": {"value": margin},
        "parentObjectId": {"memo": ""},
    }


class FakeSignal:
    def __init__(self):
        self.count = 0

    def emit(self, *args):
        self.count += 1


def mouse_event_at(x, y):
    return types.SimpleNamespace(pos=lambda: QPoint(x, y))


class FakePropertiesParent:
    def __init__(self, model):
        self.model = model

    def currentIndex(self):
        return self.model.index(0, 1)

    def clearSelection(self):
        pass

    def setCurrentIndex(self, index):
        pass


class VideoWidgetTransformTests(unittest.TestCase):
    def setUp(self):
        self.widget = VideoWidget.__new__(VideoWidget)
        self.viewport = QRect(0, 0, 160, 90)

    def test_live_transform_sends_one_point_and_reuses_detached_clip(self):
        from unittest.mock import Mock
        points = [{"co": {"X": n, "Y": 1.0}, "interpolation": openshot.LINEAR}
                  for n in range(1, 5001)]
        clip = types.SimpleNamespace(id="A", key=["clips", {"id": "A"}],
                                     data={"scale_x": {"Points": points}}, save=Mock())
        app = types.SimpleNamespace(updates=types.SimpleNamespace(ignore_history=True, update=Mock()),
                                    window=types.SimpleNamespace(actionAutoKeyframes=None, refreshFrameSignal=Mock()))
        widget = types.SimpleNamespace(mouse_pressed=True, transaction_id="drag")
        with patch("windows.video_widget.get_app", return_value=app), \
             patch("windows.video_widget.Clip.get", return_value=clip) as query:
            for frame in (5001, 5002, 5002):
                VideoWidget.updateClipProperties(widget, "A", frame, {"scale_x": 1.5})
        query.assert_called_once_with(id="A")
        self.assertEqual(len(points), 5002)
        self.assertEqual(points[-1]["co"]["Y"], 1.5)
        self.assertLess(len(json.dumps(app.updates.update.call_args.args)), 150)
        clip.save.assert_not_called()

    def test_live_edit_without_auto_keyframes_preserves_interpolation(self):
        from unittest.mock import Mock
        points = [{"co": {"X": n, "Y": 1.0}, "interpolation": openshot.LINEAR} for n in (1, 50, 100)]
        clip = types.SimpleNamespace(id="A", key=["clips", {"id": "A"}], data={"rotation": {"Points": points}})
        action = Mock()
        action.isChecked.return_value = False
        app = types.SimpleNamespace(updates=types.SimpleNamespace(ignore_history=True, update=Mock()),
            window=types.SimpleNamespace(actionAutoKeyframes=action, refreshFrameSignal=Mock()))
        widget = types.SimpleNamespace(mouse_pressed=True, transaction_id="drag")
        with patch("windows.video_widget.get_app", return_value=app), patch("windows.video_widget.Clip.get", return_value=clip):
            VideoWidget.updateClipProperties(widget, "A", 80, {"rotation": 30})
        self.assertEqual(len(points), 3)
        self.assertEqual(points[1], {"co": {"X": 50, "Y": 30.0}, "interpolation": openshot.LINEAR})
        self.assertNotIn("interpolation", app.updates.update.call_args.args[1]["rotation"]["Point"])

    def test_dense_keyframe_glyphs_are_bounded_without_mutating_markers(self):
        from windows.views.timeline_backend.paint.keyframe import visible_keyframe_markers
        markers = [{"rect": QRectF(n / 10, 10, 10, 10), "owner_id": "A", "type": "clip"}
                   for n in range(10000)]
        selected = dict(markers[20], selected=True)
        markers.append(selected)
        visible = list(visible_keyframe_markers(markers, QRectF(0, 0, 500, 40), 5))
        self.assertLessEqual(len(visible), 102)
        self.assertIn(selected, visible)
        self.assertEqual(len(markers), 10001)
        other = dict(selected, owner_id="B")
        self.assertEqual(len(list(visible_keyframe_markers([selected, other], QRectF(0, 0, 500, 40), 5))), 2)

    def test_point_samples_defer_timeline_and_property_editor_rebuilds(self):
        from unittest.mock import Mock
        from windows.views.timeline_backend.qwidget.base import TimelineWidgetBase
        # Resolve the current class after other tests have reloaded this module.
        from windows.models.properties_model import PropertiesModel  # pylint: disable=reimported
        action = types.SimpleNamespace(type="update", key=["clips", {"id": "A"}],
                                       values={"rotation": {"Point": {"co": {"X": 10, "Y": 30}}}})
        timer = Mock()
        timer.isActive.return_value = False
        timeline = types.SimpleNamespace(_live_transform_timer=timer)
        TimelineWidgetBase.changed(timeline, action)
        timer.start.assert_called_once_with(250)
        timer.isActive.return_value = True
        for _ in range(100):
            TimelineWidgetBase.changed(timeline, action)
        timer.start.assert_called_once_with(250)
        self.assertTrue(timeline._live_transform_pending)
        property_timer = Mock()
        property_timer.isActive.return_value = False
        model = types.SimpleNamespace(_refresh_selected_objects=Mock(), update_model=Mock(),
                                      _live_transform_timer=property_timer)
        PropertiesModel.changed(model, action)
        property_timer.start.assert_called_once_with(0)
        model._refresh_selected_objects.assert_not_called()
        model.update_model.assert_not_called()
        with patch("windows.models.properties_model.get_app", return_value=types.SimpleNamespace(
                window=types.SimpleNamespace(videoPreview=types.SimpleNamespace(mouse_pressed=True)),
                updates=types.SimpleNamespace(last_action=action))):
            # Frame-position notifications must not bypass the drag deferral.
            PropertiesModel.update_model(types.SimpleNamespace(_live_transform_timer=property_timer))
        with patch.object(TimelineWidgetBase, "changed") as changed:
            TimelineWidgetBase.finish_live_transform(timeline)
            TimelineWidgetBase.finish_live_transform(timeline)
        changed.assert_called_once_with(timeline, None)

    def test_live_feedback_refreshes_icons_without_full_timeline_rebuild(self):
        from unittest.mock import Mock
        from windows.views.timeline_backend.qwidget.base import TimelineWidgetBase
        model = Mock()
        timeline = types.SimpleNamespace(_live_transform_pending=True, update=Mock(),
            win=types.SimpleNamespace(propertyTableView=types.SimpleNamespace(clip_properties_model=model),
                                      txtPropertyFilter=types.SimpleNamespace(text=lambda: "scale")))
        sampled = []
        timeline._refresh_keyframe_markers = lambda: sampled.append(timeline._live_transform_drawing)
        TimelineWidgetBase.refresh_live_transform(timeline)
        self.assertEqual(sampled, [True])
        self.assertFalse(timeline._live_transform_drawing)
        self.assertFalse(timeline._live_transform_pending)
        timeline.update.assert_called_once_with()
        model.update_model.assert_not_called()
        TimelineWidgetBase.refresh_live_transform(timeline)
        self.assertEqual(sampled, [True])

    def test_live_marker_sampling_is_visible_only_and_restores_full_editing_data(self):
        from windows.views.timeline_backend.qwidget.keyframe import KeyframeMixin
        class Helper(KeyframeMixin):
            fps_float = 30.0
            pixels_per_second = 10.0
            track_name_width = 100
            keyframe_painter = types.SimpleNamespace(size=10, fill=QColor("blue"))
            geometry = types.SimpleNamespace(_current_view_state=lambda: {"h_offset": 0, "v_offset": 0})
            def width(self):
                return 800
        helper = Helper()
        points = [{"co": {"X": n + 1, "Y": 1.0}, "interpolation": 0} for n in range(10000)]
        data = {"scale_x": {"Points": points}}
        args = dict(clip_rect=QRectF(100, 0, 3400, 50), clip=None, transition=None,
                    clip_start=0, clip_end=340, owner_id="A", object_type="clip", selected=True, color=QColor("blue"))
        helper._live_transform_drawing = True
        sampled = helper._collect_keyframes_from_data(data, **args)
        self.assertLessEqual(len(sampled), 143)
        self.assertGreater(len(sampled), 100)
        self.assertTrue(all(marker["rect"].center().x() <= 810 for marker in sampled))
        helper._live_transform_drawing = False
        restored = helper._collect_keyframes_from_data(data, **args)
        self.assertEqual(len(restored), 10000)
        self.assertEqual(len(points), 10000)
        self.assertTrue(all("data_path" in marker for marker in restored))

    def test_group_release_keeps_final_data_when_first_save_rebinds_selection(self):
        from unittest.mock import Mock
        saved = []
        selected = [types.SimpleNamespace(id=name, save=lambda: saved.append("stale")) for name in ("A", "B")]
        widget = types.SimpleNamespace(mouse_pressed=True, mouse_dragging=True, region_enabled=False,
            transforming_clips=selected, transforming_effect=None, original_effect_data=None,
            original_clip_data_map={"A": {"rotation": 1, "reader": {"path": "source"}},
                                    "B": {"rotation": 2, "reader": {"path": "source"}}}, transaction_id="drag",
            _restore_transform_playback_cache=Mock(), setCursor=Mock())
        def save(key, values):
            saved.append(key[-1]["id"])
            self.assertEqual(values, {"rotation": 3})
            widget._live_transform_clips = {}
        widget._live_transform_clips = {name: types.SimpleNamespace(id=name, key=["clips", {"id": name}],
            data={"rotation": 3, "reader": {"path": "source"}})
                                        for name in ("A", "B")}
        app = types.SimpleNamespace(updates=types.SimpleNamespace(ignore_history=True, transaction_id="drag",
                                    apply_last_action_to_history=Mock(), update=save), window=None)
        with patch("windows.video_widget.get_app", return_value=app):
            VideoWidget.mouseReleaseEvent(widget, types.SimpleNamespace(accept=lambda: None))
        self.assertEqual(saved, ["A", "B"])
        self.assertEqual(app.updates.apply_last_action_to_history.call_count, 2)
        self.assertEqual([call.args[0] for call in app.updates.apply_last_action_to_history.call_args_list],
                         [{"rotation": 1}, {"rotation": 2}])
        self.assertFalse(widget._live_transform_clips)

    def test_unchanged_transform_release_does_not_resend_clip_or_add_history(self):
        from unittest.mock import Mock
        clip = types.SimpleNamespace(id="clip", data={"rotation": 0})
        widget = types.SimpleNamespace(mouse_pressed=True, mouse_dragging=False, region_enabled=False,
            transforming_clips=[clip], transforming_effect=None, original_effect_data=None,
            original_clip_data_map={"clip": {"rotation": 0}}, transaction_id="drag",
            _restore_transform_playback_cache=Mock(), setCursor=Mock())
        app = types.SimpleNamespace(updates=types.SimpleNamespace(ignore_history=True, transaction_id="drag",
            update=Mock(), apply_last_action_to_history=Mock()), window=None)
        with patch("windows.video_widget.get_app", return_value=app):
            VideoWidget.mouseReleaseEvent(widget, types.SimpleNamespace(accept=lambda: None))
        app.updates.update.assert_not_called()
        app.updates.apply_last_action_to_history.assert_not_called()
        self.assertFalse(app.updates.ignore_history)
        self.assertIsNone(app.updates.transaction_id)

    def test_property_lanes_bound_dense_glyphs_and_preserve_selected_points(self):
        from unittest.mock import Mock
        from qt_api import QBrush, QPen
        from windows.views.timeline_backend.paint.keyframepanel import KeyframePanelPainter
        points = [{"seconds": n / 10, "selected": n == 20} for n in range(10000)]
        panel = types.SimpleNamespace(property_brush=QBrush(QColor("blue")), range_pen=QPen(Qt.NoPen),
            curve_pen=QPen(QColor("white")), marker_size=10, _draw_marker=Mock(),
            _seconds_to_x=lambda seconds: seconds,
            w=types.SimpleNamespace(_panel_add_icon_rect=lambda rect: QRectF()))
        image = QImage(500, 30, QImage.Format_ARGB32_Premultiplied)
        painter = QPainter(image)
        try:
            KeyframePanelPainter._paint_property_row(panel, painter, QRectF(), QRectF(0, 0, 500, 30),
                {"points": points}, {}, 0, 0, QRectF(0, 0, 500, 30), draw_labels=False)
        finally:
            painter.end()
        self.assertLessEqual(panel._draw_marker.call_count, 101)
        self.assertTrue(any(call.kwargs["selected"] for call in panel._draw_marker.call_args_list))
        self.assertEqual(len(points), 10000)

    def test_group_preview_reuses_clamped_rects_and_invalidates_on_edits(self):
        from unittest.mock import Mock
        frames = {"A": 1, "B": 1}
        widget = types.SimpleNamespace(
            mouse_pressed=False, pixel_ratio=openshot.Fraction(1, 1),
            _get_clip_frame_number=lambda clip, fps: frames[clip.id],
            _clip_rect=Mock(side_effect=lambda clip, obj, viewport, frame:
                            (QRectF(frame, 0, 10, 10), {})),
            _clip_screen_rect=lambda rect, props: rect)
        pairs = [(types.SimpleNamespace(id=key), object()) for key in frames]
        viewport = QRectF(0, 0, 640, 480)
        updates = types.SimpleNamespace(data_version=1)
        with patch("windows.video_widget.get_app", return_value=types.SimpleNamespace(updates=updates)):
            def bounds():
                return VideoWidget._group_screen_bounds(widget, pairs, viewport, 30)
            self.assertEqual(bounds().width(), 10)
            frames["A"] = 3
            self.assertEqual(bounds().width(), 12)
            frames["A"] = 1
            self.assertEqual(bounds().width(), 10)
            self.assertEqual(widget._clip_rect.call_count, 3)
            viewport.setWidth(800)
            bounds()
            updates.data_version += 1
            bounds()
            self.assertEqual(widget._clip_rect.call_count, 7)
            widget.mouse_pressed = True
            bounds()
            self.assertEqual(widget._clip_rect.call_count, 9)

    def test_group_transform_batches_each_clip_and_refreshes_once(self):
        from unittest.mock import Mock
        secondary = Mock()
        secondary.PropertiesJSON.return_value = json.dumps({
            'scale_x': {'value': 2.0}, 'scale_y': {'value': 0.5}})
        widget = types.SimpleNamespace(
            transforming_clips=[types.SimpleNamespace(id='A'), types.SimpleNamespace(id='B')],
            transforming_clip_objects=[Mock(), secondary], updateClipProperties=Mock())
        refresh = Mock()
        with patch('windows.video_widget.get_app', return_value=types.SimpleNamespace(
                window=types.SimpleNamespace(refreshFrameSignal=refresh))):
            VideoWidget._apply_clip_transform(widget, {'scale_x': 1.25, 'scale_y': 1.5},
                                              {'scale_x': {'value': 1.0}, 'scale_y': {'value': 1.0}}, 9)
        self.assertEqual(widget.updateClipProperties.call_count, 2)
        widget.updateClipProperties.assert_any_call('A', 9, {'scale_x': 1.25, 'scale_y': 1.5}, refresh=False)
        widget.updateClipProperties.assert_any_call('B', 9, {'scale_x': 2.25, 'scale_y': 1.0}, refresh=False)
        secondary.PropertiesJSON.assert_called_once_with(9)
        refresh.emit.assert_called_once_with()

    def test_position_sample_updates_both_axes_once(self):
        from unittest.mock import Mock
        for auto_keyframes in (False, True):
            with self.subTest(auto_keyframes=auto_keyframes):
                clip = types.SimpleNamespace(data={
                    'location_x': {'Points': [{'co': {'X': 1, 'Y': 0.0}, 'interpolation': openshot.LINEAR}]},
                    'location_y': {'Points': [{'co': {'X': 5, 'Y': 0.0}, 'interpolation': openshot.LINEAR}]},
                    'unrelated': 'preserved in project'}, save=Mock())
                refresh = Mock()
                fake_app = types.SimpleNamespace(window=types.SimpleNamespace(refreshFrameSignal=refresh))
                widget = types.SimpleNamespace(transaction_id=None)
                with patch('windows.video_widget.Clip.get', return_value=clip), \
                     patch('windows.video_widget.get_app', return_value=fake_app), \
                     patch('windows.video_widget.auto_keyframes_enabled', return_value=auto_keyframes):
                    VideoWidget.updateClipProperties(widget, 'TEXT', 12,
                                                     {'location_x': 0.25, 'location_y': -0.5})
                clip.save.assert_called_once_with()
                refresh.emit.assert_called_once_with()
                self.assertEqual(set(clip.data), {'location_x', 'location_y'})
                for key, value, original_frame in (('location_x', 0.25, 1), ('location_y', -0.5, 5)):
                    target = 12 if auto_keyframes else original_frame
                    point = next(p for p in clip.data[key]['Points'] if p['co']['X'] == target)
                    self.assertEqual(point['co']['Y'], value)
                    self.assertEqual(point['interpolation'], openshot.BEZIER if auto_keyframes else openshot.LINEAR)

    def test_outline_stays_visible_at_widget_edges_at_fractional_scales(self):
        for ratio in (1.0, 1.25, 1.5, 1.75, 2.0):
            for width, height in ((160, 90), (161, 91), (203, 115)):
                with self.subTest(ratio=ratio, size=(width, height)):
                    image = QImage(round(width * ratio), round(height * ratio),
                                   QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(ratio)
                    image.fill(Qt.black)
                    painter = QPainter(image)
                    painter.setRenderHint(QPainter.Antialiasing)
                    handler = types.SimpleNamespace(cs=14, handle_opacity=1.0)
                    VideoWidget.drawTransformHandler(
                        handler, painter, 1, 1, width, height, .5, .5,
                        skip_origin=True)
                    painter.end()
                    # Sample away from handles: the full stroke must remain
                    # visible inside the top and left edges, at every DPR.
                    self.assertGreater(image.pixelColor(image.width() // 4, 0).blue(), 200)
                    self.assertGreater(image.pixelColor(0, image.height() // 4).blue(), 200)
                    self.assertEqual(handler.clipBounds, QRectF(0, 0, width, height))

    def test_offscreen_outline_does_not_create_a_false_viewport_edge(self):
        image = QImage(160, 90, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.black)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(-20, -20)
        handler = types.SimpleNamespace(cs=14, handle_opacity=1.0)
        VideoWidget.drawTransformHandler(
            handler, painter, 1, 1, 200, 130, .5, .5, skip_origin=True)
        painter.end()
        self.assertEqual(image.pixelColor(40, 0), QColor(Qt.black))
        self.assertEqual(image.pixelColor(0, 30), QColor(Qt.black))
        self.assertEqual(handler.clipBounds, QRectF(0, 0, 200, 130))

    def test_pan_drag_does_not_enter_clip_transform_at_any_zoom(self):
        from windows.video_widget import VideoWidget
        for zoom in (0.5, 1.0, 2.0):
            for button, preview in ((Qt.MiddleButton, False), (Qt.LeftButton, True)):
                widget = types.SimpleNamespace(
                    zoom=zoom, preview_pan_enabled=preview,
                    setCursor=lambda cursor: None, _is_playing=lambda: True)
                event = types.SimpleNamespace(
                    accept=lambda: None, button=lambda: button, pos=lambda: QPoint(20, 20))
                VideoWidget.mousePressEvent(widget, event)
                self.assertTrue(widget.middle_pan_active)
                self.assertFalse(hasattr(widget, 'transform_mode'))
                VideoWidget.mouseReleaseEvent(widget, event)
                self.assertFalse(widget.middle_pan_active)
                self.assertFalse(widget.mouse_pressed)

    def test_source_detail_refines_once_for_the_group_after_drag(self):
        from unittest.mock import Mock
        native = types.SimpleNamespace(BeginClipTransform=Mock(), EndClipTransform=Mock(side_effect=[True, False]))
        window = types.SimpleNamespace(timeline_sync=types.SimpleNamespace(timeline=native), refreshFrameSignal=Mock())
        widget = types.SimpleNamespace(transforming_clips=[types.SimpleNamespace(id=name) for name in ("A", "B")])
        with patch("windows.video_widget.get_app", return_value=types.SimpleNamespace(window=window)):
            VideoWidget._begin_source_transform(widget)
            self.assertEqual([call.args[0] for call in native.BeginClipTransform.call_args_list], ["A", "B"])
            native.EndClipTransform.assert_not_called()
            VideoWidget._finish_source_transform(widget)
            VideoWidget._finish_source_transform(widget)
        self.assertEqual([call.args[0] for call in native.EndClipTransform.call_args_list], ["A", "B"])
        window.refreshFrameSignal.emit.assert_called_once_with()
        self.assertEqual(widget._source_transform_ids, [])

    def test_unchanged_source_detail_does_not_request_an_extra_frame(self):
        from unittest.mock import Mock
        native = types.SimpleNamespace(EndClipTransform=Mock(return_value=False))
        window = types.SimpleNamespace(refreshFrameSignal=Mock())
        widget = types.SimpleNamespace(_source_transform_timeline=native, _source_transform_ids=["A"])
        with patch("windows.video_widget.get_app", return_value=types.SimpleNamespace(window=window)):
            VideoWidget._finish_source_transform(widget)
        native.EndClipTransform.assert_called_once_with("A")
        window.refreshFrameSignal.emit.assert_not_called()

    def test_live_transform_suspends_cache_until_commit_or_clear(self):
        for initially_enabled in (True, False):
            for finish, effect_type in (
                    (finish, effect_type)
                    for finish in ("release", "clear", "pause_then_release")
                    for effect_type in (None, "Crop", "Mask")):
                with self.subTest(initially_enabled=initially_enabled, finish=finish,
                                  effect_type=effect_type):
                    settings = types.SimpleNamespace(ENABLE_PLAYBACK_CACHING=initially_enabled)
                    playing = [True]
                    cache_during_save = []
                    clip = types.SimpleNamespace(
                        id="clip", key=["clips", {"id": "clip"}], data={"id": "clip", "rotation": 0},
                        save=lambda: cache_during_save.append(settings.ENABLE_PLAYBACK_CACHING))
                    history = []
                    updates = types.SimpleNamespace(
                        ignore_history=False, transaction_id=None,
                        update=lambda key, values: cache_during_save.append(settings.ENABLE_PLAYBACK_CACHING),
                        apply_last_action_to_history=lambda original: history.append(
                            (original, settings.ENABLE_PLAYBACK_CACHING)))
                    fake_app = types.SimpleNamespace(updates=updates)
                    widget = types.SimpleNamespace(
                        zoom=1.0, region_enabled=False, hover_transform_mode="location",
                        hover_cursor=Qt.ArrowCursor,
                        transforming_clips=[] if effect_type else [clip],
                        transforming_clip_objects=[],
                        transforming_effect=(types.SimpleNamespace(data={"class_name": effect_type})
                                             if effect_type else None),
                        setCursor=lambda cursor: None, update=lambda: None,
                        _is_playing=lambda: playing[0])
                    widget._restore_transform_playback_cache = types.MethodType(
                        VideoWidget._restore_transform_playback_cache, widget)
                    event = types.SimpleNamespace(
                        accept=lambda: None, button=lambda: Qt.LeftButton,
                        pos=lambda: QPoint(10, 10))
                    with patch("windows.video_widget.get_app", return_value=fake_app), \
                         patch("windows.video_widget.openshot.Settings",
                               types.SimpleNamespace(Instance=lambda: settings)):
                        VideoWidget.mousePressEvent(widget, event)
                        self.assertFalse(settings.ENABLE_PLAYBACK_CACHING)
                        if finish == "clear":
                            VideoWidget.clearTransformState(widget)
                        else:
                            if not effect_type:
                                clip.data["rotation"] = 1
                            if finish == "pause_then_release":
                                playing[0] = False
                            VideoWidget.mouseReleaseEvent(widget, event)
                            self.assertEqual(cache_during_save, [] if effect_type else [False])
                            self.assertEqual(len(history), 1)
                            self.assertFalse(history[0][1])
                            self.assertFalse(updates.ignore_history)
                            self.assertIsNone(updates.transaction_id)
                        expected = initially_enabled if playing[0] else False
                        self.assertEqual(settings.ENABLE_PLAYBACK_CACHING, expected)
                        self.assertIsNone(widget._transform_playback_cache_state)

    def rect_for(self, scale_mode, location_x=0.0, location_y=0.0, scale_x=1.0, scale_y=1.0):
        return VideoWidget._clip_display_rect(
            self.widget,
            40,
            40,
            clip_with(scale_mode),
            props(location_x, location_y, scale_x, scale_y),
            self.viewport,
        )

    def test_square_clip_location_y_endpoints_are_offscreen_for_fit_and_crop(self):
        for scale_mode in (openshot.SCALE_FIT, openshot.SCALE_CROP):
            with self.subTest(scale_mode=scale_mode):
                top = self.rect_for(scale_mode, location_y=-1.0)
                bottom = self.rect_for(scale_mode, location_y=1.0)

                self.assertLessEqual(top.y() + top.height(), 0.0)
                self.assertGreaterEqual(bottom.y(), self.viewport.height())

    def test_square_clip_location_x_endpoints_are_offscreen_for_fit_and_crop(self):
        for scale_mode in (openshot.SCALE_FIT, openshot.SCALE_CROP):
            with self.subTest(scale_mode=scale_mode):
                left = self.rect_for(scale_mode, location_x=-1.0)
                right = self.rect_for(scale_mode, location_x=1.0)

                self.assertLessEqual(left.x() + left.width(), 0.0)
                self.assertGreaterEqual(right.x(), self.viewport.width())

    def test_non_crop_locations_remain_canvas_relative(self):
        for scale_mode in (
            openshot.SCALE_FIT,
            openshot.SCALE_STRETCH,
            openshot.SCALE_NONE,
        ):
            with self.subTest(scale_mode=scale_mode):
                anchored = self.rect_for(scale_mode)
                moved = self.rect_for(
                    scale_mode, location_x=-0.25, location_y=0.25)

                self.assertAlmostEqual(moved.x() - anchored.x(), -40.0)
                self.assertAlmostEqual(moved.y() - anchored.y(), 22.5)

    def test_imported_location_convention_controls_transform_handles(self):
        for mode in (openshot.SCALE_FIT, openshot.SCALE_STRETCH,
                     openshot.SCALE_NONE, openshot.SCALE_CROP):
            for coordinates in ("canvas", "geometry"):
                for gravity in (openshot.GRAVITY_TOP_LEFT, openshot.GRAVITY_CENTER,
                                openshot.GRAVITY_BOTTOM_RIGHT):
                    for value in (-0.25, 0.25):
                        with self.subTest(mode=mode, coordinates=coordinates,
                                          gravity=gravity, value=value):
                            clip = clip_with(mode, gravity)
                            clip.data["location_coordinate_system"] = coordinates
                            raw = props(value, value, 0.5, 0.75, 0.1)
                            geometry = self.widget._clip_location_geometry(
                                40, 40, clip, raw, self.viewport)
                            (_, _, width, height, x, y, left, top, cw, ch) = geometry
                            rect = self.widget._clip_display_rect(
                                40, 40, clip, raw, self.viewport)
                            if coordinates == "canvas":
                                self.assertAlmostEqual(rect.x(), x + value * 160)
                                self.assertAlmostEqual(rect.y(), y + value * 90)
                            else:
                                dx = value * (x - left + width if value < 0 else cw - x + left)
                                dy = value * (y - top + height if value < 0 else ch - y + top)
                                self.assertAlmostEqual(rect.x(), x + dx)
                                self.assertAlmostEqual(rect.y(), y + dy)
                                # Dragging the handle back to this offset must
                                # recover the saved location, regardless of mode.
                                self.assertAlmostEqual(self.widget._location_value_from_offset(
                                    dx, x - left, cw, width), value)
                                self.assertAlmostEqual(self.widget._location_value_from_offset(
                                    dy, y - top, ch, height), value)

    def test_imported_crop_handles_match_native_render(self):
        # Exercise the real renderer as well as the overlay. A stale installed
        # engine can ignore the compatibility marker while the overlay uses it.
        # The square source and small Crop scale reproduce the reported case.
        from classes.project_data import ProjectDataStore
        cache = openshot.CacheMemory()
        source = openshot.Frame(1, 72, 72, "#FF0000", 0, 2)
        source.AddColor(72, 72, "#FF0000")
        cache.Add(source)
        reader = openshot.DummyReader(openshot.Fraction(30, 1), 72, 72, 44100, 2, 10, cache)
        reader.Open()
        native = openshot.Clip(reader)
        native.End(10)
        native.scale = openshot.SCALE_CROP
        native.scale_x = openshot.Keyframe(0.2293497771024704)
        native.scale_y = openshot.Keyframe(0.2293497771024704)
        native.location_x = openshot.Keyframe(-0.42799835887847265)
        native.location_x.AddPoint(299, 0.4357430338859558, openshot.BEZIER)
        native.location_y = openshot.Keyframe(-0.3501702845096588)
        native.location_y.AddPoint(299, 0.3547476530075073, openshot.BEZIER)
        store = ProjectDataStore.__new__(ProjectDataStore)
        store._data = {
            "id": "P1", "version": {"openshot-qt": "3.5.1", "libopenshot": "0.7.0"},
            "clips": [json.loads(native.Json())],
        }
        store.upgrade_project_data_structures()
        clip = types.SimpleNamespace(data=store._data["clips"][0])
        native.SetJson(json.dumps({k: v for k, v in clip.data.items() if k != "reader"}))
        self.assertEqual(json.loads(native.Json()).get("location_coordinate_system"), "canvas")
        timeline = openshot.Timeline(1280, 720, openshot.Fraction(30, 1), 44100, 2, openshot.LAYOUT_STEREO)
        timeline.AddClip(native)
        timeline.SetMaxSize(552, 312)
        timeline.Open()
        try:
            with tempfile.TemporaryDirectory() as directory:
                for frame in (1, 150, 299):
                    with self.subTest(frame=frame):
                        rendered = timeline.GetFrame(frame)
                        viewport = QRectF(0, 0, rendered.GetWidth(), rendered.GetHeight())
                        raw = json.loads(native.PropertiesJSON(frame))
                        rect = self.widget._clip_display_rect(72, 72, clip, raw, viewport)
                        transform, _, _ = self.widget._build_clip_transform(
                            rect.x(), rect.y(), rect.width(), rect.height(), raw)
                        box = transform.mapRect(QRectF(0, 0, rect.width(), rect.height()))
                        path = os.path.join(directory, "render.png")
                        rendered.Save(path, 1.0)
                        image = QImage(path)
                        points = [(x, y) for y in range(image.height()) for x in range(image.width())
                                  if image.pixelColor(x, y).red() > 200]
                        self.assertTrue(points)
                        expected = box.intersected(viewport)
                        self.assertAlmostEqual(min(x for x, y in points), expected.left(), delta=1)
                        self.assertAlmostEqual(min(y for x, y in points), expected.top(), delta=1)
                        self.assertAlmostEqual(max(x for x, y in points) + 1, expected.right(), delta=1)
                        self.assertAlmostEqual(max(y for x, y in points) + 1, expected.bottom(), delta=1)
        finally:
            timeline.Close()

    def test_fit_handles_match_reported_legacy_project_position(self):
        viewport = QRect(0, 0, 720, 720)
        rect = VideoWidget._clip_display_rect(
            self.widget,
            266,
            178,
            clip_with(openshot.SCALE_FIT),
            props(
                location_x=-5.0 / 12.0,
                location_y=-31.0 / 72.0,
                scale_x=1.0 / 9.0,
                scale_y=1.0 / 9.0,
            ),
            viewport,
        )

        self.assertAlmostEqual(rect.x(), 20.0, places=5)
        self.assertAlmostEqual(rect.y(), 23.233083, places=5)
        self.assertAlmostEqual(rect.width(), 720.0)
        self.assertAlmostEqual(rect.height(), 481.804511, places=5)

    def test_clip_margin_offsets_edge_gravity_handle_rect(self):
        project_values = {"width": 160, "height": 90}
        app = types.SimpleNamespace(project=types.SimpleNamespace(
            get=project_values.get))
        with patch("windows.video_widget.get_app", return_value=app):
            rect = VideoWidget._clip_display_rect(
                self.widget,
                40,
                30,
                clip_with(openshot.SCALE_NONE, openshot.GRAVITY_BOTTOM_RIGHT),
                props(scale_x=1.0, scale_y=1.0, margin=0.1),
                self.viewport,
            )

        self.assertAlmostEqual(rect.x(), 111.0)
        self.assertAlmostEqual(rect.y(), 51.0)
        self.assertAlmostEqual(rect.width(), 40.0)
        self.assertAlmostEqual(rect.height(), 30.0)

    def test_clip_margin_reduces_fit_layout_handle_rect(self):
        rect = VideoWidget._clip_display_rect(
            self.widget,
            160,
            90,
            clip_with(openshot.SCALE_FIT, openshot.GRAVITY_CENTER),
            props(margin=0.1),
            self.viewport,
        )

        self.assertAlmostEqual(rect.x(), 16.0)
        self.assertAlmostEqual(rect.y(), 9.0)
        self.assertAlmostEqual(rect.width(), 128.0)
        self.assertAlmostEqual(rect.height(), 72.0)

    def test_clip_screen_rect_applies_clip_scale_before_group_union(self):
        first = VideoWidget._clip_screen_rect(
            self.widget,
            QRectF(0.0, 0.0, 160.0, 90.0),
            props(scale_x=0.5, scale_y=0.5),
        )
        second = VideoWidget._clip_screen_rect(
            self.widget,
            QRectF(80.0, 0.0, 160.0, 90.0),
            props(scale_x=0.5, scale_y=0.5),
        )
        union = first.united(second)

        self.assertAlmostEqual(first.width(), 80.0)
        self.assertAlmostEqual(second.x(), 80.0)
        self.assertAlmostEqual(union.width(), 160.0)

    def test_yolo5_file_sha256(self):
        with tempfile.NamedTemporaryFile(delete=False) as test_file:
            test_file.write(b"openshot-yolov5")
            test_path = test_file.name
        try:
            self.assertEqual(
                ProcessEffect.file_sha256(None, test_path),
                "c54dd3b21ba1b2283d358605d1c7740ce50adc337b4682f5d96c954db4390337",
            )
        finally:
            os.remove(test_path)

    def test_yolo_manifest_has_packaged_recommended_default(self):
        manifest = load_yolo_models_manifest()
        recommended = [model for model in manifest["models"] if model.get("recommended")]

        self.assertEqual(len(recommended), 1)
        self.assertEqual(recommended[0]["id"], "yolo26n-seg")
        self.assertEqual(yolo_model_label(recommended[0]), "YOLO26: Nano (recommended, fast)")
        self.assertEqual(yolo_download_button_label(recommended[0]), "Download (10 MB)")
        self.assertTrue(yolo_model_path(recommended[0]).endswith("yolo26n-seg/model.onnx"))
        self.assertTrue(yolo_classes_path(recommended[0]).endswith("yolo26n-seg/classes.names"))

    def test_ai_model_manifests_use_shared_catalog_shape(self):
        for manifest in (
            load_yolo_models_manifest(),
            load_model_manifest(EFFICIENT_SAM_MODELS_PATH),
            load_model_manifest(CUTIE_MODELS_PATH),
        ):
            self.assertEqual(set(manifest.keys()), {"version", "release", "base_url", "models"})
            self.assertEqual(manifest["release"], "v0.2.0")
            for model in manifest["models"]:
                self.assertLessEqual(
                    set(model.keys()),
                    {"id", "name", "description", "asset", "sha256", "bytes", "recommended"},
                )

    def test_ai_model_manifests_use_ui_copy(self):
        yolo_models = load_yolo_models_manifest()["models"]
        cutie_models = load_model_manifest(CUTIE_MODELS_PATH)["models"]
        efficient_sam_models = load_model_manifest(EFFICIENT_SAM_MODELS_PATH)["models"]

        self.assertNotIn("yolov8n-seg", {model["id"] for model in yolo_models})
        self.assertEqual(yolo_models[0]["description"], "recommended, fast")
        self.assertEqual(yolo_models[1]["description"], "balanced")
        self.assertEqual(yolo_models[2]["description"], "quality")
        self.assertNotIn("cutie-very-high", {model["id"] for model in cutie_models})
        self.assertEqual(
            [(model["name"], model["description"]) for model in cutie_models],
            [
                ("Small", "fast"),
                ("Medium", "recommended, balanced"),
                ("Large", "quality"),
            ],
        )
        self.assertEqual(efficient_sam_models[0]["description"], "recommended, fast")

    def test_yolo5_validation_uses_libopenshot(self):
        process = ProcessEffect.__new__(ProcessEffect)
        process.onnx_validation_cache = {}

        with tempfile.NamedTemporaryFile(suffix=".onnx") as test_model, \
                patch("windows.process_effect.get_app") as get_app, \
                patch.object(openshot, "ClipProcessingJobs", create=True) as jobs:
            # The processing API is optional in libopenshot builds (e.g. Bionic).
            validate = jobs.ValidateONNXModel
            validate.return_value = ""
            get_app.return_value = types.SimpleNamespace(_tr=lambda text: text)

            valid, message = ProcessEffect.validate_onnx_model_load(process, test_model.name)

        self.assertTrue(valid)
        self.assertEqual(message, "Ready")
        validate.assert_called_once_with(test_model.name)

    def test_yolo5_validation_reports_libopenshot_error(self):
        process = ProcessEffect.__new__(ProcessEffect)
        process.onnx_validation_cache = {}

        with tempfile.NamedTemporaryFile(suffix=".onnx") as test_model, \
                patch("windows.process_effect.get_app") as get_app, \
                patch.object(openshot, "ClipProcessingJobs", create=True) as jobs:
            jobs.ValidateONNXModel.return_value = "Failed to load ONNX model: bad graph"
            get_app.return_value = types.SimpleNamespace(_tr=lambda text: text)

            valid, message = ProcessEffect.validate_onnx_model_load(process, test_model.name)

        self.assertFalse(valid)
        self.assertEqual(message, "Failed to load ONNX model: bad graph")

    def test_object_detection_generate_masks_option_is_not_shown(self):
        generate_masks = [
            option for option in effect_options["ObjectDetection"]
            if option.get("setting") == "generate_masks"
        ]

        self.assertEqual(generate_masks, [])

    def test_object_detection_model_paths_are_advanced(self):
        object_detection_options = effect_options["ObjectDetection"]
        download = next(option for option in object_detection_options if option.get("setting") == "download-yolo")
        model = next(option for option in object_detection_options if option.get("setting") == "model")
        classes = next(option for option in object_detection_options if option.get("setting") == "classes_file")
        device = next(option for option in object_detection_options if option.get("setting") == "processing-device")

        self.assertEqual(download["title"], "Version")
        self.assertEqual(download["file-settings"], ["model", "classes_file"])
        self.assertTrue(model["advanced"])
        self.assertTrue(classes["advanced"])
        self.assertTrue(device["advanced"])
        self.assertEqual(device["value"], "CPU")

    def test_object_mask_initializer_defaults_to_efficientsam_downloads(self):
        object_mask_options = effect_options["ObjectMask"]
        download = next(option for option in object_mask_options if option.get("setting") == "download-object-mask")
        efficient_sam = next(option for option in object_mask_options if option.get("setting") == "efficient_sam_model")
        cutie_key = next(option for option in object_mask_options if option.get("setting") == "cutie_encode_key_model")
        cutie_value = next(option for option in object_mask_options if option.get("setting") == "cutie_encode_value_model")
        cutie_readout = next(option for option in object_mask_options if option.get("setting") == "cutie_memory_readout_model")
        cutie_decode = next(option for option in object_mask_options if option.get("setting") == "cutie_decode_model")
        selector = next(option for option in object_mask_options if option.get("setting") == "object_mask_selection")
        device = next(option for option in object_mask_options if option.get("setting") == "processing-device")
        selector_index = object_mask_options.index(selector)
        device_index = object_mask_options.index(device)

        self.assertEqual(download["type"], "download-object-mask")
        self.assertEqual(download["title"], "Quality")
        self.assertEqual(download["file-settings"], [
            "efficient_sam_model",
            "cutie_encode_key_model",
            "cutie_encode_value_model",
            "cutie_memory_readout_model",
            "cutie_decode_model",
        ])
        self.assertEqual(efficient_sam["type"], "file")
        self.assertEqual(cutie_key["type"], "file")
        self.assertEqual(cutie_value["type"], "file")
        self.assertEqual(cutie_readout["type"], "file")
        self.assertEqual(cutie_decode["type"], "file")
        self.assertTrue(efficient_sam["advanced"])
        self.assertTrue(cutie_key["advanced"])
        self.assertTrue(cutie_value["advanced"])
        self.assertTrue(cutie_readout["advanced"])
        self.assertTrue(cutie_decode["advanced"])
        self.assertTrue(device["advanced"])
        self.assertEqual(device["value"], "CPU")
        self.assertLess(device_index, selector_index)
        self.assertTrue(efficient_sam["value"].endswith(
            ".openshot_qt/yolo/efficient-sam-tiny-1024/image_segmentation_efficientsam_ti_2025april.onnx"))
        self.assertTrue(cutie_key["value"].endswith(".openshot_qt/yolo/cutie-medium/cutie-encode-key-640x368.onnx"))
        self.assertTrue(cutie_value["value"].endswith(".openshot_qt/yolo/cutie-medium/cutie-encode-value-640x368.onnx"))
        self.assertTrue(cutie_readout["value"].endswith(
            ".openshot_qt/yolo/cutie-medium/cutie-memory-readout-floatmask-valid-640x368-m6-topk30-opencv.onnx"))
        self.assertTrue(cutie_decode["value"].endswith(".openshot_qt/yolo/cutie-medium/cutie-decode-640x368.onnx"))
        self.assertEqual(selector["type"], "object-mask-selection")
        self.assertEqual(selector["title"], "Select Points")

    def test_cutie_quality_dropdown_uses_compact_label(self):
        manifest = load_model_manifest(CUTIE_MODELS_PATH)
        recommended = next(model for model in manifest["models"] if model.get("recommended"))

        self.assertEqual(compact_model_label(recommended), "Medium")
        self.assertEqual(object_mask_quality_label(recommended), "Medium (recommended, balanced)")

    def test_object_mask_selector_is_disabled_until_models_are_ready(self):
        process = ProcessEffect.__new__(ProcessEffect)
        process.download_groups = [{"type": "download-object-mask", "ready": False}]
        button = QPushButton()
        status = QLabel()
        process.selection_fields = {
            "object_mask_selection": {
                "button": button,
                "status": status,
                "valid": False,
            }
        }

        with patch("windows.process_effect.get_app") as get_app:
            get_app.return_value = types.SimpleNamespace(_tr=lambda text: text)
            valid = ProcessEffect.update_selection_validation(process)

        self.assertFalse(valid)
        self.assertFalse(button.isEnabled())
        self.assertEqual(status.toolTip(), "Object Mask model files are not ready.")

    def test_object_mask_partial_archive_blocks_ready_status(self):
        process = ProcessEffect.__new__(ProcessEffect)
        status = QLabel()
        process.download_groups = [{
            "type": "download-object-mask",
            "file-settings": ["efficient_sam_model", "cutie_encode_key_model"],
            "status": status,
        }]
        process.selected_download_group_model = lambda group: {"id": "cutie-medium"}
        process.efficient_sam_model_by_id = lambda: {"id": "efficient-sam-tiny-1024"}
        file_results = {
            "efficient_sam_model": {
                "valid": True,
                "message": "Valid model file",
                "path": "/tmp/image_segmentation_efficientsam_ti_2025april.onnx",
            },
            "cutie_encode_key_model": {
                "valid": True,
                "message": "Valid model file",
                "path": "/tmp/cutie-encode-key-640x368.onnx",
            },
        }

        with tempfile.TemporaryDirectory() as sam_dir, tempfile.TemporaryDirectory() as cutie_dir:
            open(os.path.join(cutie_dir, "cutie-medium.zip"), "wb").close()
            with patch("windows.process_effect.get_app") as get_app, \
                    patch("windows.process_effect.model_install_dir") as install_dir:
                get_app.return_value = types.SimpleNamespace(_tr=lambda text: text)
                install_dir.side_effect = (
                    lambda model: sam_dir
                    if str(model.get("id", "")).startswith("efficient-sam")
                    else cutie_dir
                )
                ProcessEffect.update_download_group_statuses(process, file_results)

        self.assertFalse(process.download_groups[0]["ready"])
        self.assertEqual(status.text(), "Not Downloaded")
        self.assertIn("incomplete", status.toolTip())

    def test_object_mask_payload_converts_to_preprocess_context(self):
        payload = {
            "seed_frame": 1,
            "frames": {
                "1": {
                    "positive_points": [{"x": 375.0, "y": 175.0}],
                    "negative_points": [{"x": 295.0, "y": 65.0}, {"x": 315.0, "y": 75.0}],
                    "positive_rects": [{"x1": 300.0, "y1": 120.0, "x2": 420.0, "y2": 240.0}],
                }
            },
        }

        context, valid = ProcessEffect.object_mask_context_from_payload(payload)

        self.assertTrue(valid)
        self.assertEqual(context["positive_x"], 375.0)
        self.assertEqual(context["positive_y"], 175.0)
        self.assertEqual(context["negative_x"], 295.0)
        self.assertEqual(context["negative_y"], 65.0)
        self.assertEqual(len(context["negative_points"]), 2)
        self.assertEqual(context["negative_points"][1]["x"], 315.0)
        self.assertEqual(context["rect_x1"], 300.0)
        self.assertEqual(context["rect_y1"], 120.0)
        self.assertEqual(context["rect_x2"], 420.0)
        self.assertEqual(context["rect_y2"], 240.0)

    def test_object_mask_rect_payload_uses_center_as_positive_prompt(self):
        payload = {
            "seed_frame": 1,
            "frames": {
                "1": {
                    "positive_rects": [{"x1": 10.0, "y1": 20.0, "x2": 30.0, "y2": 60.0}],
                }
            },
        }

        context, valid = ProcessEffect.object_mask_context_from_payload(payload)

        self.assertTrue(valid)
        self.assertEqual(context["positive_x"], 20.0)
        self.assertEqual(context["positive_y"], 40.0)

    def test_object_mask_payload_scales_preview_pixels_to_source_pixels(self):
        payload = {
            "seed_frame": 1,
            "frames": {
                "1": {
                    "positive_points": [{"x": 290.0, "y": 136.0}],
                    "negative_points": [{"x": 227.0, "y": 50.0}],
                    "positive_rects": [{"x1": 100.0, "y1": 20.0, "x2": 200.0, "y2": 80.0}],
                },
                "300": {
                    "positive_points": [{"x": 320.0, "y": 140.0}],
                }
            },
        }
        preview_size = types.SimpleNamespace(width=lambda: 495, height=lambda: 280)
        source_size = types.SimpleNamespace(width=lambda: 640, height=lambda: 360)

        scaled = ProcessEffect.object_mask_payload_to_source_pixels(payload, preview_size, source_size)

        frame = scaled["frames"]["1"]
        self.assertAlmostEqual(frame["positive_points"][0]["x"], 374.949, places=3)
        self.assertAlmostEqual(frame["positive_points"][0]["y"], 174.857, places=3)
        self.assertAlmostEqual(frame["negative_points"][0]["x"], 293.495, places=3)
        self.assertAlmostEqual(frame["negative_points"][0]["y"], 64.286, places=3)
        self.assertAlmostEqual(frame["positive_rects"][0]["x1"], 129.293, places=3)
        self.assertAlmostEqual(frame["positive_rects"][0]["y2"], 102.857, places=3)
        self.assertAlmostEqual(scaled["frames"]["300"]["positive_points"][0]["x"], 413.737, places=3)

    def test_display_frame_size_ignores_partial_paint_rect_size(self):
        frame_size = VideoWidget._scaled_frame_size(QSize(810, 456), QSize(810, 456))

        self.assertEqual(frame_size.width(), 810)
        self.assertEqual(frame_size.height(), 456)

    def test_region_rect_edges_can_reach_frame_bounds(self):
        self.widget.curr_frame_size = QSize(640, 360)

        point = VideoWidget._clamp_region_point(self.widget, QPointF(640.0, 360.0))
        edge = VideoWidget._clamp_region_point(self.widget, QPointF(640.0, 360.0), include_edges=True)

        self.assertEqual(point, QPointF(639.0, 359.0))
        self.assertEqual(edge, QPointF(640.0, 360.0))

    def test_process_effect_disables_editable_controls_while_processing(self):
        process = ProcessEffect.__new__(ProcessEffect)
        enabled_calls = {
            "scroll": [],
            "process": [],
            "cancel": [],
        }
        process.scrollArea = types.SimpleNamespace(setEnabled=enabled_calls["scroll"].append)
        process.process_button = types.SimpleNamespace(setEnabled=enabled_calls["process"].append)
        process.cancel_button = types.SimpleNamespace(setEnabled=enabled_calls["cancel"].append)

        ProcessEffect.set_processing_controls_enabled(process, False)

        self.assertEqual(enabled_calls["scroll"], [False])
        self.assertEqual(enabled_calls["process"], [False])
        self.assertEqual(enabled_calls["cancel"], [True])

    def test_process_effect_cancel_tolerates_invalidated_native_job(self):
        class InvalidatedProcessingJob:
            def __init__(self):
                self.cancel_calls = 0
                self.done_calls = 0

            def CancelProcessing(self):
                self.cancel_calls += 1

            def IsDone(self):
                self.done_calls += 1
                raise RuntimeError("Invalid argument")

        processing = InvalidatedProcessingJob()

        ProcessEffect.cancel_processing_job(processing)

        self.assertEqual(processing.cancel_calls, 1)
        self.assertEqual(processing.done_calls, 1)

    def test_yolo5_ssl_context_prefers_certifi_bundle(self):
        certifi_stub = types.SimpleNamespace(where=lambda: "/tmp/cacert.pem")
        context_stub = object()

        with patch.dict(sys.modules, {"certifi": certifi_stub}), \
                patch("classes.http_client.os.path.exists", return_value=True), \
                patch("classes.http_client.ssl.create_default_context", return_value=context_stub) as create_context:
            self.assertIs(http_client.ssl_context(), context_stub)

        create_context.assert_called_once_with(cafile="/tmp/cacert.pem")

    def test_download_url_to_file_streams_with_ssl_context_and_progress(self):
        class FakeResponse:
            headers = {"Content-Length": "11"}

            def __init__(self):
                self.chunks = [b"hello ", b"world", b""]

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _size):
                return self.chunks.pop(0)

        progress = []
        context_stub = object()
        response = FakeResponse()

        with tempfile.NamedTemporaryFile(delete=False) as test_file:
            test_path = test_file.name
        try:
            with patch("classes.http_client.ssl_context", return_value=context_stub), \
                    patch("classes.http_client.urllib.request.urlopen", return_value=response) as urlopen:
                http_client.download_file(
                    "https://example.com/model.zip",
                    test_path,
                    "test model",
                    lambda downloaded, total: progress.append((downloaded, total)),
                )

            with open(test_path, "rb") as output_file:
                self.assertEqual(output_file.read(), b"hello world")
            self.assertEqual(progress, [(6, 11), (11, 11)])
            self.assertIs(urlopen.call_args[1]["context"], context_stub)
        finally:
            os.remove(test_path)

    def test_location_offset_inverse_round_trips_drag_motion(self):
        # Crop square in a 16:9 viewport renders as 160x160, centered at y=-35.
        source_w, source_h, scaled_w, scaled_h, anchor_x, anchor_y, layout_x, layout_y, layout_w, layout_h = (
            VideoWidget._clip_location_geometry(
                self.widget,
                40,
                40,
                clip_with(openshot.SCALE_CROP),
                props(),
                self.viewport,
            )
        )
        self.assertEqual(
            (source_w, source_h, scaled_w, scaled_h, anchor_x, anchor_y, layout_x, layout_y, layout_w, layout_h),
            (160.0, 160.0, 160.0, 160.0, 0.0, -35.0, 0.0, 0.0, 160.0, 90.0))

        for location in (-1.0, -0.5, 0.0, 0.5, 1.0):
            with self.subTest(location=location):
                offset = VideoWidget._location_offset(location, anchor_y, self.viewport.height(), scaled_h)
                restored = VideoWidget._location_value_from_offset(
                    offset, anchor_y, self.viewport.height(), scaled_h)
                self.assertAlmostEqual(restored, location, places=6)

    def test_scale_none_uses_project_to_viewport_pixel_ratio(self):
        fake_app = types.SimpleNamespace(
            project=types.SimpleNamespace(get={"width": 320, "height": 180}.get)
        )
        with patch("windows.video_widget.get_app", return_value=fake_app):
            center = self.rect_for(openshot.SCALE_NONE)
            self.assertAlmostEqual(center.width(), 20.0)
            self.assertAlmostEqual(center.height(), 20.0)
            self.assertAlmostEqual(center.x(), 70.0)
            self.assertAlmostEqual(center.y(), 35.0)

            top = self.rect_for(openshot.SCALE_NONE, location_y=-1.0)
            bottom = self.rect_for(openshot.SCALE_NONE, location_y=1.0)
            self.assertLessEqual(top.y() + top.height(), 0.0)
            self.assertGreaterEqual(bottom.y(), self.viewport.height())

    def test_margin_box_norm_converts_effect_margins_to_region(self):
        raw = {
            "left": {"value": 0.10},
            "top": {"value": 0.20},
            "right": {"value": 0.30},
            "bottom": {"value": 0.40},
        }

        self.assertEqual(VideoWidget._margin_box_norm(raw), (0.10, 0.20, 0.70, 0.60))

    def test_margin_box_clamp_preserves_opposing_edge(self):
        left, top, right, bottom = VideoWidget._clamp_margin_values(
            0.90, 0.90, 0.30, 0.30, prefer_left=True, prefer_top=True)

        self.assertAlmostEqual(left, 0.70)
        self.assertAlmostEqual(top, 0.70)
        self.assertAlmostEqual(right, 0.30)
        self.assertAlmostEqual(bottom, 0.30)

    def test_effect_has_margin_box_from_class_name(self):
        self.widget.transforming_effect = None
        self.widget.transforming_effect_object = types.SimpleNamespace(
            info=types.SimpleNamespace(class_name="Blur"))

        self.assertTrue(VideoWidget._effect_has_margin_box(self.widget))

    def test_tracked_object_resolver_uses_evaluated_selected_index(self):
        self.widget.transforming_effect = types.SimpleNamespace(
            data={
                "selected_object_index": {
                    "Points": [{"co": {"X": 1, "Y": 0}}]
                }
            }
        )
        objects = {
            "effect-uuid-0": {"visible": {"value": 1}, "name": "zero"},
            "effect-uuid-2": {"visible": {"value": 1}, "name": "two"},
        }
        raw = {"selected_object_index": {"value": 2}}

        object_id, props = VideoWidget._resolve_tracked_object(self.widget, objects, raw)

        self.assertEqual(object_id, "effect-uuid-2")
        self.assertEqual(props["name"], "two")

    def test_tracked_object_resolver_normalizes_float_selected_index(self):
        self.widget.transforming_effect = None
        objects = {
            "effect-uuid-1": {"visible": {"value": 1}, "name": "one"},
        }
        raw = {"selected_object_index": {"value": 1.0}}

        object_id, props = VideoWidget._resolve_tracked_object(self.widget, objects, raw)

        self.assertEqual(object_id, "effect-uuid-1")
        self.assertEqual(props["name"], "one")

    def test_tracked_object_resolver_ignores_all_selection_for_preview_transform(self):
        self.widget.transforming_effect = None
        objects = {
            "all": {"visible": {"value": 1}, "name": "all objects"},
            "effect-uuid-3": {"visible": {"value": 1}, "name": "three"},
        }
        raw = {"selected_object_index": {"value": -1}}

        object_id, props = VideoWidget._resolve_tracked_object(self.widget, objects, raw)

        self.assertIsNone(object_id)
        self.assertIsNone(props)

    def test_tracked_object_resolver_fallback_skips_all_object(self):
        self.widget.transforming_effect = None
        objects = {
            "all": {"visible": {"value": 1}, "name": "all objects"},
            "effect-uuid-3": {"visible": {"value": 1}, "name": "three"},
        }

        object_id, props = VideoWidget._resolve_tracked_object(self.widget, objects, {})

        self.assertEqual(object_id, "effect-uuid-3")
        self.assertEqual(props["name"], "three")

    def test_update_effect_property_writes_only_changed_tracked_object_property(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "BaseFPS": {"den": 1, "num": 1},
                            "TimeScale": 1.0,
                            "box_id": "effect-uuid-23",
                            "delta_x": {"value": 0.0},
                            "delta_y": {"value": 0.0},
                            "visible": {"value": 1},
                            "x1": {"value": 0.25},
                        }
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        self.widget.transaction_id = None

        with patch("windows.video_widget.Effect.get", return_value=effect):
            VideoWidget.updateEffectProperty(
                self.widget,
                "effect-uuid",
                5,
                "effect-uuid-23",
                "delta_x",
                0.25,
                refresh=False,
            )

        self.assertTrue(effect.saved)
        object_payload = effect.data["objects"]["effect-uuid-23"]
        self.assertEqual(["delta_x"], list(object_payload.keys()))
        points = object_payload["delta_x"]["Points"]
        self.assertEqual(points[0]["co"], {"X": 5, "Y": 0.25})

    def test_update_effect_properties_batches_tracked_object_properties(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "delta_x": {"Points": []},
                            "delta_y": {"Points": []},
                        }
                    }
                }
                self.save_count = 0

            def save(self):
                self.save_count += 1

        effect = FakeEffect()
        self.widget.transaction_id = None
        refresh_signal = FakeSignal()
        fake_app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(refreshFrameSignal=refresh_signal),
        )

        with patch("windows.video_widget.Effect.get", return_value=effect), \
             patch("windows.video_widget.get_app", return_value=fake_app):
            VideoWidget.updateEffectProperties(
                self.widget,
                "effect-uuid",
                5,
                "effect-uuid-23",
                {"delta_x": 0.25, "delta_y": -0.5},
            )

        self.assertEqual(effect.save_count, 1)
        object_payload = effect.data["objects"]["effect-uuid-23"]
        self.assertEqual(["delta_x", "delta_y"], list(object_payload.keys()))
        self.assertEqual(object_payload["delta_x"]["Points"][0]["co"], {"X": 5, "Y": 0.25})
        self.assertEqual(object_payload["delta_y"]["Points"][0]["co"], {"X": 5, "Y": -0.5})
        self.assertEqual(refresh_signal.count, 1)

    def test_update_effect_property_refreshes_preview_for_tracked_object(self):
        class FakeEffect:
            def __init__(self):
                self.data = {"objects": {"effect-uuid-23": {"delta_x": {"Points": []}}}}
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        refresh_signal = FakeSignal()
        fake_app = types.SimpleNamespace(
            updates=types.SimpleNamespace(transaction_id=None),
            window=types.SimpleNamespace(refreshFrameSignal=refresh_signal),
        )
        self.widget.transaction_id = None

        with patch("windows.video_widget.Effect.get", return_value=effect), \
             patch("windows.video_widget.get_app", return_value=fake_app):
            VideoWidget.updateEffectProperty(
                self.widget,
                "effect-uuid",
                5,
                "effect-uuid-23",
                "delta_x",
                0.25,
            )

        self.assertTrue(effect.saved)
        self.assertEqual(refresh_signal.count, 1)

    def test_tracked_object_color_update_initializes_sparse_object_color(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "delta_x": {"Points": []},
                        }
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Border")
        value_item = QStandardItem("")
        label_item.setData((
            "stroke",
            {
                "type": "color",
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": "effect-uuid-23",
                "red": {"value": 62, "Points": []},
                "green": {"value": 143, "Points": []},
                "blue": {"value": 0, "Points": []},
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 5
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.color_update(helper, value_item, QColor(10, 20, 30, 255))

        self.assertTrue(effect.saved)
        self.assertEqual(["objects"], list(effect.data.keys()))
        object_payload = effect.data["objects"]["effect-uuid-23"]
        self.assertEqual(["stroke"], list(object_payload.keys()))
        self.assertEqual(
            object_payload["stroke"]["red"]["Points"][0]["co"],
            {"X": 5, "Y": 10},
        )
        self.assertEqual(
            object_payload["stroke"]["green"]["Points"][0]["co"],
            {"X": 5, "Y": 20},
        )
        self.assertEqual(
            object_payload["stroke"]["blue"]["Points"][0]["co"],
            {"X": 5, "Y": 30},
        )

    def test_tracked_object_property_editor_update_writes_narrow_object_payload(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "delta_x": {"Points": [{"co": {"X": 5, "Y": 0.0}, "interpolation": 1}]},
                            "delta_y": {"Points": [{"co": {"X": 5, "Y": 0.0}, "interpolation": 1}]},
                        },
                        "effect-uuid-24": {
                            "delta_x": {"Points": [{"co": {"X": 5, "Y": 0.5}, "interpolation": 1}]},
                        },
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Displacement X-axis")
        value_item = QStandardItem("")
        label_item.setData((
            "delta_x",
            {
                "type": "float",
                "closest_point_x": 5,
                "previous_point_x": 5,
                "object_id": "effect-uuid-23",
                "choices": [],
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 5
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.value_updated(helper, value_item, value=0.25)

        self.assertTrue(effect.saved)
        self.assertEqual(["objects"], list(effect.data.keys()))
        self.assertEqual(["effect-uuid-23"], list(effect.data["objects"].keys()))
        object_payload = effect.data["objects"]["effect-uuid-23"]
        self.assertEqual(["delta_x"], list(object_payload.keys()))
        self.assertEqual(
            object_payload["delta_x"]["Points"][0]["co"],
            {"X": 5, "Y": 0.25},
        )

    def test_all_tracked_objects_property_update_writes_all_payload(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "background_alpha": {"Points": [{"co": {"X": 1, "Y": 0.15}, "interpolation": 1}]},
                            "delta_x": {"Points": [{"co": {"X": 1, "Y": 0.0}, "interpolation": 1}]},
                            "stroke": {
                                "red": {"Points": [{"co": {"X": 1, "Y": 10}, "interpolation": 1}]},
                                "green": {"Points": [{"co": {"X": 1, "Y": 20}, "interpolation": 1}]},
                                "blue": {"Points": [{"co": {"X": 1, "Y": 30}, "interpolation": 1}]},
                            },
                        },
                        "effect-uuid-24": {
                            "background_alpha": {"Points": [{"co": {"X": 1, "Y": 0.15}, "interpolation": 1}]},
                        },
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Background Alpha")
        value_item = QStandardItem("")
        label_item.setData((
            "background_alpha",
            {
                "type": "float",
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": "all",
                "choices": [],
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 1
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
            project=types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1}),
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.value_updated(helper, value_item, value=0.35)

        self.assertTrue(effect.saved)
        self.assertEqual(["objects"], list(effect.data.keys()))
        self.assertIn("all", effect.data["objects"])
        self.assertIn("effect-uuid-23", effect.data["objects"])
        self.assertIn("effect-uuid-24", effect.data["objects"])
        object_payload = effect.data["objects"]["all"]
        self.assertEqual(["background_alpha"], list(object_payload.keys()))
        self.assertEqual(
            object_payload["background_alpha"]["Points"][0]["co"],
            {"X": 1, "Y": 0.35},
        )
        self.assertEqual(
            effect.data["objects"]["effect-uuid-23"]["background_alpha"]["Points"][0]["co"],
            {"X": 1, "Y": 0.35},
        )

    def test_all_tracked_objects_transform_update_writes_all_payload(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "delta_x": {"Points": [{"co": {"X": 5, "Y": 0.0}, "interpolation": 1}]},
                        },
                        "effect-uuid-24": {
                            "delta_x": {"Points": [{"co": {"X": 5, "Y": 0.25}, "interpolation": 1}]},
                        },
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Displacement X-axis")
        value_item = QStandardItem("")
        label_item.setData((
            "delta_x",
            {
                "type": "float",
                "closest_point_x": 5,
                "previous_point_x": 5,
                "object_id": "all",
                "choices": [],
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 5
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
            project=types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1}),
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.value_updated(helper, value_item, value=0.5)

        self.assertTrue(effect.saved)
        self.assertEqual(["objects"], list(effect.data.keys()))
        self.assertIn("all", effect.data["objects"])
        self.assertIn("effect-uuid-23", effect.data["objects"])
        self.assertIn("effect-uuid-24", effect.data["objects"])
        object_payload = effect.data["objects"]["all"]
        self.assertEqual(["delta_x"], list(object_payload.keys()))
        self.assertEqual(
            object_payload["delta_x"]["Points"][0]["co"],
            {"X": 5, "Y": 0.5},
        )
        self.assertEqual(
            effect.data["objects"]["effect-uuid-24"]["delta_x"]["Points"][0]["co"],
            {"X": 5, "Y": 0.5},
        )

    def test_all_tracked_objects_color_update_writes_all_payload(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "effect-uuid-23": {
                            "stroke": {
                                "red": {"Points": [{"co": {"X": 1, "Y": 10}, "interpolation": 1}]},
                                "green": {"Points": [{"co": {"X": 1, "Y": 20}, "interpolation": 1}]},
                                "blue": {"Points": [{"co": {"X": 1, "Y": 30}, "interpolation": 1}]},
                            },
                        }
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Border")
        value_item = QStandardItem("")
        label_item.setData((
            "stroke",
            {
                "type": "color",
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": "all",
                "red": {"value": 10, "Points": []},
                "green": {"value": 20, "Points": []},
                "blue": {"value": 30, "Points": []},
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 1
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.color_update(helper, value_item, QColor(100, 110, 120, 255))

        self.assertTrue(effect.saved)
        self.assertEqual(["objects"], list(effect.data.keys()))
        self.assertIn("all", effect.data["objects"])
        self.assertIn("effect-uuid-23", effect.data["objects"])
        object_payload = effect.data["objects"]["all"]
        self.assertEqual(["stroke"], list(object_payload.keys()))
        self.assertEqual(object_payload["stroke"]["red"]["Points"][0]["co"], {"X": 1, "Y": 100})
        self.assertEqual(object_payload["stroke"]["green"]["Points"][0]["co"], {"X": 1, "Y": 110})
        self.assertEqual(object_payload["stroke"]["blue"]["Points"][0]["co"], {"X": 1, "Y": 120})
        self.assertEqual(effect.data["objects"]["effect-uuid-23"]["stroke"]["red"]["Points"][0]["co"], {"X": 1, "Y": 100})

    def test_all_tracked_objects_update_saves_only_edited_property(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "all": {
                            "stroke_width": {"Points": [{"co": {"X": 1, "Y": 8.0}, "interpolation": 1}]},
                            "stroke_alpha": {"Points": [{"co": {"X": 1, "Y": 0.7}, "interpolation": 1}]},
                        },
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Stroke alpha")
        value_item = QStandardItem("")
        label_item.setData((
            "stroke_alpha",
            {
                "type": "float",
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": "all",
                "choices": [],
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 1
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
            project=types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1}),
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.value_updated(helper, value_item, value=0.25)

        object_payload = effect.data["objects"]["all"]
        self.assertEqual(["stroke_alpha"], list(object_payload.keys()))
        self.assertEqual(object_payload["stroke_alpha"]["Points"][0]["co"], {"X": 1, "Y": 0.25})

    def test_all_tracked_objects_update_seeds_missing_keyframe_property(self):
        class FakeEffect:
            def __init__(self):
                self.data = {
                    "objects": {
                        "all": {
                            "stroke_width": {"Points": [{"co": {"X": 1, "Y": 8.0}, "interpolation": 1}]},
                        },
                        "effect-uuid-23": {
                            "stroke_alpha": {"Points": [{"co": {"X": 1, "Y": 0.7}, "interpolation": 1}]},
                        },
                    }
                }
                self.saved = False

            def save(self):
                self.saved = True

        effect = FakeEffect()
        model = ClipStandardItemModel()
        label_item = QStandardItem("Stroke alpha")
        value_item = QStandardItem("")
        label_item.setData((
            "stroke_alpha",
            {
                "type": "float",
                "closest_point_x": 1,
                "previous_point_x": 1,
                "object_id": "all",
                "choices": [],
                "Points": [{"co": {"X": 1, "Y": 0.7}, "interpolation": 1}],
            }
        ))
        value_item.setData([("effect-uuid", "effect")])
        model.appendRow([label_item, value_item])

        helper = PropertiesModel.__new__(PropertiesModel)
        helper.model = model
        helper.frame_number = 1
        helper.parent = FakePropertiesParent(model)
        helper._trim_preview_mode = False
        helper.ignore_update_signal = False
        fake_app = types.SimpleNamespace(
            window=types.SimpleNamespace(refreshFrameSignal=FakeSignal()),
            _tr=lambda text: text,
            project=types.SimpleNamespace(get=lambda key: {"num": 30, "den": 1}),
        )

        with patch("windows.models.properties_model.Effect.get", return_value=effect), \
             patch("windows.models.properties_model.get_app", return_value=fake_app):
            PropertiesModel.value_updated(helper, value_item, value=0.25)

        object_payload = effect.data["objects"]["all"]
        self.assertEqual(["stroke_alpha"], list(object_payload.keys()))
        self.assertIsInstance(object_payload["stroke_alpha"], dict)
        self.assertEqual(object_payload["stroke_alpha"]["Points"][0]["co"], {"X": 1, "Y": 0.25})

    def test_tracked_object_transform_modes_exclude_origin_and_rotation(self):
        QWidget.__init__(self.widget)
        self.widget.transform = QTransform()
        self.widget.mouse_dragging = False
        self.widget.transform_mode = None
        self.widget.resize_button = types.SimpleNamespace(isVisible=lambda: False)
        self.widget.cursors = {}
        self.widget.transforming_effect = types.SimpleNamespace(data={})
        self.widget.transforming_effect_object = types.SimpleNamespace(
            info=types.SimpleNamespace(has_tracked_object=True, class_name="ObjectDetection")
        )
        self.widget.centerHandle = QRectF(44, 44, 12, 12)
        self.widget.topLeftHandle = QRectF(0, 0, 12, 12)
        self.widget.topRightHandle = QRectF(88, 0, 12, 12)
        self.widget.bottomLeftHandle = QRectF(0, 88, 12, 12)
        self.widget.bottomRightHandle = QRectF(88, 88, 12, 12)
        self.widget.topHandle = QRectF(44, 0, 12, 12)
        self.widget.bottomHandle = QRectF(44, 88, 12, 12)
        self.widget.leftHandle = QRectF(0, 44, 12, 12)
        self.widget.rightHandle = QRectF(88, 44, 12, 12)
        self.widget.topShearHandle = QRectF(0, 0, 100, 12)
        self.widget.leftShearHandle = QRectF(0, 0, 12, 100)
        self.widget.rightShearHandle = QRectF(88, 0, 12, 100)
        self.widget.bottomShearHandle = QRectF(0, 88, 100, 12)
        self.widget.clipBounds = QRectF(0, 0, 100, 100)

        VideoWidget.checkTransformMode(self.widget, 0, 0, 0, mouse_event_at(50, 50))
        self.assertEqual(self.widget.hover_transform_mode, "location")

        VideoWidget.checkTransformMode(self.widget, 0, 0, 0, mouse_event_at(150, 150))
        self.assertIsNone(self.widget.hover_transform_mode)
        self.assertEqual(self.widget.hover_cursor, Qt.ArrowCursor)


if __name__ == "__main__":
    unittest.main()
