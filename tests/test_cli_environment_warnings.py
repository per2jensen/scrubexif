# SPDX-License-Identifier: GPL-3.0-or-later
"""Public CLI tests for malformed environment-default fallback warnings."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
OPERATIONAL_ARGS = ("--paranoia", "--max-files", "0")


def _run_cli(
    root: Path,
    arguments: tuple[str, ...],
    environment_updates: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run the CLI in a subprocess with an isolated photos root.

    Args:
        root: Temporary photos root passed to the CLI.
        arguments: Command-line arguments after the module name.
        environment_updates: Environment values overriding the inherited set.

    Returns:
        Completed subprocess with captured text output.
    """
    environment = os.environ.copy()
    environment["ALLOW_ROOT"] = "1"
    environment["SCRUBEXIF_PHOTOS_ROOT"] = str(root)
    environment["SCRUBEXIF_STATE"] = "disabled"
    environment.update(environment_updates)
    return subprocess.run(
        [sys.executable, "-m", "scrubexif.cli", *arguments],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("arguments", "expected_output"),
    [
        (("--help",), "usage:"),
        (("--version",), "scrubexif "),
    ],
)
@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("SCRUBEXIF_STABLE_SECONDS", "not-an-integer"),
        ("SCRUBEXIF_ON_DUPLICATE", "unsupported"),
    ],
)
def test_malformed_environment_does_not_warn_for_informational_exit(
    tmp_path: Path,
    arguments: tuple[str, ...],
    expected_output: str,
    variable: str,
    value: str,
) -> None:
    """Help and version remain clean when environment defaults are malformed.

    Args:
        tmp_path: Isolated filesystem root for the subprocess environment.
        arguments: Informational CLI arguments under test.
        expected_output: Text that must appear on standard output.
        variable: Environment variable receiving an invalid value.
        value: Invalid environment value.

    Returns:
        None.
    """
    result = _run_cli(
        tmp_path,
        arguments,
        {variable: value},
    )

    assert result.returncode == 0
    assert expected_output in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    ("variable", "value", "warning"),
    [
        (
            "SCRUBEXIF_STABLE_SECONDS",
            "not-an-integer",
            "SCRUBEXIF_STABLE_SECONDS='not-an-integer' is not an integer",
        ),
        (
            "SCRUBEXIF_ON_DUPLICATE",
            "unsupported",
            "SCRUBEXIF_ON_DUPLICATE='unsupported' is not one of move/fail/delete",
        ),
    ],
)
def test_malformed_environment_warns_on_nonquiet_operational_run(
    tmp_path: Path,
    variable: str,
    value: str,
    warning: str,
) -> None:
    """A non-quiet operational run reports the environment fallback.

    Args:
        tmp_path: Isolated filesystem root for the successful run.
        variable: Environment variable receiving an invalid value.
        value: Invalid environment value.
        warning: Diagnostic expected on standard error.

    Returns:
        None.
    """
    result = _run_cli(tmp_path, OPERATIONAL_ARGS, {variable: value})

    assert result.returncode == 0
    assert warning in result.stderr
    assert "SCRUBEXIF_SUMMARY schema=2" in result.stdout


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("SCRUBEXIF_STABLE_SECONDS", "not-an-integer"),
        ("SCRUBEXIF_ON_DUPLICATE", "unsupported"),
    ],
)
def test_malformed_environment_warning_is_suppressed_by_quiet_success(
    tmp_path: Path,
    variable: str,
    value: str,
) -> None:
    """A successful quiet operational run emits no environment warning.

    Args:
        tmp_path: Isolated filesystem root for the successful run.
        variable: Environment variable receiving an invalid value.
        value: Invalid environment value.

    Returns:
        None.
    """
    result = _run_cli(
        tmp_path,
        (*OPERATIONAL_ARGS, "--quiet"),
        {variable: value},
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
