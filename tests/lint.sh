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
        t3rminal/rootfs/etc/s6-overlay/s6-rc.d/*/{run,finish} t3rminal/rootfs/usr/local/bin/*
}
python() { ruff check -q .; }
yaml() { yamllint -c .yamllint.yml t3rminal repository.yaml .github; }

[ $# -gt 0 ] || set -- dockerfile shell python yaml
status=0
for linter; do "$linter" || status=1; done
exit $status
