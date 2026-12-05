# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-file scrub pipeline, audit, and orchestration."""

import errno
import logging
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import publication
from .context import (
    ScrubContext,
    default_context,
)
from .digest import sha256_file
from .display import (
    print_tags,
)
from .jpeg_audit import (
    audit_jpeg,
    scrubbed_output_violations,
)
from .metadata_tools import (
    MAX_COMMENT_BYTES,
    MAX_COPYRIGHT_BYTES,
    _canonicalize_paranoia_output,
    _truncate_utf8,
    build_tag_writeback_cmd,
    extract_icc_profile,
    extract_wanted_tags,
    orientation_transform,
    run_jpegtran,
)
from .outcomes import (
    OutcomeKind,
)
from .paths import (
    _format_path_with_host,
    _format_relative_path_with_host,
)
from .publication import (
    ArchiveError,
    PublicationCleanupError,
)
from .rename_planner import (
    MAX_COLLISION_REROLLS,
    RenamePlanningError,
    resolve_unique_destination,
)
from .subprocess_tools import (
    ToolMissingError,
    ToolTerminatedError,
    ToolTimeoutError,
    tool_timeout,
)
from .summary import (
    ScrubResult,
)

log = logging.getLogger("scrubexif")


class SourceUnavailableError(RuntimeError):
    """The source JPEG became missing or unreadable before scrubbing."""


class SourceChangedError(RuntimeError):
    """The source JPEG changed or disappeared during processing."""


class TempDirCreationError(RuntimeError):
    """The private operation directory could not be created."""


class TemporaryStorageError(RuntimeError):
    """The private operation storage could not be written."""


class DestinationChangedError(RuntimeError):
    """An existing destination changed after it was audited."""


@dataclass(frozen=True)
class _SourceSnapshot:
    """Identity and size/mtime snapshot of a source JPEG."""

    device: int
    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int


def _capture_source_snapshot(path: Path) -> _SourceSnapshot:
    """Capture the current identity and modification state of a source JPEG.

    Args:
        path: Source JPEG to snapshot.

    Returns:
        Immutable snapshot used to detect concurrent source mutation.

    Raises:
        SourceUnavailableError: If the source cannot be stat'ed.
    """
    try:
        stat_result = path.stat()
    except OSError as exc:
        raise SourceUnavailableError(
            f"Source became unavailable before scrubbing: {exc}"
        ) from exc
    return _SourceSnapshot(
        device=stat_result.st_dev,
        inode=stat_result.st_ino,
        size=stat_result.st_size,
        mtime_ns=stat_result.st_mtime_ns,
        ctime_ns=stat_result.st_ctime_ns,
    )


def _verify_source_unchanged(path: Path, snapshot: _SourceSnapshot) -> None:
    """Fail closed when a source JPEG changed or disappeared during processing.

    Args:
        path: Source JPEG to re-stat.
        snapshot: Snapshot captured immediately before processing.

    Raises:
        SourceChangedError: If the source identity or modification state changed.
        SourceUnavailableError: If the source can no longer be stat'ed.
    """
    try:
        stat_result = path.stat()
    except FileNotFoundError as exc:
        raise SourceChangedError("Source disappeared during processing") from exc
    except OSError as exc:
        raise SourceUnavailableError(
            f"Source became unavailable during processing: {exc}"
        ) from exc
    current = _SourceSnapshot(
        device=stat_result.st_dev,
        inode=stat_result.st_ino,
        size=stat_result.st_size,
        mtime_ns=stat_result.st_mtime_ns,
        ctime_ns=stat_result.st_ctime_ns,
    )
    if current != snapshot:
        raise SourceChangedError("Source changed during processing")


def _create_operation_dir() -> Path:
    """Create a fresh private operation directory.

    Returns:
        Path to a newly created private directory.

    Raises:
        TempDirCreationError: If the directory cannot be created.
    """
    try:
        return Path(tempfile.mkdtemp(prefix="scrubexif_operation_"))
    except OSError as exc:
        raise TempDirCreationError(
            f"Failed to create private operation directory: {exc}"
        ) from exc


def _remove_operation_dir(path: Path) -> None:
    """Best-effort remove an operation-owned temporary directory.

    Cleanup failure is logged but does not fail the scrub, because the contents
    of the operation directory have already passed the independent audit.

    Args:
        path: Operation directory to remove.
    """
    try:
        shutil.rmtree(path)
    except OSError as exc:
        log.warning(
            "Failed to remove operation temporary directory %s: %s",
            path,
            exc,
        )


def _filesystem_failure_reason(exc: OSError) -> str:
    """Map an OSError errno to a stable publication/staging failure reason.

    Args:
        exc: Filesystem error raised at a publication or staging boundary.

    Returns:
        Stable machine-readable reason code.
    """
    if exc.errno in {errno.ENOSPC, errno.EDQUOT}:
        return "storage_full"
    if exc.errno in {errno.EACCES, errno.EPERM, errno.EROFS}:
        return "permission_denied"
    return "filesystem_error"


def _do_scrub_pipeline(
    input_path: Path,
    output_path: Path,
    paranoia: bool,
    copyright_text: str | None,
    comment_text: str | None,
) -> None:
    """
    Core scrub pipeline — shared by scrub_file and preview mode.

    Paranoia mode:
        Strict jpegtran metadata discard followed by canonical JFIF APP0
        replacement. No EXIF, XMP, IPTC, ICC, COM, or unknown APP metadata is
        restored.

    Normal mode (three steps):
        1. exiftool extracts the tag whitelist and ICC profile from the source.
        2. jpegtran -copy none discards copyable input APP metadata.
        3. exiftool writes the whitelist tags and ICC profile back.

    Args:
        input_path: Source JPEG (never modified).
        output_path: Destination for the scrubbed JPEG.
        paranoia: True to avoid restoring EXIF, XMP, IPTC, or ICC metadata.
        copyright_text: Copyright notice to stamp (normal mode only).
        comment_text: Comment to stamp (normal mode only).

    Raises:
        RuntimeError: On any subprocess failure.
    """
    if paranoia:
        run_jpegtran(
            input_path,
            output_path,
            strict=True,
            transform=orientation_transform(input_path),
        )
        _canonicalize_paranoia_output(output_path)
        return

    # Step 1 — extract tag values and ICC profile from the original.
    tags = extract_wanted_tags(input_path)
    log.debug("Extracted tags from %s: %s", input_path.name, tags)

    icc_fd, icc_tmp_str = tempfile.mkstemp(
        suffix=".icc", dir=output_path.parent, prefix=".scrubexif_icc_"
    )
    os.close(icc_fd)
    icc_path = Path(icc_tmp_str)
    icc_tmp: Path | None = icc_path

    try:
        has_icc = extract_icc_profile(input_path, icc_path)
        if not has_icc:
            icc_path.unlink(missing_ok=True)
            icc_tmp = None
            log.debug("No ICC profile found in %s", input_path.name)

        # Step 2 — strip everything with jpegtran.
        run_jpegtran(input_path, output_path)

        # Step 3 — write back the whitelist (skip if nothing to restore).
        if tags or icc_tmp or copyright_text or comment_text:
            writeback_cmd = build_tag_writeback_cmd(
                output_path, tags, icc_tmp, copyright_text, comment_text
            )
            if log.isEnabledFor(logging.DEBUG):
                log.debug("Tag write-back command: %s", " ".join(writeback_cmd))
            try:
                wb_result = subprocess.run(
                    writeback_cmd,
                    capture_output=True, text=True,
                    encoding="utf-8", errors="replace",
                    timeout=tool_timeout(),
                )
            except subprocess.TimeoutExpired as exc:
                raise ToolTimeoutError(
                    f"exiftool write-back timed out after {exc.timeout:g}s"
                ) from exc
            except FileNotFoundError as exc:
                raise ToolMissingError("exiftool") from exc
            if wb_result.returncode < 0:
                raise ToolTerminatedError(
                    "exiftool write-back was terminated by signal "
                    f"{-wb_result.returncode}"
                )
            if wb_result.returncode != 0:
                raise RuntimeError(
                    f"exiftool write-back failed: {wb_result.stderr.strip()}"
                )
            if wb_result.stderr.strip():
                raise RuntimeError(
                    f"exiftool write-back emitted a warning: {wb_result.stderr.strip()}"
                )
    finally:
        if icc_tmp is not None:
            icc_tmp.unlink(missing_ok=True)


def _create_temp_output(dir_path: Path, suffix: str) -> Path:
    """Create a fresh temporary output file in the destination directory.

    Args:
        dir_path: Directory that will receive the final output.
        suffix: Source filename extension to preserve.

    Returns:
        Owned temporary path reserved with an exclusive create.

    Raises:
        OSError: If the directory or temporary file cannot be created.
        ValueError: If an argument has the wrong type.
    """
    if not isinstance(dir_path, Path):
        raise ValueError("dir_path must be a pathlib.Path")
    if not isinstance(suffix, str):
        raise ValueError("suffix must be a string")
    dir_path.mkdir(parents=True, exist_ok=True)
    descriptor, raw_path = tempfile.mkstemp(
        dir=dir_path,
        prefix=".scrubexif_tmp_",
        suffix=suffix,
    )
    os.close(descriptor)
    return Path(raw_path)


def _audit_scrubbed_output(
    output_path: Path,
    paranoia: bool,
    copyright_text: str | None,
    comment_text: str | None,
    ctx: ScrubContext | None = None,
) -> str:
    """Validate a completed JPEG and return its SHA-256 digest.

    Args:
        output_path: Completed private staging JPEG.
        paranoia: Whether the APP-metadata minimization policy applies.
        copyright_text: Requested copyright stamp, if any.
        comment_text: Requested comment stamp, if any.

    Returns:
        Hexadecimal SHA-256 digest of the audited bytes.

    Raises:
        RuntimeError: If parsing fails or the JPEG violates its scrub policy.
        ValueError: If arguments are invalid.
    """
    if ctx is None:
        ctx = default_context()
    if not isinstance(output_path, Path):
        raise ValueError("output_path must be a pathlib.Path")
    try:
        audit = audit_jpeg(output_path)
        violations = scrubbed_output_violations(
            audit,
            paranoia=paranoia,
            copyright_text=(
                _truncate_utf8("Copyright notice", copyright_text, MAX_COPYRIGHT_BYTES)
                if copyright_text is not None
                else None
            ),
            comment_text=(
                _truncate_utf8("Comment", comment_text, MAX_COMMENT_BYTES)
                if comment_text is not None
                else None
            ),
        )
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Independent output audit could not parse JPEG: {exc}") from exc
    if violations:
        raise RuntimeError(
            "Independent output audit rejected JPEG: " + "; ".join(violations)
        )
    return _sha256_file(output_path)


def _sha256_file(path: Path) -> str:
    """Return a file's SHA-256 digest via the shared incremental helper."""
    return sha256_file(path)


def _copy_audited_output_to_destination(
    staged_output: Path,
    destination_directory: Path,
    expected_digest: str,
) -> Path:
    """Copy audited bytes into a durable destination-filesystem staging file.

    Only bytes from a previously audited private staging file enter the output
    directory. The returned ``.part`` file is ready for atomic publication.

    Args:
        staged_output: Privately staged and audited JPEG.
        destination_directory: Directory containing the final destination.
        expected_digest: SHA-256 digest calculated immediately after auditing.

    Returns:
        Owned temporary path on the destination filesystem.

    Raises:
        RuntimeError: If the copied bytes do not match the audited bytes.
        OSError: If staging, copying, or cleanup fails.
        ValueError: If arguments are invalid.
    """
    if not isinstance(staged_output, Path) or not staged_output.is_file():
        raise ValueError("staged_output must be an existing regular file")
    if not isinstance(destination_directory, Path) or not destination_directory.is_dir():
        raise ValueError("destination_directory must be an existing directory")
    if (
        not isinstance(expected_digest, str)
        or len(expected_digest) != 64
        or any(character not in "0123456789abcdef" for character in expected_digest)
    ):
        raise ValueError("expected_digest must be a SHA-256 hexadecimal digest")

    descriptor: int | None = None
    temporary_path: Path | None = None
    try:
        descriptor, raw_path = tempfile.mkstemp(
            dir=destination_directory,
            prefix=".scrubexif_publish_",
            suffix=".part",
        )
        temporary_path = Path(raw_path)
        with staged_output.open("rb") as source, os.fdopen(descriptor, "wb") as target:
            descriptor = None
            shutil.copyfileobj(source, target, length=1024 * 1024)
            target.flush()
            os.fsync(target.fileno())
        actual_digest = _sha256_file(temporary_path)
        if actual_digest != expected_digest:
            raise RuntimeError(
                "Destination staging digest differs from the independently audited JPEG"
            )
        return temporary_path
    except (OSError, RuntimeError, ValueError):
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError as exc:
                log.warning(
                    "Failed to close destination staging descriptor: %s",
                    exc,
                )
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning(
                    "Failed to remove destination staging file %s: %s",
                    temporary_path,
                    exc,
                )
        raise


def scrub_file(
    input_path: Path,
    output_path: Path | None = None,
    delete_original: bool = False,
    dry_run: bool = False,
    show_tags_mode: str | None = None,
    paranoia: bool = True,
    on_duplicate: str | None = "move",
    copyright_text: str | None = None,
    comment_text: str | None = None,
    rename_format: str | None = None,
    rename_counter: dict[str, int] | None = None,
    planned_rename_path: Path | None = None,
    rename_destination_allocator: Callable[[Path], Path] | None = None,
    ctx: ScrubContext | None = None,
) -> ScrubResult:
    if ctx is None:
        ctx = default_context()
    if on_duplicate is None and output_path is not None:
        raise ValueError(
            "on_duplicate may be None only for in-place/manual operation"
        )
    if (
        on_duplicate is not None
        and on_duplicate not in {"move", "fail", "delete", "skip"}
    ):
        raise ValueError(
            "on_duplicate must be one of: move, fail, delete, skip"
        )
    print(
        f"scrub_file: input={_format_path_with_host(input_path, ctx=ctx)}, "
        f"output={_format_path_with_host(output_path, ctx=ctx) if output_path else None}"
    )

    resolved = _resolve_scrub_destination(
        input_path,
        output_path,
        rename_format,
        rename_counter,
        planned_rename_path,
        rename_destination_allocator,
        ctx=ctx,
    )
    if isinstance(resolved, ScrubResult):
        return resolved
    output_file = resolved.output_file
    rename_stem = resolved.rename_stem
    rename_requested = resolved.rename_requested
    reassign_late_destination = resolved.reassign_late_destination


    while (
        rename_requested
        and output_file.absolute() != input_path.absolute()
        and os.path.lexists(output_file)
    ):
        try:
            output_file = reassign_late_destination(output_file)
            rename_stem = output_file.stem
        except RenamePlanningError as exc:
            err_msg = str(exc)
            print(
                f"❌ Rename conflict for "
                f"{_format_path_with_host(input_path, ctx=ctx)}: {err_msg}"
            )
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="rename_destination_conflict",
                error_message=err_msg,
            )
        except Exception as exc:
            err_msg = f"Late rename reassignment failed: {exc}"
            print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="rename_reassignment_failed",
                error_message=err_msg,
            )

    if output_file.absolute() != input_path.absolute() and output_file.is_symlink():
        msg = (
            "Destination is a symlink; refusing to scrub into "
            f"{_format_path_with_host(output_file, ctx=ctx)}"
        )
        print(f"❌ {msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code=(
                "rename_destination_symlink"
                if rename_requested
                else "destination_symlink"
            ),
            error_message=msg,
        )

    existing_destination = (
        os.path.lexists(output_file)
        and input_path.absolute() != output_file.absolute()
    )
    if existing_destination:
        print(
            "⚠️ Existing destination requires privacy audit and content comparison: "
            f"input={_format_path_with_host(input_path, ctx=ctx)}, "
            f"output={_format_path_with_host(output_file, ctx=ctx)}"
        )

        if dry_run:
            print(
                "🔍 [dry-run] Would audit and compare existing destination: "
                f"{_format_path_with_host(output_file, ctx=ctx)}"
            )
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.PLANNED,
                reason_code="existing_output_check_planned",
            )

    # dry-run
    if dry_run:
        if show_tags_mode in {"before", "both"}:
            print_tags(input_path, label="before", ctx=ctx)
        if show_tags_mode in {"after", "both"}:
            print("⚠️  Cannot show tags *after* scrub in dry-run mode (no scrub performed).")
        if rename_stem:
            proposed_name = rename_stem + input_path.suffix
            print(
                f"🔍 Dry run: would scrub {_format_path_with_host(input_path, ctx=ctx)} "
                f"→ {proposed_name}"
            )
        else:
            print(f"🔍 Dry run: would scrub {_format_path_with_host(input_path, ctx=ctx)}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.PLANNED,
            reason_code="scrub_planned",
        )

    in_place = output_path is None or input_path.resolve() == output_path.resolve()
    if show_tags_mode in {"before", "both"}:
        print_tags(input_path, label="before", ctx=ctx)

    destination_temp: Path | None = None
    try:
        existing_digest: str | None = None
        if existing_destination:
            audited_destination = _audit_existing_destination(
                output_file,
                input_path,
                paranoia,
                copyright_text,
                comment_text,
                ctx=ctx,
            )
            if isinstance(audited_destination, ScrubResult):
                return audited_destination
            existing_digest = audited_destination

        staged = _stage_scrubbed_output(
            input_path,
            output_file,
            existing_digest,
            in_place,
            paranoia,
            copyright_text,
            comment_text,
            on_duplicate,
            ctx=ctx,
        )
        if isinstance(staged, ScrubResult):
            return staged
        destination_temp = staged

        output_file, rename_stem = _publish_staged_output(
            destination_temp,
            output_file,
            input_path,
            in_place,
            rename_requested,
            rename_stem,
            reassign_late_destination,
        )
        destination_temp = None
    except PublicationCleanupError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=exc.destination,
            kind=OutcomeKind.FAILED,
            reason_code="publication_cleanup_failed",
            error_message=err_msg,
        )
    except RenamePlanningError as exc:
        err_msg = str(exc)
        print(f"❌ Rename conflict for {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="rename_publication_conflict",
            error_message=err_msg,
        )
    except FileExistsError:
        err_msg = "Destination appeared during scrub; refusing to overwrite"
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code=(
                "rename_destination_appeared"
                if rename_requested
                else "destination_appeared"
            ),
            error_message=err_msg,
        )
    except ToolTimeoutError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="tool_timeout",
            error_message=err_msg,
        )
    except ToolTerminatedError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="tool_terminated",
            error_message=err_msg,
        )
    except ToolMissingError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="tool_missing",
            error_message=err_msg,
        )
    except SourceUnavailableError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="source_unavailable",
            error_message=err_msg,
        )
    except SourceChangedError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="source_changed_during_processing",
            error_message=err_msg,
        )
    except TempDirCreationError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="temp_dir_creation_failed",
            error_message=err_msg,
        )
    except TemporaryStorageError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="temporary_storage_failed",
            error_message=err_msg,
        )
    except DestinationChangedError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="existing_output_changed",
            error_message=err_msg,
        )
    except OSError as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code=_filesystem_failure_reason(exc),
            error_message=err_msg,
        )
    except Exception as exc:
        err_msg = str(exc)
        print(f"❌ Failed to scrub {_format_path_with_host(input_path, ctx=ctx)}: {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="scrub_failed",
            error_message=err_msg,
        )
    finally:
        if destination_temp is not None:
            try:
                destination_temp.unlink(missing_ok=True)
            except OSError as exc:
                log.error(
                    "Failed to remove destination staging file %s: %s",
                    destination_temp,
                    exc,
                )

    if show_tags_mode in {"after", "both"}:
        print_tags(output_file, label="after", ctx=ctx)

    def display_path(path: Path) -> str:
        return _format_relative_path_with_host(path, ctx=ctx)

    print(f"✅ Saved scrubbed file to {display_path(output_file)}")

    removal_failure = _remove_original_after_scrub(
        input_path, output_file, in_place, delete_original, ctx=ctx
    )
    if removal_failure is not None:
        return removal_failure

    return ScrubResult(
        input_path=input_path,
        output_path=output_file,
        kind=OutcomeKind.SCRUBBED,
        reason_code="output_published",
    )


@dataclass(frozen=True)
class _ScrubDestination:
    """Resolved rename destination and its late-collision reassigner."""

    output_file: Path
    rename_stem: str | None
    rename_requested: bool
    reassign_late_destination: Callable[[Path], Path]


def _resolve_scrub_destination(
    input_path: Path,
    output_path: Path | None,
    rename_format: str | None,
    rename_counter: dict[str, int] | None,
    planned_rename_path: Path | None,
    rename_destination_allocator: Callable[[Path], Path] | None,
    ctx: ScrubContext,
) -> _ScrubDestination | ScrubResult:
    """Resolve the output path and rename strategy before metadata is discarded.

    Args:
        input_path: Source JPEG (never modified).
        output_path: Destination directory, or ``None`` for in-place operation.
        rename_format: Optional validated output naming format.
        rename_counter: Per-invocation sequential rename state.
        planned_rename_path: Pre-planned destination from batch rename planning.
        rename_destination_allocator: Late-collision destination provider.
        ctx: Resolved runtime directories and display flags.

    Returns:
        Resolved destination, or a failure result when rename planning fails.

    Raises:
        ValueError: If rename arguments are invalid.
    """
    rename_requested = rename_format is not None or planned_rename_path is not None
    if rename_destination_allocator is not None and not callable(rename_destination_allocator):
        raise ValueError("rename_destination_allocator must be callable")
    late_allocator = rename_destination_allocator
    late_reassignments = 0
    rename_stem: str | None = None
    if planned_rename_path is not None:
        expected_directory = output_path if output_path is not None else input_path.parent
        if planned_rename_path.parent.absolute() != expected_directory.absolute():
            raise ValueError("planned_rename_path must use the active destination directory")
        if planned_rename_path.suffix != input_path.suffix:
            raise ValueError("planned_rename_path must preserve the source extension")
        output_file = planned_rename_path
        rename_stem = planned_rename_path.stem
    elif rename_format:
        destination_directory = output_path if output_path is not None else input_path.parent
        counter = rename_counter if rename_counter is not None else {"n": 0}
        counter_start = counter.get("n", 0)

        def is_collision(candidate: Path) -> bool:
            """Check single-file rename availability.

            Args:
                candidate: Proposed destination path.

            Returns:
                True when another directory entry occupies the destination.
            """
            return candidate.absolute() != input_path.absolute() and os.path.lexists(candidate)

        try:
            output_file = resolve_unique_destination(
                rename_format,
                input_path,
                destination_directory,
                counter,
                is_collision,
            )
        except RenamePlanningError as exc:
            err_msg = str(exc)
            print(
                f"❌ Failed to plan rename for "
                f"{_format_path_with_host(input_path, ctx=ctx)}: {err_msg}"
            )
            return ScrubResult(
                input_path=input_path,
                output_path=input_path,
                kind=OutcomeKind.FAILED,
                reason_code="rename_planning_failed",
                error_message=err_msg,
            )
        rename_stem = output_file.stem

        if late_allocator is None:
            def allocate_direct_destination(occupied_destination: Path) -> Path:
                """Re-expand a direct-call rename after late occupation.

                Args:
                    occupied_destination: Destination that became occupied.

                Returns:
                    Newly available destination using the original counter value.
                """
                del occupied_destination
                return resolve_unique_destination(
                    rename_format,
                    input_path,
                    destination_directory,
                    {"n": counter_start},
                    is_collision,
                )

            late_allocator = allocate_direct_destination
    else:
        output_file = output_path / input_path.name if output_path else input_path

    def reassign_late_destination(occupied_destination: Path) -> Path:
        """Recover from harmless concurrent destination creation.

        Args:
            occupied_destination: Destination observed as occupied.

        Returns:
            Validated replacement destination.

        Raises:
            RenamePlanningError: If no safe replacement can be reserved.
            ValueError: If the allocator returns an invalid path.
        """
        nonlocal late_reassignments
        if late_allocator is None:
            raise RenamePlanningError(
                f"Rename destination became occupied and cannot be re-rolled: "
                f"{occupied_destination}"
            )
        if late_reassignments >= MAX_COLLISION_REROLLS:
            raise RenamePlanningError(
                "Rename destination kept changing on the active filesystem; "
                f"stopped after {MAX_COLLISION_REROLLS} late reassignments"
            )
        replacement = late_allocator(occupied_destination)
        expected_directory = output_path if output_path is not None else input_path.parent
        if not isinstance(replacement, Path) or not replacement.name:
            raise ValueError("rename destination allocator must return a pathlib.Path")
        if replacement.parent.absolute() != expected_directory.absolute():
            raise ValueError("replacement rename destination uses the wrong directory")
        if replacement.suffix != input_path.suffix:
            raise ValueError("replacement rename destination must preserve the source extension")
        if replacement.absolute() == occupied_destination.absolute():
            raise RenamePlanningError(
                f"Rename destination allocator returned the occupied path again: {replacement}"
            )
        late_reassignments += 1
        print(
            "ℹ️ Rename destination became occupied on an active filesystem: "
            f"{_format_path_with_host(occupied_destination, ctx=ctx)}; continuing with "
            f"{_format_path_with_host(replacement, ctx=ctx)}"
        )
        return replacement

    return _ScrubDestination(
        output_file=output_file,
        rename_stem=rename_stem,
        rename_requested=rename_requested,
        reassign_late_destination=reassign_late_destination,
    )


def _duplicate_policy_result(
    input_path: Path,
    output_file: Path,
    existing_digest: str,
    staged_digest: str,
    on_duplicate: str | None,
    ctx: ScrubContext,
) -> ScrubResult:
    """Resolve a verified existing destination into a terminal result.

    Args:
        input_path: Source JPEG being scrubbed.
        output_file: Intended destination that already exists.
        existing_digest: Audited digest of the existing destination.
        staged_digest: Audited digest of the freshly scrubbed bytes.
        on_duplicate: Active duplicate policy.
        ctx: Resolved runtime directories and display flags.

    Returns:
        Terminal duplicate or collision result.

    Raises:
        ValueError: If ``on_duplicate`` is unsupported.
    """
    if staged_digest == existing_digest:
        if on_duplicate == "fail":
            err_msg = (
                "Verified duplicate rejected by --on-duplicate fail; "
                "incoming original left untouched"
            )
            print(f"❌ {err_msg}: {_format_path_with_host(input_path, ctx=ctx)}")
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="duplicate_policy_rejected",
                error_message=err_msg,
            )
        if on_duplicate == "skip":
            print(
                "⏭️ Verified duplicate — existing output passed audit; "
                f"original untouched: {_format_path_with_host(input_path, ctx=ctx)}"
            )
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.DUPLICATE_HANDLED,
                reason_code="duplicate_unchanged",
            )
        if on_duplicate == "delete":
            print(
                "🗑️ Verified duplicate — deleting explicitly configured source: "
                f"{_format_path_with_host(input_path, ctx=ctx)}"
            )
            try:
                input_path.unlink()
            except OSError as exc:
                err_msg = f"Verified duplicate could not be deleted safely: {exc}"
                print(f"❌ {err_msg}")
                return ScrubResult(
                    input_path=input_path,
                    output_path=output_file,
                    kind=OutcomeKind.FAILED,
                    reason_code="duplicate_delete_failed",
                    error_message=err_msg,
                )
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.DUPLICATE_HANDLED,
                reason_code="duplicate_deleted",
            )
        if on_duplicate == "move":
            try:
                target = publication._archive_no_clobber(input_path, ctx.errors_dir)
            except (ArchiveError, ValueError) as exc:
                err_msg = f"Verified duplicate could not be moved safely: {exc}"
                print(f"❌ {err_msg}")
                return ScrubResult(
                    input_path=input_path,
                    output_path=output_file,
                    kind=OutcomeKind.FAILED,
                    reason_code="duplicate_move_failed",
                    error_message=err_msg,
                )
            print(
                "📦 Verified duplicate moved to: "
                f"{_format_path_with_host(target, ctx=ctx)}"
            )
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.DUPLICATE_HANDLED,
                reason_code="duplicate_moved",
                duplicate_path=target,
            )
        raise ValueError(f"Unsupported duplicate policy: {on_duplicate}")

    if on_duplicate == "move":
        try:
            target = publication._archive_no_clobber(input_path, ctx.errors_dir)
        except (ArchiveError, ValueError) as exc:
            err_msg = f"Collision source could not be moved safely: {exc}"
            print(f"❌ {err_msg}")
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="destination_collision",
                error_message=err_msg,
            )
        err_msg = (
            "Same filename has different content; incoming original moved "
            f"to {_format_path_with_host(target, ctx=ctx)}"
        )
        print(
            f"❌ Collision, not a duplicate: "
            f"{_format_path_with_host(output_file, ctx=ctx)}"
        )
        print(f"📦 {err_msg}")
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="destination_collision",
            error_message=err_msg,
            duplicate_path=target,
        )

    err_msg = "Same filename has different content; original left untouched"
    print(f"❌ Collision, not a duplicate: {_format_path_with_host(output_file, ctx=ctx)}")
    return ScrubResult(
        input_path=input_path,
        output_path=output_file,
        kind=OutcomeKind.FAILED,
        reason_code="destination_collision",
        error_message=err_msg,
    )


def _remove_original_after_scrub(
    input_path: Path,
    output_file: Path,
    in_place: bool,
    delete_original: bool,
    ctx: ScrubContext,
) -> ScrubResult | None:
    """Remove the original after a successful scrub when requested.

    Args:
        input_path: Source JPEG.
        output_file: Published scrubbed destination.
        in_place: Whether the scrub replaced the source in place.
        delete_original: Whether auto-mode original deletion was requested.
        ctx: Resolved runtime directories and display flags.

    Returns:
        Failure result when removal fails, otherwise ``None``.
    """
    if in_place and output_file.absolute() != input_path.absolute():
        try:
            input_path.unlink()
        except OSError as exc:
            err_msg = f"Scrub succeeded but renamed source removal failed: {exc}"
            print(f"❌ {err_msg}")
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="renamed_source_removal_failed",
                error_message=err_msg,
            )

    if delete_original and not in_place and input_path.exists():
        try:
            input_path.unlink()
        except OSError as exc:
            err_msg = f"Scrub succeeded but original deletion failed: {exc}"
            print(f"❌ {err_msg}")
            return ScrubResult(
                input_path=input_path,
                output_path=output_file,
                kind=OutcomeKind.FAILED,
                reason_code="source_deletion_failed",
                error_message=err_msg,
            )
        print(f"🗑️ Deleted original: {_format_path_with_host(input_path, ctx=ctx)}")

    return None


def _audit_existing_destination(
    output_file: Path,
    input_path: Path,
    paranoia: bool,
    copyright_text: str | None,
    comment_text: str | None,
    ctx: ScrubContext,
) -> str | ScrubResult:
    """Audit a pre-existing destination, returning its digest or a failure.

    Args:
        output_file: Destination that already exists.
        input_path: Source JPEG being scrubbed.
        paranoia: Whether the maximum-scrubbing policy is active.
        copyright_text: Requested copyright stamp, if any.
        comment_text: Requested comment stamp, if any.
        ctx: Resolved runtime directories and display flags.

    Returns:
        Audited digest, or a failure result when the destination is unsafe.
    """
    try:
        return _audit_scrubbed_output(
            output_file,
            paranoia,
            copyright_text,
            comment_text,
            ctx=ctx,
        )
    except (RuntimeError, ValueError) as exc:
        err_msg = f"Existing output failed privacy audit: {exc}"
        print(f"❌ {err_msg}: {_format_path_with_host(output_file, ctx=ctx)}")
        print(
            "🛡️ Incoming source left untouched: "
            f"{_format_path_with_host(input_path, ctx=ctx)}"
        )
        return ScrubResult(
            input_path=input_path,
            output_path=output_file,
            kind=OutcomeKind.FAILED,
            reason_code="existing_output_unsafe",
            error_message=err_msg,
        )


def _stage_scrubbed_output(
    input_path: Path,
    output_file: Path,
    existing_digest: str | None,
    in_place: bool,
    paranoia: bool,
    copyright_text: str | None,
    comment_text: str | None,
    on_duplicate: str | None,
    ctx: ScrubContext,
) -> Path | ScrubResult:
    """Scrub, audit, and stage one file, or return a duplicate decision.

    Args:
        input_path: Source JPEG.
        output_file: Intended final destination.
        existing_digest: Audited digest of a pre-existing destination.
        in_place: Whether the output replaces the source in place.
        paranoia: Whether the maximum-scrubbing policy is active.
        copyright_text: Requested copyright stamp, if any.
        comment_text: Requested comment stamp, if any.
        on_duplicate: Active duplicate policy.
        ctx: Resolved runtime directories and display flags.

    Returns:
        Owned destination-filesystem staging path, or a terminal duplicate
        result when the existing destination already matches.
    """
    operation_dir = _create_operation_dir()
    try:
        staged_output = operation_dir / f"scrubbed{input_path.suffix}"
        source_snapshot = _capture_source_snapshot(input_path)
        try:
            _do_scrub_pipeline(
                input_path,
                staged_output,
                paranoia=paranoia,
                copyright_text=copyright_text,
                comment_text=comment_text,
            )
        except OSError as exc:
            if exc.errno in {errno.ENOSPC, errno.EDQUOT}:
                raise TemporaryStorageError(
                    f"Private operation storage is full: {exc}"
                ) from exc
            raise
        _verify_source_unchanged(input_path, source_snapshot)
        staged_digest = _audit_scrubbed_output(
            staged_output,
            paranoia,
            copyright_text,
            comment_text,
            ctx=ctx,
        )
        if existing_digest is not None:
            try:
                current_digest = _sha256_file(output_file)
            except (OSError, ValueError) as exc:
                raise DestinationChangedError(
                    f"Existing destination became unavailable after audit: {exc}"
                ) from exc
            if current_digest != existing_digest:
                raise DestinationChangedError(
                    "Existing destination changed after it was audited"
                )
            return _duplicate_policy_result(
                input_path,
                output_file,
                existing_digest,
                staged_digest,
                on_duplicate,
                ctx=ctx,
            )
        destination_directory = input_path.parent if in_place else output_file.parent
        return _copy_audited_output_to_destination(
            staged_output,
            destination_directory,
            staged_digest,
        )
    finally:
        _remove_operation_dir(operation_dir)


def _publish_staged_output(
    publish_temp: Path,
    output_file: Path,
    input_path: Path,
    in_place: bool,
    rename_requested: bool,
    rename_stem: str | None,
    reassign_late_destination: Callable[[Path], Path],
) -> tuple[Path, str | None]:
    """Publish a staged output, reassigning a late-collision destination.

    Args:
        publish_temp: Owned staging file on the destination filesystem.
        output_file: Intended final destination.
        input_path: Source JPEG.
        in_place: Whether the output replaces the source in place.
        rename_requested: Whether late destination reassignment is allowed.
        rename_stem: Current rename stem, updated after reassignment.
        reassign_late_destination: Late-collision destination provider.

    Returns:
        Final destination and rename stem after any late reassignment.

    Raises:
        FileExistsError: If a non-rename destination appeared concurrently.
    """
    if (in_place and output_file.absolute() != input_path.absolute()) or not in_place:
        while True:
            try:
                publication._publish_no_clobber(publish_temp, output_file)
                return output_file, rename_stem
            except FileExistsError:
                if not rename_requested:
                    raise
                output_file = reassign_late_destination(output_file)
                rename_stem = output_file.stem
    os.replace(publish_temp, input_path)
    publication._fsync_directory(input_path.parent)
    return output_file, rename_stem


