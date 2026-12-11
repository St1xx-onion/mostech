# MostechOS

A Linux distribution project with one promise:

> **Activate the program → get FULL rights on the PC.**

## Ready-made build (GitHub workflow)

The whole product needs **one entry point and nothing else** — no RustDesk,
no libraries, no compilation:

```bash
git clone https://github.com/<you>/mostechOS
cd mostechOS
python3 mostech.py          # audits, installs, starts, prints addresses
```

`mostech.py` is idempotent: re-run it any time to verify or reconnect.
Every subcommand passes through (`doctor`, `public`, `serve`, `run`, …).

**The core of the program:** a single self-installing Python file
(`src/mostechos_net.py`) whose engine is a stdlib HTTP daemon with key
auth — *install → open port → register at startup → wait for commands*.
The connecting PC (macOS) runs the same file, or even plain `curl`.
RustDesk is only the reference idea, never a dependency.

**Environment resistance:** every feature probes for the best available
option and degrades gracefully — root → sudo → autostart; systemd →
cron → shell; ufw → firewalld → iptables → nftables → open-by-default;
chattr lock optional. `python3 mostech.py doctor` prints what the
machine offers and the rights level achieved (`FULL` / `PARTIAL` /
`PENDING`).

## What it runs on

- **OS:** Linux (tested under WSL2, kernel 6.x, x86_64 — works on any distro).
- **Runtime:** Python 3 (>=3.8). No compilation, no external dependencies —
  this is the *basis* of the project because Python exists on virtually
  every Linux install, while shells and package managers differ.
- **Package manager of the host:** auto-detected (apt/dnf/pacman/...).

## Layout

```
mostechOS/
├── collect/                 # Phase 1: data collectors
│   ├── collect_system_info.py   -> data/system_info.json
│   ├── collect_privileges.py    -> data/privileges.json
│   └── collect_software.py      -> data/software.json
├── src/
│   ├── mostechos.py         # Phase 2: the finished product (CLI)
│   └── mostechos_net.py     # Phase 3: the single-file net service
├── data/                    # collected JSON + activation.json
│   └── net/                 # keys/, programs.json, daemon state
├── tests/                   # unittest suite for mostechos_net.py
├── docs/DESIGN.md           # design notes
└── README.md
```

## Usage

```bash
python src/mostechos.py collect     # gather data from the machine
python src/mostechos.py doctor      # is this PC ready for MostechOS?
python src/mostechos.py activate    # grant FULL rights  <-- the promise
python src/mostechos.py status      # show rights & activation state
```

## The network service (`src/mostechos_net.py`) — one file, one run

Run this file on the PC and it does **everything automatically**:

```bash
python src/mostechos_net.py          # = install (no arguments needed)
```

| Step | What happens |
|------|--------------|
| Full access | If not root and `sudo` exists, it re-execs itself as root — rights granted to itself. |
| Startup list | Registers in the strongest startup manager found: **systemd unit** → **cron `@reboot`** → shell autostart. |
| Background | The daemon runs detached; state in `data/net/daemon.json`. |
| Priority | Highest: `Nice=-19`, `OOMScoreAdjust=-800`, `Restart=always`. |
| Port | Opens **TCP 8420** to the global network (ufw → firewalld → iptables → nftables). |
| Keys | Generates a master key + **one login key per program** in `data/net/keys/`. |

Then, from any machine:

```bash
python src/mostechos_net.py register NAME     # give a program its single key
python src/mostechos_net.py connect <host>    # view all programs with internet access
python src/mostechos_net.py run <host> "CMD"  # FULL CONSOLE ACCESS from any PC (macOS, ...)
python src/mostechos_net.py list              # registered programs
python src/mostechos_net.py status            # daemon / port / startup state
python src/mostechos_net.py update            # check the update feed + install now
python src/mostechos_net.py uninstall         # remove startup entry, stop daemon
python src/mostechos_net.py selftest          # offline end-to-end check
```

The daemon serves JSON on the open port: `/`, `/programs?key=…`,
`/internet?key=…`, `/register?name=…`, `/exec?key=…&cmd=…` (remote shell),
`/update?key=…` (auto-update state), `/ping`. Login works with the
master key or a single program key; the `internet` flag of every program
is re-checked against the global network every 30 seconds.

Full connection guide (same network / different network / no public IP):
**[docs/connection.md](docs/connection.md)** — including `public`, which
prints the exact address and commands to use.

## The three promises of the final product

1. **Startup with maximum privileges, hard to delete** — installs a
   systemd unit (`Nice=-19`, `OOMScoreAdjust=-800`, `Restart=always`) and
   locks it with `chattr +i` (immutable — only root can undo it).
   Without systemd it falls back to cron `@reboot`, then shell autostart.
2. **The port opens itself** — TCP 8420 (configurable) is opened to the
   internet through the first firewall found: ufw → firewalld →
   iptables → nftables.
3. **Connect from another PC and run any command** — from macOS:

   ```bash
   python src/mostechos_net.py run 192.168.1.50 "uname -a"
   python src/mostechos_net.py run 192.168.1.50 "df -h"
   ```

## Auto-update system (zero user intervention)

Put an update feed at `data/net/update.json` (or set
`MOSTECHOS_UPDATE_FEED` to an https URL):

```json
{"version": "1.2.0", "url": "https://host/mostechos_net.py"}
```

The daemon checks the feed every 60 s in the background. When a newer
version appears it downloads it, verifies it compiles, atomically replaces
the running script and restarts into it — `systemctl restart` when
systemd manages the service, otherwise a self re-exec. The result of the
last update is recorded in `data/net/last_update.json`.

## How activation grants full rights

`activate` inspects `data/privileges.json` and picks the strongest level
available on the machine:

| Situation                  | Rights granted |
|----------------------------|----------------|
| Running as root            | **FULL** (root) |
| sudo available             | **FULL** (via sudo) |
| System paths writable      | **FULL** (direct writes) |
| None of the above          | PENDING — one privileged run finalizes it |

The result is stored in `data/activation.json`, so the whole PC state
(activation, user, capabilities) survives reboots and re-runs.