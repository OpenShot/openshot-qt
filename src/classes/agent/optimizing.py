"""
 @file
 @brief This file contains CLI access to the shared optimized-preview queue.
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

from .protocol import CommandError


def command(service, method, params):
    file = service.obj("file", params["id"])
    if file.data.get("media_type") != "video":
        raise CommandError("invalid_argument", "Only imported video files can be optimized.")
    window_proxy = getattr(service.app.window, "proxy_service", None)
    if window_proxy is not None and service.optimize_service not in (None, window_proxy):
        if service.optimize_service._jobs:
            raise CommandError("busy", "Cancel or finish headless optimization before using the editor queue.")
        service.optimize_service.shutdown()
        service.optimize_service = None
    if service.optimize_service is None:
        from classes.proxy_service import ProxyService
        window = service.app.window
        service.optimize_service = getattr(window, "proxy_service", None)
        if service.optimize_service is None:
            service.optimize_service = ProxyService(None)
            service.app.aboutToQuit.connect(service.optimize_service.shutdown)
        proxy = service.optimize_service

        def finished(file_id, state):
            # Only track jobs started by this CLI service. The GUI queue may
            # contain other files, and completed state is also visible on File.
            for key, result in service.optimizations.items():
                if key[1] == file_id and result["state"] in ("queued", "running", "canceling"):
                    result["state"] = "cancelled" if state == "canceled" else state

        def generated(file_id, reader, error):
            if error and error != "__canceled__":
                for key, result in service.optimizations.items():
                    if key[1] == file_id:
                        result.update(state="failed", error=error)

        proxy.job_finished.connect(finished)
        proxy.proxy_generated.connect(generated)
    proxy = service.optimize_service
    key = (service.app.project.get("id"), file.id)
    if method == "file.optimize":
        if not proxy.get_active_job_for_file(file.id):
            service.optimizations[key] = {"state": "queued"}
        proxy.create_for_files([file])
    elif method == "file.optimize.cancel":
        proxy.cancel_job(file.id)
    active = proxy.get_active_job_for_file(file.id)
    result = dict(service.optimizations.get(key, {"state": "not_started"}),
                  file_id=file.id, job_id=file.id, progress=0)
    if active:
        result.update(state=active["status"], progress=active["progress"])
    else:
        # Fetch again: create_for_files may have linked a previously generated
        # preview, or the completion signal may have updated the project.
        file = service.obj("file", file.id)
        if proxy.has_proxy_reader(file) and not proxy.has_missing_proxy(file):
            result.update(state="completed", progress=100,
                          proxy_reader=copy.deepcopy(file.data["proxy_reader"]))
    return result
