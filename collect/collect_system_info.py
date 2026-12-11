#!/usr/bin/env python3
"""MostechOS collector 1/3 - System information.

Gathers hardware/OS facts of the machine where MostechOS will run:
kernel, CPU, memory, filesystems and Python runtime.
Writes result to data/system_info.json
"""
import json
import os
import platform
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")


def proc_meminfo():
    """Parse /proc/meminfo (Linux) -> dict of kB values."""
    info = {}
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    try:
                        info[parts[0].strip()] = int(parts[1].split()[0])
                    except ValueError:
                        pass
    except OSError:
        pass
    return info


def cpu_summary():
    """Read /proc/cpuinfo summary."""
    model = "unknown"
    logical = os.cpu_count() or 0
    try:
        with open("/proc/cpuinfo") as fh:
            for line in fh:
                if line.lower().startswith("model name"):
                    model = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    return {"model": model, "logical_cpus": logical}


def collect():
    mem = proc_meminfo()
    total_mb = mem.get("MemTotal", 0) // 1024
    avail_mb = mem.get("MemAvailable", mem.get("MemFree", 0)) // 1024

    disks = {}
    for mount in ("/", "/home", "/tmp"):
        try:
            usage = shutil.disk_usage(mount)
            disks[mount] = {
                "total_gb": round(usage.total / 1e9, 1),
                "free_gb": round(usage.free / 1e9, 1),
            }
        except OSError:
            pass

    return {
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "distro_like": os.uname().sysname if hasattr(os, "uname") else "unknown",
        },
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
        },
        "hostname": platform.node(),
        "cpu": cpu_summary(),
        "memory": {"total_mb": total_mb, "available_mb": avail_mb},
        "disks": disks,
    }


def main():
    os.makedirs(DATA, exist_ok=True)
    result = collect()
    out = os.path.join(DATA, "system_info.json")
    with open(out, "w") as fh:
        json.dump(result, fh, indent=2)
    print(f"[OK] system info written to {out}")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()