#!/usr/bin/env bash
# Run the rules tests as root in a throwaway container, on a real file system.
set -euo pipefail
cd "$(dirname "$0")/.."
base=ghcr.io/home-assistant/base-debian:trixie-2026.12.0@sha256:f64ce2354b2f73aedf2ee1530034adeb35de738bec88d30693c3c4ce36c7e9a9
docker run --rm -v /work \
    -v "$PWD/t3rminal/rootfs/usr/lib/t3-app:/usr/lib/t3-app:ro" \
    -v "$PWD/tests:/tests:ro" \
    --entrypoint bash "$base" -c '
        apt-get update -qq && apt-get install -yqq --no-install-recommends python3 >/dev/null
        exec python3 -B /tests/test_config_access.py -v'
