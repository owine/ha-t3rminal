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
