#!/usr/bin/env python3
"""MostechOS collector 2/3 - Privileges and rights.

The core promise of MostechOS: after activation the user has FULL rights
on the PC. This collector records what rights exist right now, so the
activation step can tell the difference between 'restricted' and 'full'.
Writes result to data/privileges.json
"""
import grp
import json
import os
import pwd
import shutil
import subprocess
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

SYSTEM_PATHS = ["/etc", "/usr", "/var", "/opt", "/root"]


def can_write(path):
    """Can we create+delete a probe file inside path?"""
    if not os.path.isdir(path) or not os.access(path, os.W_OK | os.X_OK):
        return False
    probe = os.path.join(path, ".mostechos_probe")
    try:
        with open(probe, "w") as fh:
            fh.write("probe")
        os.remove(probe)
        return True
    except OSError:
        return False


def sudo_available():
    if shutil.which("sudo") is None:
        return False, "sudo binary not found"
    try:
        proc = subprocess.run(
            ["sudo", "-n", "true"], capture_output=True, timeout=5
        )
        if proc.returncode == 0:
            return True, "passwordless sudo OK"
        return True, "sudo present (password may be required)"
    except Exception as exc:  # timeout / exec error
        return True, f"sudo present (check failed: {exc})"


def collect():
    uid = os.getuid() if hasattr(os, "getuid") else -1
    gid = os.getgid() if hasattr(os, "getgid") else -1
    try:
        user = pwd.getpwuid(uid).pw_name
        groups = [grp.getgrgid(g).gr_name for g in os.getgroups()]
    except (KeyError, OSError):
        user, groups = "unknown", []

    writable = {p: can_write(p) for p in SYSTEM_PATHS}
    is_root = uid == 0
    sudo, sudo_msg = sudo_available()

    rights = "full" if is_root else ("elevatable" if sudo else "restricted")
    return {
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "user": user,
        "uid": uid,
        "gid": gid,
        "groups": groups,
        "is_root": is_root,
        "sudo": sudo,
        "sudo_note": sudo_msg,
        "system_paths_writable": writable,
        "current_rights": rights,
    }


def main():
    os.makedirs(DATA, exist_ok=True)
    result = collect()
    out = os.path.join(DATA, "privileges.json")
    with open(out, "w") as fh:
        json.dump(result, fh, indent=2)
    print(f"[OK] privileges written to {out}")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()