# SPDX-License-Identifier: GPL-3.0-or-later
"""Input discovery, revalidation, and rename-plan glue."""

import logging
import os
import stat
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from .context import (
    ScrubContext,
    default_context,
)
from .outcomes import (
    FileOutcome,
    InputClassification,
    OutcomeKind,
    ProcessingPhase,
    RunFailure,
    SourceDisposition,
    validate_reason_code,
)
from .paths import (
    _format_path_with_host,
)
from .publication import (
    ArchiveError,
    _archive_no_clobber,
)
from .rename_planner import (
    RenamePlan,
    RenamePlanLimits,
    RenamePlanningError,
    build_rename_plan,
)
from .state import (
    mark_seen,
)
from .summary import (
    ControlledRunExit,
    DiscoveredInput,
    ScrubResult,
    ScrubSummary,
    _scrub_result_to_file_outcome,
)

log = logging.getLogger("scrubexif")


def _iter_regular_files_in_dir(
    dir_path: Path,
    recursive: bool = False,
) -> Iterator[Path]:
    """Stream non-symlink regular files from a directory.

    Args:
        dir_path: Directory to scan.
        recursive: Whether to descend into subdirectories.

    Yields:
        Regular, non-symlink paths in filesystem traversal order.

    Raises:
        ValueError: If dir_path is not a pathlib.Path.
    """
    if not isinstance(dir_path, Path):
        raise ValueError("dir_path must be a pathlib.Path")
    if not dir_path.is_dir():
        return
    search_func = dir_path.rglob if recursive else dir_path.glob
    for path in search_func("*"):
        if path.is_symlink():
            log.debug("Skipping symlinked file: %s", path)
            continue
        if path.is_file():
            yield path


def _unsupported_outcome(path: Path) -> FileOutcome:
    """Create an unsupported terminal outcome for one regular file.

    Args:
        path: Unsupported regular-file input.

    Returns:
        Validated unsupported outcome.
    """
    return FileOutcome(
        input_path=path,
        input_classification=InputClassification.UNSUPPORTED_REGULAR,
        kind=OutcomeKind.UNSUPPORTED,
        reason_code="unsupported_extension",
        phase=ProcessingPhase.DISCOVERY,
    )


def _skipped_outcome(path: Path, reason_code: str) -> FileOutcome:
    """Create a discovery-time skipped JPEG outcome.

    Args:
        path: Eligible JPEG deliberately excluded from processing.
        reason_code: Stable explanation for the exclusion.

    Returns:
        Validated skipped outcome.
    """
    return FileOutcome(
        input_path=path,
        input_classification=InputClassification.ELIGIBLE_JPEG,
        kind=OutcomeKind.SKIPPED,
        reason_code=reason_code,
        phase=ProcessingPhase.DISCOVERY,
    )


def _planned_outcome(path: Path, destination: Path | None) -> FileOutcome:
    """Create a mode-level dry-run outcome without claiming publication.

    Args:
        path: Eligible JPEG evaluated by dry-run mode.
        destination: Intended destination when the mode selected one.

    Returns:
        Validated planned outcome.
    """
    return FileOutcome(
        input_path=path,
        input_classification=InputClassification.ELIGIBLE_JPEG,
        kind=OutcomeKind.PLANNED,
        reason_code="dry_run_planned",
        phase=ProcessingPhase.PLANNING,
        intended_output_path=destination,
    )


def find_jpegs_in_dir(dir_path: Path, recursive: bool = False) -> list[Path]:
    """Collect non-symlink JPEG files from a directory.

    Args:
        dir_path: Directory to scan.
        recursive: Whether to descend into subdirectories.

    Returns:
        Eligible JPEG paths in filesystem traversal order.
    """
    return list(iter_jpegs_in_dir(dir_path, recursive=recursive))


def iter_jpegs_in_dir(dir_path: Path, recursive: bool = False) -> Iterator[Path]:
    """Stream non-symlink JPEG files from a directory.

    Args:
        dir_path: Directory to scan.
        recursive: Whether to descend into subdirectories.

    Yields:
        Eligible JPEG paths.

    Raises:
        ValueError: If dir_path is not a pathlib.Path.
    """
    for path in _iter_regular_files_in_dir(dir_path, recursive=recursive):
        if path.suffix.lower() in (".jpg", ".jpeg"):
            yield path


def _iter_scope_regular_paths(
    input_paths: Iterable[Path],
    recursive: bool,
) -> Iterator[Path]:
    """Expand explicit files and directories into regular non-symlink paths.

    Args:
        input_paths: Explicit file or directory paths in discovery order.
        recursive: Whether directory inputs are traversed recursively.

    Yields:
        Regular non-symlink paths before classification or deduplication.

    Raises:
        ValueError: If an input is not a pathlib.Path.
    """
    for input_path in input_paths:
        if not isinstance(input_path, Path):
            raise ValueError("input_paths must contain only pathlib.Path values")
        if input_path.is_symlink():
            log.debug("Skipping symlink during discovery: %s", input_path)
            continue
        if input_path.is_file():
            yield input_path
            continue
        if input_path.is_dir():
            yield from _iter_regular_files_in_dir(
                input_path,
                recursive=recursive,
            )


def _filesystem_identity(file_stat: os.stat_result) -> tuple[int, int] | None:
    """Return a stable filesystem identity when the inode is usable.

    Args:
        file_stat: Non-symlink stat result captured during discovery.

    Returns:
        Device and inode pair, or None when the filesystem supplies no inode.
    """
    if file_stat.st_ino <= 0:
        return None
    return file_stat.st_dev, file_stat.st_ino


def _normalized_discovery_path(path: Path) -> tuple[Path, str]:
    """Resolve one existing path and derive its pathname deduplication key.

    Args:
        path: Existing non-symlink regular-file path.

    Returns:
        Resolved path and normalized case-aware string key.

    Raises:
        OSError: If the path cannot be resolved.
        ValueError: If path is not a pathlib.Path.
    """
    if not isinstance(path, Path):
        raise ValueError("path must be a pathlib.Path")
    resolved = path.resolve(strict=True)
    return resolved, os.path.normcase(str(resolved))


def _discover_inputs(
    input_paths: Iterable[Path],
    *,
    recursive: bool,
    exclude_pipeline_paths: bool,
    max_files: int | None,
    skip_reason_for_jpeg: Callable[[Path], str | None] | None = None,
    ctx: ScrubContext | None = None,
) -> list[DiscoveredInput]:
    """Build one bounded, classified inventory for an operational mode.

    Unsupported and skipped entries are retained while searching for admitted
    JPEG candidates, but neither category consumes a ``max_files`` slot.
    Distinct hard-link pathnames remain separate inventory entries.

    Args:
        input_paths: Explicit file or directory roots in discovery order.
        recursive: Whether directory roots are traversed recursively.
        exclude_pipeline_paths: Whether internal scrubexif directories are out
            of scope.
        max_files: Maximum JPEG candidates admitted for an operation attempt.
        skip_reason_for_jpeg: Optional classifier for eligible JPEGs that must
            be skipped before admission.

    Returns:
        Classified entries up to and including the final admitted candidate.

    Raises:
        ValueError: If an argument or skip reason is invalid.
    """
    if ctx is None:
        ctx = default_context()
    if not isinstance(recursive, bool):
        raise ValueError("recursive must be a boolean")
    if not isinstance(exclude_pipeline_paths, bool):
        raise ValueError("exclude_pipeline_paths must be a boolean")
    if max_files is not None and (
        not isinstance(max_files, int)
        or isinstance(max_files, bool)
        or max_files < 0
    ):
        raise ValueError("max_files must be a non-negative integer or None")
    if skip_reason_for_jpeg is not None and not callable(skip_reason_for_jpeg):
        raise ValueError("skip_reason_for_jpeg must be callable or None")
    if max_files == 0:
        return []

    entries: list[DiscoveredInput] = []
    seen_paths: set[str] = set()
    first_path_by_identity: dict[tuple[int, int], Path] = {}
    admitted_count = 0

    for candidate in _iter_scope_regular_paths(input_paths, recursive):
        if exclude_pipeline_paths and _is_pipeline_path(candidate, ctx=ctx):
            continue
        try:
            file_stat = candidate.stat(follow_symlinks=False)
            resolved, path_key = _normalized_discovery_path(candidate)
        except OSError as exc:
            log.warning("Discovery skipped inaccessible path %s: %s", candidate, exc)
            continue
        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            log.debug("Skipping non-regular discovery path: %s", candidate)
            continue
        if exclude_pipeline_paths and _is_pipeline_path(resolved, ctx=ctx):
            continue
        if path_key in seen_paths:
            continue
        seen_paths.add(path_key)

        identity = _filesystem_identity(file_stat)
        if identity is None:
            log.warning(
                "Filesystem identity unavailable for %s; using resolved-path "
                "fallback",
                resolved,
            )
        else:
            alias = first_path_by_identity.get(identity)
            if alias is None:
                first_path_by_identity[identity] = resolved
            elif alias != resolved:
                log.debug(
                    "Hard-link aliases remain separate inputs: %s and %s",
                    alias,
                    resolved,
                )

        classification = InputClassification.UNSUPPORTED_REGULAR
        skip_reason: str | None = None
        if resolved.suffix.lower() in (".jpg", ".jpeg"):
            classification = InputClassification.ELIGIBLE_JPEG
            if skip_reason_for_jpeg is not None:
                skip_reason = skip_reason_for_jpeg(resolved)
                if skip_reason is not None:
                    validate_reason_code(skip_reason)

        entry = DiscoveredInput(
            path=resolved,
            path_key=path_key,
            classification=classification,
            filesystem_identity=identity,
            skip_reason=skip_reason,
        )
        entries.append(entry)
        if entry.admitted:
            admitted_count += 1
            if max_files is not None and admitted_count >= max_files:
                break

    return entries


def _record_discovery_outcomes(
    summary: ScrubSummary,
    entries: Iterable[DiscoveredInput],
) -> list[DiscoveredInput]:
    """Record unsupported and skipped entries and return admitted JPEGs.

    Args:
        summary: Report-backed compatibility summary for this invocation.
        entries: Classified discovery entries.

    Returns:
        Fresh list of JPEG entries admitted for an operation attempt.

    Raises:
        ValueError: If an entry has an invalid type.
    """
    admitted: list[DiscoveredInput] = []
    for entry in entries:
        if not isinstance(entry, DiscoveredInput):
            raise ValueError("entries must contain only DiscoveredInput values")
        if entry.classification is InputClassification.UNSUPPORTED_REGULAR:
            summary.record(_unsupported_outcome(entry.path))
            continue
        if entry.skip_reason is not None:
            summary.record(_skipped_outcome(entry.path, entry.skip_reason))
            continue
        admitted.append(entry)
    return admitted


def _discovery_revalidation_failure(
    entry: DiscoveredInput, ctx: ScrubContext | None = None
) -> FileOutcome | None:
    """Revalidate one admitted input immediately before using its bytes.

    Args:
        entry: Discovery observation to compare with current filesystem state.

    Returns:
        Failed outcome when the path changed or became unsafe, otherwise None.

    Raises:
        ValueError: If entry is invalid or was not admitted.
    """
    if ctx is None:
        ctx = default_context()
    if not isinstance(entry, DiscoveredInput):
        raise ValueError("entry must be a DiscoveredInput")
    if not entry.admitted:
        raise ValueError("only an admitted JPEG can be revalidated")

    diagnostic: str | None = None
    try:
        current_stat = entry.path.stat(follow_symlinks=False)
        if stat.S_ISLNK(current_stat.st_mode) or not stat.S_ISREG(current_stat.st_mode):
            diagnostic = "Input became a symlink or non-regular file after discovery"
        elif entry.filesystem_identity is not None:
            current_identity = _filesystem_identity(current_stat)
            if current_identity != entry.filesystem_identity:
                diagnostic = "Input filesystem identity changed after discovery"
        else:
            _, current_key = _normalized_discovery_path(entry.path)
            if current_key != entry.path_key:
                diagnostic = "Input resolved pathname changed after discovery"
    except OSError as exc:
        diagnostic = f"Input became inaccessible after discovery: {exc}"

    if diagnostic is None:
        return None
    return FileOutcome(
        input_path=entry.path,
        input_classification=InputClassification.ELIGIBLE_JPEG,
        kind=OutcomeKind.FAILED,
        reason_code="input_changed_after_discovery",
        phase=ProcessingPhase.DISCOVERY,
        diagnostic=diagnostic,
    )


def _revalidate_or_record(
    summary: ScrubSummary, entry: DiscoveredInput, ctx: ScrubContext | None = None
) -> bool:
    """Record a discovery-race failure or approve the entry for processing.

    Args:
        summary: Report-backed compatibility summary for this invocation.
        entry: Admitted JPEG observation to revalidate.

    Returns:
        True only when the original discovered file is still safe to process.
    """
    if ctx is None:
        ctx = default_context()
    failure = _discovery_revalidation_failure(entry, ctx=ctx)
    if failure is None:
        return True
    print(f"❌ {failure.diagnostic}: {_format_path_with_host(entry.path, ctx=ctx)}")
    summary.record(failure)
    return False


def _iter_revalidated_paths(
    summary: ScrubSummary,
    entries: Iterable[DiscoveredInput],
    ctx: ScrubContext | None = None,
) -> Iterator[Path]:
    """Yield admitted paths that still match their discovery observations.

    Args:
        summary: Report-backed compatibility summary for this invocation.
        entries: Admitted JPEG observations.

    Yields:
        Paths approved for planning or immediate processing.
    """
    if ctx is None:
        ctx = default_context()
    for entry in entries:
        if _revalidate_or_record(summary, entry, ctx=ctx):
            yield entry.path


def _build_rename_plan_or_exit(
    source_paths: Iterable[Path],
    rename_format: str,
    output_directory: Path | None,
    rename_counter: dict[str, int],
    limits: RenamePlanLimits,
) -> RenamePlan:
    """Build a rename plan and convert safe planning failures to CLI errors.

    Args:
        source_paths: Stream of source paths.
        rename_format: Validated rename format.
        output_directory: Shared output directory, or None for clean-inline.
        rename_counter: Per-invocation sequential-token counter.
        limits: Planning resource limits.

    Returns:
        Completed disk-backed rename plan.

    Raises:
        ControlledRunExit: If collision-safe planning cannot complete.
    """
    try:
        return build_rename_plan(
            source_paths,
            rename_format,
            output_directory,
            rename_counter,
            limits,
        )
    except (OSError, RenamePlanningError, ValueError) as exc:
        failure = RunFailure(
            reason_code="rename_planning_failed",
            phase=ProcessingPhase.PLANNING,
            diagnostic=str(exc),
        )
        print(f"❌ {exc}", file=sys.stderr)
        raise ControlledRunExit(failure) from exc


def _finalize_auto_result(
    file: Path,
    result: ScrubResult,
    summary: ScrubSummary,
    delete_original: bool,
    state: dict[str, dict[str, float | int]],
    ctx: ScrubContext | None = None,
) -> None:
    """Update auto-mode state and move a processed or failed source.

    Args:
        file: Original intake path.
        result: Scrub operation result.
        summary: Mutable per-run summary.
        delete_original: Whether successful originals are deleted by scrub_file.
        state: Mutable stability-state mapping.

    Returns:
        None.
    """
    if ctx is None:
        ctx = default_context()
    outcome = _scrub_result_to_file_outcome(result)

    if result.kind is OutcomeKind.SCRUBBED:
        if delete_original:
            outcome = _scrub_result_to_file_outcome(
                result,
                SourceDisposition.DELETED,
            )
        else:
            try:
                archived_path = _archive_no_clobber(file, ctx.processed_dir)
            except (ArchiveError, ValueError) as exc:
                diagnostic = (
                    f"Scrub succeeded for {_format_path_with_host(file, ctx=ctx)}, but the "
                    f"original could not be archived safely: {exc}"
                )
                print(f"❌ {diagnostic}")
                outcome = FileOutcome(
                    input_path=file,
                    input_classification=InputClassification.ELIGIBLE_JPEG,
                    kind=OutcomeKind.FAILED,
                    reason_code="source_archive_failed",
                    phase=ProcessingPhase.SOURCE_FINALIZATION,
                    intended_output_path=result.output_path,
                    actual_output_path=result.output_path,
                    published=True,
                    source_disposition=SourceDisposition.UNCHANGED,
                    diagnostic=diagnostic,
                )
            else:
                outcome = _scrub_result_to_file_outcome(
                    result,
                    SourceDisposition.MOVED,
                )
                print(
                    f"📦 Moved original to {_format_path_with_host(archived_path, ctx=ctx)}"
                )
    elif result.reason_code in {
        "renamed_source_removal_failed",
        "source_deletion_failed",
    }:
        print(
            f"⚠️ Scrub output was created for {_format_path_with_host(file, ctx=ctx)}, "
            "but source post-processing failed; leaving the source in place"
        )
    elif result.reason_code == "existing_output_unsafe":
        print(
            f"🛡️ Existing output is unsafe for {_format_path_with_host(file, ctx=ctx)}; "
            "leaving the incoming source in place"
        )
    elif result.reason_code == "destination_collision":
        if result.duplicate_path is not None:
            print(
                f"⚠️ Filename collision for {_format_path_with_host(file, ctx=ctx)}; "
                f"incoming original preserved at "
                f"{_format_path_with_host(result.duplicate_path, ctx=ctx)}"
            )
        else:
            print(
                f"⚠️ Filename collision for {_format_path_with_host(file, ctx=ctx)}; "
                "leaving the incoming source in place"
            )
    elif result.reason_code == "duplicate_policy_rejected":
        print(
            f"🛡️ Verified duplicate rejected for {_format_path_with_host(file, ctx=ctx)}; "
            "leaving the incoming source in place"
        )
    elif result.reason_code in {
        "duplicate_delete_failed",
        "duplicate_move_failed",
    }:
        print(
            f"🛡️ Verified duplicate disposition failed for "
            f"{_format_path_with_host(file, ctx=ctx)}; leaving the incoming source in place"
        )
    elif result.reason_code in {
        "rename_destination_appeared",
        "rename_destination_conflict",
        "rename_destination_symlink",
        "rename_planning_failed",
        "rename_publication_conflict",
    }:
        print(
            f"⚠️ Rename destination conflict for {_format_path_with_host(file, ctx=ctx)}; "
            "leaving original in place"
        )
    elif result.kind is OutcomeKind.FAILED:
        if result.reason_code == "publication_cleanup_failed":
            print(
                f"⚠️ Output was published for {_format_path_with_host(file, ctx=ctx)}, but "
                "destination staging cleanup failed; preserving the original"
            )
        if file.exists():
            try:
                archived_path = _archive_no_clobber(file, ctx.processed_dir)
            except (ArchiveError, ValueError) as exc:
                print(
                    f"⚠️ Scrub failed for {_format_path_with_host(file, ctx=ctx)} and the "
                    f"original could not be archived safely; leaving it in place: {exc}"
                )
            else:
                outcome = _scrub_result_to_file_outcome(
                    result,
                    SourceDisposition.MOVED,
                )
                print(
                    f"⚠️ Scrub failed for {_format_path_with_host(file, ctx=ctx)}; "
                    f"moved original to {_format_path_with_host(archived_path, ctx=ctx)} "
                    "for inspection"
                )
        else:
            outcome = _scrub_result_to_file_outcome(
                result,
                SourceDisposition.MISSING,
            )
            print(
                f"⚠️ Scrub failed and source already missing: "
                f"{_format_path_with_host(file, ctx=ctx)}"
            )

    summary.record(outcome)
    mark_seen(file, state)


def _is_pipeline_path(path: Path, ctx: ScrubContext | None = None) -> bool:
    """Check whether a source belongs to an internal pipeline directory.

    Args:
        path: Candidate source path.

    Returns:
        True when the path is inside input, output, processed, or errors.
    """
    if ctx is None:
        ctx = default_context()
    for special in (ctx.input_dir, ctx.output_dir, ctx.processed_dir, ctx.errors_dir):
        try:
            path.relative_to(special)
            return True
        except ValueError:
            continue
    return False


