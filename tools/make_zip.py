#!/usr/bin/env python3
"""Build dist/mostechOS.zip — the distributable archive of the project.

    python3 tools/make_zip.py

Folders are kept in sorted order inside the archive (paths mirror the
project tree), and the zip never contains itself, __pycache__ or *.pyc.
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
ZIP_PATH = os.path.join(DIST, "mostechOS.zip")

SKIP_DIRS = {"dist", "__pycache__", ".git"}
SKIP_FILES = {"mostechOS.zip"}


def collect():
    """All project files, sorted by folder then name."""
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name in SKIP_FILES or name.endswith(".pyc"):
                continue
            full = os.path.join(dirpath, name)
            out.append((full, os.path.relpath(full, ROOT)))
    return sorted(out, key=lambda item: item[1])


def main():
    os.makedirs(DIST, exist_ok=True)
    files = collect()
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for full, rel in files:
            info = zipfile.ZipInfo(os.path.join("mostechOS", rel))
            # default date_time of a fresh ZipInfo is 1980-01-01 — safe
            with open(full, "rb") as fh:
                zf.writestr(info, fh.read(), zipfile.ZIP_DEFLATED)
    print("wrote {0} ({1} files, {2} bytes)".format(
        ZIP_PATH, len(files), os.path.getsize(ZIP_PATH)))
    for _full, rel in files:
        print("   ", rel)
    return 0


if __name__ == "__main__":
    sys.exit(main())