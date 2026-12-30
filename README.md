# T3rminal (unofficial)

An unofficial Home Assistant app that runs a [T3 Code](https://github.com/pingdotgg/t3code)
server, so you can use coding agents on your Home Assistant from T3 Code's desktop, phone
and web apps.

> **Not affiliated with, endorsed by or maintained by T3 Tools, Inc.** T3 Code and T3
> Connect are their trademarks. For the official apps, go to [t3.codes](https://t3.codes).

**Status: in development.** There are no releases yet, but you can install it as a local
app: copy the `t3rminal` folder into Home Assistant's folder for local apps (`local_apps`,
or `addons` in some file-sharing apps), then find it in the app store. Home Assistant
builds the image itself. The [design](docs/superpowers/specs/2026-12-29-t3-code-app-design.md)
and the [results of a trial](docs/superpowers/specs/2026-12-29-trial-results.md) on a real
Home Assistant are in `docs/`.

### Before you install

- Agents can read, change and delete everything in `/config` and `/share`, except what the
  options protect: `secrets.yaml`, `.storage` and databases. Those they cannot read by
  default, but they can still delete or replace them. Make a backup first.
- The protection stops agents from reading secrets by themselves. It does not contain a
  hostile one: it could add code to `/config` that Home Assistant runs after a restart.
- With "Home Assistant tools" on, which is the default, agents control Home Assistant as an
  administrator.
- The app changes permissions on your files, and they stay after you uninstall it. To undo
  that, uninstall the app and run this in a root shell on Home Assistant, such as the SSH app:

  ```sh
  apk add acl attr
  setfacl -R -P -b /config /share
  find /config /share ! -type l -exec setfattr -x user.t3-app.closed {} + 2>/dev/null
  find /config /share -user 61000 -exec chown -h root:root {} +
  ```

  The first command after `apk` removes all access lists. Home Assistant itself uses none.

To work on it: `tests/lint.sh`, `tests/run.sh` and `tests/container.sh` need only Docker
and the linters named in `tests/lint.sh`.

## License

[MIT](LICENSE) for the code in this repository. T3 Code and the other programs the app
runs have their own licenses.
