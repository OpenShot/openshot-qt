"""
 @file
 @brief This file deals with unhandled exceptions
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

import faulthandler
import json
import os
from pathlib import Path
import re
import shutil
import threading

from classes import log_config

# Only the first running editor owns the marker. A second editor is not
# evidence of a crash and must not clear the first one's recovery state.
_owner = None
_fault_log = None
_marker = None
_lock = threading.Lock()
previous_session = None
_LOG_BYTES = 512 * 1024


def session_tail(path, boundary=None):
    """Read at most 512 KiB, even for a single oversized debug line."""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - _LOG_BYTES))
            tail = stream.read(_LOG_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""
    return tail.rsplit(boundary, 1)[-1] if boundary else tail


def evidence(native, ui):
    """Extract diagnostic fields, never arbitrary log lines or media paths."""
    details = {}
    steps = []
    stack = []
    vulkan_uuid = None
    gl_ids = set()
    # Ignore incomplete legacy blocks, which can run into unrelated log messages.
    legacy, _, _ = native.rpartition("---- End of Stack Trace ----")
    _, start, block = legacy.rpartition("---- Unhandled Exception: Stack Trace ----")
    if start:
        for line in block.splitlines()[1:25]:
            symbol = re.split(r"[/\\]", line.strip())[-1]
            symbol = re.sub(r"\s+\[0x[\da-fA-F]+\]$", "", symbol)
            if symbol and symbol != "???":
                stack.append(symbol[:240])
    for line in native.splitlines():
        line = re.sub(r"^\d{4}-\d\d-\d\d [\d:]+ \w+ \[\d+\] ", "", line).strip()
        method = re.match(r"^[A-Za-z_]\w*::\w+", line)
        if line.startswith("GPU presentation Qt context: "):
            for field in line.split(": ", 1)[1].split("; "):
                key, _, value = field.partition("=")
                if key in ("vendor", "renderer", "version", "OpenGL ES", "external memory", "external semaphore"):
                    details["gl_" + key.replace(" ", "_").lower()] = value[:200]
        elif line.startswith("GPU presentation Vulkan device: "):
            device, _, vulkan_uuid = line.split(": ", 1)[1].partition("; UUID=")
            details["vulkan_device"] = device[:200]
            gl_ids.clear()
        elif line.startswith("GPU presentation OpenGL device UUID="):
            gl_ids.add(line.partition("=")[2])
        elif method:
            details["last_engine_method"] = method.group()[:120]
        elif line.startswith(("GPU ", "Vulkan ")):
            error = re.search(r"\bVK_ERROR_[A-Z0-9_]+\b", line)
            if error:
                details.pop("operation", None)
                details["vk_error"] = error.group()
                operation = line[:error.start()].strip(": ")
                if re.fullmatch(r"[\w :;()-]{1,160}", operation):
                    details["operation"] = operation
                steps.append(error.group())
            elif line.startswith("GPU image upload unavailable"):
                steps.append("GPU image upload unavailable")
                count = re.search(r"\((\d+) failures\)", line)
                if count:
                    details["upload_failures"] = int(count[1][:12])
            elif line.startswith("Vulkan decode trace "):
                match = re.search(r"\b(vk\w+) (begin|complete)\b", line)
                if match:
                    steps.append(match.group())
    if vulkan_uuid and gl_ids:
        details["gpu_match"] = "yes" if vulkan_uuid in gl_ids else "no"
    if stack:
        details["stack"] = stack
    if steps:
        details["gpu_steps"] = steps[-16:]
    actions = re.findall(r" UI action (action\w+)\s*$", ui, re.MULTILINE)
    if actions:
        details["ui_actions"] = actions[-12:]
    # A stale marker also follows an OS logoff or a stalled exit. Tell those
    # apart from a session that ended while the user was still editing.
    if re.search(r" OS session ending\s*$", ui, re.MULTILINE):
        details["phase"] = "os-session-end"
    elif re.search(r"-{4,} Shutting down -{4,}\s*$", ui, re.MULTILINE):
        details["phase"] = "shutdown"
    stages = re.findall(r"GPU CPU preview widget=[a-f0-9]+ ([a-z ]+) count=", ui)
    if stages:
        details["preview_steps"] = stages[-12:]
    return details


def owns_session():
    return _marker is not None


def install_handlers(directory, native):
    """Install the native fallback first. CPython restores it on fatal signals."""
    global _fault_log
    install = getattr(native, "InstallCrashHandler", None)
    enabled = faulthandler.is_enabled()
    if enabled and not install:
        return
    try:
        output = (directory / "python-fault.log").open("w", encoding="utf-8")
    except OSError:
        output = None
    if enabled:
        # -X faulthandler may already have installed a handler before launch.
        faulthandler.disable()
    try:
        if install:
            install(str(directory / "native-fault.log"))
    except (OSError, RuntimeError):
        pass  # Keep the Python handler even if the native sink is unavailable.
    finally:
        # Keep the file descriptor alive through interpreter shutdown.
        _fault_log = output
        try:
            faulthandler.enable(file=output, all_threads=True)
        except (OSError, RuntimeError, ValueError):
            pass


def native_evidence(text):
    """Keep module-relative locations. Absolute addresses stay in local logs."""
    result = {}
    frames = []
    for line in text.splitlines():
        if re.fullmatch(r"Exception=0x[0-9a-fA-F]{8}", line):
            result["exception_code"] = line.partition("=")[2]
        elif re.fullmatch(r"Signal=\d{1,3}", line):
            result["signal"] = line.partition("=")[2]
        elif re.fullmatch(r"Thread=\d{1,20}", line):
            result["fault_thread"] = line.partition("=")[2]
        elif line in ("Access=0", "Access=1", "Access=8"):
            result["access"] = {"0": "read", "1": "write", "8": "execute"}[line[-1]]
        elif re.fullmatch(r"[\w .+-]+\+0x[\da-fA-F]+", line):
            frames.append(line)
        else:
            # Linux backtrace_symbols_fd: /path/module(symbol+offset) [PC].
            match = re.match(r"^([\w.+-]+)(?:\(([^()]*)\))?\s*\[0x[\da-fA-F]+\]$", os.path.basename(line))
            if match:
                module = match[1]
                symbol = match[2] or ""
                if "CrashHandler" in symbol and "abortHandler" in symbol:
                    continue
                if re.fullmatch(r"[\w.+@$-]*", symbol):
                    frames.append(module + ("!" if symbol and not symbol.startswith("+") else "") + symbol)
                continue
            # Darwin: index, image, PC, symbol, decimal offset.
            match = re.match(r"^\s*\d+\s+([\w .+-]+?)\s+0x[\da-fA-F]+\s+([\w.$]+) \+ (\d+)$", line)
            if match:
                # A stripped image may report its absolute base instead of a symbol.
                symbol = "" if match[2].startswith("0x") else "!" + match[2]
                frames.append(f"{match[1]}{symbol}+{match[3]}")
    if frames:
        result["stack"] = [frame[:240] for frame in frames[:48]]
    return result


def recovery_category(trace):
    """Low-cardinality analytics only. A stale marker alone is not proof of a fault."""
    if any(key in trace for key in ("stack", "exception_code", "signal")):
        return "native-crash"
    if trace.get("python_stack"):
        return "python-fault"
    return "unexpected-shutdown"


def _read_marker():
    try:
        with _marker.open(encoding="utf-8") as stream:
            data = json.loads(stream.read(32768))
        if isinstance(data, dict) and data.get("format") == 1:
            return data
    except (OSError, ValueError, RecursionError):
        pass  # Earlier releases only saved a UUID.
    return {}


def python_frames(text):
    """Select one traceback, most recent frame first, without local paths."""
    # faulthandler lists threads separately. Never mix their call stacks.
    current = re.search(r"^Current thread\b", text, re.MULTILINE)
    if current:
        text = text[current.start():]
    text = re.split(r"^Thread 0x", text, flags=re.MULTILINE, maxsplit=1)[0]
    # For chained exceptions, the last traceback describes the final error.
    _, traceback_header, text = text.rpartition("Traceback (most recent call last):")
    frames = []
    for line in text.splitlines():
        match = re.match(r'^\s*File "([^"]+)", line (\d{1,9}),? in ([\w.<>]+)', line)
        if match:
            name = re.split(r"[/\\]", match[1])[-1]
            if re.fullmatch(r"[\w .+-]+\.py", name):
                frames.append({"filename": name, "lineno": int(match[2]), "function": match[3]})
    if traceback_header:
        frames.reverse()
    return frames[:24]


def _preserve_fault(source, destination):
    """Append the entire original file locally, returning only a bounded sample."""
    sample = b""
    try:
        with source.open("rb") as fault:
            sample = fault.read(_LOG_BYTES)
            if sample:
                with destination.open("ab") as log:
                    if os.path.samestat(os.fstat(fault.fileno()), os.fstat(log.fileno())):
                        return sample.decode("utf-8", "replace")
                    log.write(b"\n")
                    log.write(sample)
                    shutil.copyfileobj(fault, log)
                    log.write(b"\n")
    except OSError:
        pass  # A failed append must not discard the diagnostic sample.
    return sample.decode("utf-8", "replace")


def _recover_session(root, native_log):
    """Collect the old session before any logs are reopened or overwritten."""
    data = _read_marker()
    native = session_tail(native_log, "libopenshot logging:")
    ui = session_tail(root / "openshot-qt.log", "Starting new session")
    trace = evidence(native, ui)
    if data.get("simulation") in ("cpp", "python", "abort"):
        trace["simulation"] = data["simulation"]
    native_fault = _preserve_fault(root / "native-fault.log", native_log)
    fault = _preserve_fault(root / "python-fault.log", root / "openshot-qt.log")
    trace.update(native_evidence(native_fault))
    frames = python_frames(fault)
    if frames:
        trace["python_stack"] = frames

    # A busy debug session can push adapter details out of the last 512 KiB.
    try:
        if native_log.stat().st_size > _LOG_BYTES:
            with native_log.open("rb") as stream:
                head = stream.read(_LOG_BYTES).decode("utf-8", "replace")
            for key, value in evidence(head, "").items():
                if key.startswith("gl_") or key in ("gpu_match", "vulkan_device"):
                    trace.setdefault(key, value)
    except OSError:
        pass

    return {"trace": trace, "system": data.get("system", {})}


def _rotate_logs(root):
    """Shift both histories together, even if one session is missing a log."""
    for name in ("openshot-qt.log", "libopenshot.log"):
        try:
            (root / f"{name}.9").unlink(missing_ok=True)
            for index in range(8, -1, -1):
                source = root / (f"{name}.{index}" if index else name)
                if source.exists():
                    source.replace(root / f"{name}.{index + 1}")
        except OSError:
            # A locked or read-only file must not prevent startup.
            continue


def begin_session(directory, qt, native_module=None):
    global _owner, _marker, previous_session
    root = Path(directory)
    guard = qt.QLockFile(str(root / ".session-owner"))
    guard.setStaleLockTime(0)
    if not guard.tryLock(0):
        return
    _owner = guard
    _marker = root / ".lock"
    native_log = root / "libopenshot.log"
    if _marker.exists():
        log_config.recovery = True
        # GpuDebug() accepts this alias without turning on Windows dump creation.
        os.environ.setdefault("OPENSHOT_TRACE_PRESENTATION", "1")
        os.environ.setdefault("OPENSHOT_GPU_TRACE_DECODE", "1")
        previous_session = _recover_session(root, native_log)
    _rotate_logs(root)
    save_session({})
    if native_module is not None:
        install_handlers(root, native_module)


def save_session(system, simulation=None):
    """Keep a small, atomic snapshot so recovery never needs to probe a failed GPU."""
    with _lock:
        if _marker is None:
            return False
        try:
            temp = _marker.with_suffix(".tmp")
            data = {"format": 1, "system": system}
            if simulation:
                data["simulation"] = simulation
            temp.write_text(json.dumps(data), encoding="utf-8")
            temp.replace(_marker)
            return True
        except OSError:
            return False


def simulate_crash(mode):
    """Exercise the installed handlers only after marking this session as a test."""
    import sys
    import traceback
    from classes.logger import log

    if not owns_session() or not save_session(_read_marker().get("system", {}), simulation=mode):
        log.warning("Skipping crash test because the session could not be marked")
        return
    log.warning("Simulating an OpenShot crash (%s)", mode)
    if mode == "abort":
        os.abort()
    elif mode == "cpp":
        # A direct native read avoids ctypes converting a Windows DLL fault to OSError.
        import ctypes
        return ctypes.c_ubyte.from_address(0).value
    elif mode == "python":
        # Qt bindings handle uncaught slot exceptions differently. Preserve the
        # traceback and let recovery submit one tagged event on the next launch.
        def record_exception(exc_type, value, tb):
            try:
                traceback.print_exception(exc_type, value, tb, file=_fault_log)
                if _fault_log:
                    _fault_log.flush()
            finally:
                os._exit(1)

        sys.excepthook = record_exception
        raise RuntimeError("Simulated OpenShot Python crash")


def finish_session():
    global _marker
    with _lock:
        if _marker is not None:
            try:
                _marker.unlink()
            except OSError:
                pass
            _marker = None
