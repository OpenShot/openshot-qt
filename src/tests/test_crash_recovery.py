# SPDX-License-Identifier: GPL-3.0-or-later
"""Session recovery, trace selection, and event-scoped Sentry metadata."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from classes import exceptions, log_config, sentry


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.qt = Mock()
        self.qt.QLockFile.return_value.tryLock.return_value = True
        for context in (patch.dict(os.environ, {}, clear=True),
                        patch.multiple(log_config, recovery=False, _cli={}, _environment=None),
                        patch.multiple(exceptions, _owner=None, _marker=None,
                                       previous_session=None, faulthandler=Mock()),
                        patch.multiple(sentry, sdk=Mock(), _system={}, _pending=None)):
            context.start()
            self.addCleanup(context.stop)

    def launch(self):
        # New process, same on-disk profile.
        exceptions.previous_session = None
        log_config.recovery = False
        os.environ.clear()
        exceptions.begin_session(self.root, self.qt)

    def test_repeated_failure_and_clean_exit(self):
        self.launch()
        self.assertEqual(log_config.resolve("python", "file")[0], "INFO")
        self.assertNotIn("OPENSHOT_TRACE_PRESENTATION", os.environ)
        for _ in range(2):
            exceptions.save_session({"gpu": "Intel(R) Iris(TM)"})
            self.launch()
            self.assertEqual(exceptions.previous_session["system"]["gpu"], "Intel(R) Iris(TM)")
            for component in ("native", "python"):
                self.assertEqual(log_config.resolve(component, "file")[0], "DEBUG")
                self.assertEqual(log_config.resolve(component, "console")[0], "INFO")
            self.assertEqual(os.environ["OPENSHOT_TRACE_PRESENTATION"], "1")
            self.assertEqual(os.environ["OPENSHOT_GPU_TRACE_DECODE"], "1")
            self.assertNotIn("OPENSHOT_GPU_DEBUG", os.environ)
        exceptions.finish_session()
        exceptions.save_session({"gpu": "late worker"})
        self.launch()
        self.assertIsNone(exceptions.previous_session)
        self.assertEqual(log_config.resolve("native", "file")[0], "INFO")
        self.assertNotIn("OPENSHOT_GPU_TRACE_DECODE", os.environ)

    def test_matching_logs_keep_nine_sessions_with_gaps(self):
        for run in range(11):
            self.launch()
            for name in ("openshot-qt.log", "libopenshot.log"):
                path = self.root / name
                self.assertFalse(path.exists())
                if run != 7 or name != "libopenshot.log":
                    path.write_text(str(run))
            exceptions.finish_session()
        self.launch()
        for name in ("openshot-qt.log", "libopenshot.log"):
            for age in range(1, 10):
                path = self.root / f"{name}.{age}"
                if age == 4 and name == "libopenshot.log":
                    self.assertFalse(path.exists())
                else:
                    self.assertEqual(path.read_text(), str(11 - age))
            self.assertFalse((self.root / f"{name}.10").exists())

    def test_simulated_crash_is_tagged_only_for_the_affected_session(self):
        self.launch()
        for mode in ("cpp", "python", "abort"):
            exceptions.save_session({"gpu": "Radeon"}, simulation=mode)
            self.launch()
            self.assertTrue(log_config.recovery)
            sentry._pending = exceptions.previous_session
            sentry.report_previous_session()
            event = sentry.sdk.capture_event.call_args[0][0]
            self.assertEqual(event["tags"]["simulated_crash"], "true")
            self.assertEqual(event["tags"]["crash_mode"], mode)
            self.assertEqual(event["contexts"]["openshot"]["gpu"], "Radeon")
            self.assertEqual(event["fingerprint"], ["openshot-simulated-crash", mode])
        self.launch()
        self.assertNotIn("simulation", exceptions.previous_session["trace"])

    def test_live_owner_is_not_a_crash(self):
        marker = self.root / ".lock"
        marker.write_text("other process")
        (self.root / "openshot-qt.log").write_text("active")
        self.qt.QLockFile.return_value.tryLock.return_value = False
        self.launch()
        exceptions.finish_session()
        self.assertEqual((self.root / "openshot-qt.log").read_text(), "active")
        self.assertEqual(marker.read_text(), "other process")
        self.assertFalse(log_config.recovery)

    def test_old_marker_and_overrides(self):
        (self.root / ".lock").write_text("old uuid")
        os.environ["OPENSHOT_GPU_TRACE_DECODE"] = "0"
        os.environ["LIBOPENSHOT_LOG_FILE_LEVEL"] = "WARNING"
        log_config._cli["python", "file"] = ("OFF", "command line")
        exceptions.begin_session(self.root, self.qt)
        self.assertTrue(log_config.recovery)
        self.assertEqual(log_config.resolve("python", "file")[0], "OFF")
        self.assertEqual(log_config.resolve("native", "file")[0], "WARNING")
        self.assertEqual(os.environ["OPENSHOT_GPU_TRACE_DECODE"], "0")

    def test_recovery_is_scoped_and_preserves_hardware_across_large_logs(self):
        self.launch()
        exceptions.save_session({"app_version": "4.3.0", "gpu": "Radeon"})
        (self.root / "libopenshot.log").write_bytes(
            b"libopenshot logging: today\n"
            b"2026-12-23 09:10:11 INFO [1] GPU presentation Qt context: vendor=Intel; "
            b"renderer=Intel(R) Iris(TM) Xe; external memory=yes; external semaphore=no\n"
            b"GPU presentation Vulkan device: Radeon; UUID=aaa111\n"
            b"GPU presentation OpenGL device UUID=bbb222\n" + b"x" * 600000 +
            b"\nGPU decode confirmed: C:/private/video.mp4\xff\n"
            b"GPU presentation composition: Wait for presentation transfer: VK_ERROR_DEVICE_LOST\n"
            b"Vulkan decode trace 46 OS-thread=0x123 vkQueueSubmit begin\n")
        (self.root / "openshot-qt.log").write_text("Starting new session\nDEBUG ui: UI action actionPlay\n")
        (self.root / "python-fault.log").write_text('  File "/private/editor.py", line 48 in play\n')
        self.launch()
        self.assertIn("editor.py", (self.root / "openshot-qt.log.1").read_text())
        self.assertGreater((self.root / "libopenshot.log.1").stat().st_size, 600000)
        sentry._system = {"gpu": "Current GPU"}
        sentry._pending = exceptions.previous_session
        sentry.report_previous_session()
        sentry.report_previous_session()
        sentry.sdk.capture_event.assert_called_once()
        event = sentry.sdk.capture_event.call_args[0][0]
        event["breadcrumbs"] = {"values": ["current session"]}
        event["threads"] = {"values": ["current stack"]}
        event["extra"] = {"sys.argv": ["private.osp"]}
        sentry.enrich_event(event)
        for key in ("breadcrumbs", "threads", "extra"):
            self.assertNotIn(key, event)
        self.assertEqual(event["release"], "openshot@4.3.0")
        self.assertEqual(event["tags"]["gpu"], "Radeon")
        self.assertEqual(event["tags"]["gl_renderer"], "Intel(R) Iris(TM) Xe")
        self.assertEqual(event["tags"]["gpu_match"], "no")
        self.assertEqual(event["tags"]["vk_error"], "VK_ERROR_DEVICE_LOST")
        trace = event["contexts"]["previous_session"]
        self.assertEqual(trace["ui_actions"], ["actionPlay"])
        self.assertEqual(trace["python_stack"], [{"filename": "editor.py", "lineno": 48, "function": "play"}])
        self.assertIn("vkQueueSubmit begin", trace["gpu_steps"])
        for value in ("aaa111", "bbb222", "private", "video.mp4", "09:10:11"):
            self.assertNotIn(value, json.dumps(event))
        ordinary = sentry.enrich_event({})
        self.assertEqual(ordinary["tags"]["gpu"], "Current GPU")
        self.assertNotIn("previous_session", ordinary["contexts"])

    def test_native_stack_and_driver_warning(self):
        trace = exceptions.evidence(
            "GPU image upload unavailable; using CPU (100 failures): bad allocation\n"
            "---- Unhandled Exception: Stack Trace ----\n"
            "/private/libopenshot.so Timeline::GetFrame + 0x15\n---- End of Stack Trace ----", "")
        self.assertEqual(trace["upload_failures"], 100)
        self.assertEqual(trace["stack"], ["libopenshot.so Timeline::GetFrame + 0x15"])

    def test_shutdown_and_os_session_end_are_separate_from_editing_sessions(self):
        closing = "INFO main_window: ---------------- Shutting down -----------------\n"
        cases = (("INFO app: ready\n", None, "no fault recorded"),
                 (closing, "shutdown", "no fault recorded during shutdown"),
                 ("INFO app: OS session ending\n" + closing, "os-session-end",
                  "no fault recorded after OS session end"))
        for ui, phase, summary in cases:
            trace = exceptions.evidence("", ui)
            self.assertEqual(trace.get("phase"), phase)
            sentry._pending = {"trace": trace}
            sentry.report_previous_session()
            event = sentry.sdk.capture_event.call_args[0][0]
            self.assertEqual(event["message"], "Unexpected shutdown — " + summary)
            self.assertEqual(event["tags"].get("phase"), phase)
        # A recorded fault keeps its own title; the phase is only a tag.
        sentry._pending = {"trace": dict(exceptions.evidence("", closing), exception_code="0xC0000005")}
        sentry.report_previous_session()
        event = sentry.sdk.capture_event.call_args[0][0]
        self.assertEqual(event["message"], "Unexpected shutdown — native fault 0xC0000005")
        self.assertEqual(event["tags"]["phase"], "shutdown")

    def test_opt_out_never_queues_recovery(self):
        exceptions.previous_session = {"trace": {"vk_error": "VK_ERROR_DEVICE_LOST"}}
        sentry.configure_system({"send_metrics": False}, Mock(OPENSHOT_VERSION_FULL="1.3.0"))
        sentry.report_previous_session()
        sentry.sdk.capture_event.assert_not_called()

    def test_native_installed_before_python_even_when_already_enabled(self):
        order = []
        native = Mock()
        native.InstallCrashHandler.side_effect = lambda path: order.append("native")
        handler = exceptions.faulthandler
        handler.is_enabled.return_value = True
        handler.disable.side_effect = lambda: order.append("disable")
        handler.enable.side_effect = lambda **kwargs: order.append("python")
        with patch.object(exceptions, "_fault_log", None):
            exceptions.install_handlers(self.root, native)
            self.addCleanup(exceptions._fault_log.close)
            self.assertEqual(order, ["disable", "native", "python"])
            handler.enable.assert_called_once_with(file=exceptions._fault_log, all_threads=True)

    def test_windows_fault_includes_both_stacks_without_absolute_addresses(self):
        self.launch()
        (self.root / "native-fault.log").write_text(
            "Exception=0xc0000005\nThread=703\nInstruction=FEEDABCD\nAccess=1\n"
            "FaultAddress=DEADBEEF\ndriver.dll+0x1a9\nlibopenshot.dll+0x324\n")
        (self.root / "python-fault.log").write_text(
            'Windows fatal exception: access violation\n  File "C:\\private\\video_widget.py", line 52 in paintGL\n')
        self.launch()
        sentry._pending = exceptions.previous_session
        sentry.report_previous_session()
        event = sentry.sdk.capture_event.call_args[0][0]
        trace = event["contexts"]["previous_session"]
        self.assertEqual(trace["python_stack"], [{"filename": "video_widget.py", "lineno": 52, "function": "paintGL"}])
        self.assertEqual(trace["fault_thread"], "703")
        self.assertEqual(event["tags"]["exception_code"], "0xc0000005")
        self.assertEqual(event["tags"]["access"], "write")
        self.assertIn("driver.dll+0x1a9", event["fingerprint"])
        frames = event["exception"]["values"][0]["stacktrace"]["frames"]
        self.assertEqual(frames[0]["function"], "libopenshot.dll+0x324")
        for value in ("private", "FEEDABCD", "DEADBEEF"):
            self.assertNotIn(value, json.dumps(event))
        self.assertIn("DEADBEEF", (self.root / "libopenshot.log.1").read_text())
        self.assertEqual(exceptions.recovery_category(trace), "native-crash")
        self.assertEqual(exceptions.recovery_category({}), "unexpected-shutdown")

    def test_complete_local_fault_logs_and_bounded_report(self):
        self.launch()
        for name, log, header in (
                ("native", "libopenshot", b"Signal=11\ndriver.dll+0x123\n"),
                ("python", "openshot-qt", b'  File "preview.py", line 42 in render\n')):
            raw = header + b"\xff\r\n" + b"x" * exceptions._LOG_BYTES + b"private tail"
            (self.root / (name + "-fault.log")).write_bytes(raw)
            (self.root / (log + ".log")).write_bytes(b"original")
        self.launch()
        for name, log in (("native", "libopenshot"), ("python", "openshot-qt")):
            raw = (self.root / (name + "-fault.log")).read_bytes()
            self.assertEqual((self.root / (log + ".log.1")).read_bytes(), b"original\n" + raw + b"\n")
        trace = exceptions.previous_session["trace"]
        self.assertEqual(trace["stack"], ["driver.dll+0x123"])
        self.assertEqual(trace["python_stack"][0]["function"], "render")
        self.assertNotIn("private tail", json.dumps(trace))

    def test_python_stack_selects_current_thread_before_limiting_frames(self):
        text = ('Thread 0x11 (most recent call first):\n' + '  File "wait.py", line 1 in wait\n' * 30 +
                'Current thread 0x22 (most recent call first):\n'
                '  File "paint.py", line 9 in draw\n  File "ui/main.py", line 5 in main\n'
                'Thread 0x33 (most recent call first):\n  File "other.py", line 1 in poll\n')
        self.assertEqual([f["function"] for f in exceptions.python_frames(text)], ["draw", "main"])

    def test_python_exception_has_structured_sentry_frames_in_call_order(self):
        self.launch()
        (self.root / "python-fault.log").write_text(
            'Traceback (most recent call last):\n  File "first.py", line 1, in run\n'
            'ValueError: previous exception\n'
            'Traceback (most recent call last):\n  File "launch.py", line 4, in <module>\n'
            '  File "/private/view.py", line 9, in draw\nRuntimeError: private details\n')
        self.launch()
        sentry._pending = exceptions.previous_session
        sentry.report_previous_session()
        event = sentry.sdk.capture_event.call_args[0][0]
        frames = event["exception"]["values"][0]["stacktrace"]["frames"]
        self.assertEqual(frames, [{"filename": "launch.py", "lineno": 4, "function": "<module>"},
                                  {"filename": "view.py", "lineno": 9, "function": "draw"}])
        self.assertIn("view.py:9 in draw", event["fingerprint"])
        self.assertNotIn("private", json.dumps(event))

    def test_incomplete_legacy_trace_does_not_capture_log_lines(self):
        trace = exceptions.evidence("---- Unhandled Exception: Stack Trace ----\n???\n"
                                    "Loading /private/movie.osp\nGPU presentation: VK_ERROR_DEVICE_LOST", "")
        self.assertEqual(trace["vk_error"], "VK_ERROR_DEVICE_LOST")
        self.assertNotIn("stack", trace)

    def test_unsymbolized_frames_exclude_absolute_addresses(self):
        trace = exceptions.native_evidence("/usr/bin/python3[0xdeadbeef]\n"
                                           "0  OpenShot Video Editor  0x4000 0x3000 + 4096\n")
        self.assertEqual(trace["stack"], ["python3", "OpenShot Video Editor+4096"])
        self.assertEqual(sentry._native_signature(trace["stack"]), "OpenShot Video Editor+4096")

    def test_posix_native_frames_are_sanitized(self):
        trace = exceptions.native_evidence(
            "Signal=11\nThread=900\n/private/libc.so.6(raise+0x10) [0x701a]\n"
            "/private path/libdriver.so(+0xd34)[0x8001]\n"
            "/private/libopenshot.so.34(Render+0x41) [0x9981]\n")
        self.assertEqual(trace["signal"], "11")
        self.assertEqual(sentry._native_signature(trace["stack"]), "libdriver.so+0xd34")
        self.assertNotIn("private", str(trace))
        self.assertNotIn("0x8001", str(trace))
        mac = exceptions.native_evidence("0  libopenshot.dylib  0x004430d0 Render + 12\n")
        self.assertEqual(mac["stack"], ["libopenshot.dylib!Render+12"])
