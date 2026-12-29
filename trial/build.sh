#!/usr/bin/env bash
# Assemble the trial app folder: trial/build.sh [--apparmor]
# --apparmor adds the custom profile and raises the version, for the second run.
set -euo pipefail
cd "$(dirname "$0")/.."
out=dist/t3_code_trial
rm -rf "$out"
mkdir -p "$out"
cp trial/{config.yaml,Dockerfile,trial.sh,report_server.py} \
    t3-code/rootfs/usr/lib/t3-app/config_access.py "$out/"
if [ "${1:-}" = --apparmor ]; then
    cp trial/apparmor.txt "$out/"
    sed 's/^version: .*/version: "0.0.2"/' trial/config.yaml >"$out/config.yaml"
fi
echo "Built $out"
