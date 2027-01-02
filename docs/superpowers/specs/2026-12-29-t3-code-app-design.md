# T3rminal: design

Date: 2026-12-29. Status: approved; trial passed. The first working version has all of this
except what is marked "third plan". Tests on GitHub, published images and Renovate came with
the second plan.

## Name

T3 Tools' trademark policy says a published project may not take "T3 Code" as its name
or use T3's logos, and must say prominently that it is unofficial. So:

- Repository `owine/ha-t3rminal`; shown in Home Assistant as "T3rminal for Home Assistant".
- Slug `t3rminal`, like the repository. It was `agent_dock` up to 0.2.1. The slug names the
  data folder, and Home Assistant takes an app with another slug for another app, so it
  should not change again.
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

Docker access, a file sidebar, access to other apps' config folders, the `ha` CLI, and
the T3 UI through ingress.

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
| `t3 serve` prints a pairing code, which gives full control, to its output at every start | A filter keeps it out of the app log |
| T3 rewrites its `settings.json` in another shape: an MCP server's `url` moves into `transport` | The app recognises its entry in both |
| Supervisor gives each app a socket that only root may open, and plans to retire the token over TCP. `ha-mcp` prefers the socket | `ha-mcp` does not run as root, so its service hides the socket from it and `config.yaml` asks for the token |
| Home Assistant shows the sidebar page as a part of itself. When the page ran as `t3`, an agent could stop it and serve its own on that port | The page runs as root and holds its port before T3 starts |
| T3 downloads Chrome at first use, in a version and with a checksum fixed in its source | The image holds only the libraries and fonts |
| T3 allows pages in its browser to connect to the machine they run on, and `ha-mcp` takes any host name | `ha-mcp`'s guard against foreign host names and origins is on |

From the Supervisor source (main branch): apps run with `seccomp=unconfined`, and
ingress refuses non-admins when `panel_admin` is true.

The trial on a real Home Assistant confirmed the rest; see
`2026-12-29-trial-results.md`. The default AppArmor profile there stops Codex's
sandbox, and the app's own `apparmor.txt` fixes it.

## Container

- Base: `ghcr.io/home-assistant/base-debian`, versioned tag plus digest
  (`trixie-2026.12.0@sha256:...`). amd64 and aarch64.
- Every download is fixed in the Dockerfile. T3, Claude Code, Codex (the `codex-package`
  archive, which carries its own `bwrap` and `rg`) and `gh` come from GitHub releases, each
  with its tag and a checksum per architecture. Node.js (for the page and for agents' `npx`
  tools), `cloudflared` (which T3 Connect needs on `PATH`) and uv come from their makers'
  images, by digest.
- `ha-mcp` from a locked `pyproject.toml` and `uv.lock`. It needs Python 3.14 and
  trixie has 3.13, so uv installs a pinned Python at build time.
- Debian packages are not version-pinned, because Debian removes old versions
  from its repositories. A build argument unique to each release forces a fresh
  install, like `APK_REFRESH` in the Claude app.
- `/usr/share/licenses/t3rminal` holds the licenses and notices of what the image contains.
  Claude Code is proprietary, and the notices say so.

### Processes

Supervised by the base image's s6-overlay (`init: false`).

| Service | User | Listens on | Job |
|---|---|---|---|
| `init` (runs once) | root | none | Prepares everything below, then exits |
| `config-access` | root | none | Applies and maintains file rules |
| `ha-mcp` | `hamcp` | `127.0.0.1:7682` | Home Assistant tools |
| `ha-gate` | `hagate` | a Unix socket for `t3` only | Passes on what the `ha` command asks of Supervisor, if `enable_ha_cli` is on |
| `core-mcp` | `hagate` | `127.0.0.1:7683` | Passes requests on to Home Assistant's own MCP server, if `enable_core_mcp` is on or `core_mcp_servers` names an app |
| `t3` | `t3` (uid 61000) | `127.0.0.1:3773`, or all interfaces when the port or `app_network_access` is on | T3 server |
| `page` | root; its `t3` commands run as `t3` | `0.0.0.0:7680` | Sidebar page |

Order: `init`, then `first-pass`, the first pass over `/config`, as a service that runs
once, then `config-access`, `share-access`, `ha-mcp` and `page`, and `t3` once the page listens. `t3` waits up to a minute for
`ha-mcp`, because T3 continues its threads at start and an agent that finds no `ha-mcp`
goes without its tools. Then it installs `pip_packages`, as `t3`, into `/data/home/.local`,
where agents can also add their own with `pip install`. This is not done in `init`: Python
runs what agents left in that folder, so the page must have its port first. The folder comes
last in `PATH`, so nothing in it can stand in for another program. If `init` or the first pass over `/config` fails, `t3` does not start, because
running without the rules would expose secrets. A failed install of `apt_packages`
or `pip_packages` only warns.

`init` does the work that needs root or the Supervisor token:

1. Reads the options, the host port given to 3773, and the host's LAN address
   from Supervisor, and writes what each service needs to files in `/run/t3-app`.
2. Moves the Supervisor token to a file only root can read and removes it from
   `/run/s6/container_environment`. The services `ha-mcp`, `ha-gate` and `core-mcp` read
   that file as root before switching user. No other service receives the token.
3. Creates `/data` folders with their owners. `/data/ha-mcp` and
   `/data/ha_mcp_backups` belong to `hamcp` and are closed to `t3`. `/data/t3` and
   `/data/home` belong to `t3`, and `/data/t3-app` to root.
4. Installs `apt_packages`.
5. As the `t3` user, writes this app's MCP servers into T3's `settings.json`. Agents control
   that folder, so root must not read or write in it. Step 3 is the exception: it gives
   each user back the files that are not its own, because Supervisor restores a backup
   by copying it as root. That is safe there, and only there. No agent runs yet, `find`
   and `chown -h` follow no links, and hard links cannot cross from `/config` or `/share`.

An agent must not be able to read the token from the environment, `/proc` or
`/run`; a test checks this. This is also why the `ha` command gets no token
but talks to `ha-gate`: with the token, an agent could take the secrets out of a backup.

## File access: `config-access`

A Python program (standard library only). It makes a full pass over `/config` at
start and every 60 seconds. When something directly inside `/config` changes, where Home
Assistant's own rewritten files are, it goes over that entry at once. `/share` gets one
pass at start, in which only `secrets.yaml` is protected.

What belongs to `t3` counts as made by agents. That is why `t3` has the unusual user ID 61000:
a `/config` copied from another system can belong to 1000, its first user.

Rules for the `t3` user, in order:

1. **Protected paths** follow their option: `none` gives `---` and `full` treats them
   as rule 4 does. They are `secrets.yaml` at any depth, and at
   the top of `/config`, `.storage/` with its contents and `*.db`, `*.db-wal`, `*.db-shm`
   and `*.db-journal`. `*.pem` and `*.key` at the top follow the option of `secrets.yaml`, except
   that `full` does not open a private one. Elsewhere they are mostly parts of programs, such as
   `cacert.pem`, and stay open. If `t3` owns one, it goes to root and its mode is closed first,
   since an ACL entry does not bind a file's owner.
2. **A deny is never loosened under another name.** Root notes on each entry it closes
   which options closed it, in the attribute `user.t3-app.closed`, which `t3` cannot change
   there. The entry opens only when all of them are `full`, whatever its name is by then.
   Otherwise renaming `.storage` to `x.db` would open it to an agent that may read
   databases. Any other file or folder with a `---` entry is left alone.
3. **Private files stay private.** A file or folder with no group or other
   permissions (such as a 600 SSH key) gets no entry. Adding one would widen its
   mode bits, and `ssh` rejects such keys. It gets the note `private`, so that moving it to
   a path whose option is `full` does not open it. The pass lists what it left alone for this
   reason. The page's list shows the YAML files and folders among it, except in
   hidden folders.
4. **Everything else** gets read and write, plus execute on folders and on files that
   are already executable. Folders get a default ACL so new files inherit it.

A link at a protected path would send what Home Assistant writes there somewhere else. One
that `t3` made is removed, and the log says so and where it led. In a subfolder it may stay
if it leads to something closed, as a link to the main `secrets.yaml` does. One that `t3` did
not make is never touched, but if agents can read what it leads to, the log and the page say so.

How a pass must work, because it runs as root over files an agent controls:

- It opens each entry relative to its parent folder with `O_NOFOLLOW`, then reads and
  sets the ACL through that open file. It never acts on a path string, so a link or a
  swap between check and change cannot redirect it.
- It handles only regular files and folders, and does not cross mount points. Network
  storage under `/share` therefore keeps its own permissions.
- It writes only when the ACL or the note differs.
- It goes into every folder that `t3` owns, whatever its mode or ACL: its owner can, too.
- During a long pass it looks for changed protected entries at the top every 100 entries
  and closes them. It goes into them only after the pass, or agents could keep it from ending.

A failure to set ACLs on `/config`, or to close a protected path, is fatal at start. On `/share` it is a warning.

Limits the docs must state:

- After Home Assistant or the user replaces a protected file, it is readable for about a
  millisecond, or up to a minute in a subfolder. An agent that waits for this can catch it.
- A new private file can be opened by an agent that moves it to a path whose option is
  `full` within that minute.
- A copy of a private or protected file that keeps attributes (`cp -a`) keeps its note. After
  restoring such a copy, agents may stay out although the option is `full`. The docs give the
  command that removes the note.
- `none` stops an agent reading a protected file. It does not stop it deleting,
  renaming or replacing one, because it can write to `/config`.
- An agent that puts its own file in the place of a protected one can keep that file open,
  and read what is written into it, until the app restarts.
- An agent that can write to `/config` can add code that Home Assistant runs after its
  next restart, or a Git hook that runs when anything uses Git there as root. That code can
  read everything. The rules stop agents from reading
  secrets by themselves; they do not contain a hostile one.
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
  `/config` and all below it are set as Git `safe.directory`.
- T3 saves snapshots of a project as commits under `refs/t3` in its own repository. They
  leave out what Git ignores, so the README asks for `.gitignore` to list private files.
- `ha-mcp` is registered in `mcpServers` in T3's `settings.json`, by loopback URL,
  before T3 starts. The app only touches its own entry, recognised by content.
  If the file is not valid JSON, the app leaves it alone and logs a warning.
- Agents are signed in from T3's own setup screens.

## Sidebar page

A small Node server with no npm dependencies. `ingress: true`, `panel_admin: true`.
It accepts connections only from the ingress proxy (`172.30.32.2`), because a
pairing code gives full control and other apps can reach the port. It runs as root, so
that agents cannot replace it, and treats what `t3` commands print as untrusted. If
another program ever holds its port, the app stops. The sign-in code comes from a command that
runs as `t3`, so an agent could swap in its own, and nothing on the page would show it. The docs
tell the user to link before the first agent works, or while none does that they do not trust.

- **Status:** T3 running or not, T3 Connect state (offline only after
  repeated failed checks), and the T3, Claude and Codex versions.
- **Files agents cannot open:** the YAML files and folders in `/config` that only their owner can
  read, except hidden ones and what is in hidden folders, which are mostly caches and keys. Up to 50,
  those nearest to the top first, each with the command that opens it, and how many others stay
  closed. The page never changes them. The command looks for the file's inode number, type
  and name, and does nothing if they do not belong together any more: agents can rename files, and put
  a link to a private key in the place of a listed one. An agent that swaps them without pause could
  still hit the moment between `find` and `chmod`. Agents can also give a key a harmless name, so the
  page says to look at a file before opening it. Control and direction characters are shown as `?`.
- **T3 Connect:** runs `t3 connect link --headless` and shows its sign-in link and
  code. When that succeeds, the page has s6 restart T3, because T3 reads a new link only
  at start. It warns first that running threads will pause and resume. Connecting takes
  about 25 seconds, so the page keeps checking for a minute before reporting a problem.
- **Pair a device:** runs `t3 auth pairing create --ttl 5m --json` and shows a link, its QR code and
  the time left. Agents can influence what that command prints, so the page takes only the code from
  it, and builds the link itself from the user's address. `qrencode` draws the QR code, not as `t3` and
  with the link on its standard input. The code is only in the answer to that request: not in the
  status, which the page asks for every 3 seconds, and not in the log. On a computer the page also
  has a link that opens T3's desktop app. T3's phone app opens no pairing links, so that nobody can
  send it to their own server. There, the page says to copy the link and paste it into the app.
- **Address of T3:** `external_url`, or else `http://<host LAN address>:<host port>` if the port is
  enabled. If T3 listens for other apps only and `external_url` is empty, the page asks for it. If T3
  listens on loopback only, there is nothing to pair with and the section is hidden.

Supervisor lets only administrators open the page (`panel_admin`), so only they can get a code. If it
says who the user is (`X-Remote-User-Groups`), the page checks that too before it changes anything.

State-changing requests are POST and must come from the page's own origin. Every
command has a timeout, and a failure shows T3's message with a retry button.

## App options

| Option | Default | Meaning |
|---|---|---|
| `external_url` | empty | Where devices reach T3, such as a Tailscale Service or a reverse proxy, for pairing from the page. Empty uses the LAN address |
| `secrets_yaml_access` | `none` | `none` or `full` |
| `storage_access` | `none` | same |
| `database_access` | `none` | same |
| `app_configs_access` | `none` | Other apps' folders in `/app_configs`, see [More access](2026-12-30-more-access-design.md) |
| `enable_ha_mcp` | `true` | Offer Home Assistant tools to agents |
| `enable_core_mcp` | `false` | Offer the tools that the user shares in Home Assistant, see below |
| `core_mcp_servers` | `[]` | Offer the tools of these apps, each as a server of its own, see below |
| `apt_packages` | `[]` | Extra Debian packages installed at each start |
| `pip_packages` | `[]` | Extra Python packages, installed once and kept |

Network: `3773/tcp`, off by default. When off, T3 listens on loopback only, unless
`app_network_access` lets other apps reach it.

Manifest values that matter for security:

| Key | Value | Why |
|---|---|---|
| `map` | `homeassistant_config` at `/config`, `share`, and `all_app_configs` at `/app_configs`, all writable | The last one is closed to agents unless `app_configs_access` is `full` |
| `hassio_api`, `hassio_role` | `true`, `manager` | `ha-mcp`'s app tools, as in the Claude app |
| `homeassistant_api` | `true` | `ha-mcp` |
| `docker_api`, `privileged`, `host_network` | not set | Not needed |
| `homeassistant` | `ha-mcp`'s minimum version, checked in CI | As in the Claude app |

Backups are `cold`: Supervisor stops the app while it copies, so T3's SQLite
database is consistent. T3 resumes active threads after the restart. Caches and
downloaded tools are excluded. A backup holds the sign-ins to T3 Connect,
Claude Code and Codex, because a restore must bring them back.

## Home Assistant's MCP servers

Home Assistant has an MCP server of its own (the integration `mcp_server`, at `/api/mcp`) and a client
for others (`mcp`). Apps announce their servers through Supervisor, which shows that only to Home
Assistant. After the user confirmed one there, its tools are one of Home Assistant's sets of AI tools,
and its own server can pass them on. So one connection covers all, the user decides in Home Assistant,
and a new app needs no change here.

The server wants an administrator's token. `core-mcp` holds it, listens on the loopback address and
sends what comes for `/mcp` to this one address. It takes only POST with one JSON object. Requests with an `Origin`, or for another host name, come from websites in T3's browser and
are refused. The log names the tools that agents call, but no arguments. T3 gets the server as
`home-assistant`, in the same way as `ha-mcp`.

Home Assistant has one choice of shared tools for everyone, and refuses all of them if one is missing.
So `core_mcp_servers` offers the other way: for each name in it, `/mcp/<slug>` leads to
`/api/mcp/<ID>`, Home Assistant's address for one set of tools. That address ignores what the user
chose in Home Assistant, so `core-mcp` passes on only the sets named in the option, and `/mcp` only if
`enable_core_mcp` is on. It finds the ID by the name, with the WebSocket command `llm/api/list`, and
again after a 404: an app that is removed and added again can get another ID. `init` derives the slugs,
which are also the names in T3, and removes servers from T3 that are no longer in the options. T3
ignores all of its settings if one name has another form than it wants, so every name becomes a valid
slug, with a number if it is taken.

Some tools reach what the file options protect, as `ha-mcp`'s do. The option's text says so.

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

- **Programs from GitHub releases:** the `github-release-attachments` source changes tag and
  checksum together. The build fails if the architectures have different versions.
- **T3:** only `vX.Y.Z`, so nightly and mobile tags are ignored. Never automerged, because it
  migrates its database. Minor and major bumps are `feat:`, as for the HetrixTools agent.
- **Claude Code and Codex:** patch updates automerge, on branches of their own. Claude Code's
  wait 7 days, because its GitHub releases have no stable channel.
- **Node:** waits 3 days. The `:node` preset would not wait here.
- **Actions that build, sign or get the release app's key:** never automerged, because no pull
  request runs them.

`home-assistant.json` in `renovate-config` knows `base-debian`: digest pin and versions by date.
Renovate never proposes another Debian release; that is a change by hand.

Releases are published by a person. The image is not scanned for vulnerabilities as the Claude
app's is: what a scan finds is inside bundled programs, which only their makers can fix.

## Testing

- **Unit:** `config-access` rules, the settings merge, and the page's request checks.
  The rules tests run as root in a container and cover private files, atomic replace,
  `chmod`, renaming a protected file or folder, links to files outside `/config`,
  protected files owned by `t3`, and changing an option from `full` back to `none`.
- **Container, both architectures, on every PR:** starts against the stub
  Supervisor; T3 answers; T3's browser opens a page, in Chrome's sandbox; a pairing link has the
  right address; `t3 connect link --headless` gets past the `cloudflared` check; `ha-mcp` is registered; T3 is not root;
  the `t3` user can edit `configuration.yaml`, cannot read protected paths and
  cannot read the Supervisor token; state survives a restart, and
  `/config` stays removed as a project if the user removed it. GitHub's machines have
  AppArmor, so there the tests use `apparmor.txt`.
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
