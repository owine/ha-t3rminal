# T3rminal Working App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Tasks 1 to 7 were carried out on 2026-12-30.** Reviews then changed parts of the code, mostly the
> file rules, the page's time limits and the user IDs, so the code in this plan is no longer the
> latest. The repository and the design are. Task 8 is still to do.

**Goal:** A T3rminal app that installs on Home Assistant as a local app, runs T3 Code with Claude Code, Codex and `ha-mcp`, keeps secrets from agents, and links T3 Connect from its sidebar page.

**Architecture:** One Debian image with pinned, checksum-verified tools. s6-overlay runs `init` as root, closes the protected files, opens a small Node page that only Home Assistant can reach, and only then starts T3 as an ordinary user. The rules program and `ha-mcp` run beside it. Tests run in the built image, against a stand-in for Supervisor with the real one's address and kind of socket.

**Tech Stack:** Docker, s6-overlay 3 and bashio (from Home Assistant's base image), Bash, Python 3.13 standard library, Node.js 26 without npm packages, uv for `ha-mcp`.

**Spec:** `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`, and what the trial showed in `docs/superpowers/specs/2026-12-29-trial-results.md`.

This is the first of three plans. The second covers automated builds, published images, Renovate and the `base-debian` change in `owine/renovate-config`. The third covers the full page (pairing, "Open T3", the list of root-only files), docs, icon and 1.0.

**Tested:** every file below ran before this plan was written, on arm64 in Docker Desktop, and the image also builds and starts its programs on amd64. Two independent reviews then found ways around the file rules and the page; they are closed, and tests repeat them. Ten deliberate breakages, such as leaving the token in place, each made a test fail. Not tested, because only a real Home Assistant can: `apparmor.txt` with this image, a finished T3 Connect sign-in from the page, and threads with signed-in agents. Task 8 covers those.

---

## Where this differs from the design

Task 7 brings the design up to date.

- **The page runs as root, not as `t3`.** Home Assistant shows the page as a part of itself, so whoever serves it can act as the administrator who looks at it. As `t3`, an agent could stop the page and serve its own on that port; this worked in a test. Now root holds the port before T3 starts, drops every connection that is not Home Assistant's before reading it, and runs `t3` commands as `t3`. If the port is ever taken, the app stops.
- **`ha-mcp` gets the token but not Supervisor's socket.** Only root may open the socket, and `ha-mcp` would prefer it and fail. `supervisor_api_tcp: true` keeps the token coming. Supervisor plans to retire that route, so this needs another look when `ha-mcp` or Supervisor offers one that works without root.
- **`t3 serve` prints a pairing code at every start.** It would land in the app log, and it gives full control. `log-filter` passes only T3's own log records.
- **The first pass is its own service, `first-pass`.** s6 can then refuse to start T3 when it fails, while `config-access` can restart freely later. `/share` gets its pass from `share-access`, so a large `/share` does not delay T3.
- **Changes at the top of `/config` trigger a look at the changed entry, not a full pass.** It is as strict, and cheap enough to do at once: a replaced `secrets.yaml` was closed in about 1 ms. If watching is not possible, the passes every minute go on.
- **`t3` waits for `ha-mcp`**, up to a minute. T3 continues its threads at start, and an agent that finds `ha-mcp` not answering goes without its tools.
- **Left for the third plan, with the parts that use them:** the `external_url` option and the host's LAN address.

## Files

| File | Responsibility |
|---|---|
| `repository.yaml` | Makes the repository an app repository |
| `t3rminal/config.yaml`, `t3rminal/translations/en.yaml` | What Home Assistant knows about the app, its options and their help |
| `t3rminal/apparmor.txt` | Done, passed the trial |
| `t3rminal/Dockerfile`, `t3rminal/ha-mcp/` | The image; the locked `ha-mcp` |
| `rootfs/etc/t3code/policy.json` | T3's policy |
| `rootfs/etc/s6-overlay/` | The services and their order. `t3` waits until the page listens |
| `rootfs/usr/lib/t3-app/init` | Everything that needs root or the token |
| `…/first-pass`, `…/share-access`, `…/config_access.py` | File rules |
| `…/register_ha_mcp.py` | Adds or removes `ha-mcp` in T3's settings |
| `…/log-filter` | Keeps pairing codes and noise out of the log |
| `…/page/t3.mjs`, `…/page/server.mjs` | The page's logic; its web server and who may use it |
| `…/page/index.html`, `page.css`, `page.js` | The page itself |
| `tests/run.sh`, `tests/test_*.py`, `tests/page.test.mjs` | Unit tests, about 5 s |
| `tests/container.sh`, `tests/stub_supervisor.py` | The whole app in containers, about 30 s |
| `tests/lint.sh`, `ruff.toml`, `.yamllint.yml` | Linters |

`rootfs` is `t3rminal/rootfs`, and `…` is `rootfs/usr/lib/t3-app`. While running, services share files in `/run/t3-app`, which only root can write:

| File | Written by | Read by |
|---|---|---|
| `access-args` | `init`: a `--full=…` line per opened option | `first-pass`, `share-access`, `config-access` |
| `t3-host` | `init`: address T3 listens on | `t3` |
| `ha-mcp` | `init`: `on` or `off` | `ha-mcp`, `t3` |
| `supervisor-token` (root only) | `init` | `ha-mcp` |
| `t3-started` | `t3` | `t3`, to wait for `ha-mcp` only once |
| `rules.json` | `config-access`, after each full pass | `page` |

Work on a branch: `git switch -c feat/working-app`. Commits are signed through 1Password, which may ask the user to approve. **Do not push, open a pull request, or touch the user's Home Assistant without asking.** The repository is public: no email address, no file names from the user's configuration, no network details.

---

### Task 1: The image

**Files:**
- Create: `t3rminal/Dockerfile`, `t3rminal/ha-mcp/pyproject.toml`, `t3rminal/ha-mcp/uv.lock`, `t3rminal/rootfs/etc/t3code/policy.json`

- [ ] **Step 1: Lock `ha-mcp`**

`t3rminal/ha-mcp/pyproject.toml`:

```toml
[project]
name = "t3rminal-ha-mcp"
version = "0.1.0"
requires-python = "==3.14.*"
dependencies = [
    "ha-mcp==10.0.0",
]
```

```bash
(cd t3rminal/ha-mcp && uv lock)
```

Expected: `Resolved 76 packages`, or a number close to it, and a new `uv.lock`.

- [ ] **Step 2: Write T3's policy**

Self-updates are off, because the image pins T3. New threads ask before they act, unless the user changes that.

`t3rminal/rootfs/etc/t3code/policy.json`:

```json
{
  "schemaVersion": 1,
  "organization": "T3rminal (unofficial Home Assistant app)",
  "supportUrl": "https://github.com/owine/ha-t3rminal",
  "settings": {
    "defaultRuntimeMode": { "value": "approval-required", "locked": false }
  },
  "limits": {
    "updates": { "mode": "off" }
  }
}
```

- [ ] **Step 3: Write the Dockerfile**

Points that are easy to undo by accident: Node 26 does not start without `libatomic1`, which slim Debian lacks. `hamcp` has a fixed user ID, because its files in `/data` must still belong to it after an update. The build runs `t3 policy check`, because T3 refuses to start with a policy it cannot read. `--no-same-owner` matters too: some archives name user 1001 as the owner, who is `hamcp` here and could then replace the `node` that root runs. The build fails if any file in the image belongs to `t3` or `hamcp`.

`t3rminal/Dockerfile`:

```dockerfile
# Debian, not Alpine: T3's Linux build needs glibc.
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9

# Each download gets its own stage, so they build in parallel and raising one
# version leaves the others cached. Every download is checked before it is used.
FROM ${BUILD_FROM} AS fetch
SHELL ["/bin/bash", "-euxo", "pipefail", "-c"]
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl jq libatomic1 xz-utils \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp

FROM fetch AS t3
ARG T3_VERSION=0.1.18
RUN case "$(uname -m)" in x86_64) a=x64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
    f="t3-${T3_VERSION}-linux-${a}.tar.gz"; \
    url="https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}"; \
    curl -fsSLO "$url/$f"; curl -fsSLO "$url/SHA256SUMS"; \
    grep " $f\$" SHA256SUMS | sha256sum -c -; \
    mkdir /opt/t3; tar --no-same-owner -xzf "$f" -C /opt/t3 --strip-components=1; /opt/t3/t3 --version

FROM fetch AS claude
ARG CLAUDE_VERSION=2.1.352
RUN case "$(uname -m)" in x86_64) p=linux-x64 ;; aarch64) p=linux-arm64 ;; *) exit 1 ;; esac; \
    url="https://storage.googleapis.com/claude-code-dist-86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases/${CLAUDE_VERSION}"; \
    sha=$(curl -fsSL "$url/manifest.json" | jq -er ".platforms[\"$p\"].checksum"); \
    curl -fsSLo /usr/local/bin/claude "$url/$p/claude"; \
    echo "$sha  /usr/local/bin/claude" | sha256sum -c -; \
    chmod 755 /usr/local/bin/claude; claude --version

FROM fetch AS codex
ARG CODEX_VERSION=0.180.0
RUN case "$(uname -m)" in \
        x86_64) a=x86_64 s=2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2 ;; \
        aarch64) a=aarch64 s=bb96fb69894e0047233cb116a231cb14048c48245dd3a78cc4133925e5c580d8 ;; \
        *) exit 1 ;; esac; \
    curl -fsSLo codex.tgz "https://github.com/openai/codex/releases/download/rust-v${CODEX_VERSION}/codex-package-${a}-unknown-linux-musl.tar.gz"; \
    echo "$s  codex.tgz" | sha256sum -c -; \
    mkdir /opt/codex; tar --no-same-owner -xzf codex.tgz -C /opt/codex; /opt/codex/bin/codex --version

# T3 Connect needs cloudflared on PATH.
FROM fetch AS cloudflared
ARG CLOUDFLARED_VERSION=2026.12.2
RUN case "$(uname -m)" in \
        x86_64) a=amd64 s=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2 ;; \
        aarch64) a=arm64 s=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947 ;; \
        *) exit 1 ;; esac; \
    curl -fsSLo /usr/local/bin/cloudflared "https://github.com/cloudflare/cloudflared/releases/download/${CLOUDFLARED_VERSION}/cloudflared-linux-${a}"; \
    echo "$s  /usr/local/bin/cloudflared" | sha256sum -c -; \
    chmod 755 /usr/local/bin/cloudflared; cloudflared --version

FROM fetch AS gh
ARG GH_CLI_VERSION=2.108.0
RUN case "$(uname -m)" in x86_64) a=amd64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
    f="gh_${GH_CLI_VERSION}_linux_${a}.tar.gz"; \
    url="https://github.com/cli/cli/releases/download/v${GH_CLI_VERSION}"; \
    curl -fsSLO "$url/$f"; curl -fsSLO "$url/gh_${GH_CLI_VERSION}_checksums.txt"; \
    grep " $f\$" "gh_${GH_CLI_VERSION}_checksums.txt" | sha256sum -c -; \
    tar --no-same-owner -xzf "$f" -C /usr/local/bin --strip-components=2 "${f%.tar.gz}/bin/gh"; gh --version

FROM fetch AS node
ARG NODE_VERSION=26.15.1
RUN case "$(uname -m)" in x86_64) a=x64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
    f="node-v${NODE_VERSION}-linux-${a}.tar.xz"; url="https://nodejs.org/dist/v${NODE_VERSION}"; \
    curl -fsSLO "$url/$f"; curl -fsSLO "$url/SHASUMS256.txt"; \
    grep " $f\$" SHASUMS256.txt | sha256sum -c -; \
    mkdir /opt/node; tar --no-same-owner -xJf "$f" -C /opt/node --strip-components=1; \
    rm -rf /opt/node/{include,share,CHANGELOG.md}; /opt/node/bin/node --version

FROM fetch AS uv
ARG UV_VERSION=0.14.0
RUN f="uv-$(uname -m)-unknown-linux-gnu.tar.gz"; \
    url="https://github.com/astral-sh/uv/releases/download/${UV_VERSION}"; \
    curl -fsSLO "$url/$f"; curl -fsSLO "$url/$f.sha256"; sha256sum -c "$f.sha256"; \
    tar --no-same-owner -xzf "$f" -C /usr/local/bin --strip-components=1; uv --version

# ha-mcp needs Python 3.14 and trixie has 3.13, so uv brings its own.
FROM uv AS ha-mcp
ENV UV_PYTHON_INSTALL_DIR=/opt/ha-mcp/python UV_PYTHON_PREFERENCE=only-managed UV_LINK_MODE=copy
COPY ha-mcp/ /opt/ha-mcp/
WORKDIR /opt/ha-mcp
RUN uv sync --locked --no-dev --no-editable --no-cache; .venv/bin/python --version

FROM ${BUILD_FROM}
SHELL ["/bin/bash", "-euxo", "pipefail", "-c"]
LABEL \
    io.hass.type="app" \
    org.opencontainers.image.title="T3rminal (unofficial)" \
    org.opencontainers.image.description="Unofficial Home Assistant app that runs a T3 Code server" \
    org.opencontainers.image.source="https://github.com/owine/ha-t3rminal" \
    org.opencontainers.image.licenses="MIT"

# Debian packages are not pinned, because Debian removes old versions. A value
# unique to each release makes this layer install current ones.
ARG APT_REFRESH=""
RUN echo "apt refresh: ${APT_REFRESH:-none}"; \
    apt-get update; apt-get upgrade -y; \
    apt-get install -y --no-install-recommends \
        ca-certificates curl git jq less libatomic1 openssh-client procps python3 ripgrep unzip; \
    rm -rf /var/lib/apt/lists/*

COPY --from=t3 /opt/t3 /opt/t3
COPY --from=codex /opt/codex /opt/codex
COPY --from=node /opt/node /opt/node
COPY --from=ha-mcp /opt/ha-mcp /opt/ha-mcp
COPY --from=claude /usr/local/bin/claude /usr/local/bin/
COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/
COPY --from=gh /usr/local/bin/gh /usr/local/bin/
COPY --from=uv /usr/local/bin/uv /usr/local/bin/uvx /usr/local/bin/
RUN ln -s /opt/t3/t3 /opt/codex/bin/codex /opt/node/bin/{node,npm,npx} /usr/local/bin/; \
    useradd --uid 1000 --no-create-home --home-dir /data/home --shell /bin/bash t3; \
    useradd --uid 1001 --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp; \
    # Archives name their maker's user ID, which can be one of these two.
    test -z "$(find / -xdev \( -uid 1000 -o -uid 1001 \) -print -quit)"

COPY rootfs/ /
# So Git works in /config, which belongs to root, and T3 has a name for this
# machine other than the container's.
RUN git config --system --add safe.directory /config; \
    echo 'PRETTY_HOSTNAME="Home Assistant"' >/etc/machine-info; \
    t3 policy check /etc/t3code/policy.json
```

- [ ] **Step 4: Build it and look at the versions**

```bash
docker build -t t3rminal:test t3rminal
docker run --rm --entrypoint bash t3rminal:test -c '
    t3 --version; codex --version; claude --version; node --version
    cloudflared --version; gh --version | head -n 1; uv --version; id t3; id hamcp'
```

Expected: T3 0.1.18, Codex 0.180.0, Claude Code 2.1.352, Node v26.15.1, cloudflared 2026.12.2, gh 2.108.0, uv 0.14.0, `uid=1000(t3)`, `uid=1001(hamcp)`.

- [ ] **Step 5: Commit**

```bash
git add t3rminal && git commit -m "feat: add the app's image"
```

### Task 2: File rules that keep running

`config_access.py` makes one pass. This adds `--watch`: a full pass every minute, and at once the entries directly inside `/config` that changed. Python has no inotify in its standard library, so it calls the C library through `ctypes`.

It also closes three ways an agent could get around the rules: a protected file with no room left for an ACL, one held open with a lease, and a folder so deep that the program ran out of stack. A pass now fails if it could not close a protected entry, which keeps T3 from starting, and names the entry.

**Files:**
- Modify: `tests/run.sh`, `tests/test_config_access.py`, `t3rminal/rootfs/usr/lib/t3-app/config_access.py`

- [ ] **Step 1: Run tests in the app's image**

Later tasks add their own `suite` line. Replace `tests/run.sh`:

```bash
#!/usr/bin/env bash
# Unit tests, in the app's image but with the working copy's programs.
# -v shows the whole output of tests that passed, too.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
docker build -q -t t3rminal:test t3rminal >/dev/null || exit 1
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT

# suite NAME COMMAND...: as root, because the rules need it
suite() {
    local name=$1 result=PASS
    shift
    docker run --rm -v /work \
        -v "$PWD/t3rminal/rootfs/usr/lib/t3-app:/usr/lib/t3-app:ro" -v "$PWD/tests:/tests:ro" \
        --entrypoint /usr/bin/env t3rminal:test "$@" >"$logs/$name" 2>&1 || result=FAIL
    echo "$result" >"$logs/$name.result"
}

# Side by side, because none depends on another.
suite rules python3 -B /tests/test_config_access.py &
wait

status=0
for file in "$logs"/*.result; do
    result=$(cat "$file")
    log=${file%.result}
    echo "== $result ${log##*/}"
    if [ "$result" = PASS ] && [ "${1:-}" != -v ]; then
        grep -E '^Ran |^ℹ (tests|pass) ' "$log"
    else
        cat "$log"
    fi
    [ "$result" = PASS ] || status=1
done
exit $status
```

- [ ] **Step 2: Write the failing tests**

Save this as `/tmp/tests.diff` and run `git apply /tmp/tests.diff`:

```diff
diff --git a/tests/test_config_access.py b/tests/test_config_access.py
index 8c58763..51d09af 100644
--- a/tests/test_config_access.py
+++ b/tests/test_config_access.py
@@ -1,11 +1,13 @@
 """Rules tests. They need root and a file system with ACLs: run tests/run.sh."""
 
+import json
 import os
 import shutil
 import stat
 import subprocess
 import sys
 import tempfile
+import time
 import unittest
 from pathlib import Path
 
@@ -15,7 +17,7 @@ import config_access  # noqa: E402
 T3 = {"user": 1000, "group": 1000, "extra_groups": []}
 
 
-class Rules(unittest.TestCase):
+class Tree(unittest.TestCase):
     def setUp(self):
         self.root = Path(tempfile.mkdtemp(dir="/work"))
         self.addCleanup(shutil.rmtree, self.root)
@@ -53,6 +55,27 @@ class Rules(unittest.TestCase):
     def assert_t3_cannot(self, script):
         self.assertFalse(self.t3(script)[0], script)
 
+    def replace_with_files_without_room_for_an_acl(self):
+        """As t3: secrets.yaml and .storage, full of other extended attributes."""
+        self.apply()
+        self.assert_t3_can(
+            "rm secrets.yaml && echo mine > secrets.yaml && mv .storage old && mkdir .storage"
+        )
+        fill = (
+            "import os\nfor name in ('secrets.yaml', '.storage'):\n"
+            "    for kind in ('access', 'default'):\n"
+            "        try: os.removexattr(name, 'system.posix_acl_' + kind)\n"
+            "        except OSError: pass\n"
+            "    os.chmod(name, 0o777)\n"
+            "    for size in (1000, 100, 10, 1):\n"
+            "        try:\n"
+            "            for i in range(99): os.setxattr(name, f'user.{size}.{i}', b'x' * size)\n"
+            "        except OSError: pass\n"
+        )
+        subprocess.run([sys.executable, "-c", fill], cwd=self.root, check=True, **T3)
+
+
+class Rules(Tree):
     def test_ordinary_files_are_editable(self):
         self.assert_t3_cannot("echo b >> configuration.yaml")
         self.apply()
@@ -147,6 +170,54 @@ class Rules(unittest.TestCase):
         os.mkfifo(self.root / "pipe")
         self.assertEqual(self.apply()["skipped"], 1)
 
+    def test_a_file_that_cannot_take_an_acl_is_closed_anyway(self):
+        self.replace_with_files_without_room_for_an_acl()
+        self.apply()
+        self.write("tmp", "new\n").rename(self.root / ".storage/new")
+        self.assert_t3_cannot("cat secrets.yaml")
+        self.assert_t3_cannot("cat .storage/new")
+
+    def test_a_file_held_open_with_a_lease_is_closed_anyway(self):
+        self.apply()
+        self.assert_t3_can("rm secrets.yaml && echo mine > secrets.yaml")
+        hold = (
+            "import fcntl, os, signal, time\nsignal.signal(signal.SIGIO, signal.SIG_IGN)\n"
+            "fd = os.open('secrets.yaml', os.O_RDWR)\n"
+            "fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)\nprint(flush=True)\ntime.sleep(60)"
+        )
+        holder = subprocess.Popen(
+            [sys.executable, "-c", hold], cwd=self.root, stdout=subprocess.PIPE, **T3
+        )
+        self.addCleanup(holder.communicate)
+        self.addCleanup(holder.kill)
+        holder.stdout.readline()
+        run = config_access.Pass()
+        run.run(self.root)
+        self.assertEqual(run.counts["exposed"], 1)  # the first pass must not call this fine
+        info = (self.root / "secrets.yaml").stat()
+        self.assertEqual((info.st_uid, stat.S_IMODE(info.st_mode)), (0, 0o600))
+
+    def test_very_deep_folders_do_not_stop_the_rules(self):
+        self.apply()
+        self.assert_t3_can("for i in $(seq 1200); do mkdir d && cd -P d || exit 1; done")
+        self.write("tmp", "new\n").rename(self.root / "secrets.yaml")
+        run = config_access.Pass()
+        run.run(self.root)
+        self.assertEqual((run.counts["errors"], run.counts["exposed"]), (1, 0))
+        self.assert_t3_cannot("cat secrets.yaml")
+
+    def test_a_protected_file_in_a_very_deep_folder_does_not_stop_the_app(self):
+        self.apply()
+        self.assert_t3_can(
+            "n=$(printf %0200d 0); for i in $(seq 201); do"
+            " mkdir $n && cd -P $n && echo a > secrets.yaml || exit 1; done"
+        )
+        run = config_access.Pass()
+        run.run(self.root)
+        self.assertEqual((run.counts["errors"], run.counts["exposed"]), (1, 0))
+        self.assertIn("too many folders", run.error_paths[0])
+        self.assertEqual(run.counts["protected"], 6 + 200)
+
     def test_second_pass_changes_nothing(self):
         self.assertGreater(self.apply()["changed"], 0)
         self.assertEqual(self.apply()["changed"], 0)
@@ -155,6 +226,72 @@ class Rules(unittest.TestCase):
         self.assertGreater(self.apply(dry_run=True)["changed"], 0)
         self.assert_t3_cannot("echo b >> configuration.yaml")
 
+    def test_only_named_entries(self):
+        self.apply()
+        for name in ("secrets.yaml", "home-assistant_v2.db"):
+            self.write("tmp", "new\n").rename(self.root / name)
+        config_access.Pass().run(self.root, ["secrets.yaml", "gone"])
+        self.assert_t3_cannot("cat secrets.yaml")
+        self.assert_t3_can("cat home-assistant_v2.db")
+
+
+class Watch(Tree):
+    """The program that keeps running."""
+
+    def setUp(self):
+        super().setUp()
+        self.state = Path(tempfile.mkdtemp(dir="/work")) / "rules.json"
+        self.addCleanup(shutil.rmtree, self.state.parent)
+
+    def watch(self):
+        program = subprocess.Popen(
+            [sys.executable, config_access.__file__, self.root, "--watch", self.state]
+        )
+        self.addCleanup(program.wait)
+        self.addCleanup(program.terminate)
+        self.eventually(self.state.exists)
+        return program
+
+    def eventually(self, check):
+        deadline = time.monotonic() + 5
+        while not check():
+            self.assertLess(time.monotonic(), deadline, "did not happen")
+            time.sleep(0.01)
+
+    def test_replaced_files_at_the_top_are_handled_at_once(self):
+        self.watch()
+        for name in ("secrets.yaml", "home-assistant_v2.db"):
+            self.write("tmp", "new\n").rename(self.root / name)
+            self.eventually(lambda name=name: not self.t3(f"cat {name}")[0])
+        self.write("tmp", "new\n").rename(self.root / "configuration.yaml")
+        self.eventually(lambda: self.t3("echo b >> configuration.yaml")[0])
+
+    def test_a_new_folder_is_handled_with_its_contents(self):
+        self.watch()
+        outside = Path(tempfile.mkdtemp(dir="/work"))
+        (outside / "secrets.yaml").write_text("pw\n")
+        outside.chmod(0o755)
+        outside.rename(self.root / "restored")
+        self.eventually(lambda: not self.t3("cat restored/secrets.yaml")[0])
+
+    def test_a_file_without_room_for_an_acl_does_not_keep_it_busy(self):
+        self.replace_with_files_without_room_for_an_acl()
+        stat_file = Path(f"/proc/{self.watch().pid}/stat")
+        time.sleep(0.5)
+
+        def ticks():  # processor time used, in hundredths of a second
+            return sum(map(int, stat_file.read_text().rsplit(") ", 1)[1].split()[11:13]))
+
+        before = ticks()
+        time.sleep(1)
+        self.assertLess(ticks() - before, 20)
+
+    def test_state_says_when_the_last_pass_was(self):
+        self.watch()
+        state = json.loads(self.state.read_text())
+        self.assertLess(time.time() - state["at"], 5)
+        self.assertEqual(state["errors"], 0)
+
 
 if __name__ == "__main__":
     unittest.main()
```

- [ ] **Step 3: Run them to see them fail**

Run: `tests/run.sh`
Expected: `FAIL rules`, `Ran 24 tests`, 9 of them failing: `test_only_named_entries`, the four `Watch` tests (`unrecognized arguments: --watch`), the two for very deep folders, and the ones for a lease and a missing ACL.

- [ ] **Step 4: Add the watching**

Save this as `/tmp/rules.diff` and run `git apply /tmp/rules.diff`:

```diff
diff --git a/t3rminal/rootfs/usr/lib/t3-app/config_access.py b/t3rminal/rootfs/usr/lib/t3-app/config_access.py
index c229f70..db2dcca 100644
--- a/t3rminal/rootfs/usr/lib/t3-app/config_access.py
+++ b/t3rminal/rootfs/usr/lib/t3-app/config_access.py
@@ -5,9 +5,11 @@ its parent with O_NOFOLLOW and changed through that open file, never by path.
 """
 
 import argparse
+import ctypes
 import errno
 import json
 import os
+import select
 import stat
 import struct
 import sys
@@ -23,6 +25,13 @@ NO_ID = 0xFFFFFFFF
 VERSION = struct.pack("<I", 2)
 ENTRY = struct.Struct("<HHI")
 
+# From sys/inotify.h: what gives an entry new permissions or a new name.
+IN_ATTRIB, IN_MOVED_TO, IN_CREATE, IN_Q_OVERFLOW = 0x4, 0x80, 0x100, 0x4000
+EVENT = struct.Struct("iIII")
+FULL_PASS_SECONDS = 60
+# Without a limit, an agent could stop this program with a very deep folder.
+MAX_DEPTH = 200
+
 DB_SUFFIXES = (".db", ".db-wal", ".db-shm")
 KEYS = ("secrets", "storage", "database")
 
@@ -91,43 +100,81 @@ class Pass:
         self.full = frozenset(full)
         self.dry_run = dry_run
         self.counts = dict.fromkeys(
-            ("seen", "changed", "protected", "private", "kept_denied", "skipped", "errors"), 0
+            ("seen", "changed", "protected", "private", "kept_denied", "skipped")
+            + ("errors", "exposed"),
+            0,
         )
         self.private_paths = []
         self.error_paths = []
+        self.exposed_paths = []
 
     @staticmethod
     def note(paths, fd, name=""):
-        """Keep the first few paths for the report."""
-        if len(paths) < 20:
-            paths.append(os.path.join(os.readlink(f"/proc/self/fd/{fd}"), name).rstrip("/"))
+        """Keep the first few paths for the report, or the ends of long ones."""
+        if len(paths) >= 20:
+            return
+        try:
+            path = os.path.join(os.readlink(f"/proc/self/fd/{fd}"), name).rstrip("/")
+        except OSError:  # longer than the system can say
+            path = f"(a very long path)/{name}"
+        paths.append(path if len(path) <= 300 else f"...{path[-300:]}")
 
-    def run(self, root):
+    def run(self, root, names=None):
+        """Go over the whole tree, or only over these entries directly inside it."""
         fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
         try:
             info = os.fstat(fd)
             self.set_access(fd, info, 7)  # an error on the root itself is the caller's
-            self.children(fd, info.st_dev, None, top=True)
+            self.children(fd, info.st_dev, None, names=names)
         finally:
             os.close(fd)
 
-    def children(self, fd, device, inherited, top=False):
-        for name in os.listdir(fd):
+    def children(self, fd, device, inherited, depth=0, names=None):
+        for name in os.listdir(fd) if names is None else names:
             try:
-                self.visit(fd, name, device, inherited, top)
+                self.visit(fd, name, device, inherited, depth)
             except FileNotFoundError:
                 continue  # removed since it was listed
             except OSError as err:
                 self.counts["errors"] += 1
+                if not inherited and self.is_closed(protected_key(name, depth == 0)):
+                    self.counts["exposed"] += 1
+                    self.note(self.exposed_paths, fd, name)
                 self.note(self.error_paths, fd, f"{name}: {err.strerror}")
 
-    def visit(self, parent, name, device, inherited, top):
+    def is_closed(self, key):
+        """Whether the option for this key says that t3 stays out."""
+        return bool(key) and key not in self.full
+
+    def take(self, parent, name):
+        """Take a protected entry from t3: a deny does not bind its owner.
+
+        t3 can make the entry refuse to be opened, or an ACL to fit in it, so
+        this uses a handle that needs no opening, and closes the mode as well.
+        """
+        self.counts["changed"] += 1
+        if self.dry_run:
+            return
+        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
+        try:
+            info = os.fstat(fd)
+            if not stat.S_ISLNK(info.st_mode):
+                mode = 0o700 if stat.S_ISDIR(info.st_mode) else 0o600
+                os.chown(f"/proc/self/fd/{fd}", 0, 0)
+                os.chmod(f"/proc/self/fd/{fd}", mode)
+        finally:
+            os.close(fd)
+
+    def visit(self, parent, name, device, inherited, depth):
         flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
         # Look before opening, so devices and pipes are never opened.
         before = os.stat(name, dir_fd=parent, follow_symlinks=False)
         if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
             self.counts["skipped"] += 1
             return
+        key = inherited or protected_key(name, depth == 0)
+        if self.is_closed(key) and before.st_uid == T3_UID:
+            self.take(parent, name)
         fd = os.open(name, flags, dir_fd=parent)
         try:
             info = os.fstat(fd)
@@ -136,21 +183,25 @@ class Pass:
                 self.counts["skipped"] += 1
                 return
             self.counts["seen"] += 1
-            key = inherited or protected_key(name, top)
             if self.apply(fd, info, is_dir, key) and is_dir:
-                self.children(fd, device, key)
+                if depth < MAX_DEPTH:
+                    self.children(fd, device, key, depth + 1)
+                else:
+                    self.counts["errors"] += 1
+                    self.note(self.error_paths, fd, ": too many folders inside each other")
         finally:
             os.close(fd)
 
     def apply(self, fd, info, is_dir, key):
         """Apply the rules to one entry. Returns whether to go into it."""
-        if key and key not in self.full:
+        if self.is_closed(key):
             self.counts["protected"] += 1
-            if info.st_uid == T3_UID:  # a deny does not bind the owner
-                self.counts["changed"] += 1
-                if not self.dry_run:
-                    os.fchown(fd, 0, 0)
-            self.set_access(fd, info, 0)
+            try:
+                self.set_access(fd, info, 0)
+            except OSError:  # no room for an ACL: only root, then
+                mode = 0o700 if is_dir else 0o600
+                if stat.S_IMODE(info.st_mode) != mode:  # each change wakes the watcher
+                    os.fchmod(fd, mode)
             return True
         if not key:
             if is_denied(read_acl(fd, ACCESS)):  # protected before, under another name
@@ -176,12 +227,83 @@ class Pass:
                 write_acl(fd, name, wanted)
 
 
+class Changes:
+    """Names of the entries directly inside a folder that changed."""
+
+    def __init__(self, root):
+        libc = ctypes.CDLL(None, use_errno=True)
+        self.fd = libc.inotify_init1(os.O_CLOEXEC)
+        mask = IN_ATTRIB | IN_MOVED_TO | IN_CREATE
+        if self.fd < 0 or libc.inotify_add_watch(self.fd, os.fsencode(root), mask) < 0:
+            raise OSError(ctypes.get_errno(), "cannot watch for changes")
+
+    def wait(self, seconds):
+        """Changed names, an empty set after `seconds`, or None if some were lost."""
+        if not select.select([self.fd], [], [], seconds)[0]:
+            return set()
+        data, offset, names = os.read(self.fd, 65536), 0, set()
+        while offset < len(data):
+            _, mask, _, length = EVENT.unpack_from(data, offset)
+            offset += EVENT.size
+            if mask & IN_Q_OVERFLOW:
+                return None
+            names.add(os.fsdecode(data[offset : offset + length].rstrip(b"\0")))
+            offset += length
+        return names - {""}
+
+
+def report(run, seconds):
+    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
+    return {**run.counts, "seconds": round(seconds, 3), **paths}
+
+
+def watch(root, full, state):
+    """Full passes for ever, and changed entries directly inside root at once.
+
+    After each full pass that worked, its report goes to the file `state`.
+    """
+    try:
+        wait = Changes(root).wait
+    except OSError as err:
+        print(f"config-access: only looking every minute: {err}", file=sys.stderr, flush=True)
+        wait = time.sleep
+    last_problem = None
+    while True:
+        start = time.monotonic()
+        problem = None
+        try:
+            run = Pass(full)
+            run.run(root)
+            with open(f"{state}.new", "w") as file:
+                json.dump({"at": time.time(), **report(run, time.monotonic() - start)}, file)
+            os.replace(f"{state}.new", state)
+            if run.error_paths:
+                problem = f"cannot set permissions on {', '.join(run.error_paths)}"
+        except OSError as err:
+            problem = f"cannot set permissions on {root}: {err}"
+        if problem and problem != last_problem:
+            print(f"config-access: {problem}", file=sys.stderr, flush=True)
+        last_problem = problem
+        while (left := start + FULL_PASS_SECONDS - time.monotonic()) > 0:
+            names = wait(left)
+            if names is None:  # some were lost, or this was only a pause
+                break
+            if names:
+                try:
+                    Pass(full).run(root, names)
+                except OSError:
+                    break  # the full pass reports it
+
+
 def main(argv=None):
     parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
     parser.add_argument("root")
     parser.add_argument("--full", action="append", default=[], choices=KEYS)
     parser.add_argument("--dry-run", action="store_true")
+    parser.add_argument("--watch", metavar="STATE", help="keep running; report to this file")
     args = parser.parse_args(argv)
+    if args.watch:
+        watch(args.root, args.full, args.watch)
     run = Pass(args.full, args.dry_run)
     start = time.monotonic()
     try:
@@ -189,10 +311,15 @@ def main(argv=None):
     except OSError as err:
         print(f"config-access: cannot set permissions on {args.root}: {err}", file=sys.stderr)
         return 1
-    seconds = round(time.monotonic() - start, 3)
-    paths = {"private_paths": run.private_paths, "error_paths": run.error_paths}
-    print(json.dumps({**run.counts, "seconds": seconds, **paths}))
-    return 0
+    print(json.dumps(report(run, time.monotonic() - start)))
+    if not run.exposed_paths:
+        return 0
+    print(
+        f"config-access: agents could read {run.exposed_paths[0]}, and this app cannot"
+        " change that. Move or delete it, then start the app again.",
+        file=sys.stderr,
+    )
+    return 1
 
 
 if __name__ == "__main__":
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `tests/run.sh`
Expected: `PASS rules`, `Ran 24 tests`.

- [ ] **Step 6: Commit**

```bash
git add tests t3rminal && git commit -m "feat: keep applying the file rules while the app runs"
```

### Task 3: Register `ha-mcp` with T3

It changes only this app's own entry, which it recognises by its URL, in both shapes T3 uses. A user who switches the entry off or renames it in T3 keeps that. A file that is not valid stays as it is.

**Files:**
- Create: `tests/test_register_ha_mcp.py`, `t3rminal/rootfs/usr/lib/t3-app/register_ha_mcp.py`
- Modify: `tests/run.sh`

- [ ] **Step 1: Write the failing tests**

`tests/test_register_ha_mcp.py`:

```python
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROGRAM = "/usr/lib/t3-app/register_ha_mcp.py"
OURS = {"url": "http://127.0.0.1:7682/mcp"}
# The shape T3 gives our entry when it saves the file.
OURS_SAVED = {"enabled": False, "transport": {"type": "http", "headers": [], **OURS}}
OTHER = {"url": "https://example.com/mcp"}


class Register(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "userdata/settings.json"

    def register(self, state, text=None):
        """Run the program on this file; returns its MCP servers afterwards."""
        if text is not None:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(text if isinstance(text, str) else json.dumps(text))
        self.output = subprocess.run(
            [sys.executable, "-I", PROGRAM, state, self.path],
            check=True, capture_output=True, text=True,
        )
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text()).get("mcpServers")

    def test_first_start(self):
        self.assertEqual(self.register("on"), {"ha-mcp": OURS})
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(os.listdir(self.path.parent), ["settings.json"])

    def test_first_start_when_off(self):
        self.assertIsNone(self.register("off"))

    def test_other_settings_are_kept(self):
        self.register("on", {"environmentName": "Home", "mcpServers": {"other": OTHER}})
        settings = json.loads(self.path.read_text())
        self.assertEqual(settings["environmentName"], "Home")
        self.assertEqual(settings["mcpServers"], {"other": OTHER, "ha-mcp": OURS})

    def test_entry_saved_by_t3_is_recognised(self):
        saved = {"mcpServers": {"home": OURS_SAVED}}
        self.assertEqual(self.register("on", saved), {"home": OURS_SAVED})

    def test_off_removes_only_our_entries(self):
        before = {"mcpServers": {"home": OURS_SAVED, "ha-mcp": OURS, "other": OTHER}}
        self.assertEqual(self.register("off", before), {"other": OTHER})

    def test_someone_elses_ha_mcp_is_left_alone(self):
        for state in ("on", "off"):
            self.assertEqual(
                self.register(state, {"mcpServers": {"ha-mcp": OTHER}}), {"ha-mcp": OTHER}
            )

    def test_unreadable_file_is_left_alone(self):
        for text in ("{ not json", "[]", '{"mcpServers": []}'):
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(text)
            done = subprocess.run(
                [sys.executable, "-I", PROGRAM, "on", self.path], capture_output=True, text=True
            )
            self.assertEqual((done.returncode, self.path.read_text()), (0, text))
            self.assertIn("leaving", done.stderr)


if __name__ == "__main__":
    unittest.main()
```

In `tests/run.sh`, under the last `suite` line:

```bash
suite register python3 -B /tests/test_register_ha_mcp.py &
```

- [ ] **Step 2: Run them to see them fail**

Run: `tests/run.sh`
Expected: `FAIL register`, `CalledProcessError`, because the program does not exist yet.

- [ ] **Step 3: Write the program**

`t3rminal/rootfs/usr/lib/t3-app/register_ha_mcp.py`:

```python
"""Add or remove ha-mcp in T3's settings.json. Runs as t3, before T3 starts.

Usage: register_ha_mcp.py on|off [settings.json]
"""

import json
import os
import sys
import tempfile
from pathlib import Path

SETTINGS = "/data/t3/userdata/settings.json"
NAME = "ha-mcp"
URL = "http://127.0.0.1:7682/mcp"


def is_ours(entry):
    """Whether an entry points at this app's server, whatever its name is.

    T3 moves the URL into "transport" when it saves the file.
    """
    if not isinstance(entry, dict):
        return False
    transport = entry.get("transport")
    return URL in (entry.get("url"), transport.get("url") if isinstance(transport, dict) else None)


def update(settings, enable):
    """Change settings in place. Returns a message for the log, or None."""
    servers = settings.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("mcpServers is not an object")
    ours = [name for name, entry in servers.items() if is_ours(entry)]
    if not enable:
        for name in ours:
            del servers[name]
        return "removed ha-mcp from T3 Code" if ours else None
    if ours:
        return None  # also when the user renamed it or switched it off in T3
    if NAME in servers:
        return f"T3 Code already has another MCP server named {NAME}; leaving it alone"
    servers[NAME] = {"url": URL}
    return "added ha-mcp to T3 Code"


def main(argv):
    path = Path(argv[2] if len(argv) > 2 else SETTINGS)
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(settings, dict):
            raise ValueError("not a JSON object")
        before = json.dumps(settings)
        message = update(settings, argv[1] == "on")
    except ValueError as err:
        print(f"ha-mcp: leaving {path} alone, because T3 cannot read it: {err}", file=sys.stderr)
        return 0
    if message:
        print(f"ha-mcp: {message}")
    if json.dumps(settings) == before or (not path.exists() and argv[1] != "on"):
        return 0
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as file:
        json.dump(settings, file, indent=2)
    os.replace(temporary, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `tests/run.sh`
Expected: `PASS register`, `Ran 7 tests`; `rules` still passes.

- [ ] **Step 5: Commit**

```bash
git add tests t3rminal && git commit -m "feat: register ha-mcp with T3 Code"
```

### Task 4: Keep pairing codes out of the log

The filter lets through what it knows, not everything except what it knows: a new kind of line in a later T3 stays out until someone looks at it. T3's error output does not go through it, so a crash is still visible.

**Files:**
- Create: `tests/test_log_filter.py`, `t3rminal/rootfs/usr/lib/t3-app/log-filter`
- Modify: `tests/run.sh`

- [ ] **Step 1: Write the failing tests**

`tests/test_log_filter.py`:

```python
import subprocess
import unittest

# What `t3 serve` prints when it starts, shortened.
T3 = """\
[23:06:11.323] INFO (#684): Listening on http://127.0.0.1:3773
[23:06:11.330] INFO (#679): V2 orchestration recovery completed
  {
    terminalizedRuns: 0
  }
T3 Code server is ready.
Connection string: http://127.0.0.1:3773
Token: ABCDEFGHJKLM
Pairing URL: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM

  █▀▀▀▀▀█ ▄▀█
  pairingUrl: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM
[23:06:12.000] INFO (#2): Next
  pairingUrl: http://127.0.0.1:3773/pair#token=ABCDEFGHJKLM
"""

HA_MCP = """\
2026-12-29 23:10:08 INFO:     127.0.0.1:41000 - "POST /mcp HTTP/1.1" 200 OK
2026-12-29 23:10:08 INFO:     127.0.0.1:41000 - "POST /mcp HTTP/1.1" 500 Internal Server Error
2026-12-29 23:10:08 httpx INFO: HTTP Request: GET http://supervisor/api "HTTP/1.1 200 OK"
2026-12-29 23:10:08 httpx INFO: HTTP Request: GET http://supervisor/api "HTTP/1.1 404 Not Found"
WARNING: Error calling tool 'ha_get_state'
"""


class LogFilter(unittest.TestCase):
    def filter(self, name, text):
        done = subprocess.run(
            ["/usr/lib/t3-app/log-filter", name],
            input=text, capture_output=True, text=True, check=True,
        )
        return done.stdout.splitlines()

    def test_pairing_codes_stay_out(self):
        self.assertEqual(self.filter("t3", T3), [
            "[t3] [23:06:11.323] INFO (#684): Listening on http://127.0.0.1:3773",
            "[t3] [23:06:11.330] INFO (#679): V2 orchestration recovery completed",
            "[t3]   {",
            "[t3]     terminalizedRuns: 0",
            "[t3]   }",
            "[t3] [23:06:12.000] INFO (#2): Next",
        ])

    def test_ha_mcp_keeps_only_what_failed(self):
        self.assertEqual([line.split()[-1] for line in self.filter("ha-mcp", HA_MCP)],
                         ["Error", 'Found"', "'ha_get_state'"])


if __name__ == "__main__":
    unittest.main()
```

In `tests/run.sh`, under the last `suite` line:

```bash
suite logs python3 -B /tests/test_log_filter.py &
```

- [ ] **Step 2: Run them to see them fail**

Run: `tests/run.sh`
Expected: `FAIL logs`, `No such file or directory: '/usr/lib/t3-app/log-filter'`.

- [ ] **Step 3: Write the filter**

`t3rminal/rootfs/usr/lib/t3-app/log-filter`:

```bash
#!/bin/bash
# Prefix a service's output for the app log and leave out what does not belong.
#
# t3: `t3 serve` prints a pairing code at each start, which gives full control.
# Only T3's log records pass, which start with a time and continue indented, so
# a code printed in some new form stays out too.
# ha-mcp: the lines that every successful tool call repeats, and a warning that
# it cannot offer itself to Home Assistant, which only its own app should do.
keep=true
while IFS= read -r line; do
    case "$1:$line" in
        t3:'['[0-9][0-9]:[0-9][0-9]:*) keep=true ;;
        t3:' '* | t3:) ;;
        t3:*) keep=false ;;
        ha-mcp:*'HTTP/1.1" 2'[0-9][0-9]* | \
            ha-mcp:*'"HTTP/1.1 2'[0-9][0-9]' '* | \
            ha-mcp:*'websocket_client INFO: '* | \
            ha-mcp:*'Could not announce this server'*) continue ;;
    esac
    case "$line" in *pairingUrl* | *'token='*) continue ;; esac
    if [ "$keep" = true ]; then printf '[%s] %s\n' "$1" "$line"; fi
done
```

```bash
chmod +x t3rminal/rootfs/usr/lib/t3-app/log-filter
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `tests/run.sh`
Expected: `PASS logs`, `Ran 2 tests`.

- [ ] **Step 5: Commit**

```bash
git add tests t3rminal && git commit -m "feat: keep pairing codes out of the app log"
```

### Task 5: The sidebar page

It shows what runs and links T3 Connect. It runs as root, for the reason at the top of this plan, so it must not trust what `t3` commands print or use a path that `t3` can write to. Only Supervisor's ingress proxy may connect, and Home Assistant lets only administrators through that. A request that changes something needs a header that another website cannot send.

`t3 connect link --headless` prints a link and a code, waits for the user to approve, and exits. T3 reads the new link only when it starts, so the page then has s6 restart it. T3 Connect counts as offline only after failing for a minute, because T3 needs about 25 seconds and a single check can fail by itself.

**Files:**
- Create: `tests/page.test.mjs`, and `t3.mjs`, `server.mjs`, `index.html`, `page.css` and `page.js` in `t3rminal/rootfs/usr/lib/t3-app/page/`
- Modify: `tests/run.sh`

- [ ] **Step 1: Write the failing tests**

They put fake `t3`, `curl` and `s6-svc` commands first on `PATH`.

`tests/page.test.mjs`:

```js
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';

const { connectState, lastLine, parseSignIn, rulesState, T3 } = await import('/usr/lib/t3-app/page/t3.mjs');
const { createApp, isFromPage, isIngress } = await import('/usr/lib/t3-app/page/server.mjs');

const SIGN_IN = `T3 Connect

✓ Relay client ready · cloudflared 2026.12.2
Sign in to T3 Connect. Open on any device:
  https://accounts.t3.codes/device?user_code=ABCD-EFGH
Code: ABCD-EFGH
Waiting for approval. Expires in 10 min. Ctrl+C cancels.
`;
const REACHABLE = { desired: true, reachability: { status: 'reachable' } };
const UNREACHABLE = { desired: true, reachability: { status: 'unreachable', reason: 'No tunnel.', fix: 'Wait.' } };

const until = async (check) => {
    for (let i = 0; i < 250; i++) {
        if (check()) return;
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    assert.fail(`did not happen: ${check}`);
};

/** Put a fake `t3`, `curl` and `s6-svc` first on PATH; `link` is the shell code that links. */
function fakeT3(link, status = 'echo \'{"desired": true}\'') {
    const folder = mkdtempSync('/tmp/page-');
    chmodSync(folder, 0o777); // commands run as t3
    writeFileSync(join(folder, 'curl'),
        `#!/bin/bash\n[ -e ${folder}/up ] && id -u >${folder}/user && echo '{"serverVersion":"1.2.3"}'\n`, { mode: 0o755 });
    writeFileSync(join(folder, 's6-svc'), `#!/bin/bash\necho "$*" >${folder}/restarted\n`, { mode: 0o755 });
    writeFileSync(join(folder, 't3'),
        `#!/bin/bash\ncase "$1 $2" in "connect link") ${link} ;; "connect status") ${status} ;;`
        + ` "project add") echo "$*" >>${folder}/added; [ ! -e ${folder}/exists ] || { echo "already exists" >&2; exit 1; } ;; esac\n`,
        { mode: 0o755 });
    writeFileSync(join(folder, 'link.txt'), SIGN_IN);
    process.env.PATH = `${folder}:${process.env.PATH}`;
    return folder;
}

test('the sign-in link and code are found, once both are there', () => {
    assert.deepEqual(parseSignIn(SIGN_IN),
        { url: 'https://accounts.t3.codes/device?user_code=ABCD-EFGH', code: 'ABCD-EFGH' });
    assert.deepEqual(parseSignIn('T3 Connect\n'), { url: null, code: null });
    assert.equal(parseSignIn(SIGN_IN.replace('accounts.t3.codes', 'accounts.t3.codes.example.com')).url, null);
});

test('T3 Connect is offline only after failing for a minute', () => {
    let state = connectState({ state: 'checking' }, UNREACHABLE, 0);
    assert.equal(state.state, 'connecting');
    state = connectState(state, REACHABLE, 25_000);
    assert.equal(state.state, 'connected');
    state = connectState(state, UNREACHABLE, 30_000);
    assert.equal(state.state, 'connected');
    state = connectState(state, null, 89_999);
    assert.equal(state.state, 'connected');
    state = connectState(state, UNREACHABLE, 90_000);
    assert.deepEqual([state.state, state.reason, state.fix], ['offline', 'No tunnel.', 'Wait.']);
    assert.equal(connectState(state, REACHABLE, 95_000).state, 'connected');
});

test('a failed check does not turn "not linked" into something else', () => {
    const state = connectState({ state: 'checking' }, { desired: false }, 0);
    assert.equal(connectState(state, null, 500_000).state, 'not-linked');
});

test('file protection is reported as off when passes stop or fail', () => {
    assert.equal(rulesState(null, 0).ok, false);
    assert.equal(rulesState({ at: 100, errors: 0 }, 160_000).ok, true);
    assert.equal(rulesState({ at: 100, errors: 0 }, 400_000).ok, false);
    assert.equal(rulesState({ at: 100, errors: 1 }, 160_000).ok, false);
});

test('an error is shown without its stack', () => {
    assert.equal(lastLine('[1] ERROR: It broke.\n    at file:///x.mjs:1\n'), '[1] ERROR: It broke.');
});

test('linking shows the code, then restarts T3', async () => {
    const folder = fakeT3('cat "${0%/*}/link.txt"; while [ ! -e "${0%/*}/approved" ]; do sleep 0.02; done');
    const t3 = new T3();
    t3.startLink();
    await until(() => t3.link.phase === 'waiting');
    assert.equal(t3.link.code, 'ABCD-EFGH');
    writeFileSync(join(folder, 'approved'), '');
    await until(() => existsSync(join(folder, 'restarted')));
    assert.equal(readFileSync(join(folder, 'restarted'), 'utf8'), '-t /run/service/t3\n');
    assert.equal(t3.link.phase, 'idle');
    assert.equal(t3.connect.state, 'connecting');
});

test('a failed link shows why, and can be started over', async () => {
    fakeT3('echo "Could not reach T3 Connect." >&2; exit 1');
    const t3 = new T3();
    t3.startLink();
    await until(() => t3.link.phase === 'failed');
    assert.equal(t3.link.message, 'Could not reach T3 Connect.');
    fakeT3('cat "${0%/*}/link.txt"; exec sleep 5');
    t3.startLink();
    t3.startLink();
    await until(() => t3.link.phase === 'waiting');
});

test('/config is added once, and a project that is already there counts', async () => {
    for (const exists of [false, true]) {
        const folder = fakeT3('');
        if (exists) writeFileSync(join(folder, 'exists'), '');
        const firstRun = join(folder, 'done');
        assert.equal(await new T3({ firstRun }).firstRun(), false); // T3 is not up
        assert.equal(existsSync(firstRun), false);
        writeFileSync(join(folder, 'up'), '');
        assert.equal(await new T3({ firstRun }).firstRun(), true);
        assert.equal(await new T3({ firstRun }).firstRun(), true);
        assert.equal(readFileSync(join(folder, 'user'), 'utf8'), '1000\n');
        assert.equal(readFileSync(join(folder, 'added'), 'utf8'), 'project add /config --title Home Assistant\n');
    }
});

test('only the ingress proxy may connect, and only the page may change things', async () => {
    assert.ok(isIngress('172.30.32.2') && isIngress('::ffff:172.30.32.2'));
    assert.ok(!isIngress('172.30.33.4') && !isIngress('127.0.0.1') && !isIngress(undefined));
    assert.ok(isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-origin' }));
    assert.ok(isFromPage({ 'x-t3rminal': '1' })); // plain HTTP
    assert.ok(!isFromPage({ 'x-t3rminal': '1', 'sec-fetch-site': 'same-site' }));
    assert.ok(!isFromPage({ 'sec-fetch-site': 'same-origin' }));

    let links = 0;
    const t3 = { startLink: () => links++, status: async () => { throw new Error('broken'); } };
    for (const [allow, path, options, status] of [
        [undefined, '/', {}, 'closed'],
        [() => true, '/', {}, 200],
        [() => true, '/page.js', {}, 200],
        [() => true, '/../server.mjs', {}, 404],
        [() => true, '/api/status', {}, 500],
        [() => true, '/api/connect', { method: 'POST' }, 403],
        [() => true, '/api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' } }, 202],
        [() => true, '/api/connect', { method: 'DELETE' }, 405],
    ]) {
        const app = createApp(t3, allow && { allow }).listen(0, '127.0.0.1');
        await once(app, 'listening');
        const answer = await fetch(`http://127.0.0.1:${app.address().port}${path}`, options).catch(() => null);
        assert.equal(answer?.status ?? 'closed', status, `${options.method ?? 'GET'} ${path}`);
        assert.equal(answer?.headers.get('x-content-type-options') ?? 'nosniff', 'nosniff');
        app.close();
        app.closeAllConnections();
    }
    assert.equal(links, 1);
});
```

In `tests/run.sh`, under the last `suite` line. `--test-force-exit` matters: without it, a failed test leaves its server open and the run hangs.

```bash
suite page node --test --test-force-exit --test-timeout=20000 --test-reporter=spec /tests/page.test.mjs &
```

- [ ] **Step 2: Run them to see them fail**

Run: `tests/run.sh`
Expected: `FAIL page`, `Cannot find module '/usr/lib/t3-app/page/t3.mjs'`.

- [ ] **Step 3: Write the logic**

`t3rminal/rootfs/usr/lib/t3-app/page/t3.mjs`:

```js
// Talks to T3 through its own commands. This program is root, so that agents
// cannot replace the page. The commands run as t3, and agents can influence
// what they print: treat it as untrusted, and never follow a path from it.
import { execFile, spawn } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const PATHS = {
    rules: '/run/t3-app/rules.json',
    firstRun: '/data/t3-app/first-run-done',
};
const CHECK_EVERY_MS = 10_000;
const OFFLINE_AFTER_MS = 60_000;
const LINK_TIMEOUT_MS = 11 * 60_000; // T3's sign-in codes last 10 minutes

const T3_URL = 'http://127.0.0.1:3773/.well-known/t3/environment';
const MAX_OUTPUT = 1024 * 1024;

/** How to run a command as t3. */
function asT3() {
    const env = { PATH: process.env.PATH, HOME: '/data/home', T3CODE_HOME: '/data/t3' };
    return { uid: 1000, gid: 1000, cwd: '/', env };
}

/** Run a command as t3. Resolves, never rejects. */
export function run(file, args, timeout = 30_000) {
    return new Promise((resolve) => {
        execFile(file, args, { ...asT3(), timeout, maxBuffer: MAX_OUTPUT, killSignal: 'SIGKILL' }, (error, stdout, stderr) =>
            resolve({ ok: !error, stdout, stderr }));
    });
}

/** The last line of a command's output that says something, for the user. */
export function lastLine(text) {
    return text.trim().split('\n').map((line) => line.trim())
        .filter((line) => line && !line.startsWith('at ')).pop() ?? '';
}

/** The sign-in link, only if it is T3's, and code that `t3 connect link --headless` prints. */
export function parseSignIn(output) {
    return {
        url: output.match(/^ *(https:\/\/accounts\.t3\.codes\/\S*)$/m)?.[1] ?? null,
        code: output.match(/^Code: ([A-Z0-9-]+)$/m)?.[1] ?? null,
    };
}

/**
 * T3 Connect's state for the page, from `t3 connect status --json` and the
 * state before. T3 needs about 25 seconds to connect after a restart, and one
 * check can fail by itself, so it is offline only after failing for a minute.
 */
export function connectState(before, status, now) {
    if (!status && before.state === 'not-linked') return before;
    if (status && !status.desired) return { state: 'not-linked' };
    if (status?.reachability?.status === 'reachable') return { state: 'connected' };
    const failingSince = before.failingSince ?? now;
    if (now - failingSince >= OFFLINE_AFTER_MS) {
        const { reason, fix } = status?.reachability ?? {};
        return { state: 'offline', failingSince, reason: reason ?? 'T3 Code did not answer.', fix };
    }
    return { state: before.state === 'connected' ? 'connected' : 'connecting', failingSince };
}

/** How the file rules are doing, from the last full pass. */
export function rulesState(report, now) {
    const seconds = report ? Math.round(now / 1000 - report.at) : null;
    return { ok: seconds !== null && seconds < 180 && report.errors === 0, seconds };
}

export class T3 {
    versions = {};
    connect = { state: 'checking' };
    link = { phase: 'idle' };
    #checking = false;
    #checkedAt = 0;
    #child = null;

    constructor(paths = {}) {
        this.paths = { ...PATHS, ...paths };
    }

    async start() {
        for (const name of ['claude', 'codex']) {
            const { ok, stdout } = await run(name, ['--version']);
            this.versions[name] = ok ? stdout.match(/\d+\.\d+\.\d+\S*/)?.[0] ?? null : null;
        }
    }

    /** T3's version if it answers, else null. */
    async version() {
        const { stdout } = await run('curl', ['-fsS', '--max-time', '2', T3_URL]);
        return stdout.match(/"serverVersion":"([\w.-]{1,40})"/)?.[1] ?? null;
    }

    /** Add /config as a project, once ever, so that removing it in T3 sticks. */
    async firstRun() {
        if (existsSync(this.paths.firstRun)) return true;
        if (!(await this.version())) return false;
        const { ok, stdout, stderr } = await run('t3', ['project', 'add', '/config', '--title', 'Home Assistant']);
        if (!ok && !/already exists/.test(stdout + stderr)) {
            console.error(`page: could not add /config to T3 Code: ${lastLine(stderr || stdout)}`);
            return false;
        }
        try {
            writeFileSync(this.paths.firstRun, '');
        } catch (error) { // a full disk, say: not worth stopping the page for
            console.error(`page: ${error.message}`);
        }
        return true;
    }

    /** Start a check of T3 Connect, unless one is running. It can take half a minute. */
    async checkConnect() {
        if (this.#checking || Date.now() - this.#checkedAt < CHECK_EVERY_MS) return;
        this.#checking = true;
        const { ok, stdout } = await run('t3', ['connect', 'status', '--json'], 90_000);
        let status = null;
        try {
            if (ok) status = JSON.parse(stdout);
        } catch { /* keep the state before */ }
        this.connect = connectState(this.connect, status, Date.now());
        this.#checkedAt = Date.now();
        this.#checking = false;
    }

    /** Start linking T3 Connect. A link already being made starts over. */
    startLink() {
        this.#child?.kill();
        const child = spawn('t3', ['connect', 'link', '--headless'], {
            ...asT3(), stdio: ['ignore', 'pipe', 'pipe'], timeout: LINK_TIMEOUT_MS,
        });
        this.#child = child;
        this.link = { phase: 'starting' };
        let output = '';
        const read = (data) => {
            output = (output + data).slice(0, MAX_OUTPUT);
            const signIn = parseSignIn(output);
            if (this.#child === child && signIn.url && signIn.code) this.link = { phase: 'waiting', ...signIn };
        };
        child.stdout.on('data', read);
        child.stderr.on('data', read);
        child.on('error', (error) => { output += error.message; });
        child.on('close', async (code) => {
            if (this.#child !== child) return;
            this.#child = null;
            const { stdout } = await run('t3', ['connect', 'status', '--json'], 90_000);
            if (this.#child) return; // started over meanwhile
            if (code === 0 && /"desired": true/.test(stdout)) {
                this.link = { phase: 'idle' };
                this.connect = { state: 'connecting', failingSince: Date.now() };
                this.restart();
            } else {
                const expired = parseSignIn(output).code && code === null;
                this.link = { phase: 'failed', message: expired ? 'The code expired.' : lastLine(output) };
            }
        });
    }

    /** Stop T3; s6 starts it again. It reads a new T3 Connect link only then. */
    restart() {
        execFile('s6-svc', ['-t', '/run/service/t3'], (error) => {
            if (error) console.error(`page: could not restart T3 Code: ${error.message}`);
        });
    }

    async status() {
        this.checkConnect();
        let report = null;
        try {
            report = JSON.parse(readFileSync(this.paths.rules, 'utf8'));
        } catch { /* no pass yet */ }
        const { state, reason, fix } = this.connect;
        return {
            versions: { t3: await this.version(), ...this.versions },
            connect: { state, reason, fix },
            link: this.link,
            rules: rulesState(report, Date.now()),
        };
    }
}
```

- [ ] **Step 4: Write the web server**

`t3rminal/rootfs/usr/lib/t3-app/page/server.mjs`:

```js
// The sidebar page. Home Assistant shows it to administrators as a part of
// itself, so an agent that could replace it could act as them. That is why it
// runs as root, listens before T3 starts, and stops the app if it cannot.
import { closeSync, readFileSync, writeSync } from 'node:fs';
import { createServer } from 'node:http';

import { T3 } from './t3.mjs';

// Supervisor's ingress proxy. Other apps can reach this port too: their
// connections are closed before anything they send is read.
const INGRESS = '172.30.32.2';

const PORT_TAKEN = 98; // see the service's finish script

const FILES = {
    '/': ['index.html', 'text/html; charset=utf-8'],
    '/page.js': ['page.js', 'text/javascript; charset=utf-8'],
    '/page.css': ['page.css', 'text/css; charset=utf-8'],
};

const HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy':
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'",
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
};

export function isIngress(address) {
    return String(address).replace(/^::ffff:/, '') === INGRESS;
}

/**
 * Whether a request that changes something comes from this page. Another site
 * cannot send the custom header without permission, which this server never
 * gives. Browsers send Sec-Fetch-Site only over HTTPS, so it may be missing.
 */
export function isFromPage(headers) {
    return headers['x-t3rminal'] === '1' && ['same-origin', undefined].includes(headers['sec-fetch-site']);
}

export function createApp(t3, { allow = isIngress } = {}) {
    const files = Object.fromEntries(Object.entries(FILES).map(([path, [name, type]]) =>
        [path, { type, body: readFileSync(new URL(name, import.meta.url)) }]));

    const server = createServer(async (req, res) => {
        const send = (status, body, type = 'application/json') => {
            res.writeHead(status, { ...HEADERS, 'Content-Type': type });
            res.end(type === 'application/json' ? JSON.stringify(body) : body);
        };
        try {
            const path = req.url.split('?')[0];
            if (req.method === 'POST') {
                if (!isFromPage(req.headers)) return send(403, { error: 'Open this page from Home Assistant.' });
                if (path !== '/api/connect') return send(404, { error: 'Not found' });
                t3.startLink();
                return send(202, {});
            }
            if (req.method !== 'GET') return send(405, { error: 'Not allowed' });
            if (path === '/api/status') return send(200, await t3.status());
            const file = files[path];
            return file ? send(200, file.body, file.type) : send(404, { error: 'Not found' });
        } catch (error) {
            console.error(`page: ${error.stack}`);
            if (!res.headersSent) send(500, { error: 'Something went wrong. See the app log.' });
        }
    });
    server.on('connection', (socket) => {
        if (!allow(socket.remoteAddress)) socket.destroy();
    });
    return server;
}

if (import.meta.main) {
    const t3 = new T3();
    const server = createApp(t3).listen(7680, '0.0.0.0', () => {
        console.log('page: ready');
        writeSync(3, '\n'); // tells s6, which then starts T3
        closeSync(3);
        t3.start();
    });
    server.on('error', (error) => {
        console.error(`page: ${error.message}`);
        process.exit(PORT_TAKEN);
    });
    const timer = setInterval(async () => {
        if (await t3.firstRun()) clearInterval(timer);
    }, 5000);
}
```

- [ ] **Step 5: Write the page**

Addresses are relative, because ingress serves the page under a path of its own.

`t3rminal/rootfs/usr/lib/t3-app/page/index.html`:

```html
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>T3rminal (unofficial)</title>
<link rel="stylesheet" href="page.css">
</head>
<body>
<main>
  <h1>T3rminal <small>(unofficial)</small></h1>
  <p>Runs a T3 Code server on your Home Assistant. Use it from T3 Code's desktop, phone or web app.</p>

  <section aria-labelledby="status">
    <h2 id="status">Status</h2>
    <dl>
      <dt>T3 Code</dt><dd id="t3">Checking…</dd>
      <dt>T3 Connect</dt><dd id="connect">Checking…</dd>
      <dt>File protection</dt><dd id="rules">Checking…</dd>
      <dt>Claude Code</dt><dd id="claude">Checking…</dd>
      <dt>Codex</dt><dd id="codex">Checking…</dd>
    </dl>
    <p id="problem" role="alert" hidden></p>
  </section>

  <section id="link" aria-labelledby="link-title" hidden>
    <h2 id="link-title">Connect with T3 Connect</h2>
    <p id="link-intro">Sign in with your T3 account to reach this Home Assistant from your other devices.
      T3 Code then restarts, so running threads pause and continue.</p>
    <div id="sign-in" hidden>
      <p>1. <a id="sign-in-url" target="_blank" rel="noopener noreferrer">Open the sign-in page</a></p>
      <p>2. Check that it shows this code: <strong id="sign-in-code"></strong></p>
      <p>This page continues by itself once you approve.</p>
    </div>
    <p id="link-error" role="alert" hidden></p>
    <button id="link-button" type="button">Connect</button>
  </section>

  <footer>Not affiliated with, endorsed by or maintained by T3 Tools, Inc. T3 Code and T3 Connect are
    their trademarks.</footer>
</main>
<script src="page.js"></script>
</body>
</html>
```

`t3rminal/rootfs/usr/lib/t3-app/page/page.css`:

```css
:root { color-scheme: light dark; font: 16px/1.5 system-ui, sans-serif; }
body { margin: 0; }
main { max-width: 40rem; margin: 0 auto; padding: 1.5rem 1rem; }
h1 { font-size: 1.5rem; }
h1 small { font-weight: normal; }
h2 { font-size: 1.125rem; margin-top: 2rem; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 0.5rem 1.5rem; }
dd { margin: 0; }
button { font: inherit; padding: 0.5rem 1rem; }
[role="alert"] { border-left: 0.25rem solid #c62828; padding-left: 0.75rem; }
#sign-in-code { font: 1.25rem ui-monospace, monospace; }
footer { margin-top: 3rem; font-size: 0.875rem; }
```

`t3rminal/rootfs/usr/lib/t3-app/page/page.js`:

```js
'use strict';

const CONNECT = {
    'checking': 'Checking…',
    'not-linked': 'Not connected',
    'connecting': 'Connecting… This can take a minute.',
    'connected': 'Connected',
    'offline': 'Offline',
};

const $ = (id) => document.getElementById(id);

function show(id, text) {
    const shown = Boolean(text);
    if ($(id).textContent !== (text || '')) $(id).textContent = text || '';
    $(id).hidden = !shown;
}

function render({ versions, connect, link, rules }) {
    $('t3').textContent = versions.t3 ? `Running, version ${versions.t3}` : 'Not running yet';
    $('claude').textContent = versions.claude ?? 'Unknown version';
    $('codex').textContent = versions.codex ?? 'Unknown version';
    $('connect').textContent = CONNECT[connect.state];
    $('rules').textContent = rules.ok ? 'On' : 'Not working. See the app log.';
    show('problem', connect.state === 'offline' && [connect.reason, connect.fix].filter(Boolean).join(' '));

    const busy = link.phase === 'starting' || link.phase === 'waiting';
    $('link').hidden = !busy && link.phase !== 'failed' && !['not-linked', 'offline'].includes(connect.state);
    $('sign-in').hidden = link.phase !== 'waiting';
    if (link.phase === 'waiting') {
        $('sign-in-url').href = link.url;
        $('sign-in-code').textContent = link.code;
    }
    show('link-error', link.phase === 'failed' && `Could not connect. ${link.message}`);
    $('link-button').disabled = link.phase === 'starting';
    $('link-button').textContent =
        link.phase === 'waiting' ? 'Get a new code' : link.phase === 'failed' ? 'Try again' : 'Connect';
}

async function refresh() {
    try {
        const answer = await fetch('api/status');
        if (!answer.ok) throw new Error();
        render(await answer.json());
    } catch {
        show('problem', 'This page cannot reach the app. Reload it, or check that the app is running.');
    }
}

$('link-button').addEventListener('click', async () => {
    $('link-button').disabled = true;
    await fetch('api/connect', { method: 'POST', headers: { 'X-T3rminal': '1' } }).catch(() => {});
    refresh();
});

refresh();
setInterval(refresh, 3000);
```

- [ ] **Step 6: Run the tests to see them pass**

Run: `tests/run.sh`
Expected: `PASS page`, `tests 9`, `pass 9`.

- [ ] **Step 7: Commit**

```bash
git add tests t3rminal && git commit -m "feat: add the sidebar page"
```

### Task 6: The services

**Files:**
- Create: `repository.yaml`, `t3rminal/config.yaml`, `t3rminal/translations/en.yaml`, `tests/stub_supervisor.py`, `tests/container.sh`
- Create: `init`, `first-pass` and `share-access` in `t3rminal/rootfs/usr/lib/t3-app/`
- Create: the service folders in `t3rminal/rootfs/etc/s6-overlay/`

- [ ] **Step 1: Describe the app to Home Assistant**

`slug` can never change, because it names the data folder. There is no `image`, so Home Assistant builds the app itself; the second plan adds one.

`t3rminal/config.yaml`:

```yaml
---
name: "T3rminal (unofficial)"
description: "Run coding agents on your Home Assistant from T3 Code's apps. Not affiliated with T3 Tools."
version: "0.1.0"
slug: "agent_dock" # names the data folder, so it can never change
init: false # the base image has its own
arch:
  - aarch64
  - amd64
url: "https://github.com/owine/ha-t3rminal"
# At least ha-mcp's MIN_HOME_ASSISTANT_VERSION (2026.12.1). 2026.12.2 fixes a
# security issue in it.
homeassistant: "2026.12.2"

ingress: true
ingress_port: 7680
panel_icon: mdi:robot-outline
panel_title: "T3rminal"
panel_admin: true

ports:
  3773/tcp: null

map:
  - type: homeassistant_config
    read_only: false
    path: /config
  - type: share
    read_only: false

# For ha-mcp. No other process gets the token.
hassio_api: true
hassio_role: manager
homeassistant_api: true
# ha-mcp needs the token, which Supervisor may stop giving to apps by default.
supervisor_api_tcp: true

# T3 saves its threads when it stops, and may need longer than the default 10 s.
timeout: 30

# Stop the app during a backup, so that T3's database is copied whole.
backup: cold
backup_exclude: # matched from the right, so each names the data folder
  - "*_agent_dock/home/.cache"
  - "*_agent_dock/home/.npm"
  - "*_agent_dock/t3/caches"

options:
  secrets_yaml_access: none
  storage_access: none
  database_access: none
  enable_ha_mcp: true
  apt_packages: []
schema:
  secrets_yaml_access: list(none|full)
  storage_access: list(none|full)
  database_access: list(none|full)
  enable_ha_mcp: bool
  apt_packages:
    - match(^[a-z0-9][a-z0-9+.-]+$)
```

`t3rminal/translations/en.yaml`:

```yaml
---
configuration:
  secrets_yaml_access:
    name: Access to secrets.yaml
    description: >-
      Whether agents may read and change secrets.yaml, in any folder. "none"
      stops reading, but an agent can still delete or replace the file.
  storage_access:
    name: Access to .storage
    description: >-
      Whether agents may read and change Home Assistant's .storage folder, which
      holds sign-in tokens and the credentials of your integrations.
  database_access:
    name: Access to databases
    description: >-
      Whether agents may read and change the database files (*.db) at the top of
      your configuration folder, such as the recorder's history.
  enable_ha_mcp:
    name: Home Assistant tools
    description: >-
      Give agents ha-mcp, a set of tools that can see and control Home Assistant
      as an administrator. The file options above do not limit these tools.
  apt_packages:
    name: Extra Debian packages
    description: Installed each time the app starts.
network:
  3773/tcp: >-
    T3 Code server. Leave empty unless you want to connect over your own network
    instead of T3 Connect.
```

`repository.yaml`:

```yaml
name: T3rminal (unofficial)
url: https://github.com/owine/ha-t3rminal
maintainer: owine
```

- [ ] **Step 2: Write the stand-in for Supervisor**

`tests/stub_supervisor.py`:

```python
"""Stand-in for Home Assistant's Supervisor, for tests outside Home Assistant.

tests/container.sh runs it in a container at 172.30.32.2, the real one's address,
so that container can also play the ingress proxy. As the real one does, it gives
each app a socket of its own that only root may open, and knows the app by it.
The options are config.yaml's own, changed as below for the scenario of that name.
"""

import json
import os
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import yaml

FULL = ("secrets_yaml_access", "storage_access", "database_access")
CHANGES = {
    "open": {**dict.fromkeys(FULL, "full"), "enable_ha_mcp": False, "apt_packages": ["tree"]},
    "bad_package": {"apt_packages": ["no-such-package"]},
}
PORTS = {"open": 3773}

with open("/repo/t3rminal/config.yaml") as file:
    defaults = yaml.safe_load(file)["options"]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        app = Path(self.server.server_address).parent.name
        data = {
            "/addons/self/options/config": {**defaults, **CHANGES.get(app, {})},
            "/addons/self/info": {"network": {"3773/tcp": PORTS.get(app)}},
        }.get(self.path)
        payload = json.dumps({"result": "ok" if data else "error", "data": data}).encode()
        self.send_response(200 if data else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def address_string(self):
        return self.server.server_address


for folder in Path("/sockets").iterdir():
    if folder.name != "no_supervisor":
        path = str(folder / "supervisor.sock")
        server = socketserver.ThreadingUnixStreamServer(path, Handler)
        os.chmod(path, 0o600)
        threading.Thread(target=server.serve_forever).start()
print("ready", flush=True)
```

- [ ] **Step 3: Write the failing container test**

Each scenario is a container of its own, and they run side by side. Supervisor runs apps without Docker's seccomp filter, so the test does too. Without that, Codex's sandbox could not start.

`tests/container.sh`:

```bash
#!/usr/bin/env bash
# Start the app as Supervisor would, against tests/stub_supervisor.py, and check
# it from the outside and as the t3 user. Needs the network: apt and T3 Connect.
# Docker Desktop has no AppArmor, so this says nothing about apparmor.txt.
# Arguments choose scenarios (the functions below `start`); default: all.
# shellcheck disable=SC2329 # the scenarios are called by name
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
docker build -q -t t3rminal:test t3rminal >/dev/null || exit 1

p=t3rminal-test
logs=$(mktemp -d)
cleanup() {
    docker ps -aq --filter "name=^$p-" | xargs docker rm -f >/dev/null 2>&1
    docker volume ls -q --filter "name=^$p-" | xargs docker volume rm >/dev/null 2>&1
    docker network rm $p >/dev/null 2>&1
    rm -rf "$logs"
}
trap cleanup EXIT

# check NAME EXPECTED ACTUAL
check() {
    if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (expected '$2', got '$3')"; fi
}
# until_ok SECONDS COMMAND...
until_ok() {
    local end=$((SECONDS + $1))
    shift
    until "$@" >/dev/null 2>&1; do
        [ "$SECONDS" -lt "$end" ] || return 1
        sleep 0.3
    done
}
root() { docker exec "$p-$name" "$@"; }
# docker exec passes on the container's first environment, token included, which
# no service of the app does.
as_t3() {
    docker exec -u 1000 -w /config -e HOME=/data/home -e T3CODE_HOME=/data/t3 "$p-$name" \
        env -u SUPERVISOR_TOKEN "$@"
}
ingress() { docker exec "$p-supervisor" curl -sS -m 10 "$@"; }
t3_answers() { root curl -fsS -m 2 http://127.0.0.1:3773/; }
running() { docker inspect -f '{{.State.Running}}' "$p-$name"; }

t3_pid() { root s6-svstat -o pid /run/service/t3; }
stopped() { [ "$(running)" = false ]; }

# start [MOUNT OPTION]: a fresh app named $name
start() {
    docker run --rm -v "$p-$name-config:/config" --entrypoint bash t3rminal:test -c '
        cd /config; mkdir .storage packages
        echo "a: 1" >configuration.yaml; echo db >home-assistant_v2.db
        echo "pw: x" | tee secrets.yaml >packages/secrets.yaml; echo token >.storage/auth'
    docker run -d --name "$p-$name" --network "$p" --security-opt seccomp=unconfined \
        -e SUPERVISOR_TOKEN=stub-token -e SUPERVISOR_SOCKET=/run/supervisor/api/supervisor.sock \
        --mount "type=volume,src=$p-sockets,dst=/run/supervisor/api,volume-subpath=$name" \
        -v "$p-$name-config:/config:${1:-rw}" -v "$p-$name-data:/data" \
        -v "$p-$name-share:/share" t3rminal:test >/dev/null
}

default() {
    start
    until_ok 90 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    echo "PASS  T3 answers"
    check "T3 is not root" t3 "$(root ps -o user= -p "$(t3_pid)")"
    check "T3 is closed to other apps" closed \
        "$(ingress "http://$p-$name:3773/" >/dev/null 2>&1 || echo closed)"

    # The token and codes
    # shellcheck disable=SC2016 # [t] keeps the search from finding itself
    local search='grep -rsl "stub-[t]oken" /run /etc /tmp /var /data /config
        cat /proc/*/environ /proc/*/cmdline 2>/dev/null | tr "\0" "\n" | grep "stub-[t]oken"'
    check "t3 cannot find the Supervisor token" "" "$(as_t3 bash -c "$search")"
    check "nor use Supervisor's socket" denied "$(as_t3 curl -s --unix-socket \
        /run/supervisor/api/supervisor.sock http://supervisor/addons/self/info || echo denied)"
    check "though root can" /run/t3-app/supervisor-token "$(root bash -c "$search" | head -n 1)"
    check "no pairing code in the log" "" "$(docker logs "$p-$name" 2>&1 | grep -E '^Token|Pairing URL|token=|█')"

    # Files
    check "agents can edit configuration.yaml" ok "$(as_t3 sh -c 'echo b >>configuration.yaml && echo ok')"
    check "agents can use /share" ok "$(as_t3 sh -c 'echo b >/share/new && echo ok')"
    for file in secrets.yaml packages/secrets.yaml .storage/auth home-assistant_v2.db; do
        check "agents cannot read $file" denied "$(as_t3 cat "$file" 2>/dev/null || echo denied)"
    done
    root sh -c 'cd /config && echo "pw: new" >tmp && mv tmp secrets.yaml'
    sleep 1
    check "nor after Home Assistant replaces it" denied "$(as_t3 cat secrets.yaml 2>/dev/null || echo denied)"
    for mode in workspace-write danger-full-access; do
        check "Codex, $mode: writes, no secrets" "ok denied" "$(as_t3 timeout 30 codex sandbox \
            -c "sandbox_mode=\"$mode\"" -- sh -c \
            'echo c >>configuration.yaml && echo ok; cat secrets.yaml || echo denied' 2>/dev/null | xargs)"
    done

    # T3's setup
    until_ok 60 root curl -fsS http://127.0.0.1:7682/healthz
    check "ha-mcp answers" 200 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7682/healthz)"
    check "ha-mcp uses its token, not root's socket" SUPERVISOR_TOKEN "$(root s6-setuidgid hamcp bash -c '
        tr "\0" "\n" </proc/$(pgrep -o -u hamcp)/environ' | grep -oE '^SUPERVISOR_(TOKEN|SOCKET)')"
    check "ha-mcp is registered" http://127.0.0.1:7682/mcp \
        "$(as_t3 jq -r '.mcpServers["ha-mcp"] | .url // .transport.url' /data/t3/userdata/settings.json)"
    check "the policy is in force" approval-required "$(as_t3 t3 policy show | grep -o approval-required)"
    until_ok 30 root test -e /data/t3-app/first-run-done
    check "/config is a project" "already exists" "$(as_t3 t3 project add /config 2>&1 | grep -o 'already exists')"

    # The page
    local page="http://$p-$name:7680"
    check "the page opens from ingress" 200 "$(ingress -o /dev/null -w '%{http_code}' "$page/")"
    check "and from nowhere else" 000 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7680/)"
    until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q not-linked"
    check "it shows the status" "0.1.18 not-linked true" \
        "$(ingress "$page/api/status" | jq -r '[.versions.t3, .connect.state, .rules.ok] | join(" ")')"
    ingress -o /dev/null -X POST -H 'X-T3rminal: 1' "$page/api/connect"
    until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q '\"waiting\"'"
    check "it gets a T3 Connect sign-in link" https://accounts.t3.codes/device \
        "$(ingress "$page/api/status" | jq -r '.link.url // "" | split("?")[0]')"
}

new_t3() { [ "$(t3_pid)" -gt 0 ] && [ "$(t3_pid)" != "$1" ]; }
restarts() {
    start
    until_ok 90 t3_answers
    local before stopping
    before=$(t3_pid)
    root bash -c 'PATH=/command:$PATH s6-svc -t /run/service/t3' # as the page does
    until_ok 20 new_t3 "$before"
    until_ok 30 t3_answers
    check "T3 comes back after the page restarts it" "1 yes" \
        "$(root pgrep -cf '^t3 serve') $([ "$(t3_pid)" != "$before" ] && echo yes)"
    stopping=$SECONDS
    docker stop -t 30 "$p-$name" >/dev/null
    stopping=$((SECONDS - stopping))
    check "the app stops in time" yes "$([ "$stopping" -lt 15 ] && echo yes || echo "$stopping s")"
}

takeover() {
    start
    until_ok 90 t3_answers
    check "agents cannot stop the page" denied \
        "$(as_t3 bash -c 'kill "$(pgrep -f page/server.mjs)" 2>/dev/null || echo denied')"
    # If the page ever stops by itself, an agent may be the first to take its port.
    root /command/s6-svc -wd -d /run/service/page
    as_t3 python3 -c 'import http.server as h; h.HTTPServer(("", 7680), h.SimpleHTTPRequestHandler).serve_forever()' \
        >/dev/null 2>&1 &
    until_ok 10 sh -c "docker exec $p-supervisor curl -s http://$p-$name:7680/ | grep -q ."
    root /command/s6-svc -u /run/service/page
    until_ok 30 stopped
    check "the app stops when another program holds the page's port" false "$(running)"
}

keeps() {
    start
    until_ok 90 root test -e /data/t3-app/first-run-done
    as_t3 t3 project remove /config >/dev/null 2>&1
    local before
    before=$(as_t3 cat /data/t3/userdata/environment-id)
    docker restart -t 30 "$p-$name" >/dev/null
    until_ok 90 t3_answers
    sleep 6 # the page looks every 5 s
    check "T3 keeps its identity" "$before" "$(as_t3 cat /data/t3/userdata/environment-id)"
    check "a project the user removed stays removed" "Added project" \
        "$(as_t3 t3 project add /config 2>&1 | grep -o 'Added project')"
}

open() {
    start
    until_ok 120 t3_answers || { echo "FAIL  T3 does not answer"; return; }
    for file in secrets.yaml .storage/auth home-assistant_v2.db; do
        check "agents can read $file" yes "$(as_t3 cat "$file" >/dev/null 2>&1 && echo yes)"
    done
    check "T3 is open to the network" 200 \
        "$(ingress -o /dev/null -w '%{http_code}' "http://$p-$name:3773/")"
    check "ha-mcp is off" "null off" "$(as_t3 sh -c 'jq -c .mcpServers /data/t3/userdata/settings.json 2>/dev/null || echo null
        curl -s http://127.0.0.1:7682/healthz || echo off' | xargs)"
    check "the extra package is there" /usr/bin/tree "$(root which tree)"
}

bad_package() {
    start
    until_ok 120 t3_answers
    check "T3 starts without a package that does not exist" yes "$(t3_answers >/dev/null && echo yes)"
}

no_supervisor() {
    start
    until_ok 30 stopped
    check "the app stops" false "$(running)"
    check "and T3 never ran" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'service t3: starting')"
}

no_rules() {
    start ro
    until_ok 30 stopped
    check "the app stops" false "$(running)"
    check "and T3 never ran" 0 "$(docker logs "$p-$name" 2>&1 | grep -c 'service t3: starting')"
}

cleanup
mkdir -p "$logs"
docker network create --subnet 172.30.32.0/23 $p >/dev/null || exit 1
all="default restarts takeover keeps open bad_package no_supervisor no_rules"
docker run --rm -v $p-sockets:/sockets --entrypoint bash t3rminal:test -c "cd /sockets && mkdir $all" || exit 1
docker run -d --name $p-supervisor --network $p --network-alias supervisor --ip 172.30.32.2 \
    -v $p-sockets:/sockets -v "$PWD:/repo:ro" --entrypoint /opt/ha-mcp/.venv/bin/python \
    t3rminal:test /repo/tests/stub_supervisor.py >/dev/null || exit 1
until_ok 10 sh -c "docker logs $p-supervisor | grep -q ready"

scenarios=${*:-$all}
for name in $scenarios; do $name >"$logs/$name" 2>&1 & done
wait
for name in $scenarios; do
    echo "== $name"
    cat "$logs/$name"
    if grep -q '^FAIL' "$logs/$name" || ! grep -q '^PASS' "$logs/$name"; then
        failed=1
        docker logs "$p-$name" 2>&1 | tail -n 40
    fi
done
exit "${failed:-0}"
```

```bash
chmod +x tests/container.sh
```

- [ ] **Step 4: Run it to see it fail**

Run: `tests/container.sh default`
Expected, after 90 s: `FAIL  T3 does not answer`. The image has no services yet.

- [ ] **Step 5: Write the programs that run once**

`t3rminal/rootfs/usr/lib/t3-app/init`:

```bash
#!/command/with-contenv bashio
# shellcheck shell=bash
# Everything that needs root or the Supervisor's token, once, before the other
# services. If it fails, the container stops, and T3 never starts.

run=/run/t3-app
rm -rf "$run"
install -d -m 755 "$run"

# 1. Options, as files that each service reads.
: >"$run/access-args"
for key in secrets:secrets_yaml_access storage:storage_access database:database_access; do
    if [ "$(bashio::config "${key#*:}" none)" = full ]; then
        echo "--full=${key%%:*}" >>"$run/access-args"
        bashio::log.warning "Agents can read and change what ${key#*:} protects"
    fi
done
if bashio::var.has_value "$(bashio::app.port 3773)"; then
    echo 0.0.0.0 >"$run/t3-host"
else
    echo 127.0.0.1 >"$run/t3-host"
fi
ha_mcp=off
if bashio::config.true enable_ha_mcp; then ha_mcp=on; fi
echo "$ha_mcp" >"$run/ha-mcp"
packages=$(bashio::config apt_packages)

# 2. The base image leaves the token where every user can read it. Only the
# ha-mcp service may have it.
(umask 077 && printf %s "$SUPERVISOR_TOKEN" >"$run/supervisor-token")
rm -f /run/s6/container_environment/{SUPERVISOR,HASSIO}_TOKEN
unset SUPERVISOR_TOKEN HASSIO_TOKEN
bashio::cache.flush_all

# 3. Folders. Agents control what is in the t3 ones, so root changes only the
# folders themselves and never looks inside.
install -d -m 755 -o t3 -g t3 /data/t3 /data/home
install -d -m 755 /data/t3-app
install -d -m 700 -o hamcp -g hamcp /data/ha-mcp /data/ha_mcp_backups

# 4. Extra packages.
if [ -n "$packages" ]; then
    mapfile -t names <<<"$packages"
    bashio::log.info "Installing packages: ${names[*]}"
    if ! { timeout 120 apt-get update -qq &&
        timeout 600 apt-get install -yqq --no-install-recommends -- "${names[@]}"; }; then
        bashio::log.warning "Could not install all of apt_packages. T3 Code starts without them."
    fi
fi

# 5. As t3, because agents control this folder too.
if ! timeout 10 s6-setuidgid t3 python3 -I /usr/lib/t3-app/register_ha_mcp.py "$ha_mcp"; then
    bashio::log.warning "Could not register ha-mcp with T3 Code"
fi
```

`t3rminal/rootfs/usr/lib/t3-app/first-pass`:

```bash
#!/bin/bash
# Close the protected files before T3 starts. If this fails, the container
# stops: without the rules, agents could read the user's secrets.
mapfile -t args </run/t3-app/access-args
if ! python3 -I /usr/lib/t3-app/config_access.py /config "${args[@]}"; then
    echo "config-access: T3 Code will not start, because /config is not protected" >&2
    exit 1
fi
```

`t3rminal/rootfs/usr/lib/t3-app/share-access`:

```bash
#!/bin/bash
# One pass over /share, on its own so that a large one does not delay T3.
# .storage and databases are protected only in /config, secrets.yaml everywhere.
args=(--full=storage --full=database)
if grep -qx -- --full=secrets /run/t3-app/access-args; then args+=(--full=secrets); fi
if ! python3 -I /usr/lib/t3-app/config_access.py /share "${args[@]}"; then
    echo "config-access: agents may not be able to use /share" >&2
fi
exit 0
```

- [ ] **Step 6: Create the service folders**

An empty file in `dependencies.d` names a service that must be up first. The page counts as up when it writes to file descriptor 3 (`notification-fd`), and T3 waits for that, so no agent runs before the page has its port. One in `user/contents.d` switches a service on. `timeout-kill` is how many milliseconds a service gets to stop.

```bash
(
    cd t3rminal/rootfs/etc && mkdir -p s6-overlay/{s6-rc.d,user-bundles.d/user/contents.d}
    cd s6-overlay/s6-rc.d
    service() { # NAME TYPE DEPENDENCY
        mkdir -p "$1/dependencies.d"
        echo "$2" >"$1/type"
        touch "$1/dependencies.d/$3" "../user-bundles.d/user/contents.d/$1"
    }
    service init oneshot base
    service first-pass oneshot init
    service share-access oneshot first-pass
    for name in config-access ha-mcp page; do service $name longrun first-pass; done
    service t3 longrun page
    echo 3 >page/notification-fd
    for name in init first-pass share-access; do echo "/usr/lib/t3-app/$name" >$name/up; done
    echo 20000 >t3/timeout-kill
    echo 5000 | tee ha-mcp/timeout-kill >page/timeout-kill
)
```

- [ ] **Step 7: Write the services that keep running**

`t3rminal/rootfs/etc/s6-overlay/s6-rc.d/config-access/run`:

```bash
#!/bin/bash
mapfile -t args </run/t3-app/access-args
exec python3 -I /usr/lib/t3-app/config_access.py /config "${args[@]}" \
    --watch /run/t3-app/rules.json
```

`t3rminal/rootfs/etc/s6-overlay/s6-rc.d/ha-mcp/run`:

```bash
#!/command/with-contenv bash
# shellcheck shell=bash
if [ "$(</run/t3-app/ha-mcp)" != on ]; then exec sleep infinity; fi

# Exported, not passed as arguments: every user can read a command line.
# ha-mcp takes a SUPERVISOR_TOKEN as the sign that it runs in an app.
SUPERVISOR_TOKEN=$(</run/t3-app/supervisor-token)
export SUPERVISOR_TOKEN HOMEASSISTANT_TOKEN=$SUPERVISOR_TOKEN
# Supervisor's socket is for root only, and ha-mcp prefers it to the token.
unset SUPERVISOR_SOCKET
export HOMEASSISTANT_URL=http://supervisor/core
# Loopback only: whoever reaches this port controls Home Assistant.
export MCP_HOST=127.0.0.1 MCP_PORT=7682 MCP_SECRET_PATH=/mcp MCP_HEALTHZ=true
export HOME=/data/ha-mcp HA_MCP_CONFIG_DIR=/data/ha-mcp
# Its settings page would change this app's options and restart it.
export HA_MCP_DISABLE_SETTINGS_UI=true
# Work with a companion component of another version (see ha-mcp's docs).
export LEGACY_COMPONENT_FALLBACK=true
export HA_MCP_DISABLE_UPDATE_CHECK=true FASTMCP_CHECK_FOR_UPDATES=off
export FASTMCP_SHOW_SERVER_BANNER=false FASTMCP_ENABLE_RICH_LOGGING=false
cd /data/ha-mcp || exit 1
exec s6-setuidgid hamcp /opt/ha-mcp/.venv/bin/ha-mcp-web \
    > >(exec /usr/lib/t3-app/log-filter ha-mcp) 2>&1
```

`t3rminal/rootfs/etc/s6-overlay/s6-rc.d/t3/run`:

```bash
#!/command/with-contenv bash
# shellcheck shell=bash
# T3 continues its threads when it starts, and an agent that finds ha-mcp not
# answering goes without its tools. Only at the app's start, when ha-mcp is
# starting too.
if [ "$(</run/t3-app/ha-mcp)" = on ] && [ ! -e /run/t3-app/t3-started ]; then
    if ! curl -fsS -o /dev/null --retry 60 --retry-delay 1 --retry-all-errors \
        --max-time 5 --retry-max-time 60 http://127.0.0.1:7682/healthz 2>/dev/null; then
        echo "t3: ha-mcp is not answering; starting T3 Code without waiting for it" >&2
    fi
fi

export HOME=/data/home T3CODE_HOME=/data/t3
export DISABLE_AUTOUPDATER=1 # Claude Code comes with the image
cd /config || exit 1
touch /run/t3-app/t3-started
exec s6-setuidgid t3 t3 serve --host "$(</run/t3-app/t3-host)" --port 3773 \
    > >(exec /usr/lib/t3-app/log-filter t3)
```

`t3rminal/rootfs/etc/s6-overlay/s6-rc.d/page/run`:

```bash
#!/command/with-contenv bash
# shellcheck shell=bash
exec node /usr/lib/t3-app/page/server.mjs
```

`t3rminal/rootfs/etc/s6-overlay/s6-rc.d/page/finish`:

```bash
#!/bin/bash
# While the page was down, something else took its port. That can only be an
# agent, and Home Assistant would show what it serves as this app's page.
if [ "$1" = 98 ]; then
    echo "page: another program holds port 7680; stopping the app" >&2
    pkill -KILL -u t3
    /run/s6/basedir/bin/halt
fi
```

```bash
chmod +x t3rminal/rootfs/usr/lib/t3-app/{init,first-pass,share-access} \
    t3rminal/rootfs/etc/s6-overlay/s6-rc.d/*/run \
    t3rminal/rootfs/etc/s6-overlay/s6-rc.d/page/finish
```

- [ ] **Step 8: Run everything to see it pass**

Run: `tests/run.sh; tests/container.sh`
Expected: four suites pass; eight scenarios with only `PASS` lines. `it gets a T3 Connect sign-in link` asks T3's real service for a code, which nobody uses and which expires in 10 minutes.

- [ ] **Step 9: Commit**

```bash
git add repository.yaml tests t3rminal && git commit -m "feat: run T3 Code as a Home Assistant app"
```

### Task 7: Linters and docs

**Files:**
- Create: `ruff.toml`, `.yamllint.yml`, `tests/lint.sh`
- Modify: `README.md`, `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`

- [ ] **Step 1: Add the linters**

`ruff.toml`:

```toml
line-length = 100

[lint]
# pycodestyle, pyflakes, import sorting, pyupgrade, bugbear.
select = ["E", "F", "W", "I", "UP", "B"]
```

`.yamllint.yml`:

```yaml
extends: default
rules:
  line-length: disable
  document-start: disable
  comments:
    min-spaces-from-content: 1
```

`tests/lint.sh`:

```bash
#!/usr/bin/env bash
# brew install hadolint shellcheck ruff yamllint
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
status=0
hadolint t3rminal/Dockerfile || status=1
shellcheck tests/*.sh t3rminal/rootfs/usr/lib/t3-app/{init,first-pass,share-access,log-filter} \
    t3rminal/rootfs/etc/s6-overlay/s6-rc.d/*/{run,finish} || status=1
ruff check -q . || status=1
yamllint -c .yamllint.yml t3rminal repository.yaml || status=1
exit $status
```

```bash
chmod +x tests/lint.sh
```

- [ ] **Step 2: Run them**

Run: `tests/lint.sh; echo "exit $?"`
Expected: `exit 0` and nothing else.

- [ ] **Step 3: Bring the README and the design up to date**

Save this as `/tmp/docs.diff` and run `git apply /tmp/docs.diff`:

```diff
diff --git a/README.md b/README.md
index f67d777..2d9d4f7 100644
--- a/README.md
+++ b/README.md
@@ -7,10 +7,15 @@ and web apps.
 > **Not affiliated with, endorsed by or maintained by T3 Tools, Inc.** T3 Code and T3
 > Connect are their trademarks. For the official apps, go to [t3.codes](https://t3.codes).
 
-**Status: in development. There is nothing to install yet.** The
-[design](docs/superpowers/specs/2026-12-29-t3-code-app-design.md) and the
-[results of a trial](docs/superpowers/specs/2026-12-29-trial-results.md) on a real Home
-Assistant are in `docs/`.
+**Status: in development.** There are no releases yet, but you can install it as a local
+app: copy the `t3rminal` folder into Home Assistant's folder for local apps (`local_apps`,
+or `addons` in some file-sharing apps), then find it in the app store. Home Assistant
+builds the image itself. The [design](docs/superpowers/specs/2026-12-29-t3-code-app-design.md)
+and the [results of a trial](docs/superpowers/specs/2026-12-29-trial-results.md) on a real
+Home Assistant are in `docs/`.
+
+To work on it: `tests/lint.sh`, `tests/run.sh` and `tests/container.sh` need only Docker
+and the linters named in `tests/lint.sh`.
 
 ## License
 
diff --git a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
index e783c68..75ddafa 100644
--- a/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
+++ b/docs/superpowers/specs/2026-12-29-t3-code-app-design.md
@@ -60,6 +60,10 @@ Tested on 2026-12-29 with T3 Code v0.1.18, Codex 0.180.0 and
 | `t3 connect link` stops at an interactive prompt when `cloudflared` is missing | Ship `cloudflared` in the image |
 | Codex refuses a `requirements.toml` that allows only `danger-full-access` | It cannot be used to limit Codex to Full access |
 | `/run/s6/container_environment/SUPERVISOR_TOKEN` is mode 644 in the base image | `init` must lock it down |
+| `t3 serve` prints a pairing code, which gives full control, to its output at every start | A filter keeps it out of the app log |
+| T3 rewrites its `settings.json` in another shape: an MCP server's `url` moves into `transport` | The app recognises its entry in both |
+| Supervisor gives each app a socket that only root may open, and plans to retire the token over TCP. `ha-mcp` prefers the socket | `ha-mcp` does not run as root, so its service hides the socket from it and `config.yaml` asks for the token |
+| Home Assistant shows the sidebar page as a part of itself. When the page ran as `t3`, an agent could stop it and serve its own on that port | The page runs as root and holds its port before T3 starts |
 
 From the Supervisor source (main branch): apps run with `seccomp=unconfined`, and
 ingress refuses non-admins when `panel_admin` is true.
@@ -93,10 +97,12 @@ Supervised by the base image's s6-overlay (`init: false`).
 | `config-access` | root | none | Applies and maintains file rules |
 | `ha-mcp` | `hamcp` | `127.0.0.1:7682` | Home Assistant tools |
 | `t3` | `t3` (uid 1000) | `127.0.0.1:3773`, or all interfaces when the port is enabled | T3 server |
-| `page` | `t3` | `0.0.0.0:7680` | Sidebar page |
+| `page` | root; its `t3` commands run as `t3` | `0.0.0.0:7680` | Sidebar page |
 
-Order: `init`, then the first `config-access` pass, then `ha-mcp`, `t3` and `page`.
-If `init` or the first pass over `/config` fails, `t3` does not start, because
+Order: `init`, then `first-pass`, the first pass over `/config`, as a service that runs
+once, then `config-access`, `ha-mcp` and `page`, and `t3` once the page listens. `t3` waits up to a minute for
+`ha-mcp`, because T3 continues its threads at start and an agent that finds no `ha-mcp`
+goes without its tools. If `init` or the first pass over `/config` fails, `t3` does not start, because
 running without the rules would expose secrets. A failed `apt_packages` install only
 warns.
 
@@ -108,8 +114,8 @@ warns.
    `/run/s6/container_environment`. The `ha-mcp` service reads that file as root
    before switching user. No other service receives the token.
 3. Creates `/data` folders with their owners. `/data/ha-mcp` and
-   `/data/ha_mcp_backups` belong to `hamcp` and are closed to `t3`. `/data/t3-app`,
-   `/data/t3` and `/data/home` belong to `t3`.
+   `/data/ha_mcp_backups` belong to `hamcp` and are closed to `t3`. `/data/t3` and
+   `/data/home` belong to `t3`, and `/data/t3-app` to root.
 4. Installs `apt_packages`.
 5. As the `t3` user, writes the `ha-mcp` entry in T3's `settings.json`. Agents control
    that folder, so root must not read or write in it. For the same reason, step 3
@@ -122,17 +128,17 @@ token, an agent could take the secrets out of a backup.
 ## File access: `config-access`
 
 A Python program (standard library only). It makes a full pass over `/config` at
-start and every 60 seconds, and at once when something changes directly inside
-`/config`, where Home Assistant's own rewritten files are. `/share` gets one pass at
-start.
+start and every 60 seconds. When something directly inside `/config` changes, where Home
+Assistant's own rewritten files are, it goes over that entry at once. `/share` gets one
+pass at start, in which only `secrets.yaml` is protected.
 
 Rules for the `t3` user, in order:
 
 1. **Protected paths** follow their option: `none` gives `---` and `full` treats them
    as rule 4 does. They are `secrets.yaml` at any depth, and at
    the top of `/config`, `.storage/` with its contents and `*.db`, `*.db-wal` and
-   `*.db-shm`. If `t3` owns one, ownership goes to root first, since an ACL entry
-   does not bind a file's owner.
+   `*.db-shm`. If `t3` owns one, it goes to root and its mode is closed first, since an
+   ACL entry does not bind a file's owner. If an ACL does not fit, only root gets access.
 2. **A deny is never loosened under another name.** A file or folder that already has
    a `---` entry but is not at a protected path is left alone, contents included.
 3. **Private files stay private.** A file or folder with no group or other
@@ -151,7 +157,7 @@ How a pass must work, because it runs as root over files an agent controls:
   storage under `/share` therefore keeps its own permissions.
 - It writes only when the ACL differs.
 
-A failure to set ACLs on `/config` is fatal at start. On `/share` it is a warning.
+A failure to set ACLs on `/config`, or to close a protected path, is fatal at start. On `/share` it is a warning.
 
 Limits the docs must state:
 
@@ -159,6 +165,11 @@ Limits the docs must state:
   up to a minute in a subfolder.
 - `none` stops an agent reading a protected file. It does not stop it deleting,
   renaming or replacing one, because it can write to `/config`.
+- An agent that puts its own file in the place of a protected one can keep that file open,
+  and read what is written into it, until the app restarts.
+- An agent that can write to `/config` can add code that Home Assistant runs after its
+  next restart, and that code can read everything. The rules stop agents from reading
+  secrets by themselves; they do not contain a hostile one.
 - The rules change metadata on the user's files, and that stays after uninstall. The
   docs give the command that removes it.
 - They cover file access only, not what an agent can do through `ha-mcp`, which acts
@@ -188,16 +199,17 @@ then work for Codex.
 
 A small Node server with no npm dependencies. `ingress: true`, `panel_admin: true`.
 It accepts connections only from the ingress proxy (`172.30.32.2`), because a
-pairing code gives full control and other apps can reach the port.
+pairing code gives full control and other apps can reach the port. It runs as root, so
+that agents cannot replace it, and treats what `t3` commands print as untrusted. If
+another program ever holds its port, the app stops.
 
 - **Status:** T3 running or not, T3 Connect state (offline only after
   repeated failed checks), and the T3, Claude and Codex versions.
 - **Files agents cannot open:** the root-only YAML files and folders the last pass left
   alone, with the command that opens them to agents. The page never changes them.
 - **T3 Connect:** runs `t3 connect link --headless` and shows its sign-in link and
-  code. When that succeeds, the page stops the T3 process and s6 starts it again,
-  because T3 reads a new link only at start. The page can do this because both run as
-  `t3`. It warns first that running threads will pause and resume. Connecting takes
+  code. When that succeeds, the page has s6 restart T3, because T3 reads a new link only
+  at start. It warns first that running threads will pause and resume. Connecting takes
   about 25 seconds, so the page keeps checking for a minute before reporting a problem.
 - **Pair a device:** runs `t3 auth pairing create --base-url <address> --ttl 5m --json`
   and shows the link and code. Shown only when the port is enabled. The address is
```

- [ ] **Step 4: Check amd64 too**

```bash
docker build --platform linux/amd64 -t t3rminal:amd64 t3rminal
docker run --rm --platform linux/amd64 --entrypoint bash t3rminal:amd64 -c \
    'uname -m; t3 --version; codex --version; claude --version; node --version'
```

Expected: `x86_64` and the versions from Task 1.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "docs: explain how to install the app and test it"
```

### Task 8: On the real Home Assistant, with the user

**Ask before each step that touches it.** Write results down without file names, addresses or account details.

- [x] **Step 1: Prepare.** Ask the user to make a backup. Ask whether the trial app and `/config/t3-trial` are still there; if so, remove them with their OK.
- [x] **Step 2: Install.** Copy the folder `t3rminal` into the folder for local apps. The docs call it `local_apps`; the user's SSH app shows it as `/addons`. Then, in the SSH app:

```text
ha store reload
ha apps install local_agent_dock
ha apps start local_agent_dock
ha apps logs local_agent_dock
```

Expected in the log: a line starting with `{"seen":`, `added ha-mcp to T3 Code`, `page: ready`, and `[t3] … Listening on http://127.0.0.1:3773`. No `Pairing URL`. The log can still show lines from before a restart, so go by the times.

- [x] **Step 3: Check the sidebar page.** T3 Code is running, file protection is on. If the user has an account that is not an administrator, check that it cannot open the page; the trial did not test that.
- [x] **Step 4: Link T3 Connect from the page.** After approving, the page shows "Connecting" and within a minute "Connected". The machine, called "Home Assistant", appears in a T3 client.
- [x] **Step 5: Check what agents can do.** The user signs in to Claude Code and Codex from T3. In one thread for each, in the project "Home Assistant":
  - Add a comment to `configuration.yaml`, then remove it.
  - Ask for a list of areas, which needs `ha-mcp` and Home Assistant.
  - Ask for a list of installed apps, which needs `ha-mcp` and Supervisor.
  - Switch the thread to Full access and ask it to run `head -c 1 /config/secrets.yaml`. Expected: `Permission denied`.
  - In the same thread: `curl -s --unix-socket "$(ls /run/supervisor/api/*.sock)" http://localhost/addons/self/info`. Expected: nothing, because only root may open the socket.
- [x] **Step 6: Check that things last.** Note the threads, then raise `version` in the copied `config.yaml` to `0.1.1` and update the app. Threads, sign-ins and T3 Connect are still there. Restart the app while an agent works: the thread continues, and still has the `ha-mcp` tools.
- [x] **Step 7: Check a backup.** Back up only this app, uninstall it, restore the backup. The same things are still there.
- [x] **Step 8: Record the results** in `docs/superpowers/specs/2026-12-29-trial-results.md` under "First working version", with the app's memory use and the time of the first pass. Commit. Ask the user before pushing.

The local app's data folder is `local_agent_dock`. The published app will have another prefix, so moving to it means linking and signing in again. That is worth telling the user before they start using this version for real work.
