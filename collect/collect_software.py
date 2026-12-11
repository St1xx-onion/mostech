#!/usr/bin/env python3
"""MostechOS collector 3/3 - Software inventory.

Scans PATH for package managers, build tools and runtimes that MostechOS
can rely on. This decides what the distribution's 'basis' is (e.g. which
package manager the installer would use).
Writes result to data/software.json
"""
import json
import os
import shutil
import subprocess
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

PACKAGE_MANAGERS = ["apt", "apt-get", "dnf", "yum", "pacman", "zypper", "apk", "snap", "flatpak"]
BUILD_TOOLS = ["gcc", "cc", "make", "cmake", "ld"]
RUNTIMES = ["python3", "python", "node", "bash", "sh"]
ESSENTIALS = ["git", "curl", "wget", "vim", "nano", "tar", "gzip"]


def version_of(name):
    """Best-effort first-line version string for a tool."""
    exe = shutil.which(name)
    if not exe:
        return None
    for flag in ("--version", "-V"):
        try:
            proc = subprocess.run(
                [exe, flag], capture_output=True, text=True, timeout=5
            )
            first = (proc.stdout or proc.stderr or "").strip().splitlines()
            if first:
                return first[0][:80]
        except Exception:
            continue
    return "present"


def scan():
    inventory = {}
    for group, tools in (
        ("package_managers", PACKAGE_MANAGERS),
        ("build_tools", BUILD_TOOLS),
        ("runtimes", RUNTIMES),
        ("essentials", ESSENTIALS),
    ):
        found = {}
        for name in tools:
            exe = shutil.which(name)
            if exe:
                found[name] = {"path": exe, "version": version_of(name)}
        inventory[group] = found
    return inventory


def collect():
    inv = scan()
    pms = list(inv["package_managers"].keys())
    return {
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "inventory": inv,
        "package_managers_found": pms,
        "preferred_package_manager": pms[0] if pms else "none (source builds only)",
        "has_build_toolchain": bool(inv["build_tools"]),
        "has_python": "python3" in inv["runtimes"] or "python" in inv["runtimes"],
    }


def main():
    os.makedirs(DATA, exist_ok=True)
    result = collect()
    out = os.path.join(DATA, "software.json")
    with open(out, "w") as fh:
        json.dump(result, fh, indent=2)
    print(f"[OK] software written to {out}")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()