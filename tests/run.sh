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
    docker run --rm -v /work --tmpfs /mnt/.storage \
        -v "$PWD/t3rminal/rootfs/usr/lib/t3-app:/usr/lib/t3-app:ro" -v "$PWD/tests:/tests:ro" \
        -v "$PWD/t3rminal:/app:ro" -v "$PWD/.github/scripts:/scripts:ro" \
        --entrypoint /usr/bin/env t3rminal:test "$@" >"$logs/$name" 2>&1 || result=FAIL
    echo "$result" >"$logs/$name.result"
}

# Side by side, because none depends on another.
suite rules python3 -B /tests/test_config_access.py &
suite register python3 -B /tests/test_register_mcp.py &
suite gate python3 -B /tests/test_ha_gate.py &
suite mcp python3 -B /tests/test_mcp_gate.py &
suite logs python3 -B /tests/test_log_filter.py &
suite updates python3 -B /tests/test_debian_updates.py &
suite config python3 -B /tests/test_config.py &
suite page node --test --test-force-exit --test-timeout=20000 --test-reporter=spec /tests/page.test.mjs &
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
