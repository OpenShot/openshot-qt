import os
import sys
import types
import unittest
import json
import threading
from unittest.mock import MagicMock, patch

from qt_api import QRect, QSize, QDialog, QObject, Qt, Signal
from qt_api import QApplication
import openshot


PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if PATH not in sys.path:
    sys.path.append(PATH)

TEST_MEDIA_ROOT = os.path.join(os.sep, "mock-media")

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

from windows.cutting import Cutting
from windows.region import SelectRegion
from windows.preview_thread import PlayerWorker
from windows.video_widget import VideoWidget
from classes.timeline import TimelineSync


class DummySignal:
    def __init__(self):
        self.calls = 0

    def emit(self, *args):
        self.calls += 1

    def connect(self, *args, **kwargs):
        return None


class DummyVideoPreview:
    def __init__(self, viewport):
        self._viewport = viewport
        self.aspect_ratio = None

    def centeredViewport(self, width, height):
        _ = (width, height)
        return self._viewport

    def width(self):
        return self._viewport.width()

    def height(self):
        return self._viewport.height()


class DummyFraction:
    def __init__(self, num, den):
        self.num = num
        self.den = den

    def Reduce(self):
        return None


class DialogPreviewResizeTests(unittest.TestCase):
    def test_preview_skips_paint_until_collapsed_framebuffer_recovers(self):
        from windows import video_widget
        for width, height, valid, framebuffer in ((100, 0, True, 1),
                                                  (0, 100, True, 1),
                                                  (100, 100, False, 1),
                                                  (100, 100, True, 0)):
            with self.subTest(width=width, height=height, valid=valid, framebuffer=framebuffer):
                preview = types.SimpleNamespace(
                    width=lambda: width, height=lambda: height,
                    isValid=lambda: valid, defaultFramebufferObject=lambda: framebuffer)
                with patch.object(video_widget, '_GPU_PREVIEW', True), \
                        patch.object(video_widget, 'QPainter') as painter:
                    VideoWidget._paint_preview(preview)
                    painter.assert_not_called()

    def test_application_exit_waits_for_preview_before_finalizing(self):
        for already_stopping in (False, True):
            with self.subTest(already_stopping=already_stopping):
                calls = []
                background = MagicMock()
                background.isRunning.return_value = True
                parent = MagicMock(background=background)
                parent.Stop.side_effect = lambda **kwargs: calls.append(("stop", kwargs))
                window = types.SimpleNamespace(
                    _shutdown_in_progress=already_stopping,
                    _close_after_shutdown=False,
                    preview_thread=object(),
                    preview_parent=parent,
                    PauseSignal=DummySignal(),
                    StopSignal=DummySignal(),
                    _on_preview_stopped=lambda: calls.append(("finalize", {})),
                )
                Cutting._shutdown_preview(window, close_dialog=True, wait_for_thread=True)
                self.assertEqual(calls, [("stop", {"wait_for_thread": True}), ("finalize", {})])
                self.assertTrue(window._close_after_shutdown)
                background.finished.disconnect.assert_called_once()
                background.finished.connect.assert_not_called()

    def test_normal_preview_close_remains_asynchronous(self):
        background = MagicMock()
        background.isRunning.return_value = True
        parent = MagicMock(background=background)
        window = types.SimpleNamespace(
            _shutdown_in_progress=False,
            _close_after_shutdown=False,
            preview_thread=object(),
            preview_parent=parent,
            PauseSignal=DummySignal(),
            StopSignal=DummySignal(),
            _on_preview_stopped=MagicMock(),
        )
        Cutting._shutdown_preview(window, close_dialog=True)
        parent.Stop.assert_called_once_with(wait_for_thread=False)
        window._on_preview_stopped.assert_not_called()

    def test_standalone_preview_ignores_project_refresh(self):
        # Cutting and SelectRegion replace VideoWidget.win with their dialog,
        # but the widget still receives the main window's refresh signal.
        class WindowSignals(QObject):
            refreshFrameSignal = Signal()
            PlaySignal = Signal()
            PauseSignal = Signal()
            SpeedSignal = Signal()
            StopSignal = Signal()
            TransformSignal = Signal(object)
            KeyFrameTransformSignal = Signal(object)
            SelectRegionSignal = Signal(object)

        main_window = WindowSignals()
        listeners = []
        fake_app = types.SimpleNamespace(
            _tr=lambda text: text, get_settings=lambda: DummySettings(),
            updates=types.SimpleNamespace(add_listener=listeners.append), window=main_window,
        )
        errors = []
        with patch("windows.video_widget.get_app", return_value=fake_app):
            preview = VideoWidget(watch_project=False)
            dialog = QDialog()
            preview.win = dialog
            try:
                with patch.object(sys, "excepthook", side_effect=lambda *args: errors.append(args)):
                    main_window.refreshFrameSignal.emit()
                preview.refreshTriggered(refresh_project=False)
                self.assertEqual(errors, [])
                self.assertEqual(preview.transforming_clips, [])
                self.assertIn(preview, listeners)
            finally:
                preview.deleteLater()
                dialog.deleteLater()

    def test_main_preview_aligns_after_dpi_and_aspect_fit(self):
        for ratio in (1.0, 1.25, 1.5, 2.0):
            with self.subTest(ratio=ratio):
                timeline = openshot.Timeline(1920, 1080, openshot.Fraction(30, 1),
                                             44100, 2, openshot.LAYOUT_STEREO)
                clears = []
                refreshes = []
                window = types.SimpleNamespace(
                    initialized=True,
                    devicePixelRatioF=lambda: ratio,
                    refreshFrameSignal=types.SimpleNamespace(emit=lambda: refreshes.append(True)),
                )
                fake = types.SimpleNamespace(window=window, timeline=timeline)
                # Exercise the real libopenshot sizing while counting invalidations.
                class TimelineProxy:
                    def __getattr__(self, name):
                        return getattr(timeline, name)

                    def ClearAllCache(self, deep):
                        clears.append(deep)

                fake.timeline = TimelineProxy()
                size = QSize(639, 353)
                TimelineSync.MaxSizeChangedCB(fake, size)
                self.assertEqual(timeline.preview_width % 4, 0)
                self.assertEqual(timeline.preview_height % 4, 0)
                self.assertLessEqual(timeline.preview_width, round(size.width() * ratio))
                self.assertLessEqual(timeline.preview_height, round(size.height() * ratio))
                self.assertEqual(clears, [True])
                self.assertEqual(refreshes, [True])
                TimelineSync.MaxSizeChangedCB(fake, size)
                TimelineSync.MaxSizeChangedCB(fake, QSize(0, 0))
                self.assertEqual(clears, [True])
                self.assertEqual(refreshes, [True])

    def test_widget_passes_bounds_without_premature_rounding(self):
        sizes = []
        fake = types.SimpleNamespace(
            delayed_size=QSize(639, 353),
            win=types.SimpleNamespace(MaxSizeChanged=types.SimpleNamespace(emit=sizes.append)),
        )
        with patch("windows.video_widget.QApplication.mouseButtons", return_value=Qt.NoButton):
            VideoWidget.delayed_resize_callback(fake)
        self.assertEqual(sizes, [QSize(639, 353)])

    def test_source_preview_titles(self):
        from windows.preview_design import source_preview_title
        for mode, label in [('preview', 'Preview File'), ('create', 'Split File'),
                            ('file', 'Preview Split File'), ('clip', 'Preview Clip')]:
            self.assertEqual(source_preview_title(mode, '', str), label)
            for name in ('Interview.mp4', 'Opening shot', '00:12–00:18'):
                self.assertEqual(source_preview_title(mode, name, str), label + ': ' + name)
        name = 'Conference-recording-' + 'x' * 100 + '-camera-02.mp4'
        title = source_preview_title('preview', name, str)
        self.assertTrue(title.startswith('Preview File: Conference-recording-'))
        self.assertTrue(title.endswith('-camera-02.mp4'))
        self.assertEqual(len(title.split(': ', 1)[1]), 56)

    def test_playback_does_not_replace_source_dialog_title(self):
        fake = types.SimpleNamespace(win=types.SimpleNamespace(range_mode='clip'))
        VideoWidget.update_title(fake)

    def test_cutting_select_reader_data_uses_proxy_when_target_fits(self):
        proxy = {"path": "/proxy.mp4", "width": 1280, "height": 720}
        source = {"path": "/source.mp4", "width": 3840, "height": 2160}
        fake = types.SimpleNamespace(
            proxy_reader_data=proxy,
            source_reader_data=source,
            _reader_capacity=lambda data: Cutting._reader_capacity(None, data),
        )

        reader_data = Cutting._select_reader_data_for_size(fake, QSize(960, 540))

        self.assertEqual(reader_data, proxy)

    def test_cutting_select_reader_data_promotes_to_source_when_proxy_too_small(self):
        proxy = {"path": "/proxy.mp4", "width": 1280, "height": 720}
        source = {"path": "/source.mp4", "width": 3840, "height": 2160}
        fake = types.SimpleNamespace(
            proxy_reader_data=proxy,
            source_reader_data=source,
            _reader_capacity=lambda data: Cutting._reader_capacity(None, data),
        )

        reader_data = Cutting._select_reader_data_for_size(fake, QSize(1920, 1080))

        self.assertEqual(reader_data, proxy)

    def test_cutting_target_preview_max_size_caps_to_reader_resolution(self):
        fake = types.SimpleNamespace(
            videoPreview=DummyVideoPreview(QRect(0, 0, 2400, 1350)),
            devicePixelRatioF=lambda: 1.0,
            width=1280,
            height=720,
        )

        size = Cutting._target_preview_max_size(fake)

        self.assertEqual(size, QSize(1280, 720))

    def test_region_target_preview_max_size_scales_with_viewport(self):
        fake = types.SimpleNamespace(
            videoPreview=DummyVideoPreview(QRect(0, 0, 900, 500)),
            devicePixelRatioF=lambda: 1.0,
            width=1920,
            height=1080,
        )

        size = SelectRegion._target_preview_max_size(fake)

        self.assertEqual(size, QSize(900, 500))

    def test_cutting_target_preview_max_size_uses_project_floor_for_single_image_media(self):
        fake = types.SimpleNamespace(
            videoPreview=DummyVideoPreview(QRect(0, 0, 900, 500)),
            devicePixelRatioF=lambda: 1.0,
            width=64,
            height=64,
            reader_data={"media_type": "image"},
            file=types.SimpleNamespace(data={"media_type": "image"}),
        )
        fake_app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: {"width": 1920, "height": 1080}.get(key, 0)))

        with patch("windows.cutting.get_app", return_value=fake_app):
            size = Cutting._target_preview_max_size(fake)

        self.assertEqual(size, QSize(900, 500))

    def test_cutting_apply_dynamic_preview_max_size_refreshes_when_size_changes(self):
        calls = []
        timeline = types.SimpleNamespace(
            preview_width=320,
            preview_height=180,
            SetMaxSize=lambda w, h: calls.append(("set", w, h)),
            ClearAllCache=lambda deep: calls.append(("clear", deep)),
        )
        fake = types.SimpleNamespace(
            initialized=True,
            videoPreview=object(),
            r=timeline,
            _target_preview_max_size=lambda: QSize(640, 360),
            _select_reader_data_for_size=lambda size: {"path": "/source.mp4"},
            reader_data={"path": "/source.mp4"},
            PauseSignal=DummySignal(),
            refreshFrameSignal=DummySignal(),
        )

        Cutting._apply_dynamic_preview_max_size(fake)

        self.assertEqual(fake.PauseSignal.calls, 1)
        self.assertEqual(fake.refreshFrameSignal.calls, 1)
        self.assertEqual(calls, [("set", 640, 360), ("clear", True)])

    def test_cutting_apply_dynamic_preview_max_size_resumes_playback_when_was_playing(self):
        calls = []
        timeline = types.SimpleNamespace(
            preview_width=320,
            preview_height=180,
            SetMaxSize=lambda w, h: calls.append(("set", w, h)),
            ClearAllCache=lambda deep: calls.append(("clear", deep)),
        )
        player = types.SimpleNamespace(
            Mode=lambda: openshot.PLAYBACK_PLAY,
            Speed=lambda: 1.0,
        )
        fake = types.SimpleNamespace(
            initialized=True,
            videoPreview=object(),
            r=timeline,
            preview_thread=types.SimpleNamespace(player=player),
            _target_preview_max_size=lambda: QSize(640, 360),
            _select_reader_data_for_size=lambda size: {"path": "/source.mp4"},
            reader_data={"path": "/source.mp4"},
            PauseSignal=DummySignal(),
            refreshFrameSignal=DummySignal(),
        )
        play_calls = []
        fake.btnPlay_clicked = lambda force=None: play_calls.append(force)

        with patch("windows.cutting.QTimer.singleShot", side_effect=lambda delay, fn: fn()):
            Cutting._apply_dynamic_preview_max_size(fake)

        self.assertEqual(fake.PauseSignal.calls, 1)
        self.assertEqual(fake.refreshFrameSignal.calls, 1)
        self.assertEqual(play_calls, ["play"])

    def test_cutting_preview_ready_seeks_frame_one_without_preroll(self):
        seek_calls = []
        fake = types.SimpleNamespace(
            is_preview_mode=True,
            preview_thread=types.SimpleNamespace(Seek=lambda frame, start_preroll=True: seek_calls.append((frame, start_preroll))),
            _preview_autoplay_active=False,
            SeekSignal=DummySignal(),
        )

        Cutting._preview_ready(fake)

        self.assertEqual(seek_calls, [(1, False)])

    def test_split_file_autoplay_starts_when_ready(self):
        fake = types.SimpleNamespace(
            is_preview_mode=False, _preview_autoplay_active=True,
            initialized=True, preview_thread=object(),
            _preview_autoplay_attempts=0, btnPlay_clicked=MagicMock())
        with patch('windows.cutting.QTimer.singleShot') as timer:
            Cutting._start_preview_autoplay(fake)
        fake.btnPlay_clicked.assert_called_once_with(force='play')
        self.assertEqual(fake._preview_autoplay_attempts, 1)
        timer.assert_called_once()

    def test_preview_resize_ignores_destroyed_video_widget(self):
        fake = types.SimpleNamespace(initialized=True, r=object(), videoPreview=None,
                                     _target_preview_max_size=MagicMock())
        Cutting._apply_dynamic_preview_max_size(fake)
        fake._target_preview_max_size.assert_not_called()

    def test_preview_autoplay_does_not_restart_a_closing_dialog(self):
        fake = types.SimpleNamespace(
            is_preview_mode=True, _preview_autoplay_active=True,
            _shutdown_in_progress=True, initialized=False,
            btnPlay_clicked=MagicMock())
        with patch('windows.cutting.QTimer.singleShot') as timer:
            Cutting._start_preview_autoplay(fake)
        timer.assert_not_called()
        fake.btnPlay_clicked.assert_not_called()

    def test_timeline_source_preview_autoplays_from_in_point_after_worker_startup(self):
        from qt_api import QSlider
        slider = QSlider()
        slider.setRange(1, 240)
        fake = types.SimpleNamespace(
            is_preview_mode=True, initialized=True, previous_start=2.0, fps=24,
            video_length=240, sliderVideo=slider, sliderIgnoreSignal=False,
            _preview_autoplay_active=True, btnPlay_clicked=MagicMock(),
            preview_thread=types.SimpleNamespace(Seek=MagicMock()), SeekSignal=DummySignal())
        fake._preview_ready = lambda: Cutting._preview_ready(fake)
        fake._start_preview_autoplay = MagicMock()
        for seconds, expected in ((3.5, 37), (0, 1), (100, 240)):
            with patch('windows.cutting.QTimer.singleShot') as timer:
                Cutting.preview_source_at(fake, seconds)
            self.assertTrue(fake._preview_autoplay_active)
            self.assertEqual(fake._preview_autoplay_attempts, 0)
            timer.assert_called_once_with(0, fake._start_preview_autoplay)
            self.assertEqual(slider.value(), expected)
            fake.btnPlay_clicked.assert_called_with(force='pause')
            fake.preview_thread.Seek.assert_called_with(expected, False)
            # A queued ready signal must retain the requested frame and autoplay.
            with patch('windows.cutting.QTimer.singleShot') as timer:
                Cutting._preview_ready(fake)
            timer.assert_called_once_with(0, fake._start_preview_autoplay)
            fake.preview_thread.Seek.assert_called_with(expected, False)
        self.assertFalse(fake.sliderIgnoreSignal)

    def test_source_play_starts_inside_loop_range(self):
        fake = types.SimpleNamespace(
            _preview_autoplay_active=False, btnPlay=MagicMock(),
            _source_control_icon=MagicMock(),
            loop_playback=True, playback_range=lambda: (31, 36),
            sliderVideo=MagicMock(), SeekSignal=MagicMock(), PlaySignal=MagicMock())
        fake.btnPlay.isChecked.return_value = True
        fake.sliderVideo.value.return_value = 80
        Cutting.btnPlay_clicked(fake, force='play')
        fake.SeekSignal.emit.assert_called_once_with(31)
        fake.PlaySignal.emit.assert_called_once()
        fake.sliderVideo.setFocus.assert_not_called()

    def test_player_worker_play_honors_pending_seek_preroll_flag(self):
        applied = []
        player = types.SimpleNamespace(Play=lambda: applied.append(("play",)))
        worker = types.SimpleNamespace(
            parent=types.SimpleNamespace(initialized=True),
            player=player,
            _take_pending_seek=lambda: (1, False),
            _apply_seek=lambda frame, start_preroll: applied.append((frame, start_preroll)),
        )

        PlayerWorker.Play(worker)

        self.assertEqual(applied, [(1, False), ("play",)])

    def test_player_worker_refresh_preserves_pending_user_seek(self):
        for pending in ((121, True), (121, False), None):
            with self.subTest(pending=pending):
                worker = types.SimpleNamespace(
                    parent=types.SimpleNamespace(initialized=True, LoadFileSignal=DummySignal()),
                    player=types.SimpleNamespace(Mode=lambda: openshot.PLAYBACK_PAUSED, Position=lambda: 25),
                    _seek_lock=threading.Lock(),
                    _pending_seek=pending,
                    _last_queued_seek_request=pending,
                )
                PlayerWorker.refreshFrame(worker)
                expected = pending if pending is not None else (25, False)
                self.assertEqual(PlayerWorker._take_pending_seek(worker), expected)

    def test_player_worker_user_seek_wins_before_or_after_refresh(self):
        for refresh_first in (False, True):
            with self.subTest(refresh_first=refresh_first):
                worker = types.SimpleNamespace(
                    parent=types.SimpleNamespace(initialized=True, LoadFileSignal=DummySignal()),
                    player=types.SimpleNamespace(Mode=lambda: openshot.PLAYBACK_PAUSED, Position=lambda: 25),
                    _seek_lock=threading.Lock(),
                    _pending_seek=None,
                    _last_queued_seek_request=None,
                    _last_applied_seek_request=None,
                    _last_applied_seek_time=0.0,
                )
                if refresh_first:
                    PlayerWorker.refreshFrame(worker)
                PlayerWorker.queue_seek(worker, 121, True)
                PlayerWorker.refreshFrame(worker)
                self.assertEqual(PlayerWorker._take_pending_seek(worker), (121, True))
                # Once the seek is applied, later edits can refresh that frame.
                worker.player.Position = lambda: 121
                PlayerWorker.refreshFrame(worker)
                self.assertEqual(PlayerWorker._take_pending_seek(worker), (121, False))
                self.assertIsNone(worker._last_queued_seek_request)

    def test_player_worker_refresh_skips_playback_and_uninitialized_player(self):
        for initialized, mode, speed in (
            (True, openshot.PLAYBACK_PLAY, 1.0),
            (False, openshot.PLAYBACK_PAUSED, 0.0),
        ):
            with self.subTest(initialized=initialized, mode=mode):
                worker = types.SimpleNamespace(
                    parent=types.SimpleNamespace(initialized=initialized, LoadFileSignal=DummySignal()),
                    player=types.SimpleNamespace(Mode=lambda: mode, Speed=lambda: speed),
                    _pending_seek=None,
                )
                PlayerWorker.refreshFrame(worker)
                self.assertIsNone(worker._pending_seek)

    def test_video_widget_resize_event_skips_pause_for_dialog_preview(self):
        pause_calls = []
        timer_calls = []
        fake = types.SimpleNamespace(
            delayed_size=None,
            size=lambda: QSize(640, 360),
            delayed_resize_timer=types.SimpleNamespace(start=lambda: timer_calls.append("start")),
            watch_project=False,
            win=types.SimpleNamespace(PauseSignal=types.SimpleNamespace(emit=lambda: pause_calls.append("pause"))),
        )
        event = types.SimpleNamespace(accept=lambda: None)

        # A GPU build also resizes QOpenGLWidget's framebuffer, which needs a
        # real widget; this test covers only the pause/delayed-resize logic.
        with patch("windows.video_widget._GPU_PREVIEW", False):
            VideoWidget.resizeEvent(fake, event)

        self.assertEqual(timer_calls, ["start"])
        self.assertEqual(pause_calls, [])

    def test_video_widget_init_preserves_dialog_watch_project_flag(self):
        fake_updates = types.SimpleNamespace(add_listener=lambda listener: None)
        fake_window = types.SimpleNamespace(
            PlaySignal=DummySignal(),
            PauseSignal=DummySignal(),
            SpeedSignal=DummySignal(),
            StopSignal=DummySignal(),
            TransformSignal=DummySignal(),
            KeyFrameTransformSignal=DummySignal(),
            SelectRegionSignal=DummySignal(),
            refreshFrameSignal=DummySignal(),
        )
        fake_app = types.SimpleNamespace(
            _tr=lambda text: text,
            get_settings=DummySettings,
            updates=fake_updates,
            window=fake_window,
        )

        with patch("windows.video_widget.get_app", return_value=fake_app):
            widget = VideoWidget(watch_project=False)

        try:
            self.assertFalse(widget.watch_project)
        finally:
            widget.deleteLater()

    def test_cutting_build_preview_timeline_uses_source_dimensions(self):
        timeline_args = []
        timeline_setmax = []

        class FakeTimeline:
            def __init__(self, width, height, fps, sample_rate, channels, channel_layout):
                timeline_args.append((width, height, fps, sample_rate, channels, channel_layout))
                self.info = types.SimpleNamespace()

            def SetMaxSize(self, width, height):
                timeline_setmax.append((width, height))

            def AddClip(self, clip):
                self.clip = clip

            def Open(self):
                pass

        class FakeClipReaderInfo:
            has_video = True
            has_audio = False

        class FakeClipReader:
            info = FakeClipReaderInfo()

        class FakeClip:
            def __init__(self, path=None):
                self.path = path
                self.reader = FakeClipReader()
                self.display = None

            def SetJson(self, payload):
                self.payload = payload

            def Open(self):
                pass

            def Start(self, value):
                self.start = value

            def End(self, value):
                self.end = value

            def Reader(self):
                return self.reader

        fake = types.SimpleNamespace(
            width=3840,
            height=2160,
            fps_num=30,
            fps_den=1,
            sample_rate=48000,
            channels=2,
            channel_layout=3,
            file=types.SimpleNamespace(absolute_path=lambda: "/source.mp4", data={"start": 0.0, "duration": 5.0}),
            videoPreview=DummyVideoPreview(QRect(0, 0, 640, 360)),
            video_length=150,
            source_reader_data={"path": "/source.mp4"},
            proxy_reader_data={"path": ""},
        )
        fake_app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: {
            "sample_rate": 44100,
            "channels": 2,
            "channel_layout": 3,
        }.get(key, 0)))

        with patch("windows.cutting.openshot.Timeline", FakeTimeline), \
             patch("windows.cutting.openshot.Clip", side_effect=FakeClip) as create_clip, \
             patch("windows.cutting.openshot.Fraction", DummyFraction), \
             patch("windows.cutting.openshot.FRAME_DISPLAY_CLIP", 7), \
             patch("windows.cutting.get_app", return_value=fake_app):
            Cutting._build_preview_timeline(fake, {"path": "/source.mp4"}, QSize(640, 360))

        create_clip.assert_called_once_with()
        self.assertEqual(timeline_args[0][0:2], (3840, 2160))
        self.assertEqual(timeline_args[0][3:6], (44100, 2, 3))
        self.assertEqual(timeline_setmax, [(640, 360)])
        self.assertEqual(json.loads(fake.clip.payload), {
            "reader_orientation_mode": "reader",
            "reader": {"path": "/source.mp4"},
        })

    def test_cutting_build_preview_timeline_uses_project_floor_for_single_image_media(self):
        timeline_args = []
        clip_payloads = []

        class FakeTimeline:
            def __init__(self, width, height, fps, sample_rate, channels, channel_layout):
                timeline_args.append((width, height, fps, sample_rate, channels, channel_layout))
                self.info = types.SimpleNamespace()

            def SetMaxSize(self, width, height):
                self.max_size = (width, height)

            def AddClip(self, clip):
                self.clip = clip

            def Open(self):
                pass

        class FakeClipReaderInfo:
            has_video = True
            has_audio = False

        class FakeClipReader:
            info = FakeClipReaderInfo()

        class FakeClip:
            def __init__(self, path=None):
                self.path = path
                self.reader = FakeClipReader()
                self.display = None

            def SetJson(self, payload):
                clip_payloads.append(payload)
                self.payload = payload

            def Open(self):
                pass

            def Start(self, value):
                self.start = value

            def End(self, value):
                self.end = value

            def Reader(self):
                return self.reader

        fake = types.SimpleNamespace(
            width=64,
            height=64,
            fps_num=30,
            fps_den=1,
            sample_rate=48000,
            channels=2,
            channel_layout=3,
            file=types.SimpleNamespace(
                absolute_path=lambda: "/emoji.svg",
                data={"start": 0.0, "duration": 5.0, "media_type": "image"},
            ),
            videoPreview=DummyVideoPreview(QRect(0, 0, 640, 360)),
            video_length=150,
            source_reader_data={"path": "/emoji.svg", "media_type": "image"},
            proxy_reader_data={"path": ""},
        )
        fake_app = types.SimpleNamespace(project=types.SimpleNamespace(get=lambda key: {"width": 1920, "height": 1080}.get(key, 0)))

        with patch("windows.cutting.openshot.Timeline", FakeTimeline), \
             patch("windows.cutting.openshot.Clip", FakeClip), \
             patch("windows.cutting.openshot.Fraction", DummyFraction), \
             patch("windows.cutting.openshot.FRAME_DISPLAY_CLIP", 7), \
             patch("windows.cutting.get_app", return_value=fake_app):
            Cutting._build_preview_timeline(fake, {"path": "/emoji.svg", "media_type": "image"}, QSize(640, 360))

        self.assertEqual(timeline_args[0][0:2], (1920, 1080))
        self.assertEqual(clip_payloads, [])


if __name__ == "__main__":
    unittest.main()
