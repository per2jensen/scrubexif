# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for source stability and private temp-directory lifecycle guards."""

from __future__ import annotations

import errno
from pathlib import Path

import pytest

from scrubexif import pipeline
from scrubexif.jpeg_audit import CANONICAL_JFIF_SEGMENT
from scrubexif.outcomes import OutcomeKind
from scrubexif.pipeline import (
    SourceChangedError,
    SourceUnavailableError,
    TempDirCreationError,
    _capture_source_snapshot,
    _create_operation_dir,
    _remove_operation_dir,
    _verify_source_unchanged,
)

SAFE_JPEG_BYTES = (
    b"\xff\xd8"
    + CANONICAL_JFIF_SEGMENT
    + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    + b"\x11\xff\xd9"
)


def _write_bytes(path: Path, data: bytes) -> None:
    path.write_bytes(data)


def test_capture_source_snapshot_records_identity(tmp_path: Path) -> None:
    """A present source yields a populated identity snapshot."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"source-bytes")

    snapshot = _capture_source_snapshot(source)

    assert snapshot.size == len(b"source-bytes")
    assert snapshot.inode > 0
    assert snapshot.mtime_ns >= 0
    assert snapshot.ctime_ns >= 0


def test_capture_source_snapshot_missing_raises(tmp_path: Path) -> None:
    """A missing source is reported as unavailable."""
    source = tmp_path / "missing.jpg"

    with pytest.raises(SourceUnavailableError):
        _capture_source_snapshot(source)


def test_verify_source_unchanged_passes_when_stable(tmp_path: Path) -> None:
    """An unchanged source passes revalidation."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"stable")
    snapshot = _capture_source_snapshot(source)

    _verify_source_unchanged(source, snapshot)


def test_verify_source_unchanged_detects_mutation(tmp_path: Path) -> None:
    """A modified source is detected as changed during processing."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"before")
    snapshot = _capture_source_snapshot(source)
    _write_bytes(source, b"after-mutation")

    with pytest.raises(SourceChangedError):
        _verify_source_unchanged(source, snapshot)


def test_verify_source_unchanged_detects_disappearance(tmp_path: Path) -> None:
    """A removed source is detected as changed during processing."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"before")
    snapshot = _capture_source_snapshot(source)
    source.unlink()

    with pytest.raises(SourceChangedError):
        _verify_source_unchanged(source, snapshot)


def test_scrub_file_reports_source_changed_during_processing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source mutated inside the pipeline fails closed without publication."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"before")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    def mutate_source(input_path: Path, output_path: Path, **kwargs: object) -> None:
        """Mutate the source instead of producing a staged output."""
        del output_path, kwargs
        _write_bytes(input_path, b"after-mutation")

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", mutate_source)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "source_changed_during_processing"
    assert not (output_dir / source.name).exists()


def test_scrub_file_reports_unavailable_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source that becomes unreadable before processing is reported distinctly."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"bytes")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    def unavailable_snapshot(path: Path) -> pipeline._SourceSnapshot:
        """Simulate an OS-level stat failure at the snapshot boundary."""
        del path
        raise SourceUnavailableError("simulated unreadable source")

    monkeypatch.setattr(pipeline, "_capture_source_snapshot", unavailable_snapshot)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "source_unavailable"
    assert not (output_dir / source.name).exists()


def test_create_operation_dir_returns_prefixed_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh private operation directory is created under TMPDIR."""
    monkeypatch.setattr(pipeline.tempfile, "gettempdir", lambda: str(tmp_path))

    operation_dir = _create_operation_dir()

    assert operation_dir.is_dir()
    assert operation_dir.name.startswith("scrubexif_operation_")
    assert operation_dir.parent == tmp_path


def test_create_operation_dir_failure_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An OS-level creation failure becomes TempDirCreationError."""
    # ENOSPC cannot be triggered portably on a real filesystem, so inject the
    # boundary failure that mkdtemp would surface.
    def fail_mkdtemp(prefix: str | None = None) -> str:
        del prefix
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(pipeline.tempfile, "mkdtemp", fail_mkdtemp)

    with pytest.raises(TempDirCreationError):
        _create_operation_dir()


def test_remove_operation_dir_does_not_raise_on_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cleanup failure is tolerated without masking the scrub outcome."""
    operation_dir = tmp_path / "operation"
    operation_dir.mkdir()
    attempted: list[Path] = []

    def fail_rmtree(path: str | Path, **kwargs: object) -> None:
        """Record the cleanup attempt and simulate an OS removal failure."""
        del kwargs
        attempted.append(Path(path))
        raise OSError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(pipeline.shutil, "rmtree", fail_rmtree)

    _remove_operation_dir(operation_dir)

    assert attempted == [operation_dir]


def test_scrub_file_temp_dir_creation_failure_is_distinct(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A temp-dir creation failure maps to temp_dir_creation_failed."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"bytes")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    def fail_create_operation_dir() -> Path:
        raise TempDirCreationError("simulated creation failure")

    monkeypatch.setattr(pipeline, "_create_operation_dir", fail_create_operation_dir)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "temp_dir_creation_failed"
    assert not (output_dir / source.name).exists()


def test_scrub_file_temporary_storage_full_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ENOSPC in private staging fails closed and leaves no operation remnants."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"bytes")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(pipeline.tempfile, "gettempdir", lambda: str(scratch))

    # ENOSPC cannot be triggered deterministically here, so inject it at the
    # pipeline boundary where a real disk-full write would surface.
    def full_pipeline(input_path: Path, output_path: Path, **kwargs: object) -> None:
        del input_path, output_path, kwargs
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", full_pipeline)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "temporary_storage_failed"
    assert not (output_dir / source.name).exists()
    assert not any(
        path.name.startswith("scrubexif_operation_") for path in scratch.iterdir()
    )


def test_scrub_file_removes_operation_dir_after_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful scrub leaves no private operation directory behind."""
    source = tmp_path / "source.jpg"
    _write_bytes(source, b"bytes")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(pipeline.tempfile, "gettempdir", lambda: str(scratch))

    def fake_pipeline(input_path: Path, output_path: Path, **kwargs: object) -> None:
        """Write audited-safe bytes without invoking external tools."""
        del input_path, kwargs
        output_path.write_bytes(SAFE_JPEG_BYTES)

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.SCRUBBED
    assert (output_dir / source.name).exists()
    assert not any(
        path.name.startswith("scrubexif_operation_") for path in scratch.iterdir()
    )
