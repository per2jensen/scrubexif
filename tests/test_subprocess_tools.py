# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for bounded subprocess execution of external scrub tools."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scrubexif.metadata_tools import (
    check_exiftool,
    extract_wanted_tags,
    run_jpegtran,
)
from scrubexif.subprocess_tools import (
    DEFAULT_TOOL_TIMEOUT_SECONDS,
    TOOL_TIMEOUT_ENV,
    ToolMissingError,
    ToolTerminatedError,
    ToolTimeoutError,
    tool_timeout,
)
from scrubexif.summary import ControlledRunExit


def _write_executable(bindir: Path, name: str, body: str) -> Path:
    """Create an executable helper script named *name* inside *bindir*."""
    script = bindir / name
    script.write_text(body, encoding="utf-8")
    script.chmod(0o755)
    return script


def _prepend_path(monkeypatch: pytest.MonkeyPatch, bindir: Path) -> None:
    """Put *bindir* first on PATH without hiding system utilities."""
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '')}")


def test_tool_timeout_uses_default_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """An absent timeout variable selects the default budget."""
    monkeypatch.delenv(TOOL_TIMEOUT_ENV, raising=False)
    assert tool_timeout() == DEFAULT_TOOL_TIMEOUT_SECONDS


def test_tool_timeout_reads_valid_env_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """A positive numeric value becomes the configured timeout."""
    monkeypatch.setenv(TOOL_TIMEOUT_ENV, "3.5")
    assert tool_timeout() == 3.5


def test_tool_timeout_non_numeric_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unparseable value cannot produce a broken timeout."""
    monkeypatch.setenv(TOOL_TIMEOUT_ENV, "not-a-number")
    assert tool_timeout() == DEFAULT_TOOL_TIMEOUT_SECONDS


def test_tool_timeout_zero_disables_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """A zero value disables the timeout budget."""
    monkeypatch.setenv(TOOL_TIMEOUT_ENV, "0")
    assert tool_timeout() is None


def test_check_exiftool_passes_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """check_exiftool() does not exit when exiftool is on PATH."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write_executable(bindir, "exiftool", "#!/bin/sh\nexit 0\n")
    _prepend_path(monkeypatch, bindir)
    check_exiftool()


def test_check_exiftool_exits_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """check_exiftool() aborts with exiftool_missing when it is absent."""
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))
    with pytest.raises(ControlledRunExit) as exc_info:
        check_exiftool()
    assert exc_info.value.failure.reason_code == "exiftool_missing"


def test_extract_wanted_tags_times_out_with_tool_timeout_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hanging exiftool is killed and reported as a timeout."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"\xff\xd8\xff\xd9")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write_executable(bindir, "exiftool", "#!/bin/sh\nexec /bin/sleep 5\n")
    _prepend_path(monkeypatch, bindir)
    monkeypatch.setenv(TOOL_TIMEOUT_ENV, "0.2")

    with pytest.raises(ToolTimeoutError):
        extract_wanted_tags(source)


def test_run_jpegtran_times_out_with_tool_timeout_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hanging jpegtran is killed and reported as a timeout."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"\xff\xd8\xff\xd9")
    output = tmp_path / "out.jpg"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write_executable(bindir, "jpegtran", "#!/bin/sh\nexec /bin/sleep 5\n")
    _prepend_path(monkeypatch, bindir)
    monkeypatch.setenv(TOOL_TIMEOUT_ENV, "0.2")

    with pytest.raises(ToolTimeoutError):
        run_jpegtran(source, output)


def test_run_jpegtran_terminated_by_signal_raises_terminated_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A signal-killed jpegtran is reported distinctly from a normal failure."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"\xff\xd8\xff\xd9")
    output = tmp_path / "out.jpg"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _write_executable(bindir, "jpegtran", "#!/bin/sh\nkill -9 $$\n")
    _prepend_path(monkeypatch, bindir)

    with pytest.raises(ToolTerminatedError):
        run_jpegtran(source, output)


def test_extract_wanted_tags_missing_exiftool_raises_missing_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing exiftool binary is reported as a missing-tool failure."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"\xff\xd8\xff\xd9")
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    with pytest.raises(ToolMissingError):
        extract_wanted_tags(source)
