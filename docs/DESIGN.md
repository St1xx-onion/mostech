# MostechOS — design notes

## 1. What will the project run on?

Investigated before writing code:

- The execution container is offline Linux (x86_64, WSL2 kernel 6.18,
  12 logical CPUs, 16 GB RAM, ~1 TB disk) — a normal Linux target.
- **Python 3.12** is present; apt is the package manager; bash exists;
  no gcc toolchain yet.
- Decision: the project runs on **any Linux distribution** and uses
  **Python 3 (stdlib only)** as its basis. Reasons:
  1. Python is preinstalled on most distros → zero-install startup.
  2. Stdlib (`os`, `sys`, `platform`, `shutil`, `subprocess`, `json`)
     covers everything needed for data collection and privilege probes.
  3. The same code works on a future MostechOS "real" release and on
     any host distro — important since there is no dedicated test
     environment yet.

## 2. Two-phase build (collect first, product second)

Because no test environment existed, the project was built in phases:

**Phase 1 — collectors (`collect/`)**
- `collect_system_info.py` → OS, kernel, CPU, RAM, disks, Python.
- `collect_privileges.py`  → user, uid/gid, groups, sudo, writable
  system paths → derives `current_rights` (full | elevatable | restricted).
- `collect_software.py`    → package managers, build tools, runtimes;
  picks a `preferred_package_manager` as the future installer's basis.

Each writes JSON to `data/`, so the product never guesses.

**Phase 2 — finished product (`src/mostechos.py`)**
A single CLI with subcommands:
- `collect`  — runs all three collectors.
- `doctor`   — readiness checks (64-bit CPU, ≥1 GB RAM, ≥5 GB free,
  package manager, privilege-escalation path).
- `activate` — the core promise: grants FULL rights, choosing the
  strongest achievable level (root > sudo > direct-write > pending)
  and persisting it in `data/activation.json`.
- `status`   — human-readable summary of system + activation.

## 3. Findings from the real environment

- Test container runs as user `nobody` (uid 65534), no sudo,
  no writable system paths → `current_rights = restricted`.
- Therefore activation on this machine resolves to **PENDING**:
  the record is written and one privileged run (`sudo`/root) finalizes
  the FULL rights. On a normal desktop user account (sudo present)
  the same activation grants FULL immediately.

## 4. Phase 3 — the single-file net service (`src/mostechos_net.py`)

The user goal: *run one file on the PC → it adds itself to the startup
list, runs in the background at highest priority, opens a port to the
internet, and the owner can connect and see all programs with internet
access.*

Design decisions:

- **One file, stdlib only** — same portability rule as the whole
  project. `python mostechos_net.py` (no arguments) *is* the installer.
- **Self-escalation** — if not root and `sudo` exists, the installer
  re-execs itself under sudo (`MOSTECHOS_ESCALATED` env guard prevents
  loops). Without sudo it degrades gracefully to user-level mode
  (this is what the restricted test container exercises).
- **Startup list** — strongest available manager wins:
  1. systemd unit (`Nice=-19`, `OOMScoreAdjust=-800`,
     `Restart=always`, `After=network-online.target`) +
     `systemctl enable --now` → runs at boot, in background, top priority;
  2. cron `@reboot` line (idempotent, marker `mostechos-net`);
  3. `~/.bashrc` autostart block with a `pgrep` guard.
- **Port to the global network** — TCP 8420 (configurable with
  `--port`); opened through the first firewall found: ufw →
  firewalld → iptables → nftables. Absence of a firewall counts as open.
- **Login = one key per program** — each registered program gets
  `data/net/keys/<name>.key`; a `master.key` belongs to the owner.
  HTTP routes `/programs` and `/internet` require a valid key; wrong
  key → 403.
- **Internet view** — a daemon thread probes `1.1.1.1:53` every 30 s and
  refreshes each program's `internet` flag; `connect HOST` prints all
  programs split into *with internet access* / *offline*.
- **State survives reboots** — `data/net/programs.json` (keys, flags),
  `data/net/daemon.json` (pid, port, started_at), keys in `data/net/keys/`.
- **Verified offline** — `tests/test_mostechos_net.py` (10 unittests:
  keys, idempotent registration, all HTTP routes, key login, 403 on wrong
  key, registration over HTTP, port opening, state files) plus a
  `selftest` subcommand that starts the real daemon and exercises every
  route end-to-end.

## 5. Next steps (when a real test environment exists)

1. Add `collect/collect_hardware.py` (PCI/USB via `lspci`/`lsusb`).
2. Turn `activate` into an installer that writes the sudoers drop-in
   (`/etc/sudoers.d/mostechos`) and creates the MostechOS user group.
3. Package as `mostechos` apt/deb or a self-contained zipapp.
4. Optional: per-program custom probe hosts (instead of one shared
   uplink flag), TLS for the port, and `connect` auto-discovery via mDNS.