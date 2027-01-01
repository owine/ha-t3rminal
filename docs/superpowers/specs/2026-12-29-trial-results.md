# Trial results

Run on 2026-12-29 on a Home Assistant Yellow (aarch64), Home Assistant 2026.12.4,
Supervisor 2026.12.4, OS 18.5, AppArmor 3.1.7. File names from the user's
configuration are left out. The trial app is in this repository's history, at 4b905df.

| Question | 0.0.1, default AppArmor profile | 0.0.2, `trial/apparmor.txt` |
|---|---|---|
| Do ACLs work on the `/config` mount? | Yes, 3 of 3 checks | Yes, 3 of 3 checks |
| Does Codex's sandbox start? | No: `bwrap: Failed to make / slave: Permission denied` | Yes, 4 of 4 checks |
| Are protected files closed to Codex in Full access? | Yes | Yes |
| Time for a pass over `/config`, 22,220 entries | 0.73 s, then 0.51 s | 0.81 s, then 0.75 s |
| Does T3 run as uid 1000? | Yes | Yes |
| Does T3 Connect work after a restart? | Yes, reachable about 25 s after it | Not asked again |

The user saw the machine in a T3 client and the report through ingress as an admin.
**Not tested here:** that a non-admin is refused. That rests on reading Supervisor's
source. Agents were not signed in, so no thread was run.

## What this decides

- Codex sandbox: option A, shipping `apparmor.txt`. Supervisor's security rating was
  7 without the profile and 8 with it.
- The 60-second interval stays: a pass takes under a second.
- The trial read T3 Connect's status 20 s after the restart and got "not linked". The
  real page must keep checking for a minute before it reports a problem.

## Found on the way

- 127 files and folders were readable by root only. Those in hidden folders are keys,
  certificates and caches, and should stay closed. A few outside them are ordinary
  YAML that an agent would need. The rules leave all of them alone. The user chose to
  keep that rule, fixed the permissions on the ones they wanted, and wants the app to
  list root-only YAML files outside hidden folders.
- T3's own check twice reported the tunnel offline for a few seconds while its log
  showed no dropped connection. The page should not alarm on a single failed check.
- `t3 connect unlink` revoked the link but could not stop the running tunnel; T3 has to
  restart for that.
- `ha apps logs` still returns lines from before an update, so a script must not match
  on old output.

# First working version

Run on 2026-12-30 on the same machine, as a local app: 0.1.0, 0.1.1 and 0.1.2, with
T3 Code 0.1.18.

| Question | Result |
|---|---|
| Does it install and start? | Yes. The build takes about 2 minutes, and T3 answers about 15 s after a start |
| Time for the first pass over `/config`, 22,500 entries | 1.0 s, then 0.6 to 0.9 s, no errors |
| Memory | 480 to 760 MB |
| Are protected files closed when the options are `none`? | Yes, all of them, tried as the agents' user ID from outside the app |
| Are private files closed when the options are `full`? | Yes, tried by Claude Code and Codex |
| Is Supervisor's socket closed to agents? | Yes, tried by both. Claude Code had Full access; Codex perhaps not, and then its sandbox alone could explain the refusal |
| Can agents edit the configuration, and list areas and apps? | Yes, both |
| Do threads, sign-ins and T3 Connect survive an update? | Yes |
| And a restart while both agents work? | Yes. The app stopped in 6 s. T3 resumed both threads, and neither agent repeated its command blindly |
| And backup, uninstall and restore? | **Not with 0.1.1**: T3 could not start. Yes with 0.1.2, on the same restored data |

**Not tested here:** that a non-admin is refused; the commands in the README that undo the
app's permissions; agents being refused protected files from inside the app with the
options on `none`, because the user had set them to `full`; `amd64`.

## Found on the way

- Supervisor restores an app's data by copying it as root. Every file changed owner, and T3
  could not write to its folder. The app now gives the files back at each start, and
  `tests/container.sh` has a `restored` scenario.
- Key files at the top of `/config` can be readable by all. The app now closes them by default.
- After a restart, clients could reach T3 again after 40 s to 2 minutes, though T3 itself
  answers after 15 s. Once, T3 Connect reported an error in between, without a text.
- `ps` fails in Codex's sandbox in the test container ("fatal library error, lookup self"),
  and Codex reported a failed process check on the real machine too. `pgrep` works.
- Claude Code warns that settings did not load when `.claude/settings.local.json` is private.
  It still reads `settings.json` beside it.
- When a socket is closed to it, `curl` says that it could not connect to port 80, not that
  permission was denied.

# Published app

Run on 2026-12-30 on the same machine, with 0.2.0 from this repository in place of the local app.

| Question | Result |
|---|---|
| Do the workflows build, sign and publish both images? | Yes, in 10 minutes. A stranger can download them and check the signature |
| Does the version in `config.yaml` rise only after the images exist? | Yes |
| Does Home Assistant install the image instead of building it? | Yes, in 36 s |
| Does it start? | Yes. The first pass took 0.7 s, without errors |
| Do T3 Connect, Claude Code and Codex work after linking and signing in again? | Yes |

The tests on GitHub's machines now cover amd64 and `apparmor.txt`, Codex's sandbox included.

0.2.1 then arrived as an update in Home Assistant, with its changelog. The app was away for
under two minutes. Options, threads, sign-ins and T3 Connect were kept.

## Found on the way

- AppArmor refuses paths of over 8 KiB. By moving folders into each other, an agent could make one
  that kept the app from starting. Only GitHub's machines showed it; Docker Desktop has no AppArmor.
- GitHub once answered a download with 502, so downloads are now tried again.
- Cancelling a run of a Renovate pull request also switched off its automatic merge.
- The images were public at once, without a change of their visibility.

# New slug

Run on 2026-12-30 with 0.3.0, which changed the slug from `agent_dock` to `t3rminal`. To Home
Assistant that is a new app with an empty data folder.

| Question | Result |
|---|---|
| Can the data move to the new slug? | Yes, through a backup of the new app that holds the old app's `data/` |
| Does Supervisor restore such a backup? | Yes. All 10,485 entries were the same as in the old app's backup |
| Are threads and sign-ins kept? | Yes. T3 Connect linked again by itself, 28 s after T3 started. Claude Code and `gh` needed no new sign-in |
| How long was the app away? | 3 minutes |

## Found on the way

- Supervisor writes the inner file of a backup as `<slug>.tar.gz`, without `./`, but `./backup.json` with it.
- While both apps are installed, only one may run: they share the T3 Connect identity. The old one
  needs `boot: manual` and no watchdog until it is uninstalled.

# T3's browser

Run on 2026-12-30 with 0.4.0, installed as an update over 0.3.0.

| Question | Result |
|---|---|
| Do agents get a page? | Yes. Claude Code and Codex each opened `https://example.com` and described it, in 13 s and 15 s with the next answer |
| Does Chrome's sandbox start on Home Assistant OS? | Yes, going by T3: it starts Chrome with the sandbox or not at all, and the app does not switch that off. The processes were not looked at there; the container test does that |
| Does `ha-mcp`'s guard let T3 through? | Yes. Both read `sun.sun` with the Home Assistant tools |
| What does it need? | 870 MB of memory with two tabs open and both agents loaded, 430 MB after the start |
| Is Chrome left out of backups? | Yes. The app's backup went from 360 to 233 MB. The browser's profiles are in it |
| How long was the app away? | Under a minute. T3 Connect was back 29 s after T3 started |

## Found on the way

- T3 had already downloaded Chrome under 0.3.0, where it could not start without its libraries. The
  old backup held it. So the download itself was only tested in containers.
- A backup of the app stops it for some seconds (`backup: cold`), so agents must be idle for that too.
- The test for the time the app needs to stop failed once on GitHub. Its limit measured the machine;
  now it is the 20 s after which the app kills T3.

# Other apps' config folders

Run on 2026-12-31 and 2027-01-01 with 0.5.0, installed as an update over 0.4.0. Four folders with 44
entries in them, two of the folders empty.

| Question | Result |
|---|---|
| Does `none` leave everything alone? | Yes. Only the top folder got an entry. As the agents' user, not even the names can be listed |
| Does `full` open what it should? | Yes. All 18 ordinary files can be read and changed. The 7 entries that only their owner may read stay closed |
| Does anything change for the apps? | No owner, no default ACL and no right of others changed. Both apps that keep files there were restarted and came back with all their devices. No app logged new errors about permissions |
| Does an agent get there? | Yes. Claude Code, with `/app_configs` as its project, made a file, read it and deleted it |
| How long was the app away? | Under a minute for the update, and a few seconds to switch the option on |

## Found on the way

- An app can make its lock folders anew at each start. Those had no entry for agents until the next
  pass, which comes within a minute.
- No folder held a `secrets.yaml`, so its rule was only tested in containers.
- Home Assistant's SSH app has no `getfacl`. A Python script saved modes, owners and ACLs instead.

# The `ha` command

Run on 2027-01-01 with 0.6.0, `enable_ha_cli` on. The user updated the app, and an agent ran the commands.

| Question | Result |
|---|---|
| Does `ha` reach the real Supervisor through the gate? | Yes. `ha core info`, `ha core logs --lines 5` and `ha core check` (44 s) worked |
| Does the gate refuse what it should? | Yes. `ha apps stop self` and a full restore were refused, each with its reason |
| Does the log show what agents do? | Yes. It lists the check and both refusals |

Not tried there: `ha` while Home Assistant is down, and a log that is followed. The container test
covers the second with an imitated Supervisor.

# Tailscale

Run on 2027-01-01 with 0.6.0 and 0.7.0, with the Tailscale app 0.32.3 for Home Assistant.

| Question | Result |
|---|---|
| Can T3 be reached through a Tailscale Service? | Yes, with HTTPS. A device paired through it and stays connected |
| Without a port on the network? | Yes, with `app_network_access` on and `http://3c37b926-t3rminal:3773` as the service's target |
| Is T3 then closed to the network? | Yes. The machine refuses port 3773, and answers on its other ports |
| Do agents reach other machines in the tailnet? | By address, without any change. By name not, because Home Assistant's DNS does not ask Tailscale's |

## Found on the way

- In T3's terminals, `t3` used a data folder of its own, so the server refused pairing codes made
  there. Fixed in 0.7.0.

# The sidebar page with pairing

Run on 2027-01-01 with 0.8.0, `external_url` set to the address of a Tailscale Service and port 3773 closed.

| Question | Result |
|---|---|
| Does the page make a code that works? | Yes. A phone paired with the link, pasted into T3 Code's app |
| Does the app link open T3's phone app? | It opens the app, but with "Route not found". Its source has no route for pairing links, on purpose. The page then got a button to copy the link instead (#52) |
| Can a user who is not an administrator open the page? | No. Home Assistant says "You do not have permission to open this app." |

Not tried yet: scanning the QR code, the link for the browser, the app link on a computer, and the list
of closed files.

# A new installation, moving and uninstalling

Run on 2027-01-01 with 0.8.0, in two fresh virtual machines with Home Assistant OS 19.0 for
generic-aarch64 and Core and Supervisor 2026.12.4, without T3 Connect.

| Question | Result |
|---|---|
| Does it install from its repository? | Yes, in 17 s. T3 listened 4 s after the start |
| Do the clean-up commands work? | **Not as they were.** In Home Assistant's SSH app, `/config` is a link, which they skipped without a word, and the other apps' folder is `/app_configs`. 259 of 380 entries kept traces |
| And corrected? | Yes. None of 398 entries had a trace, and all modes were as before the installation. Another app's access lists were untouched, and Home Assistant started without errors |
| Can it move to another machine? | Yes. Restored from a backup in 15 s, with its identity, options and project |
| Do the commands under "Files agents cannot open" work in the SSH app? | Yes |
| Which address does the page use with port 3773 open? | The machine's own |

## Found on the way

- The container test had `/config` as a real folder. A new one runs the commands from the documentation
  with `/config` as a link and with both names of the other folder.
- QEMU's user network passes multicast on, so a virtual machine finds devices in the home network, and a
  new Home Assistant adds them by itself. Block private networks and multicast in the machine first.
