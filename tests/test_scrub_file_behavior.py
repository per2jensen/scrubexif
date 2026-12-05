# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused unit tests for scrub_file behavior without requiring Docker."""

import os
import subprocess
from pathlib import Path

import pytest

from scrubexif import pipeline, scrub
from scrubexif.context import ScrubContext
from scrubexif.jpeg_audit import CANONICAL_JFIF_SEGMENT
from scrubexif.outcomes import (
    DuplicateDisposition,
    OutcomeKind,
    ProcessingPhase,
    SourceDisposition,
)
from tests.conftest import create_fake_jpeg

SAFE_JPEG_BYTES = (
    b"\xff\xd8"
    + CANONICAL_JFIF_SEGMENT
    + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
    + b"\x11\xff\xd9"
)


def _context(
    tmp_path: Path,
    *,
    processed: Path | None = None,
    output: Path | None = None,
    input_dir: Path | None = None,
    errors: Path | None = None,
) -> ScrubContext:
    """Build a context rooted at tmp_path with the given pipeline directories."""
    return ScrubContext(
        photos_root=tmp_path,
        input_dir=input_dir or tmp_path / "input",
        output_dir=output or tmp_path / "output",
        processed_dir=processed or tmp_path / "processed",
        errors_dir=errors or tmp_path / "errors",
    )
SAMPLE_IMAGE = Path(__file__).parent / "assets" / "sample_with_exif.jpg"


def test_scrub_file_rejects_unknown_duplicate_policy(tmp_path: Path) -> None:
    """An unsupported duplicate policy is rejected before filesystem work."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)

    with pytest.raises(ValueError, match="on_duplicate must be one of"):
        scrub.scrub_file(source, on_duplicate="discard")


def test_scrub_file_accepts_no_duplicate_policy_for_manual_dry_run(
    tmp_path: Path,
) -> None:
    """Manual in-place mode may explicitly mark duplicate handling inapplicable."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)

    result = scrub.scrub_file(
        source,
        output_path=None,
        on_duplicate=None,
        dry_run=True,
    )

    assert result.kind is OutcomeKind.PLANNED
    assert result.reason_code == "scrub_planned"
    assert source.read_bytes() == SAFE_JPEG_BYTES


def test_scrub_file_rejects_no_duplicate_policy_for_output_mode(
    tmp_path: Path,
) -> None:
    """Copy-to-output mode must always have an explicit duplicate policy."""
    source = tmp_path / "source.jpg"
    output_directory = tmp_path / "output"
    source.write_bytes(SAFE_JPEG_BYTES)
    output_directory.mkdir()

    with pytest.raises(ValueError, match="only for in-place/manual"):
        scrub.scrub_file(
            source,
            output_path=output_directory,
            on_duplicate=None,
        )


def test_scrub_file_stages_source_bytes_outside_output_directory(tmp_path: Path) -> None:
    """Ensure jpegtran writes privately before audited bytes enter output."""
    input_file = tmp_path / "sample.jpg"
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    input_file.write_bytes(SAMPLE_IMAGE.read_bytes())

    result = scrub.scrub_file(input_file, output_path=output_dir)

    assert result.output_path == output_dir / input_file.name
    assert result.kind is OutcomeKind.SCRUBBED
    assert result.reason_code == "output_published"
    assert result.output_path.is_file()
    assert list(output_dir.iterdir()) == [result.output_path]


def test_duplicate_reporting_uses_output_file(tmp_path):
    """Dry-run duplicate detection should report the concrete output filename."""
    input_file = tmp_path / "photo.jpg"
    input_file.write_bytes(b"jpeg-data")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / input_file.name).write_bytes(b"existing")

    result = scrub.scrub_file(input_file, output_path=output_dir, dry_run=True)

    assert result.kind is OutcomeKind.PLANNED
    assert result.reason_code == "existing_output_check_planned"
    assert result.output_path == output_dir / input_file.name


def test_scrub_file_failure_does_not_create_output(tmp_path: Path) -> None:
    """A real jpegtran failure never leaks an output or temp file."""
    input_file = tmp_path / "bad.jpg"
    input_file.write_bytes(b"not-a-jpeg")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    result = scrub.scrub_file(input_file, output_path=output_dir)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "scrub_failed"
    assert not (output_dir / input_file.name).exists()
    assert not any(p.name.startswith(".scrubexif_tmp_") for p in output_dir.iterdir())


def test_scrub_file_exception_does_not_create_output(tmp_path: Path) -> None:
    """A missing jpegtran binary fails as a missing tool without leaking output."""
    input_file = tmp_path / "error.jpg"
    input_file.write_bytes(b"jpeg-data")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    old_path = os.environ.get("PATH")
    os.environ["PATH"] = str(empty_bin)
    try:
        result = scrub.scrub_file(input_file, output_path=output_dir)
    finally:
        if old_path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = old_path

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "tool_missing"
    assert not (output_dir / input_file.name).exists()
    assert not any(p.name.startswith(".scrubexif_tmp_") for p in output_dir.iterdir())


def test_scrub_file_skip_leaves_original_untouched(tmp_path, monkeypatch):
    """A verified duplicate with the skip policy leaves its source untouched."""
    original_bytes = SAFE_JPEG_BYTES
    input_file = tmp_path / "photo.jpg"
    input_file.write_bytes(original_bytes)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    existing_output = output_dir / input_file.name
    existing_output.write_bytes(SAFE_JPEG_BYTES)

    def fake_pipeline(
        source_path: Path,
        staged_path: Path,
        **kwargs: object,
    ) -> None:
        """Produce byte-identical audited output for duplicate comparison."""
        del source_path, kwargs
        staged_path.write_bytes(SAFE_JPEG_BYTES)

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)

    result = scrub.scrub_file(input_file, output_path=output_dir, on_duplicate="skip")
    summary = scrub.ScrubSummary()
    summary.update(result)

    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_unchanged"
    assert summary.report.duplicates_handled == 1
    assert summary.report.verified_duplicates == 1
    assert summary.report.duplicates_unchanged == 1
    assert summary.report.failed == 0
    assert summary.report.published == 0
    assert input_file.read_bytes() == original_bytes, "Original must not be modified"
    assert (
        existing_output.read_bytes() == SAFE_JPEG_BYTES
    ), "Existing output must not be overwritten"


def test_scrub_file_duplicate_fail_returns_typed_failure(tmp_path: Path) -> None:
    """A verified duplicate rejected by policy has a precise failed outcome.

    Args:
        tmp_path: Pytest temporary directory.

    Returns:
        None.

    Raises:
        AssertionError: If duplicate rejection mutates files or loses its reason.
    """
    seed_directory = tmp_path / "seed"
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    for directory in (seed_directory, input_directory, output_directory):
        directory.mkdir()
    seed = seed_directory / "photo.jpg"
    create_fake_jpeg(seed, "green")
    first = scrub.scrub_file(
        seed,
        output_path=output_directory,
        on_duplicate="skip",
    )
    incoming = input_directory / seed.name
    incoming.write_bytes(seed.read_bytes())
    original_bytes = incoming.read_bytes()

    result = scrub.scrub_file(
        incoming,
        output_path=output_directory,
        on_duplicate="fail",
    )
    summary = scrub.ScrubSummary()
    summary.update(result)

    assert first.kind is OutcomeKind.SCRUBBED
    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "duplicate_policy_rejected"
    assert summary.report.failed == 1
    assert summary.report.verified_duplicates == 1
    assert summary.report.duplicates_unchanged == 1
    assert summary.report.duplicates_handled == 0
    assert summary.report.published == 0
    assert incoming.read_bytes() == original_bytes
    assert (output_directory / seed.name).is_file()


def test_in_place_failure_keeps_original(tmp_path: Path) -> None:
    """A real in-place failure leaves the original bytes untouched."""
    input_file = tmp_path / "inplace.jpg"
    original = b"original"
    input_file.write_bytes(original)

    result = scrub.scrub_file(input_file, output_path=None)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "scrub_failed"
    assert input_file.read_bytes() == original
    assert not any(p.name.startswith(".scrubexif_tmp_") for p in tmp_path.iterdir())


def test_delete_original_failure_reports_scrubbed_output_and_error(
    tmp_path: Path,
) -> None:
    """A real post-scrub unlink failure preserves both files and reports an error."""
    if os.geteuid() == 0:
        pytest.skip("directory permissions do not constrain root")
    input_file = tmp_path / "input" / "sample.jpg"
    output_dir = tmp_path / "output"
    input_file.parent.mkdir()
    output_dir.mkdir()
    input_file.write_bytes(SAMPLE_IMAGE.read_bytes())
    input_file.parent.chmod(0o555)
    try:
        result = scrub.scrub_file(
            input_file,
            output_path=output_dir,
            delete_original=True,
        )
    finally:
        input_file.parent.chmod(0o755)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "source_deletion_failed"
    assert input_file.exists()
    assert (output_dir / input_file.name).exists()
    summary = scrub.ScrubSummary()
    summary.update(result)
    summary.report.validate()
    assert summary.report.failed == 1
    assert summary.report.scrubbed == 0
    assert summary.report.published == 1
    assert summary.scrubbed == 0
    assert summary.errors == 1


def test_inline_rename_source_removal_failure_preserves_both_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rename post-processing failure retains source and scrubbed destination."""
    sample = Path(__file__).parent / "assets" / "sample_with_exif.jpg"
    input_file = tmp_path / "sample.jpg"
    renamed_file = tmp_path / "renamed.jpg"
    input_file.write_bytes(sample.read_bytes())
    original_unlink = Path.unlink

    # Source unlink failure is an OS-level condition that cannot be induced
    # portably without also making the test directory unusable.
    def fail_source_unlink(path: Path, missing_ok: bool = False) -> None:
        """Fail only removal of the source after renamed output publication."""
        if path == input_file:
            raise PermissionError("simulated renamed source removal failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_source_unlink)

    result = scrub.scrub_file(
        input_file,
        output_path=None,
        planned_rename_path=renamed_file,
    )

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "renamed_source_removal_failed"
    assert input_file.exists()
    assert renamed_file.exists()
    summary = scrub.ScrubSummary()
    summary.update(result)
    summary.report.validate()
    assert summary.report.failed == 1
    assert summary.report.scrubbed == 0
    assert summary.report.published == 1


def test_duplicate_delete_failure_returns_error_without_data_loss(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real failed duplicate deletion retains both original and existing output."""
    if os.geteuid() == 0:
        pytest.skip("directory permissions do not constrain root")
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    processed_directory = tmp_path / "processed"
    input_directory.mkdir()
    output_directory.mkdir()
    processed_directory.mkdir()
    input_file = input_directory / "photo.jpg"
    output_file = output_directory / input_file.name
    input_file.write_bytes(SAFE_JPEG_BYTES)
    output_file.write_bytes(SAFE_JPEG_BYTES)
    input_directory.chmod(0o555)
    ctx = _context(
        tmp_path,
        processed=processed_directory,
        output=output_directory,
        input_dir=input_directory,
    )

    def fake_pipeline(
        source_path: Path,
        staged_path: Path,
        **kwargs: object,
    ) -> None:
        """Produce byte-identical audited output for duplicate comparison."""
        del source_path, kwargs
        staged_path.write_bytes(SAFE_JPEG_BYTES)

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)

    try:
        result = scrub.scrub_file(
            input_file,
            output_path=output_directory,
            on_duplicate="delete",
            ctx=ctx,
        )
    finally:
        input_directory.chmod(0o755)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "duplicate_delete_failed"
    assert input_file.read_bytes() == SAFE_JPEG_BYTES
    assert output_file.read_bytes() == SAFE_JPEG_BYTES
    summary = scrub.ScrubSummary()
    scrub._finalize_auto_result(input_file, result, summary, False, {}, ctx=ctx)
    assert list(processed_directory.iterdir()) == []
    assert summary.errors == 1
    assert summary.report.failed == 1
    assert summary.report.verified_duplicates == 1
    assert summary.report.duplicates_unchanged == 1
    assert summary.report.duplicates_handled == 0
    assert summary.report.published == 0


def test_duplicate_delete_success_records_verified_deleted_disposition(
    tmp_path: Path,
) -> None:
    """Successful explicit duplicate deletion records its orthogonal facts.

    Args:
        tmp_path: Isolated real filesystem directory.

    Returns:
        None.
    """
    seed_directory = tmp_path / "seed"
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    for directory in (seed_directory, input_directory, output_directory):
        directory.mkdir()
    seed = seed_directory / "photo.jpg"
    create_fake_jpeg(seed, "orange")
    first = scrub.scrub_file(
        seed,
        output_path=output_directory,
        on_duplicate="skip",
    )
    incoming = input_directory / seed.name
    incoming.write_bytes(seed.read_bytes())

    result = scrub.scrub_file(
        incoming,
        output_path=output_directory,
        on_duplicate="delete",
    )
    summary = scrub.ScrubSummary()
    summary.update(result)

    assert first.kind is OutcomeKind.SCRUBBED
    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_deleted"
    assert not incoming.exists()
    assert summary.report.duplicates_handled == 1
    assert summary.report.verified_duplicates == 1
    assert summary.report.duplicates_deleted == 1
    assert summary.report.failed == 0
    assert summary.report.published == 0


def test_publish_no_clobber_publishes_new_destination_atomically(tmp_path: Path) -> None:
    """The no-clobber primitive publishes output and removes its temp name."""
    temp_output = tmp_path / ".temporary.jpg"
    temp_output.write_bytes(b"scrubbed")
    destination = tmp_path / "renamed.jpg"

    scrub._publish_no_clobber(temp_output, destination)

    assert destination.read_bytes() == b"scrubbed"
    assert not temp_output.exists()


def test_publish_no_clobber_existing_destination_preserves_both_files(
    tmp_path: Path,
) -> None:
    """A publication race cannot replace an occupied destination."""
    temp_output = tmp_path / ".temporary.jpg"
    temp_output.write_bytes(b"new-output")
    destination = tmp_path / "renamed.jpg"
    destination.write_bytes(b"existing-output")

    with pytest.raises(FileExistsError):
        scrub._publish_no_clobber(temp_output, destination)

    assert destination.read_bytes() == b"existing-output"
    assert temp_output.read_bytes() == b"new-output"


def test_publish_no_clobber_cleanup_failure_raises_typed_error_after_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-commit cleanup failure identifies the already-published file."""
    temp_output = tmp_path / ".temporary.jpg"
    temp_output.write_bytes(b"scrubbed")
    destination = tmp_path / "renamed.jpg"
    original_unlink = Path.unlink

    def fail_temp_unlink(path: Path, missing_ok: bool = False) -> None:
        """Fail only the owned temporary path after publication commits."""
        if path == temp_output:
            raise PermissionError("simulated post-link cleanup failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_temp_unlink)

    with pytest.raises(scrub.PublicationCleanupError) as exc_info:
        scrub._publish_no_clobber(temp_output, destination)

    assert exc_info.value.destination == destination
    assert destination.read_bytes() == b"scrubbed"
    assert temp_output.exists()


def test_scrub_file_publication_cleanup_failure_reports_published_fact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cleanup failure after commit keeps the output and published fact."""
    source = tmp_path / "source.jpg"
    output_directory = tmp_path / "output"
    source.write_bytes(SAFE_JPEG_BYTES)
    output_directory.mkdir()
    final_output = output_directory / source.name
    original_unlink = Path.unlink

    def fake_pipeline(
        input_path: Path,
        output_path: Path,
        **kwargs: object,
    ) -> None:
        """Write a valid scrubbed JPEG without invoking external tools."""
        del input_path, kwargs
        output_path.write_bytes(SAFE_JPEG_BYTES)

    def fail_publish_cleanup(path: Path, missing_ok: bool = False) -> None:
        """Fail only the destination-side staging cleanup."""
        if path.name.startswith(".scrubexif_publish_") and path.suffix == ".part":
            raise PermissionError("simulated post-link cleanup failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", fake_pipeline)
    monkeypatch.setattr(Path, "unlink", fail_publish_cleanup)

    result = scrub.scrub_file(source, output_path=output_directory)
    outcome = scrub._scrub_result_to_file_outcome(result)
    summary = scrub.ScrubSummary()
    summary.update(result)
    summary.report.validate()

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "publication_cleanup_failed"
    assert result.output_path == final_output
    assert "could not remove temporary output" in (result.error_message or "")
    assert final_output.is_file()
    assert source.read_bytes() == SAFE_JPEG_BYTES
    assert outcome.kind is OutcomeKind.FAILED
    assert outcome.phase is ProcessingPhase.PUBLICATION
    assert outcome.published is True
    assert outcome.actual_output_path == final_output
    assert outcome.source_disposition is SourceDisposition.UNCHANGED
    assert summary.report.failed == 1
    assert summary.report.published == 1
    assert summary.report.scrubbed == 0


def test_scrub_file_planned_destination_conflict_leaves_source_untouched(
    tmp_path: Path,
) -> None:
    """A destination appearing after planning returns a non-destructive conflict."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"original-source")
    destination = tmp_path / "planned.jpg"
    destination.write_bytes(b"racing-writer")

    result = scrub.scrub_file(
        source,
        output_path=None,
        dry_run=True,
        planned_rename_path=destination,
    )
    outcome = scrub._scrub_result_to_file_outcome(result)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "rename_destination_conflict"
    assert outcome.phase is ProcessingPhase.PLANNING
    assert outcome.published is False
    assert source.read_bytes() == b"original-source"
    assert destination.read_bytes() == b"racing-writer"


def test_auto_conflict_does_not_move_or_delete_intake_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto-mode finalization reports a conflict but leaves intake untouched."""
    source = tmp_path / "input" / "source.jpg"
    source.parent.mkdir()
    source.write_bytes(b"original-source")
    processed = tmp_path / "processed"
    processed.mkdir()
    ctx = _context(tmp_path, processed=processed)
    summary = scrub.ScrubSummary()
    state: dict[str, dict[str, float | int]] = {}
    result = scrub.ScrubResult(
        input_path=source,
        output_path=tmp_path / "output" / "planned.jpg",
        kind=OutcomeKind.FAILED,
        reason_code="rename_destination_appeared",
        error_message="destination appeared",
    )

    scrub._finalize_auto_result(source, result, summary, False, state, ctx=ctx)

    assert summary.errors == 1
    assert source.read_bytes() == b"original-source"
    assert list(processed.iterdir()) == []


def test_auto_finalization_publication_cleanup_failure_preserves_published_fact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto mode archives the original and retains the publication fact."""
    input_directory = tmp_path / "input"
    processed_directory = tmp_path / "processed"
    output = tmp_path / "output" / "photo.jpg"
    for directory in (input_directory, processed_directory, output.parent):
        directory.mkdir()
    source = input_directory / "photo.jpg"
    source.write_bytes(b"original")
    output.write_bytes(b"scrubbed")
    ctx = _context(
        tmp_path,
        processed=processed_directory,
        output=output.parent,
        input_dir=input_directory,
    )
    summary = scrub.ScrubSummary()
    state: dict[str, dict[str, float | int]] = {}

    scrub._finalize_auto_result(
        source,
        scrub.ScrubResult(
            input_path=source,
            output_path=output,
            kind=OutcomeKind.FAILED,
            reason_code="publication_cleanup_failed",
            error_message="staging cleanup failed after publication",
        ),
        summary,
        False,
        state,
        ctx=ctx,
    )

    summary.report.validate()
    assert summary.report.failed == 1
    assert summary.report.published == 1
    assert summary.report.errors == 1
    assert output.read_bytes() == b"scrubbed"
    assert not source.exists()
    assert (processed_directory / source.name).read_bytes() == b"original"


def test_silent_pipeline_privacy_failure_is_rejected_before_publication(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A zero-error pipeline that returns the original JPEG cannot publish it."""
    source = tmp_path / "source.jpg"
    source.write_bytes((Path(__file__).parent / "assets" / "sample_with_exif.jpg").read_bytes())
    output_directory = tmp_path / "output"
    output_directory.mkdir()

    def copy_unscrubbed_source(
        input_path: Path,
        output_path: Path,
        **kwargs: object,
    ) -> None:
        """Simulate a dependency silently returning unscrubbed bytes."""
        del kwargs
        output_path.write_bytes(input_path.read_bytes())

    monkeypatch.setattr(pipeline, "_do_scrub_pipeline", copy_unscrubbed_source)

    result = scrub.scrub_file(
        source,
        output_path=output_directory,
        paranoia=True,
    )

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "scrub_failed"
    assert source.is_file()
    assert list(output_directory.iterdir()) == []
    assert "audit rejected" in (result.error_message or "")


def test_existing_unsafe_output_leaves_incoming_source_in_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unauditable destination fails closed without moving either file."""
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    processed_directory = tmp_path / "processed"
    for directory in (input_directory, output_directory, processed_directory):
        directory.mkdir()
    source = input_directory / "photo.jpg"
    create_fake_jpeg(source, "red")
    existing_output = output_directory / source.name
    existing_output.write_bytes(b"unscrubbed-or-corrupt")
    original_source = source.read_bytes()
    ctx = _context(
        tmp_path,
        processed=processed_directory,
        output=output_directory,
        input_dir=input_directory,
    )

    result = scrub.scrub_file(
        source,
        output_path=output_directory,
        on_duplicate="move",
        ctx=ctx,
    )
    summary = scrub.ScrubSummary()
    scrub._finalize_auto_result(source, result, summary, False, {}, ctx=ctx)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "existing_output_unsafe"
    assert source.read_bytes() == original_source
    assert existing_output.read_bytes() == b"unscrubbed-or-corrupt"
    assert list(processed_directory.iterdir()) == []
    assert summary.errors == 1


def test_same_filename_different_content_moves_source_and_reports_collision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A safe but different destination is a visible collision, not a duplicate."""
    seed_directory = tmp_path / "seed"
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    errors_directory = tmp_path / "errors"
    for directory in (seed_directory, input_directory, output_directory, errors_directory):
        directory.mkdir()
    seed = seed_directory / "photo.jpg"
    create_fake_jpeg(seed, "red")
    first = scrub.scrub_file(seed, output_path=output_directory, on_duplicate="skip")
    assert first.kind is OutcomeKind.SCRUBBED
    assert first.reason_code == "output_published"

    incoming = input_directory / "photo.jpg"
    create_fake_jpeg(incoming, "blue")
    incoming_bytes = incoming.read_bytes()
    existing_bytes = (output_directory / incoming.name).read_bytes()
    ctx = _context(
        tmp_path,
        output=output_directory,
        input_dir=input_directory,
        errors=errors_directory,
    )

    result = scrub.scrub_file(
        incoming,
        output_path=output_directory,
        on_duplicate="move",
        ctx=ctx,
    )
    summary = scrub.ScrubSummary()
    summary.update(result)
    outcome = scrub._scrub_result_to_file_outcome(result)

    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "destination_collision"
    assert result.duplicate_path is not None
    assert result.duplicate_path.read_bytes() == incoming_bytes
    assert (output_directory / incoming.name).read_bytes() == existing_bytes
    assert not incoming.exists()
    assert summary.errors == 1
    assert summary.report.failed == 1
    assert summary.report.verified_duplicates == 0
    assert summary.report.published == 0
    assert outcome.source_disposition is SourceDisposition.MOVED


def test_verified_duplicate_moves_to_errors_without_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A byte-identical audited result follows the default move policy."""
    seed_directory = tmp_path / "seed"
    input_directory = tmp_path / "input"
    output_directory = tmp_path / "output"
    errors_directory = tmp_path / "errors"
    for directory in (seed_directory, input_directory, output_directory, errors_directory):
        directory.mkdir()
    seed = seed_directory / "photo.jpg"
    create_fake_jpeg(seed, "green")
    first = scrub.scrub_file(seed, output_path=output_directory, on_duplicate="skip")
    assert first.kind is OutcomeKind.SCRUBBED
    assert first.reason_code == "output_published"

    incoming = input_directory / "photo.jpg"
    incoming.write_bytes(seed.read_bytes())
    incoming_bytes = incoming.read_bytes()
    ctx = _context(
        tmp_path,
        output=output_directory,
        input_dir=input_directory,
        errors=errors_directory,
    )

    result = scrub.scrub_file(
        incoming,
        output_path=output_directory,
        on_duplicate="move",
        ctx=ctx,
    )
    summary = scrub.ScrubSummary()
    summary.update(result)
    outcome = scrub._scrub_result_to_file_outcome(result)

    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_moved"
    assert result.duplicate_path is not None
    assert result.duplicate_path.read_bytes() == incoming_bytes
    assert not incoming.exists()
    assert summary.errors == 0
    assert summary.duplicates_moved == 1
    assert summary.report.duplicates_handled == 1
    assert summary.report.verified_duplicates == 1
    assert summary.report.duplicates_moved == 1
    assert summary.report.failed == 0
    assert summary.report.published == 0
    assert outcome.source_disposition is SourceDisposition.MOVED
    assert outcome.duplicate_disposition is DuplicateDisposition.MOVED


def test_extract_wanted_tags_accepts_requested_keys(
    tmp_path: Path,
) -> None:
    """The extraction boundary accepts the explicitly requested allowlist."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)

    def return_requested_tags(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        """Return one valid ExifTool JSON record."""
        del kwargs
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='[{"SourceFile":"source.jpg","Orientation":1}]',
            stderr="",
        )

    assert scrub.extract_wanted_tags(source, runner=return_requested_tags) == {
        "Orientation": 1
    }


def test_extract_wanted_tags_rejects_unrequested_keys(
    tmp_path: Path,
) -> None:
    """An unexpected ExifTool key cannot expand the metadata allowlist."""
    source = tmp_path / "source.jpg"
    source.write_bytes(SAFE_JPEG_BYTES)

    def return_unrequested_tag(
        command: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        """Simulate a zero-exit dependency returning a forbidden key."""
        del kwargs
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='[{"SourceFile":"source.jpg","GPSLatitude":55.0}]',
            stderr="",
        )

    with pytest.raises(RuntimeError, match="unexpected keys: GPSLatitude"):
        scrub.extract_wanted_tags(source, runner=return_unrequested_tag)


def test_publish_staged_output_no_clobber_publishes_and_removes_temp(
    tmp_path: Path,
) -> None:
    """The staged file is atomically linked into place and its temp removed."""
    destination_directory = tmp_path / "out"
    destination_directory.mkdir()
    temp_output = destination_directory / ".scrubexif_tmp"
    temp_output.write_bytes(b"scrubbed")
    destination = destination_directory / "photo.jpg"

    published, stem = pipeline._publish_staged_output(
        temp_output,
        destination,
        tmp_path / "source.jpg",
        in_place=False,
        rename_requested=False,
        rename_stem=None,
        reassign_late_destination=lambda path: path,
    )

    assert published == destination
    assert stem is None
    assert destination.read_bytes() == b"scrubbed"
    assert not temp_output.exists()


def test_publish_staged_output_in_place_replaces_source(tmp_path: Path) -> None:
    """In-place publication replaces the source bytes via os.replace."""
    source = tmp_path / "photo.jpg"
    source.write_bytes(b"old")
    temp_output = tmp_path / ".scrubexif_tmp"
    temp_output.write_bytes(b"new")

    published, _ = pipeline._publish_staged_output(
        temp_output,
        source,
        source,
        in_place=True,
        rename_requested=False,
        rename_stem=None,
        reassign_late_destination=lambda path: path,
    )

    assert published == source
    assert source.read_bytes() == b"new"
    assert not temp_output.exists()


def test_publish_staged_output_non_rename_collision_raises(tmp_path: Path) -> None:
    """A non-rename destination that appeared concurrently is never overwritten."""
    destination_directory = tmp_path / "out"
    destination_directory.mkdir()
    temp_output = destination_directory / ".scrubexif_tmp"
    temp_output.write_bytes(b"scrubbed")
    destination = destination_directory / "photo.jpg"
    destination.write_bytes(b"existing")

    with pytest.raises(FileExistsError):
        pipeline._publish_staged_output(
            temp_output,
            destination,
            tmp_path / "source.jpg",
            in_place=False,
            rename_requested=False,
            rename_stem=None,
            reassign_late_destination=lambda path: path,
        )

    assert destination.read_bytes() == b"existing"
    assert temp_output.exists()


def test_duplicate_policy_result_skip_returns_unchanged(tmp_path: Path) -> None:
    """The skip policy reports a handled duplicate without touching either file."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"original")
    destination = tmp_path / "out.jpg"
    destination.write_bytes(b"existing")
    digest = "a" * 64

    result = pipeline._duplicate_policy_result(
        source,
        destination,
        digest,
        digest,
        "skip",
        _context(tmp_path),
    )

    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_unchanged"
    assert source.read_bytes() == b"original"
    assert destination.read_bytes() == b"existing"


def test_duplicate_policy_result_unsupported_policy_raises(tmp_path: Path) -> None:
    """An unsupported duplicate policy fails fast rather than silently proceeding."""
    with pytest.raises(ValueError, match="Unsupported duplicate policy"):
        pipeline._duplicate_policy_result(
            tmp_path / "source.jpg",
            tmp_path / "out.jpg",
            "a" * 64,
            "a" * 64,
            "discard",
            _context(tmp_path),
        )


def test_audit_existing_destination_valid_returns_digest(tmp_path: Path) -> None:
    """A policy-clean destination yields a 64-character SHA-256 digest."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"original")
    destination = tmp_path / "out.jpg"
    destination.write_bytes(SAFE_JPEG_BYTES)

    digest = pipeline._audit_existing_destination(
        destination,
        source,
        paranoia=True,
        copyright_text=None,
        comment_text=None,
        ctx=_context(tmp_path),
    )

    assert isinstance(digest, str)
    assert len(digest) == 64
    assert all(character in "0123456789abcdef" for character in digest)


def test_audit_existing_destination_unsafe_returns_failure(tmp_path: Path) -> None:
    """A destination that violates the scrub policy fails closed."""
    source = tmp_path / "source.jpg"
    source.write_bytes(b"original")
    destination = tmp_path / "out.jpg"
    destination.write_bytes(SAMPLE_IMAGE.read_bytes())

    result = pipeline._audit_existing_destination(
        destination,
        source,
        paranoia=True,
        copyright_text=None,
        comment_text=None,
        ctx=_context(tmp_path),
    )

    assert isinstance(result, scrub.ScrubResult)
    assert result.kind is OutcomeKind.FAILED
    assert result.reason_code == "existing_output_unsafe"


def test_stage_scrubbed_output_paranoia_stages_path(tmp_path: Path) -> None:
    """Paranoia staging produces an owned destination-filesystem path."""
    source = tmp_path / "photo.jpg"
    source.write_bytes(SAMPLE_IMAGE.read_bytes())
    destination = tmp_path / "out.jpg"

    staged = pipeline._stage_scrubbed_output(
        source,
        destination,
        existing_digest=None,
        in_place=False,
        paranoia=True,
        copyright_text=None,
        comment_text=None,
        on_duplicate="move",
        ctx=_context(tmp_path),
    )

    assert isinstance(staged, Path)
    assert staged.is_file()
    staged.unlink()
