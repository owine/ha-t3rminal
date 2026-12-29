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
