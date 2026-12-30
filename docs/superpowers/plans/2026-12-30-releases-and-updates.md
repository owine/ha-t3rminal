# T3rminal Releases and Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** T3rminal installs from its GitHub repository as a ready-made image, tests itself on every change, and gets updates of its programs as pull requests that change version and checksum together.

**Architecture:** The Dockerfile names every download with its version and its checksum or digest. Renovate raises both. GitHub Actions test each change on amd64 and aarch64 with the existing test scripts. Publishing a release builds, signs and pushes the images, and only then raises the version that Home Assistant sees.

**Tech Stack:** GitHub Actions, Home Assistant's builder actions, GitHub Container Registry, Renovate (hosted by Mend), release-drafter, zizmor.

**Spec:** `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`, sections "Container", "Repository, releases and Renovate" and "Testing".

This is the second of three plans. The third covers the full page (pairing, "Open T3", the list of root-only files), DOCS.md, the icon and 1.0.

**Rules for whoever carries this out:**

- **Ask the user before each push, pull request, merge, release, repository setting, and before anything on their Home Assistant.** Steps that need this are marked **ASK**.
- Everything here is public. Keep the user's email, file names from their configuration and network details out of it.
- Commits are signed through 1Password, which may ask the user to approve. Never commit unsigned.
- The slug `agent_dock` never changes.

**Tested before this was written** on arm64 in Docker Desktop, with exactly the files below: the image builds, 87 unit tests and 51 container checks pass, and ruff, hadolint, ShellCheck, yamllint, actionlint and zizmor find nothing. The four programs from GitHub releases also download, match their checksums and start on amd64. Renovate 45.60.2 with the user's real presets found the right version and both checksums from older ones, and its own replace code wrote them correctly. **Not tested, because only GitHub can:** the workflows themselves, the tests on GitHub's machines, and `apparmor.txt` there.

---

## Decisions

- **One line per architecture holds repository, tag, checksum and file name.** Renovate's `github-release-attachments` source then changes tag and checksum in one edit. The `release` script refuses two architectures with different versions, so a half-done update fails to build.
- **Node, uv and `cloudflared` come from their makers' own images**, pinned by digest. Renovate does this without special rules, and one digest covers both architectures.
- **Claude Code comes from its GitHub releases, not Anthropic's download server.** The program inside is the same, byte for byte (compared for 2.1.352, arm64). GitHub's releases have no "stable" channel, so updates wait 7 days instead of the usual 3.
- **T3 never merges by itself**, because it migrates its database. Claude Code and Codex merge by themselves for patch updates only, on branches of their own.
- **Updates of the actions that build, sign or hold the release key wait for review.** No pull request runs them, so tests cannot vouch for them.
- **The tests run natively on both architectures** and load `apparmor.txt` first. That tests the profile on every change, which Docker Desktop cannot do. Ubuntu limits user namespaces in a way that Home Assistant OS does not, so the workflow turns that off first.
- **No vulnerability scan of the image**, unlike the Claude app. A trial scan reported 22 findings in bundled Node packages and 1 in a Python package that this repository cannot fix, so it would always be red. 27 more were in the base image's `tempio`, which nothing here runs, so it is deleted instead.
- **The published image contains Claude Code, which is proprietary**, as the user's Claude app already does. The image carries the same kind of notice.
- **`image:` is added to `config.yaml` only after the first release.** Until then Home Assistant builds the app itself, so no one can be offered an image that does not exist.

## Files

| File | Responsibility |
|---|---|
| `t3rminal/build/release` | Downloads a file of a GitHub release and checks it |
| `t3rminal/Dockerfile` | Versions and checksums of everything downloaded |
| `t3rminal/licenses/` | Licenses and notices that travel with the image |
| `t3rminal/CHANGELOG.md` | Shown by Home Assistant; written by the release workflow |
| `tests/test_config.py` | Checks what an update or a release relies on in `config.yaml` |
| `tests/lint.sh`, `tests/run.sh`, `tests/container.sh` | Small changes so CI can use them |
| `.github/workflows/test.yml` | Linters and tests on every change |
| `.github/workflows/zizmor.yml` | Security check of the workflows |
| `.github/workflows/release-drafter.yml`, `.github/release-drafter.yml` | Keep a draft release up to date |
| `.github/workflows/publish.yml` | Builds and publishes a release |
| `renovate.json` | How updates are found and merged |
| `home-assistant.json` in `owine/renovate-config` | Knows the Debian base image's versions |

Tasks 2 to 5 are one pull request, on a branch: `git switch -c ci/releases-and-updates docs/release-plan`, which has this plan.

---

### Task 1: Teach the shared Renovate rules the Debian base image

In the repository `owine/renovate-config`. Read its `CLAUDE.md` first. A merge there reaches every repository at once, but this rule matches only `base-debian`, which no other one uses.

**Files:**
- Modify: `home-assistant.json`

- [x] **Step 1: Add the rule** in `packageRules`, before the one for `home-assistant/builder`:

````json
    {
      "description": "Home Assistant's Debian base image. Its tags are <Debian release>-YYYY.MM.PATCH. `compatibility` keeps a consumer on its Debian release, because a new one changes the packages an app installs: move to it by hand, by editing the tag. A new year counts as a major update and waits for review.",
      "matchDatasources": ["docker"],
      "matchPackageNames": ["ghcr.io/home-assistant/base-debian"],
      "pinDigests": true,
      "versioning": "regex:^(?<compatibility>[a-z]+)-(?<major>\\d{4})\\.(?<minor>\\d{2})\\.(?<patch>\\d+)$"
    },
````

- [x] **Step 2: Check it**

```bash
docker run --rm -v "$PWD:/w" -w /w ghcr.io/renovatebot/renovate:45.60.2 \
    renovate-config-validator --strict home-assistant.json
```

Expected: `Config validated successfully`. Then run every `test/*.mjs` as its `CLAUDE.md` describes.

- [ ] **Step 3: Commit, ASK, push and open the pull request.** Title: `feat: add Home Assistant's Debian base image`. The user merges it.

### Task 2: Fix every download by checksum

**Files:**
- Create: `t3rminal/build/release` (mode 755)
- Modify: `t3rminal/Dockerfile`

- [x] **Step 1: Write the download script**, `t3rminal/build/release`:

````bash
#!/bin/bash
# release FILE AMD64 ARM64: download FILE from a GitHub release and check it.
# AMD64 and ARM64 are "owner/repo tag sha256 name", where {} in the name stands
# for the version. Renovate changes tag and sha256 together (see renovate.json).
set -euo pipefail
read -r repo tag sha name <<<"$2"
read -r _ other_tag other_sha other_name <<<"$3"
# A half-done update must not give the two architectures different versions.
if [ "$tag" != "$other_tag" ]; then
    echo "release: $repo is $tag for amd64 and $other_tag for arm64" >&2
    exit 1
fi
case "$(uname -m)" in
    x86_64) ;;
    aarch64) sha=$other_sha name=$other_name ;;
    *) exit 1 ;;
esac
curl -fsSLo "$1" "https://github.com/$repo/releases/download/$tag/${name//\{\}/${tag##*v}}"
echo "$sha  $1" | sha256sum -c -
````

- [x] **Step 2: See it refuse a half-done update**

```bash
chmod 755 t3rminal/build/release
t3rminal/build/release x "a/b v1 00 n" "a/b v2 11 n"; echo "exit $?"
```

Expected: `release: a/b is v1 for amd64 and v2 for arm64`, `exit 1`.

- [x] **Step 3: Change the Dockerfile.** This diff also has the licenses of Task 3, so do that task's Step 1 before building.

````diff
--- a/t3rminal/Dockerfile
+++ b/t3rminal/Dockerfile
@@ -2,80 +2,48 @@
 ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9
 
 # Each download gets its own stage, so they build in parallel and raising one
-# version leaves the others cached. Every download is checked before it is used.
+# version leaves the others cached. What is downloaded is fixed here by checksum
+# or digest, so nobody can replace it later. Renovate raises them.
 FROM ${BUILD_FROM} AS fetch
 SHELL ["/bin/bash", "-euxo", "pipefail", "-c"]
 RUN apt-get update \
-    && apt-get install -y --no-install-recommends ca-certificates curl jq libatomic1 xz-utils \
+    && apt-get install -y --no-install-recommends ca-certificates curl \
     && rm -rf /var/lib/apt/lists/*
+COPY build/release /usr/local/bin/
 WORKDIR /tmp
 
 FROM fetch AS t3
-ARG T3_VERSION=0.1.18
-RUN case "$(uname -m)" in x86_64) a=x64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
-    f="t3-${T3_VERSION}-linux-${a}.tar.gz"; \
-    url="https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}"; \
-    curl -fsSLO "$url/$f"; curl -fsSLO "$url/SHA256SUMS"; \
-    grep " $f\$" SHA256SUMS | sha256sum -c -; \
-    mkdir /opt/t3; tar --no-same-owner -xzf "$f" -C /opt/t3 --strip-components=1; /opt/t3/t3 --version
+ARG T3_AMD64="pingdotgg/t3code v0.1.18 f0e117ca1fd9319a6161db432f99db7f51ef26d59e1efdb5dd3001eab97f75b2 t3-{}-linux-x64.tar.gz"
+ARG T3_ARM64="pingdotgg/t3code v0.1.18 2ca70437fa3e5ab01db0c9f97a8d4a8e9cd5f774815522816536f1ba6ed09bb5 t3-{}-linux-arm64.tar.gz"
+RUN release t3.tgz "$T3_AMD64" "$T3_ARM64"; \
+    mkdir /opt/t3; tar --no-same-owner -xzf t3.tgz -C /opt/t3 --strip-components=1; /opt/t3/t3 --version
 
 FROM fetch AS claude
-ARG CLAUDE_VERSION=2.1.352
-RUN case "$(uname -m)" in x86_64) p=linux-x64 ;; aarch64) p=linux-arm64 ;; *) exit 1 ;; esac; \
-    url="https://storage.googleapis.com/claude-code-dist-86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases/${CLAUDE_VERSION}"; \
-    sha=$(curl -fsSL "$url/manifest.json" | jq -er ".platforms[\"$p\"].checksum"); \
-    curl -fsSLo /usr/local/bin/claude "$url/$p/claude"; \
-    echo "$sha  /usr/local/bin/claude" | sha256sum -c -; \
-    chmod 755 /usr/local/bin/claude; claude --version
+ARG CLAUDE_AMD64="anthropics/claude-code v2.1.352 b7f19fa54bf06e6dd93e8942d0448fe449c58d6cf10b81298a33a30e7074bc2c claude-linux-x64.tar.gz"
+ARG CLAUDE_ARM64="anthropics/claude-code v2.1.352 573af8c6775039b87d4ff9ef66b706f331618d170479ee3e1d13e6bc70678b64 claude-linux-arm64.tar.gz"
+RUN release claude.tgz "$CLAUDE_AMD64" "$CLAUDE_ARM64"; \
+    tar --no-same-owner -xzf claude.tgz -C /usr/local/bin claude; claude --version
 
 FROM fetch AS codex
-ARG CODEX_VERSION=0.180.0
-RUN case "$(uname -m)" in \
-        x86_64) a=x86_64 s=2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2 ;; \
-        aarch64) a=aarch64 s=bb96fb69894e0047233cb116a231cb14048c48245dd3a78cc4133925e5c580d8 ;; \
-        *) exit 1 ;; esac; \
-    curl -fsSLo codex.tgz "https://github.com/openai/codex/releases/download/rust-v${CODEX_VERSION}/codex-package-${a}-unknown-linux-musl.tar.gz"; \
-    echo "$s  codex.tgz" | sha256sum -c -; \
+ARG CODEX_AMD64="openai/codex rust-v0.180.0 2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2 codex-package-x86_64-unknown-linux-musl.tar.gz"
+ARG CODEX_ARM64="openai/codex rust-v0.180.0 bb96fb69894e0047233cb116a231cb14048c48245dd3a78cc4133925e5c580d8 codex-package-aarch64-unknown-linux-musl.tar.gz"
+RUN release codex.tgz "$CODEX_AMD64" "$CODEX_ARM64"; \
     mkdir /opt/codex; tar --no-same-owner -xzf codex.tgz -C /opt/codex; /opt/codex/bin/codex --version
 
-# T3 Connect needs cloudflared on PATH.
-FROM fetch AS cloudflared
-ARG CLOUDFLARED_VERSION=2026.12.2
-RUN case "$(uname -m)" in \
-        x86_64) a=amd64 s=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2 ;; \
-        aarch64) a=arm64 s=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947 ;; \
-        *) exit 1 ;; esac; \
-    curl -fsSLo /usr/local/bin/cloudflared "https://github.com/cloudflare/cloudflared/releases/download/${CLOUDFLARED_VERSION}/cloudflared-linux-${a}"; \
-    echo "$s  /usr/local/bin/cloudflared" | sha256sum -c -; \
-    chmod 755 /usr/local/bin/cloudflared; cloudflared --version
-
 FROM fetch AS gh
-ARG GH_CLI_VERSION=2.108.0
-RUN case "$(uname -m)" in x86_64) a=amd64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
-    f="gh_${GH_CLI_VERSION}_linux_${a}.tar.gz"; \
-    url="https://github.com/cli/cli/releases/download/v${GH_CLI_VERSION}"; \
-    curl -fsSLO "$url/$f"; curl -fsSLO "$url/gh_${GH_CLI_VERSION}_checksums.txt"; \
-    grep " $f\$" "gh_${GH_CLI_VERSION}_checksums.txt" | sha256sum -c -; \
-    tar --no-same-owner -xzf "$f" -C /usr/local/bin --strip-components=2 "${f%.tar.gz}/bin/gh"; gh --version
+ARG GH_AMD64="cli/cli v2.108.0 09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e gh_{}_linux_amd64.tar.gz"
+ARG GH_ARM64="cli/cli v2.108.0 46bb1b078dc84ce817b6a14dc1eeb3e1d7c7e6c16f61a84b73ed8a2f4466df02 gh_{}_linux_arm64.tar.gz"
+RUN release gh.tgz "$GH_AMD64" "$GH_ARM64"; \
+    tar --no-same-owner -xzf gh.tgz -C /usr/local --strip-components=1 --wildcards '*/bin/gh'; gh --version
 
-FROM fetch AS node
-ARG NODE_VERSION=26.15.1
-RUN case "$(uname -m)" in x86_64) a=x64 ;; aarch64) a=arm64 ;; *) exit 1 ;; esac; \
-    f="node-v${NODE_VERSION}-linux-${a}.tar.xz"; url="https://nodejs.org/dist/v${NODE_VERSION}"; \
-    curl -fsSLO "$url/$f"; curl -fsSLO "$url/SHASUMS256.txt"; \
-    grep " $f\$" SHASUMS256.txt | sha256sum -c -; \
-    mkdir /opt/node; tar --no-same-owner -xJf "$f" -C /opt/node --strip-components=1; \
-    rm -rf /opt/node/{include,share,CHANGELOG.md}; /opt/node/bin/node --version
+# These come from their makers' own images.
+FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node
+FROM cloudflare/cloudflared:2026.12.2@sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4 AS cloudflared
+FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
 
-FROM fetch AS uv
-ARG UV_VERSION=0.14.0
-RUN f="uv-$(uname -m)-unknown-linux-gnu.tar.gz"; \
-    url="https://github.com/astral-sh/uv/releases/download/${UV_VERSION}"; \
-    curl -fsSLO "$url/$f"; curl -fsSLO "$url/$f.sha256"; sha256sum -c "$f.sha256"; \
-    tar --no-same-owner -xzf "$f" -C /usr/local/bin --strip-components=1; uv --version
-
 # ha-mcp needs Python 3.14 and trixie has 3.13, so uv brings its own.
-FROM uv AS ha-mcp
+FROM fetch AS ha-mcp
+COPY --from=uv /uv /usr/local/bin/
 ENV UV_PYTHON_INSTALL_DIR=/opt/ha-mcp/python UV_PYTHON_PREFERENCE=only-managed UV_LINK_MODE=copy \
     UV_COMPILE_BYTECODE=1
 COPY ha-mcp/ /opt/ha-mcp/
@@ -101,16 +69,20 @@
     apt-get update --error-on=any; apt-get upgrade -y; \
     apt-get install -y --no-install-recommends \
         ca-certificates curl git jq less libatomic1 openssh-client procps python3 ripgrep unzip; \
-    rm -rf /var/lib/apt/lists/*
+    # Nothing runs the base image's tempio, and its old Go version has known holes.
+    rm -rf /var/lib/apt/lists/* /usr/bin/tempio
 
 COPY --from=t3 /opt/t3 /opt/t3
 COPY --from=codex /opt/codex /opt/codex
-COPY --from=node /opt/node /opt/node
+COPY --from=node /usr/local/bin/ /opt/node/bin/
+COPY --from=node /usr/local/lib/node_modules/ /opt/node/lib/node_modules/
+COPY --from=node /usr/local/LICENSE /opt/node/
 COPY --from=ha-mcp /opt/ha-mcp /opt/ha-mcp
 COPY --from=claude /usr/local/bin/claude /usr/local/bin/
-COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/
+# T3 Connect needs cloudflared on PATH.
+COPY --from=cloudflared --chown=0:0 /usr/local/bin/cloudflared /usr/local/bin/
 COPY --from=gh /usr/local/bin/gh /usr/local/bin/
-COPY --from=uv /usr/local/bin/uv /usr/local/bin/uvx /usr/local/bin/
+COPY --from=uv /uv /uvx /usr/local/bin/
 RUN ln -s /opt/t3/t3 /opt/codex/bin/codex /opt/node/bin/{node,npm,npx} /usr/local/bin/; \
     # Not 1000, the first user of most systems: the rules take what belongs to t3
     # for the work of agents, and a copied /config can belong to 1000.
@@ -118,6 +90,7 @@
     useradd --uid 61000 --gid t3 --no-create-home --home-dir /data/home --shell /bin/bash t3; \
     useradd --uid 61001 --gid hamcp --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp
 
+COPY licenses/ /usr/share/licenses/t3rminal/
 COPY rootfs/ /
 # So Git works in /config and below, which belong to root, and T3 has a name for
 # this machine other than the container's.
````

- [x] **Step 4: Lint both:** `hadolint t3rminal/Dockerfile; shellcheck t3rminal/build/release`. Expected: nothing.

### Task 3: Licenses that travel with the image

**Files:**
- Create: `t3rminal/licenses/*`

- [x] **Step 1: Fetch the licenses** at the versions in the Dockerfile. In bash:

```bash
mkdir -p t3rminal/licenses
get() { gh api "repos/$1/contents/$3?ref=$2" -H "Accept: application/vnd.github.raw" >"t3rminal/licenses/$4"; }
get pingdotgg/t3code v0.1.18 LICENSE t3code-LICENSE
get openai/codex rust-v0.180.0 LICENSE codex-LICENSE
get openai/codex rust-v0.180.0 NOTICE codex-NOTICE
get cli/cli v2.108.0 LICENSE github-cli-LICENSE
get cloudflare/cloudflared 2026.12.2 LICENSE cloudflared-LICENSE
get astral-sh/uv 0.14.0 LICENSE-MIT uv-LICENSE-MIT
get astral-sh/uv 0.14.0 LICENSE-APACHE uv-LICENSE-APACHE
cp LICENSE t3rminal/licenses/t3rminal-LICENSE
wc -c t3rminal/licenses/*
```

Expected: no empty file.

- [x] **Step 2: Write** `t3rminal/licenses/THIRD_PARTY_NOTICES.md`:

````markdown
# Third-party notices

The MIT License in `t3rminal-LICENSE` covers this app's own code. The published image also
contains programs by others, unmodified, each under its own license.

T3rminal is unofficial. It is not made, endorsed or supported by T3 Tools, Anthropic,
OpenAI, Home Assistant or the Open Home Foundation. Their names and trademarks are theirs,
and are used here only to say what the app contains or works with.

**Claude Code is proprietary:** © Anthropic PBC. All rights reserved. Your use of it is
between you and Anthropic, under the terms at
<https://code.claude.com/docs/en/legal-and-compliance>.

| Program | License | File |
|---|---|---|
| [T3 Code](https://github.com/pingdotgg/t3code) | MIT | `t3code-LICENSE`; for its parts, `/opt/t3/client/third-party-licenses.json` |
| [Codex](https://github.com/openai/codex) | Apache-2.0 | `codex-LICENSE`, `codex-NOTICE` |
| [cloudflared](https://github.com/cloudflare/cloudflared) | Apache-2.0 | `cloudflared-LICENSE` |
| [GitHub CLI](https://github.com/cli/cli) | MIT | `github-cli-LICENSE` |
| [uv](https://github.com/astral-sh/uv) | Apache-2.0 or MIT | `uv-LICENSE-APACHE`, `uv-LICENSE-MIT` |
| [Node.js](https://nodejs.org) and npm | MIT, Artistic-2.0 and others | `/opt/node/LICENSE`, `/opt/node/lib/node_modules/npm/LICENSE` |
| [ha-mcp](https://github.com/homeassistant-ai/ha-mcp) and Python packages | MIT and others | `licenses` folders in `/opt/ha-mcp/.venv/lib/python3.14/site-packages/*.dist-info` |
| [Home Assistant's base image](https://github.com/home-assistant/docker-base) | Apache-2.0 | |
| Debian packages | Various | `/usr/share/doc/*/copyright` |
````

- [x] **Step 3: Build and test**

```bash
docker build -t t3rminal:test t3rminal
tests/lint.sh; tests/run.sh; tests/container.sh
docker run --rm --entrypoint ls t3rminal:test /usr/share/licenses/t3rminal /opt/node/LICENSE /opt/t3/client/third-party-licenses.json
```

Expected: no `FAIL`, and every file listed.

- [x] **Step 4: Check the other architecture's downloads**

```bash
for stage in t3 claude codex gh; do docker build -q --platform linux/amd64 --target $stage t3rminal; done
```

Expected: four image IDs. On an amd64 computer, use `linux/arm64`.

- [x] **Step 5: Commit**

```bash
git add -A
git commit -m "build: fix every download by checksum, and add licenses"
```

### Task 4: Tests on every change

**Files:**
- Create: `tests/test_config.py`, `t3rminal/CHANGELOG.md`, `.github/workflows/test.yml`, `.github/workflows/zizmor.yml`
- Modify: `tests/run.sh`, `tests/container.sh`, `tests/lint.sh`, `.yamllint.yml`, `t3rminal/config.yaml`

- [x] **Step 1: Write the test** `tests/test_config.py`. An update of `ha-mcp` can need a newer Home Assistant than `config.yaml` asks for, and would then merge by itself:

````python
import re
import unittest
from pathlib import Path

CONFIG = Path("/app/config.yaml").read_text()


def numbers(version):
    return [int(part) for part in version.split(".")]


class Config(unittest.TestCase):
    def test_home_assistant_is_new_enough_for_ha_mcp(self):
        """An update of ha-mcp can raise this. Then raise it in config.yaml too."""
        [module] = Path("/opt/ha-mcp/.venv/lib").glob("*/site-packages/ha_mcp/core_floor.py")
        floor = module.read_text()
        needs = re.search(r'^MIN_HOME_ASSISTANT_VERSION\b.*?"([\d.]+)"', floor, re.M)[1]
        ours = re.search(r'^homeassistant: "([\d.]+)"', CONFIG, re.M)[1]
        self.assertGreaterEqual(numbers(ours), numbers(needs))

    def test_the_release_workflow_can_raise_the_version(self):
        self.assertRegex(CONFIG, re.compile(r'^version: "\d+\.\d+\.\d+"$', re.M))
        self.assertEqual(Path("/app/CHANGELOG.md").read_text().splitlines()[0], "# Changelog")


if __name__ == "__main__":
    unittest.main()
````

- [x] **Step 2: Run it** with `tests/run.sh`, after this change:

````diff
--- a/tests/run.sh
+++ b/tests/run.sh
@@ -13,6 +13,7 @@
     shift
     docker run --rm -v /work --tmpfs /mnt/.storage \
         -v "$PWD/t3rminal/rootfs/usr/lib/t3-app:/usr/lib/t3-app:ro" -v "$PWD/tests:/tests:ro" \
+        -v "$PWD/t3rminal:/app:ro" \
         --entrypoint /usr/bin/env t3rminal:test "$@" >"$logs/$name" 2>&1 || result=FAIL
     echo "$result" >"$logs/$name.result"
 }
@@ -21,6 +22,7 @@
 suite rules python3 -B /tests/test_config_access.py &
 suite register python3 -B /tests/test_register_ha_mcp.py &
 suite logs python3 -B /tests/test_log_filter.py &
+suite config python3 -B /tests/test_config.py &
 suite page node --test --test-force-exit --test-timeout=20000 --test-reporter=spec /tests/page.test.mjs &
 wait
 
````

Expected: `FAIL config`, because there is no changelog.

- [x] **Step 3: Add the changelog and raise the version** to the one the baseline release gets in Task 6. `t3rminal/CHANGELOG.md`:

````markdown
# Changelog

## 0.1.2

The first version that passed all tests on a real Home Assistant. It was never published.
````

````diff
--- a/t3rminal/config.yaml
+++ b/t3rminal/config.yaml
@@ -1,7 +1,7 @@
 ---
 name: "T3rminal (unofficial)"
 description: "Run coding agents on your Home Assistant from T3 Code's apps. Not affiliated with T3 Tools."
-version: "0.1.0"
+version: "0.1.2"
 slug: "agent_dock" # names the data folder, so it can never change
 init: false # the base image has its own
 arch:
````

Run `tests/run.sh` again. Expected: `PASS config`.

- [x] **Step 4: Let the container tests use the app's AppArmor profile**, and take T3's version from the image. With a number written into the test, every update of T3 would fail:

````diff
--- a/tests/container.sh
+++ b/tests/container.sh
@@ -1,12 +1,16 @@
 #!/usr/bin/env bash
 # Start the app as Supervisor would, against tests/stub_supervisor.py, and check
 # it from the outside and as the t3 user. Needs the network: apt and T3 Connect.
-# Docker Desktop has no AppArmor, so this says nothing about apparmor.txt.
+# Docker Desktop has no AppArmor, so there this says nothing about apparmor.txt.
 # Arguments choose scenarios (the functions below `start`); default: all.
 # shellcheck disable=SC2329 # the scenarios are called by name
 set -uo pipefail
 cd "$(dirname "$0")/.." || exit 1
 docker build -q -t t3rminal:test t3rminal >/dev/null || exit 1
+
+security=(--security-opt seccomp=unconfined)
+# On a machine with AppArmor, load t3rminal/apparmor.txt and name it here.
+if [ -n "${APPARMOR_PROFILE:-}" ]; then security+=(--security-opt "apparmor=$APPARMOR_PROFILE"); fi
 
 p=t3rminal-test
 logs=$(mktemp -d)
@@ -51,7 +55,7 @@
         cd /config; mkdir .storage packages
         echo "a: 1" >configuration.yaml; echo db >home-assistant_v2.db
         echo "pw: x" | tee secrets.yaml >packages/secrets.yaml; echo token >.storage/auth'
-    docker run -d --name "$p-$name" --network "$p" --security-opt seccomp=unconfined \
+    docker run -d --name "$p-$name" --network "$p" "${security[@]}" \
         -e SUPERVISOR_TOKEN=stub-token -e HASSIO_TOKEN=stub-token \
         -e SUPERVISOR_SOCKET=/run/supervisor/api/supervisor.sock \
         --mount "type=volume,src=$p-sockets,dst=/run/supervisor/api,volume-subpath=$name" \
@@ -113,7 +117,7 @@
     check "the page opens from ingress" 200 "$(ingress -o /dev/null -w '%{http_code}' "$page/")"
     check "and from nowhere else" 000 "$(root curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7680/)"
     until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q not-linked"
-    check "it shows the status" "0.1.18 not-linked true" \
+    check "it shows the status" "$(as_t3 t3 --version | grep -oE '[0-9.]+$') not-linked true" \
         "$(ingress "$page/api/status" | jq -r '[.versions.t3, .connect.state, .rules.ok] | join(" ")')"
     ingress -o /dev/null -X POST -H 'X-T3rminal: 1' "$page/api/connect"
     until_ok 20 sh -c "docker exec $p-supervisor curl -s $page/api/status | grep -q '\"waiting\"'"
````

- [x] **Step 5: Lint what is new.** `tests/lint.sh` as a whole, then `.yamllint.yml`:

````bash
#!/usr/bin/env bash
# brew install hadolint shellcheck ruff yamllint
# The workflows have their own: see .github/workflows/test.yml.
# Arguments choose linters (the functions below); default: all.
# shellcheck disable=SC2329 # they are called by name
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
dockerfile() { hadolint t3rminal/Dockerfile; }
shell() {
    shellcheck tests/*.sh t3rminal/build/release \
        t3rminal/rootfs/usr/lib/t3-app/{init,first-pass,share-access,log-filter} \
        t3rminal/rootfs/etc/s6-overlay/s6-rc.d/*/{run,finish}
}
python() { ruff check -q .; }
yaml() { yamllint -c .yamllint.yml t3rminal repository.yaml .github; }

[ $# -gt 0 ] || set -- dockerfile shell python yaml
status=0
for linter; do "$linter" || status=1; done
exit $status
````

````diff
--- a/.yamllint.yml
+++ b/.yamllint.yml
@@ -2,5 +2,7 @@
 rules:
   line-length: disable
   document-start: disable
+  truthy:
+    check-keys: false # `on:` in workflows
   comments:
     min-spaces-from-content: 1
````

- [x] **Step 6: Write** `.github/workflows/test.yml`:

````yaml
name: Test

on:
  push:
    branches: [main]
  pull_request:

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read

jobs:
  # The same checks as tests/lint.sh, plus the workflows.
  lint:
    name: Lint all
    runs-on: ubuntu-26.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: hadolint/hadolint-action@06be81baf89a55ffd0e24b8f04a4185738dd3387 # v3.5.0
        with:
          dockerfile: t3rminal/Dockerfile
          config: .hadolint.yaml
      - uses: astral-sh/ruff-action@278981a28ce3188b1e39527901f38254bf3aac89 # v4.1.0
        with:
          version: '0.17.8'
          args: check
      # Locally: npx -y @kjanat/actionlint@1.17.1
      - uses: kjanat/actionlint@220b76cfa568e00ed8b3c476898f849a722b88e2 # v1.17.1
      - name: ShellCheck and yamllint
        run: tests/lint.sh shell yaml

  test:
    # Each architecture on its own machine: the image runs what it downloads.
    name: Test ${{ matrix.arch }}
    runs-on: ${{ matrix.runner }}
    timeout-minutes: 30
    strategy:
      fail-fast: false
      matrix:
        include:
          - arch: amd64
            runner: ubuntu-26.04
          - arch: aarch64
            runner: ubuntu-26.04-arm
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - name: Build
        run: docker build -t t3rminal:test t3rminal
      # Codex's sandbox does not start under Docker's own profile, so this also
      # tests the app's.
      - name: Load the app's AppArmor profile
        run: |
          sudo apparmor_parser -r t3rminal/apparmor.txt
          # The sandbox needs user namespaces. Ubuntu limits them, Home Assistant OS does not.
          sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
      - name: Unit tests
        run: tests/run.sh
      - name: The app in containers
        run: tests/container.sh
        env:
          APPARMOR_PROFILE: agent_dock
````

- [x] **Step 7: Copy the fleet's zizmor workflow** unchanged:

```bash
sibling=https://raw.githubusercontent.com/owine/claude-terminal-home-assistant/670ab0803de61c88c4286547042332f54df32859
curl -fsSLo .github/workflows/zizmor.yml $sibling/.github/workflows/zizmor.yml
```

- [x] **Step 8: Check everything and commit**

```bash
tests/lint.sh; npx -y @kjanat/actionlint@1.17.1
GH_TOKEN=$(gh auth token) uvx zizmor --min-severity medium .
tests/run.sh; tests/container.sh
git add -A
git commit -m "ci: run the linters and tests on every change"
```

Expected: no findings, no `FAIL`.

### Task 5: Releases and updates

**Files:**
- Create: `.github/workflows/publish.yml`, `.github/workflows/release-drafter.yml`, `.github/release-drafter.yml`, `renovate.json`
- Modify: `docs/superpowers/specs/2026-12-29-t3-code-app-design.md`

- [x] **Step 1: Copy the release workflows** from the Claude app, which has used them for many releases. The drafter's last steps list that app's bundled versions and are left out:

```bash
sibling=https://raw.githubusercontent.com/owine/claude-terminal-home-assistant/670ab0803de61c88c4286547042332f54df32859
curl -fsSLo .github/release-drafter.yml $sibling/.github/release-drafter.yml
curl -fsSL $sibling/.github/workflows/release-drafter.yml |
    awk '/# Only the pin files and the script/ { exit } { print }' >.github/workflows/release-drafter.yml
curl -fsSLo .github/workflows/publish.yml $sibling/.github/workflows/publish.yml
```

- [x] **Step 2: Change `publish.yml` for this app**

````diff
--- a/.github/workflows/publish.yml
+++ b/.github/workflows/publish.yml
@@ -12,7 +12,7 @@
   # action steps, so this switches them off at the source.
   DOCKER_BUILD_RECORD_UPLOAD: 'false'
   ARCHITECTURES: '["amd64", "aarch64"]'
-  IMAGE_NAME: claude-terminal-prowine
+  IMAGE_NAME: ha-t3rminal
 
 permissions:
   contents: read
@@ -71,12 +71,11 @@
         with:
           arch: ${{ matrix.arch }}
           container-registry-password: ${{ secrets.GITHUB_TOKEN }}
-          context: ./claude-terminal
-          # Rebuild the apk layer (and everything after it) on every release,
-          # so transitive Alpine packages get their security fixes. See
-          # APK_REFRESH in the Dockerfile.
+          context: ./t3rminal
+          # Install current Debian packages on every release. See APT_REFRESH in
+          # the Dockerfile.
           build-args: |
-            APK_REFRESH=${{ github.run_id }}-${{ github.run_attempt }}
+            APT_REFRESH=${{ github.run_id }}-${{ github.run_attempt }}
           cosign: "true"
           image: ${{ matrix.image }}
           image-tags: |
@@ -104,12 +103,8 @@
             latest
 
   # Supervisor reads config.yaml straight from main, so its version bump is
-  # what makes a release visible to Home Assistant. release-please used to
-  # make that bump in the Release PR, which offered HA users an update whose
-  # image was still building -- or, if a build failed, never arrived. It lands
-  # here instead, once the multi-arch manifest exists. Not gated on image-scan:
-  # its usual failures are Go-binary CVEs we cannot fix quickly, and holding
-  # back a release for those would hold back its fixes too.
+  # what makes a release visible to Home Assistant. So it comes last, once the
+  # multi-arch manifest exists.
   #
   # Supervisor also shows CHANGELOG.md to users, so the release notes (the
   # published release's body, drafted by release-drafter) are prepended to it
@@ -153,8 +148,8 @@
           VERSION: ${{ needs.init.outputs.version }}
           TAG_SHA: ${{ github.sha }}
           PUBLISHED_AT: ${{ github.event.release.published_at }}
-          CONFIG: claude-terminal/config.yaml
-          CHANGELOG: claude-terminal/CHANGELOG.md
+          CONFIG: t3rminal/config.yaml
+          CHANGELOG: t3rminal/CHANGELOG.md
         run: |
           semver='^[0-9]+\.[0-9]+\.[0-9]+$'
           if ! [[ "$VERSION" =~ $semver ]]; then
@@ -210,8 +205,8 @@
           # The body is read from the event file, not passed through env: Linux
           # caps one environment string at 128 KiB, and a body past that would
           # keep the shell from starting at all.
-          # Match the existing (release-please era) entries: categories one
-          # level below the version heading, and PR numbers as links, since
+          # Categories go one level
+          # below the version heading, and PR numbers as links, since
           # neither HA nor GitHub's file view autolinks #123. Every number in
           # an entry's trailing list is linked, so a grouped "(#486, #490)"
           # gets two. Each pass links the leftmost number that only the rest
@@ -263,33 +258,3 @@
             }' > commit.json
           gh api graphql --input commit.json \
             --jq '.data.createCommitOnBranch.commit | "Committed " + .oid + " (verified: " + (.signature.isValid | tostring) + ")"'
-
-  image-scan:
-    name: Scan ${{ matrix.platform }} image
-    needs: [init, manifest]
-    runs-on: ubuntu-26.04
-    permissions:
-      contents: read
-      packages: read
-    strategy:
-      fail-fast: false
-      # OCI platforms mirror the build ARCHITECTURES (amd64->linux/amd64, aarch64->linux/arm64); keep in sync
-      matrix:
-        platform: ["linux/amd64", "linux/arm64"]
-    steps:
-      - name: Checkout
-        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
-
-      - name: Run Trivy image scan
-        uses: aquasecurity/trivy-action@ed142fd0673e97e23eac54620cfb913e5ce36c25 # v0.36.0
-        env:
-          TRIVY_PLATFORM: ${{ matrix.platform }}
-        with:
-          image-ref: "ghcr.io/${{ github.repository_owner }}/${{ env.IMAGE_NAME }}:${{ needs.init.outputs.version }}"
-          scan-type: image
-          severity: CRITICAL,HIGH
-          exit-code: "1"
-          scanners: vuln
-          ignore-unfixed: true
-          trivyignores: .trivyignore.yaml
-          cache: "false"
````

- [x] **Step 3: Write** `renovate.json`:

````json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": [
    "github>owine/renovate-config",
    "github>owine/renovate-config:automerge",
    "github>owine/renovate-config:python",
    "github>owine/renovate-config:docker",
    "github>owine/renovate-config:node",
    "github>owine/renovate-config:home-assistant"
  ],
  "customManagers": [
    {
      "description": "Programs from GitHub releases: tag and checksum in one line per architecture, so an update changes both or fails to build",
      "customType": "regex",
      "managerFilePatterns": ["/^t3rminal/Dockerfile$/"],
      "matchStrings": ["ARG [A-Z0-9]+_(?:AMD64|ARM64)=\"(?<depName>[\\w.-]+/[\\w.-]+) (?<currentValue>\\S+) (?<currentDigest>[a-f0-9]{64}) "],
      "datasourceTemplate": "github-release-attachments"
    }
  ],
  "packageRules": [
    {
      "description": "Codex tags its releases rust-vX.Y.Z",
      "matchPackageNames": ["openai/codex"],
      "versioning": "regex:^rust-v(?<major>\\d+)\\.(?<minor>\\d+)\\.(?<patch>\\d+)$"
    },
    {
      "description": "The agents, each in its own pull request, so that release notes name them. Patches automerge; the rest waits for review",
      "matchPackageNames": ["anthropics/claude-code", "openai/codex"],
      "matchUpdateTypes": ["minor", "major"],
      "automerge": false,
      "addLabels": ["needs-review"]
    },
    {
      "description": "Patches on a branch of their own. On a shared one, a minor update could replace a patch whose pull request GitHub was already told to merge",
      "matchPackageNames": ["anthropics/claude-code", "openai/codex"],
      "separateMinorPatch": true
    },
    {
      "matchPackageNames": ["anthropics/claude-code"],
      "groupName": "Claude Code",
      "minimumReleaseAge": "7 days"
    },
    {
      "matchPackageNames": ["openai/codex"],
      "groupName": "Codex"
    },
    {
      "description": "T3 migrates its database, so never automerge it. Only vX.Y.Z: nightly and mobile releases have other tags",
      "matchPackageNames": ["pingdotgg/t3code"],
      "versioning": "regex:^v(?<major>\\d+)\\.(?<minor>\\d+)\\.(?<patch>\\d+)$",
      "groupName": "T3 Code",
      "automerge": false,
      "addLabels": ["needs-review"]
    },
    {
      "description": "This app is a wrapper around T3, so its features are ours",
      "matchPackageNames": ["pingdotgg/t3code"],
      "matchUpdateTypes": ["minor", "major"],
      "semanticCommitType": "feat"
    },
    {
      "description": "The :node preset lets .nvmrc or package.json do the waiting, and this repository has neither",
      "matchManagers": ["dockerfile"],
      "matchPackageNames": ["node"],
      "minimumReleaseAge": "3 days",
      "internalChecksFilter": "strict"
    },
    {
      "description": "These build and sign the image, or get the key of the app that commits to main. No pull request runs them, so read their source before merging an update",
      "matchManagers": ["github-actions"],
      "matchPackageNames": ["home-assistant/builder", "actions/create-github-app-token"],
      "groupName": "release actions",
      "automerge": false,
      "addLabels": ["needs-review"]
    }
  ]
}
````

- [x] **Step 4: Check them**

```bash
docker run --rm -v "$PWD:/w" -w /w ghcr.io/renovatebot/renovate:45.60.2 renovate-config-validator --strict renovate.json
tests/lint.sh; npx -y @kjanat/actionlint@1.17.1
GH_TOKEN=$(gh auth token) uvx zizmor --min-severity medium .
```

- [x] **Step 5: See Renovate find an update.** In a copy of the repository outside this folder, with its own `git init` and a commit, set both T3 lines back to the release before and run:

```bash
sed -i.bak -e 's/v0.1.18 f0e117[0-9a-f]*/v0.1.17 bf4f5fb427ccc44d980f67884252febc8f34f5902ac07734c1cac2b2b33f332e/' \
    -e 's/v0.1.18 2ca704[0-9a-f]*/v0.1.17 16e3f22dcad0a3263d8c8908961ab085a7ccdfcbc69abd9400f262a7def0f931/' t3rminal/Dockerfile
GITHUB_COM_TOKEN=$(gh auth token) docker run --rm -e GITHUB_COM_TOKEN -e LOG_LEVEL=debug -v "$PWD:/usr/src/app" \
    -w /usr/src/app ghcr.io/renovatebot/renovate:45.60.2 renovate --platform=local --dry-run=lookup |
    grep -A30 '"depName": "pingdotgg/t3code"' | grep -E 'newValue|newDigest'
```

Expected: a newer tag with two different checksums. For v0.1.18 they are the ones in the Dockerfile. It changes nothing.

- [x] **Step 6: Bring the design up to date.** In "Container", "Repository, releases and Renovate" and "Testing", replace what "Decisions" above changes: where Claude Code, Node, uv and `cloudflared` come from, the checksums (now done), no image scan, tests with `apparmor.txt` in CI, and that Renovate never proposes a new Debian release.

- [ ] **Step 7: Commit, ASK, push and open the pull request**

```bash
git add -A
git commit -m "ci: publish releases, and let Renovate update the programs"
```

Title: `feat: publish ready-made images`. The title decides the first version: `feat` makes it 0.2.0.

- [ ] **Step 8: Wait for the checks.** `Lint all`, `Test amd64`, `Test aarch64` and `zizmor` must pass. If only the Codex checks fail, the profile is the first suspect: add `sudo dmesg | grep -i apparmor` as a last step with `if: failure()`, and look at what was denied.

Do not merge yet: Task 6 comes first.

### Task 6: Prepare the repository on GitHub

Settings, not code. **ASK** before this task; the user can say yes to all of it at once.

- [ ] **Step 1: Publish the baseline release**, before `publish.yml` is on `main`. It marks where the first release notes start. The commit is the one that ran on the user's Home Assistant as 0.1.2, and it has no workflows, so nothing is built:

```bash
gh release create v0.1.2 -R owine/ha-t3rminal --target 5b88c37805b190fdafa285b4c09aab403f848478 \
    --title v0.1.2 --notes "The first version that passed all tests on a real Home Assistant. There is no image for it."
```

- [ ] **Step 2: Turn on what Renovate and the release need**

```bash
r=repos/owine/ha-t3rminal
gh api -X PATCH $r -F allow_auto_merge=true --silent
gh api -X PUT $r/vulnerability-alerts
gh api -X PUT $r/environments/release -F 'deployment_branch_policy[protected_branches]=false' \
    -F 'deployment_branch_policy[custom_branch_policies]=true' --silent
gh api $r/environments/release/deployment-branch-policies -f name=main -f type=branch --silent
gh api $r/environments/release/deployment-branch-policies -f name='v*' -f type=tag --silent
```

- [ ] **Step 3: The user does this**, because only they can:
  1. Give the GitHub App that publishes the Claude app's releases access to `ha-t3rminal`: GitHub → Settings → Applications → Installed GitHub Apps → that app → Configure.
  2. Add its two secrets to the environment `release` of `ha-t3rminal`: `RELEASE_APP_CLIENT_ID` and `RELEASE_APP_PRIVATE_KEY`. GitHub never shows a saved secret again, so without a copy of the private key, create another one in the app's settings.
  3. Give the Renovate app access to `ha-t3rminal`, if it does not have access to all repositories.

- [ ] **Step 4: Protect `main` and the release tags** as in the Claude app. This comes before the merge, because Renovate starts with it, and without required checks GitHub could merge its pull requests untested:

```bash
from=repos/owine/claude-terminal-home-assistant/rulesets to=repos/owine/ha-t3rminal/rulesets
gh api $from/16838565 | jq '{name, target, enforcement, conditions, bypass_actors, rules}
    | (.rules[] | select(.type == "required_status_checks").parameters.required_status_checks) =
      [{context: "Lint all"}, {context: "Test amd64"}, {context: "Test aarch64"}, {context: "zizmor"}]' |
    gh api -X POST $to --input - -q '.name, .enforcement'
gh api $from/25446926 | jq '{name, target, enforcement, conditions, bypass_actors, rules}' |
    gh api -X POST $to --input - -q '.name, .enforcement'
```

Expected: `main protection`, `release tags`, both `active`.

- [ ] **Step 5: ASK, then merge** the pull request of Tasks 2 to 5, by squash. Check that all four checks pass on `main`, and that a draft release `v0.2.0` appears.

- [ ] **Step 6: Look at Renovate's first run.** It opens the issue "Dependency Dashboard" within a day. It must list T3 Code, Claude Code, Codex, `gh`, Node, uv, `cloudflared`, `base-debian`, `ha-mcp` and the actions, with no warning. Check in its first pull request for T3 or an agent that both architectures' lines changed.

### Task 7: The first release

- [ ] **Step 1: ASK the user to publish** the draft `v0.2.0`, or to let you do it. It must be published by a person: a release published by a workflow would start nothing.

- [ ] **Step 2: Watch the workflow "Publish".** It builds both images, joins and signs them, then commits `chore: publish 0.2.0 to Home Assistant` to `main`.

- [ ] **Step 3: The user makes the images public.** GitHub creates a user's packages as private. On github.com/owine?tab=packages, for `ha-t3rminal`, `amd64-ha-t3rminal` and `aarch64-ha-t3rminal`: Package settings → Change visibility → Public.

- [ ] **Step 4: Check them as a stranger would**

```bash
DOCKER_CONFIG=$(mktemp -d) docker buildx imagetools inspect ghcr.io/owine/ha-t3rminal:0.2.0
docker run --rm ghcr.io/sigstore/cosign/cosign:v3.0.2 verify ghcr.io/owine/ha-t3rminal:0.2.0 \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity-regexp '^https://github.com/owine/ha-t3rminal/' >/dev/null && echo signed
```

Expected: `linux/amd64` and `linux/arm64`, then `signed`.

- [ ] **Step 5: Offer the image to Home Assistant.** On a branch, in `t3rminal/config.yaml`, below `slug`:

```yaml
image: "ghcr.io/owine/ha-t3rminal"
```

In `README.md`, replace the paragraph "Status" with how to install it: in Home Assistant's app store, add the repository `https://github.com/owine/ha-t3rminal`, then install "T3rminal (unofficial)". Say that it is before 1.0, and that whoever changes the app itself can still copy the folder, after removing the `image` line. Then **ASK**, push, open the pull request (`docs: install T3rminal from its repository`) and merge it.

### Task 8: Move the user's Home Assistant to the published app

**ASK before each step that touches it.**

- [ ] **Step 1: Say what it costs.** Home Assistant treats the published app as another app. The local one's threads and sign-ins stay behind: the user links T3 Connect and signs in to both agents again. Ask whether any thread there still matters.
- [ ] **Step 2: Back up the local app and uninstall it**, then remove its folder from `/addons`. Check first that the folder is still the one that was copied there. The two apps must not run together: both would apply their own rules to `/config`.
- [ ] **Step 3: Install the published app.** The user adds the repository. Set the options as they were, start it, and compare with the local app: state, first pass without errors, private files still closed.
- [ ] **Step 4: The user links T3 Connect and signs in**, and sends one message to each agent.
- [ ] **Step 5: See an update arrive.** After the next release, Home Assistant offers it with its changelog. Install it, and check that threads and sign-ins are kept.
- [ ] **Step 6: Record the results** in `docs/superpowers/specs/2026-12-29-trial-results.md`, without private details. Ask which old backups to delete.
