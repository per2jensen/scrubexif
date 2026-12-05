#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Full release-style test gate:
#   1. cleanly rebuild the development image with `make dev-nuke`
#   2. run every test group in a single pytest invocation (`-m ""`)
#
# NOTE: `make dev-nuke` prunes all reclaimable Docker build caches and unused
# images before rebuilding. Set SKIP_REBUILD=1 to use an existing image.
#
# Environment:
#   SCRUBEXIF_IMAGE=scrubexif:dev        image under test
#   SKIP_REBUILD=0|1                     skip the dev-nuke rebuild (default 0)
#   SOAK_ASSET_DIR=tests/private-assets  real photos for the soak test
#   SOAK_MINUTES / SOAK_INTERVAL_SEC / SOAK_STABLE_SECONDS / SOAK_BATCH
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

if [ -x ".venv/bin/pytest" ]; then
    PYTEST=".venv/bin/pytest"
else
    PYTEST="pytest"
fi

IMAGE="${SCRUBEXIF_IMAGE:-scrubexif:dev}"

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker not found on PATH" >&2; exit 2; }
docker info >/dev/null 2>&1 || { echo "ERROR: docker daemon is not reachable" >&2; exit 2; }

if [ "${SKIP_REBUILD:-0}" != "1" ]; then
    echo "==> Clean rebuild of the development image"
    make dev-nuke
fi

if [ ! -d "${SOAK_ASSET_DIR:-tests/private-assets}" ]; then
    echo "WARNING: SOAK_ASSET_DIR '${SOAK_ASSET_DIR:-tests/private-assets}' is missing; " \
        "private/soak tests may be skipped." >&2
fi

echo "==> Running the full test gate with image=$IMAGE"
SCRUBEXIF_IMAGE="$IMAGE" \
SOAK_ASSET_DIR="${SOAK_ASSET_DIR:-tests/private-assets}" \
    "$PYTEST" -m ""


