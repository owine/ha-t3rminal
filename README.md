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
3. Select "Open web UI" and link T3 Connect, or pair your devices another way. Do this before the
   first agent works.
4. In a T3 Code app, open the environment "Home Assistant" and sign in to Claude Code or Codex.

The app's "Documentation" tab explains every option, pairing, Tailscale, backups and uninstalling.
It is also [here](t3rminal/DOCS.md).

### Before you install

- **Agents work on your real configuration.** They can read, change and delete everything in `/config`
  and `/share`, except what the options protect: `secrets.yaml`, `.storage`, databases, and `*.pem`
  and `*.key` files at the top of `/config`. Those they cannot read by default, but they can still
  delete or replace them. Make a backup first.
- **They control Home Assistant as an administrator** with "Home Assistant tools" on, which is the
  default. While it is on, the file options are no firm barrier.
- **Other files with passwords or keys are open to agents**, unless only their owner has access
  (`chmod 600`).
- **The protection stops accidents, not a hostile agent.** One could add code to `/config` that Home
  Assistant runs after a restart.
- **Backups of the app contain its sign-ins** to T3 Connect, Claude Code, Codex and GitHub.
- **The app changes permissions on your files**, and they stay after you uninstall it. The
  documentation has the commands that undo it.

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
