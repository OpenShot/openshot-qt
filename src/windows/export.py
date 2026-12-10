"""
 @file
 @brief This file loads the Video Export dialog (i.e where is all preferences)
 @author Jonathan Thomas <jonathan@openshot.org>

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
import copy
import functools
import math
import locale
import os
import time
import tempfile
import math

import openshot

# Try to get the security-patched XML functions from defusedxml
try:
    from defusedxml import minidom as xml
except ImportError:
    from xml.dom import minidom as xml

from xml.parsers.expat import ExpatError

from qt_api import Qt, QCoreApplication, QTimer, QSize, QPoint, QSignalBlocker, pyqtSignal, pyqtSlot
from qt_api import (
    QMessageBox, QDialog, QDialogButtonBox, QPushButton, QWidget, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox,
    get_existing_directory,
)
from qt_api import QColor, QIcon, QPalette
from functools import partial
from classes import info, tabstops
from classes import ui_util
from classes.export_settings import encoder_support, preferred_export_codec, cached_encoder_capabilities, configure_export_background
from classes import hardware_rc, openshot_rc  # pylint: disable=unused-import  # Registers Qt resources.
from classes.logger import log
from classes.app import get_app
from classes.metrics import track_metric_screen, track_metric_error
from classes.query import File
from windows.confetti import celebrate_export
from windows.export_result import ExportResultTab, export_details
from windows.export_validation_ui import ExportValidationUI
from windows.views.hardware_combo import set_hardware_item, export_choice_label, backend_badge, backend_technology

import json

MAX_FPS_SPINBOX_VALUE = 2147483647


def add_target_item(combo, data, label, codec, backend, reason):
    """Append a target with its CPU/GPU badge. data is the preset title, or None
    for advanced settings that match no preset."""
    _ = get_app()._tr
    mode = "cpu" if backend == "cpu" else "gpu"
    combo.setIconSize(QSize(64, 22))
    combo.addItem(QIcon(":/hardware/%s.svg" % mode), label, data)
    index = combo.count() - 1
    route = backend_badge(backend, _)
    technology = backend_technology(backend)
    tooltip = "%s: %s" % (codec or "Video disabled", reason)
    if route:
        tooltip = "%s · %s\n%s" % (route, technology, tooltip)
    combo.setItemData(index, tooltip, Qt.ToolTipRole)
    combo.setItemData(index, tooltip, Qt.AccessibleDescriptionRole)
    description = _("Software encoding") if mode == "cpu" else _("Hardware encoding")
    secondary = " · ".join(part for part in (
        description, route if route != 'Cross-platform' else '', technology) if part)
    set_hardware_item(combo, index, mode, label, route, secondary)
    return index


class Export(QDialog):
    """ Export Dialog """

    # Path to ui file
    ui_path = os.path.join(info.PATH, 'windows', 'ui', 'export.ui')

    ExportStarted = pyqtSignal(str, int, int)
    ExportFrame = pyqtSignal(str, int, int, int, str)
    ExportEnded = pyqtSignal(str)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Load UI from designer & init
        ui_util.load_ui(self, self.ui_path)
        ui_util.init_ui(self)
        self._setup_toolbox_tab_order()
        self.exportTabs.tabBar().setFocusPolicy(Qt.StrongFocus)

        # get translations & settings
        _ = get_app()._tr
        self.s = get_app().get_settings()

        track_metric_screen("export-screen")

        # Dynamically load tabs from settings data
        self.settings_data = self.s.get_all_settings()

        # Add buttons to interface
        self.cancel_button = QPushButton(_('Cancel'))
        self.cancel_button.setObjectName("cancelButton")
        self.export_button = QPushButton(_('Export Video'))
        self.export_button.setObjectName("acceptButton")
        self.restoring_defaults = False
        self.restore_defaults_button.clicked.connect(self.restore_defaults)

        self.buttonBox.addButton(self.export_button, QDialogButtonBox.AcceptRole)
        self.buttonBox.addButton(self.cancel_button, QDialogButtonBox.RejectRole)
        self.exporting = False
        # Created when an export ends, as a third tab (success summary or error)
        self.result_tab = None
        self.export_elapsed = None
        self.export_gpu_snapshot = {}
        self.export_encoder = None
        self.feedback_pending = False
        self.vbr = {}
        self.abr = {}

        # Pause playback
        get_app().window.PauseSignal.emit()

        # Hide audio channels
        self.lblChannels.setVisible(False)
        self.txtChannels.setVisible(False)

        # Opening the dialog only needs metadata. Readers, cache eviction and
        # high-quality rendering are reserved for an actual export.
        self.old_cache_object = None
        self.cache_thread = None
        self._export_resources_claimed = False
        if not self.load_export_timeline(load_project=False):
            return

        # Default export path
        recommended_path = self.s.getDefaultPath(self.s.actionType.EXPORT)
        self.txtExportFolder.setText(recommended_path)

        # Is this a saved project?
        if not get_app().project.current_filepath:
            # Not saved yet
            self.txtFileName.setText(_("Untitled Project"))
        else:
            # Yes, project is saved
            # Get just the filename
            filename = os.path.basename(get_app().project.current_filepath)
            filename = os.path.splitext(filename)[0]
            self.txtFileName.setText(filename)

        # Default image type
        self.txtImageFormat.setText("-%05d.png")

        # Loop through Export To options
        export_options = [_("Video & Audio"), _("Video Only"), _("Audio Only"), _("Image Sequence")]
        for option in export_options:
            # append profile to list
            self.cboExportTo.addItem(option)

        # Add channel layouts
        self.channel_layout_choices = []
        for layout in [(openshot.LAYOUT_MONO, _("Mono (1 Channel)")),
                       (openshot.LAYOUT_STEREO, _("Stereo (2 Channel)")),
                       (openshot.LAYOUT_SURROUND, _("Surround (3 Channel)")),
                       (openshot.LAYOUT_5POINT1, _("Surround (5.1 Channel)")),
                       (openshot.LAYOUT_7POINT1, _("Surround (7.1 Channel)"))]:
            log.info(layout)
            self.channel_layout_choices.append(layout[0])
            self.cboChannelLayout.addItem(layout[1], layout[0])

        self.txtFrameRateNum.setMaximum(MAX_FPS_SPINBOX_VALUE)
        self.txtFrameRateDen.setMaximum(MAX_FPS_SPINBOX_VALUE)

        # Connect signals
        self.btnBrowse.clicked.connect(functools.partial(self.btnBrowse_clicked))
        self.cboSimpleProjectType.currentIndexChanged.connect(
            functools.partial(self.cboSimpleProjectType_index_changed, self.cboSimpleProjectType))
        self.cboProfile.currentIndexChanged.connect(functools.partial(self.cboProfile_index_changed, self.cboProfile))
        self.cboSimpleTarget.currentIndexChanged.connect(
            functools.partial(self.cboSimpleTarget_index_changed, self.cboSimpleTarget))
        self.cboSimpleVideoProfile.currentIndexChanged.connect(
            functools.partial(self.cboSimpleVideoProfile_index_changed, self.cboSimpleVideoProfile))
        self.cboSimpleQuality.currentIndexChanged.connect(
            functools.partial(self.cboSimpleQuality_index_changed, self.cboSimpleQuality))
        self.cboChannelLayout.currentIndexChanged.connect(self.updateChannels)
        self.ExportFrame.connect(self.updateProgressBar)
        self.btnBrowseProfiles.clicked.connect(self.btnBrowseProfiles_clicked)
        self.checkStartFirstClip.toggled.connect(partial(self.updateFrameRate, True))
        self.checkEndLastClip.toggled.connect(partial(self.updateFrameRate, True))

        self.load_profiles()

        # ********* Simple Project Type **********
        # load the simple project type dropdown
        presets = []

        for preset_folder in [info.EXPORT_PRESETS_PATH, info.USER_PRESETS_PATH]:
            for file in os.listdir(preset_folder):
                preset_path = os.path.join(preset_folder, file)
                try:
                    xmldoc = xml.parse(preset_path)
                    type = xmldoc.getElementsByTagName("type")
                    presets.append(_(type[0].childNodes[0].data))

                except ExpatError as e:
                    # This indicates an invalid Preset file - display an error and continue
                    log.error("Failed to parse file '%s' as a preset: %s" % (preset_path, e))

        # Add first project type (always add this one first)
        all_formats_text = _("All Formats")
        self.cboSimpleProjectType.addItem(all_formats_text, all_formats_text)

        # Add remaining project types (exclude duplicates)
        presets = list(set(presets))
        for item in sorted(presets):
            if item != all_formats_text:
                self.cboSimpleProjectType.addItem(item, item)

        # Always select 'All Formats' option
        self.cboSimpleProjectType.setCurrentIndex(0)

        # Populate all profiles
        self.populateAllProfiles(get_app().project.get(['profile']))

        # Connect framerate signals
        self.txtFrameRateNum.valueChanged.connect(self.updateFrameRate)
        self.txtFrameRateDen.valueChanged.connect(self.updateFrameRate)
        self.txtWidth.valueChanged.connect(self.updateFrameRate)
        self.txtHeight.valueChanged.connect(self.updateFrameRate)
        self.txtSampleRate.valueChanged.connect(self.updateFrameRate)
        self.txtChannels.valueChanged.connect(self.updateFrameRate)
        self.cboChannelLayout.currentIndexChanged.connect(self.updateFrameRate)

        # Determine the length of the timeline (in frames)
        self.updateFrameRate()

        # Load previous settings (if any)
        self.load_settings()

        # Check settings as they change (outlines, section icons, and the Export button)
        self.validation = ExportValidationUI(self)
        self.encoder_probe_timer = QTimer(self)
        self.encoder_probe_timer.setInterval(250)
        self.encoder_probe_timer.timeout.connect(self._refresh_encoder_choices)
        self._encoder_initial_settings = self.validation.current_settings()
        self._encoder_saved_settings = bool(get_app().project.get("export_settings"))
        if cached_encoder_capabilities(get_app())['state'] in ('not checked', 'checking'):
            self.encoder_probe_timer.start()

        self.exportTabs.currentChanged.connect(self._apply_tab_order)
        self.toolBox.currentChanged.connect(self._apply_tab_order)
        self._apply_tab_order()
        self.txtFileName.setFocus()

    def _apply_tab_order(self):
        current_tab = self.exportTabs.currentWidget()
        if current_tab is None:
            current_tab = self.exportTabs.widget(self.exportTabs.currentIndex())
        if current_tab is None:
            return

        ordered = [
            self.txtFileName,
            self.txtExportFolder,
            self.btnBrowse,
            self.exportTabs,
        ]

        if current_tab is self.Advanced:
            tab_widgets = self._collect_toolbox_tab_order(self.toolBox)
        else:
            tab_widgets = tabstops.collect_focusable_from_layout(
                current_tab.layout(), self, include_hidden=True
            )

        ordered.extend(tab_widgets)

        ordered.extend(
            [
                self.restore_defaults_button,
                self.cancel_button,
                self.export_button,
            ]
        )

        def _apply_and_wrap():
            ordered_unique = []
            seen = set()
            for widget in ordered:
                if widget is None or widget in seen:
                    continue
                ordered_unique.append(widget)
                seen.add(widget)

            for first, second in zip(ordered_unique, ordered_unique[1:]):
                tabstops.safe_set_tab_order(first, second)

            # Wrap back to the first field after the last visible button.
            first_visible = ordered_unique[0] if ordered_unique else None
            for last_visible in reversed(ordered_unique):
                if last_visible.isVisibleTo(self) and last_visible.isEnabled():
                    break
            else:
                last_visible = None

            if first_visible and last_visible:
                tabstops.safe_set_tab_order(last_visible, first_visible)

            self._tab_order_list = [
                w for w in ordered_unique
                if w.isVisibleTo(self) and w.isEnabled() and w.focusPolicy() != Qt.NoFocus
            ]

        QTimer.singleShot(0, _apply_and_wrap)

    def restore_defaults(self):
        """
        Restore defaults by closing and reopening the dialog.
        """
        # Clear the saved settings
        get_app().updates.ignore_history = True
        get_app().updates.update(["export_settings"], None)
        get_app().updates.ignore_history = False

        log.info("Cleared last-export_settings.")

        # Close the current dialog
        self.restoring_defaults = True
        self.close()

        # Re-open the export dialog (calling the dialog anew)
        QTimer.singleShot(0, get_app().window.actionExportVideo.trigger)

    def getProfilePath(self, profile_name):
        """Get the profile path that matches the name"""
        if profile_name in self.profile_paths:
            return self.profile_paths[profile_name]
        for profile, path in self.profile_paths.items():
            if profile_name in profile:
                return path

    def getProfileName(self, profile_path):
        """Get the profile name that matches the name"""
        for profile, path in self.profile_paths.items():
            if profile_path == path:
                return profile

    @pyqtSlot(str, int, int, int, str)
    def updateProgressBar(self, title_message, start_frame, end_frame, current_frame, format_of_progress_string):
        """Update progress bar during exporting"""
        if end_frame - start_frame > 0:
            percentage_string = format_of_progress_string % (( current_frame - start_frame ) / ( end_frame - start_frame ) * 100)
        else:
            percentage_string = "100%"
        self.progressExportVideo.setValue(int(current_frame))
        self.progressExportVideo.setFormat(percentage_string)
        self.setWindowTitle("%s %s" % (percentage_string, title_message))

    def updateChannels(self, *_args):
        """Update the # of channels to match the channel layout"""
        log.info("updateChannels")
        channels = self.txtChannels.value()
        channel_layout = self.cboChannelLayout.currentData()

        if channel_layout == openshot.LAYOUT_MONO:
            channels = 1
        elif channel_layout == openshot.LAYOUT_STEREO:
            channels = 2
        elif channel_layout == openshot.LAYOUT_SURROUND:
            channels = 3
        elif channel_layout == openshot.LAYOUT_5POINT1:
            channels = 6
        elif channel_layout == openshot.LAYOUT_7POINT1:
            channels = 8

        # Update channels to match layout
        self.txtChannels.setValue(channels)

    def updateFrameRate(self, *args, set_limits=True):
        """Callback for changing the frame rate"""
        # Qt change signals may pass the new value/index. Treat those as
        # signal payloads, not as the internal set_limits flag.
        if args and isinstance(args[0], bool):
            set_limits = args[0]
            args = args[1:]
        elif not isinstance(set_limits, bool):
            set_limits = True

        self.update_frame_rate_display()

        # Adjust the main timeline reader
        self.timeline.info.width = self.txtWidth.value()
        self.timeline.info.height = self.txtHeight.value()
        self.timeline.info.fps.num = self.txtFrameRateNum.value()
        self.timeline.info.fps.den = self.txtFrameRateDen.value()
        self.timeline.info.sample_rate = self.txtSampleRate.value()
        self.timeline.info.channels = self.txtChannels.value()
        channel_layout = self.cboChannelLayout.currentData()
        # Clearing/repopulating the combo emits changes without a selection.
        if channel_layout is not None:
            self.timeline.info.channel_layout = channel_layout

        # Disable audio (if not needed)
        if self.timeline.info.sample_rate == 0 or self.timeline.info.channels == 0:
            self.timeline.info.has_audio = False
        else:
            self.timeline.info.has_audio = True

        if set_limits:
            if self.checkEndLastClip.isChecked():
                # Set end frame to last clip (right edge)
                if self._export_timeline_loaded:
                    timeline_length_int = self.timeline.GetMaxFrame()
                else:
                    frames = self._export_max_time * self.timeline.info.fps.ToDouble()
                    timeline_length_int = 1 if 0 < frames < 1e-4 else math.ceil(frames - 1e-4)
            else:
                # Set end frame to project length (full timeline)
                timeline_length_int = self.timeline.info.video_length

            if self.checkStartFirstClip.isChecked():
                # Set the start frame to the first clip position
                timeline_start_int = (self.timeline.GetMinFrame() if self._export_timeline_loaded else
                                      math.floor(self._export_min_time * self.timeline.info.fps.ToDouble()) + 1)
            else:
                # Set the start frame to the start of the project (0.0)
                timeline_start_int = 1

            # Set the min and max frame numbers for this project
            self.txtStartFrame.setValue(timeline_start_int)
            self.txtEndFrame.setValue(timeline_length_int)

        # Calculate differences between editing/preview FPS and export FPS
        current_fps = get_app().project.get("fps")
        current_fps_float = float(current_fps["num"]) / float(current_fps["den"])
        new_fps_float = float(self.txtFrameRateNum.value()) / float(self.txtFrameRateDen.value())
        self.export_fps_factor = new_fps_float / current_fps_float
        self.original_fps_factor = current_fps_float / new_fps_float

    def update_frame_rate_display(self):
        """Show the current FPS fraction as a calculated float."""
        fps_den = self.txtFrameRateDen.value() or 1
        fps_float = self.txtFrameRateNum.value() / fps_den
        self.lblFrameRateValueDisplay.setText(f"= {fps_float:.2f}")

    def cboSimpleProjectType_index_changed(self, widget, index):
        selected_project = widget.itemData(index)

        # set the target dropdown based on the selected project type
        # Populate before applying a target: the first temporary entry must not
        # rebuild profiles and settings before the actual default is selected.
        was_blocked = self.cboSimpleTarget.signalsBlocked()
        blocker = QSignalBlocker(self.cboSimpleTarget)
        self.cboSimpleTarget.clear()

        # get translations
        _ = get_app()._tr

        capabilities = cached_encoder_capabilities(get_app())
        # parse the xml files and get targets that match the project type
        project_types = []
        codec_support = {}
        target_details = {}
        self.video_targets = {}
        for preset_folder in [info.EXPORT_PRESETS_PATH, info.USER_PRESETS_PATH]:
            for file in os.listdir(preset_folder):
                preset_path = os.path.join(preset_folder, file)
                try:
                    xmldoc = xml.parse(preset_path)
                    type = xmldoc.getElementsByTagName("type")

                    if _(type[0].childNodes[0].data) == selected_project:
                        titles = xmldoc.getElementsByTagName("title")
                        videocodecs = xmldoc.getElementsByTagName("videocodec")
                        for title in titles:
                            project_types.append(_(title.childNodes[0].data))
                        container_nodes = xmldoc.getElementsByTagName("videoformat")
                        container = (container_nodes[0].firstChild.data
                                     if container_nodes and container_nodes[0].firstChild else "")
                        codec_name = (videocodecs[0].firstChild.data
                                      if videocodecs and videocodecs[0].firstChild else "")
                        self.video_targets.update(
                            (_(title.childNodes[0].data), (container, codec_name)) for title in titles)
                        for codec in videocodecs:
                            codec_text = ""
                            if codec.childNodes:
                                codec_text = codec.childNodes[0].data
                            if codec_text not in codec_support:
                                codec_support[codec_text] = encoder_support(codec_text, capabilities=capabilities)
                            backend, supported, reason = codec_support[codec_text]
                            if supported:
                                for title in titles:
                                    target = _(title.childNodes[0].data)
                                    target_details[target] = (
                                        export_choice_label(target, container, codec_text, backend),
                                        codec_text, backend, reason)

                except ExpatError as e:
                    # This indicates an invalid Preset file - display an error and continue
                    log.error("Failed to parse file '%s' as a preset: %s" % (preset_path, e))

                # Free up DOM memory
                xmldoc.unlink()

        # Saved project export settings are restored after the initial defaults.
        default_codec = preferred_export_codec({
            codec for container, codec in self.video_targets.values() if container == 'mp4'},
            capabilities=capabilities)
        # Add all targets for selected project type
        preset_index = 0
        selected_preset = 0
        log.info("GPU export presets: %s", {
            codec: {"shown": supported, "reason": reason}
            for codec, (backend, supported, reason) in codec_support.items() if backend != "cpu"})
        for item in sorted(project_types):
            if item in target_details:
                row = add_target_item(self.cboSimpleTarget, item, *target_details[item])
                if capabilities['state'] in ('not checked', 'checking') and target_details[item][2] != 'cpu':
                    self.cboSimpleTarget.model().item(row).setEnabled(False)
            else:
                continue

            # Prefer a runtime-probed H.264 GPU route for a fresh export.
            if (item == _("MP4 (h.264)") if default_codec == 'libx264' else
                    self.video_targets.get(item) == ('mp4', default_codec)):
                selected_preset = preset_index

            if (selected_project == _("Transparency") and
                    self.video_targets.get(item) == ('webm', 'libvpx-vp9')):
                selected_preset = preset_index
            preset_index += 1

        # Select the preferred available target for this category
        self.cboSimpleTarget.setCurrentIndex(selected_preset)
        blocker.unblock()
        if not was_blocked:
            self.cboSimpleTarget.currentIndexChanged.emit(selected_preset)

    def _refresh_encoder_choices(self):
        if cached_encoder_capabilities(get_app())['state'] in ('not checked', 'checking'):
            return
        self.encoder_probe_timer.stop()
        pristine = (not self._encoder_saved_settings and
                    self.validation.current_settings() == self._encoder_initial_settings)
        target = self.cboSimpleTarget.currentData()
        was_blocked = self.cboSimpleTarget.blockSignals(True)
        try:
            self.cboSimpleProjectType_index_changed(self.cboSimpleProjectType, self.cboSimpleProjectType.currentIndex())
            if not pristine:
                index = self.cboSimpleTarget.findData(target)
                self.cboSimpleTarget.setCurrentIndex(index)
        finally:
            self.cboSimpleTarget.blockSignals(was_blocked)
        if pristine:
            self.cboSimpleTarget_index_changed(self.cboSimpleTarget, self.cboSimpleTarget.currentIndex())
        else:
            # Keep saved/user-edited settings, even if their encoder is unavailable.
            self.sync_video_target()

    def cboProfile_index_changed(self, widget, index):
        selected_profile_path = widget.itemData(index)
        # Clearing/repopulating the combo can emit a selection without a profile.
        if not selected_profile_path:
            return
        log.info(selected_profile_path)

        # get translations
        _ = get_app()._tr

        # Load profile
        profile = openshot.Profile(selected_profile_path)

        # Load profile settings into advanced editor
        self.txtWidth.setValue(profile.info.width)
        self.txtHeight.setValue(profile.info.height)
        self.txtFrameRateDen.setValue(profile.info.fps.den)
        self.txtFrameRateNum.setValue(profile.info.fps.num)
        self.txtAspectRatioNum.setValue(profile.info.display_ratio.num)
        self.txtAspectRatioDen.setValue(profile.info.display_ratio.den)
        self.txtPixelRatioNum.setValue(profile.info.pixel_ratio.num)
        self.txtPixelRatioDen.setValue(profile.info.pixel_ratio.den)

        # Load the interlaced options
        self.cboInterlaced.clear()
        self.cboInterlaced.addItem(_("No"), "No")
        self.cboInterlaced.addItem(_("Yes Top field first"), "Yes")
        self.cboInterlaced.addItem(_("Yes Bottom field first"), "Yes")
        if profile.info.interlaced_frame:
            self.cboInterlaced.setCurrentIndex(1)
        else:
            self.cboInterlaced.setCurrentIndex(0)

        # Load the 360° / Spherical options
        self.cboSpherical.clear()
        self.cboSpherical.addItem(_("No"), 0)
        self.cboSpherical.addItem(_("Yes"), 1)
        if hasattr(profile.info, "spherical") and profile.info.spherical:
            self.cboSpherical.setCurrentIndex(1)
        else:
            self.cboSpherical.setCurrentIndex(0)

        self.update_all_formats_bitrates()

    def sync_video_target(self):
        """Keep the displayed target and its badge consistent with the advanced video
        settings (i.e. after a fix replaces the encoder), without reapplying presets."""
        targets = getattr(self, "video_targets", {})
        combo = self.cboSimpleTarget
        actual = (self.txtVideoFormat.text().strip(), self.txtVideoCodec.text().strip())
        if targets.get(combo.currentData()) == actual:
            return
        blocked = combo.blockSignals(True)
        try:
            # Discard the previous custom display, if any.
            for index in range(combo.count() - 1, -1, -1):
                if combo.itemData(index) is None:
                    combo.removeItem(index)
            for index in range(combo.count()):
                if targets.get(combo.itemData(index)) == actual:
                    combo.setCurrentIndex(index)
                    return
            # Advanced settings need not match a named preset. Show the real encoder
            # rather than leaving an unrelated preset's title and GPU badge selected.
            backend, _supported, reason = encoder_support(actual[1], capabilities=cached_encoder_capabilities(get_app()))
            combo.setCurrentIndex(add_target_item(combo, None, "%s (%s)" % actual, actual[1], backend, reason))
        finally:
            combo.blockSignals(blocked)
            if hasattr(combo, "sync_details"):
                combo.sync_details()

    def cboSimpleTarget_index_changed(self, widget, index):
        selected_target = widget.itemData(index)
        self._transparency_settings = {}
        log.info(selected_target)

        # get translations
        _ = get_app()._tr

        # don't do anything if the combo has been cleared
        if selected_target:
            profiles_list = []
            v_l = v_m = v_h = a_l = a_m = a_h = None

            # Clear the following options (and remember current settings)
            previous_quality = self.cboSimpleQuality.currentIndex()
            if previous_quality < 0:
                previous_quality = self.cboSimpleQuality.count() - 1
            previous_profile = self.cboSimpleVideoProfile.currentText()
            if previous_profile:
                self.selected_profile = previous_profile
            self.cboSimpleVideoProfile.clear()
            self.cboSimpleQuality.clear()

            # parse the xml to return suggested profiles
            profile_index = 0
            all_profiles = False
            for preset_folder in [info.EXPORT_PRESETS_PATH, info.USER_PRESETS_PATH]:
                for file in os.listdir(preset_folder):
                    preset_path = os.path.join(preset_folder, file)
                    try:
                        xmldoc = xml.parse(preset_path)
                        title = xmldoc.getElementsByTagName("title")
                        if (_(title[0].childNodes[0].data) == selected_target and
                                _(xmldoc.getElementsByTagName("type")[0].firstChild.data) ==
                                self.cboSimpleProjectType.currentData()):
                            transparency = xmldoc.getElementsByTagName("transparency")
                            if transparency:
                                self._transparency_settings = {
                                    "preserve_alpha": True,
                                    "codec": xmldoc.getElementsByTagName("videocodec")[0].firstChild.data,
                                    "exclude_background": False,
                                    "codec_options": {option.getAttribute("name"): option.firstChild.data
                                                      for option in xmldoc.getElementsByTagName("video-option")}}
                                if self.txtImageFormat.text().strip() != "*.png":
                                    self.txtImageFormat.setText("*.png")
                            profiles = xmldoc.getElementsByTagName("projectprofile")

                            # get the basic profile
                            all_profiles = False
                            if profiles:
                                # Disable profile filter button
                                self.btnBrowseProfiles.setEnabled(False)

                                # if profiles are defined, show them
                                for profile in profiles:
                                    profiles_list.append(_(profile.childNodes[0].data))
                                profiles_list = sorted(profiles_list)
                            else:
                                # show all profiles
                                all_profiles = True

                                # Enable profile filter button
                                self.btnBrowseProfiles.setEnabled(True)
                                for profile_name in self.profile_names:
                                    profiles_list.append(profile_name)

                            # Allow targets to override the following setting (export to)
                            # Export to:  "Video & Audio", "Video Only", "Audio Only", "Image Sequence"
                            # Default to "Video & Audio" if XML export-to element missing
                            export_to_options = [_("Video & Audio"), _("Video Only"),
                                                 _("Audio Only"), _("Image Sequence")]
                            export_to = export_to_options[0]
                            if xmldoc.getElementsByTagName("export-to"):
                                export_to = _(xmldoc.getElementsByTagName("export-to")[0].childNodes[0].data)
                            if export_to in export_to_options:
                                self.cboExportTo.setCurrentIndex(export_to_options.index(export_to))

                            # get the video bit rate(s)
                            videobitrate = xmldoc.getElementsByTagName("videobitrate")
                            for rate in videobitrate:
                                v_l = rate.attributes["low"].value
                                v_m = rate.attributes["med"].value
                                v_h = rate.attributes["high"].value
                                self.vbr = {_("Low"): v_l, _("Med"): v_m, _("High"): v_h}

                            # get the audio bit rates
                            audiobitrate = xmldoc.getElementsByTagName("audiobitrate")
                            for audiorate in audiobitrate:
                                a_l = audiorate.attributes["low"].value
                                a_m = audiorate.attributes["med"].value
                                a_h = audiorate.attributes["high"].value
                                self.abr = {_("Low"): a_l, _("Med"): a_m, _("High"): a_h}

                            # get the remaining values
                            vf = xmldoc.getElementsByTagName("videoformat")
                            self.txtVideoFormat.setText(vf[0].childNodes[0].data)
                            vc = xmldoc.getElementsByTagName("videocodec")
                            if vc[0].childNodes:
                                self.txtVideoCodec.setText(vc[0].childNodes[0].data)
                            else:
                                self.txtVideoCodec.setText("")
                            sr = xmldoc.getElementsByTagName("samplerate")
                            self.txtSampleRate.setValue(int(sr[0].childNodes[0].data))
                            c = xmldoc.getElementsByTagName("audiochannels")
                            self.txtChannels.setValue(int(c[0].childNodes[0].data))
                            c = xmldoc.getElementsByTagName("audiochannellayout")

                            # check for compatible audio codec
                            ac = xmldoc.getElementsByTagName("audiocodec")
                            if ac[0].childNodes:
                                audio_codec_name = ac[0].childNodes[0].data
                                if audio_codec_name == "aac":
                                    # Determine which version of AAC encoder is available
                                    if openshot.FFmpegWriter.IsValidCodec("libfaac"):
                                        self.txtAudioCodec.setText("libfaac")
                                    elif openshot.FFmpegWriter.IsValidCodec("libvo_aacenc"):
                                        self.txtAudioCodec.setText("libvo_aacenc")
                                    elif openshot.FFmpegWriter.IsValidCodec("aac"):
                                        self.txtAudioCodec.setText("aac")
                                    else:
                                        # fallback audio codec
                                        self.txtAudioCodec.setText("ac3")
                                else:
                                    # fallback audio codec
                                    self.txtAudioCodec.setText(audio_codec_name)
                            else:
                                # no valid audio codec
                                self.txtAudioCodec.setText("")

                            for layout_index, layout in enumerate(self.channel_layout_choices):
                                if layout == int(c[0].childNodes[0].data):
                                    self.cboChannelLayout.setCurrentIndex(layout_index)
                                    break

                        # Free up DOM memory
                        xmldoc.unlink()

                    except ExpatError as e:
                        # This indicates an invalid Preset file - display an error and continue
                        log.error("Failed to parse file '%s' as a preset: %s" % (preset_path, e))

            # init the profiles combo
            for item in profiles_list:
                self.cboSimpleVideoProfile.addItem(
                    self.getProfileName(self.getProfilePath(item)), self.getProfilePath(item))

            # select the project's current profile
            profile_index = self.getVideoProfileIndex(self.selected_profile)
            if profile_index != -1:
                # Re-select project profile (if found in list)
                self.cboSimpleVideoProfile.setCurrentIndex(profile_index)
            else:
                # Previous profile not in list, so
                # default to first profile in list
                self.cboSimpleVideoProfile.setCurrentIndex(0)

            # set the quality combo
            # only populate with quality settings that exist
            if v_l or a_l:
                self.cboSimpleQuality.addItem(_("Low"), "Low")
            if v_m or a_m:
                self.cboSimpleQuality.addItem(_("Med"), "Med")
            if v_h or a_h:
                self.cboSimpleQuality.addItem(_("High"), "High")

            # Dynamically scale All Formats bitrates to the selected profile
            self.update_all_formats_bitrates()

            # Default to the highest quality setting (or previous quality setting)
            if 0 <= previous_quality <= self.cboSimpleQuality.count() - 1:
                self.cboSimpleQuality.setCurrentIndex(previous_quality)
            else:
                self.cboSimpleQuality.setCurrentIndex(self.cboSimpleQuality.count() - 1)

            # Quietly adjust preset audio details this FFmpeg build can't use (i.e. sample rate)
            if getattr(self, "validation", None):
                self.validation.request_auto_fix()

    def getVideoProfileIndex(self, profile_name=None, profile_key=None):
        """Get the index of a profile name or profile key (-1 if not found)"""
        if profile_name:
            for index in range(self.cboSimpleVideoProfile.count()):
                combo_profile = self.cboSimpleVideoProfile.itemText(index)
                if combo_profile == profile_name:
                    return index
            return -1
        if profile_key:
            for index in range(self.cboSimpleVideoProfile.count()):
                combo_profile_path = self.cboSimpleVideoProfile.itemData(index)
                combo_profile = openshot.Profile(combo_profile_path)
                if combo_profile.Key() == profile_key:
                    return index
            return -1

    def cboSimpleVideoProfile_index_changed(self, widget, index):
        selected_profile_path = widget.itemData(index)
        log.info(selected_profile_path)

        # Populate the advanced profile list
        self.populateAllProfiles(selected_profile_path)
        self.update_all_formats_bitrates()

    def populateAllProfiles(self, selected_profile_path):
        """Populate the full list of profiles"""
        # Look for matching profile in advanced options
        for profile_index, profile_name in enumerate(self.profile_names):
            # Check for matching profile
            if self.getProfilePath(profile_name) == selected_profile_path:
                # Matched!
                self.cboProfile.setCurrentIndex(profile_index)
                break

    def cboSimpleQuality_index_changed(self, widget, index):
        selected_quality = widget.itemData(index)
        log.info(selected_quality)

        # get translations
        _ = get_app()._tr

        # Update dynamic bitrate (only used for All Formats)
        self.update_all_formats_bitrates()

        # Set the video and audio bitrates
        if selected_quality:
            self.txtVideoBitRate.setText(_(self.vbr[_(selected_quality)]))
            self.txtAudioBitrate.setText(_(self.abr[_(selected_quality)]))

    def btnBrowse_clicked(self):
        log.info("btnBrowse_clicked")

        # get translations
        _ = get_app()._tr
        default_path = self.s.getDefaultPath(self.s.actionType.EXPORT)

        # update export folder path
        file_path = get_existing_directory(self, _("Choose a Folder..."), default_path)

        # Don't change path if chosen path isn't valid
        if os.path.exists(file_path):
            self.s.setDefaultPath(self.s.actionType.EXPORT, file_path)
            self.txtExportFolder.setText(file_path)

    def btnBrowseProfiles_clicked(self):
        """Search profile button clicked"""
        # Get current selection profile object
        current_profile = openshot.Profile(self.cboSimpleVideoProfile.currentData())

        # Show dialog (init to current selection)
        from windows.profile import Profile
        log.debug("Showing profile dialog")
        win = Profile(current_profile.Key())
        # Run the dialog event loop - blocking interaction on this window during this time
        result = win.exec_()

        profile = win.selected_profile
        if result == QDialog.Accepted and profile:

            # select the project's current profile
            profile_index = self.getVideoProfileIndex(profile_key=profile.Key())
            if profile_index != -1:
                # Re-select project profile (if found in list)
                self.cboSimpleVideoProfile.setCurrentIndex(profile_index)
            else:
                # Previous profile not in list, so
                # default to first profile in list
                self.cboSimpleVideoProfile.setCurrentIndex(0)

    def convert_to_bytes(self, BitRateString):
        bit_rate_bytes = 0

        # split the string into pieces
        s = BitRateString.lower().split(" ")
        measurement = "kb"

        try:
            # Get Bit Rate
            if len(s) >= 2:
                raw_number_string = s[0]
                raw_measurement = s[1]

                # convert string number to float (based on locale settings)
                raw_number = locale.atof(raw_number_string)

                if "kb" in raw_measurement:
                    # Kbit to bytes
                    bit_rate_bytes = raw_number * 1000.0

                elif "mb" in raw_measurement:
                    # Mbit to bytes
                    bit_rate_bytes = raw_number * 1000.0 * 1000.0

                elif ("crf" in raw_measurement) or ("cqp" in raw_measurement):
                    # Just a number
                    if raw_number > 63:
                        raw_number = 63
                    if raw_number < 0:
                        raw_number = 0
                    bit_rate_bytes = raw_number

                elif "qp" in raw_measurement:
                    # Just a number
                    if raw_number > 255:
                        raw_number = 255
                    if raw_number < 0:
                        raw_number = 0
                    bit_rate_bytes = raw_number

        except:
            log.warning('Failed to convert bitrate string to bytes: %s' % BitRateString)

        # return the bit rate in bytes
        return str(int(bit_rate_bytes))

    def disableControls(self):
        """Disable all controls"""
        self.lblFileName.setEnabled(False)
        self.txtFileName.setEnabled(False)
        self.lblFolderPath.setEnabled(False)
        self.txtExportFolder.setEnabled(False)
        self.exportTabs.setEnabled(False)
        self.export_button.setEnabled(False)
        self.btnBrowse.setEnabled(False)

    def enableControls(self):
        """Enable all controls"""
        self.lblFileName.setEnabled(True)
        self.txtFileName.setEnabled(True)
        self.lblFolderPath.setEnabled(True)
        self.txtExportFolder.setEnabled(True)
        self.exportTabs.setEnabled(True)
        self.export_button.setEnabled(True)
        self.btnBrowse.setEnabled(True)
        if getattr(self, "validation", None):
            self.validation.update_export_button()

    def _setup_toolbox_tab_order(self):
        toolbox = self.toolBox
        toolbox.setFocusPolicy(Qt.NoFocus)

        for child in toolbox.findChildren(QWidget):
            if child.metaObject().className() == "QToolBoxButton":
                child.setFocusPolicy(Qt.TabFocus)

    def focusNextPrevChild(self, forward):
        tab_list = getattr(self, "_tab_order_list", None)
        if not tab_list:
            return super().focusNextPrevChild(forward)

        current = self.focusWidget()
        if current is self.exportTabs.tabBar():
            current = self.exportTabs

        if current not in tab_list:
            target = tab_list[0] if forward else tab_list[-1]
            if target is self.exportTabs:
                self.exportTabs.tabBar().setFocus()
            else:
                target.setFocus()
            return True

        index = tab_list.index(current)
        if forward:
            index = (index + 1) % len(tab_list)
        else:
            index = (index - 1) % len(tab_list)
        target = tab_list[index]
        if target is self.exportTabs:
            self.exportTabs.tabBar().setFocus()
        else:
            target.setFocus()
        return True

    def _collect_toolbox_tab_order(self, toolbox):
        if toolbox is None:
            return []

        buttons = []
        for child in toolbox.findChildren(QWidget):
            if child.metaObject().className() == "QToolBoxButton":
                buttons.append(child)

        if not buttons:
            return []

        buttons.sort(key=lambda button: button.pos().y())
        ordered = []
        current_index = toolbox.currentIndex()

        for index, button in enumerate(buttons):
            ordered.append(button)
            if index != current_index:
                continue
            page = toolbox.widget(index)
            page_widgets = tabstops.collect_focusable_from_layout(
                page.layout(), self, include_hidden=True
            )
            ordered.extend(self._sort_widgets_by_position(page_widgets))

        return ordered

    def _sort_widgets_by_position(self, widgets):
        if not widgets:
            return []

        def _pos_key(widget):
            try:
                pos = widget.mapTo(self, QPoint(0, 0))
                return (pos.y(), pos.x())
            except Exception:
                return (0, 0)

        return sorted(widgets, key=_pos_key)

    def load_profiles(self):
        """Populate export profiles, including installations without a user folder."""
        self.profile_names = []
        self.profile_paths = {}
        self.current_project_profile = get_app().project.get(['profile'])
        self.selected_profile = None
        for profile_folder in [info.USER_PROFILES_PATH, info.PROFILES_PATH]:
            try:
                filenames = os.listdir(profile_folder)
            except FileNotFoundError:
                log.warning("Skipping missing profile folder: %s", profile_folder)
                continue
            for file in reversed(sorted(filenames)):
                profile_path = os.path.join(profile_folder, file)
                if os.path.isdir(profile_path):
                    continue
                try:
                    # Load Profile
                    profile = openshot.Profile(profile_path)

                    # Add description of Profile to list
                    profile_name = f"{profile.info.description} ({profile.info.width}x{profile.info.height})"
                    self.profile_names.append(profile_name)
                    self.profile_paths[profile_name] = profile_path

                    # Add to dropdown
                    self.cboProfile.addItem(profile_name, profile_path)

                    # Set default profile (if it matches the project)
                    if self.current_project_profile == profile.info.description:
                        self.selected_profile = profile_name

                except RuntimeError as e:
                    # This exception occurs when there's a problem parsing the Profile file - display a message and continue
                    log.error("Failed to parse file '%s' as a profile: %s" % (profile_path, e))

    def accept(self):
        """ Start exporting video """
        # Don't start an export that FFmpeg would reject
        validation = getattr(self, "validation", None)
        if validation:
            validation.validate()
            # Then ask the engine itself, with the exact export settings
            if validation.has_errors() or not validation.confirm_with_engine():
                validation.reveal_first_error()
                return

        # Start fresh after a previous export from this dialog
        self.clear_export_result()
        self.cancel_button.setText(get_app()._tr('Cancel'))
        self.progressExportVideo.setPalette(QPalette())

        # Save export settings
        self.save_settings()

        # Build the export window title
        def titlestring(sec, fps, mess):
            formatstr = "%(hours)d:%(minutes)02d:%(seconds)02d " + mess + " (%(fps)5.2f FPS)"
            title_mes = _(formatstr) % {
                'hours': sec / 3600,
                'minutes': (sec / 60) % 60,
                'seconds': sec % 60,
                'fps': fps}
            return title_mes

        # get translations
        _ = get_app()._tr

        # Init some variables
        seconds_run = 0
        fps_encode = 0

        # Init progress bar
        self.progressExportVideo.setMinimum(int(self.txtStartFrame.value()))
        self.progressExportVideo.setMaximum(int(self.txtEndFrame.value()))
        self.progressExportVideo.setValue(int(self.txtStartFrame.value()))

        # Prompt error message
        if self.txtStartFrame.value() == self.txtEndFrame.value():
            msg = QMessageBox()
            msg.setWindowTitle(_("Export Error"))
            msg.setText(_("Sorry, please select a valid range of frames to export"))
            msg.exec_()

            # Do nothing
            self.enableControls()
            self.exporting = False
            return

        # Disable controls
        self.disableControls()
        self.exporting = True

        # Determine type of export (video+audio, video, audio, image sequences)
        # _("Video & Audio"), _("Video Only"), _("Audio Only"), _("Image Sequence")
        export_type = self.cboExportTo.currentText()

        # Determine final exported file path (and replace blank paths with default ones)
        default_filename = "Untitled Project"
        default_folder = os.path.join(info.HOME_PATH)
        if export_type == _("Image Sequence"):
            file_name_with_ext = "%s%s" % (self.txtFileName.text().strip() or default_filename, self.txtImageFormat.text().strip())
        else:
            file_ext = self.txtVideoFormat.text().strip()
            file_name_with_ext = self.txtFileName.text().strip() or default_filename
            # Append extension, if not already present
            if not file_name_with_ext.endswith(file_ext):
                file_name_with_ext = '{}.{}'.format(file_name_with_ext, file_ext)

        # Remove trailing whitespace, unless such a folder exists.
        folder_path = self.txtExportFolder.text().lstrip()
        if folder_path and not os.path.isdir(folder_path):
            log.debug("Folder path does not exist. Removing trailing whitespace.")
            if os.path.isdir(folder_path.rstrip()):
                log.debug("Directory %s does exist. Using it instead." % folder_path)
                folder_path = folder_path.rstrip()

        export_file_path = os.path.join(folder_path or default_folder, file_name_with_ext)
        log.info("Export path: %s" % export_file_path)

        # Check if filename is valid (by creating a blank file in a temporary place)
        try:
            open(os.path.join(tempfile.gettempdir(), file_name_with_ext), 'w')
        except OSError:
            # Invalid path detected, so use default file name instead
            file_name_with_ext = "%s.%s" % (default_filename, self.txtVideoFormat.text().strip())
            export_file_path = os.path.join(self.txtExportFolder.text().strip() or default_folder, file_name_with_ext)
            log.info("Invalid export path detected, changing to: %s" % export_file_path)

        file = File.get(path=export_file_path)
        if file:
            ret = QMessageBox.question(self,
                _("Export Video"),
                _("%s is an input file.\nPlease choose a different name.") % file_name_with_ext,
                QMessageBox.Ok)
            self.enableControls()
            self.exporting = False
            return

        # Handle exception
        if os.path.exists(export_file_path) and export_type in [_("Video & Audio"), _("Video Only"), _("Audio Only")]:
            # File already exists! Prompt user
            ret = QMessageBox.question(self,
                _("Export Video"),
                _("%s already exists.\nDo you want to replace it?") % file_name_with_ext,
                QMessageBox.No | QMessageBox.Yes)
            if ret == QMessageBox.No:
                # Stop and don't do anything
                # Re-enable controls
                self.enableControls()
                self.exporting = False
                return

        self.claim_export_resources()
        if not self.load_export_timeline():
            self.release_export_resources()
            self.enableControls()
            self.exporting = False
            return
        self.updateFrameRate(set_limits=False)

        video_settings, audio_settings, mode, quality_mode = self.writer_settings()

        # Store updated export folder path in project file
        settings = get_app().get_settings()
        settings.setDefaultPath(settings.actionType.EXPORT, export_file_path)
        # Mark project file as unsaved
        get_app().project.has_unsaved_changes = True

        # Set lossless cache settings (temporarily)
        export_cache_object = openshot.CacheMemory(250 * 1024 * 1024)
        self.timeline.SetCache(export_cache_object)

        # Rescale all keyframes (if needed)
        if self.export_fps_factor != 1.0:
            # Update project data with rescaled keyframes
            self.project.rescale_keyframes(self.export_fps_factor)

            # Apply new profile (and any FPS precision updates) to project data
            profile = openshot.Profile(self.cboSimpleVideoProfile.currentData())
            self.project.apply_profile(profile)

            # Update the timeline with rescaled keyframes and adjusted profile's FPS precision
            self.timeline.SetJson(json.dumps(self.project._data))

        # Change only the private export timeline, after any FPS rescaling reload.
        configure_export_background(self.timeline, video_settings)

        # Re-update the timeline FPS again (since the timeline just got clobbered)
        self.updateFrameRate(set_limits=False)

        # Set MaxSize (so we don't have any downsampling)
        self.timeline.SetMaxSize(video_settings.get("width"), video_settings.get("height"))

        # Apply mappers to timeline readers
        self.timeline.ApplyMapperToClips()

        # Initialize
        max_frame = 0

        # Precision of the progress bar
        format_of_progress_string = "%4.1f%% "

        measurements = getattr(get_app(), 'gpu_measurements', None)
        if measurements:
            measurements.reset(exporting=True)
        self.export_gpu_snapshot = {}
        self.export_encoder = None

        # Start video cache thread (to start caching frames)
        self.cache_thread.Reader(self.timeline)
        self.cache_thread.setSpeed(1)
        self.cache_thread.StartThread()

        # Create FFmpegWriter
        export_succeeded = False
        export_error = None
        try:
            w = openshot.FFmpegWriter(export_file_path)

            from classes.export_settings import configure_writer
            configure_writer(w, video_settings, audio_settings, mode, quality_mode)

            # Open the writer
            w.Open()
            self.export_encoder = w.info.vcodec
            measured_write = getattr(w, 'WriteMeasuredFrame', None)

            # Notify window of export started
            title_message = ""
            self.ExportStarted.emit(export_file_path, video_settings.get("start_frame"), video_settings.get("end_frame"))

            progressstep = max(1 , round(( video_settings.get("end_frame") - video_settings.get("start_frame") ) / 1000))
            start_time_export = time.time()
            start_frame_export = video_settings.get("start_frame")
            end_frame_export = video_settings.get("end_frame")
            last_exported_time = time.time()
            last_displayed_exported_portion = 0.0

            # Write each frame in the selected range
            for frame in range(video_settings.get("start_frame"), video_settings.get("end_frame") + 1):
                # Update progress bar (emit signal to main window)
                end_time_export = time.time()
                if ((frame % progressstep) == 0) or ((end_time_export - last_exported_time) > 1):
                    current_exported_portion = (frame - start_frame_export) * 1.0  / (end_frame_export - start_frame_export)
                    if ((current_exported_portion - last_displayed_exported_portion) > 0.0):
                        # the log10 of the difference of the fraction of the completed frames is the negativ
                        # number of digits after the decimal point after which the first digit is not 0
                        digits_after_decimalpoint = math.ceil( -2.0 - math.log10( current_exported_portion - last_displayed_exported_portion ))
                    else:
                        digits_after_decimalpoint = 1
                    if digits_after_decimalpoint < 1:
                        # We want at least 1 digit after the decimal point
                        digits_after_decimalpoint = 1
                    if digits_after_decimalpoint > 5:
                        # We don't want not more than 5 digits after the decimal point
                        digits_after_decimalpoint = 5
                    last_displayed_exported_portion = current_exported_portion
                    format_of_progress_string = "%4." + str(digits_after_decimalpoint) + "f%% "
                    last_exported_time = time.time()
                    if ((frame - start_frame_export) != 0) & ((end_time_export - start_time_export) != 0):
                        seconds_left = round(( start_time_export - end_time_export )*( frame - end_frame_export )/( frame - start_frame_export ))
                        fps_encode = ((frame - start_frame_export)/(end_time_export-start_time_export))
                        if frame == end_frame_export:
                            title_message = _("Finalizing video export, please wait...")
                        else:
                            title_message = titlestring(seconds_left, fps_encode, "Remaining")

                    # Emit frame exported
                    self.ExportFrame.emit(
                        title_message,
                        video_settings.get("start_frame"),
                        video_settings.get("end_frame"),
                        frame,
                        format_of_progress_string
                    )

                    # Process events (to show the progress bar moving)
                    QCoreApplication.processEvents()

                # track largest frame processed
                max_frame = frame

                # Write the frame object to the video
                if callable(measured_write):
                    measured_write(self.timeline, frame)
                else:
                    w.WriteFrame(self.timeline.GetFrame(frame))
                if self.cache_thread:
                    self.cache_thread.Seek(frame)

                # Check if we need to bail out
                if not self.exporting:
                    break

            # Close writer
            w.Close()
            export_succeeded = self.exporting and max_frame == end_frame_export
            self.export_elapsed = time.time() - start_time_export

            # Emit final exported frame (with elapsed time)
            seconds_run = round((end_time_export - start_time_export))
            title_message = titlestring(seconds_run, fps_encode, "Elapsed")

            self.ExportFrame.emit(
                title_message,
                video_settings.get("start_frame"),
                video_settings.get("end_frame"),
                max_frame,
                format_of_progress_string
            )

        except Exception as e:
            # TODO: Find a better way to catch the error. This is the only way I have found that
            # does not throw an error
            error_type_str = str(e)
            log.info("Error type string: %s" % error_type_str)

            if "InvalidChannels" in error_type_str:
                log.info("Error setting invalid # of channels (%s)" % (audio_settings.get("channels")))
                track_metric_error("invalid-channels-%s-%s-%s-%s" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec"), audio_settings.get("channels")))

            elif "InvalidSampleRate" in error_type_str:
                log.info("Error setting invalid sample rate (%s)" % (audio_settings.get("sample_rate")))
                track_metric_error("invalid-sample-rate-%s-%s-%s-%s" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec"), audio_settings.get("sample_rate")))

            elif "InvalidFormat" in error_type_str:
                log.info("Error setting invalid format (%s)" % (video_settings.get("vformat")))
                track_metric_error("invalid-format-%s" % (video_settings.get("vformat")))

            elif "InvalidCodec" in error_type_str:
                log.info("Error setting invalid codec (%s/%s/%s)" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec")))
                track_metric_error("invalid-codec-%s-%s-%s" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec")))

            elif "ErrorEncodingVideo" in error_type_str:
                log.info("Error encoding video frame (%s/%s/%s)" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec")))
                track_metric_error("video-encode-%s-%s-%s" % (video_settings.get("vformat"), video_settings.get("vcodec"), audio_settings.get("acodec")))

            # Show friendly error
            friendly_error = error_type_str.split("> ")[0].replace("<", "")
            export_error = friendly_error

            # The finished dialog shows errors in its own tab; otherwise prompt
            if not (self.s.get("show_finished_window") and self.exporting):
                msg = QMessageBox()
                msg.setWindowTitle(_("Export Error"))
                msg.setText(_("Sorry, there was an error exporting your video: \n%s") % friendly_error)
                msg.exec_()

        # Notify window of export started
        self.ExportEnded.emit(export_file_path)

        # Close timeline object
        self.timeline.Close()

        # Clear all cache
        self.timeline.ClearAllCache()

        self.release_export_resources()

        measurements = getattr(get_app(), 'gpu_measurements', None)
        if measurements:
            self.export_gpu_snapshot = measurements.snapshot(exporting=True)
            if self.export_encoder:
                self.export_gpu_snapshot['encoder'] = self.export_encoder

        # Handle end of export (for non-canceled exports)
        if self.s.get("show_finished_window") and self.exporting:
            # Reuse the same footer button so closing stays available after export.
            self.exporting = False
            self.cancel_button.setText(get_app()._tr('Done'))

            # Make progress bar green (or red after an error) to indicate we are done
            p = QPalette()
            p.setColor(QPalette.Highlight, QColor("#e5484d") if export_error else Qt.green)
            self.progressExportVideo.setPalette(p)

            if export_succeeded or export_error:
                self.show_export_result(export_file_path, mode, export_error)
            self.prepare_next_export()

            # Raise the window
            self.show()
            if export_succeeded:
                self.celebrate_export()
        else:
            if export_succeeded:
                self.celebrate_export()
            # Accept dialog
            super(Export, self).accept()

    def show_export_result(self, path, mode, error=None):
        """Add and activate a third tab: the exported file's summary, or the error.

        The settings tabs stay editable, so another export can start right away.
        """
        _ = get_app()._tr
        kind = {"video_audio": "video", "video": "video"}.get(mode, mode)
        self.clear_export_result()
        try:
            self.result_tab = panel = ExportResultTab(_, self.exportTabs)
            if error:
                panel.show_failure(error, export_details(self, "", kind, _))
                title = _("Export Failed")
            else:
                panel.show_success(path, kind, export_details(self, path, kind, _))
                title = _("Complete")
            panel.set_gpu_metrics(getattr(self, 'export_gpu_snapshot', {}) if kind == 'video' else {})
            self.exportTabs.setCurrentIndex(self.exportTabs.addTab(self.result_tab, title))
        except Exception:
            log.warning("Unable to show export result", exc_info=True)
            return
        panel.focus_primary()

    def writer_settings(self):
        """The writer settings an export uses: (video, audio, mode, quality_mode)."""
        _ = get_app()._tr
        export_type = self.cboExportTo.currentText()
        mode = {_("Video & Audio"): "video_audio", _("Video Only"): "video",
                _("Audio Only"): "audio", _("Image Sequence"): "image_sequence"}.get(export_type, "video_audio")
        quality_mode = next((name for name in ("crf", "cqp", "qp")
                             if name in self.txtVideoBitRate.text()), None)
        interlacedIndex = self.cboInterlaced.currentIndex()
        sphericalIndex = self.cboSpherical.currentIndex()
        video_settings = {  "vformat": self.txtVideoFormat.text(),
                            "vcodec": self.txtVideoCodec.text(),
                            "fps": { "num" : self.txtFrameRateNum.value(), "den": self.txtFrameRateDen.value()},
                            "width": self.txtWidth.value(),
                            "height": self.txtHeight.value(),
                            "pixel_ratio": {"num": self.txtPixelRatioNum.value(), "den": self.txtPixelRatioDen.value()},
                            "video_bitrate": int(self.convert_to_bytes(self.txtVideoBitRate.text())),
                            "start_frame": self.txtStartFrame.value(),
                            "end_frame": self.txtEndFrame.value(),
                            "interlace": interlacedIndex in [1, 2],
                            "topfirst": interlacedIndex == 1,
                            "spherical": sphericalIndex == 1
                          }

        audio_settings = {"acodec": self.txtAudioCodec.text(),
                          "sample_rate": self.txtSampleRate.value(),
                          "channels": self.txtChannels.value(),
                          "channel_layout": self.cboChannelLayout.currentData(),
                          "audio_bitrate": int(self.convert_to_bytes(self.txtAudioBitrate.text()))
                          }

        # Override vcodec and format for Image Sequences
        if mode == "image_sequence":
            image_ext = os.path.splitext(self.txtImageFormat.text().strip())[1].replace(".", "")
            video_settings["vformat"] = image_ext
            if image_ext in ["jpg", "jpeg"]:
                video_settings["vcodec"] = "mjpeg"
            else:
                video_settings["vcodec"] = image_ext
        # Codec-specific preset options apply only while that codec remains selected.
        transparency = getattr(self, "_transparency_settings", {})
        if video_settings["vcodec"] == transparency.get("codec"):
            video_settings["codec_options"] = transparency.get("codec_options", {})
        video_settings["preserve_alpha"] = bool(transparency.get("preserve_alpha"))
        video_settings["exclude_background"] = False
        return video_settings, audio_settings, mode, quality_mode

    def claim_export_resources(self):
        """Limit the preview cache (to free memory) and create the export cache thread."""
        if self._export_resources_claimed:
            return
        self._export_resources_claimed = True
        self._preview_high_quality = openshot.Settings.Instance().HIGH_QUALITY_SCALING
        openshot.Settings.Instance().HIGH_QUALITY_SCALING = True

        # Clear timeline preview cache (to get more available memory)
        window = get_app().window
        if window.cache_object:
            self.old_cache_object = window.cache_object
            window.cache_object = openshot.CacheMemory(1 * 1024 * 1024) # 1 MB (limit cache for main project during export)
            window.timeline_sync.timeline.SetCache(window.cache_object)
            self.old_cache_object.Clear()

        # Create cache thread
        self.cache_thread = openshot.VideoCacheThread()

    def release_export_resources(self):
        """Restore preview state only if this dialog actually started an export."""
        if not self._export_resources_claimed:
            return
        if self.cache_thread:
            self.cache_thread.StopThread(10000)
            self.cache_thread.Reader(None)
            self.cache_thread = None
        window = get_app().window
        if self.old_cache_object is not None:
            window.timeline_sync.timeline.SetCache(self.old_cache_object)
            window.cache_object = self.old_cache_object
            self.old_cache_object = None
        openshot.Settings.Instance().HIGH_QUALITY_SCALING = self._preview_high_quality
        self._export_resources_claimed = False

    def load_export_timeline(self, load_project=True):
        """Prepare metadata, loading the project/readers only when an export starts."""
        _ = get_app()._tr

        # Copy project (so we don't change data in our current project)
        self.project = copy.deepcopy(get_app().project) if load_project else None
        self._export_timeline_loaded = False

        # Get the original timeline settings
        project_timeline = get_app().window.timeline_sync.timeline
        width = int(project_timeline.info.width)
        height = int(project_timeline.info.height)
        fps = project_timeline.info.fps
        sample_rate = int(project_timeline.info.sample_rate)
        channels = int(project_timeline.info.channels)
        channel_layout = int(project_timeline.info.channel_layout)

        self._export_min_time = project_timeline.GetMinTime()
        self._export_max_time = project_timeline.GetMaxTime()

        # Create new "export" openshot.Timeline object
        self.timeline = openshot.Timeline(
            width, height, openshot.Fraction(fps.num, fps.den),
            sample_rate, channels, channel_layout)
        if hasattr(self.timeline, 'gpu_metrics_export'):
            self.timeline.gpu_metrics_export = True
        # Init various properties
        self.timeline.info.sample_rate = sample_rate
        self.timeline.info.channels = channels
        self.timeline.info.channel_layout = channel_layout
        self.timeline.info.has_audio = project_timeline.info.has_audio
        self.timeline.info.has_video = project_timeline.info.has_video
        self.timeline.info.video_length = project_timeline.info.video_length
        self.timeline.info.duration = project_timeline.info.duration

        if not load_project:
            return True

        # Load the "export" Timeline reader with the JSON from the real timeline
        try:
            json_timeline = json.dumps(self.project._data)
            self.timeline.SetJson(json_timeline)
        except Exception as ex:
            msg = QMessageBox()
            msg.setWindowTitle(_("Project Data Error"))
            msg.setText(_("Sorry, an error was encountered while parsing your project data: \n'%(error)s'.\n\n"
                          "Please save your project and inspect in a JSON editor to repair." %
                          {"error": str(ex)}))
            msg.exec_()
            return False

        # Open the "export" Timeline reader
        self.timeline.Open()
        self._export_timeline_loaded = True
        return True

    def prepare_next_export(self):
        """Make the finished dialog ready to export again, with the settings still editable."""
        self.exporting = False
        ready = self.load_export_timeline(load_project=False)
        if ready:
            # Apply the current settings to the new timeline (keeping the chosen frame range)
            self.updateFrameRate(set_limits=False)
        self.enableControls()
        if not ready:
            self.export_button.setEnabled(False)

    def clear_export_result(self):
        """Remove the previous export's result tab."""
        if getattr(self, "result_tab", None) is not None:
            self.exportTabs.removeTab(self.exportTabs.indexOf(self.result_tab))
            self.result_tab.deleteLater()
            self.result_tab = None

    def celebrate_export(self):
        """Confetti over the finished dialog; the feedback banner waits until it closes."""
        window = get_app().window
        parent = self if self.s.get("show_finished_window") else window
        celebrate_export(self.s, parent)
        if self.s.get("show_finished_window"):
            # Let the result tab have the moment; invite feedback after Done.
            self.feedback_pending = True
        else:
            self.invite_feedback()

    def invite_feedback(self):
        self.feedback_pending = False
        controller = getattr(get_app().window, "feedback_controller", None)
        if controller:
            try:
                controller.record_export()
            except Exception:
                log.warning("Unable to show feedback invitation", exc_info=True)

    def save_settings(self):
        if self.restoring_defaults:
            return  # Ignore saving if we are actively restoring defaults

        # Create a list to store the settings in order
        settings = []

        # Iterate over all children in the dialog in the order they are defined
        for child in self.findChildren(QWidget):
            if not child.objectName() or child.objectName().startswith("qt_"):
                continue
            # The result tab shows output, never export settings.
            if self.result_tab is not None and self.result_tab.isAncestorOf(child):
                continue
            setting = {}
            if isinstance(child, QLineEdit):
                setting['name'] = child.objectName()
                setting['type'] = 'QLineEdit'
                setting['value'] = child.text()
            elif isinstance(child, QComboBox):
                setting['name'] = child.objectName()
                setting['type'] = 'QComboBox'
                setting['value'] = child.currentIndex()
            elif isinstance(child, QSpinBox):
                setting['name'] = child.objectName()
                setting['type'] = 'QSpinBox'
                setting['value'] = child.value()
            elif isinstance(child, QCheckBox):
                setting['name'] = child.objectName()
                setting['type'] = 'QCheckBox'
                setting['value'] = child.isChecked()
            # Append the setting to the list
            if setting:
                settings.append(setting)

        # Save all settings as a JSON string
        get_app().updates.ignore_history = True
        get_app().updates.update(["export_settings"], settings)
        get_app().updates.ignore_history = False

        log.info("Export settings saved: %s", settings)

    def load_settings(self):
        # Load the JSON string from settings
        settings = get_app().project.get("export_settings")

        if not settings:
            log.info("No saved settings found.")
            return

        # Iterate over the list of settings and apply them in order
        widget_types = {'QLineEdit': QLineEdit, 'QComboBox': QComboBox,
                        'QSpinBox': QSpinBox, 'QDoubleSpinBox': QDoubleSpinBox,
                        'QCheckBox': QCheckBox}
        for setting in settings:
            name = setting.get('name', '')
            widget_type = widget_types.get(setting.get('type'))
            if not name or name.startswith('qt_') or widget_type is None:
                continue
            widget = self.findChild(widget_type, name)
            if widget:
                if setting['type'] == 'QLineEdit':
                    widget.setText(setting.get('value', ''))
                elif setting['type'] == 'QComboBox':
                    widget.setCurrentIndex(setting.get('value', 0))
                elif setting['type'] in ['QSpinBox', 'QDoubleSpinBox']:
                    widget.setValue(setting.get('value', widget.minimum()))
                elif setting['type'] == 'QCheckBox':
                    widget.setChecked(setting.get('value', False))

        # Update start / end frame after loading settings
        if self.checkStartFirstClip.isChecked():
            self.updateFrameRate(True)
        if self.checkEndLastClip.isChecked():
            self.updateFrameRate(True)

        log.info("Export settings loaded: %s", settings)

    def reject(self):
        self.save_settings()

        if self.exporting:
            # Show confirmation dialog
            _ = get_app()._tr
            result = QMessageBox.question(
                self,
                _("Export Video"),
                _("Are you sure you want to cancel the export?"),
                QMessageBox.No | QMessageBox.Yes)
            if result == QMessageBox.No:
                # Resume export
                return

        self.encoder_probe_timer.stop()
        self.release_export_resources()

        # Cancel dialog
        self.exporting = False
        super(Export, self).reject()
        if getattr(self, "feedback_pending", False):
            self.invite_feedback()

    def calculate_all_formats_bitrate(self, quality_key):
        """Calculate a bitrate using bits-per-pixel guidance for All Formats presets."""
        quality_bpp = {
            "Low": 0.055,    # midpoint of 0.045 - 0.055
            "Med": 0.08,     # midpoint of 0.065 - 0.08
            "High": 0.12     # midpoint of 0.10 - 0.12
        }
        target_bpp = quality_bpp.get(quality_key)
        if target_bpp is None:
            return None

        width = self.txtWidth.value()
        height = self.txtHeight.value()
        fps_den = self.txtFrameRateDen.value() or 1
        fps = self.txtFrameRateNum.value() / fps_den

        if not width or not height or not fps:
            return None

        bitrate_bits_per_sec = width * height * fps * target_bpp
        bitrate_mbps = bitrate_bits_per_sec / 1_000_000.0
        return f"{bitrate_mbps:.2f} Mb/s"

    @staticmethod
    def _is_quality_mode_rate(rate_text):
        """Return True if a preset rate uses quality-mode units (crf/cqp/qp)."""
        text = (rate_text or "").strip().lower()
        return (" crf" in text) or (" cqp" in text) or (" qp" in text)

    def update_all_formats_bitrates(self):
        """Refresh dynamic video bitrates when using All Formats presets."""
        _ = get_app()._tr
        if self.cboSimpleProjectType.currentData() != _("All Formats"):
            return

        # Keep explicit quality-mode presets (crf/cqp/qp) untouched.
        # Dynamic bpp-based Mbps values are only for bitrate-mode presets.
        if any(self._is_quality_mode_rate(v) for v in getattr(self, "vbr", {}).values()):
            return
        if self._is_quality_mode_rate(self.txtVideoBitRate.text()):
            return

        dynamic_vbr = {}
        for key, translated in [("Low", _("Low")), ("Med", _("Med")), ("High", _("High"))]:
            bitrate = self.calculate_all_formats_bitrate(key)
            if bitrate:
                dynamic_vbr[translated] = bitrate

        if not dynamic_vbr:
            return

        self.vbr = dynamic_vbr
        selected_quality = self.cboSimpleQuality.itemData(self.cboSimpleQuality.currentIndex())
        if selected_quality:
            translated_quality = _(selected_quality)
            if translated_quality in self.vbr:
                self.txtVideoBitRate.setText(self.vbr[translated_quality])
