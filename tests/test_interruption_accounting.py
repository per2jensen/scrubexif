# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify all processing modes retain their in-flight input on interruption."""

from __future__ import annotations

from pathlib import Path
from typing import NoReturn

import pytest

from scrubexif import modes, pipeline, scrub
from scrubexif.context import ScrubContext


def _raise_keyboard_interrupt(*args: object, **kwargs: object) -> NoReturn:
    """Simulate a signal interrupt while the scrub pipeline is active.

    Args:
        *args: Ignored pipeline arguments.
        **kwargs: Ignored pipeline keyword arguments.

    Raises:
        KeyboardInterrupt: Always.
    """
    del args, kwargs
    raise KeyboardInterrupt


def _context(root: Path) -> ScrubContext:
    """Build a complete auto-mode-compatible context under one test root.

    Args:
        root: Temporary photos root.

    Returns:
        Context whose input and output directories are isolated in root.
    """
    return ScrubContext(
        photos_root=root,
        input_dir=root / "input",
        output_dir=root / "output",
        processed_dir=root / "processed",
        errors_dir=root / "errors",
    )


def _assert_interrupted_active_input_recorded(
    summary: scrub.ScrubSummary,
    expected_path: Path,
) -> None:
    """Record and reconcile the failed outcome retained by a mode loop.

    Args:
        summary: Mode summary containing the active in-flight input.
        expected_path: Resolved JPEG expected to remain active.

    Returns:
        None.
    """
    assert summary.report.active_input == expected_path.resolve()
    assert summary.record_interrupted_active_input(
        "Run interrupted while the input was being processed"
    )
    summary.report.validate()
    assert summary.total == 1
    assert summary.report.failed == 1


def test_simple_mode_interruption_retains_active_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default safe mode retains the admitted JPEG when its scrub is interrupted.

    Args:
        tmp_path: Isolated filesystem root for the photos tree.
        monkeypatch: Fixture used to inject the signal-equivalent interruption.

    Returns:
        None.
    """
    root = tmp_path / "photos"
    root.mkdir()
    photo = root / "photo.jpg"
    photo.write_bytes(b"not-read-after-pipeline-interrupt")
    ctx = ScrubContext(
        photos_root=root,
        input_dir=root / "input",
        output_dir=root / "output",
        processed_dir=root / "processed",
        errors_dir=root / "errors",
    )
    summary = scrub.ScrubSummary()

    # A synchronous Python call cannot otherwise receive a signal exactly at
    # the pipeline boundary; inject the exception equivalent at that OS boundary.
    monkeypatch.setattr(pipeline, "scrub_file", _raise_keyboard_interrupt)
    with pytest.raises(KeyboardInterrupt):
        modes.simple_scrub(summary=summary, ctx=ctx)

    _assert_interrupted_active_input_recorded(summary, photo)


def test_auto_mode_interruption_retains_active_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto mode retains the admitted intake JPEG when its scrub is interrupted.

    Args:
        tmp_path: Isolated filesystem root for the auto-mode directories.
        monkeypatch: Fixture used to inject the signal-equivalent interruption.

    Returns:
        None.
    """
    root = tmp_path / "photos"
    ctx = _context(root)
    for directory in (
        ctx.input_dir,
        ctx.output_dir,
        ctx.processed_dir,
        ctx.errors_dir,
    ):
        directory.mkdir(parents=True)
    photo = ctx.input_dir / "photo.jpg"
    photo.write_bytes(b"not-read-after-pipeline-interrupt")
    summary = scrub.ScrubSummary()

    # See the simple-mode test for why this OS-level interruption is injected.
    monkeypatch.setattr(pipeline, "scrub_file", _raise_keyboard_interrupt)
    with pytest.raises(KeyboardInterrupt):
        modes.auto_scrub(
            summary=summary,
            ctx=ctx,
            stable_seconds=0,
        )

    _assert_interrupted_active_input_recorded(summary, photo)


def test_manual_mode_interruption_retains_active_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clean-inline mode retains the selected JPEG when its scrub is interrupted.

    Args:
        tmp_path: Isolated filesystem root containing the selected JPEG.
        monkeypatch: Fixture used to inject the signal-equivalent interruption.

    Returns:
        None.
    """
    photo = tmp_path / "photo.jpg"
    photo.write_bytes(b"not-read-after-pipeline-interrupt")
    summary = scrub.ScrubSummary()

    # See the simple-mode test for why this OS-level interruption is injected.
    monkeypatch.setattr(pipeline, "scrub_file", _raise_keyboard_interrupt)
    with pytest.raises(KeyboardInterrupt):
        modes.manual_scrub(
            [photo],
            summary=summary,
            recursive=False,
        )

    _assert_interrupted_active_input_recorded(summary, photo)
