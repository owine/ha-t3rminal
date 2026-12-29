# T3rminal: design

Date: 2026-12-29. Status: approved; trial passed.

## Name

T3 Tools' trademark policy says a published project may not take "T3 Code" as its name
or use T3's logos, and must say prominently that it is unofficial. So:

- Repository `owine/ha-t3rminal`; shown in Home Assistant as "T3rminal (unofficial)".
- Slug `agent_dock`. It names the data folder and cannot change after release, so it
  carries no T3 branding.
- README, DOCS.md, the app description and the sidebar page say it is unofficial and not
  affiliated with T3 Tools. "T3 Code" is used only to say what the app runs.
- Its own icon and logo.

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
| A file replaced by rename loses its own ACL entry; `chmod 644` afterwards removes the user's write access | Rules must be reapplied while running |
| A rule pass that goes by name alone unlocks a protected file the agent renamed, and follows links to files outside `/config` | The pass never loosens a deny and never follows links |
| A prototype with those rules stopped rename, link and ownership bypasses; a pass over 20,000 files took 0.2 s | Repeated full passes are affordable |
| A user who can write to a folder can replace a file in it, whatever the file's ACL | No `read_only` option: it could not be enforced |
| `t3 connect link` stops at an interactive prompt when `cloudflared` is missing | Ship `cloudflared` in the image |
| Codex refuses a `requirements.toml` that allows only `danger-full-access` | It cannot be used to limit Codex to Full access |
| `/run/s6/container_environment/SUPERVISOR_TOKEN` is mode 644 in the base image | `init` must lock it down |

From the Supervisor source (main branch): apps run with `seccomp=unconfined`, and
ingress refuses non-admins when `panel_admin` is true.

The trial on a real Home Assistant confirmed the rest; see
`2026-12-29-trial-results.md`. The default AppArmor profile there stops Codex's
sandbox, and the app's own `apparmor.txt` fixes it.

## Container

- Base: `ghcr.io/home-assistant/base-debian`, versioned tag plus digest
  (`trixie-2026.12.0@sha256:...`). amd64 and aarch64.
- Pinned by exact version: T3 (`SHA256SUMS`), Claude Code (`linux-x64` and
  `linux-arm64` manifest checksums), Codex (the `codex-package` archive, which
  carries its own `bwrap` and `rg`; verify against the digest GitHub reports for
  the asset), `cloudflared` for T3 Connect (at least the version T3 requires, on
  `PATH`), uv, `gh`, and Node.js for the page and for agents' `npx` tools.
- `ha-mcp` from a locked `pyproject.toml` and `uv.lock`. It needs Python 3.14 and
  trixie has 3.13, so uv installs a pinned Python at build time.
- Debian packages are not version-pinned, because Debian removes old versions
  from its repositories. A build argument unique to each release forces a fresh
  install, like `APK_REFRESH` in the Claude app.

### Processes

Supervised by the base image's s6-overlay (`init: false`).

| Service | User | Listens on | Job |
|---|---|---|---|
| `init` (runs once) | root | none | Prepares everything below, then exits |
| `config-access` | root | none | Applies and maintains file rules |
| `ha-mcp` | `hamcp` | `127.0.0.1:7682` | Home Assistant tools |
| `t3` | `t3` (uid 1000) | `127.0.0.1:3773`, or all interfaces when the port is enabled | T3 server |
| `page` | `t3` | `0.0.0.0:7680` | Sidebar page |

Order: `init`, then the first `config-access` pass, then `ha-mcp`, `t3` and `page`.
If `init` or the first pass over `/config` fails, `t3` does not start, because
running without the rules would expose secrets. A failed `apt_packages` install only
warns.

`init` does the work that needs root or the Supervisor token:

1. Reads the options, the host port given to 3773, and the host's LAN address from
   Supervisor, and writes what each service needs to files in `/run/t3-app`.
2. Moves the Supervisor token to a file only root can read and removes it from
   `/run/s6/container_environment`. The `ha-mcp` service reads that file as root
   before switching user. No other service receives the token.
3. Creates `/data` folders with their owners. `/data/ha-mcp` and
   `/data/ha_mcp_backups` belong to `hamcp` and are closed to `t3`. `/data/t3-app`,
   `/data/t3` and `/data/home` belong to `t3`.
4. Installs `apt_packages`.
5. As the `t3` user, writes the `ha-mcp` entry in T3's `settings.json`. Agents control
   that folder, so root must not read or write in it. For the same reason, step 3
   changes ownership only of the top-level folders it creates, never recursively.

An agent must not be able to read the token from the environment, `/proc` or
`/run`; a test checks this. This is also why the `ha` CLI is left out: with the
token, an agent could take the secrets out of a backup.

## File access: `config-access`

A Python program (standard library only). It makes a full pass over `/config` at
start and every 60 seconds, and at once when something changes directly inside
`/config`, where Home Assistant's own rewritten files are. `/share` gets one pass at
start.

Rules for the `t3` user, in order:

1. **Protected paths** follow their option: `none` gives `---` and `full` treats them
   as rule 4 does. They are `secrets.yaml` at any depth, and at
   the top of `/config`, `.storage/` with its contents and `*.db`, `*.db-wal` and
   `*.db-shm`. If `t3` owns one, ownership goes to root first, since an ACL entry
   does not bind a file's owner.
2. **A deny is never loosened under another name.** A file or folder that already has
   a `---` entry but is not at a protected path is left alone, contents included.
3. **Private files stay private.** A file or folder with no group or other
   permissions (such as a 600 SSH key) gets no entry. Adding one would widen its
   mode bits, and `ssh` rejects such keys. The pass lists the YAML files it left alone
   for this reason, and private folders, except in hidden folders.
4. **Everything else** gets read and write, plus execute on folders and on files that
   are already executable. Folders get a default ACL so new files inherit it.

How a pass must work, because it runs as root over files an agent controls:

- It opens each entry relative to its parent folder with `O_NOFOLLOW`, then reads and
  sets the ACL through that open file. It never acts on a path string, so a link or a
  swap between check and change cannot redirect it.
- It handles only regular files and folders, and does not cross mount points. Network
  storage under `/share` therefore keeps its own permissions.
- It writes only when the ACL differs.

A failure to set ACLs on `/config` is fatal at start. On `/share` it is a warning.

Limits the docs must state:

- After Home Assistant replaces `secrets.yaml`, it can be readable for a moment, or
  up to a minute in a subfolder.
- `none` stops an agent reading a protected file. It does not stop it deleting,
  renaming or replacing one, because it can write to `/config`.
- The rules change metadata on the user's files, and that stays after uninstall. The
  docs give the command that removes it.
- They cover file access only, not what an agent can do through `ha-mcp`, which acts
  as an administrator in Home Assistant.

## Codex sandbox

The app ships the `apparmor.txt` that passed the trial: Docker's default profile
with `mount` and `pivot_root` allowed, which `bwrap` needs. All four permission modes
then work for Codex.

## T3 configuration

- `/etc/t3code/policy.json`, checked with `t3 policy check` in the image build: self-updates off (`limits.updates.mode: "off"`), and
  `defaultRuntimeMode: "approval-required"`, not locked.
- T3 home is `/data/t3`; `HOME` is `/data/home`.
- The `page` service adds `/config` as a project with `t3 project add`, once T3 first
  answers, and records that in `/data/t3-app/first-run-done`. It happens once, so
  removing the project in T3 sticks.
  `/config` is set as a Git `safe.directory`.
- `ha-mcp` is registered in `mcpServers` in T3's `settings.json`, by loopback URL,
  before T3 starts. The app only touches its own entry, recognised by content.
  If the file is not valid JSON, the app leaves it alone and logs a warning.
- Agents are signed in from T3's own setup screens.

## Sidebar page

A small Node server with no npm dependencies. `ingress: true`, `panel_admin: true`.
It accepts connections only from the ingress proxy (`172.30.32.2`), because a
pairing code gives full control and other apps can reach the port.

- **Status:** T3 running or not, T3 Connect state (offline only after
  repeated failed checks), and the T3, Claude and Codex versions.
- **Files agents cannot open:** the root-only YAML files and folders the last pass left
  alone, with the command that opens them to agents. The page never changes them.
- **T3 Connect:** runs `t3 connect link --headless` and shows its sign-in link and
  code. When that succeeds, the page stops the T3 process and s6 starts it again,
  because T3 reads a new link only at start. The page can do this because both run as
  `t3`. It warns first that running threads will pause and resume. Connecting takes
  about 25 seconds, so the page keeps checking for a minute before reporting a problem.
- **Pair a device:** runs `t3 auth pairing create --base-url <address> --ttl 5m --json`
  and shows the link and code. Shown only when the port is enabled. The address is
  `external_url`, or else `http://<host LAN address>:<host port>`. Codes are never
  logged. No QR code in the first version.
- **Open T3:** links to the same address.

State-changing requests are POST and must come from the page's own origin. Every
command has a timeout, and a failure shows T3's message with a retry button.

## App options

| Option | Default | Meaning |
|---|---|---|
| `external_url` | empty | Address of T3 behind a reverse proxy, for the link and pairing. Empty uses the LAN address |
| `secrets_yaml_access` | `none` | `none` or `full` |
| `storage_access` | `none` | same |
| `database_access` | `none` | same |
| `enable_ha_mcp` | `true` | Offer Home Assistant tools to agents |
| `apt_packages` | `[]` | Extra Debian packages installed at each start |

Network: `3773/tcp`, off by default. When off, T3 listens on loopback only.

Manifest values that matter for security:

| Key | Value | Why |
|---|---|---|
| `map` | `homeassistant_config` at `/config`, and `share`, both writable | Nothing else is needed |
| `hassio_api`, `hassio_role` | `true`, `manager` | `ha-mcp`'s app tools, as in the Claude app |
| `homeassistant_api` | `true` | `ha-mcp` |
| `docker_api`, `privileged`, `host_network` | not set | Not needed |
| `homeassistant` | `ha-mcp`'s minimum version, checked in CI | As in the Claude app |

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

`owine/ha-t3rminal`, app folder `t3rminal/`. CI, release-drafter, publish
and zizmor workflows follow the Claude app, including its rule that `config.yaml`
is bumped only after the image exists.

`renovate.json` extends `owine/renovate-config` with `:automerge`, `:python`,
`:docker`, `:node` and `:home-assistant`, in that order. Added in this repo:

- **T3:** `github-releases`, matching only `vX.Y.Z` so nightly and Android tags are
  ignored. Never automerged, because it migrates its database. Minor and major
  bumps are `feat:`, as for the HetrixTools agent.
- **Claude Code and Codex:** patch updates automerge.
- **`cloudflared`:** `github-releases`, following the shared rules.

A separate small PR to `renovate-config` adds `base-debian` to `home-assistant.json`:
digest pin, a versioning rule for `trixie-YYYY.MM.PATCH`, and manual review when the
Debian release changes.

## Testing

- **Unit:** `config-access` rules, the settings merge, and the page's request checks.
  The rules tests run as root in a container and cover private files, atomic replace,
  `chmod`, renaming a protected file or folder, links to files outside `/config`,
  protected files owned by `t3`, and changing an option from `full` back to `none`.
- **Container, both architectures, on every PR:** starts against the stub
  Supervisor; T3 answers; a pairing link has the
  right address; `t3 connect link --headless` gets past the `cloudflared` check; `ha-mcp` is registered; T3 is not root;
  the `t3` user can edit `configuration.yaml`, cannot read protected paths and
  cannot read the Supervisor token; state survives a restart, and
  `/config` stays removed as a project if the user removed it.
- **Real Home Assistant:** the trial below, and the success criteria before 1.0.

## Order of work

1. **Trial on the real Home Assistant.** A minimal image with `config-access`, T3,
   Codex and `cloudflared`. It answers: do ACLs work on the `/config` mount, does Codex's sandbox
   start with and without `apparmor.txt`, does T3 Connect work after the restart, is a
   non-admin refused by ingress, and how long does a pass over the real `/config` take? If ACLs do not work there, stop and revisit the design.
2. Container, services and `config-access`.
3. T3 configuration and `ha-mcp`.
4. Sidebar page.
5. CI, publishing, Renovate and the `renovate-config` PR.
6. Docs, then 1.0.
