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
    org.opencontainers.image.title="T3rminal (unofficial)" \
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
    # Not 1000, the first user of most systems: the rules take what belongs to t3
    # for the work of agents, and a copied /config can belong to 1000.
    groupadd --gid 61000 t3; groupadd --gid 61001 hamcp; \
    useradd --uid 61000 --gid t3 --no-create-home --home-dir /data/home --shell /bin/bash t3; \
    useradd --uid 61001 --gid hamcp --no-create-home --home-dir /data/ha-mcp --shell /usr/sbin/nologin hamcp

COPY rootfs/ /
# So Git works in /config and below, which belong to root, and T3 has a name for
# this machine other than the container's.
RUN git config --system --add safe.directory /config; \
    git config --system --add safe.directory '/config/*'; \
    echo 'PRETTY_HOSTNAME="Home Assistant"' >/etc/machine-info; \
    t3 policy check /etc/t3code/policy.json; rm -rf /root/.cache; \
    # Last, so that it covers everything. Agents must not be able to change what the
    # image holds: all of it is root's or Debian's, not of the user who made some archive.
    test -z "$(find / -xdev \( -uid +999 ! -uid 65534 -o -gid +999 ! -gid 65534 \
        -o -type f -perm -0002 -o -type d -perm -0002 ! -perm -1000 \) -print -quit)"
