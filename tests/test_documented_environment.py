# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the documented environment variables are honored by the CLI."""

from __future__ import annotations

from pathlib import Path

import pytest

from scrubexif import modes, scrub
from scrubexif.cli import _env_duplicate_policy, _env_stable_seconds
from scrubexif.context import default_context
from scrubexif.subprocess_tools import tool_timeout


def test_photos_root_env_controls_default_context(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """SCRUBEXIF_PHOTOS_ROOT overrides the default photos root."""
    root = tmp_path / "photos"
    monkeypatch.setenv("SCRUBEXIF_PHOTOS_ROOT", str(root))

    ctx = default_context()

    assert ctx.photos_root == root
    assert ctx.input_dir == root / "input"
    assert ctx.output_dir == root / "output"


def test_on_duplicate_env_is_forwarded_to_auto_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """SCRUBEXIF_ON_DUPLICATE is used as the parser default for --on-duplicate."""
    root = tmp_path / "photos"
    monkeypatch.setenv("SCRUBEXIF_PHOTOS_ROOT", str(root))
    monkeypatch.setenv("SCRUBEXIF_ON_DUPLICATE", "delete")
    captured: dict[str, object] = {}

    def fake_auto_scrub(summary: object, **kwargs: object) -> object:
        captured.update(kwargs)
        return summary

    monkeypatch.setattr(modes, "auto_scrub", fake_auto_scrub)

    status = scrub.main(["--from-input", "--state-file", "disabled"])

    assert status == 0
    assert captured["on_duplicate"] == "delete"


def test_stable_seconds_env_is_forwarded_to_auto_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """SCRUBEXIF_STABLE_SECONDS is used as the parser default for --stable-seconds."""
    root = tmp_path / "photos"
    monkeypatch.setenv("SCRUBEXIF_PHOTOS_ROOT", str(root))
    monkeypatch.setenv("SCRUBEXIF_STABLE_SECONDS", "42")
    captured: dict[str, object] = {}

    def fake_auto_scrub(summary: object, **kwargs: object) -> object:
        captured.update(kwargs)
        return summary

    monkeypatch.setattr(modes, "auto_scrub", fake_auto_scrub)

    status = scrub.main(["--from-input", "--state-file", "disabled"])

    assert status == 0
    assert captured["stable_seconds"] == 42


def test_subprocess_timeout_env_controls_tool_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS controls the external tool budget."""
    monkeypatch.setenv("SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS", "7")

    assert tool_timeout() == 7.0


def test_malformed_stable_seconds_env_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A non-integer stability env value falls back to the default."""
    monkeypatch.setenv("SCRUBEXIF_STABLE_SECONDS", "abc")
    assert _env_stable_seconds() == 120


def test_negative_stable_seconds_env_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A negative stability env value falls back to the default."""
    monkeypatch.setenv("SCRUBEXIF_STABLE_SECONDS", "-5")
    assert _env_stable_seconds() == 120


def test_invalid_duplicate_policy_env_falls_back_to_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unknown duplicate-policy env value falls back to move."""
    monkeypatch.setenv("SCRUBEXIF_ON_DUPLICATE", "foo")
    assert _env_duplicate_policy() == "move"


def test_version_does_not_crash_on_malformed_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--version must not crash when an environment default is malformed."""
    monkeypatch.setenv("SCRUBEXIF_STABLE_SECONDS", "abc")
    assert scrub.main(["--version"]) == 0
