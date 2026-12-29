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
