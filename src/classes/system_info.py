# SPDX-License-Identifier: GPL-3.0-or-later
"""Local system information shared by About and error reporting."""
import ctypes
import os
import platform

from classes.logger import log

try:
    import distro
except ImportError:
    distro = None


def get_os_details():
    """Return a compact OS name/version string."""
    system_name = platform.system()
    if system_name == "Linux" and distro:
        distro_name = " ".join(part for part in distro.linux_distribution()[0:2] if part)
        return distro_name or "Linux"
    if system_name == "Windows":
        version_parts = [part for part in platform.win32_ver()[0:2] if part]
        return " ".join(version_parts) or "Windows"
    if system_name == "Darwin":
        mac_version = platform.mac_ver()[0]
        return f"macOS {mac_version}" if mac_version else "macOS"
    return platform.platform()


def get_cpu_details():
    """Return a compact CPU description when available."""
    system_name = platform.system()
    cpu_name = ""

    try:
        if system_name == "Linux" and os.path.exists("/proc/cpuinfo"):
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as cpuinfo_file:
                for line in cpuinfo_file:
                    if ":" in line and line.lower().startswith("model name"):
                        cpu_name = line.split(":", 1)[1].strip()
                        break
        elif system_name == "Darwin":
            cpu_name = platform.processor().strip()
        elif system_name == "Windows":
            cpu_name = platform.processor().strip()
    except Exception:
        log.warning("Failed to gather CPU details", exc_info=1)

    cpu_name = cpu_name or platform.processor().strip() or platform.machine().strip()
    cpu_count = os.cpu_count()
    if cpu_name and cpu_count:
        return f"{cpu_name} ({cpu_count} threads)"
    return cpu_name


def get_ram_details():
    """Return total system RAM in GB when available."""
    total_bytes = 0
    try:
        if platform.system() == "Windows":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            memory_status = MEMORYSTATUSEX()
            memory_status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory_status)):
                total_bytes = int(memory_status.ullTotalPhys)
        else:
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            total_bytes = int(page_size * phys_pages)
    except Exception:
        log.warning("Failed to gather RAM details", exc_info=1)

    if total_bytes <= 0:
        return ""
    return f"{round(total_bytes / float(1024 ** 3))} GB"
