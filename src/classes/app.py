"""
 @file
 @brief This file creates the QApplication, and displays the main window
 @author Noah Figg <eggmunkee@hotmail.com>
 @author Jonathan Thomas <jonathan@openshot.org>
 @author olivier Girard <eolinwen@gmail.com>

 @section LICENSE

 Copyright (c) 2008-2018 OpenShot Studios, LLC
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

import atexit
import sys
import os
import platform
import traceback
import json

from qt_api import QT_API, QT_VERSION_STR, BINDING_VERSION_STR, Qt, Slot
from qt_api import QApplication, QMessageBox, QTimer
from qt_api import request_android_storage_permission_if_needed
from qt_api import delete as delete_qt_object


def get_app():
    """ Get the current QApplication instance of OpenShot """
    return QApplication.instance()


def get_settings():
    """Get a reference to the app's settings object"""
    return get_app().get_settings()


class StartupError:
    """ Store and later display an error encountered during setup"""
    levels = {
        "warning": QMessageBox.warning,
        "error": QMessageBox.critical,
    }

    def __init__(self, title="", message="", level="warning"):
        """Create an error message object, populated with details"""
        self.title = title
        self.message = message
        self.level = level

    def show(self):
        """Display the stored error message"""
        box_call = self.levels[self.level]
        box_call(None, self.title, self.message)
        if self.level == "error":
            sys.exit()


class OpenShotApp(QApplication):
    """The primary QApplication subclass for OpenShot."""

    def __init__(self, *args, **kwargs):
        self.mode = kwargs.pop("mode", None)
        super().__init__(*args, **kwargs)
        self.args = super().arguments()
        self.errors = []

        try:
            # Import modules
            from classes import info
            from classes.logger import log, reroute_output

            # Log the session's start
            if self.mode != "unittest":
                import time
                log.info("-" * 48)
                log.info(time.asctime().center(48))
                log.info('Starting new session'.center(48))

            log.debug("Command line: %s", self.args)

            from classes import settings, project_data, updates, sentry
            import openshot

            # Re-route stdout and stderr to logger
            if self.mode != "unittest":
                reroute_output()

        except ImportError as ex:
            tb = traceback.format_exc()
            log.error('OpenShotApp::Import Error', exc_info=1)
            self.errors.append(StartupError(
                "Import Error",
                "Module: %(name)s\n\n%(tb)s" % {"name": ex.name, "tb": tb},
                level="error"))
            # Stop launching
            raise
        except Exception:
            log.error('OpenShotApp::Init Error', exc_info=1)
            sys.exit()

        self.info = info

        # Log some basic system info
        self.log = log
        # Clear any stale override cursor (can suppress widget cursors in some Qt bindings)
        try:
            while QApplication.overrideCursor():
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            log.debug("Failed to clear stale override cursor: %s", exc, exc_info=True)
        self.show_environment(info, openshot)
        if self.mode != "unittest":
            self.check_libopenshot_version(info, openshot)

        # Init data objects
        self.settings = settings.SettingStore(parent=self)
        self.settings.load()
        from classes.gpu_settings import apply_gpu_preferences
        from classes.gpu_diagnostics import DEBUG_VARIABLES
        gpu_environment_overrides = {key: os.environ[key] for key in
                                     ('OPENSHOT_RENDER_BACKEND', 'OPENSHOT_VULKAN_DEVICE') + DEBUG_VARIABLES
                                     if key in os.environ}
        apply_gpu_preferences(self.settings, native=openshot)
        diagnostics = getattr(self, 'gpu_diagnostics', None)
        if diagnostics:
            diagnostics.environ = dict(os.environ)
            diagnostics.environment_overrides = gpu_environment_overrides
            diagnostics.event('effective settings', backend=os.environ.get('OPENSHOT_RENDER_BACKEND'),
                              device=os.environ.get('OPENSHOT_VULKAN_DEVICE', 'automatic'),
                              environment_overrides=gpu_environment_overrides)
        from classes.gpu_metrics import GpuMeasurements
        self.gpu_measurements = GpuMeasurements(openshot, getattr(self, 'gpu_diagnostics', None))
        assets_path = info.configure_asset_defaults(self.settings.get("unsaved-assets-path"))
        log.info("Unsaved project assets: %s", assets_path)
        if self.mode != "unittest":
            from classes import log_config, logger_libopenshot
            logger_libopenshot.configure(
                self.settings.get("debug-mode"), initialize=True,
                ui_debug=self.settings.get("debug-ui"))
            if log_config.recovery and hasattr(openshot, "Logger"):
                self.recovery_log_timer = QTimer(self)
                self.recovery_log_timer.timeout.connect(logger_libopenshot.rotate_recovery_log)
                self.recovery_log_timer.start(5000)
                self.aboutToQuit.connect(self.recovery_log_timer.stop)
            self.aboutToQuit.connect(logger_libopenshot.close)
        self.project = project_data.ProjectDataStore()
        self.updates = updates.UpdateManager()
        # It is important that the project is the first listener if the key gets update
        self.updates.add_listener(self.project)
        self.updates.reset()

        # Set location of OpenShot program (for libopenshot)
        openshot.Settings.Instance().PATH_OPENSHOT_INSTALL = info.PATH

        # Set BABL extensions path
        babl_ext_path = os.path.join(info.PATH, "lib", "babl-ext")
        log.info(f"checking babl_ext_path: {babl_ext_path}")
        if os.path.exists(babl_ext_path):
            os.environ["BABL_PATH"] = babl_ext_path
            log.info(f"setting BABL_PATH: {babl_ext_path}")

        # Check to disable sentry
        if self.mode == "unittest" or not self.settings.get('send_metrics'):
            sentry.disable_tracing()

        if self.mode != "unittest":
            try:
                sentry.configure_system(self.settings, openshot)
                if diagnostics:
                    diagnostics.on_snapshot = sentry.update_gpu
            except Exception:
                log.warning("Could not collect diagnostic metadata", exc_info=True)

        # Empty window
        self.window = None

        # Instantiate Theme Manager (Singleton)
        from themes.manager import ThemeManager
        self.theme_manager = ThemeManager(self)

    def show_environment(self, info, openshot):
        log = self.log
        try:
            log.info("-" * 48)
            log.info(("OpenShot (version %s)" % info.SETUP['version']).center(48))
            log.info("-" * 48)

            log.info("openshot-qt version: %s" % info.VERSION)
            from classes.distribution import distribution_label
            log.info("distribution: %s", distribution_label())
            log.info("libopenshot version: %s" % openshot.OPENSHOT_VERSION_FULL)
            from classes.gpu_diagnostics import GpuDiagnostics
            self.gpu_diagnostics = GpuDiagnostics(openshot, log)
            self.gpu_diagnostics.log_startup()
            log.info("platform: %s" % platform.platform())
            log.info("processor: %s" % platform.processor())
            log.info("machine: %s" % platform.machine())
            log.info("python version: %s" % platform.python_version())
            log.info("qt binding: %s (Qt %s, binding %s)" % (QT_API, QT_VERSION_STR, BINDING_VERSION_STR))

            # Look for frozen version info
            version_path = os.path.join(info.PATH, "settings", "version.json")
            if os.path.exists(version_path):
                with open(version_path, "r", encoding="UTF-8") as f:
                    version_info = json.loads(f.read())
                    log.info("Frozen version info from build server:\n%s" %
                             json.dumps(version_info, indent=4, sort_keys=True))

        except Exception:
            log.debug("Error displaying dependency/system details", exc_info=1)

    def check_libopenshot_version(self, info, openshot):
        """Detect minimum libopenshot version"""
        _ = self._tr
        ver = openshot.OPENSHOT_VERSION_FULL
        min_ver = info.MINIMUM_LIBOPENSHOT_VERSION
        if ver >= min_ver:
            return True

        self.errors.append(StartupError(
            _("Wrong Version of libopenshot Detected"),
            _("<b>Version %(minimum_version)s is required</b>, "
              "but %(current_version)s was detected. "
              "Please update libopenshot or download our latest installer.") % {
                "minimum_version": min_ver,
                "current_version": ver,
                },
            level="error",
        ))

    @staticmethod
    def _show_main_window(window):
        """Map the final window geometry, then restore its serialized dock state."""
        state = window.windowState()
        window.show()
        if state & Qt.WindowFullScreen:
            QTimer.singleShot(
                0, lambda: (window.showNormal(), window.showFullScreen()))
        elif state & Qt.WindowMaximized:
            QTimer.singleShot(
                0, lambda: (window.showNormal(), window.showMaximized()))
        restore_state = getattr(window, "_restore_saved_window_state", None)
        if callable(restore_state):
            QTimer.singleShot(100, restore_state)

    def gui(self, preserve_session=False):
        """
        Initialize GUI and main window.
        :return: bool: True if the GUI has no errors, False if we fail to initialize the GUI
        """
        from classes import language, sentry

        _ = self._tr
        info = self.info
        log = self.log

        # Init translation system
        language.init_language()
        sentry.set_tag("locale", info.CURRENT_LANGUAGE)

        # Test for permission issues (and display message if needed)
        try:
            log.debug("Testing write access to user directory")
            # Create test paths
            TEST_PATH_DIR = os.path.join(info.USER_PATH, 'PERMISSION')
            TEST_PATH_FILE = os.path.join(TEST_PATH_DIR, 'test.osp')
            os.makedirs(TEST_PATH_DIR, exist_ok=True)
            with open(TEST_PATH_FILE, 'w') as f:
                f.write('{}')
                f.flush()
            # Delete test paths
            os.unlink(TEST_PATH_FILE)
            os.rmdir(TEST_PATH_DIR)
        except PermissionError as ex:
            log.error('Failed to create file %s', TEST_PATH_FILE, exc_info=1)
            self.errors.append(StartupError(
                _("Permission Error"),
                _("%(error)s. Please delete <b>%(path)s</b> and launch OpenShot again.") % {
                    "error": str(ex),
                    "path": info.USER_PATH,
                    },
                level="error",
            ))

        # Display any outstanding startup messages
        self.show_errors()

        # Track which dockable window received a context menu
        self.context_menu_object = None

        # Create main window
        from windows.main_window import MainWindow
        log.debug("Creating main interface window")
        self.window = MainWindow()
        diagnostics = getattr(self, "gpu_diagnostics", None)
        if diagnostics:
            diagnostics.start_probe()
            self.gpu_diagnostics_timer = QTimer(self)
            self.gpu_diagnostics_timer.setInterval(30000)
            self.gpu_diagnostics_timer.timeout.connect(diagnostics.log_summary)
            self.gpu_diagnostics_timer.start()
            self.aboutToQuit.connect(diagnostics.log_summary)

        # Check for gui launch failures
        if self.mode == "quit":
            self.window.close()
            return False

        # Reflect existing history when attaching a GUI to a CLI session.
        self.updates.update_watchers()

        # Connect our exit signals
        self.aboutToQuit.connect(self.cleanup)

        # Show the main window using the state restored from saveGeometry().
        self._show_main_window(self.window)

        # Publish a local automation session after the editor is initialized.
        # Failure to start automation must not prevent ordinary GUI editing.
        try:
            from classes.agent.host import SessionServer
            if not getattr(self, 'agent_server', None):
                self.agent_server = SessionServer(self)
        except Exception:
            log.exception("Unable to start local agent session")

        # On Android, prompt for All Files Access once the window is visible so
        # the permission is in place before the user first taps Import Files.
        QTimer.singleShot(500, request_android_storage_permission_if_needed)

        if preserve_session:
            return True

        args = self.args
        if len(args) < 2:
            # Recover backup file (this can't happen until after the Main Window has completely loaded)
            self.window.RecoverBackup.emit()
            return True

        log.info('Process command-line arguments: %s', args[1:])

        # Auto load project if passed as argument
        if args[1].endswith(".osp"):
            self.window.OpenProjectSignal.emit(args[1])
            return True

        # Start a new project and auto import any media files
        self.project.load("")
        for arg in args[1:]:
            self.window.filesView.add_file(arg)
        return True

    def settings_load_error(self, filepath=None):
        """Use QMessageBox to warn the user of a settings load issue"""
        _ = self._tr
        self.errors.append(StartupError(
            _("Settings Error"),
            _("Error loading settings file: %(file_path)s. Settings will be reset.") % {
                "file_path": filepath
                },
            level="warning",
        ))

    def get_settings(self):
        if not hasattr(self, "settings"):
            return None
        return self.settings

    def show_errors(self):
        count = len(self.errors)
        if count > 0:
            self.log.warning("Displaying %d startup messages", count)
        while self.errors:
            error = self.errors.pop(0)
            error.show()

    def _tr(self, message):
        return self.translate("", message)

    @Slot()
    def cleanup(self):
        """aboutToQuit signal handler for application exit"""
        self.log.debug("Saving settings in app.cleanup")
        if getattr(self, "window", None):
            try:
                self.window._shutdown()
            except Exception:
                self.log.warning("Window shutdown raised during app cleanup.", exc_info=1)
        try:
            self.settings.save()
        except Exception:
            self.log.error("Couldn't save user settings on exit.", exc_info=1)


@atexit.register
def onLogTheEnd():
    """ Log when the primary Qt event loop ends """
    try:
        from classes.logger import log
        import time
        log.info("OpenShot's session ended".center(48))
        log.info(time.asctime().center(48))
        log.info("=" * 48)
    except Exception:
        import logging
        log = logging.getLogger(".")
        log.debug('Failed to write session ended log', exc_info=1)


@atexit.register
def destroy_main_window():
    """Destroy the main window before PyQt5 sweeps up Qt objects at exit.

    PyQt5 deletes every remaining Qt object when the interpreter exits. Leaving
    the whole window to that sweep intermittently crashes it, so tear the
    window down here first. This runs before PyQt5's handler because it was
    registered after the binding was imported.
    """
    if QT_API != "pyqt5":
        return
    try:
        delete_qt_object(getattr(get_app(), "window", None))
    except Exception:
        pass
