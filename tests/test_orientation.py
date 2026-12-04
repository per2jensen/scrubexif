# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for EXIF orientation normalization during paranoia scrubbing."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from scrubexif.metadata_tools import orientation_transform
from scrubexif.scrub import _do_scrub_pipeline

EXIFTOOL = shutil.which("exiftool")
JPEGTRAN = shutil.which("jpegtran")

skipif_no_jpegtran = pytest.mark.skipif(not JPEGTRAN, reason="jpegtran not installed")
skipif_no_exiftool = pytest.mark.skipif(not EXIFTOOL, reason="exiftool not installed")


def _write_plain_jpeg(path: Path, size: tuple[int, int] = (32, 16)) -> None:
    """Write a baseline JPEG without any EXIF metadata."""
    Image.new("RGB", size, (20, 40, 60)).save(path, "JPEG")


def _write_oriented_jpeg(
    path: Path,
    orientation: int,
    size: tuple[int, int] = (32, 16),
) -> None:
    """Write a JPEG whose EXIF Orientation tag equals ``orientation``."""
    _write_plain_jpeg(path, size)
    subprocess.run(
        [
            EXIFTOOL,
            "-overwrite_original",
            "-n",
            f"-Orientation={orientation}",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def _exif_orientation(path: Path) -> int | None:
    """Return the numeric EXIF Orientation tag, or None when absent."""
    result = subprocess.run(
        [EXIFTOOL, "-n", "-s3", "-Orientation", str(path)],
        capture_output=True,
        text=True,
    )
    value = result.stdout.strip()
    return int(value) if value else None


@pytest.mark.parametrize(
    ("orientation", "expected"),
    [
        (1, ()),
        (2, ("-flip", "horizontal")),
        (3, ("-rotate", "180")),
        (4, ("-flip", "vertical")),
        (5, ("-transpose",)),
        (6, ("-rotate", "90")),
        (7, ("-transverse",)),
        (8, ("-rotate", "270")),
    ],
)
@skipif_no_exiftool
def test_orientation_transform_maps_exif_orientation(
    tmp_path: Path,
    orientation: int,
    expected: tuple[str, ...],
) -> None:
    """Every EXIF orientation maps to the lossless jpegtran transform."""
    source = tmp_path / "oriented.jpg"
    _write_oriented_jpeg(source, orientation)

    assert orientation_transform(source) == expected


def test_orientation_transform_absent_orientation_returns_empty(tmp_path: Path) -> None:
    """A JPEG without EXIF orientation needs no transform."""
    source = tmp_path / "plain.jpg"
    _write_plain_jpeg(source)

    assert orientation_transform(source) == ()


def test_orientation_transform_non_jpeg_returns_empty(tmp_path: Path) -> None:
    """An unparseable source fails closed to no rotation."""
    source = tmp_path / "not-a-jpeg.jpg"
    source.write_bytes(b"definitely not a jpeg")

    assert orientation_transform(source) == ()


@skipif_no_jpegtran
@skipif_no_exiftool
def test_paranoia_scrub_normalizes_orientation_6(tmp_path: Path) -> None:
    """Orientation 6 pixels are rotated 90 degrees before metadata is stripped."""
    source = tmp_path / "portrait.jpg"
    _write_oriented_jpeg(source, 6, size=(32, 16))
    output = tmp_path / "scrubbed.jpg"

    _do_scrub_pipeline(
        source,
        output,
        paranoia=True,
        copyright_text=None,
        comment_text=None,
    )

    with Image.open(output) as image:
        assert image.size == (16, 32)
    assert _exif_orientation(output) is None


@skipif_no_jpegtran
@skipif_no_exiftool
def test_paranoia_scrub_leaves_orientation_1_dimensions_unchanged(
    tmp_path: Path,
) -> None:
    """A normally oriented source is not needlessly rotated."""
    source = tmp_path / "landscape.jpg"
    _write_oriented_jpeg(source, 1, size=(32, 16))
    output = tmp_path / "scrubbed.jpg"

    _do_scrub_pipeline(
        source,
        output,
        paranoia=True,
        copyright_text=None,
        comment_text=None,
    )

    with Image.open(output) as image:
        assert image.size == (32, 16)
    assert _exif_orientation(output) is None
