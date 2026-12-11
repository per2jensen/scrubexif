# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the remaining fault-matrix rows: G1, H4, I, and J."""

from __future__ import annotations

import argparse
import os
import signal
import time
from pathlib import Path

import pytest

from scrubexif import cli, pipeline, publication
from scrubexif.filesystem import remove_stale_scrubexif_entries
from scrubexif.jpeg_audit import CANONICAL_JFIF_SEGMENT
from scrubexif.outcomes import OutcomeKind
from scrubexif.state import StateStore
from scrubexif.summary import ScrubSummary

SAFE_JPEG_BYTES = (
    b"\xff\xd8"
    + CANONICAL_JFIF_SEGMENT
    + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    + b"\x11\xff\xd9"
)


def _set_age(path: Path, age_seconds: float) -> None:
    """Set a path's mtime into the past without rewriting its contents."""
    stamp = time.time() - age_seconds
    os.utime(path, (stamp, stamp))


# G1: existing destination re-verification


def test_scrub_file_unchanged_destination_still_handled_as_duplicate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unchanged existing destination proceeds through duplicate handling."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    existing = output_dir / source.name
    existing.write_bytes(SAFE_JPEG_BYTES)

    def fake_pipeline(input_path: Path, output_path: Path, **kwargs: object) -> None:
        del input_path, kwargs
        output_path.write_bytes(SAFE_JPEG_BYTES)

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)

    result = pipeline.scrub_file(source, output_path=output_dir, on_duplicate="skip")

    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_unchanged"


def test_scrub_file_changed_destination_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A destination changed after audit is rejected as stale evidence."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    existing = output_dir / source.name
    existing.write_bytes(SAFE_JPEG_BYTES)

    def fake_pipeline(input_path: Path, output_path: Path, **kwargs: object) -> None:
        """Produce a duplicate and mutate the existing destination mid-run."""
        del input_path, kwargs
        output_path.write_bytes(SAFE_JPEG_BYTES)
        existing.write_bytes(b"different-audited-bytes")

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)

    result = pipeline.scrub_file(source, output_path=output_dir, on_duplicate="skip")

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "existing_output_changed"
    assert source.read_bytes() == SAFE_JPEG_BYTES


# H4: cross-filesystem archive digest verification


def test_archive_digest_mismatch_retains_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corrupted archive copy is detected and the source is retained."""
    source_dir = tmp_path / "input"
    archive_dir = tmp_path / "processed"
    source_dir.mkdir()
    archive_dir.mkdir()
    source = source_dir / "photo.jpg"
    source.write_bytes(b"original-bytes")

    def corrupt_copy(src: str | Path, dst: str | Path, **kwargs: object) -> str:
        """Simulate a copy that silently corrupts the destination bytes."""
        del src, kwargs
        Path(dst).write_bytes(b"corrupted")
        return str(dst)

    monkeypatch.setattr(publication.shutil, "copy2", corrupt_copy)

    with pytest.raises(publication.ArchiveError, match="digest mismatch"):
        publication._archive_no_clobber(source, archive_dir)

    assert source.read_bytes() == b"original-bytes"
    assert list(archive_dir.iterdir()) == []


# I: SIGTERM handling


def test_sigterm_handler_raises_termination_requested() -> None:
    """The SIGTERM handler unwinds as a catchable exception."""
    with pytest.raises(cli.TerminationRequested):
        cli._raise_termination(signal.SIGTERM, None)


def test_sigterm_interruption_returns_143_with_one_summary(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A SIGTERM during the run emits one summary and returns 143."""

    def terminate_run(args: argparse.Namespace, summary: ScrubSummary) -> None:
        del args
        summary.begin_input(Path("/photos/input/in-flight.jpg"))
        raise cli.TerminationRequested(signal.SIGTERM)

    monkeypatch.setattr(cli, "_run_inner", terminate_run)

    status = cli._execute_operational_run(argparse.Namespace(), ScrubSummary())

    captured = capsys.readouterr()
    assert status == 143
    assert "Run terminated by SIGTERM" in captured.err
    assert captured.out.count("SCRUBEXIF_SUMMARY ") == 1
    assert "interrupted=1" in captured.out
    assert "jpeg_total=1" in captured.out
    assert "failed=1" in captured.out
    assert "run_errors=1" in captured.out


# J: stale operation-owned temporary cleanup


def test_remove_stale_scrubexif_entries_removes_only_stale_owned(
    tmp_path: Path,
) -> None:
    """Stale operation-owned entries are removed; fresh and user files remain."""
    target = tmp_path / "scan"
    target.mkdir()
    stale_file = target / ".scrubexif_publish_old.part"
    stale_dir = target / ".scrubexif_operation_old"
    fresh_file = target / ".scrubexif_publish_new.part"
    user_file = target / "keep.txt"
    stale_file.write_bytes(b"stale")
    stale_dir.mkdir()
    (stale_dir / "scrubbed.jpg").write_bytes(b"stale")
    fresh_file.write_bytes(b"fresh")
    user_file.write_bytes(b"user")
    _set_age(stale_file, 7200)
    _set_age(stale_dir, 7200)
    _set_age(user_file, 7200)

    removed = remove_stale_scrubexif_entries([target], max_age_seconds=3600)

    assert removed == 2
    assert not stale_file.exists()
    assert not stale_dir.exists()
    assert fresh_file.exists()
    assert user_file.exists()


def test_state_cleanup_removes_stale_temporary_files(tmp_path: Path) -> None:
    """Stale state temp files are removed; fresh and unrelated files remain."""
    state_path = tmp_path / "state.json"
    stale = tmp_path / ".state.json.abc.tmp"
    fresh = tmp_path / ".state.json.xyz.tmp"
    unrelated = tmp_path / "unrelated.tmp"
    stale.write_text("stale", encoding="utf-8")
    fresh.write_text("fresh", encoding="utf-8")
    unrelated.write_text("keep", encoding="utf-8")
    _set_age(stale, 7200)
    _set_age(unrelated, 7200)

    store = StateStore(state_path)
    removed = store.cleanup_stale_temporary_files(max_age_seconds=3600)

    assert removed == 1
    assert not stale.exists()
    assert fresh.exists()
    assert unrelated.exists()


def test_state_load_never_reads_stale_temporary_file(tmp_path: Path) -> None:
    """A stale temp file is never interpreted as the state file."""
    state_path = tmp_path / "state.json"
    temp = tmp_path / ".state.json.abc.tmp"
    temp.write_text('{"x": 1}', encoding="utf-8")

    assert StateStore(state_path).load() == {}
