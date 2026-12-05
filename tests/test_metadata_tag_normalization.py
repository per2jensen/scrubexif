# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for ExifTool tag-value normalization during extraction."""

from __future__ import annotations

from pathlib import Path

import pytest

from scrubexif import pipeline
from scrubexif.exiftool_parse import normalize_extracted_value
from scrubexif.outcomes import OutcomeKind

PRIVATE_FIXTURE = Path(__file__).parent / "private-assets" / "IMG_20140206_184227.jpg"


def test_normalize_extracted_value_collapses_padded_array() -> None:
    """A padded multi-value ISO string collapses to its leading value."""
    assert normalize_extracted_value("125 0 0") == "125"


def test_normalize_extracted_value_keeps_single_values() -> None:
    """Single numeric and string values are unchanged."""
    assert normalize_extracted_value("0.039996") == "0.039996"
    assert normalize_extracted_value(125) == 125
    assert normalize_extracted_value(2.75) == 2.75


@pytest.mark.private
def test_scrub_file_succeeds_with_padded_iso(tmp_path: Path) -> None:
    """A real file with ISO stored as a padded array scrubs successfully."""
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
