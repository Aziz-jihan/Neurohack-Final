#!/usr/bin/env bash
# Codespaces: build the three images on the codespace's own network.
# Docker's inner network inside a codespace stalls large downloads (pip install from pypi.org timed out), and
# docker compose there refuses host-network builds, so the images are built here with plain docker build and
# compose then starts them without rebuilding (docker compose up -d --no-build).
# Image names match what compose expects for project "neurahack".
set -euo pipefail
cd "$(dirname "$0")/.."
build() { echo "Building $1..."; docker build --network host -q -t "neurahack-$1" -f "$2" "$3" >/dev/null; }
build api api/Dockerfile .
build ranker ranker/Dockerfile ranker
build ui ui/Dockerfile ui
