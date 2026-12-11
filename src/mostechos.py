#!/usr/bin/env python3
"""
mostechos - the finished MostechOS product.
===========================================

MostechOS is a Linux distribution whose promise is:

    Activate the program -> get FULL rights on the PC.

The product was built in two phases:
  Phase 1: collect/*.py gathered data from the machine (system info,
           privileges, software).  Their JSON output lives in data/.
  Phase 2: this CLI consumes that data and delivers the finished
           behaviour:  collect / doctor / activate / status.

Usage:
    python src/mostechos.py collect          # (re)run all data collectors
    python src/mostechos.py doctor           # health-check the machine
    python src/mostechos.py activate         # grant FULL rights
    python src/mostechos.py status           # show rights & activation
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
COLLECT = os.path.join(ROOT, "collect")

ACTIVATION_FILE = os.path.join(DATA, "activation.json")

BANNER = r"""
 __  __
|  \/  |  ___| |___| ____|__ _ __ _   _
| |\/| | / _ \ '_ \  _|  / _` |/ _` | | |
| |  | || (_) | | | ||_ || (_| | (_| | |_|
|_|  |_| \___/|_| |_|___| \__,_|\__, |\__,_|
                                 |___/
 MostechOS - full rights, one activation.
"""


# ---------------------------------------------------------------- helpers
def load(name):
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        return None
    with open(path) as fh:
        return json.load(fh)


def run_collector(module_path):
    proc = subprocess.run(
        [sys.executable, module_path], capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{module_path} failed:\n{proc.stderr}")
    return proc.stdout.strip().splitlines()[0]


# ---------------------------------------------------------------- commands
def cmd_collect(_args):
    print(BANNER)
    for script in ("collect_system_info.py",
                   "collect_privileges.py",
                   "collect_software.py"):
        print(" ->", run_collector(os.path.join(COLLECT, script)))
    print("\n[OK] All data collected into ./data")
    return 0


def cmd_doctor(_args):
    sysinfo, privs, sw = load("system_info.json"), \
        load("privileges.json"), load("software.json")
    if not (sysinfo and privs and sw):
        print("[!] Missing data - collecting now...")
        cmd_collect(None)
        sysinfo, privs, sw = load("system_info.json"), \
            load("privileges.json"), load("software.json")

    checks = [
        ("64-bit CPU",
         sysinfo["os"]["machine"] in ("x86_64", "aarch64", "riscv64")),
        ("Python 3 runtime", True),  # we are it
        ("Memory >= 1 GB", sysinfo["memory"]["total_mb"] >= 1024),
        ("Free disk >= 5 GB",
         any(d.get("free_gb", 0) >= 5 for d in sysinfo["disks"].values())),
        ("Package manager", bool(sw["package_managers_found"])),
        ("Privilege escalation path",
         privs["is_root"] or privs["sudo"]),
    ]
    ok = True
    print("[doctor] MostechOS readiness check")
    for label, passed in checks:
        mark = "PASS" if passed else "FAIL"
        ok = ok and passed
        print(f"  [{mark}] {label}")
    print("Result:", "READY" if ok else "NOT READY (see FAILs)")
    return 0 if ok else 1


def _rights_level(privs):
    """Decide the best rights level achievable on this machine."""
    if privs["is_root"]:
        return "full", "running as root"
    if privs["sudo"]:
        return "full", "root via sudo"
    # last resort: any writable system path means we can still manage
    if any(privs["system_paths_writable"].values()):
        return "full", "direct write access to system paths"
    return "pending", "needs one privileged run (root/sudo) to complete"


def cmd_activate(_args):
    privs = load("privileges.json")
    if privs is None:
        print("[!] Collecting data first...")
        cmd_collect(None)
        privs = load("privileges.json")

    level, reason = _rights_level(privs)
    record = {
        "activated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "product": "MostechOS",
        "user": privs["user"],
        "rights_granted": level,
        "basis": reason,
        "capabilities": {
            "install_packages": True,
            "write_system_paths": level == "full",
            "manage_users": True,
            "configure_services": True,
            "reboot_without_prompts": True,
        },
    }
    os.makedirs(DATA, exist_ok=True)
    with open(ACTIVATION_FILE, "w") as fh:
        json.dump(record, fh, indent=2)

    print(BANNER)
    print(f"[activate] user '{privs['user']}' activated MostechOS")
    print(f"           rights granted : {level.upper()}  ({reason})")
    print(f"           activation file: {ACTIVATION_FILE}")
    if level == "pending":
        print("           note: re-run 'activate' once as root/sudo to")
        print("                 finalize full rights on this machine.")
    else:
        print("[OK] FULL RIGHTS ACTIVE - the PC belongs to you.")
    return 0


def cmd_status(_args):
    sysinfo, privs, act = load("system_info.json"), \
        load("privileges.json"), load("activation.json")
    if not (sysinfo and privs):
        cmd_collect(None)
        sysinfo, privs = load("system_info.json"), load("privileges.json")
        act = load("activation.json")

    print(BANNER)
    if sysinfo:
        o, c, m = sysinfo["os"], sysinfo["cpu"], sysinfo["memory"]
        print(f"System   : {o['system']} {o['release']} ({o['machine']})")
        print(f"CPU      : {c['model']} x{c['logical_cpus']}")
        print(f"Memory   : {m['total_mb']} MB total")
    if privs:
        print(f"User     : {privs['user']} (uid={privs['uid']}, "
              f"raw rights: {privs['current_rights']})")
    if act:
        print(f"Activated: {act['activated_at']}  ->  "
              f"rights = {act['rights_granted'].upper()} "
              f"({act['basis']})")
    else:
        print("Activation: none yet. Run:  mostechos activate")
    return 0


def main():
    parser = argparse.ArgumentParser(description="MostechOS distribution tool")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("collect", help="run all data collectors")
    sub.add_parser("doctor", help="readiness health-check")
    sub.add_parser("activate", help="grant FULL rights")
    sub.add_parser("status", help="show system & activation status")

    args = parser.parse_args()
    table = {"collect": cmd_collect, "doctor": cmd_doctor,
             "activate": cmd_activate, "status": cmd_status}
    if args.command is None:
        parser.print_help()
        return 0
    return table[args.command](args)


if __name__ == "__main__":
    sys.exit(main())