"""
 @file
 @brief This file contains an isolated optimized-preview encoding attempt.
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
from pathlib import Path
from types import SimpleNamespace


def main(directory):
    # This process owns all native decoder/encoder state. A driver crash cannot
    # take down the editor, and a retry starts with a fresh CPU-only environment.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import openshot
    from qt_api import QApplication
    from classes.export_settings import preferred_export_codec
    from classes.proxy_service import ProxyService

    directory = Path(directory)
    spec = json.loads((directory / "spec.json").read_text(encoding="utf-8"))
    app = QApplication([])
    app.get_settings = lambda: {}
    app.window = SimpleNamespace(devicePixelRatioF=lambda: spec["thumbnail_scale"])
    service = ProxyService(None)
    service._thumbnail_path_for_frame = lambda file_id, frame: str(
        directory / "thumbnails" / "{}.png".format(frame))
    save_thumbnail = service._save_prewarmed_thumbnail

    def prewarm(frame, file_id, number, rotate):
        if not (Path(spec["thumbnail_directory"]) / "{}.png".format(number)).is_file():
            save_thumbnail(frame, file_id, number, rotate)

    service._save_prewarmed_thumbnail = prewarm
    service._max_optimize_bounds = lambda: tuple(spec["bounds"])
    service._thumbnail_prewarm_rate = lambda: spec["thumbnail_rate"]

    def report(**status):
        temporary = directory / "status.tmp"
        temporary.write_text(json.dumps(status), encoding="utf-8")
        os.replace(str(temporary), str(directory / "status.json"))

    service._update_progress = lambda file_id, progress: report(progress=progress)
    try:
        codec = "libx264"
        if spec["hardware"]:
            codec = preferred_export_codec({
                "h264_vulkan", "h264_videotoolbox", "h264_nvenc",
                "h264_qsv", "h264_amf", "h264_vaapi", "libx264"})
            if codec == "libx264":
                raise RuntimeError("No hardware H.264 encoder is available on the selected GPU")
        result = service._encode_proxy_reader(
            spec["file_id"], spec["file_data"], codec, spec["output_path"])
        report(progress=100, result=result, encoder=codec)
        return 0
    except Exception as exc:
        report(error=str(exc))
        return 1
    finally:
        service.shutdown()
