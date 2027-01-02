# Debian, not Alpine: T3's Linux build needs glibc.
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9

# Each download gets its own stage, so they build in parallel and raising one
# version leaves the others cached. What is downloaded is fixed here by checksum
# or digest, so nobody can replace it later. Renovate raises them.
FROM ${BUILD_FROM} AS fetch
SHELL ["/bin/bash", "-euxo", "pipefail", "-c"]
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
COPY build/release /usr/local/bin/
WORKDIR /tmp

FROM fetch AS t3
ARG T3_AMD64="pingdotgg/t3code v0.1.18 f0e117ca1fd9319a6161db432f99db7f51ef26d59e1efdb5dd3001eab97f75b2 t3-{}-linux-x64.tar.gz"
ARG T3_ARM64="pingdotgg/t3code v0.1.18 2ca70437fa3e5ab01db0c9f97a8d4a8e9cd5f774815522816536f1ba6ed09bb5 t3-{}-linux-arm64.tar.gz"
RUN release t3.tgz "$T3_AMD64" "$T3_ARM64"; \
    mkdir /opt/t3; tar --no-same-owner -xzf t3.tgz -C /opt/t3 --strip-components=1; /opt/t3/t3 --version

FROM fetch AS claude
ARG CLAUDE_AMD64="anthropics/claude-code v2.1.358 cbf003942505c24e9974011e5b06e8228db7fda790ec46d0853a9ddddd59a476 claude-linux-x64.tar.gz"
ARG CLAUDE_ARM64="anthropics/claude-code v2.1.358 8c9d329420ad10ea5086dabec1edccaa18233c9fdcc76b61c575c499fcc23f97 claude-linux-arm64.tar.gz"
RUN release claude.tgz "$CLAUDE_AMD64" "$CLAUDE_ARM64"; \
    tar --no-same-owner -xzf claude.tgz -C /usr/local/bin claude; claude --version

FROM fetch AS codex
ARG CODEX_AMD64="openai/codex rust-v0.180.0 2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2 codex-package-x86_64-unknown-linux-musl.tar.gz"
ARG CODEX_ARM64="openai/codex rust-v0.180.0 bb96fb69894e0047233cb116a231cb14048c48245dd3a78cc4133925e5c580d8 codex-package-aarch64-unknown-linux-musl.tar.gz"
RUN release codex.tgz "$CODEX_AMD64" "$CODEX_ARM64"; \
    mkdir /opt/codex; tar --no-same-owner -xzf codex.tgz -C /opt/codex; /opt/codex/bin/codex --version

FROM fetch AS gh
ARG GH_AMD64="cli/cli v2.108.0 09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e gh_{}_linux_amd64.tar.gz"
ARG GH_ARM64="cli/cli v2.108.0 46bb1b078dc84ce817b6a14dc1eeb3e1d7c7e6c16f61a84b73ed8a2f4466df02 gh_{}_linux_arm64.tar.gz"
RUN release gh.tgz "$GH_AMD64" "$GH_ARM64"; \
    tar --no-same-owner -xzf gh.tgz -C /usr/local --strip-components=1 --wildcards '*/bin/gh'; gh --version

FROM fetch AS ha
ARG HA_AMD64="home-assistant/cli 6.2.0 ab21ef90a4f3b1f3425a81f10555b87cb94aa6ddc00651924af02f82dd0898a6 ha_amd64"
ARG HA_ARM64="home-assistant/cli 6.2.0 3ab09aeb4d11b359759ce298133de509eeba7e8a02193256652c3e1d6934480f ha_aarch64"
RUN release ha "$HA_AMD64" "$HA_ARM64"; install -D -m 755 ha /usr/local/libexec/ha; /usr/local/libexec/ha --help >/dev/null

# These come from their makers' own images.
FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node
FROM cloudflare/cloudflared:2026.12.2@sha256:1984c699f48667554b8249e4f4953bf3d217ec20a9f6974a3770fb79712087e4 AS cloudflared
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

# ha-mcp needs Python 3.14 and trixie has 3.13, so uv brings its own.
FROM fetch AS ha-mcp
COPY --from=uv /uv /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/ha-mcp/python UV_PYTHON_PREFERENCE=only-managed UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
COPY ha-mcp/ /opt/ha-mcp/
WORKDIR /opt/ha-mcp
RUN uv sync --locked --no-dev --no-editable --no-cache; .venv/bin/python --version; \
    # uv leaves lock files that anyone can write.
    chmod -R go-w .

FROM ${BUILD_FROM}
SHELL ["/bin/bash", "-euxo", "pipefail", "-c"]
LABEL \
    io.hass.type="app" \
    org.opencontainers.image.title="T3rminal for Home Assistant" \
    org.opencontainers.image.description="Unofficial Home Assistant app that runs a T3 Code server" \
    org.opencontainers.image.source="https://github.com/owine/ha-t3rminal" \
    org.opencontainers.image.licenses="MIT"

# Debian packages are not pinned, because Debian removes old versions. A value
# unique to each release makes this layer install current ones.
ARG APT_REFRESH=""
RUN echo "apt refresh: ${APT_REFRESH:-none}"; \
    # Without this option, a list that cannot be fetched is only a warning.
    apt-get update --error-on=any; apt-get upgrade -y; \
    apt-get install -y --no-install-recommends \
        ca-certificates curl git jq less libatomic1 openssh-client procps python3 python3-pip \
        python3-venv python3-websockets qrencode ripgrep unzip \
        # For T3's browser: DEBIAN_PACKAGES and FONT_PACKAGES in T3's source, and emoji.
        # T3 downloads Chrome itself, at first use, and checks it.
        # Without DejaVu, "sans-serif" and "serif" get a typewriter font.
        fontconfig fonts-dejavu-core fonts-liberation fonts-noto-color-emoji \
        libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libdbus-1-3 \
        libexpat1 libgbm1 libglib2.0-0t64 libnss3 libx11-6 libxcb1 libxcomposite1 libxdamage1 \
        libxext6 libxfixes3 libxkbcommon0 libxrandr2; \
    # Nothing runs the base image's tempio, and its old Go version has known holes.
    rm -rf /var/lib/apt/lists/* /usr/bin/tempio

COPY --from=t3 /opt/t3 /opt/t3
COPY --from=codex /opt/codex /opt/codex
COPY --from=node /usr/local/bin/ /opt/node/bin/
COPY --from=node /usr/local/lib/node_modules/ /opt/node/lib/node_modules/
COPY --from=node /usr/local/LICENSE /opt/node/
COPY --from=ha-mcp /opt/ha-mcp /opt/ha-mcp
COPY --from=claude /usr/local/bin/claude /usr/local/bin/
# T3 Connect needs cloudflared on PATH.
COPY --from=cloudflared --chown=0:0 /usr/local/bin/cloudflared /usr/local/bin/
COPY --from=gh /usr/local/bin/gh /usr/local/bin/
COPY --from=ha /usr/local/libexec/ha /usr/local/libexec/
COPY --from=uv /uv /uvx /usr/local/bin/
RUN ln -s /opt/codex/bin/codex /opt/node/bin/node /opt/node/bin/npm \
        /opt/node/bin/npx /usr/local/bin/; \
    # Not 1000, the first user of most systems: the rules take what belongs to t3
    # for the work of agents, and a copied /config can belong to 1000.
    groupadd --gid 61000 t3; groupadd --gid 61001 hamcp; groupadd --gid 61002 hagate; \
    useradd --uid 61000 --gid t3 --no-create-home --home-dir /data/home --shell /bin/bash t3; \
    useradd --uid 61001 --gid hamcp --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp; \
    useradd --uid 61002 --gid hagate --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hagate

COPY licenses/ /usr/share/licenses/t3rminal/
COPY rootfs/ /
# So Git works in these folders, which belong to root, and T3 has a name for
# this machine other than the container's.
RUN git config --system --add safe.directory /config; \
    git config --system --add safe.directory '/config/*'; \
    git config --system --add safe.directory '/app_configs/*'; \
    echo 'PRETTY_HOSTNAME="Home Assistant"' >/etc/machine-info; \
    t3 policy check /etc/t3code/policy.json; rm -rf /root/.cache; \
    # Last, so that it covers everything. Agents must not be able to change what the
    # image holds: all of it is root's or Debian's, not of the user who made some archive.
    test -z "$(find / -xdev \( -uid +999 ! -uid 65534 -o -gid +999 ! -gid 65534 \
        -o -type f -perm -0002 -o -type d -perm -0002 ! -perm -1000 \) -print -quit)"
