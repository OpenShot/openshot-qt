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

.. _troubleshoot_ref:

Troubleshooting
===============

If you are experiencing an issue with OpenShot, such as a freeze, crash, or error message, there are many different
techniques which can be useful for troubleshooting the issue.

.. _gpu_playback_problems_ref:

GPU Playback Problems
---------------------

If playback shows corrupted images or becomes unstable, try :guilabel:`Edit → Preferences → Performance →
GPU processing → CPU compatibility mode`, then restart OpenShot. Compare the same clip and effect. You can
return to :guilabel:`Automatic (Vulkan)` after updating your graphics driver. On computers with multiple GPUs,
also check :guilabel:`Preferred GPU`. See :ref:`preferences_performance_ref`.

If memory use is high, reduce the preview size or :guilabel:`Cache Limit (MB)` and close other GPU-heavy
applications. Both system RAM and GPU memory matter; see :ref:`preferences_cache_ref`. When reporting a problem,
include the processing mode, GPU and driver, and the report from :guilabel:`Help → About OpenShot → Copy Version Info`.

.. _gpu_intel_windows_ref:

Intel Graphics on Windows
^^^^^^^^^^^^^^^^^^^^^^^^^

Some videos use CPU decoding for compatibility; GPU effects and other supported tasks can still work.
See :ref:`gpu_intel_compatibility_ref`.

For green, corrupted, or missing video, or playback crashes:

1. Update your graphics driver through your computer manufacturer or
   `Intel's driver installer <https://www.intel.com/content/www/us/en/support/articles/000005629/graphics.html>`_.
2. Leave :guilabel:`Preferred GPU` on :guilabel:`Automatic (recommended)` and restart OpenShot.
3. If the problem continues, select :guilabel:`CPU compatibility mode`, restart, and try the same video.
4. When asking for help, include :guilabel:`Help → About OpenShot → Copy Version Info`, your driver version,
   and whether CPU mode helps. See :ref:`logging_ref`.

.. _gpu_hybrid_graphics_ref:

Laptops and Multiple GPUs
^^^^^^^^^^^^^^^^^^^^^^^^^

On some laptops, Windows uses a different GPU to display OpenShot's window than OpenShot uses to process
video. This can make **Display** use the CPU even while effects use the GPU.

To try using the same GPU for both:

1. Open Windows :menuselection:`Settings --> System --> Display --> Graphics` and select OpenShot.
2. Choose the GPU you want to use, then select the same device in OpenShot's :guilabel:`Preferred GPU` setting.
3. Restart OpenShot and check :ref:`gpu_inspector_ref`.

Direct GPU display also depends on driver support, so CPU display may still be needed.

.. _large_waveform_projects_ref:

Large or Slow Project Files with Audio Waveforms
------------------------------------------------

Older projects with many audio waveforms can have unusually large ``.osp`` files
and take longer to open or save. Older builds stored the waveform measurements
inside the project file, sometimes repeating them for clips and undo history.

The latest build stores these measurements in **separate compressed waveform
files** instead. The project keeps small references to those files, reducing the
data copied during editing and written into the ``.osp`` file. These files describe
audio levels for display, not copies of the audio itself; your media and exported
sound are unchanged.

To update an older project:

1. Open it in the latest build. OpenShot automatically moves embedded waveform
   data into its waveform cache, preserving the existing waveform appearance.
2. Choose :guilabel:`File → Save Project As` to keep the original project as a
   backup, or save normally to update the existing file.
3. Keep the saved project's ``_assets`` folder alongside its ``.osp`` file when
   copying or backing up the project.

For example, ``MyProject.osp`` stores its compressed ``.wfc`` waveform files in
``MyProject_assets/waveforms/``. Each file contains compact numeric measurements
compressed for storage. Identical waveform data can share the same cache file.
OpenShot also uses a local cache while you work, including before the first save.

The first opening still needs to read the old embedded data, so it can take time.
The smaller project file is written when you save. Generating a waveform for a
new, long audio file still requires analyzing that audio. If waveform cache files
are missing, OpenShot can rebuild visible waveforms from the original media.
See :ref:`timeline_waveform_display_ref` for waveform display and regeneration options.

.. _logging_ref:

Using Logs to Troubleshoot a Problem
--------------------------------------

A log is a text file that records what OpenShot is doing, along with warnings
and errors. These files can help the support team understand a problem, even
when you do not see an error message on screen.

OpenShot keeps two main log files in the ``.openshot_qt`` folder inside your home
folder. On Linux and macOS, this location is written as ``~/.openshot_qt/``.
The folder may be hidden in your file manager.

.. list-table:: Main log files
   :header-rows: 1
   :widths: 25 75

   * - File
     - What it records
   * - ``openshot-qt.log``
     - Activity in the editor: starting OpenShot, loading projects, changing
       settings, and using the interface. This is usually the best place to
       start when investigating a problem.
   * - ``libopenshot.log``
     - Activity in OpenShot's video and audio engine, the part that reads media
       and builds the pictures and sound used in previews and exported videos.
       Detailed engine logging can help investigate playback and export problems.

Which logs belong together?
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Each time you open OpenShot, it starts a fresh pair of logs. The two files
with the same ending belong to the same session.

.. list-table::
   :header-rows: 1

   * - Session
     - Editor
     - Video and audio engine
   * - Current or most recently closed
     - ``openshot-qt.log``
     - ``libopenshot.log``
   * - One session earlier
     - ``openshot-qt.log.1``
     - ``libopenshot.log.1``
   * - Two sessions earlier
     - ``openshot-qt.log.2``
     - ``libopenshot.log.2``

Each launch moves the older pairs up one number. OpenShot keeps up to nine
previous sessions, replacing the oldest pair (``.9``) on the next launch.
Debug logs can grow large during a long session. You can delete old logs
while OpenShot is closed.

.. _crash_reporting_ref:

After a crash
^^^^^^^^^^^^^

**Reopen OpenShot once.** The logs from the crash are now
``openshot-qt.log.1`` and ``libopenshot.log.1``. Copy both files to another
folder before opening OpenShot again so you can find them easily.

OpenShot automatically switches both new logs from the usual **Info** level
to **Debug**. This adds details about your actions in the editor, video
playback, and your graphics card.

If OpenShot crashes again, detailed logging continues the next time you
open it. After you close OpenShot normally, the next launch uses your
usual settings. You do not need to change any preferences.

If you contact support, describe what you were doing just before the crash.
Include the saved pair and, if you tried to reproduce the problem, the two
new logs as well. Review the files for private details, such as file names
and folder paths, before sharing them.

What are the fault logs?
^^^^^^^^^^^^^^^^^^^^^^^^

You may also see two temporary files in the log folder. If the usual logs
stop recording during a crash, OpenShot can still save a **stack trace**
in these files. A stack trace lists the steps the software was taking when
it stopped.

* ``python-fault.log`` records details from the editor.
* ``native-fault.log`` records details from the video engine and other libraries.

When you reopen OpenShot, it copies the contents of each fault log into the matching
``.log.1`` files and resets the temporary files. It's normal for them to be
empty. You can usually leave these temporary files alone.

What gets shared?
^^^^^^^^^^^^^^^^^

You can turn **Send Anonymous Metrics and Errors** on or off in
**Edit → Preferences → Advanced**. When sharing is on:

* **Sentry** may receive a report the next time you open OpenShot. It can
  include your OpenShot version, operating system, graphics card and driver,
  recent actions, and where OpenShot stopped working.
* **Google Analytics** receives a short error category, whether the error
  was fatal, and basic version and system information.

Your log files, projects, and media stay on your computer. You can still
use the logs to troubleshoot a problem with sharing turned off.

Choose which part of OpenShot to log
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Open **Edit → Preferences → Advanced** to find these two settings:

.. list-table:: Preferences and matching terminal options
   :header-rows: 1
   :widths: 45 30 25

   * - Preference
     - Matching argument
     - Log file
   * - User Interface Debug Logging
     - ``--debug-ui``
     - ``openshot-qt.log``
   * - Video & Audio Engine Debug Logging
     - ``--debug-engine``
     - ``libopenshot.log``

Both preferences are off by default, which keeps the normal summary messages.
Turning one on adds detail to its log file immediately. It does not change the
other log or add messages to the terminal. Preferences stay enabled between
launches until you turn them off.

**User Interface Debug Logging** is a good starting point for problems with
startup, project loading, settings, or the interface. **Video & Audio Engine
Debug Logging** adds details about video and audio processing, which can help
investigate playback and export problems. Engine logs can grow very quickly
and may slow OpenShot down. Turn this setting on shortly before repeating the
problem, then turn it off afterward.

The engine preference was previously called **Debug Mode (Verbose)**. Its saved
on/off setting carries over to the new name.

Use a terminal for one launch
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A terminal is a window where you type commands. The matching arguments enable
the same extra detail as the preferences, and also display it in the terminal:

.. code-block:: bash

   openshot-qt --debug-ui

This records interface details for one launch. The familiar ``--debug`` and
shorter ``-d`` options mean exactly the same thing as ``--debug-ui``.
For video and audio engine details, use:

.. code-block:: bash

   openshot-qt --debug-engine

To collect both types of detail together:

.. code-block:: bash

   openshot-qt --debug-ui --debug-engine

Repeat the steps that cause the problem, then close OpenShot and collect the
logs. These arguments do not change your saved preferences. After a normal exit,
OpenShot returns to your usual logging settings on the next launch.

Other logging options
^^^^^^^^^^^^^^^^^^^^^

Most users only need the two controls above. The following options let you
choose how much detail goes into the files or appears in the terminal.
Here, *console* means the terminal output. For the complete list of application
launch options, see :ref:`launch_options_ref`. To edit projects or automate
exports from the terminal, see :ref:`cli_ref`.

.. list-table:: Logging options
   :header-rows: 1
   :widths: 40 60

   * - Option
     - What it does
   * - ``--debug-ui``, ``--debug``, or ``-d``
     - Enables User Interface Debug Logging in its file and the terminal.
   * - ``--debug-engine``
     - Enables Video & Audio Engine Debug Logging in its file and the terminal.
   * - ``--debug-file``
     - Adds editor details to ``openshot-qt.log`` without adding terminal detail.
   * - ``--debug-console``
     - Adds editor details in the terminal without adding file detail.
   * - ``--log-level LEVEL``
     - Sets the detail for both logs and their terminal output.
   * - ``--log-file-level LEVEL``
     - Sets the detail for both log files, leaving terminal settings alone.
   * - ``--log-console-level LEVEL``
     - Sets the detail in the terminal for both the editor and engine,
       leaving file settings alone.

Replace ``LEVEL`` with ``debug`` for detailed messages or ``info`` for the
normal summary. ``warning`` shows warnings and errors; ``error`` shows errors
and critical failures; ``critical`` shows only critical failures. ``off`` stops
ordinary log messages, but existing crash diagnostics may still be written.
Uppercase names such as ``DEBUG`` work too.

For example, to collect detailed messages in **both files** while keeping the
terminal at its usual level:

.. code-block:: bash

   openshot-qt --log-file-level debug

This also enables the large engine log, so use it briefly. The older
``--debug-file`` and ``--debug-console`` options still work even though they
are not listed in ``--help``.

Environment variables
^^^^^^^^^^^^^^^^^^^^^^^

An environment variable is a named setting passed to a program when it starts.
These are useful when starting OpenShot from a script or when a support person
asks you to try a particular setting. You do not need to set them for normal use.

.. list-table:: Optional environment settings
   :header-rows: 1
   :widths: 45 55

   * - Variable
     - What it controls
   * - ``OPENSHOT_LOG_LEVEL``
     - Detail in both files and the terminal.
   * - ``OPENSHOT_LOG_FILE_LEVEL``
     - Detail in both files only.
   * - ``OPENSHOT_LOG_CONSOLE_LEVEL``
     - Detail in the terminal only, for both parts of OpenShot.
   * - ``LIBOPENSHOT_LOG_LEVEL``
     - Detail for the video and audio engine, in its file and the terminal.
   * - ``LIBOPENSHOT_LOG_FILE_LEVEL``
     - Detail in ``libopenshot.log`` only.
   * - ``LIBOPENSHOT_LOG_CONSOLE_LEVEL``
     - Engine detail in the terminal only.

For example, this Linux/macOS terminal command requests detailed engine logging
in its file for one launch:

.. code-block:: bash

   LIBOPENSHOT_LOG_FILE_LEVEL=debug openshot-qt

If settings overlap, command-line options take priority, followed by environment
variables, temporary logging after a crash, Preferences, and the normal
defaults. Each control only affects the output it describes. For example,
``--debug`` does not override the engine preference.
Temporary overrides do not change your saved preferences. Hover over either
checkbox to see whether another setting is controlling that log file.

Within the environment settings, ``LIBOPENSHOT_`` values take priority over
``OPENSHOT_`` values for the engine. Within either group, a file-only or
console-only level takes priority over the general level. Command-line options
follow the same file/console rule. Conflicting command-line levels for the same
output are rejected; invalid environment levels are reported and ignored.

For older scripts, ``LIBOPENSHOT_DEBUG`` still enables detailed engine messages
in the terminal whenever it is present, even if its value is ``0``. The newer
level settings take priority over it. ``LIBOPENSHOT_LOG_FILE`` is intended for
programs using the engine separately; OpenShot itself uses the log folder above.
Changing logging settings does not change your error-reporting preference.

Windows 11 Unresponsive
-----------------------

If you experience a freeze on Windows 11, this is a known issue with PyQt5 and Windows 11, related to the
accessibility features in Qt. This is triggered by pressing :kbd:`Ctrl+C` in OpenShot (*only on Windows 11*).
OpenShot will become unresponsive and a memory leak is also present (i.e. the longer OpenShot is unresponsive,
the larger your memory leak will become until OpenShot finally crashes or the user kills the process).

A simple work-around is to avoid :kbd:`Ctrl+C` on Windows 11, and instead use the right-click Copy/Paste menus. Another
work-around is to remap your "Copy" from :kbd:`Ctrl+C` to something else, for example :kbd:`Alt+C`. You can change
your keyboard mappings in the OpenShot Preferences. See :ref:`preferences_keyboard_ref`.

Windows Debugging with GDB
--------------------------

If you are experiencing a crash or freeze with OpenShot in Windows 10/11, the following step by step instructions
will help you determine the cause of the crash. These instructions will display a stack trace of OpenShot's source code,
at the location of the crash. This information can be extremely useful for our development team, and very useful to
attach to bug reports (for a quicker resolution).

Install the Latest Daily Build
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Before attaching a debugger, please download the **latest version** of OpenShot: https://www.openshot.org/download#daily.
Install this version of OpenShot to the default location: ``C:\Program Files\OpenShot Video Editor\``. For details
instructions on debugging OpenShot on Windows, please see `this wiki <https://github.com/OpenShot/openshot-qt/wiki/Windows-Debugging-with-GDB>`_.

Install MSYS2
^^^^^^^^^^^^^

The Windows version of OpenShot is compiled using an environment called MSYS2. In order to attach the GDB debugger
to our executable, ``openshot-qt.exe``, you must first install MSYS2. This step is only required once.

1. Download & Install MSYS2: `<http://www.msys2.org/>`_
2. Run ``MSYS2 MinGW x64`` command prompt (for example: ``C:\msys64\msys2_shell.cmd -mingw64``)
3. Update all packages (*Copy/Paste the following command*):

   .. code-block:: shell

      pacman -Syu

4. Install GDB debugger (*Copy/Paste the following command*):

   .. code-block:: shell

      pacman -S --needed --disable-download-timeout mingw-w64-x86_64-toolchain

Launch OpenShot with GDB Debugger
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Run ``MSYS2 MinGW x64`` command prompt (for example: ``C:\msys64\msys2_shell.cmd -mingw64``)

Update the PATH (*Copy/Paste the following commands*):

.. code-block:: bash

    export PATH="/c/Program Files/OpenShot Video Editor/lib:$PATH"
    export PATH="/c/Program Files/OpenShot Video Editor/lib/PyQt5:$PATH"

Load OpenShot into the GDB debugger (*Copy/Paste the following commands*):

.. code-block:: bash

    cd "/c/Program Files/OpenShot Video Editor"/
    gdb openshot-qt.exe

Launch OpenShot from GDB prompt (*Copy/Paste the following command*):

.. code-block:: bash

    run --debug

Print Debugging Info
^^^^^^^^^^^^^^^^^^^^

Once OpenShot has launched successfully with GDB attached, all you need to do is trigger a crash or freeze in OpenShot.
When a crash occurs, switch back to the MSYS2 MinGW64 terminal and run one of the following commands
(by typing it and pressing ENTER). Usually, the first command to enter is ``bt``, which stands for ``backtrace``.
More commands are listed below.

.. code-block:: bash

    (gdb) run            (launch openshot-qt.exe)
    (gdb) CTRL + C       (to manually break out   OR   wait for a crash / segmentation fault)
    (gdb) bt             (Print stack trace for the current thread #)
    (gdb) info threads   (to view all threads, and what they are doing. Look for `__lll_lock_wait` for Mutex/deadlocks)
    (gdb) thread 35      (Switch to thread number, for example thread 35)

High DPI / 4K Monitors
----------------------

OpenShot Video Editor provides robust support for High DPI (Dots Per Inch)
monitors, ensuring that the interface looks sharp and is easily readable on
displays with various DPI settings. This support is particularly helpful on 4K
monitors and other high-resolution displays.

Per Monitor DPI Awareness
^^^^^^^^^^^^^^^^^^^^^^^^^

OpenShot is DPI aware on a per-monitor basis, meaning it can adjust its scaling
dynamically depending on the DPI settings of each connected monitor. This helps
provide a consistent experience across different displays.

DPI Scaling on Windows
^^^^^^^^^^^^^^^^^^^^^^

On Windows, OpenShot rounds the scaling factor to the nearest whole value to
maintain visual integrity. This helps avoid visual artifacts in the UI and
keeps interface elements crisp and well-aligned. Due to this rounding, some
scaling options can lead to larger fonts and UI elements than expected.

- **125% scaling** rounds to **100%**
- **150% scaling** rounds to **200%**

Workarounds for Fine-Grained Adjustment
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

While rounding helps maintain a clean interface, there are workarounds for
users who require more precise control over scaling. These methods are **not
recommended** due to potential visual artifacts:

- **QT_SCALE_FACTOR_ROUNDING_POLICY=PassThrough**

  - Setting this environment variable can disable rounding and allow more precise scaling.
  - **Note:** This may cause visual artifacts, particularly in the timeline, and is not recommended.

- **QT_SCALE_FACTOR=1.25** (or similar value)

  - Manually setting the scale factor can provide finer adjustments to the font and UI scaling.
  - This can also be set via Preferences (User Interface Scale), but expect border/line issues on Windows with fractional scales.
  - **Note:** This method can also lead to visual artifacts and make OpenShot harder to use.

For more info on adjusting these environment variables, please visit
https://github.com/OpenShot/openshot-qt/wiki/OpenShot-UI-too-large.
