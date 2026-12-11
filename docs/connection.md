# Connection Guide

How to reach the MosTech OS PC from another machine — same network,
different network, and no public IP at all.

---

## 1. One-time setup (on the MosTech OS PC)

```bash
python src/mostechos_net.py            # install: keys + port + startup + lock + daemon
python src/mostechos_net.py status     # verify the daemon is running
python src/mostechos_net.py public     # show which address to use (see below)
```

Install does everything itself:
- re-execs under **sudo** (maximum privileges);
- writes a **systemd unit** (`Nice=-19`, `Restart=always`) and locks it
  with `chattr +i` — it cannot simply be deleted;
- opens **TCP 8420** in the firewall (ufw → firewalld → iptables → nftables);
- starts the daemon in the background;
- begins checking the **update feed** every 60 s and installing new
  versions with no user intervention.

Keys live in `data/net/keys/`:
- `master.key` — owner key, **copy this one file to the other PC**;
- `<name>.key` — one key per program (`register NAME` creates it).

---

## 2. Case A — the other PC is on the SAME local network

Use the **internal (local) IP**. Find it with:

```bash
python src/mostechos_net.py public
#   local (same network) : 192.168.1.50   <-- use this
```

From macOS:

```bash
python src/mostechos_net.py run 192.168.1.50 "uname -a"
python src/mostechos_net.py run 192.168.1.50 "df -h && free -m"
python src/mostechos_net.py connect 192.168.1.50
```

Nothing else is needed: same subnet, no router work.

---

## 3. Case B — the other PC is on a DIFFERENT network

Two sub-cases; `public` tells you which one you are in.

### B1. The router gives you a real public IP

```bash
python src/mostechos_net.py public
#   public (other network): 203.0.113.7
#   router: forward TCP 8420 -> 8420
```

Do ONE thing on the router: **port-forward TCP 8420 → 192.168.1.50:8420**
(the PC's local IP). The host firewall is already open by the installer.

From macOS (any Wi-Fi, mobile hotspot, office, hotel):

```bash
python src/mostechos_net.py run 203.0.113.7 "uptime"
```

Tip: the public IP may change over time. Ask your router for a
**DDNS hostname** (e.g. `myhome.ddns.net`) and use it instead of the
number — `run myhome.ddns.net "ls -la"`.

### B2. No public IP (CGNAT, apartment building, mobile network)

The internet cannot see the PC at all. Three working options, any one:

**Option 1 — reverse SSH tunnel (no extra software):**
on the Mac, connect *through* a machine with a public IP:

```bash
ssh -R 8420:localhost:8420 user@public-server
python src/mostechos_net.py run localhost "uname -a"   # via the tunnel
```

**Option 2 — Tailscale / ZeroTier (recommended, stable address):**
install Tailscale on both PCs; the MosTech OS PC gets a permanent
private address like `100.64.x.x` that works from anywhere:

```bash
python src/mostechos_net.py run 100.64.2.17 "uname -a"
```

**Option 3 — update feed relay:** since auto-update already proves the PC
can reach the internet, any system that can *poll* it works as a poor
man's relay. (Full RustDesk-style rendezvous relay is the natural
next feature if you need it.)

---

## 4. Command list (copy-paste)

### On the MosTech OS PC (host)

| # | Command | What it does |
|---|---------|--------------|
| 1 | `python src/mostechos_net.py` | Install everything (sudo, port, startup, lock, daemon, auto-update) |
| 2 | `python src/mostechos_net.py status` | Daemon / root / online / programs state |
| 3 | `python src/mostechos_net.py public` | Show local IP, public IP, or tunnel recipe |
| 4 | `python src/mostechos_net.py register NAME` | Give a program its single login key |
| 5 | `python src/mostechos_net.py list` | List registered programs and keys |
| 6 | `python src/mostechos_net.py update` | Check the update feed and install now |
| 7 | `python src/mostechos_net.py selftest` | Offline end-to-end check (no network needed) |
| 8 | `python src/mostechos_net.py uninstall` | Remove startup entry and stop the daemon |

### On the other PC (macOS client)

| # | Command | What it does |
|---|---------|--------------|
| 1 | `python src/mostechos_net.py run <host> "CMD"` | Run any command remotely (full console) |
| 2 | `python src/mostechos_net.py connect <host>` | View programs and their internet access |
| 3 | `python src/mostechos_net.py run <host> "CMD" --key K` | Use a program key instead of master |
| 4 | `python src/mostechos_net.py update` | Ask the host to check/install updates |
| 5 | `curl "http://<host>:8420/exec?key=KEY&cmd=uptime"` | Raw HTTP, no Python needed |

`<host>` = local IP (same network) · public IP or DDNS (different
network) · tunnel/Tailscale address (no public IP).

---

## 5. HTTP routes (for anything beyond the CLI)

| Route | Auth | Result |
|-------|------|--------|
| `/` | none | product, version, port, online flag, programs |
| `/programs?key=…` | key | all registered programs |
| `/internet?key=…` | key | only programs with internet access |
| `/register?name=…` | none | create/reuse a program key |
| `/exec?key=…&cmd=…` | key | run shell command → stdout/stderr/exit_code |
| `/update?key=…` | key | update feed state + last install |
| `/ping` | none | timestamp |

All routes answer JSON on TCP 8420.