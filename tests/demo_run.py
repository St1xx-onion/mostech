"""End-to-end demo: start the daemon in-process, then act as the
remote client (as if connecting from macOS) and run console commands."""
import argparse
import importlib.util
import os
import sys
import threading
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "mn", os.path.join(ROOT, "src", "mostechos_net.py"))
mn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mn)

PORT = 18599


def main():
    mn.register("demo")
    mn.master_key()          # make sure the key file exists for the client
    server = ThreadingHTTPServer(("127.0.0.1", PORT), mn.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    ns = argparse.Namespace(host="127.0.0.1", port=PORT, key=None,
                            cmd="echo 'hello from the remote console'; "
                                "uname -a",
                            timeout=5)
    rc = mn.cmd_run(ns)
    print("\n[demo] remote command exit code:", rc)
    server.shutdown()
    return rc


if __name__ == "__main__":
    sys.exit(main())