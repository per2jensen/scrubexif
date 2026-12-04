# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for collision-safe original archival."""

import os
from pathlib import Path

import pytest

from scrubexif import publication, scrub
from scrubexif.context import ScrubContext
from scrubexif.outcomes import OutcomeKind
from tests.conftest import create_fake_jpeg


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


def test_archive_no_clobber_uses_original_name_when_available(tmp_path: Path) -> None:
    """An available archive name is published and the source is removed."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"original")

    archived = scrub._archive_no_clobber(source, archive_directory)

    assert archived == archive_directory / "photo.jpg"
    assert archived.read_bytes() == b"original"
    assert not source.exists()
    assert not any(
        path.name.startswith(".scrubexif_archive_")
        for path in archive_directory.iterdir()
    )


def test_archive_no_clobber_collision_preserves_existing_and_rerolls(
    tmp_path: Path,
) -> None:
    """An occupied archive name is preserved and a fresh name receives the source."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"new-original")
    occupied = archive_directory / source.name
    occupied.write_bytes(b"older-original")

    archived = scrub._archive_no_clobber(source, archive_directory)

    assert archived != occupied
    assert archived.parent == archive_directory
    assert archived.suffix == ".jpg"
    assert occupied.read_bytes() == b"older-original"
    assert archived.read_bytes() == b"new-original"
    assert not source.exists()


def test_archive_collision_truncates_stem_but_keeps_original_name_recognisable(
    tmp_path: Path,
) -> None:
    """A near-limit filename retains its original prefix before the random hash."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    original_stem = "recognisable-" + ("a" * 237)
    source = source_directory / f"{original_stem}.jpg"
    source.write_bytes(b"new-original")
    occupied = archive_directory / source.name
    occupied.write_bytes(b"older-original")

    archived = scrub._archive_no_clobber(source, archive_directory)

    name_max = os.pathconf(archive_directory, "PC_NAME_MAX")
    assert len(os.fsencode(archived.name)) <= name_max
    assert archived.name.startswith("recognisable-")
    assert archived.name.endswith(".jpg")
    assert occupied.read_bytes() == b"older-original"
    assert archived.read_bytes() == b"new-original"
    assert not source.exists()


def test_archive_no_clobber_exhausted_name_budget_preserves_source(
    tmp_path: Path,
) -> None:
    """Exhausting the configured reroll budget changes no user-owned files."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"new-original")
    occupied = archive_directory / source.name
    occupied.write_bytes(b"older-original")

    with pytest.raises(scrub.ArchiveError, match="after 0 random re-rolls"):
        scrub._archive_no_clobber(source, archive_directory, max_rerolls=0)

    assert source.read_bytes() == b"new-original"
    assert occupied.read_bytes() == b"older-original"
    assert list(archive_directory.iterdir()) == [occupied]


def test_archive_no_clobber_publish_failure_preserves_source_and_cleans_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A destination-filesystem publication failure cannot consume the source."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"original")

    # A reliable hard-link failure cannot be induced portably on every test filesystem.
    def fail_publication(temp_output: Path, destination: Path) -> None:
        """Simulate an OS-level failure while publishing the archive."""
        del temp_output, destination
        raise PermissionError("simulated archive publication failure")

    monkeypatch.setattr(publication, "_publish_no_clobber", fail_publication)

    with pytest.raises(scrub.ArchiveError, match="simulated archive publication failure"):
        scrub._archive_no_clobber(source, archive_directory)

    assert source.read_bytes() == b"original"
    assert list(archive_directory.iterdir()) == []


def test_archive_no_clobber_cleanup_failure_preserves_source_and_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-commit cleanup failure leaves both the archive and source intact."""
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"original")
    original_unlink = Path.unlink

    def fail_archive_cleanup(path: Path, missing_ok: bool = False) -> None:
        """Fail only cleanup of the owned archive temporary copy."""
        if (
            path.parent == archive_directory
            and path.name.startswith(".scrubexif_archive_")
        ):
            raise PermissionError("simulated archive temporary cleanup failure")
        original_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fail_archive_cleanup)

    with pytest.raises(scrub.ArchiveError, match="could not remove the temporary archive entry"):
        scrub._archive_no_clobber(source, archive_directory)

    assert source.read_bytes() == b"original"
    assert (archive_directory / source.name).read_bytes() == b"original"


def test_archive_no_clobber_source_removal_failure_preserves_both_copies(
    tmp_path: Path,
) -> None:
    """A real source-unlink failure leaves archive and source intact."""
    if os.geteuid() == 0:
        pytest.skip("directory permissions do not constrain root")
    source_directory = tmp_path / "input"
    archive_directory = tmp_path / "processed"
    source_directory.mkdir()
    archive_directory.mkdir()
    source = source_directory / "photo.jpg"
    source.write_bytes(b"original")
    source_directory.chmod(0o555)
    try:
        with pytest.raises(scrub.ArchiveError, match="could not remove the source"):
            scrub._archive_no_clobber(source, archive_directory)
    finally:
        source_directory.chmod(0o755)

    assert source.read_bytes() == b"original"
    assert (archive_directory / source.name).read_bytes() == b"original"


def test_auto_finalization_keeps_repeated_original_names_without_overwrite(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated intake names across runs create distinct processed originals."""
    input_directory = tmp_path / "input"
    processed_directory = tmp_path / "processed"
    input_directory.mkdir()
    processed_directory.mkdir()
    ctx = _context(tmp_path, processed=processed_directory, input_dir=input_directory)
    source = input_directory / "photo.jpg"
    first_summary = scrub.ScrubSummary()
    second_summary = scrub.ScrubSummary()
    state: dict[str, dict[str, float | int]] = {}

    source.write_bytes(b"first-original")
    first_result = scrub.ScrubResult(
        input_path=source,
        output_path=tmp_path / "output" / "photo.jpg",
        kind=OutcomeKind.SCRUBBED,
        reason_code="output_published",
    )
    scrub._finalize_auto_result(
        source, first_result, first_summary, False, state, ctx=ctx
    )

    source.write_bytes(b"second-original")
    second_result = scrub.ScrubResult(
        input_path=source,
        output_path=tmp_path / "output" / "photo-2.jpg",
        kind=OutcomeKind.SCRUBBED,
        reason_code="output_published",
    )
    scrub._finalize_auto_result(
        source,
        second_result,
        second_summary,
        False,
        state,
        ctx=ctx,
    )

    archived_contents = {path.read_bytes() for path in processed_directory.iterdir()}
    assert archived_contents == {b"first-original", b"second-original"}
    assert len(list(processed_directory.iterdir())) == 2
    assert not source.exists()
    assert first_summary.scrubbed == 1
    assert second_summary.scrubbed == 1
    assert first_summary.errors == 0
    assert second_summary.errors == 0


def test_auto_finalization_archive_failure_records_one_published_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An archival failure records one failed outcome with publication retained."""
    source = tmp_path / "input" / "photo.jpg"
    source.parent.mkdir()
    source.write_bytes(b"original")
    output = tmp_path / "output" / "photo.jpg"
    output.parent.mkdir()
    output.write_bytes(b"scrubbed")

    # Archival failure is an OS-level condition that cannot be induced
    # deterministically on every supported filesystem.
    def fail_archive(source_path: Path, archive_directory: Path) -> Path:
        """Simulate a failure before the source is moved.

        Args:
            source_path: Source selected for archival.
            archive_directory: Intended archive directory.

        Raises:
            ArchiveError: Always, to exercise final accounting.
        """
        del source_path, archive_directory
        raise scrub.ArchiveError("simulated archive failure")

    monkeypatch.setattr(publication, "_archive_no_clobber", fail_archive)
    summary = scrub.ScrubSummary()
    result = scrub.ScrubResult(
        input_path=source,
        output_path=output,
        kind=OutcomeKind.SCRUBBED,
        reason_code="output_published",
    )

    scrub._finalize_auto_result(source, result, summary, False, {})

    summary.report.validate()
    assert source.read_bytes() == b"original"
    assert summary.report.examined == 1
    assert summary.report.failed == 1
    assert summary.report.scrubbed == 0
    assert summary.report.published == 1
    assert summary.total == 1
    assert summary.scrubbed == 0
    assert summary.errors == 1


def test_duplicate_move_preserves_occupied_errors_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Duplicate archival never replaces an existing errors-directory entry."""
    input_directory = tmp_path / "input"
    seed_directory = tmp_path / "seed"
    output_directory = tmp_path / "output"
    errors_directory = tmp_path / "errors"
    for directory in (input_directory, seed_directory, output_directory, errors_directory):
        directory.mkdir()
    seed = seed_directory / "photo.jpg"
    create_fake_jpeg(seed, "purple")
    first = scrub.scrub_file(seed, output_path=output_directory, on_duplicate="skip")
    assert first.kind is OutcomeKind.SCRUBBED
    assert first.reason_code == "output_published"
    source = input_directory / "photo.jpg"
    source.write_bytes(seed.read_bytes())
    occupied = errors_directory / source.name
    occupied.write_bytes(b"older-duplicate")
    ctx = _context(
        tmp_path,
        output=output_directory,
        input_dir=input_directory,
        errors=errors_directory,
    )

    result = scrub.scrub_file(
        source,
        output_path=output_directory,
        on_duplicate="move",
        ctx=ctx,
    )

    archived = [path for path in errors_directory.iterdir() if path != occupied]
    assert result.kind is OutcomeKind.DUPLICATE_HANDLED
    assert result.reason_code == "duplicate_moved"
    assert occupied.read_bytes() == b"older-duplicate"
    assert len(archived) == 1
    assert archived[0].read_bytes() == seed.read_bytes()
    assert not source.exists()
