# Trial results

Run on 2026-12-29 on a Home Assistant Yellow (aarch64), Home Assistant 2026.12.4,
Supervisor 2026.12.4, OS 18.5, AppArmor 3.1.7. File names from the user's
configuration are left out.

| Question | 0.0.1, default AppArmor profile | 0.0.2, `trial/apparmor.txt` |
|---|---|---|
| Do ACLs work on the `/config` mount? | Yes, 3 of 3 checks | Yes, 3 of 3 checks |
| Does Codex's sandbox start? | No: `bwrap: Failed to make / slave: Permission denied` | Yes, 4 of 4 checks |
| Are protected files closed to Codex in Full access? | Yes | Yes |
| Time for a pass over `/config`, 22,220 entries | 0.73 s, then 0.51 s | 0.81 s, then 0.75 s |
| Does T3 run as uid 1000? | Yes | Yes |
| Does T3 Connect work after a restart? | Yes, reachable about 25 s after it | Not asked again |

Still to confirm by the user: the machine opens in a T3 client, and a non-admin is
refused by the sidebar page.

## What this decides

- Codex sandbox: option A, shipping `apparmor.txt`. Supervisor's security rating was
  7 without the profile and 8 with it.
- The 60-second interval stays: a pass takes under a second.
- The trial read T3 Connect's status 20 s after the restart and got "not linked". The
  real page must keep checking for a minute before it reports a problem.

## Found on the way

- 127 files and folders were readable by root only. Those in hidden folders are keys,
  certificates and caches, and should stay closed. A few outside them are ordinary
  YAML that an agent would need. The rules leave all of them alone.
- `ha apps logs` still returns lines from before an update, so a script must not match
  on old output.
