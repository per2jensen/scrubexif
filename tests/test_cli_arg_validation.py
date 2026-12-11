# SPDX-License-Identifier: GPL-3.0-or-later
"""
Tests for CLI argument-combination validation in scrub.main().

Each documented constraint has both a negative test (invalid combo → nonzero
status, final summary, and a clear message) and a positive test (valid usage →
argument validation passes, mode function is reached).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from scrubexif import modes, paths, scrub
from scrubexif.scrub import ScrubSummary
from tests.conftest import SAMPLE_BYTES

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run_main(argv: list[str], monkeypatch) -> tuple[int, str]:
    """Invoke scrub.main() with the given argv; return (returncode, stderr)."""
    # argv is injected directly because main(argv=None) reads sys.argv.
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as exc_info:
        scrub.main()
    return exc_info.value.code


def _setup_dirs(tmp_path: Path, monkeypatch) -> dict[str, Path]:
    """Create a minimal photos directory tree and monkeypatch all module-level paths."""
    root = tmp_path / "photos"
    input_dir = root / "input"
    output_dir = root / "output"
    processed_dir = root / "processed"
    errors_dir = root / "errors"
    for d in (input_dir, output_dir, processed_dir, errors_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("SCRUBEXIF_PHOTOS_ROOT", str(root))
    monkeypatch.setenv("SCRUBEXIF_STATE", str(root / ".state.json"))

    return {"root": root, "input": input_dir, "output": output_dir,
            "processed": processed_dir, "errors": errors_dir}


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--rename-plan-max-files", "0"),
        ("--rename-plan-timeout-seconds", "0"),
        ("--rename-plan-max-mib", "-1"),
    ],
)
def test_rename_plan_limits_reject_non_positive_values(
    option: str,
    value: str,
) -> None:
    """Every rename-planning circuit breaker must be strictly positive."""
    with pytest.raises(SystemExit) as exc_info:
        scrub.main([option, value])

    assert exc_info.value.code == 2


def test_rename_plan_limits_are_forwarded_to_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validated CLI limits reach the selected scrub mode as bytes and seconds."""
    _setup_dirs(tmp_path, monkeypatch)
    captured: list[object] = []

    def fake_simple_scrub(
        summary: ScrubSummary,
        **kwargs: object,
    ) -> ScrubSummary:
        """Capture the planner limits without performing filesystem work."""
        captured.append(kwargs["rename_plan_limits"])
        return summary

    monkeypatch.setattr(modes, "simple_scrub", fake_simple_scrub)

    rc = scrub.main(
        [
            "--rename-plan-max-files",
            "123",
            "--rename-plan-timeout-seconds",
            "4.5",
            "--rename-plan-max-mib",
            "7",
        ]
    )

    assert rc == 0
    limits = captured[0]
    assert limits.max_files == 123
    assert limits.max_seconds == 4.5
    assert limits.max_database_bytes == 7 * 1024 * 1024


def test_max_files_zero_is_accepted() -> None:
    """The CLI accepts an explicitly empty discovery scope.

    Returns:
        None.
    """
    assert scrub.main(["--max-files", "0", "--version"]) == 0


def test_max_files_negative_value_is_rejected() -> None:
    """The CLI rejects a negative processing-attempt limit.

    Returns:
        None.
    """
    with pytest.raises(SystemExit) as exc_info:
        scrub.main(["--max-files", "-1"])

    assert exc_info.value.code == 2


def test_stable_seconds_negative_value_is_rejected() -> None:
    """The CLI rejects a negative stability window."""
    with pytest.raises(SystemExit) as exc_info:
        scrub.main(["--stable-seconds", "-1"])

    assert exc_info.value.code == 2


# ---------------------------------------------------------------------------
# Constraint: positional files + -o routes to simple_scrub (no --clean-inline needed)
# ---------------------------------------------------------------------------

def test_files_without_clean_inline_accepted(tmp_path, monkeypatch):
    """Positional file arguments without --clean-inline must be accepted and routed
    to simple_scrub with an explicit file list (not rejected)."""
    dirs = _setup_dirs(tmp_path, monkeypatch)
    photo = dirs["root"] / "photo.jpg"
    photo.write_bytes(SAMPLE_BYTES)

    captured: list[dict] = []

    def fake_simple_scrub(summary, **kwargs):
        captured.append(kwargs)
        return summary

    # Mode fakes isolate argument validation from the real mode pipelines.
    monkeypatch.setattr(modes, "simple_scrub", fake_simple_scrub)
    monkeypatch.setattr(sys, "argv", ["scrub", str(photo)])

    scrub.main()

    assert len(captured) == 1
    assert captured[0].get("explicit_files") is not None, \
        "explicit_files must be forwarded to simple_scrub"


def test_files_with_clean_inline_accepted(tmp_path, monkeypatch):
    """Positional file arguments combined with --clean-inline must pass validation."""
    dirs = _setup_dirs(tmp_path, monkeypatch)
    photo = dirs["root"] / "photo.jpg"
    photo.write_bytes(SAMPLE_BYTES)

    scrub_calls: list[list[Path]] = []

    def fake_manual_scrub(files, summary, **kwargs):
        scrub_calls.append(list(files))
        return summary

    monkeypatch.setattr(modes, "manual_scrub", fake_manual_scrub)
    monkeypatch.setattr(sys, "argv", ["scrub", "--clean-inline", "--dry-run", str(photo)])

    scrub.main()

    assert len(scrub_calls) == 1, "manual_scrub must be called once"
    assert photo.resolve() in scrub_calls[0], "Resolved photo path must be forwarded"


def test_preview_with_auto_mode_is_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Preview rejects the auto-mode intake and source-finalization workflow.

    Args:
        capsys: Pytest output capture fixture.

    Returns:
        None.
    """
    exit_code = scrub.main(["--preview", "--from-input"])
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "--preview cannot be used with --from-input auto mode" in (
        captured.err
    )
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


# ---------------------------------------------------------------------------
# Constraint: --clean-inline and --from-input are mutually exclusive
# ---------------------------------------------------------------------------

def test_clean_inline_and_from_input_rejected(monkeypatch, capsys):
    """--clean-inline combined with --from-input must exit with an error."""
    monkeypatch.setattr(sys, "argv", ["scrub", "--clean-inline", "--from-input"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "--clean-inline and --from-input cannot be used together" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_from_input_without_clean_inline_accepted(tmp_path, monkeypatch):
    """--from-input without --clean-inline must pass validation and reach auto_scrub."""
    _setup_dirs(tmp_path, monkeypatch)

    auto_calls: list[dict] = []

    def fake_auto_scrub(**kwargs):
        auto_calls.append(kwargs)
        return ScrubSummary()

    monkeypatch.setattr(modes, "auto_scrub", fake_auto_scrub)
    monkeypatch.setattr(paths, "guard_auto_mode_dirs", lambda *_a, **_kw: None)
    monkeypatch.setattr(sys, "argv", ["scrub", "--from-input", "--dry-run"])

    scrub.main()

    assert len(auto_calls) == 1, "auto_scrub must be called once"
    assert auto_calls[0]["dry_run"] is True


# ---------------------------------------------------------------------------
# Constraint: --output cannot be used with --clean-inline
# ---------------------------------------------------------------------------

def test_output_with_clean_inline_rejected(tmp_path, monkeypatch, capsys):
    """--output combined with --clean-inline must exit with an error."""
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--output", str(tmp_path / "out"), "--clean-inline"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "--output cannot be used with --clean-inline" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_output_without_clean_inline_accepted(tmp_path, monkeypatch):
    """--output without --clean-inline must pass validation and reach simple_scrub."""
    _setup_dirs(tmp_path, monkeypatch)
    custom_output = tmp_path / "custom_out"

    simple_calls: list[dict] = []

    def fake_simple_scrub(summary, **kwargs):
        simple_calls.append(kwargs)
        return summary

    monkeypatch.setattr(modes, "simple_scrub", fake_simple_scrub)
    monkeypatch.setattr(sys, "argv", ["scrub", "--output", str(custom_output)])

    scrub.main()

    assert len(simple_calls) == 1, "simple_scrub must be called once"


# ---------------------------------------------------------------------------
# Constraint: --output cannot be used with --from-input
# ---------------------------------------------------------------------------

def test_output_with_from_input_rejected(tmp_path, monkeypatch, capsys):
    """--output combined with --from-input must exit with an error."""
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--output", str(tmp_path / "out"), "--from-input"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "--output cannot be used with --from-input" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_from_input_without_output_accepted(tmp_path, monkeypatch):
    """--from-input without --output must pass validation and reach auto_scrub."""
    _setup_dirs(tmp_path, monkeypatch)

    auto_calls: list[dict] = []

    def fake_auto_scrub(**kwargs):
        auto_calls.append(kwargs)
        return ScrubSummary()

    monkeypatch.setattr(modes, "auto_scrub", fake_auto_scrub)
    monkeypatch.setattr(paths, "guard_auto_mode_dirs", lambda *_a, **_kw: None)
    monkeypatch.setattr(sys, "argv", ["scrub", "--from-input", "--dry-run"])

    scrub.main()

    assert len(auto_calls) == 1, "auto_scrub must be called once"


# ---------------------------------------------------------------------------
# Constraint: --paranoia is incompatible with --copyright and --comment
#
# Promise: --paranoia does not restore EXIF/XMP stamps; accepting a copyright
# or comment would silently contradict that policy, so the combination is refused.
# ---------------------------------------------------------------------------

def test_paranoia_with_copyright_rejected(monkeypatch, capsys):
    """--paranoia combined with --copyright must exit with an error."""
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--paranoia", "--copyright", "ACME"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "cannot be combined with --paranoia" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_paranoia_with_comment_rejected(monkeypatch, capsys):
    """--paranoia combined with --comment must exit with an error."""
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--paranoia", "--comment", "private"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "cannot be combined with --paranoia" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_paranoia_with_copyright_and_comment_rejected(monkeypatch, capsys):
    """--paranoia combined with both --copyright and --comment must exit with an error."""
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--paranoia",
                         "--copyright", "ACME", "--comment", "private"])

    exit_code = scrub.main()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "cannot be combined with --paranoia" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1


def test_paranoia_alone_accepted_and_forwarded(tmp_path, monkeypatch):
    """--paranoia without --copyright or --comment must pass validation and
    reach the mode function with paranoia=True."""
    dirs = _setup_dirs(tmp_path, monkeypatch)
    photo = dirs["root"] / "photo.jpg"
    photo.write_bytes(SAMPLE_BYTES)

    manual_calls: list[dict] = []

    def fake_manual_scrub(files, summary, **kwargs):
        manual_calls.append(kwargs)
        return summary

    monkeypatch.setattr(modes, "manual_scrub", fake_manual_scrub)
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--paranoia", "--dry-run", str(photo)])

    scrub.main()

    assert len(manual_calls) == 1, "manual_scrub must be called once"
    assert manual_calls[0]["paranoia"] is True, "paranoia=True must be forwarded to manual_scrub"


def test_copyright_without_paranoia_accepted_and_forwarded(tmp_path, monkeypatch):
    """--copyright without --paranoia must pass validation and reach the mode
    function with the copyright text intact."""
    dirs = _setup_dirs(tmp_path, monkeypatch)
    photo = dirs["root"] / "photo.jpg"
    photo.write_bytes(SAMPLE_BYTES)

    manual_calls: list[dict] = []

    def fake_manual_scrub(files, summary, **kwargs):
        manual_calls.append(kwargs)
        return summary

    monkeypatch.setattr(modes, "manual_scrub", fake_manual_scrub)
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--dry-run",
                         "--copyright", "ACME Corp", str(photo)])

    scrub.main()

    assert len(manual_calls) == 1, "manual_scrub must be called once"
    assert manual_calls[0]["copyright_text"] == "ACME Corp"


def test_comment_without_paranoia_accepted_and_forwarded(tmp_path, monkeypatch):
    """--comment without --paranoia must pass validation and reach the mode
    function with the comment text intact."""
    dirs = _setup_dirs(tmp_path, monkeypatch)
    photo = dirs["root"] / "photo.jpg"
    photo.write_bytes(SAMPLE_BYTES)

    manual_calls: list[dict] = []

    def fake_manual_scrub(files, summary, **kwargs):
        manual_calls.append(kwargs)
        return summary

    monkeypatch.setattr(modes, "manual_scrub", fake_manual_scrub)
    monkeypatch.setattr(sys, "argv",
                        ["scrub", "--clean-inline", "--dry-run",
                         "--comment", "scrubbed by ACME", str(photo)])

    scrub.main()

    assert len(manual_calls) == 1, "manual_scrub must be called once"
    assert manual_calls[0]["comment_text"] == "scrubbed by ACME"
