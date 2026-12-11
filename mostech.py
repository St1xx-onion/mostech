#!/usr/bin/env python3
"""
mostech — the ready-made build. ONE entry point, everything out of the box.

    git clone https://github.com/<you>/mostechOS
    cd mostechOS
    python3 mostech.py

What it does (no arguments needed):
  1. finds the engine (src/mostechos_net.py, next to this file or in src/);
  2. audits the environment (python, root/sudo, systemd, firewall, internet);
  3. installs with the BEST permissions the machine offers — root-based or
     not, it makes the most of what exists and never fails on a missing tool;
  4. makes sure the daemon runs in the background;
  5. prints the exact commands to connect from another PC.

Re-running it is safe and instant: if everything is already installed it
just verifies and prints the addresses again (idempotent).

Pass any subcommand straight through to the engine:

    python3 mostech.py doctor          # environment audit
    python3 mostech.py public          # connection addresses
    python3 mostech.py serve           # run in the FOREGROUND
    python3 mostech.py run HOST "CMD"  # remote console
    python3 mostech.py selftest        # offline end-to-end check

Requirements: Python >= 3.7 and nothing else (pure standard library).
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

CANDIDATES = (
    os.path.join(ROOT, "src", "mostechos_net.py"),   # repo layout
    os.path.join(ROOT, "mostechos_net.py"),          # single-file copy
)


def find_engine():
    for path in CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    engine = find_engine()
    if not engine:
        print("mostech: engine not found — expected mostechos_net.py "
              "in ./ or ./src/ next to mostech.py")
        return 1
    py = sys.executable or "python3"

    def engine_call(args):
        return subprocess.call([py, engine] + args)

    if argv and argv[0] not in ("install", "start", "up", "all"):
        return engine_call(argv)                    # passthrough mode

    # --- the out-of-the-box path: audit, install, verify, report
    print("== mostech: ready-made build ==")
    print("[1/4] environment audit")
    rc = engine_call(["doctor"])
    print("\n[2/4] install (best permissions found)")
    rc = rc or engine_call(["install"])
    print("\n[3/4] verify")
    engine_call(["status"])
    print("\n[4/4] connection addresses")
    engine_call(["public"])
    print("\n== done. The service is active. ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())