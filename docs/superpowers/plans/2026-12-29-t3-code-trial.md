# T3 Code Trial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Done on 2026-12-29.** Kept as a record; results are in
> `docs/superpowers/specs/2026-12-29-trial-results.md`. The project was renamed
> afterwards: `t3-code/` is now `t3rminal/`, and `trial/` was removed.

**Goal:** Find out on the real Home Assistant whether the design's file rules, Codex sandbox, T3 Connect flow and admin-only page work, before building the app.

**Architecture:** `config_access.py` is the real app's file rules program, built here with tests. A throwaway local app wraps it with T3, Codex and cloudflared, runs a list of checks and shows a report. It writes only to its own `/data` and to `/config/t3-trial`; the rest of `/config` gets a dry run.

**Tech Stack:** Python 3.13 standard library, Bash, Docker, Home Assistant's Debian base image, AppArmor.

**Spec:** `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`. This plan covers step 1 of its "Order of work" and the pass part of step 2's `config-access`. The rest gets its own plan afterwards, because this trial decides parts of it. Repeating passes while running, and `/share`, belong to that later plan.

Every file below was run before this plan was written: 15 of 15 rules tests passed, removing any of five safety measures made a test fail, and the trial passed on arm64 in Docker Desktop with Supervisor's seccomp and capability settings. Docker Desktop has no AppArmor, so only a real Home Assistant can answer the sandbox question.

---

## Files

| File | Responsibility |
|---|---|
| `t3-code/rootfs/usr/lib/t3-app/config_access.py` | File rules. Kept in the real app |
| `tests/test_config_access.py`, `tests/run.sh` | Rules tests, run as root in a container |
| `trial/trial.sh` | The checks and the report |
| `trial/report_server.py` | Shows the report through ingress |
| `trial/Dockerfile`, `trial/config.yaml`, `trial/apparmor.txt` | The throwaway app |
| `trial/build.sh` | Puts the app folder together in `dist/` |

Work in `~/Git/t3-code-home-assistant` on a branch: `git switch -c feat/trial`. Commits are signed through 1Password, which may ask the user to approve.

### Task 1: File rules program

**Files:**
- Create: `.gitignore`, `.hadolint.yaml`, `tests/run.sh`, `tests/test_config_access.py`, `t3-code/rootfs/usr/lib/t3-app/config_access.py`

- [ ] **Step 1: Create the support files**

`.gitignore`:

````text
dist/
__pycache__/
````

`.hadolint.yaml`:

````yaml
ignored:
  - DL3003 # cd inside one RUN keeps the download steps together
  - DL3008 # Debian removes old versions, so pins would break builds
````

`tests/run.sh` (then `chmod +x tests/run.sh`):

````bash
#!/usr/bin/env bash
# Run the rules tests as root in a throwaway container, on a real file system.
set -euo pipefail
cd "$(dirname "$0")/.."
base=$(sed -n 's/^ARG BUILD_FROM=//p' trial/Dockerfile)
docker run --rm -v /work \
    -v "$PWD/t3-code/rootfs/usr/lib/t3-app:/usr/lib/t3-app:ro" \
    -v "$PWD/tests:/tests:ro" \
    --entrypoint bash "$base" -c '
        apt-get update -qq && apt-get install -yqq --no-install-recommends python3 >/dev/null
        exec python3 -B /tests/test_config_access.py -v'
````

It reads the base image from `trial/Dockerfile`, so create `trial/Dockerfile` now with only its first `ARG` line. Task 2 completes it:

```dockerfile
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9
```

- [ ] **Step 2: Write the failing tests**

`tests/test_config_access.py`:

````python
"""Rules tests. They need root and a file system with ACLs: run tests/run.sh."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.environ.get("APP_LIB", "/usr/lib/t3-app"))
import config_access  # noqa: E402

T3 = {"user": 1000, "group": 1000, "extra_groups": []}


class Rules(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir="/work"))
        self.addCleanup(shutil.rmtree, self.root)
        self.root.chmod(0o755)
        self.write("configuration.yaml", "a: 1\n")
        self.write("secrets.yaml", "pw: x\n")
        self.write("packages/secrets.yaml", "pw: y\n")
        self.write("home-assistant_v2.db", "db\n")
        self.write(".storage/auth", "token\n", 0o600)
        self.write(".storage/core.config", "c\n")

    def write(self, name, text, mode=0o644):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def apply(self, *full, dry_run=False):
        run = config_access.Pass(full, dry_run)
        run.run(self.root)
        self.assertEqual(run.counts["errors"], 0, run.error_paths)
        return run.counts

    def t3(self, script):
        """Run a shell script as t3 in the tree; returns (succeeded, stdout)."""
        done = subprocess.run(
            ["sh", "-c", script], cwd=self.root, capture_output=True, text=True, **T3
        )
        return done.returncode == 0, done.stdout

    def assert_t3_can(self, script):
        self.assertTrue(self.t3(script)[0], script)

    def assert_t3_cannot(self, script):
        self.assertFalse(self.t3(script)[0], script)

    def test_ordinary_files_are_editable(self):
        self.assert_t3_cannot("echo b >> configuration.yaml")
        self.apply()
        self.assert_t3_can("echo b >> configuration.yaml && echo c > packages/new.yaml")

    def test_scripts_stay_executable(self):
        self.write("run.sh", "#!/bin/sh\nexit 0\n", 0o755)
        self.apply()
        self.assert_t3_can("./run.sh")

    def test_protected_files_are_unreadable(self):
        self.apply()
        for name in ("secrets.yaml", "packages/secrets.yaml", "home-assistant_v2.db",
                     ".storage/auth", ".storage/core.config"):
            self.assert_t3_cannot(f"cat {name}")

    def test_full_opens_only_its_own_paths(self):
        self.apply("storage")
        self.assert_t3_can("cat .storage/auth && echo x >> .storage/core.config")
        self.assert_t3_cannot("cat secrets.yaml")

    def test_changing_full_back_to_none(self):
        self.apply("secrets", "storage")
        self.assert_t3_can("echo mine > n && mv n secrets.yaml && echo x > .storage/new")
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_cannot("cat .storage/new")

    def test_changing_none_to_full(self):
        self.apply()
        self.apply("secrets", "storage", "database")
        self.assert_t3_can("cat secrets.yaml .storage/auth home-assistant_v2.db")

    def test_renaming_does_not_unlock(self):
        self.apply()
        self.assert_t3_can("mv secrets.yaml x.yaml && mv .storage st")
        self.apply()
        self.assert_t3_cannot("cat x.yaml")
        self.assert_t3_cannot("cat st/core.config")

    def test_links_are_not_followed(self):
        outside = Path(tempfile.mkdtemp(dir="/work"))
        self.addCleanup(shutil.rmtree, outside)
        outside.chmod(0o755)
        secret = outside / "token"
        secret.write_text("t\n")
        secret.chmod(0o640)
        before = stat.S_IMODE(secret.stat().st_mode)
        self.apply()
        self.assert_t3_can(f"ln -s {secret} a.yaml && ln -s {outside} dir && ln -s secrets.yaml b")
        self.apply()
        self.assert_t3_cannot("cat a.yaml")
        self.assert_t3_cannot("cat b")
        self.assertEqual(stat.S_IMODE(secret.stat().st_mode), before)

    def test_t3_owned_protected_file_is_taken_over(self):
        self.apply()
        self.assert_t3_can("rm -f secrets.yaml && echo mine > secrets.yaml")
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")

    def test_rules_return_after_home_assistant_replaces_files(self):
        self.apply()
        for name in ("secrets.yaml", "configuration.yaml"):
            self.write("tmp", "new\n").rename(self.root / name)
        self.apply()
        self.assert_t3_cannot("cat secrets.yaml")
        self.assert_t3_can("echo b >> configuration.yaml")

    def test_replaced_files_do_not_gain_access(self):
        self.apply()
        for name, mode in ((".storage/auth", 0o600), ("configuration.yaml", 0o644)):
            temporary = self.root / Path(name).parent / "tmp"
            with os.fdopen(os.open(temporary, os.O_CREAT | os.O_WRONLY, 0o600), "w") as new:
                new.write("new\n")
            temporary.chmod(mode)
            temporary.rename(self.root / name)
        self.apply()
        self.assertEqual(stat.S_IMODE((self.root / ".storage/auth").stat().st_mode), 0o600)
        mode = stat.S_IMODE((self.root / "configuration.yaml").stat().st_mode)
        self.assertEqual(mode & 0o111, 0, oct(mode))
        self.assert_t3_can("echo b >> configuration.yaml")
        self.assertEqual(self.apply()["changed"], 0)

    def test_private_files_stay_private(self):
        key = self.write("ssh/id", "key\n", 0o600)
        self.apply()
        self.assert_t3_cannot("cat ssh/id")
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)

    def test_pipes_are_skipped(self):
        os.mkfifo(self.root / "pipe")
        self.assertEqual(self.apply()["skipped"], 1)

    def test_second_pass_changes_nothing(self):
        self.assertGreater(self.apply()["changed"], 0)
        self.assertEqual(self.apply()["changed"], 0)

    def test_dry_run_changes_nothing(self):
        self.assertGreater(self.apply(dry_run=True)["changed"], 0)
        self.assert_t3_cannot("echo b >> configuration.yaml")


if __name__ == "__main__":
    unittest.main()
````

- [ ] **Step 3: Run them to see them fail**

Run: `mkdir -p t3-code/rootfs/usr/lib/t3-app && tests/run.sh`
Expected: `ModuleNotFoundError: No module named 'config_access'`

- [ ] **Step 4: Write the program**

`t3-code/rootfs/usr/lib/t3-app/config_access.py`:

````python
"""Keep the t3 user's access to a folder tree in line with the app's rules.

Runs as root over files an agent controls, so every entry is opened relative to
its parent with O_NOFOLLOW and changed through that open file, never by path.
"""

import argparse
import errno
import json
import os
import stat
import struct
import sys
import time

T3_UID = 1000
ACCESS = "system.posix_acl_access"
DEFAULT = "system.posix_acl_default"

# Tags of the kernel's ACL format (linux/posix_acl_xattr.h).
USER_OBJ, USER, GROUP_OBJ, GROUP, MASK, OTHER = 1, 2, 4, 8, 16, 32
NO_ID = 0xFFFFFFFF
VERSION = struct.pack("<I", 2)
ENTRY = struct.Struct("<HHI")

DB_SUFFIXES = (".db", ".db-wal", ".db-shm")
KEYS = ("secrets", "storage", "database")


def read_acl(fd, name):
    try:
        raw = os.getxattr(fd, name)
    except OSError as err:
        if err.errno == errno.ENODATA:
            return None
        raise
    return [ENTRY.unpack_from(raw, i) for i in range(len(VERSION), len(raw), ENTRY.size)]


def write_acl(fd, name, acl):
    os.setxattr(fd, name, VERSION + b"".join(ENTRY.pack(*entry) for entry in acl))


def acl_from_mode(mode):
    return [
        (USER_OBJ, mode >> 6 & 7, NO_ID),
        (GROUP_OBJ, mode >> 3 & 7, NO_ID),
        (OTHER, mode & 7, NO_ID),
    ]


def with_t3(acl, perms):
    """The ACL with the t3 user's entry set to perms, and a mask to match.

    The old mask limits what other entries really grant. Folding it into them
    keeps a new mask from widening their access.
    """
    limit = next((entry_perms for tag, entry_perms, _ in acl if tag == MASK), 7)
    kept = [
        (tag, entry_perms & limit if tag in (USER, GROUP_OBJ, GROUP) else entry_perms, uid)
        for tag, entry_perms, uid in acl
        if tag != MASK and not (tag == USER and uid == T3_UID)
    ]
    kept.append((USER, perms, T3_UID))
    mask = 0
    for tag, entry_perms, _ in kept:
        if tag in (USER, GROUP_OBJ, GROUP):
            mask |= entry_perms
    return sorted([*kept, (MASK, mask, NO_ID)], key=lambda e: (e[0], e[2]))


def is_denied(acl):
    return any(tag == USER and uid == T3_UID and perms == 0 for tag, perms, uid in acl or ())


def protected_key(name, top):
    """Which option governs this name, if any."""
    if name == "secrets.yaml":
        return "secrets"
    if top and name == ".storage":
        return "storage"
    if top and name.endswith(DB_SUFFIXES):
        return "database"
    return None


class Pass:
    """One full pass over a tree. `full` holds the option keys set to full."""

    def __init__(self, full=(), dry_run=False):
        self.full = frozenset(full)
        self.dry_run = dry_run
        self.counts = dict.fromkeys(
            ("seen", "changed", "protected", "private", "kept_denied", "skipped", "errors"), 0
        )
        self.private_paths = []
        self.error_paths = []

    @staticmethod
    def note(paths, fd, name=""):
        """Keep the first few paths for the report."""
        if len(paths) < 20:
            paths.append(os.path.join(os.readlink(f"/proc/self/fd/{fd}"), name).rstrip("/"))

    def run(self, root):
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            self.set_access(fd, info, 7)  # an error on the root itself is the caller's
            self.children(fd, info.st_dev, None, top=True)
        finally:
            os.close(fd)

    def children(self, fd, device, inherited, top=False):
        for name in os.listdir(fd):
            try:
                self.visit(fd, name, device, inherited, top)
            except FileNotFoundError:
                continue  # removed since it was listed
            except OSError as err:
                self.counts["errors"] += 1
                self.note(self.error_paths, fd, f"{name}: {err.strerror}")

    def visit(self, parent, name, device, inherited, top):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        # Look before opening, so devices and pipes are never opened.
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
            self.counts["skipped"] += 1
            return
        fd = os.open(name, flags, dir_fd=parent)
        try:
            info = os.fstat(fd)
            is_dir = stat.S_ISDIR(info.st_mode)
            if info.st_dev != device or not (is_dir or stat.S_ISREG(info.st_mode)):
                self.counts["skipped"] += 1
                return
            self.counts["seen"] += 1
            key = inherited or protected_key(name, top)
            if self.apply(fd, info, is_dir, key) and is_dir:
                self.children(fd, device, key)
        finally:
            os.close(fd)

    def apply(self, fd, info, is_dir, key):
        """Apply the rules to one entry. Returns whether to go into it."""
        if key and key not in self.full:
            self.counts["protected"] += 1
            if info.st_uid == T3_UID:  # a deny does not bind the owner
                self.counts["changed"] += 1
                if not self.dry_run:
                    os.fchown(fd, 0, 0)
            self.set_access(fd, info, 0)
            return True
        if not key:
            if is_denied(read_acl(fd, ACCESS)):  # protected before, under another name
                self.counts["kept_denied"] += 1
                return False
            if not info.st_mode & 0o077:
                self.counts["private"] += 1
                self.note(self.private_paths, fd)
                return False
        self.set_access(fd, info, 7 if is_dir or info.st_mode & 0o111 else 6)
        return True

    def set_access(self, fd, info, perms):
        current = read_acl(fd, ACCESS)
        wanted = with_t3(current or acl_from_mode(info.st_mode), perms)
        names = [ACCESS] if current != wanted else []
        if stat.S_ISDIR(info.st_mode) and read_acl(fd, DEFAULT) != wanted:
            names.append(DEFAULT)
        if names:
            self.counts["changed"] += 1
        if not self.dry_run:
            for name in names:
                write_acl(fd, name, wanted)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root")
    parser.add_argument("--full", action="append", default=[], choices=KEYS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    run = Pass(args.full, args.dry_run)
    start = time.monotonic()
    try:
        run.run(args.root)
    except OSError as err:
        print(f"config-access: cannot set permissions on {args.root}: {err}", file=sys.stderr)
        return 1
    seconds = round(time.monotonic() - start, 3)
    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
    print(json.dumps({**run.counts, "seconds": seconds, **paths}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
````

- [ ] **Step 5: Run the tests**

Run: `tests/run.sh`
Expected: `Ran 15 tests` and `OK`

- [ ] **Step 6: Commit**

```bash
git add .gitignore .hadolint.yaml tests t3-code trial
git commit -m "feat: add file access rules for the t3 user"
```

### Task 2: Trial app

**Files:**
- Create: `trial/config.yaml`, `trial/apparmor.txt`, `trial/report_server.py`, `trial/trial.sh`, `trial/build.sh`
- Modify: `trial/Dockerfile` (replace the whole file)

- [ ] **Step 1: Write the app files**

`trial/config.yaml`:

````yaml
---
name: "T3 Code Trial"
description: "Temporary: checks whether T3 Code can run on this Home Assistant"
version: "0.0.1"
slug: "t3_code_trial"
init: false
arch:
  - aarch64
  - amd64
startup: application
boot: manual
ingress: true
ingress_port: 7680
panel_icon: mdi:test-tube
panel_title: "T3 Code Trial"
panel_admin: true
map:
  - type: homeassistant_config
    read_only: false
    path: /config
````

`trial/Dockerfile`:

````dockerfile
# Trial image only. The real app gets its own Dockerfile.
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9
FROM ${BUILD_FROM}
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git python3 \
    && rm -rf /var/lib/apt/lists/*

ARG T3_VERSION=0.1.18
RUN case "$(uname -m)" in x86_64) a=x64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
    f="t3-${T3_VERSION}-linux-${a}.tar.gz"; cd /tmp || exit 1; \
    for n in "$f" SHA256SUMS; do \
        curl -fsSLO "https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}/$n"; \
    done; \
    grep " $f\$" SHA256SUMS | sha256sum -c -; \
    mkdir /opt/t3; tar -xzf "$f" -C /opt/t3 --strip-components=1; rm "$f" SHA256SUMS; \
    ln -s /opt/t3/t3 /usr/local/bin/t3; t3 --version

ARG CODEX_VERSION=0.180.0
RUN case "$(uname -m)" in \
        x86_64) a=x86_64 s=2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2 ;; \
        aarch64) a=aarch64 s=bb96fb69894e0047233cb116a231cb14048c48245dd3a78cc4133925e5c580d8 ;; \
        *) exit 1 ;; esac; \
    curl -fsSLo /tmp/codex.tgz "https://github.com/openai/codex/releases/download/rust-v${CODEX_VERSION}/codex-package-${a}-unknown-linux-musl.tar.gz"; \
    echo "$s  /tmp/codex.tgz" | sha256sum -c -; \
    mkdir /opt/codex; tar -xzf /tmp/codex.tgz -C /opt/codex; rm /tmp/codex.tgz; \
    ln -s /opt/codex/bin/codex /usr/local/bin/codex; codex --version

ARG CLOUDFLARED_VERSION=2026.12.2
RUN case "$(uname -m)" in \
        x86_64) a=amd64 s=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2 ;; \
        aarch64) a=arm64 s=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947 ;; \
        *) exit 1 ;; esac; \
    curl -fsSLo /usr/local/bin/cloudflared "https://github.com/cloudflare/cloudflared/releases/download/${CLOUDFLARED_VERSION}/cloudflared-linux-${a}"; \
    echo "$s  /usr/local/bin/cloudflared" | sha256sum -c -; \
    chmod 755 /usr/local/bin/cloudflared; cloudflared --version

RUN useradd --uid 1000 --no-create-home --home-dir /data/home --shell /bin/bash t3
COPY config_access.py /usr/lib/t3-app/config_access.py
COPY --chmod=755 trial.sh report_server.py /opt/trial/
CMD ["/opt/trial/trial.sh"]
````

`trial/apparmor.txt` (the `profile` line must stay at the start of its line; Supervisor looks for it there):

````text
#include <tunables/global>

# Docker's default profile, except that mount and pivot_root are allowed so that
# Codex's sandbox (bubblewrap) can build its private file system view.
profile t3_code_trial flags=(attach_disconnected,mediate_deleted) {
  #include <abstractions/base>

  network,
  capability,
  file,
  mount,
  umount,
  pivot_root,

  signal (receive) peer=unconfined,
  signal (receive) peer=runc,
  signal (send,receive) peer=@{profile_name},
  ptrace (trace,tracedby,read,readby) peer=@{profile_name},

  deny @{PROC}/* w,
  deny @{PROC}/sysrq-trigger rwklx,
  deny @{PROC}/kcore rwklx,
  deny /sys/[^f]*/** wklx,
  deny /sys/f[^s]*/** wklx,
  deny /sys/firmware/** rwklx,
  deny /sys/kernel/security/** rwklx,
}
````

`trial/report_server.py`:

````python
"""Show the trial report through ingress, and refuse everyone else."""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED = os.environ.get("TRIAL_ALLOW", "172.30.32.2")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] != ALLOWED:
            self.send_error(403)
            return
        with open("/data/report.txt", "rb") as report:
            body = report.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("0.0.0.0", 7680), Handler).serve_forever()
````

`trial/trial.sh`:

````bash
#!/command/with-contenv bash
# shellcheck shell=bash
# Answer the design's open questions on a real Home Assistant.
# Writes only to /data and /config/t3-trial. The rest of /config is a dry run.
set -uo pipefail

report=/data/report.txt
work=/config/t3-trial
base=/data/t3
access=(python3 -B /usr/lib/t3-app/config_access.py)

# Nothing here needs the Supervisor, so keep its token away from agents.
unset SUPERVISOR_TOKEN HASSIO_TOKEN
rm -f /run/s6/container_environment/{SUPERVISOR,HASSIO}_TOKEN

say() { echo "$*" | tee -a "$report"; }
as_t3() { HOME=/data/home setpriv --reuid 1000 --regid 1000 --clear-groups "$@"; }

# check NAME EXPECTED ACTUAL
check() {
    if [ "$2" = "$3" ]; then say "PASS  $1"; else say "FAIL  $1 (expected '$2', got '$3')"; fi
}

# codex_run MODE SCRIPT: the last line Codex's sandbox prints
codex_run() {
    as_t3 timeout 30 codex sandbox -c "sandbox_mode=\"$1\"" -- sh -c "$2" 2>&1 | tail -n 1
}

start_t3() {
    # exec, so that t3_pid is T3 itself and not a shell around it
    (
        export HOME=/data/home
        exec setpriv --reuid 1000 --regid 1000 --clear-groups \
            t3 serve --host 127.0.0.1 --port 3773 --base-dir "$base" "$work"
    ) >>/data/t3.log 2>&1 &
    t3_pid=$!
    for _ in $(seq 60); do
        curl -fsS -o /dev/null http://127.0.0.1:3773/ 2>/dev/null && return 0
        sleep 1
    done
    return 1
}

: >"$report"
# Start with a fresh folder, but never delete one that this app did not make.
# Reusing it would let links left by an agent redirect the root writes below.
if [ -e "$work" ] && [ ! -e /data/made-work-folder ]; then
    say "FAIL  $work already exists. Move it away and start the app again."
    exit 1
fi
touch /data/made-work-folder
rm -rf "$work"
mkdir -p /data/home "$base" "$work/.storage"
chown t3:t3 /data/home "$base"
python3 -B /opt/trial/report_server.py &

say "== System"
say "arch: $(uname -m), kernel: $(uname -r)"
say "file system of /config: $(stat -f -c %T /config), mode $(stat -c '%a %U' /config)"
say "AppArmor: $(tr -d '\0' </proc/self/attr/current 2>/dev/null || echo none)"

say "== File rules, in $work only"
echo "a: 1" >"$work/configuration.yaml"
echo "pw: x" >"$work/secrets.yaml"
echo "token" >"$work/.storage/auth"
chmod 644 "$work/configuration.yaml" "$work/secrets.yaml" "$work/.storage/auth"
say "apply: $("${access[@]}" "$work" 2>&1)"
cd "$work" || exit 1
check "t3 can edit configuration.yaml" ok "$(as_t3 sh -c 'echo b >>configuration.yaml && echo ok' 2>&1)"
check "t3 cannot read secrets.yaml" denied "$(as_t3 cat secrets.yaml 2>/dev/null || echo denied)"
check "t3 cannot read .storage" denied "$(as_t3 cat .storage/auth 2>/dev/null || echo denied)"

say "== Dry run over all of /config (changes nothing)"
say "first pass:  $("${access[@]}" --dry-run /config 2>&1)"
say "second pass: $("${access[@]}" --dry-run /config 2>&1)"

say "== Codex sandbox"
check "read-only: can read" "a: 1" "$(codex_run read-only 'head -n 1 configuration.yaml')"
check "read-only: cannot write" blocked "$(codex_run read-only 'echo x >>configuration.yaml || echo blocked')"
check "workspace-write: can write" ok "$(codex_run workspace-write 'echo c >>configuration.yaml && echo ok')"
check "workspace-write: no secrets" blocked "$(codex_run workspace-write 'cat secrets.yaml || echo blocked')"
check "full access: no secrets" blocked "$(codex_run danger-full-access 'cat secrets.yaml || echo blocked')"

say "== T3"
if start_t3; then say "PASS  T3 answers"; else say "FAIL  T3 did not start: $(tail -n 3 /data/t3.log)"; fi
check "T3 is not root" 1000 "$(stat -c %u "/proc/$t3_pid")"

say "== T3 Connect"
if [ "${TRIAL_CONNECT:-1}" = 1 ]; then
    echo "Open the sign-in link below within 15 minutes."
    if as_t3 timeout 900 t3 connect link --headless --base-dir "$base"; then
        kill "$t3_pid"
        wait "$t3_pid"
        if start_t3; then say "PASS  T3 restarted after linking"; else say "FAIL  T3 did not restart"; fi
        sleep 20
        say "status: $(as_t3 t3 connect status --base-dir "$base" --json 2>&1)"
    else
        say "FAIL  linking did not finish"
    fi
fi
say "== Done. Leave the app running while you test T3 Connect and the sidebar page."
wait
````

`trial/build.sh` (then `chmod +x trial/build.sh`):

````bash
#!/usr/bin/env bash
# Assemble the trial app folder: trial/build.sh [--apparmor]
# --apparmor adds the custom profile and raises the version, for the second run.
set -euo pipefail
cd "$(dirname "$0")/.."
out=dist/t3_code_trial
rm -rf "$out"
mkdir -p "$out"
cp trial/{config.yaml,Dockerfile,trial.sh,report_server.py} \
    t3-code/rootfs/usr/lib/t3-app/config_access.py "$out/"
if [ "${1:-}" = --apparmor ]; then
    cp trial/apparmor.txt "$out/"
    sed 's/^version: .*/version: "0.0.2"/' trial/config.yaml >"$out/config.yaml"
fi
echo "Built $out"
````

- [ ] **Step 2: Lint and build**

```bash
shellcheck trial/*.sh tests/run.sh
hadolint -c .hadolint.yaml trial/Dockerfile
trial/build.sh
docker build -t local/t3-code-trial dist/t3_code_trial
```

Expected: no lint output, and the build ends without an error.

- [ ] **Step 3: Check the AppArmor profile's syntax**

```bash
docker run --rm -v "$PWD/trial:/t:ro" --entrypoint bash local/t3-code-trial -c '
    apt-get update -qq && apt-get install -yqq --no-install-recommends apparmor >/dev/null 2>&1
    apparmor_parser -QTK /t/apparmor.txt && echo ok'
```

Expected: `ok`

- [ ] **Step 4: Run the trial locally, without T3 Connect**

```bash
docker run -d --name t3trial --security-opt seccomp=unconfined \
    --cap-drop NET_RAW --cap-drop MKNOD --cap-drop AUDIT_WRITE --cap-drop SETFCAP \
    -e TRIAL_CONNECT=0 -v /config -v /data local/t3-code-trial
for _ in $(seq 60); do docker logs t3trial 2>&1 | grep -q '== Done' && break; sleep 1; done
docker logs t3trial 2>&1 | grep -E '^(PASS|FAIL|==)'
docker exec t3trial curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7680/
docker rm -fv t3trial
```

Expected: 10 `PASS` lines, no `FAIL`, and `403` (only the ingress proxy may see the page).

- [ ] **Step 5: Check the restart after linking, with a stand-in for the sign-in**

```bash
stub=$(mktemp -d)/t3
printf '#!/bin/sh\n[ "$1 $2" = "connect link" ] && exit 0\nexec /opt/t3/t3 "$@"\n' >"$stub"
chmod 755 "$stub"
docker run -d --name t3trial --security-opt seccomp=unconfined \
    -v /config -v /data -v "$stub:/usr/local/sbin/t3:ro" local/t3-code-trial
for _ in $(seq 60); do docker logs t3trial 2>&1 | grep -q '== Done' && break; sleep 1; done
docker logs t3trial 2>&1 | sed -n '/== T3 Connect/,$p'
docker rm -fv t3trial
```

Expected: `PASS  T3 restarted after linking`. Mount the stand-in at `/usr/local/sbin`: `/usr/local/bin/t3` is a symlink, and mounting over it replaces the real program.

- [ ] **Step 6: Commit**

```bash
git add trial
git commit -m "feat: add trial app"
```

### Task 3: Run it on the real Home Assistant

**This changes the user's Home Assistant. Get their go-ahead first.** They do steps 1 to 5 unless they give access to do it for them. Tell them this too: the rules are not applied to the real `/config` during the trial, so an agent in the trial app can read any file there that is readable by everyone, usually including `secrets.yaml`. They should run only the command in step 4 and uninstall the app soon after. The build downloads about 450 MB and needs about 4 GB of free disk space (the image alone is 1.8 GB).

- [ ] **Step 1: Make a backup.** Settings > System > Backups > Create backup.

- [ ] **Step 2: Copy the app over.** Run `trial/build.sh`, then copy the folder `dist/t3_code_trial` into Home Assistant's `local_apps` folder, using the Samba or SSH app. Older versions call that folder `addons`.

- [ ] **Step 3: Install and start it.** Settings > Apps > App store > three-dot menu > Check for updates. Open **T3 Code Trial** under "Local apps", install it, start it, and open its log.

- [ ] **Step 4: Link T3 Connect.** Open the sign-in link from the log within 10 minutes. When the log says `== Done`, check that the machine appears in a T3 client and opens. Then start a thread there and send `run: id -u`, if an agent is signed in. It should answer `1000`.

- [ ] **Step 5: Check the sidebar page.** On the app's page, turn on **Add to sidebar** (the wording varies by version). As an admin, "T3 Code Trial" in the sidebar then shows the report. Copy the page's address, sign in as a non-admin user in a private window, and open that address. It must be refused.

- [ ] **Step 6: Collect the report.** Copy the text from the sidebar page.

- [ ] **Step 7: Only if a "Codex sandbox" check failed,** run again with the custom profile: `trial/build.sh --apparmor`, copy the folder over again, choose "Check for updates", and update the app to 0.0.2. The report's AppArmor line should now name the app. Linking is asked again. The first run's link is probably still there, so let it expire; `FAIL  linking did not finish` does not matter in this run. Collect this report too.

### Task 4: Record the results and clean up

**Files:**
- Create: `docs/superpowers/specs/2026-12-29-trial-results.md`
- Modify: `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`

- [ ] **Step 1: Write the results file.** Include both reports (leave out account details, and the file names in `private_paths` and `error_paths`) and one line for each question: do ACLs work on `/config`, does Codex's sandbox start without and with the profile, how long does a pass over `/config` take, did T3 Connect work after the restart, was the non-admin refused.

- [ ] **Step 2: Decide, using this table, and update the spec to match.**

| Result | Decision |
|---|---|
| File rule checks fail | Stop. The design's access method does not work there; go back to brainstorming |
| Sandbox passes without the profile | Option A, with no `apparmor.txt` |
| Sandbox passes only with the profile | Option A, shipping `apparmor.txt` |
| Sandbox fails both times | Option B: Codex switched off by default |
| Second dry run takes over 5 seconds | Lengthen the 60-second interval in the spec to at least 20 times the pass time |
| Many `private` or any `errors` in the dry run | Look at `private_paths` and `error_paths` in the report (the first 20 of each), and ask the user before going on |
| Non-admin was not refused | The page must check the user itself; add that to the spec |

- [ ] **Step 3: Clean up, with the user.** In a T3 client, remove the trial machine from the account. Uninstall the app, then delete `local_apps/t3_code_trial` and `/config/t3-trial`. Nothing else in `/config` was changed.

- [ ] **Step 4: Commit**

```bash
git add docs
git commit -m "docs: record trial results"
```

- [ ] **Step 5: Write the next plan** with superpowers:writing-plans, covering steps 2 to 6 of the spec's order of work.
