<img src="t3rminal/logo.png" alt="T3rminal (unofficial)" width="250">

# T3rminal for Home Assistant (unofficial)

An unofficial Home Assistant app that runs a [T3 Code](https://github.com/pingdotgg/t3code)
server, so you can use coding agents on your Home Assistant from T3 Code's desktop, phone
and web apps.

> **Not affiliated with, endorsed by or maintained by T3 Tools, Inc.** T3 Code and T3
> Connect are their trademarks. For the official apps, go to [t3.codes](https://t3.codes).

**Status: early.** It works on a real Home Assistant, but it is before 1.0, so expect
changes. The [design](docs/superpowers/specs/2026-12-29-t3-code-app-design.md) and the
[test results](docs/superpowers/specs/2026-12-29-trial-results.md) are in `docs/`.

## Install

You need Home Assistant OS on a 64-bit ARM or Intel/AMD machine, and Home Assistant
2026.12.2 or newer. Read "Before you install" first.

1. [Add this repository to your app store](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fowine%2Fha-t3rminal),
   or add `https://github.com/owine/ha-t3rminal` there under Repositories.
2. Install "T3rminal for Home Assistant", choose its options and start it.
3. Open T3rminal from the sidebar and link T3 Connect. Do this before the first agent works.
4. In a T3 Code app, open the environment "Home Assistant" and sign in to Claude Code or Codex.

### Before you install

- Agents can read, change and delete everything in `/config` and `/share`, except what the
  options protect: `secrets.yaml`, `.storage`, databases, and `*.pem` and `*.key` files at the
  top of `/config`. Those they cannot read by default, but they can still delete or replace
  them. Make a backup first.
- Other files with keys or passwords are open to agents unless only their owner has access.
  To close one, run `chmod 600` on it in the SSH app. Files and folders like that stay closed
  whatever the options say. The sidebar page lists the YAML files and folders among them, with the
  command that opens each. A program that makes private files only through its `umask` does not
  get them in `/config` and `/share`: there, set the mode itself, as `chmod 600` does. That goes for a private `.claude` folder too: Claude Code then
  says that its settings did not load.
- "Access to other apps' folders" is off by default. When on, agents can read and change the
  configuration folders of all your other apps, in `/app_configs`. Many hold passwords under
  names the app does not know; only `secrets.yaml` and files with access for their owner alone
  stay closed. Agents can also change what those apps do. T3 opens the folder a moment after the
  start, when everything in it has been checked. To work in it, add `/app_configs` or a folder
  below it as a project in T3 Code.
- For that access, files in those folders get an access list, and look writable for their group
  (`rw-rw-r--` instead of `rw-r--r--`). No other user gains anything by that, but a program that
  insists on strict permissions may complain. If an app has trouble after you turned this on,
  turn it off and use the clean-up commands below.
- The protection stops agents from reading secrets by themselves. It does not contain a
  hostile one: it could add code to `/config` that Home Assistant runs after a restart.
  If anything runs Git in `/config` as root, such as another terminal app, an agent could
  also add a Git hook, which runs at the next commit.
- If `/config` is a Git repository, T3 Code saves snapshots of your files in it, under
  `refs/t3`. They leave out what `.gitignore` lists, so list `secrets.yaml`, `.storage` and
  other private files there.
- With "Home Assistant tools" on, which is the default, agents control Home Assistant as an
  administrator. These tools ([ha-mcp](https://github.com/homeassistant-ai/ha-mcp)) trust
  whoever uses them, so while they are on, the file options are no firm barrier. Turn them
  off if you do not trust what your agents work on. They can also restore an old backup of this
  app, which brings back the options it had then.
- "Home Assistant command" is off by default. When on, agents can use the `ha` command in T3
  Code's threads and terminals, also while Home Assistant is down. They can then read all logs
  and the options of your other apps, which often hold passwords, install and remove apps, also
  ones that ask for full access to the machine, make, restore and delete backups, and shut the
  machine down. The app keeps its access token from them, and refuses what would change or stop
  the app itself, change any app's options or Protection mode, restore a whole backup, copy
  backups in or out, add or change network drives, or open Supervisor's debugging port. That stops accidents and short cuts, not a hostile agent. The log
  names every change made this way. In Codex's `workspace-write` mode, its own sandbox blocks
  `ha`, so Codex has to ask you to run it outside.
- Backups of the app contain its sign-ins to T3 Connect, Claude Code and Codex. Encrypt those
  you store elsewhere.
- Packages in `pip_packages`, and those that agents add with `pip install`, are kept in the
  app's data and in its backups. They run as the agents' user, not as root.
- T3's browser runs in the app. T3 downloads Chrome for it (130 MB) when you or an agent first
  opens a page. Pages load from your Home Assistant's place in the network, so agents can open
  the web interfaces of other devices at home. Sign-ins to websites stay in the app's data and
  in its backups; Chrome itself does not.
- The app changes permissions on your files, and they stay after you uninstall it. To undo
  that, uninstall the app and run this in a root shell on Home Assistant, such as the SSH app:

  ```sh
  apk add acl attr
  setfacl -R -P -b /config /share
  find /config /share ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
  find /config /share -user 61000 -exec chown -h root:root {} +
  ```

  The first command after `apk` removes all access lists. Home Assistant itself uses none.

  Then the other apps' folders. These commands remove only this app's entries, because other apps
  may have access lists of their own. If this app is still installed, stop it first, because they
  also open the folder that it keeps closed. It closes the folder again when it starts:

  ```sh
  find /addon_configs ! -type l ! -perm /077 -exec setfacl -n -x u:61000 {} +
  find /addon_configs ! -type l -perm /077 -exec setfacl -x u:61000 {} +
  find /addon_configs ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
  find /addon_configs -user 61000 -exec chown -h root:root {} +
  ```

## Tailscale

The [Tailscale app](https://github.com/hassio-addons/app-tailscale) for Home Assistant works with
T3rminal in both directions. T3rminal itself has no Tailscale in it.

**To reach T3 Code over your tailnet**, instead of or besides T3 Connect:

1. In T3rminal's options, turn on "T3 Code for other apps" and restart the app. All your other apps
   can then reach T3 Code, but your network cannot. Leave port 3773 empty: a port there opens T3 Code
   to your whole home network too, without encryption.
2. In the Tailscale app's options, give the device a tag under `advertise_tags`, add a service and
   restart the app. A tag changes which of your Tailscale access rules apply to the device.

   ```yaml
   services:
     - name: svc:t3rminal
       target: http://3c37b926-t3rminal:3773
       protocol: https
       port: 443
   ```

   `3c37b926-t3rminal` is T3rminal's host name if you installed it from this repository. Its page in
   Home Assistant shows the name. As a local app it is `local-t3rminal`.

3. In Tailscale's admin console, turn on MagicDNS and HTTPS certificates, define the service, and
   approve the device for it.
4. Enter the service's address, such as `https://t3rminal.<your tailnet>.ts.net`, as "Address of
   T3 Code" in T3rminal's options and restart the app. Then open T3rminal from the sidebar, select
   "Pair a device", and scan the code with the T3 Code app on the device you want to add, or paste
   the link there as the address of a new environment. The link works once, for 5 minutes, and gives
   full control, so keep it private.

**Agents can reach other machines in your tailnet** by their address as soon as the Tailscale app
runs with `userspace_networking` off. Limit which ones with Tailscale's access rules. Names such as
`<machine>.<your tailnet>.ts.net` work only if Home Assistant asks Tailscale's DNS, which changes
lookups for all of Home Assistant: see "DNS" in the Tailscale app's documentation. Tailscale SSH
spares you from giving agents a private key.

## Development

To try a change on Home Assistant, copy the `t3rminal` folder into its folder for local apps
(`local_apps`, or `addons` in some file-sharing apps) and remove the `image` line from
`config.yaml`. Home Assistant then builds the image itself.

To work on it: `tests/lint.sh`, `tests/run.sh` and `tests/container.sh` need only Docker
and the linters named in `tests/lint.sh`.

The icon and the logo are made from the SVG files in `docs/images` with `rsvg-convert`. They must not
look like T3's.

## License

[MIT](LICENSE) for the code in this repository. T3 Code and the other programs the app
runs have their own licenses.
