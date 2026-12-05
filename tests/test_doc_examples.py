# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI-level checks for the README and DETAILS documentation examples."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from scrubexif import scrub

SAMPLE_IMAGE = Path(__file__).parent / "assets" / "sample_with_exif.jpg"


def _photos_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a photos root and point the CLI at it."""
    root = tmp_path / "photos"
    root.mkdir()
    monkeypatch.setenv("SCRUBEXIF_PHOTOS_ROOT", str(root))
    return root


def test_quick_start_default_safe_mode_copies_and_keeps_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """README quick start: current directory is scrubbed into output/ non-destructively."""
    root = _photos_root(tmp_path, monkeypatch)
    original = shutil.copy2(SAMPLE_IMAGE, root / "photo.jpg")

    status = scrub.main(["--state-file", "disabled"])

    assert status == 0
    assert (root / "output" / "photo.jpg").is_file()
    assert (root / "photo.jpg").read_bytes() == Path(original).read_bytes()


def test_explicit_output_accepts_preexisting_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """README -o example: an explicitly supplied output dir may already exist."""
    root = _photos_root(tmp_path, monkeypatch)
    scrubbed = root / "scrubbed"
    scrubbed.mkdir()
    shutil.copy2(SAMPLE_IMAGE, root / "photo.jpg")

    status = scrub.main(["-o", "scrubbed", "--state-file", "disabled"])

    assert status == 0
    assert (scrubbed / "photo.jpg").is_file()


def test_default_output_refused_when_preexisting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """README safety guard: default output/ must not already exist."""
    root = _photos_root(tmp_path, monkeypatch)
    (root / "output").mkdir()
    shutil.copy2(SAMPLE_IMAGE, root / "photo.jpg")

    status = scrub.main(["--state-file", "disabled"])

    assert status == 1
    assert "Output directory already exists" in capsys.readouterr().err


def test_dry_run_example_records_plan_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """DETAILS dry-run example: plans are recorded and no file is scrubbed."""
    root = _photos_root(tmp_path, monkeypatch)
    shutil.copy2(SAMPLE_IMAGE, root / "photo.jpg")

    status = scrub.main(["--dry-run", "--state-file", "disabled"])

    assert status == 0
    assert "planned=1" in capsys.readouterr().out
    assert not (root / "output" / "photo.jpg").exists()


def test_preview_example_does_not_publish_or_modify_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """DETAILS preview example: disposable scrub-and-audit with no publication."""
    root = _photos_root(tmp_path, monkeypatch)
    source = root / "photo.jpg"
    shutil.copy2(SAMPLE_IMAGE, source)
    original_bytes = source.read_bytes()

    status = scrub.main(["--preview", "--state-file", "disabled"])

    assert status == 0
    assert "previewed=1" in capsys.readouterr().out
    assert not (root / "output").exists()
    assert source.read_bytes() == original_bytes
