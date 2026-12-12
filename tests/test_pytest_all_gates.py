# SPDX-License-Identifier: GPL-3.0-or-later
"""Subprocess tests for the full pytest and security gate."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path

GATE_SCRIPT = Path(__file__).resolve().parents[1] / "pytest-all-gates.sh"


def _write_executable(path: Path, contents: str) -> None:
    """Write an executable test helper.

    Args:
        path: Destination path for the helper.
        contents: Complete script contents.

    Returns:
        None.
    """
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


def _prepare_fake_gate(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """Create fake Docker, pytest, installers, and scanners.

    Args:
        tmp_path: Fresh pytest temporary directory.

    Returns:
        Environment overrides and command log path.
    """
    fake_bin = tmp_path / "fake-bin"
    installers = tmp_path / "installers"
    tool_sources = tmp_path / "tool-sources"
    for directory in (fake_bin, installers, tool_sources):
        directory.mkdir()

    gate_log = tmp_path / "gate.log"

    _write_executable(
        fake_bin / "docker",
        """#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" = "info" ]; then
    exit 0
fi
echo "docker $*" >> "${GATE_LOG}"
""",
    )
    _write_executable(
        fake_bin / "python3",
        """#!/usr/bin/env bash
set -euo pipefail
env_file=""
while [ "$#" -gt 0 ]; do
    if [ "$1" = "--github-env" ]; then
        env_file="$2"
        shift 2
        continue
    fi
    shift
done
echo "SYFT_VERSION=v1.50.0" > "${env_file}"
echo "GRYPE_VERSION=v0.122.1" >> "${env_file}"
""",
    )
    _write_executable(
        fake_bin / "curl",
        """#!/usr/bin/env bash
set -euo pipefail
url="${!#}"
case "${url}" in
    */anchore/syft/*) cat "${FAKE_INSTALLERS}/syft.sh" ;;
    */anchore/grype/*) cat "${FAKE_INSTALLERS}/grype.sh" ;;
    *) echo "unexpected curl URL: ${url}" >&2; exit 9 ;;
esac
""",
    )

    fake_pytest = fake_bin / "pytest"
    _write_executable(
        fake_pytest,
        """#!/usr/bin/env bash
set -euo pipefail
echo "pytest $*" >> "${GATE_LOG}"
exit "${FAKE_PYTEST_EXIT:-0}"
""",
    )
    _write_executable(
        tool_sources / "syft",
        """#!/usr/bin/env bash
set -euo pipefail
echo "syft $*" >> "${GATE_LOG}"
echo '{"spdxVersion":"SPDX-2.3"}'
""",
    )
    _write_executable(
        tool_sources / "grype",
        """#!/usr/bin/env bash
set -euo pipefail
echo "grype CACHE=${GRYPE_DB_CACHE_DIR:-} $*" >> "${GATE_LOG}"
if [[ "$*" == *"--fail-on high"* ]]; then
    echo '{"version":"2.1.0","runs":[]}'
    exit "${FAKE_GRYPE_EXIT:-0}"
fi
exit 0
""",
    )

    for tool in ("syft", "grype"):
        installer = f"""#!/bin/sh
set -eu
bin=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -b)
            bin="$2"
            shift 2
            ;;
        *)
            shift
            ;;
    esac
done
cp {shlex.quote(str(tool_sources / tool))} "$bin/{tool}"
chmod 755 "$bin/{tool}"
"""
        (installers / f"{tool}.sh").write_text(installer, encoding="utf-8")

    environment = os.environ.copy()
    environment.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{environment['PATH']}",
            "PYTEST": str(fake_pytest),
            "SKIP_REBUILD": "1",
            "SCRUBEXIF_IMAGE": "gate-test:image",
            "GATE_LOG": str(gate_log),
            "FAKE_INSTALLERS": str(installers),
        },
    )
    return environment, gate_log


def _run_gate(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run the full gate with the prepared fake environment.

    Args:
        environment: Complete subprocess environment.

    Returns:
        Completed gate process.
    """
    return subprocess.run(
        [str(GATE_SCRIPT)],
        cwd=GATE_SCRIPT.parent,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def test_full_gate_runs_pytest_then_pinned_security_scan(tmp_path: Path) -> None:
    """The gate runs pytest before SBOM generation and a fresh Grype scan."""
    environment, gate_log = _prepare_fake_gate(tmp_path)

    result = _run_gate(environment)

    assert result.returncode == 0, result.stdout + result.stderr
    lines = gate_log.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("pytest -m")
    assert "db update" in lines[1]
    assert "db status" in lines[2]
    assert lines[3].startswith("syft docker:gate-test:image")
    assert lines[4].startswith("grype CACHE=")
    assert "sbom:" in lines[4]
    assert "--fail-on high" in lines[4]

    cache_match = re.search(r"CACHE=([^ ]+)", lines[4])
    assert cache_match is not None
    assert not Path(cache_match.group(1)).exists()


def test_full_gate_propagates_grype_failure(tmp_path: Path) -> None:
    """A High or Critical Grype finding fails the complete gate."""
    environment, gate_log = _prepare_fake_gate(tmp_path)
    environment["FAKE_GRYPE_EXIT"] = "2"

    result = _run_gate(environment)

    assert result.returncode == 2
    assert "sbom:" in gate_log.read_text(encoding="utf-8")
