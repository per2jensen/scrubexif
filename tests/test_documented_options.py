# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-check the documented CLI options against the argparse --help surface."""

from __future__ import annotations

import contextlib
import io
import re

import pytest

from scrubexif import scrub

# Keep this in sync with the README "Common Options" list and the DETAILS CLI
# reference table; see doc/doc-cli-audit-matrix.md for the full inventory.
DOCUMENTED_LONG_OPTIONS = frozenset({
    "--from-input",
    "--clean-inline",
    "--rename",
    "--debug",
    "--recursive",
    "--show-tags",
    "--paranoia",
    "--preview",
    "--show-container-paths",
    "--quiet",
    "--max-files",
    "--rename-plan-max-files",
    "--rename-plan-timeout-seconds",
    "--rename-plan-max-mib",
    "--dry-run",
    "--on-duplicate",
    "--delete-original",
    "--copyright",
    "--comment",
    "--log-level",
    "--stable-seconds",
    "--state-file",
    "--output",
    "--version",
})

# argparse adds this automatically and it is not part of the documentation.
AUTO_LONG_OPTIONS = frozenset({"--help"})


def _help_long_options() -> set[str]:
    """Return every long option string printed by ``--help``."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        with pytest.raises(SystemExit) as exc_info:
            scrub.main(["--help"])
        assert exc_info.value.code == 0
    return set(re.findall(r"--[a-z][a-z0-9-]*", buffer.getvalue()))


def test_documented_options_appear_in_help() -> None:
    """Every documented option must exist in the CLI help output."""
    missing = sorted(DOCUMENTED_LONG_OPTIONS - _help_long_options())
    assert not missing, f"documented options missing from --help: {missing}"


def test_help_options_are_documented() -> None:
    """Every long option in --help must be documented (except --help itself)."""
    undocumented = sorted(
        _help_long_options() - DOCUMENTED_LONG_OPTIONS - AUTO_LONG_OPTIONS
    )
    assert not undocumented, f"undocumented options in --help: {undocumented}"
