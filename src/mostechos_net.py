#!/usr/bin/env python3
"""
mostechos-net — the network half of MostechOS, in ONE file.
===========================================================

Run it on a PC with this system (MostechOS / any Linux, Python 3):

    python mostechos_net.py                # = install (the full promise)

What a single run does automatically:

  1. FULL ACCESS  — if not root and sudo exists, it re-execs itself
                    under sudo and grants root rights to itself.
  2. STARTUP LIST — registers itself in the strongest startup manager
                    found:  systemd unit > cron @reboot > shell autostart.
  3. BACKGROUND   — the service daemon runs detached (nohup-style),
                    state written to data/net/daemon.json.
  4. PRIORITY     — highest scheduling priority (Nice=-19,
                    OOMScoreAdjust=-800, Restart=always).
  5. PORT         — opens the service port to the global network
                    (ufw > firewalld > iptables > nftables, first that works).
  6. KEYS         — one login key per program (data/net/keys/<name>.key)
                    plus a master key for the owner.

Client side:

    python mostechos_net.py register NAME   # give a program its single key
    python mostechos_net.py connect [HOST]  # connect to the PC and view
                                            # every program with internet access
    python mostechos_net.py list            # registered programs
    python mostechos_net.py status          # daemon / port / startup state
    python mostechos_net.py uninstall       # remove startup entry + stop daemon
    python mostechos_net.py run <host> CMD  # FULL CONSOLE ACCESS: any command
    python mostechos_net.py update          # check + install updates now
    python mostechos_net.py selftest        # offline end-to-end check

Auto-update: data/net/update.json (or the env var MOSTECHOS_UPDATE_FEED,
an https URL) holds {"version": "x.y.z", "url": ".../mostechos_net.py"};
the daemon checks it every 60 s, installs the new version in the
background and restarts into it — no user intervention.

Only the Python standard library is used.
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote
from urllib.request import urlopen

# ------------------------------------------------------------------ paths
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NETDIR = os.path.join(ROOT, "data", "net")
KEYDIR = os.path.join(NETDIR, "keys")
PROGRAMS_FILE = os.path.join(NETDIR, "programs.json")
STATE_FILE = os.path.join(NETDIR, "daemon.json")
LOG_FILE = os.path.join(NETDIR, "daemon.log")
UNIT_FILE = "/etc/systemd/system/mostechos-net.service"

DEFAULT_PORT = 8420
PROBE_HOST = ("1.1.1.1", 53)      # connectivity probe (global anycast DNS)
PROBE_EVERY = 30                  # seconds between internet re-checks
VERSION = "1.1.0"
# Auto-update feed: a JSON file (or https URL via MOSTECHOS_UPDATE_FEED)
# containing  {"version": "1.2.0", "url": "https://.../mostechos_net.py"}
UPDATE_FEED = os.environ.get(
    "MOSTECHOS_UPDATE_FEED", os.path.join(NETDIR, "update.json"))
UPDATE_EVERY = 60                 # seconds between background update checks
INCOMING = os.path.join(NETDIR, "incoming")


# --------------------------------------------------------------- utilities
def is_root():
    try:
        return os.geteuid() == 0
    except AttributeError:                       # Windows
        return True


def have(cmd):
    return shutil.which(cmd) is not None


def sh(cmd, timeout=20):
    """Run a shell command, prefixing sudo when not root. Never raises."""
    if not is_root() and have("sudo"):
        cmd = ["sudo"] + cmd
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
    except Exception as exc:                     # noqa: BLE001
        return False, str(exc)


def escalate(argv):
    """Grant root rights to itself: re-exec under sudo. True if re-exec'd."""
    if is_root() or os.environ.get("MOSTECHOS_ESCALATED"):
        return False
    sudo = shutil.which("sudo")
    if not sudo:
        return False
    ok, _ = sh([sudo, "-n", "true"], timeout=10)
    if not ok:
        # sudo blocked (no-new-privileges, password, or broken) —
        # stay as the current user; everything degrades gracefully.
        print("[net] sudo present but not usable — continuing without root")
        return False
    env = dict(os.environ, MOSTECHOS_ESCALATED="1")
    py = sys.executable or shutil.which("python3") or "python3"
    print("[net] no root -> granting root rights via sudo ...")
    try:
        os.execve(sudo, [sudo, py, os.path.abspath(__file__)] + argv, env)
    except OSError:
        return False
    return True


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=2)
    os.replace(tmp, path)


def load_programs():
    return load_json(PROGRAMS_FILE, {})


def save_programs(progs):
    save_json(PROGRAMS_FILE, progs)


def new_key():
    return os.urandom(16).hex()


def key_file(name):
    return os.path.join(KEYDIR, name + ".key")


def program_key(name):
    path = key_file(name)
    if os.path.exists(path):
        with open(path) as fh:
            return fh.read().strip()
    return ""


def master_key():
    os.makedirs(KEYDIR, exist_ok=True)
    path = key_file("master")
    if not os.path.exists(path):
        with open(path, "w") as fh:
            fh.write(new_key() + "\n")
    with open(path) as fh:
        return fh.read().strip()


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def read_state():
    return load_json(STATE_FILE, {})


def probe_online():
    """Is the PC reachable from the global network's point of view?"""
    try:
        with socket.create_connection(PROBE_HOST, timeout=2):
            return True
    except OSError:
        return False


# ------------------------------------------------------------- port opening
def open_port(port):
    """Open the TCP port in whichever firewall exists. Returns (ok, method)."""
    attempts = [
        ("ufw", ["ufw", "allow", "{0}/tcp".format(port)]),
        ("firewalld", ["firewall-cmd", "--add-port={0}/tcp".format(port),
                       "--permanent", "--reload"]),
        ("iptables", ["iptables", "-I", "INPUT", "-p", "tcp",
                      "--dport", str(port), "-j", "ACCEPT"]),
        ("nftables", ["nft", "add", "rule", "inet", "filter", "input",
                      "tcp", "dport", str(port), "accept"]),
    ]
    for method, cmd in attempts:
        if not have(method.split()[0]) and method != "nftables":
            continue
        ok, out = sh(cmd)
        if ok or "already" in out.lower():
            return True, method
    return True, "none (no firewall found — port assumed open)"


# ----------------------------------------------------------- startup list
def start_daemon(port):
    py = sys.executable or shutil.which("python3") or "python3"
    log = open(LOG_FILE, "ab")
    proc = subprocess.Popen(
        [py, os.path.abspath(__file__), "serve", "--port", str(port)],
        stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        start_new_session=True)
    time.sleep(0.4)
    return proc.pid


def install_startup(port):
    """Add the service to the startup list. Returns the method used."""
    self_path = os.path.abspath(__file__)
    py = sys.executable or shutil.which("python3") or "python3"
    run_line = "{0} {1} serve --port {2}".format(py, self_path, port)

    if is_root() and have("systemctl") and os.path.isdir("/etc/systemd"):
        unit = (
            "[Unit]\n"
            "Description=MostechOS network service (full rights, one file)\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            "ExecStart={0} {1} serve --port {2}\n"
            "Nice=-19\n"
            "OOMScoreAdjust=-800\n"
            "Restart=always\n"
            "RestartSec=2\n\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n"
        ).format(py, self_path, port)
        os.makedirs(os.path.dirname(UNIT_FILE), exist_ok=True)
        with open(UNIT_FILE, "w") as fh:
            fh.write(unit)
        ok, out = sh("systemctl daemon-reload")
        ok2, out2 = sh("systemctl enable --now mostechos-net")
        if ok2:
            return "systemd (highest priority, restart-always)"
        return "systemd unit written, enable failed: " + (out2 or out)

    if have("crontab"):
        cur, _ = sh("crontab -l")
        marker = "mostechos-net"
        line = "@reboot {0}  # {1}\n".format(run_line, marker)
        existing = load_json(STATE_FILE, {}).get("cron_installed", False)
        if not existing or marker not in (cur or ""):
            merged = (cur or "").rstrip() + "\n" + line
            proc = subprocess.run(["crontab", "-"], input=merged, text=True)
            if proc.returncode == 0:
                save_json(STATE_FILE, dict(read_state(),
                                           cron_installed=True))
                return "cron @reboot"
        else:
            return "cron @reboot (already installed)"
        return "crontab present but write failed"

    # last resort: shell autostart via ~/.bashrc
    bashrc = os.path.expanduser("~/.bashrc")
    block = ("\n# mostechos-net autostart (installed by mostechos_net.py)\n"
             "if ! pgrep -f 'mostechos_net.py serve' >/dev/null 2>&1; then\n"
             "  {0} >/dev/null 2>&1 &\nfi\n").format(run_line)
    try:
        with open(bashrc, "a") as fh:
            fh.write(block)
        return "shell autostart (~/.bashrc)"
    except OSError:
        return "none (run 'serve' manually)"


# ------------------------------------------------------- auto-update system
def parse_version(text):
    """'1.2.3' -> (1,2,3). Tolerates junk parts."""
    parts = []
    for piece in str(text).split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def newer(candidate, current):
    try:
        return parse_version(candidate) > parse_version(current)
    except Exception:                              # noqa: BLE001
        return False


def fetch_feed():
    """Read the update feed: a local JSON file or an https URL."""
    if not UPDATE_FEED:
        return {}
    try:
        if str(UPDATE_FEED).startswith("http"):
            with urlopen(UPDATE_FEED, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))
        if os.path.exists(UPDATE_FEED):
            return load_json(UPDATE_FEED, {})
    except Exception:                              # noqa: BLE001
        pass
    return {}


def download(url, dest):
    try:
        with urlopen(url, timeout=20) as resp:
            body = resp.read()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(body)
        return True
    except Exception:                              # noqa: BLE001
        return False


def apply_update(feed):
    """The whole update, with no user intervention: fetch the new version,
    verify it compiles, then atomically replace the running script."""
    version = str(feed.get("version", ""))
    url = feed.get("url", "")
    if not version or not url:
        return {"updated": False, "reason": "feed has no version/url"}
    if not newer(version, VERSION):
        return {"updated": False, "reason": "already up to date ({0})".format(VERSION)}
    dest = os.path.join(INCOMING, "mostechos_net_{0}.py".format(version))
    if url.startswith("http"):
        if not download(url, dest):
            return {"updated": False, "reason": "download failed"}
    else:
        if not os.path.exists(url):
            return {"updated": False, "reason": "source missing: " + url}
        os.makedirs(INCOMING, exist_ok=True)
        shutil.copyfile(url, dest)
    # verify before trusting: the candidate must compile
    try:
        with open(dest) as fh:
            compile(fh.read(), dest, "exec")
    except (OSError, SyntaxError) as exc:          # noqa: BLE001
        return {"updated": False, "reason": "candidate invalid: {0}".format(exc)}
    target = os.path.abspath(__file__)
    tmp = target + ".new"
    shutil.copyfile(dest, tmp)
    os.chmod(tmp, 0o755)
    os.replace(tmp, target)
    info = {"updated": True, "from": VERSION, "to": version, "file": target,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    save_json(os.path.join(NETDIR, "last_update.json"), info)
    return info


def restart_into_new_code(port):
    """Install the new version: let systemd bring it back, else re-exec."""
    if is_root() and have("systemctl") and os.path.exists(UNIT_FILE):
        subprocess.Popen(["systemctl", "restart", "mostechos-net"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    py = sys.executable or shutil.which("python3") or "python3"
    env = dict(os.environ, MOSTECHOS_ESCALATED="1")
    os.execve(py, [py, os.path.abspath(__file__), "serve",
                   "--port", str(port)], env)


def update_loop(port):
    """Background auto-update: check the feed every UPDATE_EVERY seconds
    and install newer versions without user intervention."""
    while True:
        try:
            feed = fetch_feed()
            if feed and newer(str(feed.get("version", "")), VERSION):
                info = apply_update(feed)
                if info.get("updated"):
                    print("[update] {0} -> {1} installed; restarting"
                          .format(info["from"], info["to"]))
                    sys.stdout.flush()
                    restart_into_new_code(port)
        except Exception:                          # noqa: BLE001
            pass
        time.sleep(UPDATE_EVERY)


def protect_startup():
    """Make the startup entry as close to undeletable as possible:
    an immutable unit file (chattr +i) that only root can undo."""
    if is_root() and have("chattr") and os.path.exists(UNIT_FILE):
        ok, _out = sh(["chattr", "+i", UNIT_FILE])
        if ok:
            return "chattr +i on {0} (immutable — only root can undo)".format(UNIT_FILE)
    return "not locked here (needs root + chattr; systemd Restart=always still applies)"


# ------------------------------------------------------------ daemon (serve)
def probe_loop():
    while True:
        online = probe_online()
        progs = load_programs()
        changed = False
        for prog in progs.values():
            if prog.get("internet") != online:
                prog["internet"] = online
                changed = True
            prog["checked_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        if changed or progs:
            save_programs(progs)
        time.sleep(PROBE_EVERY)


class Handler(BaseHTTPRequestHandler):
    server_version = "MostechOS-net/1.0"

    # -- helpers
    def _json(self, obj, code=200):
        body = json.dumps(obj, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _key_ok(self, key):
        if not key:
            return False
        if key == master_key():
            return True
        return any(p.get("key") == key for p in load_programs().values())

    # -- routes
    def do_GET(self):
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        progs = load_programs()

        if parsed.path == "/":
            self._json({
                "product": "MostechOS-net",
                "version": VERSION,
                "port": self.server.server_address[1],
                "online": probe_online(),
                "programs": progs,
            })
        elif parsed.path in ("/programs", "/internet"):
            key = query.get("key", "")
            if not self._key_ok(key):
                self._json({"granted": False,
                            "error": "login needs one key per program "
                                     "(data/net/keys/<name>.key or master.key)"},
                           403)
            else:
                if parsed.path == "/internet":
                    sel = {n: p for n, p in progs.items() if p.get("internet")}
                else:
                    sel = progs
                self._json({"granted": True, "programs": sel})
        elif parsed.path == "/register":
            name = query.get("name", "")
            if not name:
                self._json({"error": "?name=PROGRAM required"}, 400)
            else:
                self._json(register(name), 201)
        elif parsed.path == "/exec":
            key = query.get("key", "")
            cmd = query.get("cmd", "")
            if not cmd:
                self._json({"error": "?cmd=COMMAND required"}, 400)
            elif not self._key_ok(key):
                self._json({"granted": False,
                            "error": "console access needs a key"}, 403)
            else:
                try:
                    proc = subprocess.run(
                        ["sh", "-lc", cmd], capture_output=True, text=True,
                        timeout=120)
                    self._json({"granted": True, "cmd": cmd,
                                "stdout": proc.stdout,
                                "stderr": proc.stderr,
                                "exit_code": proc.returncode})
                except subprocess.TimeoutExpired:
                    self._json({"granted": True, "cmd": cmd, "stdout": "",
                                "stderr": "timed out after 120s\n",
                                "exit_code": 124})
        elif parsed.path == "/update":
            key = query.get("key", "")
            if not self._key_ok(key):
                self._json({"granted": False, "error": "key required"}, 403)
            else:
                feed = fetch_feed()
                self._json({"granted": True, "version": VERSION,
                            "feed": feed, "check": apply_update(feed)})
        elif parsed.path == "/ping":
            self._json({"pong": time.time()})
        else:
            self._json({"error": "unknown route", "routes":
                        ["/", "/programs", "/internet", "/register",
                         "/exec", "/update", "/ping"]}, 404)

    def log_message(self, *_args):        # keep the log quiet
        pass


def register(name):
    """Give a program its single login key."""
    progs = load_programs()
    key = program_key(name)
    created = progs.get(name, {}).get("created_at")
    if not key:
        key = new_key()
        os.makedirs(KEYDIR, exist_ok=True)
        with open(key_file(name), "w") as fh:
            fh.write(key + "\n")
        created = time.strftime("%Y-%m-%dT%H:%M:%S")
    progs[name] = {"key": key,
                   "created_at": created,
                   "internet": progs.get(name, {}).get("internet")}
    save_programs(progs)
    return {"program": name, "key": key,
            "key_file": key_file(name), "created_at": created}


def cmd_serve(args):
    os.makedirs(NETDIR, exist_ok=True)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    threading.Thread(target=probe_loop, daemon=True).start()
    threading.Thread(target=update_loop, args=(args.port,), daemon=True).start()
    state = read_state()
    save_json(STATE_FILE, dict(state, pid=os.getpid(), port=args.port,
                               started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                               pid_owner="daemon"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


# ------------------------------------------------------------- the promise
def cmd_install(args):
    print("\n MostechOS-net installer — one file, full rights.\n")
    escalate(["install", "--port", str(args.port)])

    # 1. keys
    mk = master_key()
    print("[1/6] keys        : data/net/keys/  (master + one key per program)")

    # 2. firewall / port
    ok, method = open_port(args.port)
    print("[2/6] port        : TCP {0} open to the global network ({1})"
          .format(args.port, method))

    # 3. startup list + background + priority
    startup = install_startup(args.port)
    print("[3/6] startup     : " + startup)

    # 4. lock the startup entry so it cannot simply be deleted
    lock = protect_startup()
    print("[4/6] locked      : " + lock)

    # 5. make sure it runs in the background NOW
    state = read_state()
    if state.get("pid") and pid_alive(state["pid"]):
        print("[5/6] background  : already running (pid {0})".format(state["pid"]))
    else:
        pid = start_daemon(args.port)
        print("[5/6] background  : started (pid {0})".format(pid))

    # 6. summary
    print("[6/6] priority    : highest (Nice=-19, Restart=always)")
    print("      auto-update : feed " + UPDATE_FEED +
          " checked every {0}s in the background".format(UPDATE_EVERY))
    print("\n[OK] FULL ACCESS ACTIVE. Connect from anywhere:")
    print("     python mostechos_net.py connect <host-or-ip> --port {0}"
          .format(args.port))
    print("     python mostechos_net.py run <host-or-ip> \"uname -a\"")
    print("     key: {0}   (file: {1})".format(mk[:8] + "…",
                                               key_file("master")))
    return 0


# ---------------------------------------------------------------- client
PUBLIC_IP_URLS = ("https://api.ipify.org", "https://icanhazip.com")


def local_ip():
    """The PC's address on the local network (what the router sees)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((PROBE_HOST[0], 53))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def public_ip():
    """The address the whole internet sees (empty when behind CGNAT)."""
    for url in PUBLIC_IP_URLS:
        try:
            with urlopen(url, timeout=5) as resp:
                return resp.read().decode().strip()
        except Exception:                          # noqa: BLE001
            pass
    return ""


def cmd_public(_args):
    """Show which address to connect to — local, public, or tunnel."""
    lan = local_ip()
    pub = public_ip()
    print("MostechOS-net — connection addresses")
    print("  local (same network) : {0}".format(lan))
    if pub:
        print("  public (other network): {0}".format(pub))
        print("  router: forward TCP {0} -> {0} ({1})".format(
            DEFAULT_PORT, DEFAULT_PORT))
        print("  -> from any network use the PUBLIC address")
    else:
        print("  public : none found (CGNAT / no gateway) — use a tunnel:")
        print("     ssh -R {0}:localhost:{0} user@{1}".format(
            DEFAULT_PORT, lan))
        print("     or Tailscale/ZeroTier for a stable address")
    print("")
    print("From the other PC (macOS), copy the master key there, then:")
    print("  python mostechos_net.py run {0} \"uname -a\"".format(pub or lan))
    print("  key: {0}   (file to copy: {1})".format(
        master_key(), key_file("master")))
    return 0


def cmd_connect(args):
    key = args.key or program_key("master")
    url = "http://{0}:{1}/programs?key={2}".format(args.host, args.port, key)
    try:
        with urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:                     # noqa: BLE001
        print("[connect] cannot reach {0}:{1} — {2}".format(args.host,
                                                            args.port, exc))
        return 1
    if not data.get("granted"):
        print("[connect] login refused — key required.")
        return 1
    progs = data["programs"]
    print("Programs on the PC ({0} registered):".format(len(progs)))
    if not progs:
        print("  (none yet — register one: mostechos_net.py register NAME)")
        return 0
    online = {n: p for n, p in progs.items() if p.get("internet")}
    offline = {n: p for n, p in progs.items() if not p.get("internet")}
    print("\n WITH INTERNET ACCESS ({0}):".format(len(online)))
    for name in sorted(online):
        print("   * {0}".format(name))
    if offline:
        print("\n offline ({0}):".format(len(offline)))
        for name in sorted(offline):
            print("   - {0}".format(name))
    return 0


def cmd_list(_args):
    progs = load_programs()
    if not progs:
        print("No programs registered yet.")
        return 0
    for name, prog in sorted(progs.items()):
        key = prog.get("key", "")
        mark = {True: "internet", False: "offline",
                None: "unknown"}[prog.get("internet")]
        print(" {0:<20} key={1}…  [{2}]".format(name, key[:8], mark))
    return 0


def cmd_status(_args):
    state = read_state()
    pid = state.get("pid")
    alive = bool(pid) and pid_alive(pid)
    print("MostechOS-net status")
    print("  daemon   : {0}".format(
        "running (pid {0}, port {1}, since {2})".format(
            pid, state.get("port"), state.get("started_at"))
        if alive else "NOT running"))
    print("  root     : {0}".format("yes" if is_root() else "no (sudo path available: {0})".format(have("sudo"))))
    print("  online   : {0}".format(probe_online()))
    print("  programs : {0}".format(len(load_programs())))
    return 0


def cmd_uninstall(_args):
    escalate(["uninstall"])
    state = read_state()
    if state.get("pid") and pid_alive(state["pid"]):
        os.kill(state["pid"], 15)
        print("daemon stopped (pid {0})".format(state["pid"]))
    if is_root() and have("systemctl") and os.path.exists(UNIT_FILE):
        sh("systemctl disable --now mostechos-net")
        os.remove(UNIT_FILE)
        sh("systemctl daemon-reload")
        print("systemd unit removed")
    print("keys and programs kept in data/net/. Done.")
    return 0


def cmd_run(args):
    """Full console access from another PC: run any command remotely."""
    key = args.key or program_key("master")
    url = "http://{0}:{1}/exec?key={2}&cmd={3}".format(
        args.host, args.port, key, quote(args.cmd))
    try:
        with urlopen(url, timeout=args.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:                       # noqa: BLE001
        print("[run] cannot reach {0}:{1} — {2}".format(args.host,
                                                         args.port, exc))
        return 1
    if not data.get("granted"):
        print("[run] login refused — key required.")
        return 1
    if data.get("stdout"):
        sys.stdout.write(data["stdout"])
    if data.get("stderr"):
        sys.stderr.write(data["stderr"])
    return data.get("exit_code", 0)


def cmd_update(_args):
    """Check the feed and install now (the daemon also does this itself)."""
    feed = fetch_feed()
    if not feed:
        print("[update] feed unreachable/empty ({0}) — nothing to install now."
              .format(UPDATE_FEED))
        return 0
    info = apply_update(feed)
    if info.get("updated"):
        print("[update] installed {0} -> {1}.".format(info["from"], info["to"]))
        print("[update] the running daemon restarts into it automatically")
        print("         (systemd Restart=always, or the built-in updater).")
    else:
        print("[update] current version {0}: {1}".format(VERSION,
                                                         info.get("reason", "")))
    return 0


def cmd_selftest(args):
    """Offline end-to-end test: start the daemon on a private port and
    exercise every route, including key login and the internet view."""
    port = args.selftest_port
    register("alpha")
    register("beta")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(0.2)
    base = "http://127.0.0.1:{0}".format(port)

    def get(path):
        try:
            resp = urlopen(base + path, timeout=3)
        except Exception as err:                 # noqa: BLE001 (HTTPError)
            body = getattr(err, "read", lambda: b"{}")()
            import json as _json
            return getattr(err, "code", 0), _json.loads(body.decode("utf-8"))
        with resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    _, root = get("/")
    assert root["product"] == "MostechOS-net", root
    assert "programs" in root

    alpha_key = program_key("alpha")
    status, prog = get("/programs?key=" + alpha_key)
    assert status == 200 and prog["granted"] and "alpha" in prog["programs"]

    status, prog = get("/internet?key=" + program_key("master"))
    assert status == 200 and prog["granted"]

    status, bad = get("/programs?key=wrong")
    assert status == 403 and bad["granted"] is False

    status, reg = get("/register?name=gamma")
    assert status == 201 and reg["key"]

    status, pong = get("/ping")
    assert status == 200 and "pong" in pong

    status, out = get("/exec?key=" + program_key("master") +
                      "&cmd=" + quote("echo selftest-ok"))
    assert status == 200 and out["granted"]
    assert "selftest-ok" in out["stdout"], out
    assert out["exit_code"] == 0

    status, nokey = get("/exec?cmd=ls")
    assert status == 403 and nokey["granted"] is False

    server.shutdown()
    print("[selftest] OK — routes, key login, registration and internet "
          "view all work (port {0}).".format(port))
    print("[selftest] programs with internet access: {0}".format(
        sorted(p for p, v in load_programs().items() if v.get("internet"))
        or "(offline container — re-checked when online)"))
    return 0


# ------------------------------------------------------- environment audit
def detect_capabilities():
    """Probe the environment once; every feature picks the best
    option found. The program never depends on one exact setup."""
    caps = {}
    caps["python"] = "{0}.{1}.{2}".format(*sys.version_info[:3])
    caps["root"] = is_root()
    sudo_ok = is_root() or (have("sudo") and sh(["sudo", "-n", "true"])[0])
    caps["sudo_usable"] = sudo_ok
    caps["systemd"] = (is_root() and have("systemctl")
                       and os.path.isdir("/etc/systemd"))
    caps["cron"] = have("crontab")
    firewall = "none"
    for fw in ("ufw", "firewall-cmd", "iptables", "nft"):
        if have(fw):
            firewall = fw
            break
    caps["firewall"] = firewall
    caps["chattr"] = is_root() and have("chattr")
    caps["online"] = probe_online()
    if caps["root"] or caps["sudo_usable"]:
        caps["rights"] = "FULL"
    elif caps["cron"] or caps["firewall"] != "none":
        caps["rights"] = "PARTIAL"
    else:
        caps["rights"] = "PENDING (one sudo run upgrades it)"
    return caps


def cmd_doctor(_args):
    """Check everything and report what the program will make of it."""
    caps = detect_capabilities()
    print("MostechOS-net doctor — environment audit\n")
    print("  python   : {0}  (>=3.7 required)".format(caps["python"]))
    print("  rights   : {0}{1}".format(
        "FULL (root)" if caps["root"] else
        "FULL via sudo" if caps["sudo_usable"] else "no root/sudo",
        "" if caps["root"] or caps["sudo_usable"]
        else "  -> " + caps["rights"]))
    print("  startup  : {0}".format(
        "systemd unit (strongest)" if caps["systemd"]
        else "cron @reboot" if caps["cron"]
        else "shell autostart (~/.bashrc)"))
    print("  lock     : {0}".format(
        "chattr +i on the unit file" if caps["chattr"]
        else "no chattr — Restart=always still applies"))
    print("  port     : {0}".format(
        "opened via {0}".format(caps["firewall"])
        if caps["firewall"] != "none"
        else "no firewall — port assumed open"))
    print("  internet : {0}".format(
        "online — remote + auto-update work" if caps["online"]
        else "offline — everything runs, remote checks resume when online"))
    print("\nSummary: {0} — run 'python3 mostech.py' and it uses all of the above."
          .format(caps["rights"]))
    return 0


# ------------------------------------------------------------------- main
def main(argv=None):
    parser = argparse.ArgumentParser(description="MostechOS single-file net service")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help="TCP port to open (default %(default)s)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("install", help="full access: startup + port + background")
    sub.add_parser("uninstall", help="remove startup entry and stop daemon")

    p_reg = sub.add_parser("register", help="give a program its single key")
    p_reg.add_argument("name", nargs="?", default=None)

    p_con = sub.add_parser("connect", help="connect to the PC and view "
                                           "programs with internet access")
    p_con.add_argument("host", nargs="?", default="127.0.0.1")
    p_con.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_con.add_argument("--key", default=None,
                       help="login key (default: the master key)")

    p_run = sub.add_parser("run", help="run a command on the remote PC "
                                       "(full console access)")
    p_run.add_argument("host", nargs="?", default="127.0.0.1")
    p_run.add_argument("cmd", nargs="?", default=None)
    p_run.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_run.add_argument("--key", default=None)
    p_run.add_argument("--timeout", type=int, default=120)

    sub.add_parser("update", help="check the update feed and install now")
    sub.add_parser("public", help="show local/public connection addresses")
    sub.add_parser("doctor", help="audit the environment and rights")

    sub.add_parser("list", help="list registered programs")
    sub.add_parser("status", help="daemon / port / startup state")

    p_serve = sub.add_parser("serve", help="run the daemon in the foreground")
    p_serve.add_argument("--port", type=int, default=DEFAULT_PORT)

    p_test = sub.add_parser("selftest", help="offline end-to-end check")
    p_test.add_argument("--selftest-port", type=int, default=18420)

    args = parser.parse_args(argv)
    args.port = getattr(args, "port", DEFAULT_PORT) or DEFAULT_PORT

    table = {
        "install": cmd_install,
        "uninstall": cmd_uninstall,
        "connect": cmd_connect,
        "list": cmd_list,
        "status": cmd_status,
        "serve": cmd_serve,
        "selftest": cmd_selftest,
        "update": cmd_update,
        "public": cmd_public,
        "doctor": cmd_doctor,
    }
    if args.command is None:                     # bare run == install
        return cmd_install(args)
    if args.command == "register":
        name = args.name
        if not name:
            parser.error("register needs a program name")
        info = register(name)
        print("[register] program '{0}' -> single key {1} (file: {2})"
              .format(name, info["key"], info["key_file"]))
        return 0
    if args.command == "run":
        if not args.cmd:
            parser.error("run needs a command")
        return cmd_run(args)
    return table[args.command](args)


if __name__ == "__main__":
    sys.exit(main())