# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for ExifTool warning classification during ICC extraction."""

from __future__ import annotations

from pathlib import Path

import pytest

from scrubexif import pipeline
from scrubexif.exiftool_parse import stderr_is_minor_only
from scrubexif.metadata_tools import extract_icc_profile
from scrubexif.outcomes import OutcomeKind

PRIVATE_FIXTURE = Path(__file__).parent / "private-assets" / "PB161159.JPG"


def test_minor_only_accepts_minor_warning() -> None:
    """A stderr containing only [minor] warnings is tolerated."""
    assert stderr_is_minor_only(
        "Warning: [minor] Error reading PreviewImage from file - photo.jpg"
    )


def test_minor_only_accepts_empty_stderr() -> None:
    """Empty stderr contains no non-minor diagnostics."""
    assert stderr_is_minor_only("")


def test_minor_only_rejects_unprefixed_warning() -> None:
    """A warning without the [minor] prefix must fail closed."""
    assert not stderr_is_minor_only("Warning: something went wrong")


def test_minor_only_rejects_mixed_warnings() -> None:
    """One non-minor line poisons an otherwise minor-only stream."""
    assert not stderr_is_minor_only(
        "Warning: [minor] Error reading PreviewImage\nError: real failure"
    )


@pytest.mark.private
def test_icc_extraction_returns_false_for_minor_warning_without_icc(
    tmp_path: Path,
) -> None:
    """A minor PreviewImage warning with no ICC profile is not an error."""
    if not PRIVATE_FIXTURE.exists():
        pytest.skip("private fixture missing")

    icc_path = tmp_path / "icc.bin"

    assert extract_icc_profile(PRIVATE_FIXTURE, icc_path) is False
    assert not icc_path.exists()


@pytest.mark.private
def test_scrub_file_succeeds_despite_minor_previewimage_warning(
    tmp_path: Path,
) -> None:
    """The full normal-mode pipeline no longer rejects this real camera file."""
    if not PRIVATE_FIXTURE.exists():
        pytest.skip("private fixture missing")

    output_dir = tmp_path / "out"
    output_dir.mkdir()

    result = pipeline.scrub_file(
        PRIVATE_FIXTURE,
        output_path=output_dir,
        paranoia=False,
    )

    assert result.kind is OutcomeKind.SCRUBBED
    assert (output_dir / PRIVATE_FIXTURE.name).is_file()
