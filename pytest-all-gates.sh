#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Full release-style test gate:
#   1. cleanly rebuild the development image with `make dev-nuke`
#   2. run every test group in a single pytest invocation (`-m ""`)
#   3. generate an SBOM and run the pinned Grype High/Critical gate
#
# NOTE: `make dev-nuke` prunes all reclaimable Docker build caches and unused
# images before rebuilding. Set SKIP_REBUILD=1 to use an existing image.
#
# Environment:
#   SCRUBEXIF_IMAGE=scrubexif:dev        image under test
#   SKIP_REBUILD=0|1                     skip the dev-nuke rebuild (default 0)
#   PYTEST=<command>                     override pytest discovery
#   SOAK_ASSET_DIR=tests/private-assets  real photos for the soak test
#   SOAK_MINUTES / SOAK_INTERVAL_SEC / SOAK_STABLE_SECONDS / SOAK_BATCH
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

if [ -n "${PYTEST:-}" ]; then
    :
elif [ -x ".venv/bin/pytest" ]; then
    PYTEST=".venv/bin/pytest"
else
    PYTEST="pytest"
fi

IMAGE="${SCRUBEXIF_IMAGE:-scrubexif:dev}"

log_info() {
    >&2 echo "INFO: $*"
}

log_error() {
    >&2 echo "ERROR: $*"
}

fail() {
    log_error "$*"
    exit 2
}

TEMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf -- "${TEMP_DIR}"
}
trap cleanup EXIT

TOOL_BIN_DIR="${TEMP_DIR}/bin"
TOOL_ENV_FILE="${TEMP_DIR}/security-tools.env"
SBOM_FILE="${TEMP_DIR}/scrubexif.spdx.json"
SARIF_FILE="${TEMP_DIR}/grype.sarif"
GRYPE_DB_DIR="${TEMP_DIR}/grype-db"

command -v make >/dev/null 2>&1 || fail "make not found on PATH"
command -v python3 >/dev/null 2>&1 || fail "python3 not found on PATH"
command -v curl >/dev/null 2>&1 || fail "curl not found on PATH"
command -v docker >/dev/null 2>&1 || fail "docker not found on PATH"
docker info >/dev/null 2>&1 || fail "docker daemon is not reachable"
command -v "$PYTEST" >/dev/null 2>&1 || fail "pytest command not found: ${PYTEST}"

if [ "${SKIP_REBUILD:-0}" != "1" ]; then
    log_info "Clean rebuild of the development image"
    make dev-nuke
fi

if [ ! -d "${SOAK_ASSET_DIR:-tests/private-assets}" ]; then
    >&2 echo "WARNING: SOAK_ASSET_DIR '${SOAK_ASSET_DIR:-tests/private-assets}' is missing; " \
        "private/soak tests may be skipped."
fi

log_info "Running the full test gate with image=${IMAGE}"
SCRUBEXIF_IMAGE="$IMAGE" \
SOAK_ASSET_DIR="${SOAK_ASSET_DIR:-tests/private-assets}" \
    "$PYTEST" -m ""

install_security_tools() {
    mkdir -p "${TOOL_BIN_DIR}"
    python3 scripts/security_tool_versions.py export \
        --config .github/security-tools.json \
        --github-env "${TOOL_ENV_FILE}"
    # The exporter validates both values before writing these assignments.
    # shellcheck source=/dev/null
    source "${TOOL_ENV_FILE}"

    log_info "Installing pinned Syft ${SYFT_VERSION} and Grype ${GRYPE_VERSION}"
    curl -sSfL \
        "https://raw.githubusercontent.com/anchore/syft/${SYFT_VERSION}/install.sh" \
        | sh -s -- -b "${TOOL_BIN_DIR}" "${SYFT_VERSION}"
    curl -sSfL \
        "https://raw.githubusercontent.com/anchore/grype/${GRYPE_VERSION}/install.sh" \
        | sh -s -- -b "${TOOL_BIN_DIR}" "${GRYPE_VERSION}"

    [ -x "${TOOL_BIN_DIR}/syft" ] || fail "Syft installation did not produce an executable"
    [ -x "${TOOL_BIN_DIR}/grype" ] || fail "Grype installation did not produce an executable"
}

run_security_gate() {
    mkdir -p "${GRYPE_DB_DIR}"

    log_info "Updating Grype vulnerability database"
    GRYPE_CHECK_FOR_APP_UPDATE=false \
    GRYPE_DB_CACHE_DIR="${GRYPE_DB_DIR}" \
        "${TOOL_BIN_DIR}/grype" db update
    GRYPE_CHECK_FOR_APP_UPDATE=false \
    GRYPE_DB_CACHE_DIR="${GRYPE_DB_DIR}" \
        "${TOOL_BIN_DIR}/grype" db status

    log_info "Generating SPDX SBOM for ${IMAGE}"
    SYFT_CHECK_FOR_APP_UPDATE=false \
        "${TOOL_BIN_DIR}/syft" "docker:${IMAGE}" \
            -o spdx-json \
            > "${SBOM_FILE}"
    [ -s "${SBOM_FILE}" ] || fail "Syft produced an empty SBOM"

    log_info "Scanning SBOM with Grype --fail-on high"
    GRYPE_CHECK_FOR_APP_UPDATE=false \
    GRYPE_DB_CACHE_DIR="${GRYPE_DB_DIR}" \
        "${TOOL_BIN_DIR}/grype" \
            "sbom:${SBOM_FILE}" \
            --fail-on high \
            -o sarif \
            > "${SARIF_FILE}"
    [ -s "${SARIF_FILE}" ] || fail "Grype produced an empty SARIF report"
}

install_security_tools
run_security_gate
log_info "Full test and security gates passed"

