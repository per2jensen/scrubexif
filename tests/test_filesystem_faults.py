# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for publication durability and filesystem-error reason mapping."""

from __future__ import annotations

import errno
from pathlib import Path

import pytest

from scrubexif import pipeline, publication, state
from scrubexif.context import ScrubContext
from scrubexif.jpeg_audit import CANONICAL_JFIF_SEGMENT
from scrubexif.modes import auto
from scrubexif.outcomes import OutcomeKind
from scrubexif.state import StateStore
from scrubexif.summary import ScrubSummary

SAFE_JPEG_BYTES = (
    b"\xff\xd8"
    + CANONICAL_JFIF_SEGMENT
    + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    + b"\x11\xff\xd9"
)


def test_fsync_directory_syncs_openable_directory(tmp_path: Path) -> None:
    """Directory fsync completes without error on a normal directory."""
    target = tmp_path / "out"
    target.mkdir()

    publication._fsync_directory(target)


def test_fsync_directory_tolerates_open_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory that cannot be opened for fsync is tolerated."""
    target = tmp_path / "out"
    target.mkdir()

    def fail_open(path: str | Path, flags: int) -> int:
        del path, flags
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(publication.os, "open", fail_open)

    publication._fsync_directory(target)


def test_publish_no_clobber_fsyncs_destination_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The destination directory is fsynced after the atomic link."""
    destination_directory = tmp_path / "out"
    destination_directory.mkdir()
    temp_output = destination_directory / ".scrubexif_tmp"
    temp_output.write_bytes(b"scrubbed")
    destination = destination_directory / "photo.jpg"
    synced: list[Path] = []

    monkeypatch.setattr(
        publication,
        "_fsync_directory",
        lambda directory: synced.append(directory),
    )

    publication._publish_no_clobber(temp_output, destination)

    assert synced == [destination_directory]


def test_publish_staged_output_in_place_fsyncs_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In-place replacement fsyncs the source directory after os.replace."""
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"old")
    temp_output = tmp_path / ".scrubexif_tmp"
    temp_output.write_bytes(b"new")
    synced: list[Path] = []

    monkeypatch.setattr(
        publication,
        "_fsync_directory",
        lambda directory: synced.append(directory),
    )

    pipeline._publish_staged_output(
        temp_output,
        source,
        source,
        in_place=True,
        rename_requested=False,
        rename_stem=None,
        reassign_late_destination=lambda path: path,
    )

    assert synced == [tmp_path]


def _staging_failure_source_setup(tmp_path: Path) -> tuple[Path, Path]:
    """Create a source and output directory for staging-failure tests."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"source-bytes")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    return source, output_dir


def _fake_audited_pipeline(input_path: Path, output_path: Path, **kwargs: object) -> None:
    """Write audited-safe bytes without invoking external tools."""
    del input_path, kwargs
    output_path.write_bytes(SAFE_JPEG_BYTES)


def test_scrub_file_staging_enospc_maps_to_storage_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ENOSPC during destination staging maps to storage_full."""
    source, output_dir = _staging_failure_source_setup(tmp_path)
    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", _fake_audited_pipeline)

    def fail_copy(*args: object, **kwargs: object) -> Path:
        del args, kwargs
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(pipeline, "_copy_audited_output_to_destination", fail_copy)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "storage_full"
    assert not (output_dir / source.name).exists()


def test_scrub_file_staging_permission_denied_maps_to_permission_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EACCES during destination staging maps to permission_denied."""
    source, output_dir = _staging_failure_source_setup(tmp_path)
    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", _fake_audited_pipeline)

    def fail_copy(*args: object, **kwargs: object) -> Path:
        del args, kwargs
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(pipeline, "_copy_audited_output_to_destination", fail_copy)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "permission_denied"
    assert not (output_dir / source.name).exists()


def test_scrub_file_generic_oserror_maps_to_filesystem_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unclassified OSError during staging maps to filesystem_error."""
    source, output_dir = _staging_failure_source_setup(tmp_path)
    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", _fake_audited_pipeline)

    def fail_copy(*args: object, **kwargs: object) -> Path:
        del args, kwargs
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(pipeline, "_copy_audited_output_to_destination", fail_copy)

    result = pipeline.scrub_file(source, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "filesystem_error"
    assert not (output_dir / source.name).exists()


def test_auto_mode_preflights_errors_directory_when_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auto mode write-probes the errors directory for the move policy."""
    root = tmp_path / "photos"
    for name in ("input", "output", "processed", "errors"):
        (root / name).mkdir(parents=True)
    ctx = ScrubContext(
        photos_root=root,
        input_dir=root / "input",
        output_dir=root / "output",
        processed_dir=root / "processed",
        errors_dir=root / "errors",
    )
    probed: list[str] = []

    def fake_check_dir_safety(path: Path, label: str, ctx: ScrubContext | None = None) -> None:
        del path, ctx
        probed.append(label)

    monkeypatch.setattr(auto, "check_dir_safety", fake_check_dir_safety)

    auto.auto_scrub(
        summary=ScrubSummary(),
        state_store=StateStore(None),
        ctx=ctx,
        on_duplicate="move",
    )

    assert "Errors" in probed


def test_state_save_disk_full_disables_future_saves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ENOSPC state-save failure disables further save attempts."""
    store = StateStore(tmp_path / "state.json")

    def fail_mkstemp(**kwargs: object) -> tuple[int, str]:
        del kwargs
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(state.tempfile, "mkstemp", fail_mkstemp)

    store.save({})

    assert store.path is None
