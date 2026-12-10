"""
 @file
 @brief This file contains a custom QWidget-based timeline - to replace older, webview-based timelines
 @author Jonathan Thomas <jonathan@openshot.org>

 @section LICENSE

 Copyright (c) 2008-2025 OpenShot Studios, LLC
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
import uuid
from functools import partial
from types import SimpleNamespace

import openshot
from qt_api import Qt, QRectF, QSize, QTimer, QPointF, QByteArray, pyqtSignal, pyqtSlot, QObject, QMetaMethod
from qt_api import QtCore
from qt_api import (
    QApplication,
    QPainter,
    QCursor,
    QIcon,
    QToolTip,
    QPixmap,
)
from qt_api import QSizePolicy, QWidget

from ..geometry import Geometry
from ..paint import (
    BackgroundPainter,
    PlaybackCachePainter,
    ClipPainter,
    TransitionPainter,
    MarkerPainter,
    PlayheadPainter,
    RulerPainter,
    TrackPainter,
    KeyframePanelPainter,
    SelectionPainter,
    ScrollbarPainter,
    KeyframePainter,
)
from ..paint.hover import HoverFeedback, show_menu_with_hover
from ..paint.keyframepanel import panel_add_button_rect, panel_heading_rect
from ..snap import SnapHelper
from ..theme import DEFAULT_THEME, TimelineTheme
from ..state import TimelineStateMachine
from windows.views.menu import StyledContextMenu
from classes.keyframe_editing import is_keyframe_patch
from classes.app import get_app
from classes.info import PATH
from classes.query import Clip, Transition, File
from classes.logger import log
from classes.clip_utils import is_single_image_media
from .thumbnails import TimelineThumbnailManager
from .timecode import TimecodeLineEdit
from .razor import RazorMixin


class TimelineEvents(QObject):
    pressed = pyqtSignal(object)
    moved = pyqtSignal(object)
    released = pyqtSignal(object)


def _normalize_signal_bytes(signature):
    sig_bytes = bytes(signature)
    if sig_bytes[:1].isdigit():
        sig_bytes = sig_bytes[1:]
    return sig_bytes


def _collect_signal_signatures(qobject_type):
    """Return a mapping of signal name -> normalized signature bytes."""

    meta = qobject_type.staticMetaObject
    offset = meta.methodOffset()
    signatures = {}
    for i in range(offset, meta.methodCount()):
        method = meta.method(i)
        if method.methodType() == QMetaMethod.Signal:
            signature = _normalize_signal_bytes(method.methodSignature())
            name = signature.split(b"(", 1)[0].decode("latin-1")
            signatures[name] = signature
    return signatures


_TIMELINE_EVENT_SIGNATURES = _collect_signal_signatures(TimelineEvents)


def _event_posf(event):
    if hasattr(event, "position"):
        return event.position()
    return QPointF(event.pos())


class _PointerSnapshot:
    """Copy of the mouse event fields the timeline reads after its handler returns.

    Qt frees a QMouseEvent once its handler returns, but the Python wrapper
    survives. A nested processEvents() (batch clip updates) can deliver another
    event mid-handler, so ``_last_event`` must never hold the Qt object itself.
    """

    __slots__ = ("_position", "_global_position", "_button", "_buttons", "_modifiers")

    def __init__(self, event):
        def read(name, default):
            getter = getattr(event, name, None)
            return getter() if callable(getter) else default

        self._position = QPointF(_event_posf(event))
        self._global_position = QPointF(read("globalPosition", QPointF()))
        self._button = read("button", Qt.NoButton)
        self._buttons = read("buttons", Qt.NoButton)
        self._modifiers = read("modifiers", Qt.NoModifier)

    def position(self):
        return QPointF(self._position)

    def pos(self):
        return self._position.toPoint()

    def globalPosition(self):
        return QPointF(self._global_position)

    def button(self):
        return self._button

    def buttons(self):
        return self._buttons

    def modifiers(self):
        return self._modifiers


class _ConditionalTransition(QtCore.QSignalTransition):
    def __init__(self, sender, signal_bytes, source_state, target_state, condition):
        """Create a QSignalTransition that evaluates a condition before firing."""

        super().__init__(source_state)

        parent = source_state
        if parent is None and target_state is not None:
            parent = target_state.machine()
        if parent is not None:
            self.setParent(parent)

        normalized = _normalize_signal_bytes(signal_bytes)
        self._signal_signature = QByteArray(normalized)
        self._sender = sender
        self._signal_bytes = normalized
        self._condition = condition

        self.setSenderObject(sender)
        self.setSignal(self._signal_signature)
        self.setTargetState(target_state)

    def eventTest(self, event):
        return super().eventTest(event) and self._condition()


def _resize_hit_at(widget, pos):
    """Resolve the visible edge once, with identical hover and press priority."""
    for rect, item, _selected, kind in widget.geometry.iter_items(reverse=True):
        edge = widget._item_resize_edge_at(rect, pos)
        if edge:
            header = getattr(widget, "track_name_width", 0)
            edge_x = rect.left() if edge == "left" else rect.right()
            if edge_x < header:
                continue
            if pos.x() < header and not getattr(widget, "resize_handle_rect", QRectF()).contains(pos):
                continue
            targets = widget._resize_targets_for_item(item, edge)
            if targets:
                return rect, item, edge, kind, targets
            return None
        if rect.contains(pos):
            return None
    return None


class TimelineWidgetBase(RazorMixin, QWidget):
    def __init__(self, parent=None, *, snapshot=False):
        super().__init__(parent)
        # Read-only offscreen instances reuse the actual painters without wiring
        # editing signals, subscribing to project updates, or starting workers.
        self.snapshot_mode = snapshot
        self.win = None if snapshot else get_app().window

        # Enable drag and drop
        self.new_item = None
        self.item_type = None
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)

        # Translate object
        _ = get_app()._tr

        # Init default values
        self.leftHandle = None
        self.rightHandle = None
        self.centerHandle = None
        self.mouse_pressed = False
        self.mouse_dragging = False
        self.mouse_position = None
        self.zoom_factor = 15.0
        self.scrollbar_position = [0.0, 0.0, 0.0, 0.0]
        self.scrollbar_position_previous = [0.0, 0.0, 0.0, 0.0]
        self.v_scrollbar_position = [0.0, 0.0, 0.0, 0.0]
        self.v_scrollbar_position_previous = [0.0, 0.0, 0.0, 0.0]
        self.h_scroll_offset = 0.0
        self._external_zoom_span = None
        self._thumbnail_zoom_with_clip = False
        self.left_handle_rect = QRectF()
        self.left_handle_dragging = False
        self.right_handle_rect = QRectF()
        self.right_handle_dragging = False
        self.scroll_bar_rect = QRectF()
        self.scroll_bar_dragging = False
        self.v_scroll_bar_rect = QRectF()
        self.v_scroll_bar_dragging = False
        self.timeline_resize_handle_rect = QRectF()
        self.clip_rects = []
        self.clip_rects_selected = []
        self.marker_rects = []
        self.current_frame = 0
        self.is_auto_center = True
        self.min_distance = 0.02
        self.track_rects = []
        self.track_list = []
        self.pixels_per_second = 1.0
        self.vertical_factor = 1.0
        self.track_height = 48
        self.track_gap = 8
        self.track_margin_top = self.track_gap
        self._playback_cache_ranges = []
        self._fx_return_rows = {}
        self.panel_header_height = 31
        self._track_panel_enabled = {}
        self._panel_properties = {}
        self._panel_heights = {}
        self._panel_refresh_signature = None
        self._panel_selected_keyframes = {}
        self._selected_keyframe_keys = set()
        self._panel_box_track = None
        self._panel_box_bounds = QRectF()
        self._panel_press_info = None
        self._dragging_panel_keyframes = None
        self._panel_sparse_properties = set()
        self._panel_manual_properties = {}
        self.keyframe_panel_row_height = 24.0
        self.keyframe_panel_row_spacing = 4.0
        self.keyframe_panel_padding = 6.0

        # Wheel scrolling helpers
        self._pending_hscroll_delta = 0.0
        self._hscroll_timer = QTimer(self)
        self._hscroll_timer.setSingleShot(True)
        self._hscroll_timer.timeout.connect(self._flush_pending_horizontal_scroll)
        self._pending_vscroll_delta = 0.0
        self._vscroll_timer = QTimer(self)
        self._vscroll_timer.setSingleShot(True)
        self._vscroll_timer.timeout.connect(self._flush_pending_vertical_scroll)

        self._drag_scroll_timer = QTimer(self)
        self._drag_scroll_timer.setInterval(16)
        self._drag_scroll_timer.timeout.connect(self._scroll_clip_drag)

        # Wheel zoom helpers
        self._zoom_emit_timer = QTimer(self)
        self._zoom_emit_timer.setSingleShot(True)
        self._zoom_emit_timer.setInterval(50)
        self._zoom_emit_timer.timeout.connect(self._emit_pending_zoom)
        self._pending_zoom_emit = None
        self._ctrl_zoom_anchor_y = None
        self._ctrl_zoom_step_pixels = 40.0
        self._ctrl_zooming = False
        self._zoom_playhead_anchor = None
        self._zoom_anchor_locked = False

        # Internal flag to defer repaint scheduling from changed()
        self._suspend_changed_update = 0

        # Guard against re-entrant paintEvent calls
        self._in_paint_event = False
        self._repaint_after_paint = False

        # Strong references to dynamically created state transitions
        self._transitions = []

        # Geometry constants
        self.ruler_height = 40
        self.track_name_width = 140
        self.scroll_bar_thickness = 12
        self._resize_handle_width = 6
        self.resizing_track_names = False
        self.resize_handle_rect = QRectF()
        self._project_handle_width = 10.0
        self._project_duration_override = None
        self._project_resize_initial_duration = 0.0
        self._project_resize_min_duration = 0.0
        self._project_resize_keep_right = False
        self._project_resize_timer = QTimer(self)
        self._project_resize_timer.setInterval(16)
        self._project_resize_timer.timeout.connect(self._projectResizeEdgeTick)

        # Drag/selection helpers
        self.selection_rect = QRectF()
        self.box_selecting = False
        self.box_start = QPointF()
        self.dragging_item = None
        self.dragging_items = []
        self.drag_clip_offset = 0.0
        self.drag_clip_start = 0.0
        self.dragging_playhead = False
        self.drag_bbox = QRectF()
        self._drag_transaction_id = None
        self._drag_moved = False
        self._drag_press_pos = None
        self._drag_threshold_met = False
        self._pending_clip_menu_target = None
        self._pending_clip_menu_press_pos = None
        self._pending_clip_menu_dragged = False
        self._pending_transition_menu_target = None
        self._pending_transition_menu_press_pos = None
        self._pending_transition_menu_dragged = False
        self._last_click_pos = None          # (position, layer) stored for SHIFT+Click range selection
        self._ctrl_just_selected_id = None   # ID of clip just CTRL-added; guards against double-click toggle
        self._ctrl_just_selected_time = 0.0
        self._ctrl_just_deselected_id = None # ID of clip just CTRL-removed; guards against double-click re-add
        self._ctrl_just_deselected_time = 0.0

        # Resize / timing helpers
        self.enable_timing = False
        self.enable_snapping = True
        self.enable_razor = False
        self._init_razor()
        self._resizing_item = None
        self._resize_edge = None
        self._resize_initial_rect = QRectF()
        self._resize_initial = {}
        self._resize_items = []
        self._resize_initial_map = {}
        self._timing_original_start = 0.0
        self._fixed_cursor = None

        # Cached Qt text flags
        self._clip_text_flags = Qt.AlignLeft | Qt.AlignTop

        # Track toolbar interaction state
        self._toolbar_hover_key = None
        self.hover_feedback = HoverFeedback(self)
        self._toolbar_pressed_key = None
        self._toolbar_pressed_inside = False

        # Frames per second float value
        fps_info = get_app().project.get("fps")
        self.fps_float = float(fps_info.get("num", 24)) / float(fps_info.get("den", 1) or 1)

        # Theme settings
        self.theme = DEFAULT_THEME
        self._base_theme = DEFAULT_THEME
        self.track_size = self._normalize_track_size(get_app().get_settings().get("timeline-track-size"))

        # Thumbnail helpers
        self.thumbnail_style = self._load_thumbnail_style()
        self.thumbnail_generation = 0
        self._suspend_thumbnail_requests = False
        self._drag_preview_thumbnail_suspended = False
        self._drag_preview_prev_thumb_suspend = False
        self.thumbnail_manager = None if snapshot else TimelineThumbnailManager(self)

        # Helpers for geometry, snapping and painting
        self.geometry = Geometry(self)
        self.snap = SnapHelper(self, self.geometry)
        self.bg_painter = BackgroundPainter(self)
        self.ruler_painter = RulerPainter(self)
        self.track_painter = TrackPainter(self)
        self.playback_cache_painter = PlaybackCachePainter(self)
        self.clip_painter = ClipPainter(self)
        self.transition_painter = TransitionPainter(self)
        self.marker_painter = MarkerPainter(self)
        self.playhead_painter = PlayheadPainter(self)
        self.keyframe_painter = KeyframePainter(self)
        self.keyframe_panel_painter = KeyframePanelPainter(self)
        self.selection_painter = SelectionPainter(self)
        self.scrollbar_painter = ScrollbarPainter(self)
        if self.thumbnail_manager:
            self.thumbnail_manager.thumbnail_ready.connect(
                self._handle_thumbnail_ready,
                type=Qt.QueuedConnection,
            )

        # In-place editor for the painted playhead time in the ruler header.
        self.playhead_time_editor = TimecodeLineEdit(self)
        self.playhead_time_editor.frameCommitted.connect(self._commit_playhead_time_edit)
        self.playhead_time_editor.editCanceled.connect(self._cancel_playhead_time_edit)

        # Keyframe helpers
        self._keyframe_markers = []
        self._keyframe_marker_offsets = (None, None)
        self._keyframes_dirty = True
        self._dragging_keyframe = None
        self._press_keyframe = None
        self._active_keyframe_marker = None
        self._press_keyframe_clear = True
        self._press_effect_icon = None
        self._suspend_keyframe_rebuild = False
        self._pending_clip_overrides = {}
        self._pending_transition_overrides = {}
        self._preserve_overrides_once = False
        self._preserve_overrides_during_batch = False
        self._drag_payload = None
        self._drag_preview_items = []
        self._drag_commit_in_progress = False
        self._snap_ignore_ids = set()
        self._snap_keyframe_seconds = []
        self._snap_active_targets = {}
        self._press_marker = None

        # Apply default theme
        self.apply_theme("")

        # Load icon (using display DPI)
        self.cursors = {}
        cursor_fallbacks = {
            "move": Qt.SizeAllCursor,
            "resize_x": Qt.SizeHorCursor,
            "hand": Qt.OpenHandCursor,
        }
        for cursor_name in ["move", "resize_x", "hand"]:
            icon = QIcon(":/cursors/cursor_%s.png" % cursor_name)
            pixmap = icon.pixmap(24, 24)
            if pixmap.isNull() or pixmap.size().isEmpty():
                self.cursors[cursor_name] = QCursor(cursor_fallbacks[cursor_name])
            else:
                self.cursors[cursor_name] = QCursor(pixmap)
        self.cursors["razor"] = self._load_razor_cursor()

        # Init Qt widget's properties (background repainting, etc...)
        super().setAttribute(Qt.WA_OpaquePaintEvent)
        super().setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # Add self as listener to project data updates (used to update the timeline)
        if not snapshot:
            get_app().updates.add_listener(self)

        # Set mouse tracking
        self.setMouseTracking(True)

        if not snapshot:
            # Get a reference to the window object
            self.win = get_app().window
            self.win.SeekSignal.connect(self._razor_user_seek)
            self.win.PlaySignal.connect(self._razor_user_seek)
            self.win.ThemeChangedSignal.connect(self.apply_theme)

            # Connect zoom functionality
            self.win.TimelineScrolled.connect(self.update_scrollbars)
            self.win.TimelineScroll.connect(self.set_scroll_left)
            self.win.TimelineZoom.connect(self._apply_external_zoom)

            self.win.TimelineResize.connect(self.delayed_resize_callback)

            # Connect Selection signals
            self.win.SelectionChanged.connect(self.handle_selection)

        # Show Property timer
        # Timer to use a delay before sending MaxSizeChanged signals (so we don't spam libopenshot)
        self.delayed_size = None
        self.delayed_resize_timer = QTimer(self)
        self.delayed_resize_timer.setInterval(100)
        self.delayed_resize_timer.setSingleShot(True)
        self.delayed_resize_timer.timeout.connect(self.delayed_resize_callback)

        # Initial geometry setup
        self.changed(None)

        # State machine for mouse interactions
        self.events = TimelineEvents(self)
        self._last_event = None
        self._press_hit = None
        if not snapshot:
            self._buildStateMachine()

        # Effect icon hit targets (populated by the clip painter)
        self._effect_icon_rects = []
        self._clip_text_rects = []
        self._transition_text_rects = []
        self._track_title_rects = []
        self._hover_tooltip_text = ""

        # Middle-mouse panning helpers
        self._middle_panning = False
        self._middle_pan_anchor = QPointF()
        self._middle_pan_scroll_start = [0.0, 0.0, 0.0, 0.0]
        self._middle_pan_vscroll_start = [0.0, 0.0, 0.0, 0.0]

    @staticmethod
    def _normalize_track_size(size):
        return size if size in ("minimal", "compact", "default", "relaxed") else "default"

    def set_track_size(self, size):
        """Apply a theme-defined track size without changing project data."""
        size = self._normalize_track_size(size)
        if size == self.track_size:
            return
        self.track_size = size
        self.apply_theme(self._base_theme)
        self._reset_thumbnail_requests()
        self._track_title_rects = []
        self._toolbar_hover_key = None
        self.updateGeometry()

    def _normalize_thumbnail_style(self, style):
        """Normalize and validate thumbnail style values."""
        style = str(style or "").strip().lower()
        valid = {"none", "start", "start-end", "entire"}
        return style if style in valid else "entire"

    def _load_thumbnail_style(self):
        """Return the preferred thumbnail rendering style."""
        style = get_app().get_settings().get("timeline-thumbnail-style")
        return self._normalize_thumbnail_style(style)

    def set_thumbnail_style(self, style):
        """Update the thumbnail rendering style and refresh the timeline."""
        normalized = self._normalize_thumbnail_style(style)
        if normalized == getattr(self, "thumbnail_style", None):
            return

        self.thumbnail_style = normalized
        self._reset_thumbnail_requests()
        self.clip_painter.clear_cache()
        self.update()

    def _reset_thumbnail_requests(self):
        """Cancel pending thumbnail work after a major viewport change."""
        self.thumbnail_generation += 1
        if self.thumbnail_manager:
            self.thumbnail_manager.clear_pending()
        if hasattr(self, "clip_painter"):
            self.clip_painter.expire_thumbnail_requests(self.thumbnail_generation)

    def _set_drag_preview_thumbnail_suspension(self, enabled):
        """Suspend thumbnail requests while preview items are being dragged."""
        enabled = bool(enabled)
        if enabled:
            if self._drag_preview_thumbnail_suspended:
                return
            self._drag_preview_prev_thumb_suspend = bool(self._suspend_thumbnail_requests)
            self._drag_preview_thumbnail_suspended = True
            self._suspend_thumbnail_requests = True
            if self.thumbnail_manager:
                self.thumbnail_manager.clear_pending()
            return

        if not self._drag_preview_thumbnail_suspended:
            return
        self._drag_preview_thumbnail_suspended = False
        self._suspend_thumbnail_requests = bool(self._drag_preview_prev_thumb_suspend)
        self._drag_preview_prev_thumb_suspend = False

    @pyqtSlot(str, int, str, int)
    def _handle_thumbnail_ready(self, clip_id, frame, thumb_path, generation):
        """Forward thumbnail ready events to the clip painter on the GUI thread."""
        if hasattr(self, "clip_painter"):
            self.clip_painter.handle_thumbnail_ready(
                clip_id,
                frame,
                thumb_path,
                generation,
            )

    def _buildStateMachine(self):
        sm = TimelineStateMachine(self)

        idle = sm.idle
        drag = sm.drag
        resize = sm.resize
        playhead = sm.playhead
        boxsel = sm.box
        keydrag = sm.keyframe

        drag.entered.connect(self._startClipDrag)
        drag.exited.connect(self._finishClipDrag)
        resize.entered.connect(self._startResize)
        resize.exited.connect(self._finishResize)
        playhead.entered.connect(self._startPlayhead)
        playhead.exited.connect(self._finishPlayhead)
        # BoxSelectState owns these calls in onEntry/onExit. Connecting them
        # again would finish twice; the second pass sees an empty rectangle
        # and clears the selected owner (including its keyframe panel).
        keydrag.entered.connect(self._startKeyframeDrag)
        keydrag.exited.connect(self._finishKeyframeDrag)

        resize.entered.connect(self._disable_playback_caching)
        keydrag.entered.connect(self._disable_playback_caching)

        sender, pressed_signal = self._event_signal("pressed")

        t = _ConditionalTransition(sender, pressed_signal, idle, drag, lambda: self._press_hit == "clip")
        idle.addTransition(t)
        self._transitions.append(t)

        t = _ConditionalTransition(sender, pressed_signal, idle, resize, lambda: self._press_hit in ("handle", "timeline-handle", "clip-edge"))
        idle.addTransition(t)
        self._transitions.append(t)

        t = _ConditionalTransition(sender, pressed_signal, idle, playhead, lambda: self._press_hit == "ruler")
        idle.addTransition(t)
        self._transitions.append(t)

        t = _ConditionalTransition(sender, pressed_signal, idle, boxsel, lambda: self._press_hit in ("background", "panel") and self._box_select_allowed())
        idle.addTransition(t)
        self._transitions.append(t)

        t = _ConditionalTransition(sender, pressed_signal, idle, keydrag, lambda: self._press_hit in ("keyframe", "panel-keyframe"))
        idle.addTransition(t)
        self._transitions.append(t)

        drag.entered.connect(lambda: self.events.moved.connect(self._drag_mouse_move))
        drag.exited.connect(lambda: self._safe_disconnect(self.events.moved, self._drag_mouse_move))
        self._add_simple_transition(drag, self.events, self._event_signal_bytes("released"), idle)

        resize.entered.connect(lambda: self.events.moved.connect(self._resizeMove))
        resize.exited.connect(lambda: self._safe_disconnect(self.events.moved, self._resizeMove))
        self._add_simple_transition(resize, self.events, self._event_signal_bytes("released"), idle)

        playhead.entered.connect(lambda: self.events.moved.connect(self._playheadMove))
        playhead.exited.connect(lambda: self._safe_disconnect(self.events.moved, self._playheadMove))
        self._add_simple_transition(playhead, self.events, self._event_signal_bytes("released"), idle)

        boxsel.entered.connect(lambda: self.events.moved.connect(self._boxMove))
        boxsel.exited.connect(lambda: self._safe_disconnect(self.events.moved, self._boxMove))
        self._add_simple_transition(boxsel, self.events, self._event_signal_bytes("released"), idle)

        keydrag.entered.connect(lambda: self.events.moved.connect(self._keyframeMove))
        keydrag.exited.connect(lambda: self._safe_disconnect(self.events.moved, self._keyframeMove))
        self._add_simple_transition(keydrag, self.events, self._event_signal_bytes("released"), idle)

        # repaint exactly once when any interactive state exits
        for s in (drag, resize, playhead, boxsel, keydrag):
            s.exited.connect(self.update)

        sm.setInitialState(idle)
        sm.start()
        self._sm = sm

    def _disable_playback_caching(self):
        try:
            is_playing = get_app().window.preview_thread.player.Mode() == openshot.PLAYBACK_PLAY
        except Exception:
            is_playing = False
        if not is_playing:
            openshot.Settings.Instance().ENABLE_PLAYBACK_CACHING = False

    def _event_signal(self, name):
        return self.events, self._event_signal_bytes(name)

    def _add_simple_transition(self, source_state, sender, sig_bytes, target_state):
        t = QtCore.QSignalTransition(source_state)
        normalized = _normalize_signal_bytes(sig_bytes)
        t.setSenderObject(sender)
        t.setSignal(QByteArray(normalized))
        t.setTargetState(target_state)
        source_state.addTransition(t)
        self._transitions.append(t)
        return t

    def _event_signal_bytes(self, name):
        signature = _TIMELINE_EVENT_SIGNATURES.get(name)
        if signature is None:
            raise ValueError(f"Unknown TimelineEvents signal '{name}'")
        return signature

    def _safe_disconnect(self, signal, slot):
        try:
            signal.disconnect(slot)
        except TypeError:
            pass

    def _current_project_duration(self):
        override = getattr(self, "_project_duration_override", None)
        if override is not None:
            try:
                return max(0.0, float(override))
            except (TypeError, ValueError):
                pass
        project = get_app().project
        return max(0.0, float(project.get("duration") or 0.0))

    def _furthest_timeline_edge(self):
        furthest = 0.0
        for clip in Clip.filter():
            data = clip.data if isinstance(clip.data, dict) else {}
            position = float(data.get("position", 0.0) or 0.0)
            start = float(data.get("start", 0.0) or 0.0)
            end = float(data.get("end", start) or start)
            duration = max(0.0, end - start)
            finish = position + duration
            if finish > furthest:
                furthest = finish
        for tran in Transition.filter():
            data = tran.data if isinstance(tran.data, dict) else {}
            position = float(data.get("position", 0.0) or 0.0)
            start = float(data.get("start", 0.0) or 0.0)
            end = float(data.get("end", start) or start)
            duration = max(0.0, end - start)
            finish = position + duration
            if finish > furthest:
                furthest = finish
        return furthest

    def _is_view_right_aligned(self):
        timeline_w = self.scrollbar_position[2] or 0.0
        view_w = self.scrollbar_position[3] or 0.0
        if timeline_w <= view_w + 1e-6:
            return True
        right = self.scrollbar_position[1]
        return right >= 1.0 - 1e-4

    def _set_project_duration_override(self, duration):
        if duration is None:
            self._project_duration_override = None
        else:
            try:
                self._project_duration_override = max(0.0, float(duration))
            except (TypeError, ValueError):
                self._project_duration_override = None
        if self._project_duration_override is not None:
            # Keep the end at the viewport edge. Once scrolling reaches time
            # zero, adjust zoom continuously instead of detaching the handle.
            view_w = self.width() - self.track_name_width - self.scroll_bar_thickness
            tick_pixels = float(get_app().project.get("tick_pixels") or 100.0)
            initial_zoom = self._project_resize_initial_zoom
            if view_w > 0 and self._project_resize_keep_right:
                fit_zoom = self._project_duration_override * tick_pixels / view_w
                self.zoom_factor = self._clamp_zoom_factor(min(initial_zoom, fit_zoom))
        self.geometry.mark_dirty()
        self.geometry.ensure()
        slider = getattr(self.win, "sliderZoomWidget", None)
        if slider:
            slider.setZoomFactor(self.zoom_factor, emit=False)
            slider.update_scrollbars(list(self.scrollbar_position))
            slider.changed(None)
        self.update()

    def _content_height_hint(self):
        """Estimate content height for size hint calculations."""
        self.geometry.ensure()
        ctx = getattr(self.geometry, "_view_context", {}) or {}
        content = ctx.get("content_h")
        if content is None:
            tracks = getattr(self.geometry, "track_list", []) or []
            count = len(tracks) or 1
            base_height = float(self.track_height or self.vertical_factor or 0.0)
            gap = float(self.track_gap or 0.0)
            margin = float(self.track_margin_top or 0.0)
            content = margin + count * base_height
            if count > 1:
                content += (count - 1) * gap
        try:
            return max(0.0, float(content))
        except (TypeError, ValueError):
            return 0.0

    def _size_hint_height(self):
        ruler = max(0.0, float(self.ruler_height or 0.0))
        bar = max(0.0, float(self.scroll_bar_thickness or 0.0))
        return int(round(self._content_height_hint() + ruler + bar))

    def sizeHint(self):
        self.geometry.ensure()
        ctx = getattr(self.geometry, "_view_context", {}) or {}
        timeline_w = max(
            float(ctx.get("timeline_w") or 0.0),
            float(ctx.get("view_w") or 0.0),
        )
        width = max(
            float(self.width() or 0.0),
            timeline_w + float(self.track_name_width or 0.0) + float(self.scroll_bar_thickness or 0.0),
        )
        return QSize(int(round(width)), self._size_hint_height())

    def minimumSizeHint(self):
        min_w = float(self.track_name_width or 0.0) + float(self.scroll_bar_thickness or 0.0)
        base_h = float(self.ruler_height or 0.0) + float(self.scroll_bar_thickness or 0.0)
        track_h = max(0.0, float(self.track_height or 0.0))
        min_h = max(100.0, base_h + track_h)
        return QSize(int(round(max(min_w, 1.0))), int(round(min_h)))

    def _apply_external_zoom(self, zoom_factor):
        """Apply zoom requests from the ZoomSlider without feedback."""
        slider = getattr(self.win, "sliderZoomWidget", None)
        syncing_slider = bool(slider and getattr(slider, "_syncing_backend", False))
        if slider:
            span = tuple(slider.scrollbar_position[:2])
            if span[1] > span[0]:
                left = max(0.0, min(span[0], 1.0))
                right = max(left, min(span[1], 1.0))
                self._external_zoom_span = (left, right)
                if syncing_slider:
                    self.is_auto_center = False
            else:
                self._external_zoom_span = None
        else:
            self._external_zoom_span = None

        self.setZoomFactor(zoom_factor, emit=False)
        # setZoomFactor owns the effective scale and viewport dimensions. The
        # requested factor can exceed its limits; never overwrite them with it.

    def setSnappingMode(self, enable):
        """Enable or disable snapping mode."""
        self.enable_snapping = bool(enable)

    def setRazorMode(self, enable):
        """Enable or disable razor tool mode."""
        self.enable_razor = bool(enable)
        if self.enable_razor:
            self.cursors["razor"] = self._load_razor_cursor()
            self.setFocus(Qt.OtherFocusReason)
            self._razor_timer.start()
        else:
            self._razor_timer.stop()
            self._clear_razor_hover()
        if self._fixed_cursor is not None:
            return
        pos = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(pos):
            self._updateCursor(pos)
        elif not self.enable_razor:
            self.unsetCursor()

    def setTimingMode(self, enable):
        """Enable or disable timing (retime) mode."""
        self.enable_timing = bool(enable)
        if self.enable_timing:
            self._snap_keyframe_seconds = []

    def _fix_cursor(self, cursor):
        self._fixed_cursor = cursor
        if not self.hover_feedback.holding_menu_press():
            self.hover_feedback.clear()
        self.setCursor(cursor)

    def _release_cursor(self):
        self._fixed_cursor = None

    def _load_razor_cursor(self):
        """Use the same scissors artwork as the Razor toolbar action."""
        action = getattr(getattr(get_app(), "window", None), "actionRazorTool", None)
        icon = action.icon() if action else QIcon()
        if icon.isNull():
            icon = QIcon(os.path.join(PATH, "themes/cosmic/images/tool-razor.svg"))
        scale = max(1.0, self.devicePixelRatioF())
        pixmap = icon.pixmap(round(24 * scale), round(24 * scale))
        if pixmap.isNull():
            return QCursor(Qt.CrossCursor)
        pixmap.setDevicePixelRatio(scale)
        return QCursor(pixmap, 7, 4)

    def _snap_time(self, seconds):
        """Snap a time in seconds to the nearest frame boundary."""
        return round(seconds * self.fps_float) / self.fps_float

    def _seconds_from_x(self, x_pos):
        """Convert an x position in widget coordinates to timeline seconds."""
        pps = float(self.pixels_per_second or 0.0)
        if pps <= 0.0:
            return 0.0
        offset_px = getattr(self, "h_scroll_offset", 0.0)
        seconds = (x_pos - self.track_name_width + offset_px) / pps
        return max(0.0, seconds)

    def _playhead_time_panel_rect(self):
        """Return the header rectangle containing the painted playhead time."""
        return QRectF(0, 0, self.track_name_width, self.ruler_height)

    def _update_playhead_time_editor_geometry(self):
        editor = getattr(self, "playhead_time_editor", None)
        if not editor:
            return
        rect = self._playhead_time_panel_rect()
        editor.setGeometry(
            int(rect.x()),
            int(rect.y()),
            max(0, int(rect.width())),
            max(0, int(rect.height())),
        )

    def _update_playhead_time_editor_theme(self):
        editor = getattr(self, "playhead_time_editor", None)
        ruler = getattr(self, "ruler_painter", None)
        if not editor or not ruler:
            return
        editor.apply_timeline_theme(
            self.theme,
            ruler.play_font,
            self.theme.ruler_time_pad_left,
            self.theme.ruler_time_pad_top,
        )

    def _sync_playhead_time_editor_context(self):
        editor = getattr(self, "playhead_time_editor", None)
        if not editor:
            return
        fps = get_app().project.get("fps")
        editor.set_context(
            fps.get("num", 30),
            fps.get("den", 1),
            self.current_frame,
        )

    def _start_playhead_time_edit(self):
        editor = getattr(self, "playhead_time_editor", None)
        if not editor:
            return False
        self._sync_playhead_time_editor_context()
        self._update_playhead_time_editor_geometry()
        self._update_playhead_time_editor_theme()
        editor.set_current_frame_text(self.current_frame)
        editor.show()
        editor.raise_()
        editor.setFocus(Qt.MouseFocusReason)
        editor.selectAll()
        return True

    def _commit_playhead_time_edit(self, frame, start_preroll=True, force=True):
        frame = max(1, int(frame or 1))
        if frame != self.current_frame:
            self.current_frame = frame
            self.update()
        self._emit_playhead_seek(
            frame,
            start_preroll=bool(start_preroll),
            force=bool(force),
        )
        self.centerOnPlayhead()
        editor = getattr(self, "playhead_time_editor", None)
        if editor and force:
            editor.hide()

    def _cancel_playhead_time_edit(self):
        editor = getattr(self, "playhead_time_editor", None)
        if editor:
            editor.hide()
            editor.clearFocus()
        self.update()

    def run_js(self, code, callback=None, retries=0):
        """Compatibility placeholder for legacy timeline integration hooks."""

    def apply_theme(self, theme=None):
        """Apply a TimelineTheme instance to this widget."""
        if not isinstance(theme, TimelineTheme):
            # ThemeChangedSignal passes the Qt theme instance — just refresh painters.
            self._theme_changed()
            return

        self._base_theme = theme
        theme = theme.with_track_size(getattr(self, "track_size", "default"))
        self.theme = theme

        old = (self.track_height, self.track_name_width, self.ruler_height,
               self.track_gap, self.track_margin_top)

        self.keyframe_panel_row_height = theme.keyframe_panel_row_height
        self.keyframe_panel_row_spacing = theme.keyframe_panel_row_spacing
        self.keyframe_panel_padding = theme.keyframe_panel_padding
        self.track_height         = theme.track.height
        self.track_name_width     = theme.track.name_width
        self.track_gap            = theme.track.gap
        self.track_margin_top     = theme.track.margin_top if theme.track.margin_top >= 0 else theme.track.gap
        self.ruler_height         = theme.ruler.height
        self.scroll_bar_thickness = theme.scrollbar_width

        if old != (self.track_height, self.track_name_width, self.ruler_height,
                   self.track_gap, self.track_margin_top):
            self.changed(None)
        self._theme_changed()

    def _theme_changed(self):
        for p in (
            self.bg_painter,
            self.ruler_painter,
            self.track_painter,
            self.playback_cache_painter,
            self.clip_painter,
            self.transition_painter,
            self.marker_painter,
            self.playhead_painter,
            self.keyframe_painter,
            self.keyframe_panel_painter,
            self.selection_painter,
            self.scrollbar_painter,
        ):
            p.update_theme()
        self.geometry.mark_dirty()
        self._keyframes_dirty = True
        self._update_playhead_time_editor_theme()
        self._update_playhead_time_editor_geometry()
        self.update()

    def setup_js_data(self):
        """Compatibility placeholder for legacy timeline integration hooks."""

    def get_html(self):
        """Compatibility placeholder for legacy timeline integration hooks."""

    # This method is invoked by the UpdateManager each time a change happens (i.e UpdateInterface)
    def changed(self, action):
        # Ignore changes that don't affect this
        if action and len(action.key) >= 1 and action.key[0].lower() in ["files", "history", "profile"]:
            return

        if action and action.type == "update" and is_keyframe_patch(action.values):
            # Preview transforms remain immediate; visual feedback is coalesced.
            self._live_transform_pending = True
            timer = getattr(self, "_live_transform_timer", None)
            if timer is None:
                timer = self._live_transform_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(lambda: TimelineWidgetBase.refresh_live_transform(self))
            if not timer.isActive():
                timer.start(250)
            return

        self._live_transform_pending = False
        timer = getattr(self, "_live_transform_timer", None)
        if timer is not None:
            timer.stop()

        fps_info = get_app().project.get("fps")
        self.fps_float = float(fps_info.get("num", 24)) / float(fps_info.get("den", 1) or 1)

        # Invalidate caches and geometry
        win = getattr(self, "win", None)
        if getattr(win, "_trim_refresh_pending", False):
            # Keep thumbnail/fallback caches during trim commit to avoid a blank flicker
            # while new thumbnails are still being generated.
            self.clip_painter.clear_render_cache(drop_preview=False)
        else:
            self.clip_painter.clear_render_cache()
        self.transition_painter.clear_cache()
        self.geometry.mark_dirty()

        # Some trim/retime commits intentionally leave preview overrides alive
        # for exactly one backend-driven refresh. This avoids rebuilding
        # keyframes/geometry against committed data while stale preview state is
        # still being torn down.
        drag_refresh = action is None and bool(getattr(self, "dragging_items", ()))
        trim_refresh = action is None and bool(getattr(self, "_resize_items", ()))
        preserve_overrides = (
            getattr(self, "_preserve_overrides_once", False)
            or getattr(self, "_preserve_overrides_during_batch", False)
            or drag_refresh or trim_refresh
        )
        if preserve_overrides:
            if getattr(self, "_preserve_overrides_once", False):
                self._preserve_overrides_once = False
        else:
            self._pending_clip_overrides.clear()
            self._pending_transition_overrides.clear()

        if action and action.type == "load":
            self._fx_return_rows.clear()
        effects_tray = getattr(self, "_effects_tray", None)
        if effects_tray:
            if action and action.type == "load":
                effects_tray.close()
            else:
                effects_tray.refresh()

        # Skip panel property rebuild during an active keyframe drag
        # to prevent stale point references.
        if not self._dragging_panel_keyframes and not self._dragging_keyframe and not drag_refresh:
            self._update_track_panel_properties()
        self.geometry.ensure()
        self._keyframes_dirty = True
        self._snap_keyframe_seconds = []

        # Mirror some attributes for compatibility
        self.track_list = self.geometry.track_list

        # Schedule repaint unless updates are currently suspended
        if self._suspend_changed_update <= 0:
            self.update()

    def refresh_live_transform(self):
        if not getattr(self, "_live_transform_pending", False):
            return
        self._live_transform_pending = False
        # Build only screen-distinguishable glyphs during the gesture. Release
        # restores the full marker data used for precise keyframe editing.
        self._live_transform_drawing = True
        try:
            self._refresh_keyframe_markers()
        finally:
            self._live_transform_drawing = False
        self.update()

    def finish_live_transform(self):
        if getattr(self, "_live_transform_pending", False):
            self._live_transform_pending = False
            TimelineWidgetBase.changed(self, None)

    def paintEvent(self, event, *args):
        """Custom paint routine for the timeline widget."""
        if self._in_paint_event:
            log.warning("TimelineWidgetBase paintEvent skipped due to re-entrancy")
            event.accept()
            self._repaint_after_paint = True
            return

        self._in_paint_event = True
        painter = QPainter(self)
        try:
            event.accept()
            painter.setRenderHints(
                QPainter.Antialiasing |
                QPainter.SmoothPixmapTransform |
                QPainter.TextAntialiasing,
                True,
            )

            if not getattr(self, "snapshot_mode", False) and not getattr(get_app().window, "timeline", None):
                return

            # Skip panel property rebuild during an active keyframe drag
            # to prevent stale point references (the drag writes
            # pending_seconds directly to the cached point dicts).
            if not self._dragging_panel_keyframes and not self._dragging_keyframe and not self.dragging_items:
                signature = self._panel_current_signature()
                if signature != self._panel_refresh_signature:
                    self._panel_refresh_signature = signature
                    if self._update_track_panel_properties():
                        self.geometry.mark_dirty()

            self.geometry.ensure()
            self._ensure_keyframe_markers()
            self._apply_panel_drag_marker_override()
            self._apply_keyframe_drag_panel_override()

            self.bg_painter.paint(painter, event.rect())
            self.track_painter.paint_background(painter)
            self.keyframe_panel_painter.paint(painter, mode="underlay")
            self.clip_painter.paint(painter)
            self.transition_painter.paint(painter)
            self._paint_drag_preview(painter)
            self.track_painter.paint_names(painter)
            effects_tray = getattr(self, "_effects_tray", None)
            if effects_tray:
                effects_tray.paint(painter)
            self.keyframe_painter.paint(painter)
            self.keyframe_panel_painter.paint(painter, mode="overlay")
            self.track_painter.paint_divider(painter)
            self.hover_feedback.paint(painter)
            self.selection_painter.paint(painter)
            self.ruler_painter.paint(painter)
            self.playback_cache_painter.paint(painter)
            self.marker_painter.paint(painter)
            self.playhead_painter.paint(painter)
            self.ruler_painter.paint_overlay(painter)
            self._paint_razor(painter)
            self.scrollbar_painter.paint(painter)
        finally:
            if painter.isActive():
                painter.end()
            self._in_paint_event = False
            if self._repaint_after_paint:
                self._repaint_after_paint = False
                QTimer.singleShot(0, self.update)

    def _paint_drag_preview(self, painter):
        """Paint transient drag previews without inserting real timeline items."""
        if not self._drag_preview_items:
            return
        area = QRectF(
            self.track_name_width,
            self.ruler_height,
            self.width() - self.track_name_width - self.scroll_bar_thickness,
            self.height() - self.ruler_height - self.scroll_bar_thickness,
        )
        if area.width() <= 0.0 or area.height() <= 0.0:
            return

        painter.save()
        painter.setClipRect(area)
        for entry in self._drag_preview_items:
            rect = self._preview_item_rect(entry)
            if rect.isNull() or rect.width() <= 0.0 or rect.height() <= 0.0:
                continue
            model = self._preview_entry_model(entry)
            if not model:
                continue
            if entry.get("type") == "transition":
                result = self.transition_painter._transition_pixmap(rect, rect)
                if not result:
                    continue
                pix, includes_start, includes_end = result
                if pix:
                    painter.save()
                    painter.setOpacity(self.transition_painter.DEFAULT_OPACITY)
                    painter.drawPixmap(rect.topLeft(), pix)
                    painter.restore()
                self.transition_painter._stroke_visible_border(
                    painter,
                    rect,
                    self.transition_painter.pen,
                    includes_start=includes_start,
                    includes_end=includes_end,
                )
                self.transition_painter._draw_item_header(
                    painter, model, rect, area, register_hits=False,
                )
            else:
                self.clip_painter._draw_clip(
                    painter,
                    rect,
                    rect,
                    model,
                    self.clip_painter.clip_pen,
                    False,
                )
                self.clip_painter._draw_item_header(
                    painter, model, rect, area, register_hits=False,
                )
        painter.restore()

    def _preview_entry_model(self, entry):
        """Build and cache an in-memory preview model used by painters."""
        if not isinstance(entry, dict):
            return None
        position = max(0.0, float(entry.get("position", 0.0) or 0.0))
        duration = max(0.0, float(entry.get("duration", 0.0) or 0.0))
        layer = entry.get("layer")
        cached = entry.get("model")
        if cached and hasattr(cached, "data") and isinstance(cached.data, dict):
            cached.data["position"] = position
            cached.data["layer"] = layer
            cached.data["end"] = duration
            cached.data["duration"] = duration
            return cached

        item_type = entry.get("type")
        source_id = entry.get("source_id")

        if item_type == "transition":
            data = {
                "id": f"preview-transition-{source_id}",
                "layer": layer,
                "position": position,
                "start": 0.0,
                "end": duration,
                "reader": {"path": str(source_id or "")},
            }
            model = SimpleNamespace(id=data["id"], data=data)
            entry["model"] = model
            return model

        file_obj = File.get(id=source_id)
        file_data = file_obj.data if file_obj and isinstance(file_obj.data, dict) else {}
        title = file_data.get("name") if isinstance(file_data, dict) else None
        if not title and isinstance(file_data, dict):
            path = file_data.get("path")
            if isinstance(path, str):
                title = path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        data = {
            "id": f"preview-clip-{source_id}",
            "file_id": source_id,
            "title": title or "Clip",
            "layer": layer,
            "position": position,
            "start": 0.0,
            "end": duration,
            "duration": duration,
            "effects": [],
        }
        if isinstance(file_data, dict):
            data["reader"] = file_data
        model = SimpleNamespace(id=data["id"], data=data)
        entry["model"] = model
        return model

    def closeEvent(self, event):
        """Ensure background threads stop when the widget closes."""
        if self.thumbnail_manager:
            self.thumbnail_manager.shutdown()
        super().closeEvent(event)

    def update_playback_cache(self, cache_dict):
        """Update cached playback ranges used for rendering."""

        if not isinstance(cache_dict, dict):
            if self._playback_cache_ranges:
                self._playback_cache_ranges = []
                self.update()
            return

        ranges_data = cache_dict.get("ranges")
        if not isinstance(ranges_data, list):
            if self._playback_cache_ranges:
                self._playback_cache_ranges = []
                self.update()
            return

        def _to_float(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        fps_val = None
        fps_raw = cache_dict.get("fps")
        if isinstance(fps_raw, dict):
            num = _to_float(fps_raw.get("num"))
            den = _to_float(fps_raw.get("den"))
            if num and den:
                try:
                    fps_val = num / den
                except ZeroDivisionError:
                    fps_val = None
        else:
            fps_val = _to_float(fps_raw)
        if not fps_val or fps_val <= 0.0:
            local_fps = _to_float(getattr(self, "fps_float", None))
            fps_val = local_fps if local_fps and local_fps > 0.0 else None

        new_ranges = []
        for entry in ranges_data:
            start_sec = end_sec = None
            if isinstance(entry, dict):
                start_sec = _to_float(entry.get("start_seconds"))
                end_sec = _to_float(entry.get("end_seconds"))
                if start_sec is None or end_sec is None:
                    start_frames = _to_float(entry.get("start"))
                    end_frames = _to_float(entry.get("end"))
                    if (
                        fps_val
                        and start_frames is not None
                        and end_frames is not None
                    ):
                        start_sec = start_frames / fps_val
                        end_sec = end_frames / fps_val
            elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                start_sec = _to_float(entry[0])
                end_sec = _to_float(entry[1])

            if start_sec is None or end_sec is None:
                continue
            if end_sec <= start_sec:
                continue
            new_ranges.append((max(0.0, start_sec), max(0.0, end_sec)))

        if not new_ranges and not self._playback_cache_ranges:
            return

        new_ranges.sort(key=lambda item: item[0])
        old_ranges = self._playback_cache_ranges or []
        changed = len(new_ranges) != len(old_ranges)
        if not changed:
            for (new_start, new_end), (old_start, old_end) in zip(new_ranges, old_ranges):
                if (
                    abs(new_start - old_start) > 1e-3
                    or abs(new_end - old_end) > 1e-3
                ):
                    changed = True
                    break

        if changed:
            self._playback_cache_ranges = new_ranges
            self.update()

    def dragEnterEvent(self, event):
        self._drag_payload = None
        mime = event.mimeData()
        mime_html = mime.html()

        if mime_html:
            if mime_html in ("clip", "transition"):
                try:
                    ids = json.loads(mime.text())
                except Exception:
                    ids = []
                if not isinstance(ids, list):
                    ids = [ids]
                self._drag_payload = {"type": mime_html, "ids": ids}
                self.item_type = mime_html
                self.new_item = True
                event.accept()
                return
            if mime_html == "effect":
                self._drag_payload = None
                self._ensure_drag_payload_from_event(event)
                event.accept()
                return

        if mime.hasUrls():
            urls = mime.urls()
            payload = self._preimport_os_drop_urls(urls)
            if payload:
                self._drag_payload = payload
                self.item_type = payload.get("type")
                self.new_item = True
                event.accept()
                return
            event.accept()
            self.new_item = True
            self.item_type = "os_drop"
            self._drag_payload = {"type": "os_drop", "urls": urls}
            return

        event.ignore()

    def dragMoveEvent(self, event):
        event.accept()
        payload = self._ensure_drag_payload_from_event(event)

        if payload and payload.get("type") in {"clip", "transition"}:
            coords = self._event_seconds_track(event)
            if coords is None:
                self._reset_drag_preview()
                return
            pos_seconds, track_num, _ = coords
            if not self._ensure_drag_preview(pos_seconds, track_num):
                return
            self._update_drag_preview_position(pos_seconds, track_num)
        else:
            if payload and payload.get("type") == "effect":
                panel = getattr(self, "_effects_tray", None)
                if panel:
                    panel.preview_drop(_event_posf(event), (payload.get("names") or [None])[0])
                return
            if payload and payload.get("type") == "os_drop":
                return
            self._reset_drag_preview()

    def dropEvent(self, event):
        event.accept()

        if self._drag_preview_items:
            # A quick drop can arrive before another drag-move after cold work.
            # Commit the final event coordinates, never the stale preview location.
            coords = self._event_seconds_track(event)
            if coords is None:
                event.ignore()
                self._reset_drag_preview()
                return
            self._update_drag_preview_position(coords[0], coords[1])
            self._finalize_drag_preview()
            return

        file_ids = []
        effect_names = []
        os_drop_tid = None
        mime = event.mimeData()
        mime_html = mime.html()
        if mime_html == "clip":
            try:
                ids = json.loads(mime.text())
            except Exception:
                ids = []
            if not isinstance(ids, list):
                ids = [ids]
            file_ids.extend(ids)
        elif mime_html == "transition":
            try:
                ids = json.loads(mime.text())
            except Exception:
                ids = []
            if not isinstance(ids, list):
                ids = [ids]
            file_ids.extend(ids)
        elif mime_html == "effect":
            try:
                names = json.loads(mime.text())
            except Exception:
                names = []
            if not isinstance(names, list):
                names = [names]
            effect_names.extend(names)
        elif mime.hasUrls():
            payload = self._drag_payload or {}
            if (
                payload.get("type") == "clip"
                and payload.get("source") == "os_drop"
                and payload.get("ids")
            ):
                file_ids.extend(payload.get("ids") or [])
                os_drop_tid = payload.get("transaction_id")
                mime_html = "clip"
            else:
                urls = mime.urls()
                # Wrap file import + clip creation + auto-transitions in a single
                # transaction so a single Undo reverts everything.
                os_drop_tid = str(uuid.uuid4())
                self.win.files_model.process_urls(
                    urls, import_quietly=True, prevent_image_seq=True,
                    transaction_id=os_drop_tid,
                )
                # process_urls preserves our transaction when given a transaction_id
                for uri in urls:
                    for f in File.filter(path=uri.toLocalFile()):
                        file_ids.append(f.id)

        if not file_ids and not effect_names:
            if os_drop_tid:
                get_app().updates.transaction_id = None
            self._reset_drag_preview()
            return

        effects_tray = getattr(self, "_effects_tray", None)
        if effect_names and effects_tray and effects_tray.drop(_event_posf(event), effect_names[0]):
            self._reset_drag_preview()
            return

        coords = self._event_seconds_track(event)
        if coords is None:
            if os_drop_tid:
                get_app().updates.transaction_id = None
            event.ignore()
            self._reset_drag_preview()
            return
        pos_seconds, track_num, _ = coords
        track_num = self._nearest_unlocked_track_number(track_num)
        if track_num is None:
            if os_drop_tid:
                get_app().updates.transaction_id = None
            self._reset_drag_preview()
            return
        pos = QPointF(pos_seconds, 0)

        if effect_names:
            self._apply_effect_drop(
                effect_names,
                pos_seconds,
                track_num,
                drop_pos=_event_posf(event),
            )
            self._reset_drag_preview()
            return

        for idx, fid in enumerate(file_ids):
            ignore_refresh = idx < len(file_ids) - 1
            if mime_html == "transition":
                item = self.addTransition(
                    fid,
                    pos,
                    track_num,
                    ignore_refresh=ignore_refresh,
                    call_manual_move=False,
                )
                if item:
                    pos.setX(pos.x() + (item.get("end", 0.0) - item.get("start", 0.0)))
            else:
                auto_transition = len(file_ids) == 1
                clip = self.addClip(
                    fid,
                    pos,
                    track_num,
                    ignore_refresh=ignore_refresh,
                    call_manual_move=False,
                    auto_transition=auto_transition,
                )
                if clip:
                    pos.setX(pos.x() + (clip.get("end", 0.0) - clip.get("start", 0.0)))

        # Close the OS-drop transaction (file import + clip + auto-transition)
        if os_drop_tid:
            get_app().updates.transaction_id = None

        # Auto-select newly added clips/transitions
        self._select_added_items("transition" if mime_html == "transition" else "clip")

        self._reset_drag_preview()

    def dragLeaveEvent(self, event):
        event.accept()
        panel = getattr(self, "_effects_tray", None)
        if panel:
            panel.preview_drop(None)
        self._reset_drag_preview()

    def _ensure_drag_payload_from_event(self, event):
        if self._drag_payload:
            return self._drag_payload
        mime = event.mimeData()
        mime_html = mime.html()
        if mime_html in {"clip", "transition"}:
            try:
                ids = json.loads(mime.text())
            except Exception:
                ids = []
            if not isinstance(ids, list):
                ids = [ids]
            self._drag_payload = {"type": mime_html, "ids": ids}
            self.item_type = mime_html
            self.new_item = True
        elif mime_html == "effect":
            try:
                names = json.loads(mime.text())
            except (TypeError, ValueError):
                names = []
            self._drag_payload = {"type": "effect", "names": names if isinstance(names, list) else [names]}
        elif mime.hasUrls():
            urls = mime.urls()
            payload = self._preimport_os_drop_urls(urls)
            if payload:
                self._drag_payload = payload
                self.item_type = payload.get("type")
                self.new_item = True
                return self._drag_payload
            self._drag_payload = {"type": "os_drop", "urls": mime.urls()}
        return self._drag_payload

    def _viewport_offsets(self):
        view_w = self.scrollbar_position[3] or 1.0
        timeline_w = self.scrollbar_position[2] or view_w
        left = self.scrollbar_position[0]
        h_offset = left * timeline_w
        max_scroll = max(0.0, timeline_w - view_w)
        if h_offset > max_scroll:
            h_offset = max_scroll

        view_h = self.v_scrollbar_position[3] or 1.0
        content_h = self.v_scrollbar_position[2] or view_h
        top = self.v_scrollbar_position[0]
        v_offset = top * content_h
        max_vscroll = max(0.0, content_h - view_h)
        if v_offset > max_vscroll:
            v_offset = max_vscroll
        return h_offset, v_offset

    def _event_seconds_track(self, event):
        self.geometry.ensure()
        pos = _event_posf(event)
        if pos.y() < self.ruler_height:
            return None
        contains_pos = pos.toPoint() if hasattr(pos, "toPoint") else pos
        if not self.rect().contains(contains_pos):
            return None
        if not self.track_list:
            return None
        pixels_per_second = float(self.pixels_per_second or 0.0)
        if pixels_per_second <= 0.0:
            return None
        h_offset = self._viewport_offsets()[0]
        pos_seconds = (pos.x() - self.track_name_width + h_offset) / pixels_per_second
        pos_seconds = max(0.0, pos_seconds)
        track_idx = self._track_index_at_viewport_y(
            pos.y(),
            prefer_clip_lane=True,
            snap_to_nearest=True,
        )
        if track_idx is None:
            return None
        track_idx = self._nearest_unlocked_track_index(track_idx)
        if track_idx is None:
            return None
        track_num = self.track_list[track_idx].data.get("number")
        return pos_seconds, track_num, track_idx

    def _track_index_at_viewport_y(self, y, *, prefer_clip_lane=True, snap_to_nearest=True):
        """Resolve a viewport Y coordinate to the closest track index."""
        self.geometry.ensure()
        if not self.track_list:
            return None

        lane_height = float(self.vertical_factor or 0.0)
        closest_idx = None
        closest_dist = None
        y_pos = float(y)

        for idx, (track_rect, _track, _name_rect) in enumerate(self.geometry.iter_tracks()):
            top = float(track_rect.y())
            height = float(track_rect.height())
            if prefer_clip_lane and lane_height > 0.0:
                height = min(height, lane_height)
            if height <= 0.0:
                continue
            bottom = top + height
            if top <= y_pos <= bottom:
                return idx
            center = top + (height / 2.0)
            dist = abs(y_pos - center)
            if closest_dist is None or dist < closest_dist:
                closest_dist = dist
                closest_idx = idx

        if snap_to_nearest:
            return closest_idx
        return None

    def _is_track_locked(self, track_num):
        normalized = self.normalize_track_number(track_num)
        for track in self.track_list:
            data = track.data if isinstance(track.data, dict) else {}
            if self.normalize_track_number(data.get("number")) == normalized:
                return bool(data.get("lock"))
        return False

    def _nearest_unlocked_track_index(self, preferred_idx):
        try:
            idx = int(preferred_idx)
        except (TypeError, ValueError):
            return None
        if idx < 0 or idx >= len(self.track_list):
            return None
        if not self._is_track_locked(self.track_list[idx].data.get("number")):
            return idx

        max_radius = len(self.track_list)
        for radius in range(1, max_radius + 1):
            up = idx - radius
            if up >= 0 and not self._is_track_locked(self.track_list[up].data.get("number")):
                return up
            down = idx + radius
            if down < len(self.track_list) and not self._is_track_locked(self.track_list[down].data.get("number")):
                return down
        return None

    def _nearest_unlocked_track_number(self, preferred_track_num):
        normalized = self.normalize_track_number(preferred_track_num)
        preferred_idx = None
        for idx, track in enumerate(self.track_list):
            data = track.data if isinstance(track.data, dict) else {}
            if self.normalize_track_number(data.get("number")) == normalized:
                preferred_idx = idx
                break
        if preferred_idx is None:
            preferred_idx = 0
        unlocked_idx = self._nearest_unlocked_track_index(preferred_idx)
        if unlocked_idx is None:
            return None
        data = self.track_list[unlocked_idx].data if isinstance(self.track_list[unlocked_idx].data, dict) else {}
        return data.get("number")

    def _selection_overlaps_locked_tracks(self, items):
        if not items:
            return False
        track_indices = []
        for item in items:
            data = item.data if hasattr(item, "data") and isinstance(item.data, dict) else {}
            layer = data.get("layer")
            normalized = self.normalize_track_number(layer)
            for idx, track in enumerate(self.track_list):
                track_num = self.normalize_track_number((track.data if isinstance(track.data, dict) else {}).get("number"))
                if track_num == normalized:
                    track_indices.append(idx)
                    break

        if not track_indices:
            return False
        top_idx = min(track_indices)
        bottom_idx = max(track_indices)
        for idx in range(top_idx, bottom_idx + 1):
            track = self.track_list[idx]
            data = track.data if isinstance(track.data, dict) else {}
            if bool(data.get("lock")):
                return True
        return False

    def _snap_new_item_start(self, seconds, duration):
        seconds = max(0.0, seconds)
        if not self.enable_snapping:
            return seconds
        self.geometry.ensure()
        pixels_per_second = float(self.pixels_per_second or 0.0)
        if pixels_per_second <= 0.0:
            return seconds

        left_px = self.track_name_width + seconds * pixels_per_second
        width_px = max(0.0, duration) * pixels_per_second

        original_bbox = getattr(self, "drag_bbox", QRectF())
        original_ignore = getattr(self, "_snap_ignore_ids", set())
        preview_bbox = QRectF(left_px, original_bbox.y(), width_px, original_bbox.height())
        if preview_bbox.height() <= 0.0:
            preview_bbox.setHeight(self.vertical_factor or 1.0)
        try:
            self._snap_ignore_ids = set()
            self.drag_bbox = preview_bbox
            delta = self.snap.snap_dx(0.0)
        finally:
            self._snap_ignore_ids = original_ignore
            self.drag_bbox = original_bbox

        snapped = seconds + float(delta)
        snapped = max(0.0, snapped)
        return self._snap_time(snapped)

    def _preview_clip_duration(self, file_id):
        """Return clip duration (seconds) used for drag preview sizing."""
        fps = float(self.fps_float or 0.0)
        if fps <= 0.0:
            fps = 24.0
        frame_sec = 1.0 / fps

        file_obj = File.get(id=file_id)
        if not file_obj:
            return frame_sec
        data = file_obj.data if isinstance(file_obj.data, dict) else {}
        reader = data if isinstance(data, dict) else {}
        start_value = data.get("start", 0.0)
        try:
            start_sec = float(start_value)
        except (TypeError, ValueError):
            start_sec = 0.0
        start_sec = self._snap_time(start_sec)

        duration_value = data.get("duration")
        if duration_value is None:
            duration_value = reader.get("duration")
        try:
            duration_sec = float(duration_value or 0.0)
        except (TypeError, ValueError):
            duration_sec = 0.0

        default_img_len = get_app().get_settings().get("default-image-length") or 10.0
        if is_single_image_media(reader):
            duration_sec = float(default_img_len)

        end_override = data.get("end")
        if end_override is not None:
            try:
                end_sec = float(end_override)
            except (TypeError, ValueError):
                end_sec = start_sec
            end_sec = self._snap_time(end_sec)
            duration_sec = max(0.0, end_sec - start_sec)
        else:
            if duration_sec <= 0.0:
                duration_sec = frame_sec
            duration_sec = max(frame_sec, self._snap_time(duration_sec))
        return max(frame_sec, duration_sec)

    def _preview_transition_duration(self):
        fps = float(self.fps_float or 0.0)
        if fps <= 0.0:
            fps = 24.0
        duration = get_app().get_settings().get("default-transition-length")
        try:
            duration = float(duration or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0.0:
            duration = 1.0 / fps
        return max(1.0 / fps, self._snap_time(duration))

    def _preview_item_rect(self, entry):
        if not isinstance(entry, dict):
            return QRectF()
        pps = float(self.pixels_per_second or 0.0)
        if pps <= 0.0:
            return QRectF()
        position = float(entry.get("position", 0.0) or 0.0)
        duration = max(0.0, float(entry.get("duration", 0.0) or 0.0))
        layer = entry.get("layer")
        layer_norm = self.normalize_track_number(layer)
        track_rect = QRectF()
        self.geometry.ensure()
        for rect, track, _name_rect in self.geometry.iter_tracks():
            track_num = self.normalize_track_number((track.data if isinstance(track.data, dict) else {}).get("number"))
            if track_num == layer_norm:
                track_rect = QRectF(rect)
                break
        if track_rect.isNull():
            return QRectF()
        h_offset = self._viewport_offsets()[0]
        x = self.track_name_width + (position * pps) - h_offset
        width = max(1.0, duration * pps)
        return QRectF(
            x,
            track_rect.y(),
            width,
            max(1.0, float(self.vertical_factor or 1.0)),
        )

    def _ensure_drag_preview(self, pos_seconds, track_num):
        if self._drag_preview_items:
            return True
        payload = self._drag_payload or {}
        ids = payload.get("ids")
        if not ids:
            return False
        if not isinstance(getattr(self, "item_ids", None), list):
            self.item_ids = []
        self.item_ids.clear()
        if track_num is None:
            return False
        track_num = self._nearest_unlocked_track_number(track_num)
        if track_num is None:
            return False
        self._set_drag_preview_thumbnail_suspension(True)
        preview_items = []
        current_start = pos_seconds
        preview_type = payload.get("type")
        if preview_type not in {"clip", "transition"}:
            self._set_drag_preview_thumbnail_suspension(False)
            return False
        for source_id in ids:
            if preview_type == "transition":
                duration = self._preview_transition_duration()
            else:
                duration = self._preview_clip_duration(source_id)
            offset = current_start - pos_seconds
            preview_items.append({
                "type": preview_type,
                "source_id": source_id,
                "offset": offset,
                "duration": duration,
                "position": current_start,
                "layer": track_num,
            })
            current_start += duration

        if not preview_items:
            self._set_drag_preview_thumbnail_suspension(False)
            return False

        self._drag_preview_items = preview_items
        self.drag_bbox = self._compute_preview_bbox()
        self.update()
        return True

    def _update_drag_preview_position(self, pos_seconds, track_num):
        if not self._drag_preview_items:
            return
        track_num = self._nearest_unlocked_track_number(track_num)
        if track_num is None:
            return
        min_offset = min(entry.get("offset", 0.0) for entry in self._drag_preview_items)
        max_end = max(
            entry.get("offset", 0.0) + entry.get("duration", 0.0)
            for entry in self._drag_preview_items
        )
        group_duration = max(0.0, max_end - min_offset)
        snapped_start = self._snap_new_item_start(pos_seconds, group_duration)
        for entry in self._drag_preview_items:
            new_pos = max(0.0, snapped_start + entry.get("offset", 0.0))
            entry["position"] = new_pos
            entry["layer"] = track_num
        self.drag_bbox = self._compute_preview_bbox()
        self._keyframes_dirty = True
        self.update()

    def _compute_preview_bbox(self):
        if not self._drag_preview_items:
            return QRectF()
        rects = []
        for entry in self._drag_preview_items:
            rect = self._preview_item_rect(entry)
            if not rect.isNull():
                rects.append(rect)
        if not rects:
            return QRectF()
        bbox = QRectF(rects[0])
        for rect in rects[1:]:
            bbox = bbox.united(rect)
        return bbox

    def _select_added_items(self, item_type):
        """Auto-select items just added via drag-and-drop."""
        if not getattr(self, "item_ids", None):
            return
        for idx, item_id in enumerate(self.item_ids):
            self.win.addSelection(str(item_id), item_type, clear_existing=(idx == 0))
        # A timeline drop should leave timeline items as the sole active selection,
        # so Delete removes the new clip/transition and not project files.
        files_model = getattr(self.win, "files_model", None)
        if files_model:
            files_model.selection_model.clearSelection()
            files_model.list_selection_model.clearSelection()
        self.setFocus(Qt.OtherFocusReason)
        # Geometry was already rebuilt by changed() before the selection was
        # set, so mark it dirty so the next repaint reflects the new state.
        self.geometry.mark_dirty()

    def _invalidate_drag_preview_cache(self):
        """Drop cached thumbnail/render state for transient drag preview clips."""
        clip_painter = getattr(self, "clip_painter", None)
        if not clip_painter:
            return
        for entry in self._drag_preview_items or []:
            if not isinstance(entry, dict) or entry.get("type") != "clip":
                continue
            model = entry.get("model")
            clip_id = str(getattr(model, "id", "") or "")
            if not clip_id:
                source_id = entry.get("source_id")
                clip_id = f"preview-clip-{source_id}" if source_id is not None else ""
            if clip_id:
                clip_painter.invalidate_clip_thumbnails(clip_id)

    def _reset_drag_preview(self):
        self._invalidate_drag_preview_cache()
        self._set_drag_preview_thumbnail_suspension(False)
        self._drag_preview_items = []
        self._drag_payload = None
        if hasattr(self, "item_ids"):
            self.item_ids = []
        self.new_item = False
        self.item_type = None
        self.drag_bbox = QRectF()
        self.update()

    def _finalize_drag_preview(self):
        total = len(self._drag_preview_items)
        if not total:
            self._reset_drag_preview()
            return
        payload = self._drag_payload or {}
        drag_transaction_id = payload.get("transaction_id")
        if drag_transaction_id:
            get_app().updates.transaction_id = drag_transaction_id
        committed_any = False
        try:
            for idx, entry in enumerate(self._drag_preview_items):
                source_id = entry.get("source_id")
                if source_id is None:
                    continue
                track_num = self.normalize_track_number(entry.get("layer"))
                if track_num is None:
                    continue
                position = max(0.0, float(entry.get("position", 0.0) or 0.0))
                ignore_refresh = idx < total - 1
                if entry.get("type") == "transition":
                    transition = self.addTransition(
                        source_id,
                        QPointF(position, 0),
                        track_num,
                        ignore_refresh=ignore_refresh,
                        call_manual_move=False,
                    )
                    if transition is None:
                        log.warning("Deferred transition drop failed for path: %s", source_id)
                        continue
                    committed_any = True
                else:
                    auto_transition = total == 1
                    clip = self.addClip(
                        source_id,
                        QPointF(position, 0),
                        track_num,
                        ignore_refresh=ignore_refresh,
                        call_manual_move=False,
                        auto_transition=auto_transition,
                    )
                    if clip is not None:
                        committed_any = True
        finally:
            if drag_transaction_id:
                get_app().updates.transaction_id = None

        # Auto-select newly added clips/transitions
        preview_type = "clip"
        if self._drag_preview_items and self._drag_preview_items[0].get("type") == "transition":
            preview_type = "transition"
        self._select_added_items(preview_type)

        self._update_project_duration()
        self._invalidate_drag_preview_cache()
        self._drag_preview_items = []
        self._drag_payload = None
        self._set_drag_preview_thumbnail_suspension(False)
        if hasattr(self, "item_ids"):
            self.item_ids = []
        self.new_item = False
        self.item_type = None
        if committed_any:
            self.changed(None)
        self.update()

    def _preimport_os_drop_urls(self, urls):
        """Pre-import OS-dropped files so timeline drag preview can render clip shapes."""
        local_file_urls = []
        for uri in urls or []:
            if not uri.isLocalFile():
                return None
            local_path = uri.toLocalFile()
            if not local_path or not os.path.isfile(local_path):
                return None
            local_file_urls.append(uri)
        if not local_file_urls:
            return None

        os_drop_tid = str(uuid.uuid4())
        self.win.files_model.process_urls(
            local_file_urls,
            import_quietly=True,
            prevent_image_seq=True,
            transaction_id=os_drop_tid,
        )
        # The caller-provided transaction remains active; close it now and
        # reopen only when committing clip creation on drop.
        get_app().updates.transaction_id = None

        file_ids = []
        for uri in local_file_urls:
            for f in File.filter(path=uri.toLocalFile()):
                file_ids.append(f.id)
        if not file_ids:
            return None

        return {
            "type": "clip",
            "ids": file_ids,
            "source": "os_drop",
            "urls": local_file_urls,
            "transaction_id": os_drop_tid,
        }



    def capture_properties_layout_anchor(self, global_pos=None):
        """Remember a timeline time at its screen X before a dock changes layout."""
        pps = float(getattr(self, "pixels_per_second", 0.0) or 0.0)
        if pps <= 0.0:
            return None
        origin_x = self.mapToGlobal(QPointF(0, 0).toPoint()).x()
        if global_pos is not None:
            local_x = float(global_pos.x() - origin_x)
            seconds = max(0.0, (local_x - self.track_name_width + self.h_scroll_offset) / pps)
            global_x = float(global_pos.x())
        else:
            seconds = max(0.0, (self.current_frame - 1) / float(self.fps_float or 24.0))
            local_x = self.track_name_width + seconds * pps - self.h_scroll_offset
            local_x = max(float(self.track_name_width), min(local_x, self.width() - self.scroll_bar_thickness))
            global_x = origin_x + local_x
        return seconds, global_x

    def begin_properties_layout_change(self, anchor=None):
        """Hold the anchor through Qt's immediate and deferred dock layout passes."""
        if anchor is not None or getattr(self, "_properties_layout_anchor", None) is None:
            self._properties_layout_anchor = anchor or self.capture_properties_layout_anchor()
            self._properties_layout_scroll_offset = self.h_scroll_offset
        if not hasattr(self, "_properties_layout_timer"):
            self._properties_layout_timer = QTimer(self)
            self._properties_layout_timer.setSingleShot(True)
            self._properties_layout_timer.setInterval(250)
            self._properties_layout_timer.timeout.connect(self._finish_properties_layout_change)
        self._properties_layout_timer.start()
        QTimer.singleShot(0, self._restore_properties_layout_anchor)

    def end_properties_layout_change(self):
        self._properties_layout_anchor = None
        timer = getattr(self, "_properties_layout_timer", None)
        if timer:
            timer.stop()

    def _finish_properties_layout_change(self):
        # An ancestor dock can move globally without moving this widget inside
        # its parent. Resolve that final screen position before releasing it.
        self._restore_properties_layout_anchor()
        self.end_properties_layout_change()

    def _restore_properties_layout_anchor(self):
        anchor = getattr(self, "_properties_layout_anchor", None)
        if anchor is None:
            return
        seconds, global_x = anchor
        origin_x = self.mapToGlobal(QPointF(0, 0).toPoint()).x()
        local_x = global_x - origin_x
        timeline_w = float(self.scrollbar_position[2] or 0.0)
        if timeline_w <= 0.0:
            return
        if self.track_name_width <= local_x <= self.width() - self.scroll_bar_thickness:
            offset = seconds * self.pixels_per_second - (local_x - self.track_name_width)
        else:
            # The dock covered the anchor's old screen position. Keep the
            # previous visible range instead of hiding a clip's beginning by
            # forcing the clicked point against the new viewport edge.
            offset = self._properties_layout_scroll_offset
        self.set_scroll_left(offset / timeline_w)
        self._update_scrollbar_handles()
        self.win.TimelineScrolled.emit(list(self.scrollbar_position))
        self._properties_layout_timer.start()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._restore_properties_layout_anchor()

    def resizeEvent(self, event):
        """Widget resize event"""
        event.accept()
        self.geometry.mark_dirty()
        self.delayed_size = self.size()
        self._update_playhead_time_editor_geometry()
        view_w = max(
            0.0,
            self.width() - self.track_name_width - self.scroll_bar_thickness,
        )
        view_h = max(
            0.0,
            self.height() - self.ruler_height - self.scroll_bar_thickness,
        )
        self.geometry.ensure()
        timeline_w = self.scrollbar_position[2] or None
        self.geometry.refresh_viewport(
            view_w=view_w,
            view_h=view_h,
            timeline_w=timeline_w,
        )
        self._restore_properties_layout_anchor()
        self.updateGeometry()
        self._schedule_viewport_thumbnail_reset()
        self.update()
        self.delayed_resize_timer.start()

    def delayed_resize_callback(self):
        """Callback for resize event timer (to delay the resize event, and prevent lots of similar resize events)"""
        project = get_app().project
        project_duration = self._current_project_duration()
        tick_pixels = float(project.get("tick_pixels") or 100.0)

        if self.delayed_size:
            view_w = max(
                0.0,
                self.delayed_size.width()
                - self.track_name_width
                - self.scroll_bar_thickness,
            )
            view_h = max(
                0.0,
                self.delayed_size.height()
                - self.ruler_height
                - self.scroll_bar_thickness,
            )
            self.scrollbar_position[3] = view_w
            self.v_scrollbar_position[3] = view_h
        else:
            view_w = float(self.scrollbar_position[3] or 0.0)
            view_h = float(self.v_scrollbar_position[3] or 0.0)

        # Preserve the existing zoom factor and update the visible range instead of
        # recomputing zoom from the viewport size. This keeps manual zoom choices
        # intact when the dock is resized.
        self.pixels_per_second = tick_pixels / float(self.zoom_factor or 1.0)
        timeline_w = project_duration * self.pixels_per_second
        self.scrollbar_position[2] = timeline_w

        if project_duration > 0.0 and view_w > 0.0:
            visible_secs = self.zoom_factor * (view_w / tick_pixels)
            width_norm = max(0.0, min(visible_secs / project_duration, 1.0))
        else:
            width_norm = 1.0 if timeline_w > 0.0 else 0.0

        left_norm = self.scrollbar_position[0]
        right_norm = left_norm + width_norm
        if right_norm > 1.0:
            right_norm = 1.0
            left_norm = max(0.0, right_norm - width_norm)

        self.scrollbar_position[0] = left_norm
        self.scrollbar_position[1] = right_norm
        self.h_scroll_offset = left_norm * (timeline_w or 0.0)

        self.geometry.refresh_viewport(
            view_w=view_w,
            view_h=view_h,
            timeline_w=timeline_w,
        )
        self.geometry.mark_dirty()
        self.geometry.ensure()
        self._restore_properties_layout_anchor()
        self.updateGeometry()
        self._schedule_viewport_thumbnail_reset()
        self.update()
        get_app().window.TimelineScrolled.emit(list(self.scrollbar_position))

    # Capture wheel event to alter zoom/scale of widget
    def wheelEvent(self, event):
        if getattr(self, "_properties_layout_anchor", None) is not None:
            self.end_properties_layout_change()
        if event.modifiers() & Qt.ControlModifier:
            delta = event.pixelDelta().y() if not event.pixelDelta().isNull() else event.angleDelta().y()
            if delta:
                steps = delta / 120.0
                if not self._zoom_anchor_locked:
                    self._capture_playhead_zoom_anchor()
                    self._zoom_anchor_locked = self._zoom_playhead_anchor is not None
                if self._apply_zoom_steps(steps, emit=False):
                    self._pending_zoom_emit = self.zoom_factor
                    self._zoom_emit_timer.start()
                elif not self._ctrl_zooming:
                    self._zoom_playhead_anchor = None
                    self._zoom_anchor_locked = False
            event.accept()
            return

        horizontal_delta = 0.0
        pixel_delta = event.pixelDelta()
        angle_delta = event.angleDelta()
        if not pixel_delta.isNull():
            horizontal_delta = pixel_delta.x()
        if not horizontal_delta:
            horizontal_delta = angle_delta.x()

        if horizontal_delta and self.scrollbar_position[3] > 0 and self.scrollbar_position[2] > self.scrollbar_position[3]:
            delta = -horizontal_delta / 120.0
            self._pending_hscroll_delta += delta
            if not self._hscroll_timer.isActive():
                # Process accumulated wheel events once the event queue is flushed
                self._hscroll_timer.start(0)
            event.accept()
            return

        if event.modifiers() & Qt.ShiftModifier:
            if self.scrollbar_position[3] > 0 and self.scrollbar_position[2] > self.scrollbar_position[3]:
                delta = -angle_delta.y() / 120.0
                if delta:
                    self._pending_hscroll_delta += delta
                    if not self._hscroll_timer.isActive():
                        # Process accumulated wheel events once the event queue is flushed
                        self._hscroll_timer.start(0)
                event.accept()
            else:
                event.ignore()
            return

        # Vertical scrolling
        if self.v_scrollbar_position[3] > 0 and self.v_scrollbar_position[2] > self.v_scrollbar_position[3]:
            delta = -event.angleDelta().y() / 120.0
            if delta:
                self._pending_vscroll_delta += delta
                if not self._vscroll_timer.isActive():
                    # Process accumulated wheel events once the event queue is flushed
                    self._vscroll_timer.start(0)
            event.accept()
        else:
            event.ignore()

    def _reset_ctrl_mouse_zoom(self):
        """Reset the transient anchor used for ctrl+mouse-move zooming."""
        self._ctrl_zoom_anchor_y = None
        self._ctrl_zooming = False
        self._zoom_playhead_anchor = None
        self._zoom_anchor_locked = False

    def _start_ctrl_mouse_zoom(self, pos):
        """Begin a ctrl+middle-button smooth zoom gesture."""
        self._ctrl_zooming = True
        self.mouse_dragging = True
        self._ctrl_zoom_anchor_y = float(pos.y())
        self._capture_playhead_zoom_anchor()
        self._zoom_anchor_locked = self._zoom_playhead_anchor is not None
        self._set_hover_tooltip("")
        return True

    def _handle_ctrl_mouse_zoom(self, event):
        """Zoom the timeline smoothly while ctrl+middle-dragging vertically."""
        modifiers = event.modifiers() if hasattr(event, "modifiers") else Qt.NoModifier
        buttons = event.buttons() if hasattr(event, "buttons") else Qt.NoButton
        if not self._ctrl_zooming or not (modifiers & Qt.ControlModifier) or not (buttons & Qt.MiddleButton):
            self._reset_ctrl_mouse_zoom()
            self.mouse_dragging = False
            return False

        pos_y = float(event.pos().y())
        if self._ctrl_zoom_anchor_y is None:
            self._ctrl_zoom_anchor_y = pos_y
            self._set_hover_tooltip("")
            event.accept()
            return True

        delta_pixels = self._ctrl_zoom_anchor_y - pos_y
        self._ctrl_zoom_anchor_y = pos_y
        if abs(delta_pixels) > 1e-6:
            steps = delta_pixels / float(self._ctrl_zoom_step_pixels or 1.0)
            if self._apply_zoom_steps(steps, emit=False):
                self._pending_zoom_emit = self.zoom_factor
                self._zoom_emit_timer.start()

        self._set_hover_tooltip("")
        event.accept()
        return True

    def _finish_ctrl_mouse_zoom(self):
        """Finish a ctrl+middle-button smooth zoom gesture."""
        if not self._ctrl_zooming:
            return
        self._ctrl_zooming = False
        self._ctrl_zoom_anchor_y = None
        self._zoom_playhead_anchor = None
        self._zoom_anchor_locked = False
        self.mouse_dragging = False
        self._schedule_viewport_thumbnail_reset()
        self.update()

    def _flush_pending_vertical_scroll(self):
        """Apply any pending vertical scroll updates triggered by the wheel."""
        delta = self._pending_vscroll_delta
        self._pending_vscroll_delta = 0.0

        if not delta:
            return

        if not (
            self.v_scrollbar_position[3] > 0
            and self.v_scrollbar_position[2] > self.v_scrollbar_position[3]
        ):
            return

        view_ratio = self.v_scrollbar_position[1] - self.v_scrollbar_position[0]
        if not view_ratio:
            return

        new_top = self.v_scrollbar_position[0] + delta * view_ratio * 0.1
        new_top = max(0.0, min(new_top, 1.0 - view_ratio))
        self.v_scrollbar_position[0] = new_top
        self.v_scrollbar_position[1] = new_top + view_ratio
        self.geometry.mark_dirty()
        self._update_scrollbar_handles()
        self.update()

    def _flush_pending_horizontal_scroll(self):
        """Apply any pending horizontal scroll updates triggered by the wheel."""
        delta = self._pending_hscroll_delta
        self._pending_hscroll_delta = 0.0

        if not delta:
            return

        if not (
            self.scrollbar_position[3] > 0
            and self.scrollbar_position[2] > self.scrollbar_position[3]
        ):
            return

        view_ratio = self.scrollbar_position[1] - self.scrollbar_position[0]
        if not view_ratio:
            return

        new_left = self.scrollbar_position[0] + delta * view_ratio * 0.1
        new_left = max(0.0, min(new_left, 1.0 - view_ratio))
        self.scrollbar_position[0] = new_left
        self.scrollbar_position[1] = new_left + view_ratio
        timeline_w = self.scrollbar_position[2] or self.scrollbar_position[3] or 0.0
        self.h_scroll_offset = new_left * timeline_w
        self.is_auto_center = False
        self.geometry.mark_dirty()
        self._update_scrollbar_handles()
        get_app().window.TimelineScrolled.emit(list(self.scrollbar_position))
        self._schedule_viewport_thumbnail_reset()
        self.update()

    def _update_scrollbar_handles(self):
        """Recompute scrollbar handle rectangles from the current positions."""

        # Horizontal scrollbar handle
        view_w = float(self.scrollbar_position[3] or 0.0)
        if view_w <= 0.0:
            view_w = max(0.0, self.width() - self.track_name_width - self.scroll_bar_thickness)
        timeline_w = float(self.scrollbar_position[2] or 0.0)
        if timeline_w <= 0.0:
            timeline_w = max(view_w, 0.0)
        width_norm = max(0.0, min(self.scrollbar_position[1] - self.scrollbar_position[0], 1.0))
        if (
            view_w > 0.0
            and timeline_w > view_w + 1e-6
            and width_norm > 0.0
            and width_norm < 1.0
        ):
            handle_w = max(20.0, width_norm * view_w)
            avail = max(0.0, view_w - handle_w)
            handle_x = float(self.track_name_width)
            max_scroll = max(0.0, timeline_w - view_w)
            scroll_px = max(0.0, min(self.scrollbar_position[0] * timeline_w, max_scroll))
            if max_scroll > 0.0 and avail > 0.0:
                handle_x += (scroll_px / max_scroll) * avail
            self.scroll_bar_rect = QRectF(
                handle_x,
                self.height() - self.scroll_bar_thickness,
                handle_w,
                self.scroll_bar_thickness,
            )
        else:
            self.scroll_bar_rect = QRectF()

        # Vertical scrollbar handle
        view_h = float(self.v_scrollbar_position[3] or 0.0)
        if view_h <= 0.0:
            view_h = max(0.0, self.height() - self.ruler_height - self.scroll_bar_thickness)
        content_h = float(self.v_scrollbar_position[2] or 0.0)
        if content_h <= 0.0:
            content_h = max(view_h, 0.0)
        height_norm = max(0.0, min(self.v_scrollbar_position[1] - self.v_scrollbar_position[0], 1.0))
        if (
            view_h > 0.0
            and content_h > view_h
            and height_norm > 0.0
            and height_norm < 1.0
        ):
            handle_h = max(20.0, height_norm * view_h)
            avail = max(0.0, view_h - handle_h)
            handle_y = float(self.ruler_height)
            max_scroll = max(0.0, content_h - view_h)
            scroll_py = max(0.0, min(self.v_scrollbar_position[0] * content_h, max_scroll))
            if max_scroll > 0.0 and avail > 0.0:
                handle_y += (scroll_py / max_scroll) * avail
            self.v_scroll_bar_rect = QRectF(
                self.width() - self.scroll_bar_thickness,
                handle_y,
                self.scroll_bar_thickness,
                handle_h,
            )
        else:
            self.v_scroll_bar_rect = QRectF()

    def _emit_pending_zoom(self):
        """Emit a pending zoom factor change after gesture bursts settle."""
        if self._pending_zoom_emit is None:
            return

        self._pending_zoom_emit = None
        self._emit_zoom_signals(list(self.scrollbar_position))
        if not self._ctrl_zooming:
            self._zoom_playhead_anchor = None
            self._zoom_anchor_locked = False

    def _emit_zoom_signals(self, slider_positions):
        """Persist the current zoom factor and broadcast timeline signals."""
        current_scale = float(get_app().project.get("scale") or 15.0)
        if abs(self.zoom_factor - current_scale) > 1e-6:
            get_app().updates.ignore_history = True
            get_app().updates.update(["scale"], self.zoom_factor)
            get_app().updates.ignore_history = False

        get_app().window.TimelineZoom.emit(self.zoom_factor)
        get_app().window.TimelineScrolled.emit(slider_positions)

    def _clamp_zoom_factor(self, zoom_factor):
        # Long projects must still fit in the viewport. A fixed ceiling leaves
        # the overview selection stranded in the middle after zoom-to-fit.
        maximum = 200.0
        view_width = float(self.scrollbar_position[3] or 0.0)
        if view_width > 0.0:
            duration = float(self._current_project_duration() or 0.0)
            tick_pixels = float(get_app().project.get("tick_pixels") or 100.0)
            maximum = max(maximum, duration * tick_pixels / view_width)
        return max(0.05, min(zoom_factor, maximum))

    def _capture_playhead_zoom_anchor(self):
        """Preserve the playhead's current viewport X pixel for the next zoom."""
        project_duration = float(self._current_project_duration() or 0.0)
        timeline_w = float(self.scrollbar_position[2] or 0.0)
        if project_duration <= 0.0 or timeline_w <= 0.0:
            self._zoom_playhead_anchor = None
            return

        anchor_seconds = 0.0
        if self.fps_float:
            anchor_seconds = max(0.0, (self.current_frame - 1) / self.fps_float)

        anchor_px = (anchor_seconds * float(self.pixels_per_second or 0.0)) - float(self.h_scroll_offset or 0.0)
        self._zoom_playhead_anchor = (anchor_seconds, anchor_px)

    def _apply_zoom_steps(self, steps, emit):
        """Apply a relative zoom change expressed as wheel steps."""
        if not steps:
            return False

        base = 0.9
        scale = pow(base, steps)
        new_factor = self._clamp_zoom_factor(self.zoom_factor * scale)
        if abs(new_factor - self.zoom_factor) <= 1e-6:
            return False

        self.setZoomFactor(new_factor, emit=emit)
        return True

    def setZoomFactor(self, zoom_factor, emit=True):
        """Set the current zoom factor"""
        # Force recalculation of clips
        zoom_factor = self._clamp_zoom_factor(zoom_factor)
        self.zoom_factor = zoom_factor
        self._suspend_changed_update += 1
        try:
            self.changed(None)
        finally:
            self._suspend_changed_update = max(0, self._suspend_changed_update - 1)

        # Update normalized scroll width to match new zoom
        project_duration = self._current_project_duration()
        view_w = self.scrollbar_position[3]
        tick_pixels = float(get_app().project.get("tick_pixels") or 100.0)
        self.pixels_per_second = tick_pixels / float(self.zoom_factor or 1.0)
        timeline_w = project_duration * self.pixels_per_second
        self.scrollbar_position[2] = timeline_w
        if project_duration > 0.0 and view_w > 0.0 and timeline_w > 0.0:
            visible_secs = zoom_factor * (view_w / tick_pixels)
            width_norm = max(0.0, min(visible_secs / project_duration, 1.0))
        else:
            width_norm = 1.0 if timeline_w > 0.0 else 0.0

        span = self._external_zoom_span
        self._external_zoom_span = None
        slider = getattr(self.win, "sliderZoomWidget", None)
        # Keep tiles attached to their clips while resizing the overview. Wheel
        # zoom retains its viewport anchor. Store the mode until the next zoom
        # so a deferred paint after mouse release uses the same placement.
        self._thumbnail_zoom_with_clip = bool(span and slider and (
            getattr(slider, "left_handle_dragging", False)
            or getattr(slider, "right_handle_dragging", False)
        ))
        playhead_anchor = getattr(self, "_zoom_playhead_anchor", None)
        if not getattr(self, "_zoom_anchor_locked", False):
            self._zoom_playhead_anchor = None

        if span and project_duration > 0.0:
            # The requested span may exceed the zoom limits. Use the effective
            # viewport width and preserve the handle that the user isn't moving.
            if slider and getattr(slider, "right_handle_dragging", False):
                center_norm = span[0] + width_norm / 2.0
            elif slider and getattr(slider, "left_handle_dragging", False):
                center_norm = span[1] - width_norm / 2.0
            else:
                center_norm = (span[0] + span[1]) / 2.0
            center_norm = max(0.0, min(center_norm, 1.0))
            center_seconds = center_norm * project_duration
            self._center_on_seconds(
                center_seconds,
                width_norm=width_norm,
                timeline_w=timeline_w,
                view_w=view_w,
            )
        else:
            if playhead_anchor and project_duration > 0.0 and timeline_w > 0.0:
                anchor_seconds, anchor_px = playhead_anchor
                view_px = width_norm * timeline_w
                max_left_px = max(0.0, timeline_w - view_px)
                left_px = (float(anchor_seconds) * self.pixels_per_second) - float(anchor_px)
                left_px = max(0.0, min(left_px, max_left_px))
                left_norm = left_px / timeline_w
                right_norm = left_norm + width_norm
                self.scrollbar_position[0] = left_norm
                self.scrollbar_position[1] = right_norm
                self.h_scroll_offset = left_norm * timeline_w
                self.is_auto_center = False
            elif self.is_auto_center:
                anchor_seconds = 0.0
                if self.fps_float:
                    anchor_seconds = max(0.0, (self.current_frame - 1) / self.fps_float)
                self._center_on_seconds(
                    anchor_seconds,
                    width_norm=width_norm,
                    timeline_w=timeline_w,
                    view_w=view_w,
                )
            else:
                left_norm = max(0.0, min(self.scrollbar_position[0], 1.0 - width_norm))
                right_norm = left_norm + width_norm
                self.scrollbar_position[0] = left_norm
                self.scrollbar_position[1] = right_norm
                self.h_scroll_offset = left_norm * timeline_w

        self.update()

        slider_positions = list(self.scrollbar_position)
        slider = getattr(self.win, "sliderZoomWidget", None)
        if slider:
            if abs(slider.zoom_factor - zoom_factor) > 1e-6:
                slider.setZoomFactor(zoom_factor, emit=False)
            slider.update_scrollbars(slider_positions)

        if emit:
            self._emit_zoom_signals(slider_positions)

        self._schedule_viewport_thumbnail_reset()
        self.update()

    def _schedule_viewport_thumbnail_reset(self):
        # Cancel before the next paint can enqueue slots for the new viewport.
        # Debouncing this leaves old zoom/scroll work ahead of visible slots.
        self._reset_thumbnail_requests()

    def zoomIn(self):
        """Zoom into timeline"""
        if getattr(self, "_properties_layout_anchor", None) is not None:
            self.end_properties_layout_change()
        self._apply_zoom_steps(1.0, emit=True)

    def zoomOut(self):
        """Zoom out of timeline"""
        if getattr(self, "_properties_layout_anchor", None) is not None:
            self.end_properties_layout_change()
        self._apply_zoom_steps(-1.0, emit=True)

    def update_scrollbars(self, new_positions):
        """Consume the current scroll bar positions from the timeline view."""
        if self.mouse_dragging:
            return

        if list(new_positions) == self.scrollbar_position:
            return

        self.scrollbar_position = list(new_positions)
        timeline_w = self.scrollbar_position[2] or self.scrollbar_position[3] or 0.0
        self.h_scroll_offset = self.scrollbar_position[0] * timeline_w
        self.geometry.refresh_viewport(timeline_w=timeline_w)

        # Check for empty clip rectangles
        if not self.geometry.clip_entries:
            self.changed(None)

        # Disable auto center
        self.is_auto_center = False

        # Schedule repaint
        self._schedule_viewport_thumbnail_reset()
        self.update()

    def set_scroll_left(self, new_left):
        width_norm = self.scrollbar_position[1] - self.scrollbar_position[0]
        left = max(0.0, min(new_left, 1.0 - width_norm))
        if abs(left - self.scrollbar_position[0]) < 1e-9:
            return
        self.scrollbar_position[0] = left
        self.scrollbar_position[1] = left + width_norm
        timeline_w = self.scrollbar_position[2] or self.scrollbar_position[3] or 0.0
        self.h_scroll_offset = left * timeline_w
        self.is_auto_center = False
        self.geometry.refresh_viewport(timeline_w=timeline_w)
        self._schedule_viewport_thumbnail_reset()
        self.update()

    def _center_on_seconds(self, seconds, width_norm=None, timeline_w=None, view_w=None):
        timeline_w = float(timeline_w or 0.0)
        view_w = float(view_w or 0.0)
        if timeline_w <= 0.0 or view_w <= 0.0:
            self.scrollbar_position[0] = 0.0
            self.scrollbar_position[1] = 1.0 if timeline_w > 0.0 else 0.0
            self.h_scroll_offset = 0.0
            return False

        if width_norm is None:
            width_norm = self.scrollbar_position[1] - self.scrollbar_position[0]
        width_norm = max(0.0, min(width_norm, 1.0))

        view_px = width_norm * timeline_w
        if view_px <= 0.0:
            view_px = min(view_w, timeline_w)
            width_norm = view_px / timeline_w if timeline_w else 0.0

        if timeline_w <= view_px + 1e-9:
            left_px = 0.0
            width_norm = 1.0
        else:
            anchor_px = max(0.0, min(seconds * self.pixels_per_second, timeline_w))
            half = view_px / 2.0
            left_px = anchor_px - half
            max_left = max(0.0, timeline_w - view_px)
            if left_px < 0.0:
                left_px = 0.0
            elif left_px > max_left:
                left_px = max_left

        left_norm = left_px / timeline_w if timeline_w else 0.0
        right_norm = left_norm + width_norm
        if right_norm > 1.0:
            right_norm = 1.0
            left_norm = max(0.0, right_norm - width_norm)

        changed = (
            abs(left_norm - self.scrollbar_position[0]) > 1e-6
            or abs(right_norm - self.scrollbar_position[1]) > 1e-6
        )

        self.scrollbar_position[0] = left_norm
        self.scrollbar_position[1] = right_norm
        self.h_scroll_offset = left_norm * timeline_w
        return changed


    def handle_selection(self):
        # Force recalculation of clips and repaint
        self.changed(None)
        self._keyframes_dirty = True
        self.update()







    # ----- State machine helper methods -----

    def _track_header_resize_at(self, pos):
        """The divider owns empty space; editable clip/transition edges win."""
        rect = getattr(self, "resize_handle_rect", QRectF())
        return (isinstance(rect, QRectF) and rect.contains(pos)
                and self._is_timeline_content_pos(pos) and _resize_hit_at(self, pos) is None)

    def _hitTest(self, pos):
        return self.geometry.hit(pos)

    def _is_timeline_content_pos(self, pos):
        """Exclude the fixed ruler and scrollbar strips from content hits."""
        return (
            0 <= pos.x() < self.width() - self.scroll_bar_thickness
            and self.ruler_height < pos.y() < self.height() - self.scroll_bar_thickness
        )




    def _select_timeline_item(self, item_id, item_type, clear_existing):
        self._keyboard_playhead_cycle = None
        self._keyboard_edge = None
        if item_id is None or not item_type:
            return
        item_id_str = str(item_id)
        if not item_id_str:
            return
        timeline = getattr(self.win, "timeline", None)
        if timeline:
            timeline.addSelection(item_id_str, item_type, clear_existing)
        self.win.addSelection(item_id_str, item_type, clear_existing)
        # Selection changes affect cached clip renders and keyframe visibility.
        self.clip_painter.clear_render_cache()
        self.geometry.mark_dirty()
        self._keyframes_dirty = True
        panel = getattr(self, "_effects_tray", None)
        if panel and item_type == "clip":
            panel.clear_selection()
            panel.refresh()
        self.update()

    def _deselect_timeline_item(self, item_id, item_type):
        """Remove a single item from the selection."""
        if item_id is None or not item_type:
            return
        item_id_str = str(item_id)
        if not item_id_str:
            return
        self.win.removeSelection(item_id_str, item_type)
        self.clip_painter.clear_render_cache()
        self.geometry.mark_dirty()
        self._keyframes_dirty = True
        self.update()

    def select_all_items(self):
        """Select all clips and transitions currently laid out on the timeline."""
        self.geometry.ensure()
        self.win.clearSelections()
        for _rect, item, _selected, item_type in self.geometry.iter_items(viewport=False):
            item_id = getattr(item, "id", None)
            if item_id is None:
                continue
            self._select_timeline_item(item_id, item_type, False)

    def selectRipple(self, item_id, item_type):
        """Select the item and everything to its right on the same layer."""
        if not item_id or not item_type:
            return
        self.geometry.ensure()
        target = None
        target_layer = None
        target_pos = None
        for _rect, obj, _sel, typ in self.geometry.iter_items(viewport=False):
            if typ == item_type and str(getattr(obj, "id", "")) == str(item_id):
                data = getattr(obj, "data", {}) or {}
                target = obj
                target_layer = data.get("layer")
                try:
                    target_pos = float(data.get("position"))
                except (TypeError, ValueError):
                    target_pos = None
                break
        if target is None or target_layer is None or target_pos is None:
            return
        for _rect, obj, _sel, typ in self.geometry.iter_items(viewport=False):
            if typ not in ("clip", "transition"):
                continue
            data = getattr(obj, "data", {}) or {}
            if data.get("layer") != target_layer:
                continue
            try:
                obj_pos = float(data.get("position"))
            except (TypeError, ValueError):
                continue
            if obj_pos >= target_pos:
                self._select_timeline_item(getattr(obj, "id", None), typ, False)

    def clear_all_selections(self):
        """Clear all timeline selections and keyframe highlights."""
        self.win.clearSelections()
        self._active_keyframe_marker = None
        self._selected_keyframe_keys = set()
        if hasattr(self, "_clear_panel_selection"):
            self._clear_panel_selection(None)
        self.clip_painter.clear_render_cache()
        self.geometry.mark_dirty()
        self._keyframes_dirty = True
        self.update()

    def _update_project_duration(self):
        timeline = getattr(self.win, "timeline", None)
        if not timeline:
            return

        furthest = self._furthest_timeline_edge()
        current = float(get_app().project.get("duration") or 0.0)
        # Respect a manually shortened timeline, including one ending exactly at
        # the last clip. Add working room only when content exceeds its boundary.
        if furthest > current + 1e-3:
            desired = furthest + 10.0
            timeline.resizeTimeline(desired)

    def _clip_menu_rect(self, rect):
        if not self.clip_painter.menu_pix:
            return QRectF()
        bw = self.clip_painter.clip_pen.widthF()
        width, height = self.clip_painter.logical_size(self.clip_painter.menu_pix)
        return QRectF(
            rect.x() + bw + self.clip_painter.menu_margin,
            rect.y() + bw + self.clip_painter.menu_margin,
            width,
            height,
        )

    def _set_hover_tooltip(self, text):
        text = str(text or "")
        if text == self._hover_tooltip_text:
            return
        self._hover_tooltip_text = text
        self.setToolTip(text)
        if not text:
            QToolTip.hideText()

    def _clip_text_at(self, pos):
        if pos.x() < getattr(self, "track_name_width", 0):
            return None
        for entry in reversed(self._clip_text_rects):
            rect = entry.get("rect") if isinstance(entry, dict) else None
            if isinstance(rect, QRectF) and rect.contains(pos):
                return entry
        return None

    def _clip_menu_target_at(self, pos):
        if pos.x() < getattr(self, "track_name_width", 0):
            return None
        for entry in reversed(self._clip_text_rects):
            if not isinstance(entry, dict) or not entry.get("open_menu"):
                continue
            rect = entry.get("rect")
            clip = entry.get("clip")
            if isinstance(rect, QRectF) and rect.contains(pos) and clip:
                return {"clip": clip, "rect": QRectF(rect), "source": "title"}

        for rect, clip, _selected in self.geometry.iter_clips(reverse=True):
            menu_rect = self._clip_menu_rect(rect)
            if not menu_rect.isNull() and menu_rect.contains(pos):
                return {"clip": clip, "rect": QRectF(menu_rect), "source": "menu"}

        return None

    def _clear_pending_clip_menu_click(self):
        self._pending_clip_menu_target = None
        self._pending_clip_menu_press_pos = None
        self._pending_clip_menu_dragged = False

    def _transition_menu_target_at(self, pos):
        if pos.x() < getattr(self, "track_name_width", 0):
            return None
        for entry in reversed(getattr(self, "_transition_text_rects", [])):
            if not isinstance(entry, dict) or not entry.get("open_menu"):
                continue
            rect = entry.get("rect")
            tran = entry.get("transition")
            if isinstance(rect, QRectF) and rect.contains(pos) and tran:
                return {"transition": tran, "rect": QRectF(rect)}
        return None

    def _clear_pending_transition_menu_click(self):
        self._pending_transition_menu_target = None
        self._pending_transition_menu_press_pos = None
        self._pending_transition_menu_dragged = False

    def _begin_pending_transition_menu_click(self, pos):
        target = self._transition_menu_target_at(pos)
        if not target:
            self._clear_pending_transition_menu_click()
            return False
        self._pending_transition_menu_target = target
        self._pending_transition_menu_press_pos = QPointF(pos)
        self._pending_transition_menu_dragged = False
        return True

    def _begin_pending_clip_menu_click(self, pos):
        # Effect badges are embedded inside the title container rect, so a click
        # on a badge would otherwise register as a pending clip-menu click.
        # Bail early so the badge handler takes priority (same as _assign_press_target).
        if self._effect_icon_at(pos):
            self._clear_pending_clip_menu_click()
            return False
        target = self._clip_menu_target_at(pos)
        if not target:
            self._clear_pending_clip_menu_click()
            return False
        self._pending_clip_menu_target = target
        self._pending_clip_menu_press_pos = QPointF(pos)
        self._pending_clip_menu_dragged = False
        return True

    def _update_pending_clip_menu_drag(self, pos):
        target = getattr(self, "_pending_clip_menu_target", None)
        anchor = getattr(self, "_pending_clip_menu_press_pos", None)
        if not target or anchor is None:
            return
        if getattr(self, "_pending_clip_menu_dragged", False):
            return
        delta = QPointF(pos) - anchor
        if delta.manhattanLength() >= QApplication.startDragDistance():
            self._pending_clip_menu_dragged = True

    def _update_pending_transition_menu_drag(self, pos):
        target = getattr(self, "_pending_transition_menu_target", None)
        anchor = getattr(self, "_pending_transition_menu_press_pos", None)
        if not target or anchor is None:
            return
        if getattr(self, "_pending_transition_menu_dragged", False):
            return
        delta = QPointF(pos) - anchor
        if delta.manhattanLength() >= QApplication.startDragDistance():
            self._pending_transition_menu_dragged = True

    def _handle_pending_clip_menu_release(self, pos):
        target = getattr(self, "_pending_clip_menu_target", None)
        dragged = bool(getattr(self, "_pending_clip_menu_dragged", False))
        self._clear_pending_clip_menu_click()
        if not target or dragged:
            return False

        rect = target.get("rect")
        clip = target.get("clip")
        if not clip or not isinstance(rect, QRectF) or not rect.contains(pos):
            return False

        if hasattr(self.win, "timeline"):
            self._select_timeline_item(clip.id, "clip", True)
            show_menu_with_hover(self, self.win.timeline.ShowClipMenu, clip.id)
            return True
        return False

    def _handle_pending_transition_menu_release(self, pos):
        target = getattr(self, "_pending_transition_menu_target", None)
        dragged = bool(getattr(self, "_pending_transition_menu_dragged", False))
        self._clear_pending_transition_menu_click()
        if not target or dragged:
            return False

        rect = target.get("rect")
        tran = target.get("transition")
        if not tran or not isinstance(rect, QRectF) or not rect.contains(pos):
            return False

        if hasattr(self.win, "timeline"):
            self._select_timeline_item(tran.id, "transition", True)
            show_menu_with_hover(self, self.win.timeline.ShowTransitionMenu, tran.id)
            return True
        return False

    def _transition_at(self, pos):
        if pos.x() < getattr(self, "track_name_width", 0):
            return None
        for rect, tran, _selected in self.geometry.iter_transitions(reverse=True):
            if rect.contains(pos):
                return tran
        return None

    def _transition_label(self, tran):
        data = tran.data if isinstance(getattr(tran, "data", None), dict) else {}
        title = str(data.get("title", "") or "").strip()
        if title and title.lower() != "transition":
            return title
        reader = data.get("reader") if isinstance(data.get("reader"), dict) else {}
        path = str(reader.get("path", "") or "").strip()
        if path:
            base = os.path.basename(path)
            stem, ext = os.path.splitext(base)
            image_exts = {".svg", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}
            if ext.lower() in image_exts and stem:
                label = stem.replace("_", " ").capitalize()
                app = get_app()
                if app and hasattr(app, "_tr"):
                    return app._tr(label)
                return label
            return base
        tran_type = str(data.get("type", "") or "").strip()
        if tran_type:
            return tran_type
        return title

    def _effect_label(self, effect):
        if not isinstance(effect, dict):
            return ""
        for key in ("name", "type", "effect", "class_name"):
            value = str(effect.get(key, "") or "").strip()
            if value:
                return value
        return ""

    def _track_button_tooltip(self, button):
        if not isinstance(button, dict):
            return ""
        key = str(button.get("key", "") or "")
        track = button.get("track")
        _ = get_app()._tr
        if key == "more-controls":
            return _("More track controls")
        if key in ("mute-toggle", "visibility-toggle"):
            data = getattr(track, "data", {})
            if key == "mute-toggle":
                return _("Unmute track") if data.get("muted") else _("Mute track")
            return _("Show track video") if data.get("hidden") else _("Hide track video")
        if key == "lock-toggle":
            locked = bool(getattr(track, "data", {}).get("lock")) if track else False
            return _("Unlock track") if locked else _("Lock track")
        if key == "effects-tray":
            title = _("Effects and Transitions")
            track_count = len(track.data.get("effects") or ()) if track else 0
            clip_count = getattr(self.geometry, "clip_effect_counts_by_track", {}).get(button.get("track_num"), 0)
            if track_count or clip_count:
                title += "\n" + (_("Track effects %d · Clip effects %d") % (track_count, clip_count))
            return title
        if key == "keyframe-panel":
            track_num = button.get("track_num")
            enabled = bool(self._track_panel_enabled.get(track_num, False))
            return _("Hide keyframes") if enabled else _("Show keyframes")
        return ""

    def _hover_tooltip_for_pos(self, pos):
        _ = get_app()._tr
        if not self._is_timeline_content_pos(pos):
            return ""

        if TimelineWidgetBase._track_header_resize_at(self, pos):
            return _("Resize track headers")
        effects_tray = getattr(self, "_effects_tray", None)
        if effects_tray and effects_tray._hit(pos):
            return effects_tray.tooltip(pos)
        if TimelineWidgetBase._keyframe_header_add_at(self, pos) is not None:
            return _("Add Property")
        button = self._track_toolbar_button_at(pos)
        if button:
            return self._track_button_tooltip(button)

        for entry in getattr(self, "_track_title_rects", []):
            if entry["rect"].contains(pos):
                return self._track_display_label(entry["track"])

        if pos.x() < getattr(self, "track_name_width", 0):
            return ""

        icon_entry = self._effect_icon_at(pos)
        if isinstance(icon_entry, dict):
            if icon_entry.get("output_toggle"):
                return _("Unmute Audio") if icon_entry["output_toggle"] == "has_audio" else _("Show Video")
            if icon_entry.get("effects"):
                from html import escape
                from windows.effects_tray import clip_effect_sort_key

                clip = icon_entry["clip"]
                effects = sorted(icon_entry["effects"], key=clip_effect_sort_key)
                lines = []
                for effect in effects[:8]:
                    name = escape(_(self._effect_label(effect)))
                    extent = escape(_("Trimmed") if effect.get("clip_range") else _("Entire clip"))
                    lines.append(f"{name} <span style='opacity:0.75'>· {extent}</span>")
                if len(effects) > 8:
                    lines.append(escape(_("And %d more") % (len(effects) - 8)))
                return "<b>" + escape(clip.title()) + "</b><br>" + "<br>".join(lines)
            effect_label = self._effect_label(icon_entry.get("effect"))
            if effect_label:
                return _("Effect: %s") % effect_label
            return _("Effect")

        tran = self._transition_at(pos)
        if tran is not None:
            label = self._transition_label(tran)
            if label:
                return _("Transition: %s") % label
            return _("Transition")

        entry = self._clip_text_at(pos)
        if not isinstance(entry, dict):
            return ""
        title = str(entry.get("title", "") or "").strip()
        if not title:
            clip_obj = entry.get("clip")
            if clip_obj and isinstance(getattr(clip_obj, "data", None), dict):
                title = str(clip_obj.data.get("title", "") or "").strip()
        if not title:
            title = _("Clip")
        return _("Clip: %s") % title

    def _update_hover_tooltip(self, pos):
        self._set_hover_tooltip(self._hover_tooltip_for_pos(pos))

    def _marker_identifier(self, entry):
        if not isinstance(entry, dict):
            return None
        marker_id = entry.get("id")
        if marker_id:
            return str(marker_id)
        marker_obj = entry.get("marker")
        if marker_obj is not None:
            return str(getattr(marker_obj, "id", "")) or None
        return None

    def _marker_at(self, pos):
        self.geometry.ensure()
        if self._playhead_hit(pos):
            return None
        for entry in self.geometry.iter_markers():
            if isinstance(entry, dict):
                hit_rect = entry.get("hit_rect") or entry.get("icon_rect") or entry.get("line_rect")
                if hit_rect and hit_rect.contains(pos):
                    return entry
            elif isinstance(entry, QRectF) and entry.contains(pos):
                return {"line_rect": entry}
        return None

    def _marker_same(self, entry_a, entry_b):
        if not entry_a or not entry_b:
            return False
        return self._marker_identifier(entry_a) == self._marker_identifier(entry_b)

    def _select_marker(self, entry):
        marker_id = self._marker_identifier(entry)
        if not marker_id:
            return
        if hasattr(self.win, "selected_markers"):
            self.win.selected_markers = [marker_id]

    def _handle_marker_click(self, entry):
        if not isinstance(entry, dict):
            return
        self._select_marker(entry)
        seconds = entry.get("seconds")
        marker_obj = entry.get("marker")
        if seconds is None and marker_obj is not None:
            seconds = marker_obj.data.get("position", 0.0)
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            seconds = 0.0
        timeline = getattr(self.win, "timeline", None)
        if not timeline or not hasattr(timeline, "SeekToKeyframe"):
            return
        frame = 1
        if self.fps_float:
            frame = max(1, int(round(seconds * self.fps_float)) + 1)
        timeline.SeekToKeyframe(frame)


























































































    def _updateCursor(self, pos):
        hover = getattr(self, "hover_feedback", None)
        if hover and hover.menu_open:
            return
        if hover:
            hover.begin(pos)
        try:
            if self._fixed_cursor is not None:
                if hover and hover.holding_menu_press() and hover.target[1].contains(QPointF(pos)):
                    hover.pending = hover.target
                self.setCursor(self._fixed_cursor)
                return

            pos = QPointF(pos)
            self.geometry.ensure()
            if TimelineWidgetBase._track_header_resize_at(self, pos):
                if hover:
                    hover.set_target("track-divider", self.resize_handle_rect, "track")
                self.setCursor(Qt.SplitHCursor)
                return
            effects_tray = getattr(self, "_effects_tray", None)
            if effects_tray:
                marker = self._get_keyframe_at(pos) if effects_tray.track_id and not self.enable_razor else None
                cursor = effects_tray.cursor(pos, hover) if not marker or not marker.get("effect_bar") else None
                if cursor is not None:
                    self.setCursor(cursor)
                    return

            keyframe_add = TimelineWidgetBase._keyframe_header_add_at(self, pos)
            if keyframe_add is not None:
                track, rect = keyframe_add
                enabled = self._panel_can_add_property(track)
                if enabled and hover:
                    hover.set_target("panel-add", rect, "track")
                self.setCursor(Qt.PointingHandCursor if enabled else Qt.ArrowCursor)
                return

            if (
                getattr(self, "playhead_time_editor", None)
                and self._playhead_time_panel_rect().contains(pos)
            ):
                self.setCursor(Qt.IBeamCursor)
                return

            # Playhead icon
            handle_rect = self._playhead_handle_rect()
            if (self.playhead_painter.icon_pix and not handle_rect.isNull() and handle_rect.contains(pos)):
                self.setCursor(self.cursors["hand"])
                return

            # Items can extend behind the fixed ruler after vertical scrolling.
            # Preserve ruler marker interaction, but do not let obscured timeline
            # content claim the cursor.
            if not self._is_timeline_content_pos(pos):
                marker_entry = self._marker_at(pos)
                if marker_entry and isinstance(marker_entry, dict):
                    self.setCursor(Qt.PointingHandCursor)
                else:
                    self.unsetCursor()
                return

            # The fixed header covers scrolled clips, including their title,
            # badge and keyframe hitboxes. Only a visible trim edge at the
            # divider may compete with the header's own controls.
            if pos.x() < getattr(self, "track_name_width", 0):
                resize_hit = _resize_hit_at(self, pos)
                if resize_hit:
                    rect, _item, edge, kind, _targets = resize_hit
                    if hover:
                        hover.set_target("edge-" + edge, rect, kind)
                    self.setCursor(self.cursors["resize_x"])
                    return
                toolbar_button = self._track_toolbar_button_at(pos)
                if toolbar_button:
                    self.setCursor(Qt.PointingHandCursor)
                    return
                for _track_rect, track, name_rect in self.geometry.iter_tracks():
                    mrect = self._track_menu_rect(name_rect, track)
                    if mrect.contains(pos):
                        if hover:
                            hover.set_target("menu", mrect, "track")
                        self.setCursor(Qt.PointingHandCursor)
                        return
                self.unsetCursor()
                return

            if self.enable_razor and self._razor_in_track_area(pos):
                target = self._razor_target_at(pos)
                self.setCursor(self.cursors.get("razor", Qt.CrossCursor) if target else Qt.ForbiddenCursor)
                return

            icon_entry = self._effect_icon_at(pos)
            if icon_entry:
                self.setCursor(Qt.PointingHandCursor)
                return

            toolbar_button = self._track_toolbar_button_at(pos)
            if toolbar_button:
                self.setCursor(Qt.PointingHandCursor)
                return

            marker_entry = self._marker_at(pos)
            if marker_entry and isinstance(marker_entry, dict):
                self.setCursor(Qt.PointingHandCursor)
                return

            marker = self._get_keyframe_at(pos)
            if marker:
                if hover:
                    hover.set_target("keyframe", marker.get("rect"),
                                     "transition" if marker.get("type") == "transition" else "clip")
                self.setCursor(self.cursors.get("resize_x", Qt.SizeHorCursor))
                return

            panel_marker = self._panel_marker_at(pos)
            if panel_marker:
                if hover:
                    hover.set_target("keyframe", panel_marker.get("marker_rect"), "track")
                self.setCursor(self.cursors.get("resize_x", Qt.SizeHorCursor))
                return

            # Resize lanes must win over titles which can fill short clips.
            resize_hit = _resize_hit_at(self, pos)
            if resize_hit:
                rect, _item, edge, kind, _targets = resize_hit
                if hover:
                    hover.set_target("edge-" + edge, rect, kind)
                self.setCursor(self.cursors["resize_x"])
                return

            # Transition title container (dropdown click target)
            for entry in reversed(getattr(self, "_transition_text_rects", [])):
                rect = entry.get("rect") if isinstance(entry, dict) else None
                if isinstance(rect, QRectF) and rect.contains(pos):
                    if hover:
                        hover.set_target("menu", rect, "transition")
                    self.setCursor(Qt.PointingHandCursor)
                    return

            # Clip title container (dropdown click target)
            for entry in reversed(getattr(self, "_clip_text_rects", [])):
                if isinstance(entry, dict) and entry.get("open_menu"):
                    rect = entry.get("rect")
                    if isinstance(rect, QRectF) and rect.contains(pos):
                        if hover:
                            hover.set_target("menu", rect)
                        self.setCursor(Qt.PointingHandCursor)
                        return

            # Clip/transition edges and drags (transitions prioritized)
            for rect, _item, _selected, _type in self.geometry.iter_items(reverse=True):
                if rect.contains(pos):
                    self.setCursor(self.cursors["hand"])
                    return

            # Track title container (dropdown click target)
            for _track_rect, track, name_rect in self.geometry.iter_tracks():
                mrect = self._track_menu_rect(name_rect, track)
                if mrect.contains(pos):
                    if hover:
                        hover.set_target("menu", mrect, "track")
                    self.setCursor(Qt.PointingHandCursor)
                    return

            timeline_handle = self.geometry.timeline_handle_rect()
            if timeline_handle.contains(pos):
                if hover:
                    hover.set_target("timeline-margin", timeline_handle, "track")
                self.setCursor(self.cursors.get("resize_x", Qt.SizeHorCursor))
                return

            self.unsetCursor()
        finally:
            if hover:
                hover.commit()

    def mouseDoubleClickEvent(self, event):
        effects_tray = getattr(self, "_effects_tray", None)
        if event.button() == Qt.LeftButton and effects_tray and effects_tray.double_click(_event_posf(event)):
            event.accept()
            return
        if self.enable_razor and event.button() == Qt.LeftButton:
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self.geometry.ensure()
            pos = _event_posf(event)
            if not self._is_timeline_content_pos(pos):
                super().mouseDoubleClickEvent(event)
                return
            if self.geometry.timeline_handle_rect().contains(pos):
                self._last_event = _PointerSnapshot(event)
                self._startProjectResize()
                self._set_project_duration_override(self._project_resize_min_duration)
                self._finishProjectResize()
                event.accept()
                return
            badge = self._effect_icon_at(pos)
            if badge and badge.get("effects"):
                self._handle_effect_icon_click(badge)
                event.accept()
                return
            if pos.x() < self.track_name_width:
                super().mouseDoubleClickEvent(event)
                return
            # Keyframe and effect hitboxes can extend beyond the clip body.
            if (self._get_keyframe_at(pos) or self._panel_marker_at(pos)
                    or badge):
                self.win.actionProperties.trigger()
                event.accept()
                return
            for rect, item, _selected, _type in self.geometry.iter_items(reverse=True):
                if rect.contains(pos):
                    self.win.actionProperties.trigger()
                    event.accept()
                    return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        self._keyboard_end_trim_preview()
        self._keyboard_playhead_cycle = None
        self._keyboard_edge = None
        self.setFocus(Qt.MouseFocusReason)
        self.geometry.ensure()
        for rect, track, _name in self.geometry.iter_tracks():
            if rect.top() <= event.pos().y() <= rect.bottom():
                self._keyboard_layer = track.data["number"]
                break
        if getattr(self, "_properties_layout_anchor", None) is not None:
            self.end_properties_layout_change()
        if self.enable_razor and not (
            event.button() == Qt.LeftButton and self._razor_in_track_area(_event_posf(event))
        ):
            self._clear_razor_hover()
        self._reset_ctrl_mouse_zoom()
        self._press_marker = None
        self._clear_pending_clip_menu_click()
        self._clear_pending_transition_menu_click()
        posf = _event_posf(event)
        pos = posf
        content_pos = self._is_timeline_content_pos(pos)
        if event.button() == Qt.LeftButton and TimelineWidgetBase._track_header_resize_at(self, pos):
            self._assign_press_target(event)
            self._last_event = _PointerSnapshot(event)
            self.events.pressed.emit(event)
            event.accept()
            return
        effects_tray = getattr(self, "_effects_tray", None)
        if content_pos and effects_tray:
            marker = self._get_keyframe_at(pos) if effects_tray.track_id else None
            bar_marker = marker and marker.get("effect_bar")
            razor_click = self.enable_razor and event.button() == Qt.LeftButton
            if bar_marker and not razor_click:
                effects_tray.clear_selection()
                if (event.button() == Qt.LeftButton and event.modifiers() & Qt.ControlModifier
                        and marker["key"] in self._selected_keyframe_keys):
                    self._selected_keyframe_keys.discard(marker["key"])
                    self._active_keyframe_marker = None
                    self.update()
                    event.accept()
                    return
            elif effects_tray.press(pos, event.button(), event.modifiers()):
                if event.button() == Qt.LeftButton:
                    self._selected_keyframe_keys.clear()
                    self._active_keyframe_marker = None
                    self._clear_panel_selection(None)
                    self.update()
                event.accept()
                return
        if content_pos and effects_tray and effects_tray.active:
            effects_tray.active = False
        if content_pos and event.button() == Qt.LeftButton and self._keyframe_header_click(pos):
            event.accept()
            return
        if event.button() == Qt.RightButton:
            self._last_event = _PointerSnapshot(event)
            keyframe_marker = self._get_keyframe_at(posf) if content_pos else None
            if keyframe_marker:
                self._active_keyframe_marker = keyframe_marker
                if self.show_keyframe_context_menu(posf, marker=keyframe_marker):
                    event.accept()
                    return
            if content_pos and self._panel_show_property_menu_at(posf):
                event.accept()
                return
            icon_entry = self._effect_icon_at(posf) if content_pos else None
            if icon_entry and self._trigger_effect_context_menu(
                icon_entry, event.modifiers() if hasattr(event, "modifiers") else None
            ):
                event.accept()
                return
            if self._showContextMenu(posf):
                event.accept()
            else:
                event.ignore()
            return

        if event.button() == Qt.MiddleButton:
            modifiers = event.modifiers() if hasattr(event, "modifiers") else Qt.NoModifier
            if modifiers & Qt.ControlModifier:
                if self._start_ctrl_mouse_zoom(event.pos()):
                    event.accept()
                    return
            if self._startMiddlePan(posf):
                event.accept()
                return

        self.geometry.ensure()

        # Razor clicks own the whole item, including its title and effect badges.
        # Consume the release too, so it cannot open a menu or finish an old drag.
        if content_pos and self.enable_razor and event.button() == Qt.LeftButton:
            if self._handle_razor_press(pos):
                self._press_hit = "razor"
                event.accept()
                return

        resize_hit = _resize_hit_at(self, pos) if content_pos else None
        keyframe_hit = self._get_keyframe_at(pos) if content_pos else None

        if event.button() == Qt.LeftButton:
            if self._playhead_time_panel_rect().contains(pos):
                if self._start_playhead_time_edit():
                    event.accept()
                    return
            toolbar_button = self._track_toolbar_button_at(pos) if content_pos else None
            if toolbar_button:
                self._last_event = _PointerSnapshot(event)
                self._toolbar_pressed_key = (toolbar_button.get("track_id"), toolbar_button.get("key"))
                self._toolbar_pressed_inside = True
                self._toolbar_hover_key = self._toolbar_pressed_key
                self.update()
                event.accept()
                return
            if content_pos and not resize_hit and not keyframe_hit:
                self._begin_pending_transition_menu_click(pos)
                self._begin_pending_clip_menu_click(pos)

        if (
            content_pos
            and not resize_hit
            and not keyframe_hit
            and not getattr(self, "_pending_clip_menu_target", None)
            and not getattr(self, "_pending_transition_menu_target", None)
            and self._handle_menu_icon_clicks(pos)
        ):
            return

        self._assign_press_target(event)

        if self._start_scroll_drag_if_needed(pos):
            return

        if self._press_hit == "panel-add":
            event.accept()
            return

        if self._press_hit == "effect-icon":
            event.accept()
            return

        self._last_event = _PointerSnapshot(event)
        self.events.pressed.emit(event)

    def leaveEvent(self, event):
        self.hover_feedback.leave()
        self._clear_razor_hover()
        if self._ctrl_zooming:
            self._finish_ctrl_mouse_zoom()
        self._reset_ctrl_mouse_zoom()
        self._set_hover_tooltip("")
        if self._toolbar_hover_key is not None or self._toolbar_pressed_inside:
            self._toolbar_hover_key = None
            if self._toolbar_pressed_key:
                self._toolbar_pressed_inside = False
            self.update()
        super().leaveEvent(event)

    def _handle_menu_icon_clicks(self, pos):
        return (
            self._trigger_track_menu_icon(pos)
            or self._trigger_transition_menu_icon(pos)
            or self._trigger_clip_menu_icon(pos)
            or self._trigger_clip_title_menu(pos)
        )

    def _trigger_clip_title_menu(self, pos):
        # Effect badges live inside the title container rect; they handle their
        # own click actions so the clip menu must not fire for those positions.
        if self._effect_icon_at(pos):
            return False
        for entry in reversed(self._clip_text_rects):
            if not isinstance(entry, dict) or not entry.get("open_menu"):
                continue
            rect = entry.get("rect")
            if isinstance(rect, QRectF) and rect.contains(pos):
                clip = entry.get("clip")
                if clip and hasattr(self.win, "timeline"):
                    self._select_timeline_item(clip.id, "clip", True)
                    show_menu_with_hover(self, self.win.timeline.ShowClipMenu, clip.id)
                    return True
        return False

    def _trigger_track_menu_icon(self, pos):
        for entry in reversed(getattr(self, "_track_title_rects", [])):
            rect = entry.get("rect") if isinstance(entry, dict) else None
            track = entry.get("track") if isinstance(entry, dict) else None
            if isinstance(rect, QRectF) and rect.contains(pos) and track and hasattr(self.win, "timeline"):
                show_menu_with_hover(self, self.win.timeline.ShowTrackMenu, track.id)
                return True
        return False


    def _trigger_clip_menu_icon(self, pos):
        if pos.x() < getattr(self, "track_name_width", 0):
            return False
        for rect, clip, _selected in self.geometry.iter_clips(reverse=True):
            if self._clip_menu_rect(rect).contains(pos) and hasattr(self.win, "timeline"):
                self._select_timeline_item(clip.id, "clip", True)
                show_menu_with_hover(self, self.win.timeline.ShowClipMenu, clip.id)
                return True
        return False

    def _handle_razor_press(self, pos):
        """Invoke razor slicing when the razor tool is enabled and an item is clicked."""
        if not self._razor_in_track_area(pos):
            return False
        target = self._razor_target_at(pos)
        if target:
            self._clear_razor_hover()
            obj = target["item"]
            clip_id = str(obj.id) if target["kind"] == "clip" else ""
            tran_id = str(obj.id) if target["kind"] == "transition" else ""
            razor_cb = getattr(self, "RazorSliceAtCursor", None)
            if callable(razor_cb):
                razor_cb(clip_id, tran_id, target["seconds"], self._razor_modifiers)
        # Razor mode owns clicks even on locked clips, edges, and empty space.
        return True

    def _assign_press_target(self, event):
        pos = _event_posf(event)
        modifiers = event.modifiers() if hasattr(event, "modifiers") else Qt.NoModifier
        ctrl = bool(modifiers & Qt.ControlModifier)
        if TimelineWidgetBase._track_header_resize_at(self, pos):
            self._press_marker = self._press_keyframe = self._active_keyframe_marker = None
            self._press_keyframe_clear = True
            self._panel_press_info = self._press_effect_icon = self._resizing_item = None
            self._resize_items = []
            self._resize_edge = None
            self._press_hit = "handle"
            return
        marker_entry = self._marker_at(pos)
        if marker_entry and isinstance(marker_entry, dict):
            self._press_hit = "marker"
            self._press_marker = marker_entry
            self._select_marker(marker_entry)
            return
        self._press_marker = None
        if not self._is_timeline_content_pos(pos):
            self._press_keyframe = None
            self._active_keyframe_marker = None
            self._press_keyframe_clear = True
            self._panel_press_info = None
            self._press_effect_icon = None
            self._resizing_item = None
            self._resize_items = []
            self._resize_edge = None
            self._press_hit = self._hitTest(pos)
            return

        marker = self._get_keyframe_at(pos)
        if marker:
            self._press_hit = "keyframe"
            self._press_keyframe = marker
            self._active_keyframe_marker = marker
            clear_existing = not ctrl
            # Preserve multi-item clip/transition selection when dragging a
            # keyframe from an already-selected owner.
            if clear_existing:
                selected_clip_ids = {
                    str(item_id) for item_id in (getattr(self.win, "selected_clips", []) or [])
                }
                selected_transition_ids = {
                    str(item_id) for item_id in (getattr(self.win, "selected_transitions", []) or [])
                }
                selected_item_count = len(selected_clip_ids) + len(selected_transition_ids)
                marker_type = marker.get("type")
                if marker_type == "transition":
                    transition_obj = marker.get("transition")
                    owner_id = str(getattr(transition_obj, "id", "") if transition_obj else "")
                    owner_selected = owner_id in selected_transition_ids
                else:
                    clip_obj = marker.get("clip")
                    owner_id = str(getattr(clip_obj, "id", "") if clip_obj else "")
                    owner_selected = owner_id in selected_clip_ids
                if owner_selected and selected_item_count > 1:
                    clear_existing = False
            existing_keys = set(getattr(self, "_selected_keyframe_keys", set()))
            selected_keys = existing_keys if ctrl or marker.get("key") in existing_keys else set()
            if marker.get("key"):
                selected_keys.add(marker["key"])
            self._selected_keyframe_keys = selected_keys
            if not ctrl:
                clear_panel = getattr(self, "_clear_panel_selection", None)
                if callable(clear_panel):
                    clear_panel(None)
            self._press_keyframe_clear = clear_existing
            self._select_marker_owner(marker, clear_existing=self._press_keyframe_clear)
            return
        self._press_keyframe = None
        self._active_keyframe_marker = None
        self._press_keyframe_clear = True
        add_button = self._panel_add_button_at(pos)
        if add_button:
            if not ctrl:
                self._selected_keyframe_keys = set()
            self._press_hit = "panel-add"
            add_button = dict(add_button)
            add_button["modifiers"] = modifiers
            self._panel_press_info = add_button
            return
        panel_marker = self._panel_marker_at(pos)
        if panel_marker and panel_marker.get("point"):
            if not ctrl:
                self._selected_keyframe_keys = set()
            self._press_hit = "panel-keyframe"
            panel_marker = dict(panel_marker)
            panel_marker["modifiers"] = modifiers
            self._panel_press_info = panel_marker
            return
        self._panel_press_info = None
        panel_lane = self._panel_lane_at(pos)
        if panel_lane:
            if not ctrl:
                self._selected_keyframe_keys = set()
            self._press_hit = "panel"
            self._panel_press_info = {"lane": panel_lane}
            return
        panel_track = self._panel_track_at_pos(pos)
        if panel_track is not None:
            if not ctrl:
                self._selected_keyframe_keys = set()
            self._press_hit = "panel"
            self._panel_press_info = {"track": panel_track}
            return
        icon_entry = self._effect_icon_at(pos)
        if icon_entry:
            self._selected_keyframe_keys = set()
            self._press_hit = "effect-icon"
            self._press_effect_icon = icon_entry
            return
        self._press_effect_icon = None
        resize_hit = _resize_hit_at(self, pos)
        if resize_hit:
            self._selected_keyframe_keys = set()
            _rect, item, edge, _kind, targets = resize_hit
            self._press_hit = "clip-edge"
            self._resizing_item = item
            self._resize_items = list(targets)
            self._resize_edge = edge
            return
        self._resizing_item = None
        self._resize_items = []
        self._resize_edge = None
        self._press_hit = self._hitTest(pos)
        if self._press_hit == "clip":
            self._selected_keyframe_keys = set()

    def _item_resize_edge_at(self, rect, pos, edge=16):
        """Return the clip/transition edge under *pos* without requiring interior hits."""
        if not isinstance(rect, QRectF) or rect.isNull():
            return None
        if pos.y() < rect.top() or pos.y() > rect.bottom():
            return None

        left_distance = abs(pos.x() - rect.left())
        right_distance = abs(pos.x() - rect.right())
        nearest = min(left_distance, right_distance)
        # Leave a useful move target in the centre of narrow clips.
        tolerance = min(float(edge), rect.width() / 3) if rect.contains(pos) else min(float(edge), 10.0)
        if nearest > tolerance:
            return None
        # At a shared cut, the side under the pointer owns the trim. Keep the
        # exterior tolerance in empty space, but do not steal a neighbour's edge.
        if not rect.contains(pos):
            for other_rect, _item, _selected, _kind in self.geometry.iter_items(reverse=True):
                if other_rect == rect or not other_rect.top() <= pos.y() <= other_rect.bottom():
                    continue
                if other_rect.contains(pos):
                    return None
                # In a small gap, prefer the nearer edge regardless of paint order.
                other_distance = min(abs(pos.x() - other_rect.left()), abs(pos.x() - other_rect.right()))
                if other_distance < nearest:
                    return None
        return "left" if left_distance <= right_distance else "right"

    def _keyframe_header_add_at(self, pos):
        if (not any(getattr(self, "_track_panel_enabled", {}).values())
                or pos.x() >= self.track_name_width or not self._is_timeline_content_pos(pos)):
            return None
        track_num = self._panel_track_at_pos(pos)
        if track_num is None:
            return None
        panel = self.geometry.panel_rect(track_num)
        if not panel:
            return None
        heading = panel_heading_rect(self.track_name_width, panel.top(), self.panel_header_height)
        button = panel_add_button_rect(heading)
        return (track_num, button) if button.contains(pos) else None

    def _keyframe_header_click(self, pos):
        track_num = self._panel_track_at_pos(pos)
        if track_num is None:
            return False
        panel = self.geometry.panel_rect(track_num)
        if not panel or pos.y() >= panel.top() + self.panel_header_height:
            return False
        if pos.x() < self.track_name_width:
            heading = panel_heading_rect(self.track_name_width, panel.top(), self.panel_header_height)
            if panel_add_button_rect(heading).contains(pos):
                if self._panel_can_add_property(track_num):
                    self._panel_show_property_menu_at(pos)
            else:
                self._set_track_keyframes(track_num, False)
        return True

    def _panel_track_at_pos(self, pos):
        """Return track number when *pos* lies within any keyframe panel area."""
        self.geometry.ensure()
        for _track_rect, track, _name_rect in self.geometry.iter_tracks():
            track_num = self.normalize_track_number(track.data.get("number"))
            bounds = self._panel_bounds_for_track(track_num)
            if isinstance(bounds, QRectF) and not bounds.isNull() and bounds.contains(pos):
                return track_num
        return None

    def _start_scroll_drag_if_needed(self, pos):
        if self._press_hit == "h-scroll":
            self.scroll_bar_dragging = True
            self.mouse_dragging = True
            self.mouse_position = pos.x()
            self.scrollbar_position_previous = list(self.scrollbar_position)
            return True
        if self._press_hit == "v-scroll":
            self.v_scroll_bar_dragging = True
            self.mouse_dragging = True
            self.mouse_position = pos.y()
            self.v_scrollbar_position_previous = list(self.v_scrollbar_position)
            return True
        return False

    def mouseMoveEvent(self, event):
        self._last_event = _PointerSnapshot(event)
        posf = _event_posf(event)
        effects_tray = getattr(self, "_effects_tray", None)
        if effects_tray and effects_tray.move(posf):
            event.accept()
            return
        self._update_pending_clip_menu_drag(posf)
        self._update_pending_transition_menu_drag(posf)

        if self._handle_ctrl_mouse_zoom(event):
            return

        if self.scroll_bar_dragging:
            self._set_hover_tooltip("")
            view_w = self.scrollbar_position[3] or 1.0
            width_norm = self.scrollbar_position_previous[1] - self.scrollbar_position_previous[0]
            handle_w = width_norm * view_w
            avail = view_w - handle_w
            delta_px = self.mouse_position - posf.x()
            delta = 0.0
            if avail > 0:
                delta = (delta_px / avail) * (1.0 - width_norm)
            new_left = self.scrollbar_position_previous[0] - delta
            new_left = max(0.0, min(new_left, 1.0 - width_norm))
            self.scrollbar_position = [new_left, new_left + width_norm,
                                       self.scrollbar_position[2], self.scrollbar_position[3]]
            timeline_w = self.scrollbar_position[2] or self.scrollbar_position[3] or 0.0
            self.h_scroll_offset = new_left * timeline_w
            self._update_scrollbar_handles()
            get_app().window.TimelineScrolled.emit(list(self.scrollbar_position))
            self.update()
            return

        if self.v_scroll_bar_dragging:
            self._set_hover_tooltip("")
            view_h = self.v_scrollbar_position[3] or 1.0
            height_norm = self.v_scrollbar_position_previous[1] - self.v_scrollbar_position_previous[0]
            handle_h = height_norm * view_h
            avail = view_h - handle_h
            delta_py = self.mouse_position - posf.y()
            delta = 0.0
            if avail > 0:
                delta = (delta_py / avail) * (1.0 - height_norm)
            new_top = self.v_scrollbar_position_previous[0] - delta
            new_top = max(0.0, min(new_top, 1.0 - height_norm))
            self.v_scrollbar_position[0] = new_top
            self.v_scrollbar_position[1] = new_top + height_norm
            self._update_scrollbar_handles()
            self.update()
            return

        if self._middle_panning:
            self._updateMiddlePan(posf)
            return

        if self.dragging_playhead:
            self._set_hover_tooltip("")
            self.events.moved.emit(event)
            return

        if self._toolbar_pressed_key:
            self._update_toolbar_pressed_state(posf)
        self._update_toolbar_hover(posf)
        if self.enable_razor:
            self._set_hover_tooltip("")
            self._razor_pos = QPointF(posf)
            self._refresh_razor_hover(event.modifiers())
        else:
            self._update_hover_tooltip(posf)

        self._updateCursor(posf)
        self.events.moved.emit(event)

    def mouseReleaseEvent(self, event):
        self._last_event = _PointerSnapshot(event)
        posf = _event_posf(event)

        effects_tray = getattr(self, "_effects_tray", None)
        if event.button() == Qt.LeftButton and effects_tray and effects_tray.release(posf):
            event.accept()
            return

        if event.button() == Qt.LeftButton and self._press_hit == "razor":
            self._press_hit = None
            event.accept()
            return

        if event.button() == Qt.LeftButton and self._toolbar_pressed_key:
            button = self._get_toolbar_button(*self._toolbar_pressed_key)
            inside = bool(
                button
                and button.get("rect")
                and button["rect"].contains(posf)
                and self._toolbar_pressed_inside
            )
            self._toolbar_pressed_key = None
            self._toolbar_pressed_inside = False
            if inside and button:
                self._activate_track_toolbar_button(button)
            self._update_toolbar_hover(posf)
            self.update()
            event.accept()
            return

        if event.button() == Qt.MiddleButton and self._middle_panning:
            self._finishMiddlePan()
            return
        if event.button() == Qt.MiddleButton and self._ctrl_zooming:
            self._finish_ctrl_mouse_zoom()
            event.accept()
            return
        self._reset_ctrl_mouse_zoom()
        if self.scroll_bar_dragging or self.v_scroll_bar_dragging:
            if self.scroll_bar_dragging and self.scrollbar_position[:2] != self.scrollbar_position_previous[:2]:
                self.hold_playhead_follow_until_visible()
            self.scroll_bar_dragging = False
            self.v_scroll_bar_dragging = False
            self.mouse_dragging = False
            return
        press_hit = self._press_hit
        add_info_initial = self._panel_press_info if press_hit == "panel-add" else None
        effect_info = self._press_effect_icon if press_hit == "effect-icon" else None

        self.events.released.emit(event)

        if event.button() == Qt.LeftButton and self._handle_pending_transition_menu_release(posf):
            self._press_hit = None
            event.accept()
            return

        if event.button() == Qt.LeftButton and self._handle_pending_clip_menu_release(posf):
            self._press_hit = None
            event.accept()
            return

        if press_hit == "panel-add":
            info = self._panel_press_info or add_info_initial or {}
            self._panel_press_info = None
            self._press_hit = None
            self._handle_panel_add_click(info)
            event.accept()
            return

        if press_hit == "panel-keyframe":
            info = self._panel_press_info or {}
            self._panel_press_info = None
            if info.get("dragged"):
                self._press_hit = None
                event.accept()
                return
            point = info.get("point") if isinstance(info, dict) else None
            prop = info.get("property") if isinstance(info, dict) else None
            track_num = info.get("track") if isinstance(info, dict) else None
            frame_val = point.get("frame") if isinstance(point, dict) else None
            prop_key = prop.get("key") if isinstance(prop, dict) else None
            modifiers = event.modifiers() if hasattr(event, "modifiers") else Qt.NoModifier
            additive = bool(modifiers & Qt.ControlModifier)
            if frame_val is not None and prop_key and track_num is not None:
                try:
                    frame_int = int(frame_val)
                except (TypeError, ValueError):
                    frame_int = None
                if frame_int is not None:
                    point_context = point.get("_panel_context") if isinstance(point, dict) else None
                    context_signature = None
                    if isinstance(point_context, dict):
                        context_signature = self._panel_context_signature(point_context)
                    if additive:
                        self._panel_toggle_frames(
                            track_num,
                            prop_key,
                            {frame_int},
                            context_signature=context_signature,
                        )
                    else:
                        selector = self._panel_selection_selector(
                            {frame_int},
                            context_signature=context_signature,
                        )
                        self._panel_set_selection_map(track_num, {prop_key: selector})
            if point:
                self._panel_seek_to_point(info, point)
            self._press_hit = None
            event.accept()
            return

        if press_hit == "effect-icon":
            self._press_hit = None
            self._press_effect_icon = None
            event.accept()
            self._handle_effect_icon_click(effect_info)
            return

        if press_hit == "marker":
            marker_entry = self._press_marker
            self._press_marker = None
            if event.button() == Qt.LeftButton and isinstance(marker_entry, dict):
                current = self._marker_at(posf)
                if self._marker_same(marker_entry, current):
                    self._handle_marker_click(marker_entry)
                    self._press_hit = None
                    event.accept()
                    return
            self._press_hit = None
            return

        self._press_hit = None
        self._clear_pending_clip_menu_click()
        self._clear_pending_transition_menu_click()

    def contextMenuEvent(self, event):
        posf = _event_posf(event)
        effects_tray = getattr(self, "_effects_tray", None)
        if effects_tray and effects_tray._hit(posf):
            event.accept()
            return
        keyframe_marker = self._get_keyframe_at(posf)
        if keyframe_marker:
            self._active_keyframe_marker = keyframe_marker
            if self.show_keyframe_context_menu(posf, marker=keyframe_marker):
                event.accept()
                return
        if self._panel_show_property_menu_at(posf):
            event.accept()
            return
        icon_entry = self._effect_icon_at(posf)
        if icon_entry:
            if self._trigger_effect_context_menu(
                icon_entry, event.modifiers() if hasattr(event, "modifiers") else None
            ):
                event.accept()
                return
        if not self._showContextMenu(posf):
            event.ignore()

    def _panel_show_property_menu_at(self, pos):
        panel_marker = self._panel_marker_at(pos)
        if panel_marker and panel_marker.get("point"):
            if self.show_keyframe_context_menu(pos, panel_info=panel_marker):
                return True

        lane = self._panel_lane_at(pos)
        if not lane:
            lane = self._panel_lane_for_label_gap(pos)
        if not lane:
            return False
        track_num = lane.get("track")
        key = self.normalize_track_number(track_num) if track_num is not None else None
        if key is None:
            return False
        info = self._panel_properties.get(key)
        if not isinstance(info, dict):
            info = {}
        item_type = info.get("item_type")
        available = info.get("available_properties") or []
        item_id = info.get("item_id", "")

        if item_id or item_type:
            manual_entry = self._panel_manual_properties.get(key)
            if (
                not manual_entry
                or manual_entry.get("item_id") != item_id
                or manual_entry.get("item_type") != item_type
            ):
                manual_entry = {"item_id": item_id, "item_type": item_type, "properties": set()}
            else:
                manual_entry = {
                    "item_id": manual_entry.get("item_id", ""),
                    "item_type": manual_entry.get("item_type"),
                    "properties": set(manual_entry.get("properties") or []),
                }
            self._panel_manual_properties[key] = manual_entry

        available_sorted = sorted(
            (entry for entry in available if isinstance(entry, dict)),
            key=lambda entry: str(entry.get("display_name", "")).lower(),
        )
        visible_keys = {
            str(prop.get("key"))
            for prop in info.get("properties", [])
            if isinstance(prop, dict) and prop.get("key") is not None
        }
        title = get_app()._tr("Keyframe Properties")
        menu = StyledContextMenu(title=title, parent=self)
        if item_type == "multi":
            visible_multi_keys = {
                str(prop.get("key"))
                for prop in (info.get("properties") or [])
                if isinstance(prop, dict) and prop.get("key") is not None and not prop.get("placeholder")
            }
            for entry in available_sorted:
                key_name = entry.get("key")
                if key_name is None:
                    continue
                key_str = str(key_name)
                label = entry.get("display_name") or key_str
                if not label:
                    continue
                action = menu.addAction(label)
                if key_str in visible_multi_keys:
                    action.setEnabled(False)
                    action.setCheckable(True)
                    action.setChecked(True)
                else:
                    action.triggered.connect(partial(self._panel_add_visible_property, key, key_str))
        else:
            for entry in available_sorted:
                key_name = entry.get("key")
                if key_name is None:
                    continue
                key_str = str(key_name)
                label = entry.get("display_name") or key_str
                action = menu.addAction(label)
                if key_str in visible_keys:
                    action.setEnabled(False)
                    action.setCheckable(True)
                    action.setChecked(True)
                    continue
                action.triggered.connect(partial(self._panel_add_visible_property, key, key_str))

        if not menu.actions():
            message = get_app()._tr("No keyframes are avaialble")
            placeholder = menu.addAction(message)
            placeholder.setEnabled(False)

        global_pos = self.mapToGlobal(pos.toPoint() if hasattr(pos, "toPoint") else pos)
        menu.exec_(global_pos)
        return bool(menu.actions())

    def _panel_lane_for_label_gap(self, pos):
        """
        Resolve clicks in tiny vertical gaps between panel rows to the nearest
        row on the same track within the full keyframe panel band.
        """
        self.geometry.ensure()
        for _track_rect, track, name_rect in self.geometry.iter_tracks():
            track_num = self.normalize_track_number(track.data.get("number"))
            panel_rect = self.geometry.panel_rect(track_num)
            if not panel_rect or panel_rect.height() <= 0.0:
                continue
            full_panel_band = QRectF(
                name_rect.x(),
                panel_rect.y(),
                name_rect.width() + panel_rect.width(),
                panel_rect.height(),
            )
            if not full_panel_band.contains(pos):
                continue

            nearest_lane = None
            nearest_dist = None
            y_pos = float(pos.y())
            for lane in (self._iter_panel_lanes() or []):
                if self.normalize_track_number(lane.get("track")) != track_num:
                    continue
                label_rect = lane.get("label_rect")
                if not isinstance(label_rect, QRectF):
                    continue
                center_y = float(label_rect.center().y())
                dist = abs(y_pos - center_y)
                if nearest_dist is None or dist < nearest_dist:
                    nearest_dist = dist
                    nearest_lane = lane
            if nearest_lane:
                return nearest_lane
            return None
        return None

    def _panel_add_visible_property(self, track_num, prop_key):
        key = self.normalize_track_number(track_num) if track_num is not None else None
        if key is None:
            return False
        info = self._panel_properties.get(key)
        if not isinstance(info, dict):
            return False
        available = info.get("available_properties") or []
        available_map = {
            str(entry.get("key")): entry
            for entry in available
            if isinstance(entry, dict) and entry.get("key") is not None
        }
        prop_id = str(prop_key)
        if prop_id not in available_map:
            return False
        visible_keys = {
            str(prop.get("key"))
            for prop in info.get("properties", [])
            if isinstance(prop, dict) and prop.get("key") is not None
        }
        if prop_id in visible_keys:
            return False

        manual_entry = self._panel_manual_properties.get(key)
        item_id = info.get("item_id", "")
        item_type = info.get("item_type")
        if (
            not manual_entry
            or manual_entry.get("item_id") != item_id
            or manual_entry.get("item_type") != item_type
        ):
            manual_entry = {"item_id": item_id, "item_type": item_type, "properties": set()}
        else:
            manual_entry = {
                "item_id": manual_entry.get("item_id", ""),
                "item_type": manual_entry.get("item_type"),
                "properties": set(manual_entry.get("properties") or []),
            }

        manual_entry["properties"].add(prop_id)
        self._panel_manual_properties[key] = manual_entry
        self._update_track_panel_properties()
        self.geometry.mark_dirty()
        self.update()
        return True

    def _startMiddlePan(self, pos):
        view_w = self.scrollbar_position[3]
        timeline_w = self.scrollbar_position[2]
        view_h = self.v_scrollbar_position[3]
        content_h = self.v_scrollbar_position[2]
        if not any((view_w, timeline_w, view_h, content_h)):
            return False
        self._middle_panning = True
        self.mouse_dragging = True
        self._middle_pan_anchor = QPointF(pos)
        self._middle_pan_scroll_start = list(self.scrollbar_position)
        self._middle_pan_vscroll_start = list(self.v_scrollbar_position)
        self._fix_cursor(self.cursors.get("hand", self.cursor()))
        return True

    def _updateMiddlePan(self, pos):
        if not self._middle_panning:
            return
        posf = QPointF(pos)
        delta = posf - self._middle_pan_anchor
        new_positions = list(self._middle_pan_scroll_start)
        new_v_positions = list(self._middle_pan_vscroll_start)

        view_w = new_positions[3] or self.width()
        timeline_w = new_positions[2] or view_w
        width_norm = new_positions[1] - new_positions[0]
        if timeline_w > 0 and width_norm < 1.0:
            left = new_positions[0] - (delta.x() / timeline_w)
            left = max(0.0, min(left, 1.0 - width_norm))
            new_positions[0] = left
            new_positions[1] = left + width_norm

        view_h = new_v_positions[3] or self.height()
        content_h = new_v_positions[2] or view_h
        height_norm = new_v_positions[1] - new_v_positions[0]
        if content_h > 0 and height_norm < 1.0:
            top = new_v_positions[0] - (delta.y() / content_h)
            top = max(0.0, min(top, 1.0 - height_norm))
            new_v_positions[0] = top
            new_v_positions[1] = top + height_norm

        changed = new_positions[:2] != self.scrollbar_position[:2]
        v_changed = new_v_positions[:2] != self.v_scrollbar_position[:2]
        if changed:
            self.scrollbar_position = new_positions
            timeline_w = new_positions[2] or new_positions[3] or 0.0
            self.h_scroll_offset = new_positions[0] * timeline_w
            get_app().window.TimelineScrolled.emit(list(self.scrollbar_position))
        if v_changed:
            self.v_scrollbar_position = new_v_positions
        if changed or v_changed:
            self._update_scrollbar_handles()
            self.update()

    def _finishMiddlePan(self):
        if not self._middle_panning:
            return
        if self.scrollbar_position[:2] != self._middle_pan_scroll_start[:2]:
            self.hold_playhead_follow_until_visible()
        self._middle_panning = False
        self.mouse_dragging = False
        self._release_cursor()

    def _showContextMenu(self, pos):
        """Show appropriate context menu for the position. Returns True if handled."""
        self.geometry.ensure()

        # Playhead context menu
        if self._playhead_hit(pos) and hasattr(self.win, "timeline"):
            # Convert frame number to seconds for backend API
            seconds = 0.0
            if self.fps_float:
                seconds = max(0.0, (max(1, self.current_frame) - 1) / self.fps_float)
            self.win.timeline.ShowPlayheadMenu(seconds)
            return True

        marker_entry = self._marker_at(pos)
        if marker_entry and isinstance(marker_entry, dict) and hasattr(self.win, "timeline"):
            marker_id = self._marker_identifier(marker_entry)
            if marker_id:
                self._select_marker(marker_entry)
                self.win.timeline.ShowMarkerMenu(marker_id)
                return True

        if not self._is_timeline_content_pos(pos):
            return False

        # Fixed track headers cover scrolled clips and transitions.
        for _track_rect, track, name_rect in self.geometry.iter_tracks():
            if name_rect.contains(pos) and hasattr(self.win, "timeline"):
                show_menu_with_hover(self, self.win.timeline.ShowTrackMenu, track.id)
                return True

        # Transition context menu (prioritized over clips)
        for rect, tran, _selected in self.geometry.iter_transitions(reverse=True):
            if rect.contains(pos) and hasattr(self.win, "timeline"):
                # Preserve multi-selection on right-click when target is already selected.
                if not _selected:
                    self._select_timeline_item(tran.id, "transition", True)
                show_menu_with_hover(self, self.win.timeline.ShowTransitionMenu, tran.id)
                return True

        # Clip context menu
        for rect, clip, _selected in self.geometry.iter_clips(reverse=True):
            if rect.contains(pos) and hasattr(self.win, "timeline"):
                # Preserve multi-selection on right-click when target is already selected.
                if not _selected:
                    self._select_timeline_item(clip.id, "clip", True)
                show_menu_with_hover(self, self.win.timeline.ShowClipMenu, clip.id)
                return True

        # Track context menu
        for track_rect, track, name_rect in self.geometry.iter_tracks():
            if track_rect.contains(pos) and hasattr(self.win, "timeline"):
                seconds = 0.0
                if hasattr(self.win.timeline, "_seconds_from_x"):
                    seconds = max(0.0, float(self.win.timeline._seconds_from_x(pos.x())))
                self.win.timeline.ShowTimelineMenu(seconds, track.data.get("number"))
                return True

        return False
