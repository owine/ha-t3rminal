# More access: design

Four features that give agents more power than the [first design](2026-12-29-t3-code-app-design.md)
does: other apps' config folders (#16), the `ha` command (#15), Tailscale (#17) and other apps'
containers (#14). They share one set of security rules. Each gets its own plan and release, in the
order below.

## What the user decided

| Question | Decision |
|---|---|
| What is Docker for? | Looking after apps, which `ha-mcp` does today, and working inside other apps' containers |
| Docker in T3rminal itself? | No. A small helper app holds the socket |
| Which config folders? | All, with one switch |
| Which `ha` commands? | The full command, not a short list |
| What is Tailscale for? | Reaching T3, and agents reaching the user's other machines |

## Security rules for all four

1. **Off by default.** Whoever changes nothing gets nothing new.
2. **T3rminal's own rights stay as they are**, apart from the folder in part 1. Its security rating stays 7.
3. **Agents never hold the Supervisor token.** A process that does speaks for them.
4. **Agents cannot raise their own rights through these features:** they cannot change T3rminal's
   options or the helper's Protection mode. `ha-mcp` is the exception, see below.
5. **Fail closed.** If a rule cannot be put in force, the feature stays off, or T3 does not start.

These rules stop accidents and short cuts, not a hostile agent. As the README says, such an agent
could add code to `/config` that Home Assistant runs, and `ha-mcp` acts as an administrator. Its
tool for backups can restore any app, T3rminal included, with the options and the Protection mode
the backup holds. That is so today. The README gets a sentence about it.

## Facts this rests on

Read in the source of Supervisor and Core 2026.12.4 (the running version) or Supervisor's `main`, not yet tried:

| Fact | Consequence |
|---|---|
| Rights in `config.yaml` are fixed. No option can change them | A folder is always mounted, and rules must close it |
| `docker_api` sets the security rating to 1, used or not | Docker goes into its own app |
| The Docker socket is mounted only while Protection mode is off. Only the role `admin` or Home Assistant may change that mode, but restoring an app's backup brings back the one it had | Protection mode is the switch for the helper. T3rminal's role is `manager`, and restores need a rule |
| A backup holds each app's Supervisor token, which stays valid if the app kept running | Agents may not download backups through the gate |
| `manager` covers nearly every `ha` command | No new role is needed |
| The token also opens Core's API, as an administrator. Supervisor's proxy refuses `supervisor/` and `hassio/` commands there, but not those that create users | With the token, an agent could create an administrator, sign in to Core directly and change Protection mode from there. So it gets no token |
| `/info` shows an app's options only to that app, Home Assistant, and the roles `manager` and `admin` | The helper, with the role `default`, cannot read T3rminal's options. T3rminal must tell it |
| An app with `homeassistant_api` is an administrator in Core, whatever its Supervisor role | Its token is as good as T3rminal's, so the helper stays out of such apps |
| The `ha` command takes a Unix socket as its endpoint (`SUPERVISOR_SOCKET`) and then sends no token | The go-between can be a socket |
| `ha-mcp` calls Supervisor with T3rminal's role, and refuses to configure, stop, restart or uninstall the app it runs in, but not to restore it | It keeps rules 3 and 4, except for restores |

## Part 1: other apps' config folders

**Option:** `app_configs_access`, `none` (default) or `full`.

- `config.yaml` maps `all_app_configs`, writable, at `/app_configs`.
- **`none`:** the `t3` user has no access to `/app_configs` itself, so it sees no names either.
  Nothing below is touched. Only the folder's own ACL says so, not its default ACL: new folders would
  inherit that, and stay closed after a change to `full`. This is set before T3 starts; if it
  fails, T3 does not start.
- **`full`:** the folder starts closed like that. A pass by `config_access.py` goes over everything
  below it, with the rules of `/share`: `secrets.yaml` at any depth follows `secrets_yaml_access`,
  and what only its owner may read stays closed. Other apps can run as users of their own, unlike
  Home Assistant, so three things differ: nothing is inherited, because a default ACL would replace
  the umask of the app; what agents make or replace goes to the owner of the folder it is in; and
  where others have no access, agents get what the group has and no more (PostgreSQL refuses to
  start with a folder of mode 750 that an ACL makes look like 770). **Only after a pass without exposed entries is the
  top folder opened.** T3 does not wait for that. If that pass fails, the folder stays closed, with a
  warning in the log. The pass is repeated every 60 seconds, as in `/config`, so a new
  `secrets.yaml` is readable for at most about a minute. If a later pass fails, the folder is closed
  again until one succeeds.
- Today `config_access.py` opens the top of a tree before what is in it, on every pass. For this
  folder it must leave the top alone, and a step of its own opens and closes it.
- Agents may look into the top folder, but not write there. They could otherwise put a link in the
  place of an app's folder, and Home Assistant would mount what it leads to into that app.
- From `full` back to `none`, the top folder is closed again. That is enough, because the entries
  below cannot be reached without it.
- `/app_configs` becomes a second project in T3 only if the user adds it.

**Tests:** `none` shows no names and reads nothing; `full` reads and writes; `secrets.yaml` and a
private file stay closed; a new app's folder opens; `full` back to `none`; another app's user keeps
its access throughout; a folder made while the option was `none` opens after the change to `full`;
nothing is readable before the first pass ends; a failed pass leaves the folder closed, and a
failure to close it keeps T3 from starting.

**What remains:** a file of mode 644 looks like 664, and an app's later `chmod g+w` has no effect on
its group, because on a file with an ACL it changes only the mask. The documentation says how to undo all of it.

**Clean-up:** the README's commands for uninstalling get this folder too. They must remove only the
entries of T3rminal's user, because `setfacl -b` would also remove what other apps set.

**Documentation:** these folders hold passwords under names the rules do not know.

## Part 2: the `ha` command

**Option:** `enable_ha_cli`, `false` by default.

The official `ha` program goes into the image, fixed by version and SHA-256 like the others. It
talks to a **gate**: a small program of our own, run as its own user, that listens on a Unix socket
only `t3` may open. It reads the token as `ha-mcp`'s service does and passes requests on to
Supervisor over HTTP. With the option off, neither the gate nor the socket exists, and `ha` says so.

The gate refuses, before anything is sent:

- Core's API and WebSocket (`/core/api`, `/homeassistant/api`, `/core/websocket`,
  `/homeassistant/websocket`) and `/ingress`. `ha` needs none of them, and rule 3 rests on it.
- downloading and uploading backups. `ha` has no command for either. A backup holds tokens, and a
  made-up one could bring other options.
- adding or changing network drives and disks. The drive with the backups could be added a second
  time as a share, in which agents can read and write.
- every change of Protection mode (`/security` of an app), which Supervisor refuses as well.
- changing the options of any app. `ha` has no command for it, and it could give an agent the
  login of an SSH app.
- for T3rminal (`self` or its slug) and the helper: stopping and uninstalling.
- every full restore, because it also uninstalls the apps that are not in the backup.
- a partial restore that names T3rminal or the helper (`addons`, or `apps` in `/v2`), or whose body
  the gate cannot read. Home Assistant, folders and other apps can be restored by name. A plain
  `ha backups restore <slug>` is a full restore, so the refusal says to name them.

- turning on `debug` or `debug_block` in Supervisor's options. After a restart they open port 33333 of
  Supervisor to all apps, without a password, and whoever reaches it controls the machine.
- paths that are not in their plain form (`..`, `//`, and percent-encoding, except for a space,
  brackets and a comma), so that no other spelling
  gets past the rules. The rules apply to `/v2` as well.

Supervisor must read a body as the gate did. So the gate sends the JSON it checked, not the one that
came, and says itself what type it is: the sender's `Content-Type` could name another encoding.

The rules for the helper come with part 4, when its slug is known.

Everything else passes, streams such as `ha core logs --follow` included. The gate logs method and
path of each request that changes something, never bodies.

It works while Core is down, which is the main gain over `ha-mcp`: agents can read Core's log, check
the configuration and start it again.

`ha` is a small script in front of the real program. It sets `SUPERVISOR_SOCKET` to the gate's
socket, because Supervisor sets it to its own, which only root may open, and explains the option when
it is off. Codex blocks sockets in its `workspace-write` mode, so there it has to ask first.

**What stays possible, and is documented at the option:** deleting backups and restoring other apps
from them, with the Protection mode they had; installing apps, also ones that ask for the role
`admin`; making backups on a drive the user set up; reading other apps' options; shutting
down the machine.

**Tests:** the stub Supervisor records what arrives. Every refusal above, in several spellings;
`ha core check`, `ha apps`, a followed log; the token is not found by the `t3` user anywhere; no
socket while the option is off; other users cannot open it; a full restore, and partial ones with and without T3rminal.

## Part 3: Tailscale

No Tailscale inside T3rminal. Both uses build on the Tailscale app for Home Assistant, which the user runs.

**Reaching T3.** Today T3 listens outside its container only if port 3773 is opened, which opens it
to the home network as well. A new option `app_network_access` (`false` by default) makes T3 listen
on Home Assistant's internal app network, without a port on the host. The Tailscale app then offers
it with its `services` option: target `http://<T3rminal's host name>:3773`, protocol `https`.
- This gives a valid certificate, which browsers need for some of T3's features.
- Other apps on Home Assistant can then reach T3 too. T3 still asks for pairing.
- Tailscale Services need a tag on the Home Assistant device, which changes which access rules
  apply to it. The user decides that, not we.
- Without Services, the second way is to open port 3773 and use the machine's tailnet address,
  without HTTPS.
- Pairing: until the sidebar page can do it (#12), the user asks an agent or runs `t3 pair` in a
  terminal of T3. The documentation says which address to use. If #12 is built first, the page shows
  its pairing function with this option too, not only with the port.

**Agents reaching other machines.** With `userspace_networking` off, the host has routes to the
tailnet, and containers should reach it through the host. This needs only documentation: names of
the form `<machine>.<tailnet>.ts.net` and the DNS setting for them, Tailscale SSH in place of
private keys, and an access rule that limits which machines Home Assistant may reach.

**To test on a real machine before the plan is written:** that the Tailscale app, which uses the
host's network, resolves and reaches T3rminal's host name; pairing and WebSockets through Tailscale
Serve; that a container reaches a tailnet address. If the first fails, the second way remains.

**Tested on 2027-01-01:** an agent in T3rminal reached another machine by its tailnet address, without
any change to the app. By name it did not work: the answer was the empty address (`0.0.0.0`, `::`). The
Tailscale app's documentation has a setting for that, `ha dns options --servers
dns://100.100.100.100`, which applies to all of Home Assistant. Not tried yet.
The host's network finds T3rminal by its host name, and pairing through a Tailscale Service with
HTTPS works. That was with port 3773 open and `127.0.0.1` as the target. The host name as the target
is still to be tried.

## Part 4: the helper app

A second app in this repository, working title "Container Access for T3rminal (Unofficial)", with an
image of its own. Its slug can never change, so its plan starts with the final name.

**Rights:** `docker_api`, and Supervisor's API with the role `default`, which allows only `/info`.
No ports, no folders, no web page. Without the Docker socket (Protection mode on) it only logs how
to turn it on.

**What it offers:**

| Action | Limits |
|---|---|
| List app containers, with state, exit code, restarts and "out of memory" | Apps only |
| Processes, memory and CPU of a container | Read-only |
| Setup of a container: mounts, ports, network | Values of environment variables are left out |
| Logs | Read-only |
| Disk use by images and containers | Read-only |
| Run a command in a container, or read a file | Time and output are limited; refused for the containers below |

It has no action to create, change, start, stop or delete a container. `ha-mcp` and `ha` do that for apps.

**It runs nothing in, and reads no file from:**
- Home Assistant, Supervisor, its plugins, T3rminal and itself: anything that is not another app.
- apps that could control the machine: Protection mode off, `docker_api`, `full_access`, extra
  `privileged` rights, the host's PID namespace or system bus (`host_dbus`), or disks among their devices.
- apps whose token could do more, because a command can read it: `homeassistant_api`, or any role
  but `default`.
- apps that mount backups, `ssl` or local apps.
- apps that mount Home Assistant's configuration, unless T3rminal's three file options are `full`, or all
  apps' config folders, unless `app_configs_access` is `full` too. A command runs as root there and
  would get around these options. T3rminal's process sends their values with each request: those in
  force since its start, not ones saved later.

The helper asks Supervisor and Docker for the other facts at every request. If one is missing, it
refuses. It has no options that loosen this.

**To check before the plan:** how many of the user's apps are left. If the ones they want to work in
are not among them, the helper is not worth building like this, and the user decides again.
Counted on 2027-01-01: at most 5 of 19, what they mount not yet checked.

**Who may use it.** Only T3rminal, which signs each request. It makes its key at first start, keeps
the private part from agents, and writes the public part into the helper's options, which its role
allows. The signature covers the whole request, with the option values, the time and a number used
once, so that a recorded request cannot be changed or sent again. In T3rminal, a command for agents talks to a local process, as with the gate. The gate
refuses to change the helper's options. `ha-mcp` can: with a key of its own, an agent could then claim
that the file options are `full`. The helper's other limits hold even then. The documentation says so.
The helper logs each command with its container and exit code, and not its output.

**What stays possible, and is documented:** inside a container it may enter, an agent is root. It can
read that app's passwords and token, and break the app.

**Tests:** against a real Docker with stand-in app containers: every action; every refusal, also when
Supervisor does not answer; no signature, a wrong one, or one used before; limits on time and output.

## Order

1. Config folders. 2. `ha`. 3. Tailscale, after the test on a real machine. 4. The helper.

Each is a release of its own, tried on the user's Home Assistant before the next one is planned.
Part 4 is looked at again before its plan: parts 1 and 2 may cover enough of it.

## Not planned

- A list of single apps for the config folders. The user chose one switch.
- Docker commands beyond the table, such as building images or starting containers.
- A Tailscale client in T3rminal, or T3's own `--tailscale-serve`.
