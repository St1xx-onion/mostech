# Project structure — what goes where, how to run it

```
mostechOS/
├── mostech.py                  ★ THE ENTRY POINT — run this
├── STRUCTURE.md                this file (layout + how to run)
├── README.md                   full product documentation
│
├── src/
│   ├── mostechos_net.py        ★ THE ENGINE — one file, the whole product
│   │                             (daemon, install, keys, port, auto-update)
│   └── mostechos.py             Phase 1-2 CLI (collect / doctor / activate)
│
├── collect/                    optional data collectors (Phase 1)
│   ├── collect_system_info.py     → data/system_info.json
│   ├── collect_privileges.py      → data/privileges.json
│   └── collect_software.py        → data/software.json
│
├── data/                       runtime state (created/updated automatically)
│   ├── activation.json         rights level granted to this PC
│   ├── system_info.json        collected machine facts
│   ├── privileges.json         collected permission facts
│   ├── software.json           collected software facts
│   └── net/                    ← created on FIRST RUN of mostech.py:
│       ├── keys/master.key       owner key — COPY THIS TO THE OTHER PC
│       ├── keys/<name>.key       one key per registered program
│       ├── programs.json         registered programs
│       ├── daemon.json           daemon state (pid, port, started_at)
│       ├── daemon.log            daemon output
│       ├── last_update.json      result of the last auto-update
│       ├── incoming/             downloaded update candidates
│       └── update.json           THE UPDATE FEED (template included)
│
├── docs/
│   ├── connection.md           ★ connection guide (LAN / internet / CGNAT)
│   └── DESIGN.md               design notes
│
├── tests/
│   ├── test_mostechos_net.py   unittest suite (22 tests, offline)
│   └── demo_run.py             end-to-end demo (client → server in one process)
│
├── tools/
│   └── make_zip.py             rebuilds dist/mostechOS.zip
│
└── dist/
    └── mostechOS.zip           the distributable archive
```

## How to run — 3 steps

### 1. On the MosTech OS PC (the host)

```bash
unzip mostechOS.zip && cd mostechOS
python3 mostech.py
```

That's the whole installation. `mostech.py` audits the environment,
installs with the best permissions found (root or not), starts the
daemon in the background, and prints the addresses to connect with.
Re-run it any time — it is idempotent (verifies, doesn't duplicate).

Requirements: **Python ≥ 3.7. Nothing else.** Pure standard library.

### 2. Copy two files to the other PC (macOS)

```
src/mostechos_net.py       (the same engine — the client)
data/net/keys/master.key   (the login key)
```

### 3. Connect from the other PC

```bash
# same local network → use the internal IP
python3 mostechos_net.py run 192.168.1.50 "uname -a"

# different network → use the public IP (router: forward TCP 8420)
python3 mostech.py run 203.0.113.7 "uptime"

# no public IP (CGNAT) → Tailscale address or ssh -R tunnel
python3 mostech.py public          # prints the exact recipe for your case
```

## Useful commands

```bash
python3 mostech.py doctor     # audit: rights, startup, firewall, internet
python3 mostech.py public     # connection addresses for all 3 network cases
python3 mostech.py status     # is the daemon running?
python3 mostech.py update     # force an update check now
python3 mostech.py selftest   # offline end-to-end check (no network needed)
python3 mostech.py uninstall  # remove startup entry, stop daemon
```

## Publishing an update

Edit `data/net/update.json`:

```json
{"version": "1.2.0", "url": "https://raw.githubusercontent.com/<you>/mostechOS/main/src/mostechos_net.py"}
```

The daemon checks it every 60 s in the background, downloads the new
version, verifies it compiles, replaces itself and restarts into it —
no user intervention.