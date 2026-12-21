.. Copyright (c) 2008-2026 OpenShot Studios, LLC
 (http://www.openshotstudios.com). This file is part of
 OpenShot Video Editor (http://www.openshot.org), an open-source project
 dedicated to delivering high quality video editing and animation solutions
 to the world.

.. OpenShot Video Editor is free software: you can redistribute it and/or modify
 it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or
 (at your option) any later version.

.. OpenShot Video Editor is distributed in the hope that it will be useful,
 but WITHOUT ANY WARRANTY; without even the implied warranty of
 MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 GNU General Public License for more details.

.. You should have received a copy of the GNU General Public License
 along with OpenShot Library.  If not, see <http://www.gnu.org/licenses/>.

.. _preferences_ref:

Preferences
===========

The Preferences window contains many important settings and configuration options for OpenShot. They can be
found in the top menu under :guilabel:`Edit→Preferences`. Many settings will require OpenShot to be restarted after your
changes are applied.

NOTE: Some features such as `Animated Titles` and `external SVG editing` require setting the paths for **Blender** and
**Inkscape** under the General tab. And if you notice audio playback issues, such as audio drift, you may need to
adjust the audio settings under the Preview tab.

.. _preferences_general_ref:

General
-------

.. image:: images/preferences-1-general.png

The General tab of the Preferences window allows you to modify the settings that apply to OpenShot as a whole.

.. list-table::
   :widths: 30 20 50
   :header-rows: 1

   * - Setting
     - Default
     - Description
   * - Language
     - Default
     - Choose your preferred language for OpenShot menus and windows
   * - Default Theme
     - Cosmic Dusk
     - Choose your theme for OpenShot
   * - User Interface Scale
     - 100%
     - Choose a preset UI scaling factor for larger or smaller interface elements
   * - Default Profile
     - HD 720p 30 fps
     - Select the default profile for new projects and exports
   * - Blender Command (path)
     - blender
     - The path to the binary for Blender (version 5.0+)
   * - Advanced Title Editor (path)
     - inkscape
     - The path to the binary for Inkscape

Themes
""""""
OpenShot comes with 3 standard themes, which change the look and feel of the program.

- **Cosmic Dusk:** [Default Theme] A bluish theme with a more modern UI design, enhancing the visual aesthetics of the editor. This theme features shades of blue and purple, giving the interface a contemporary and dynamic feel. It combines modern aesthetics with functionality, offering a fresh and visually appealing workspace for video editing.
- **Humanity Dark:** A dark theme with dark gray tones, providing a modern and sleek look. This theme is designed for users who prefer working in low-light conditions or who enjoy a more subdued and professional appearance. The dark gray background reduces glare and eye strain, making it suitable for extended editing sessions.
- **Retro:** A light theme that offers a classic and clean appearance. This theme uses light gray and white tones, making it ideal for users who prefer a bright and high-contrast interface. It provides a traditional look that is easy on the eyes, especially in well-lit environments.

.. image:: images/themes.jpg

Restoring Defaults
""""""""""""""""""
In OpenShot, each preferences category (or tab) in the Preferences window has a **Restore Defaults** button that allows
you to easily reset the values for that specific category. This feature is particularly useful if you want to
reset only certain parts of your preferences, like keyboard shortcuts, without affecting the rest of your custom settings.

**Where to Find the Restore Defaults Button:**
Each category or tab in the Preferences window has a **Restore Defaults** button located in the bottom left corner of the screen.
The name of the button updates based on the category you’re viewing. For example, if you're in the "Keyboard" tab,
the button will say **Restore Defaults: Keyboard**.

**How It Works:**
Only the settings in the currently selected category will be restored to their default values. This selective restoration makes it easy
to reset certain preferences without affecting others.

**Tip for Beginners:**
- If you're not sure about a change you've made in a particular category, don’t hesitate to use the **Restore Defaults** button. It’s a simple way to undo changes and get back to the default settings for that specific category without affecting your overall setup.

.. _preferences_timeline_ref:

Timeline
--------

.. image:: images/preferences-timeline.png

The Timeline tab controls default timeline behavior and clip/transition insertion defaults.

.. table::
   :widths: 30 15 60

   ===================================  ==================  ===========
   Setting                              Default             Description
   ===================================  ==================  ===========
   Default Number of Tracks             5                   Number of tracks in a new project
   Track Size                           Default             Theme-specific track sizing: Minimal, Compact, Default, or Relaxed
   Thumbnail Style                      Entire Clip         Thumbnail density for the timeline
   Image Length (seconds)               10.00               Default duration for still images added to the timeline
   Transition Length (seconds)          10.00               Default duration for newly added transitions
   Waveform Samples (per second)        200                 Detail stored for new peak/RMS timeline waveforms (20–400)
   Auto Keyframes on Startup            Enabled             Start OpenShot with automatic keyframing enabled
   Auto-Transition (overlap clips)      Enabled             Automatically create transitions when clips overlap
   ===================================  ==================  ===========

**Auto Keyframes on Startup** chooses whether your edits automatically create keyframes when
OpenShot opens. Turn it off if you prefer to place keyframes yourself. The change takes effect
next time you open OpenShot. You can still use the timeline's Auto Keyframes button to switch
modes while editing without changing your startup preference.

.. _preferences_track_size_ref:

Track Size
""""""""""

Choose **Preferences → Timeline → Track Size** to control how many tracks fit
vertically in the timeline:

- **Minimal:** Fit the most tracks on screen, useful for large projects with many
  video, audio, and overlay layers.
- **Compact:** Show more tracks while leaving a little more room for clip content
  and track controls than Minimal.
- **Default:** Use the theme's original track height, matching the layout before
  changing this preference.
- **Relaxed:** Give clips, thumbnails, and controls more vertical room when working
  with fewer tracks.

Sizes are theme-specific; Cosmic Dusk offers the shortest Minimal tracks. Track
gaps, clip and transition heights, and keyframe panel rows adapt with the selected
size. Minimal and Compact place track controls beside the track name.

Changes take effect immediately without restarting OpenShot. This is an application
preference: it changes the timeline display, not your project's clips or exported
video. Select **Default** at any time to restore the current theme's original sizing.

.. tip::
   Try Minimal or Compact to compare layers with less vertical scrolling. Use
   Relaxed when you want larger thumbnails. Track Size changes vertical space;
   timeline zoom changes how much time is visible horizontally. **Thumbnail Style**
   separately controls how thumbnails are distributed along each clip.

.. _preferences_preview_ref:

Preview
-------

.. image:: images/preferences-2-preview.png

The Preview tab of the Preferences window controls real-time preview audio behavior,
including device selection, sample rate, channels, buffering, and playback volume.

.. table::
   :widths: 30 15 60

   ================================  ==================  ===========
   Setting                           Default             Description
   ================================  ==================  ===========
   Playback Audio Device             Default             Audio output device used during preview playback
   Default Audio Sample Rate         48000               Default preview sample rate
   Default Audio Channels            Stereo (2 Channel)  Default preview channel layout
   Playback Audio Buffer Size        512                 Audio samples buffered before playback begins (128 to 4096)
   Volume                            75                  Preview playback volume percentage
   ================================  ==================  ===========

.. _preferences_optimize_ref:

Optimize
--------

.. image:: images/preferences-optimize.png
   :alt: Optimize preferences for creating smaller preview copies

The Optimize tab controls automatic suggestions and the smaller preview copies used
for smoother editing. Original files and export quality stay unchanged.

.. list-table::
   :header-rows: 1
   :widths: 30 15 55

   * - Setting
     - Default
     - Description
   * - Auto-Optimize
     - Ask
     - Choose Ask, Always, or Never as the default for projects without a saved Auto-Optimize choice.
   * - Auto-Optimize Threshold
     - 200 ms
     - Videos qualify when their first thumbnail frame takes longer than this to generate. Lower values include more videos; higher values include fewer.
   * - Concurrent Optimize Jobs
     - 2
     - Number of videos OpenShot can optimize at the same time.
   * - Optimized Preview Resolution
     - 1280x720
     - Maximum resolution used for optimized preview copies.
   * - Thumbnail Preload Rate / second
     - 4
     - Number of thumbnail preview frames per second pre-generated while optimizing a video.

The :guilabel:`Auto-Optimize` choices work as follows:

* :guilabel:`Ask`: show a banner when qualifying videos are found. Accepting enables
  automatic optimization for that project; dismissing remembers your decision.
* :guilabel:`Always`: automatically optimize qualifying videos without a banner.
* :guilabel:`Never`: do not show the banner or start automatic optimization.

These are defaults, not overrides of saved project choices. For example, selecting
:guilabel:`Never` here does not turn off a project where you already enabled
:menuselection:`File --> Auto-Optimize`. Use that menu item to change the current
project's setting. Manual optimization remains available with every preference.

The threshold is measured in milliseconds (**ms**). With the default **200 ms**, a
video with a recorded time of 350 ms qualifies, while one with a time of 50 ms does not.
Changing the threshold re-evaluates existing timings without decoding videos again;
it does not cancel jobs already queued or running.

The timing comes from normal thumbnail generation. Older projects without saved
timings are checked in the background, one small thumbnail at a time, when
Auto-Optimize is set to Ask or Always (or enabled from the File menu).
It excludes opening the file, writing the thumbnail image, and waiting in a queue.
It is saved with the project's file information and reused on the same computer while
the source file is unchanged. See :ref:`optimize_ref` for the banner, status indicators,
and manual optimization options.

Autosave
--------

.. image:: images/preferences-3-autosave.png

Autosave is a feature in OpenShot which automatically saves the current changes to your project after
a specific number of minutes, helping to reduce the risk or impact of data loss in case of a crash, freeze
or user error.

For a project you have already saved, autosave updates the project's ``.osp`` file. Choosing
:guilabel:`No` when asked to save before closing skips that save and leaves any changes already
written by autosave in the file. To return to an earlier saved version, use the Recovery menu.

.. table::
   :widths: 30 15

   =====================================  ==================
   Setting                                Default
   =====================================  ==================
   Enable Autosave                        Enabled
   Autosave Interval (minutes)            3
   History Limit (# of undo/redo)         15
   Recovery Limit (# of project copies)   30
   =====================================  ==================

Recovery
""""""""

Before a manual save or autosave overwrites an existing project file, OpenShot archives the previous
``.osp`` as a compressed ``*.zip`` if :guilabel:`Recovery Limit (# of project copies)` is greater than zero.
The recovery folder is located at ``~/.openshot_qt/recovery/`` or
``C:\Users\USERNAME\.openshot_qt\recovery``.

When a project cannot open, choose :guilabel:`Repair Project` or select a dated
backup and choose :guilabel:`Restore Backup`. Both actions operate from the same
dialog. If there are no matching backups, the list says :guilabel:`No backups
available` and Restore Backup is disabled.

A failed attempt displays its error in this dialog. Repair is disabled after a
failed repair; a failed backup is disabled while other backups remain selectable.
Write failures keep the options available for retry. Cancel closes the dialog.

A successful attempt creates a **separate project** with an automatically chosen,
unused filename beside the original and attempts to open it. There is no filename
picker or success confirmation. Repairs show a modeless report of their changes,
including omitted incomplete clips, while the user can continue editing. The report
is resizable and scrolls vertically through long lists; Close stays outside the
scrolling area.

Repairs can remove a UTF-8 byte-order mark, trailing commas outside strings, or
incomplete clip records, and quote damaged keys in OpenShot 2.6.0 projects.
They can also discard invalid waveform caches, which can be regenerated, and repair
filename quote escaping when exactly one corrected path identifies an existing file.
Missing or ambiguous files prevent filename repair.

For damaged undo/redo entries, repair retains the reachable recent actions in each
stack, truncating at the damaged transaction without splitting transactions. If the
history JSON is unreadable but the preceding current project fields are complete,
repair discards history and the unreadable remainder of the file. The report explains
this loss; current clips are not reconstructed from history.

This does not establish that omitted clips are unrecoverable by other means, or that all remaining edits and media will work.
Check the timeline, relink missing media, and test playback and export. A project
backup cannot restore deleted media. Recovery copies may also be incomplete,
damaged, or missing recent changes.

The :guilabel:`File->Recovery` menu uses the same backup matching and dates, and
also chooses a separate filename automatically. Older archives identify projects
by filename rather than their original folder; check the contents if different
projects shared the same filename.

OpenShot 1.x pickle projects are no longer opened because that format can execute
code. Modern JSON ``*.osp`` projects remain supported.

To **manually** recover a corrupt or broken ``*.osp``
project file, please find the most recent copy in the recovery folder, and copy/paste the file
into your original project folder location (i.e. the folder that contains your broken project).
If the recovery file has been zipped (``*.zip``), you must first extract the ``*.osp``, and then
copy it into your project folder. Recovery files are named ``{time}-{project-name}``. You can also use the
**Date Modified** on the file to select the version you are interested in recovering.

.. _preferences_cache_ref:

Cache
-----

.. image:: images/preferences-4-cache.png

The playback cache stores prepared video frames and audio so they can be reused. A larger cache can help absorb
short slowdowns, but cannot make a demanding effect render faster. Start with the defaults and reduce the preview
size or use optimized videos if playback cannot keep up. See :ref:`playback_ref`.

With Vulkan processing, cached video frames can stay in graphics memory (**VRAM**). CPU-rendered frames and audio
use system **RAM**; integrated GPUs usually share system memory. :guilabel:`Cache Limit (MB)` is a budget for the
playback cache, not a limit on OpenShot's total RAM or VRAM use. Decoding and effects also need working memory.
Leave room for those operations and other applications, especially with 4K video or several layers.

.. table::
   :widths: 36 80

   ================================  ==================
   Setting                           Description
   ================================  ==================
   Cache Mode                        Memory keeps frames in RAM or GPU memory and is recommended for Vulkan. Disk saves frames to storage, requiring extra image transfers when using Vulkan; an SSD is preferable.
   Cache Limit (MB)                  Memory or disk-space budget for cached playback frames. This is not memory reserved in advance. Higher values do not always improve playback.
   Image Format (Disk Only)          Image format to store disk cache image data
   Scale Factor (Disk Only)          Percentage (0.1 to 1.0) to reduce the size of disk based image files stored in the disk cache. Smaller numbers make writing and reading cached image files faster.
   Image Quality (Disk Only)         Quality of the image files used in disk cache. The higher compression can cause more slowness, but results in smaller file sizes.
   Cache Pre-roll: Min Frames:       Starting buffer target before playback. OpenShot adjusts buffering to playback conditions and available cache space.
   Cache Pre-roll: Max Frames:       Upper limit for the pre-roll target, not the total number of frames cached ahead. Larger buffers can mean a longer wait before playback.
   Cache Ahead (Percent):            Fraction of cache capacity used to prepare frames in the playback direction. For example, 0.7 requests up to 70% ahead; it does not guarantee that the remaining 30% stays cached behind.
   Cache Max Frames:                 Maximum number of frames the playback caching thread prepares, even when the memory budget could hold more.
   ================================  ==================

The default memory budget is **768 MB**, with **900** max frames. The memory budget, frame-count limit, preview
size, and remaining video all affect how far ahead OpenShot can cache. Increasing only the memory budget may not
lengthen the cached region. Larger previews need more memory per frame in both CPU and Vulkan modes.

.. _preferences_performance_ref:

Performance
-----------
.. image:: images/preferences-6-performance.png

Use :guilabel:`Automatic (Vulkan)` for supported GPU video processing, or choose
:guilabel:`CPU compatibility mode` for CPU video processing. Availability depends on your graphics hardware,
driver, and OpenShot build. Restart OpenShot after changing either :guilabel:`GPU processing` or
:guilabel:`Preferred GPU`.

Reading video, applying effects, and encoding an export are separate steps. Accelerating one does not guarantee
that the others use the GPU. Export encoding is selected separately; see :ref:`export_hardware_accel_ref`.

.. list-table::
   :widths: 36 80
   :header-rows: 1

   * - Setting
     - Description
   * - GPU processing
     - Automatic (Vulkan) enables supported GPU video processing. CPU compatibility mode uses CPU video processing. Restart after changing this setting.
   * - Preferred GPU
     - Leave Automatic (recommended) selected to try available GPUs, or select a specific GPU for Vulkan video processing. Restart after changing this setting.
   * - CPU Processing Threads
     - Number of CPU workers used for effects and other processing. More threads are not always faster.
   * - CPU Video Codec Threads
     - Number of CPU workers used by video codecs for decoding and encoding.
   * - Use Blender GPU rendering for Animated Titles
     - Enable GPU rendering for Blender-based animated titles.

.. _gpu_automatic_selection_ref:

Choosing a GPU
""""""""""""""

**Recommended:** leave :guilabel:`GPU processing` on :guilabel:`Automatic (Vulkan)` and
:guilabel:`Preferred GPU` on :guilabel:`Automatic (recommended)`.

- OpenShot tries discrete GPUs before integrated GPUs and uses the first one that works.
- If no compatible GPU is available, OpenShot uses the CPU.
- To use a particular GPU, select its name under :guilabel:`Preferred GPU`. If it cannot be used,
  OpenShot uses the CPU instead.
- **Restart OpenShot after changing either setting.**

Open :ref:`gpu_inspector_ref` to see the selected GPU and its activity. OpenShot uses one GPU for video
processing; it does not combine GPUs. For laptops with more than one GPU, see :ref:`gpu_hybrid_graphics_ref`.

.. _gpu_fallback_ref:

When the CPU Is Used
""""""""""""""""""""

OpenShot can use the GPU for some tasks and the CPU for others. For example, a video may need CPU decoding
while its effects still run on the GPU. **An amber indicator does not mean GPU acceleration is off.**

OpenShot falls back to CPU processing when a format or driver needs it. If playback becomes unstable,
try :guilabel:`CPU compatibility mode` and restart. After a graphics-driver reset, restart OpenShot before
trying GPU processing again. See :ref:`gpu_playback_problems_ref`.

.. _gpu_intel_compatibility_ref:

Intel GPUs
""""""""""

Intel graphics can still accelerate supported effects, preview, and exports. To avoid known decoding
problems, OpenShot reads these videos using the CPU:

- **AV1 videos** on Intel GPUs.
- **Certain H.264 videos**, including some GoPro recordings.

These safeguards are enabled by default on Windows and Linux. Leave them enabled for normal editing;
updating your driver does not turn them off. If you see green or corrupted video, follow
:ref:`gpu_intel_windows_ref`.

.. _preferences_keyboard_ref:

Keyboard
--------
.. image:: images/preferences-7-keyboard.png

This section allows you to view and customize hotkeys for various actions in the application.
Here, you can assign and manage multiple shortcuts for the same action and restore default shortcuts if needed.

- **Assign Multiple Shortcuts**:
  You can assign multiple keyboard shortcuts to the same action by separating them with a pipe (``|``) delimiter.
  This flexibility allows you to configure as many shortcuts as you need for each action.
- **Immediate Application**:
  No restart is required after adjusting keyboard shortcuts. Changes are applied immediately, so you can start using
  your updated shortcuts right away.
- **Restore Default Shortcuts**:
  If needed, you can reset all keyboard shortcuts to their default settings by clicking on the
  :guilabel:`Restore Defaults: Keyboard` button located in the bottom-left corner of the Preferences screen.
- **Unique Shortcuts**:
  Each keyboard shortcut must be unique. If there are any duplicate shortcuts, they will be highlighted in **red**
  and will not function until the conflict is resolved.

For more detailed information on how to use and customize keyboard shortcuts, see :ref:`keyboard_shortcut_ref`.

Location
--------

.. image:: images/preferences-8-location.png

Default file path locations for saving/opening projects, importing files, and exporting videos can
be configured here. This can save you time by defaulting the open/save file dialogs to the most appropriate
starting folder (options described below).

.. table::
   :widths: 36 80

   ================================  ==================
   Setting                           Description
   ================================  ==================
   File Import                       Default folder to choose when importing a file
   Save or Open Project              Default folder to choose when saving or opening a project file
   Video Export                      Default folder to choose when exporting a video
   Unsaved Project Assets Folder     Folder for assets created before a project is saved (restart required)
   ================================  ==================

On Linux, the unsaved assets folder defaults to ``~/Videos/.openshot-tmp`` when
``~/Videos`` exists and the hidden child folder is writable. Otherwise, OpenShot
uses ``~/.openshot_qt``, which is also the default on other platforms. You can
choose a different folder in Preferences. Saving a project relocates its assets
into the project's ``<project>_assets`` folder; subsequent titles and animations
use that folder. These assets can include media needed by an unsaved project or
crash recovery, so do not delete the folder as ordinary disposable cache data.

.. table::
   :widths: 25 80

   ================================  ==================
   Values                            Description
   ================================  ==================
   **Recent Folder**                 The last folder used for this same operation. Project folders, Import folders, and Export folders are tracked separately.
   **Project Folder**                The current project folder (or the user's home folder, if the project is not yet saved)
   ================================  ==================

.. _preferences_advanced_ref:

Advanced
--------

.. image:: images/preferences-5-debug.png

The Advanced tab includes ComfyUI integration and debugging options.

.. list-table::
   :widths: 30 20 50
   :header-rows: 1

   * - Setting
     - Default
     - Description
   * - Comfy UI URL
     - ``http://127.0.0.1:8188``
     - URL of your local or remote ComfyUI server
   * - User Interface Debug Logging
     - Disabled
     - Record interface and project details in ``openshot-qt.log``. The matching ``--debug-ui`` (or ``--debug``) argument enables these details for one launch, including terminal output. See :ref:`logging_ref`.
   * - Video & Audio Engine Debug Logging
     - Disabled
     - Record video and audio processing details in ``libopenshot.log``. The matching ``--debug-engine`` argument enables these details for one launch, including terminal output. Logs can grow quickly; turn off when finished. See :ref:`logging_ref`.
   * - Send Anonymous Metrics and Errors
     - Enabled
     - Send anonymous telemetry and error reports
   * - Show Playback Performance (FPS)
     - Disabled
     - Display live FPS in preview playback
   * - Show Export Dialog when Finished
     - Enabled
     - Display the Export Video window when export completes, with a summary of the result. See :ref:`export_complete_ref`.
   * - Celebrate Exports
     - First Export
     - Show a burst of confetti when an export succeeds: on the ``First Export`` only, on ``Every Export``, or ``Never``

The ComfyUI **Check** button updates an inline status icon: green checkmark for success, red icon for failure.
If OpenShot cannot reach this server, AI context menu options are hidden.
See :ref:`ai_ref` for setup details, requirements, and workflow options.

.. _preferences_reset_ref:

Reset (Default Values)
----------------------

To reset **all** preferences to their default values, please delete the ``openshot.settings`` file and
re-launch OpenShot. The settings file can be located at this path: ``~/.openshot_qt/openshot.settings`` or
``C:\Users\USERNAME\.openshot_qt\openshot.settings``. When OpenShot is re-launched, it will create the
missing ``openshot.settings`` file with default values.

Optionally, you can delete the entire ``.openshot_qt/`` folder and re-launch OpenShot. However, please make a
**backup** of any customized folders: **emojis, presets, profiles, recovery, title_templates, transitions,
or yolo**. For example, your ``/recovery/`` sub-folder contains backup copies of all your
existing projects (``*.osp`` files).

Deleting the ``.openshot_qt/`` folder is the quickest method to restore OpenShot preferences and settings
to their Default values (i.e. also called a `clean install`). When OpenShot is re-launched, it will create
any missing folders (i.e. ``.openshot_qt/``) and settings files. See our
`step-by-step guide <https://github.com/OpenShot/openshot-qt/wiki/Clean-Installation-of-OpenShot>`_ for more
information about **clean installs** of OpenShot.
