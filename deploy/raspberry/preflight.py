#!/usr/bin/env python3
"""Read-only deployment inventory. Never opens serial ports or starts control."""

import importlib.metadata
import json
import platform
import shutil
import sys
from pathlib import Path


def read_text(path):
    try:
        return Path(path).read_text().strip().strip("\x00")
    except (OSError, UnicodeError):
        return None


def memory_kib(text):
    result = {}
    for line in (text or "").splitlines():
        key, _, value = line.partition(":")
        if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            result[key] = int(value.split()[0])
    return result


def compatibility(system, machine, python_version):
    issues = []
    if system != "Linux":
        issues.append("Deployment target must run Linux.")
    if machine not in ("aarch64", "arm64"):
        issues.append("Use a 64-bit ARM operating system for the Raspberry Pi deployment.")
    if python_version < (3, 11):
        issues.append(
            "Python 3.11 or newer is recommended; verify dependency compatibility before installing."
        )
    return issues


def report():
    root = Path(__file__).resolve().parents[2]
    packages = {}
    for name in ("fastapi", "uvicorn", "pyserial", "numpy", "mujoco", "xacro", "PyYAML"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    disk = shutil.disk_usage(root)
    return {
        "read_only": True,
        "model": read_text("/proc/device-tree/model"),
        "os_release": read_text("/etc/os-release"),
        "system": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "memory_kib": memory_kib(read_text("/proc/meminfo")),
        "disk_free_bytes": disk.free,
        "cpu_temperature_millidegrees": read_text("/sys/class/thermal/thermal_zone0/temp"),
        "serial_by_id": sorted(str(path) for path in Path("/dev/serial/by-id").glob("*")),
        "installed_packages": packages,
        "compatibility_notes": compatibility(
            platform.system(), platform.machine(), sys.version_info[:2]
        ),
        "limitations": "Inventory only; no motor, serial, network, MuJoCo or MoveIt runtime test performed.",
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, ensure_ascii=True))
