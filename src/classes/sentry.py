"""
 @file
 @brief This file manages the optional Sentry SDK
 @author Jonathan Thomas <jonathan@openshot.org>
 @author FeRD (Frank Dana) <ferdnyc@gmail.com>

 @section LICENSE

 Copyright (c) 2008-2021 OpenShot Studios, LLC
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

import platform
import re
import datetime

from classes import info
from classes.logger import log

try:
    import distro
except ModuleNotFoundError:
    distro = None

try:
    import sentry_sdk as sdk
except ModuleNotFoundError:
    sdk = None

# seconds required between errors
min_error_freq = 1
last_send_time = None
last_event_message = None

def init_tracing():
    """Init all Sentry tracing"""
    if not sdk:
        log.info('No sentry_sdk module detected (error reporting is disabled)')
        return

    # Determine sample rate for errors & transactions
    sample_rate = 0.0
    traces_sample_rate = 0.0
    if (info.VERSION == info.ERROR_REPORT_STABLE_VERSION
            and info.ERROR_REPORT_IS_RELEASE):
        sample_rate = info.ERROR_REPORT_RATE_STABLE
        traces_sample_rate = info.TRANS_REPORT_RATE_STABLE
        environment = "production"
    else:
        sample_rate = info.ERROR_REPORT_RATE_UNSTABLE
        traces_sample_rate = info.TRANS_REPORT_RATE_UNSTABLE
        environment = "unstable"

    if info.ERROR_REPORT_STABLE_VERSION:
        log.info("Sentry initialized for '%s': %s sample rate, %s transaction rate" % (environment,
                                                                                       sample_rate,
                                                                                       traces_sample_rate))

    def before_send(event, hint):
        """
        Function to filter out repetitive Sentry.io errors before sending them
        """
        global last_send_time
        global last_event_message

        if event.get("tags", {}).get("recovered") == "true":
            return enrich_event(event)

        # Prevent rapid errors
        current_time = datetime.datetime.now()
        if last_send_time:
            time_since_send = (current_time - last_send_time).total_seconds()
            if time_since_send < min_error_freq:
                log.debug("Report prevented: Recent error reported")
                return None

        # Prevent repeated errors
        event_message = event.\
            get("logentry", {"message": None}).\
            get("message", None)
        if last_event_message and last_event_message == event_message:
            log.debug("Report prevented: Same as last Error")
            return None

        # This error will send. Update the last time and last message
        log.debug("Sending Error")
        last_send_time = current_time
        last_event_message = event_message
        return enrich_event(event)

    # Sentry is optional. If transport setup fails due to a broken host
    # environment (for example malformed proxy variables), continue startup
    # without telemetry instead of crashing the entire application.
    try:
        sdk.init(
            "https://21496af56ab24e94af8ff9771fbc1600@o772439.ingest.sentry.io/5795985",
            sample_rate=sample_rate,
            traces_sample_rate=traces_sample_rate,
            release=f"openshot@{info.VERSION}",
            environment=environment,
            debug=False,
            before_send=before_send
        )
    except Exception as ex:
        log.warning("Sentry initialization failed, disabling error reporting: %s", ex)
        return
    if _supports_tagging():
        configure_platform_tags(sdk)
    else:
        sdk.configure_scope(platform_scope)


def platform_scope(scope):
    configure_platform_tags(scope)


def configure_platform_tags(sdk_or_scope):
    sdk_or_scope.set_tag("system", platform.system())
    sdk_or_scope.set_tag("machine", platform.machine())
    sdk_or_scope.set_tag("processor", platform.processor())
    sdk_or_scope.set_tag("platform", platform.platform())
    if distro and platform.system() == "Linux":
        sdk_or_scope.set_tag("distro", " ".join(distro.linux_distribution()))
    sdk_or_scope.set_tag("locale", info.CURRENT_LANGUAGE)


def disable_tracing():
    """Disable all Sentry tracing requests"""
    global _pending
    _pending = None
    if sdk:
        sdk.init(dsn="")


def set_tag(*args):
    if sdk and _supports_tagging():
        sdk.set_tag(*args)


def set_user(*args):
    if sdk and _supports_tagging():
        sdk.set_user(*args)


def set_context(*args):
    if sdk and _supports_tagging():
        sdk.set_context(*args)


def _supports_tagging():
    """Returns whether the imported sentry-sdk has tag-related
    methods such as set_tag, set_user, set_context.

    Those methods were introduce on 0.13.1 version. Checking this
    before calling those methods on the sentry-sdk avoids crashing
    Openshot in case an old sdk is installed.
    """
    return all([hasattr(sdk, method) for method in ["set_tag", "set_user", "set_context"]])


# Read by before_send on arbitrary threads. Publish complete snapshots without
# calling Qt or the native GPU API from inside a Sentry callback.
_system = {}
_pending = None
_TAGS = ("app_version", "video_version", "audio_version", "package_type", "build_name",
         "official", "qt", "binding", "os", "cpu", "memory", "backend", "gpu",
         "gpu_vendor", "gpu_driver", "vulkan_api", "gpu_count", "recovery_debug",
         "gpu_probe", "gpu_lost", "hw-decoder", "cache-mode", "build_type", "build_date",
         "openshot-qt_commit", "libopenshot_commit", "libopenshot-audio_commit")


def configure_system(settings, native):
    from qt_api import QT_API, QT_VERSION_STR, BINDING_VERSION_STR
    from classes import distribution, exceptions, log_config, release_details, system_info

    global _system, _pending
    metadata = release_details.get_build_details()
    system = dict(distribution.get_distribution_info(), video_version=native.OPENSHOT_VERSION_FULL,
                  audio_version=getattr(native, "GetAudioVersion", lambda: "unknown")(),
                  qt=QT_VERSION_STR, binding=f"{QT_API} {BINDING_VERSION_STR}",
                  os=system_info.get_os_details(), cpu=system_info.get_cpu_details(),
                  memory=system_info.get_ram_details(), recovery_debug=log_config.recovery,
                  build_date=metadata.get("date"), build_type=metadata.get("build_type"))
    for project in ("openshot-qt", "libopenshot", "libopenshot-audio"):
        component = metadata.get(project) or {}
        if component.get("CI_COMMIT_SHA"):
            system[project + "_commit"] = component["CI_COMMIT_SHA"]
    for key in ("cache-mode", "cache-limit-mb", "cache-max-frames", "cache-ahead-percent",
                "cache-preroll-min-frames", "cache-preroll-max-frames", "omp_threads_number",
                "ff_threads_number", "hw-decoder", "graca_number_de", "graca_number_en"):
        system[key] = settings.get(key)
    _system = system
    exceptions.save_session(system)
    if exceptions.previous_session:
        log.warning("Previous session ended unexpectedly. Recovery logging enabled for this session. "
                    "Previous evidence: %s", exceptions.previous_session["trace"])
        if settings.get("send_metrics"):
            _pending = exceptions.previous_session


def device_lost():
    from classes import exceptions
    global _system
    _system = dict(_system, gpu_lost=True)
    exceptions.save_session(_system)


def update_gpu(state):
    from classes import exceptions
    global _system
    devices = [{k: v for k, v in device.items() if k != "uuid"}
               for device in state["devices"] if device["type"] != "software"]
    active = next((d for d in devices if d["name"] == state["selected"]), {})
    previews = [{key: preview[key] for key in ("name", "native_draws", "cpu_draws")}
                for preview in state["previews"]]
    system = dict(_system, previews=previews, backend=state["backend"], gpu_probe=state["probe"],
                  gpu_count=len(devices), devices=devices[:8], gpu=state["selected"],
                  gpu_vendor=active.get("vendor"), gpu_driver=active.get("driver"),
                  vulkan_api=active.get("vulkan_api"), encoders=state["encoders"],
                  readbacks=state["readbacks"], upload_failures=state["upload_failures"])
    if _system != system:
        _system = system
        exceptions.save_session(system)


def enrich_event(event):
    contexts = event.setdefault("contexts", {})
    tags = event.setdefault("tags", {})
    system = contexts.setdefault("openshot", _system.copy())
    for key in _TAGS:
        value = system.get(key)
        if value is not None and value != "":
            tags[key] = str(value)[:200]
    if "previous_session" in contexts:
        # The SDK can attach the stack, argv and breadcrumbs of the reporting
        # process. None of those describe the previous shutdown.
        for field in ("breadcrumbs", "threads", "stacktrace", "extra", "transaction"):
            event.pop(field, None)
        contexts.pop("trace", None)
    return event


def _native_signature(stack):
    """Skip the signal trampoline and CPython re-raise when grouping faults."""
    for frame in stack:
        if re.search(r"(?:!|::)(?:raise|pthread_kill|__pthread_kill|abort|printStackTrace|abortHandler)\b", frame):
            continue
        if re.match(r"^(?:libc[.-]|libpthread[.-]|libsystem_|libpython|python[\d.]*(?:[!+]|$)|libffi[.-])", frame):
            continue
        if frame.startswith(("???", "0x")):
            continue
        # Keep a module-relative offset for stripped modules, never an absolute PC.
        return re.sub(r"\s*\[?0x[\da-fA-F]+\]?$", "", frame) if "+" not in frame else frame
    return ""


def report_previous_session():
    """Send once, after the version check has configured sampling and consent."""
    global _pending
    if not _pending or not sdk:
        return
    previous, _pending = _pending, None
    trace = previous["trace"]
    system = previous.get("system") or {}
    if not isinstance(system, dict):
        system = {}
    kind = "no fault recorded"
    signature = ""
    if trace.get("stack") or trace.get("signal") or trace.get("exception_code"):
        kind = "native fault"
        if trace.get("exception_code"):
            kind += " " + trace["exception_code"]
        elif trace.get("signal"):
            kind += " signal " + trace["signal"]
        signature = _native_signature(trace.get("stack", []))
    elif trace.get("python_stack"):
        kind = "Python fault"
        signature = "{filename}:{lineno} in {function}".format(**trace["python_stack"][0])
    elif trace.get("vk_error"):
        kind = trace["vk_error"]
    elif "upload_failures" in trace:
        kind = "GPU image upload unavailable"
    elif trace.get("gpu_match") == "no":
        kind = "different OpenGL and Vulkan devices"
    elif trace.get("last_engine_method"):
        kind = "last engine call"
        signature = trace["last_engine_method"]
    if kind == "no fault recorded" and trace.get("phase"):
        kind += {"shutdown": " during shutdown", "os-session-end": " after OS session end"}[trace["phase"]]
    operation = trace.get("operation", "")
    engine = trace.get("stack") or trace.get("signal") or trace.get("exception_code") or trace.get("vk_error")
    tags = {"component": "libopenshot" if engine else "openshot-qt", "recovered": "true"}
    for key in ("signal", "exception_code", "access", "gl_vendor", "gl_renderer", "gl_version", "gl_external_memory",
                "gl_external_semaphore", "gpu_match", "vulkan_device", "vk_error", "operation", "phase"):
        if key in trace:
            tags[key] = trace[key]
    parts = [part for part in (kind, signature, operation) if part]
    summary = " — ".join(parts)
    event = {"level": "error", "message": "Unexpected shutdown — " + summary,
             "tags": tags, "fingerprint": ["openshot-recovery"] + parts,
             "contexts": {"previous_session": trace, "openshot": system}}
    if trace.get("simulation"):
        tags["simulated_crash"] = "true"
        tags["crash_mode"] = trace["simulation"]
        event["fingerprint"] = ["openshot-simulated-crash", trace["simulation"]]
    frames = []
    if trace.get("stack"):
        # Sentry expects oldest frame first. Keep the Python thread dump as
        # supporting context: the failing native thread may have no Python frame.
        frames = [{"function": frame, "platform": "native"} for frame in reversed(trace["stack"])]
    elif trace.get("python_stack"):
        frames = list(reversed(trace["python_stack"]))
    if frames:
        event["exception"] = {"values": [{
            "type": kind, "value": summary, "stacktrace": {"frames": frames},
            "mechanism": {"type": "openshot.recovery", "handled": False},
        }]}
    if system.get("app_version"):
        event["release"] = "openshot@" + str(system["app_version"])
    try:
        sdk.capture_event(event)
    except Exception:
        log.warning("Could not submit previous-session diagnostics", exc_info=True)
