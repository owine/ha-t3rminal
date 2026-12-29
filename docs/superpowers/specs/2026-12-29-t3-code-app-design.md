# T3 Code for Home Assistant: design

Date: 2026-12-29. Status: awaiting review.

## Goal

Run a T3 Code server on Home Assistant as an app, so Home Assistant is one more
environment in the T3 desktop, phone and web clients. Agents (Claude Code and
Codex) work on `/config` there and use Home Assistant through `ha-mcp`.

It is a sibling of `claude-terminal-home-assistant`, not a port of it. That app
puts a web UI around a terminal. T3 Code already has a server, web UI, sign-in,
terminal, file browser and attachments.

### Success criteria

1. After install, an admin can connect a T3 client using only the app's sidebar page.
2. A Claude thread and a Codex thread can each edit `/config/configuration.yaml`
   and call an `ha-mcp` tool.
3. With default options, neither agent can read `secrets.yaml`, `.storage` or the
   recorder database through the file system, in any permission mode.
4. Threads, sign-ins and T3 Connect survive an app update and a backup restore.

### Not in the first version

T3's built-in browser and HTML renders (Chromium), Docker access, a file sidebar,
access to other apps' config folders, the `ha` CLI, and the T3 UI through ingress.

## Facts this rests on

Tested on 2026-12-29 with T3 Code v0.1.18, Codex 0.180.0 and
`ghcr.io/home-assistant/base-debian:trixie`, arm64, Docker Desktop:

| Fact | Consequence |
|---|---|
| T3's Linux build needs glibc | Debian base, not Alpine |
| T3 starts in about 3 s and idles at about 400 MB RAM; 480 MB on disk | State both in the docs |
| The web client requests `/assets/...` and uses `location.origin` as its server; the server sends `frame-ancestors 'none'` | No ingress for the T3 UI |
| T3's docs say never to run it as root; `/config` is usually root-owned | Separate user plus ACLs |
| Giving that user `CAP_DAC_OVERRIDE` makes Codex's `bwrap` refuse to start | Do not use capabilities |
| T3 maps Supervised to Codex's read-only sandbox, Auto-accept edits and Auto to workspace-write | Codex needs a working sandbox in every mode but Full access |
| With ACLs, Codex's sandbox works and `/config` is editable | ACLs are the access mechanism |
| An ACL entry of `---` for the user blocks reads in Codex Full access, survives `mv`, and the user cannot change it | Secrets rules are enforced by the OS, for every agent |
| A file replaced by rename loses its own ACL entry; `chmod 644` afterwards removes the user's write access | A watcher must reapply rules |

From the Supervisor source (main branch): apps run with `seccomp=unconfined`, and
ingress refuses non-admins when `panel_admin` is true.

Not yet known, and settled by the trial below: whether Docker's default AppArmor
profile on Home Assistant OS, which denies `mount`, stops Codex's sandbox.

## Container

- Base: `ghcr.io/home-assistant/base-debian`, versioned tag plus digest
  (`trixie-2026.12.0@sha256:...`). amd64 and aarch64.
- Pinned by exact version: T3 (`SHA256SUMS`), Claude Code (`linux-x64` and
  `linux-arm64` manifest checksums), Codex (the `codex-package` archive, which
  carries its own `bwrap` and `rg`; verify against the digest GitHub reports for
  the asset), uv, `gh`, and Node.js for the page and for agents' `npx` tools.
- `ha-mcp` from a locked `pyproject.toml` and `uv.lock`. It needs Python 3.14 and
  trixie has 3.13, so uv installs a pinned Python at build time.
- Debian packages are not version-pinned, because Debian removes old versions
  from its repositories. A build argument unique to each release forces a fresh
  install, like `APK_REFRESH` in the Claude app.

### Processes

Supervised by the base image's s6-overlay (`init: false`). Each is one service.

| Service | User | Listens on | Job |
|---|---|---|---|
| `config-access` | root | none | Applies and maintains file rules |
| `ha-mcp` | `hamcp` | `127.0.0.1:7682` | Home Assistant tools |
| `t3` | `t3` (uid 1000) | `127.0.0.1:3773`, or all interfaces when the port is enabled | T3 server |
| `page` | `t3` | `0.0.0.0:7680` | Sidebar page |

`t3` starts only after `config-access` finishes its first full pass. If that pass
fails, `t3` does not start: running without the rules would expose secrets.

Only `ha-mcp` receives `SUPERVISOR_TOKEN`. The `t3` user must not be able to read
it from the environment, `/proc` or `/run/s6`; a test checks this. This is why the
`ha` CLI is left out: with the token, an agent could take the secrets out of a backup.

## File access: `config-access`

One script, two commands: `apply` (one full pass) and `watch`.

Rules, for the `t3` user, on `/config` and `/share`:

1. **Protected paths** follow their option: `none` gives `---`, `read_only` gives
   read, `full` gives read and write. They are `secrets.yaml` at any depth,
   `.storage/`, and `*.db` with its `-wal` and `-shm` files at the top of `/config`.
2. **Private files stay private.** A file or folder with no group or other
   permissions (such as a 600 SSH key) gets no entry. Adding one would widen its
   mode bits, and `ssh` rejects such keys.
3. **Everything else** gets read and write, and folders get a default ACL so new
   files inherit it.

`apply` runs at start. `watch` uses inotify to reapply rules to created, moved and
chmod-ed files, and changes a file only when its ACL differs, so it does not react
to its own writes. A full pass also runs hourly in case an event was missed. There
is a short gap after Home Assistant replaces `secrets.yaml` before the rule returns;
the docs say so.

If the file system does not support ACLs, `apply` fails with a clear log message.

The rules change metadata on the user's files, and that stays after uninstall. The
docs explain this and give the command that removes it.

The rules cover file access. They do not limit what an agent can do through
`ha-mcp`, which acts as an administrator in Home Assistant.

## Codex sandbox

The trial picks one of these. No other part of the design depends on which.

- **A (preferred):** ship an `apparmor.txt` that allows what `bwrap` needs. All four
  permission modes work for Codex.
- **B:** if A does not work on Home Assistant OS, write `/etc/codex/requirements.toml`
  allowing only `danger-full-access`. T3 then offers Codex only in Full access, and
  the docs say so. File rules still apply.

## T3 configuration

- `/etc/t3code/policy.json`: self-updates off (`limits.updates.mode: "off"`), and
  `defaultRuntimeMode: "approval-required"`, not locked.
- T3 home is `/data/t3`; `HOME` is `/data/home`.
- `/config` is added as a project on first start only, so removing it in T3 sticks.
  `/config` is set as a Git `safe.directory`.
- `ha-mcp` is registered in `mcpServers` in T3's `settings.json`, by loopback URL,
  while T3 is stopped. The app only touches its own entry, recognised by content.
  If the file is not valid JSON, the app leaves it alone and logs a warning.
- Agents are signed in from T3's own setup screens.

## Sidebar page

A small Node server with no npm dependencies. `ingress: true`, `panel_admin: true`.
It accepts connections only from the ingress proxy (`172.30.32.2`), because a
pairing code gives full control and other apps can reach the port.

- **Status:** T3 running or not, T3 Connect state, and the T3, Claude and Codex versions.
- **T3 Connect:** starts `t3 connect --headless` and shows its sign-in link and code.
- **Pair a device:** runs `t3 pair` and shows the code and QR, valid for 5 minutes.
  Shown only when the port is enabled. Codes are never logged.
- **Open T3:** links to `external_url` when that is set.

State-changing requests are POST and must come from the page's own origin. Every
command has a timeout, and a failure shows T3's message with a retry button.

## App options

| Option | Default | Meaning |
|---|---|---|
| `external_url` | empty | Address of T3 behind a reverse proxy, for the link and pairing |
| `secrets_yaml_access` | `none` | `none`, `read_only` or `full` |
| `storage_access` | `none` | same |
| `database_access` | `none` | same |
| `enable_ha_mcp` | `true` | Offer Home Assistant tools to agents |
| `apt_packages` | `[]` | Extra Debian packages installed at each start |

Network: `3773/tcp`, off by default. When off, T3 listens on loopback only.

Backups are `cold`: Supervisor stops the app while it copies, so T3's SQLite
database is consistent. T3 resumes active threads after the restart. Caches and
downloaded tools are excluded.

## Reverse proxy and the optional sidebar version (docs only)

DOCS.md covers Traefik: the router, forcing `X-Forwarded-Proto: https` for T3 issue
#40725, and an optional rule that replaces the frame headers with
`frame-ancestors <Home Assistant URL>`, for use with a webpage dashboard. This needs
HTTPS on both hosts and a shared parent domain. It is labelled as tested only once
it has been.

## Repository, releases and Renovate

`owine/t3-code-home-assistant`, app folder `t3-code/`. CI, release-drafter, publish
and zizmor workflows follow the Claude app, including its rule that `config.yaml`
is bumped only after the image exists.

`renovate.json` extends `owine/renovate-config` with `:automerge`, `:python`,
`:docker`, `:node` and `:home-assistant`, in that order. Added in this repo:

- **T3:** `github-releases`, matching only `vX.Y.Z` so nightly and Android tags are
  ignored. Never automerged, because it migrates its database. Minor and major
  bumps are `feat:`, as for the HetrixTools agent.
- **Claude Code and Codex:** patch updates automerge.

A separate small PR to `renovate-config` adds `base-debian` to `home-assistant.json`:
digest pin, a versioning rule for `trixie-YYYY.MM.PATCH`, and manual review when the
Debian release changes.

## Testing

- **Unit:** `config-access` rules (including private files, protected paths, atomic
  replace and `chmod`), the settings merge, and the page's request checks.
- **Container, both architectures, on every PR:** starts against the stub
  Supervisor; T3 answers; `t3 pair` works; `ha-mcp` is registered; T3 is not root;
  the `t3` user can edit `configuration.yaml`, cannot read protected paths and
  cannot read the Supervisor token; state survives a restart.
- **Real Home Assistant:** the trial below, and the success criteria before 1.0.

## Order of work

1. **Trial on the real Home Assistant.** A minimal image with `config-access`, T3
   and Codex. It answers: do ACLs work on the `/config` mount, does Codex's sandbox
   start with and without `apparmor.txt`, does T3 Connect work, and is a non-admin
   refused by ingress? If ACLs do not work there, stop and revisit the design.
2. Container, services and `config-access`.
3. T3 configuration and `ha-mcp`.
4. Sidebar page.
5. CI, publishing, Renovate and the `renovate-config` PR.
6. Docs, then 1.0.
