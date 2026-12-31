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
  whatever the options say. That goes for a private `.claude` folder too: Claude Code then
  says that its settings did not load.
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
  off if you do not trust what your agents work on.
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

To try a change on Home Assistant, copy the `t3rminal` folder into its folder for local apps
(`local_apps`, or `addons` in some file-sharing apps) and remove the `image` line from
`config.yaml`. Home Assistant then builds the image itself.

To work on it: `tests/lint.sh`, `tests/run.sh` and `tests/container.sh` need only Docker
and the linters named in `tests/lint.sh`.

## License

[MIT](LICENSE) for the code in this repository. T3 Code and the other programs the app
runs have their own licenses.
