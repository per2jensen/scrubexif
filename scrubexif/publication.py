# SPDX-License-Identifier: GPL-3.0-or-later
"""Atomic no-clobber publication and archival of outputs."""

import logging
import os
import secrets
import shutil
import tempfile
from pathlib import Path

from .digest import sha256_file
from .rename_planner import (
    MAX_COLLISION_REROLLS,
)

log = logging.getLogger("scrubexif")


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync a directory after a committed entry change.

    Syncing the directory makes a completed link or replace durable across
    power loss. It is best-effort because a few filesystems do not support
    directory fsync; the atomic publication itself is already committed and
    the safety invariant is unaffected by a failed durability sync.

    Args:
        directory: Directory whose entry just changed.
    """
    try:
        descriptor = os.open(
            directory,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
        )
    except OSError as exc:
        log.warning("Could not open directory %s for fsync: %s", directory, exc)
        return
    try:
        os.fsync(descriptor)
    except OSError as exc:
        log.warning("Directory fsync failed for %s: %s", directory, exc)
    finally:
        os.close(descriptor)


class PublicationCleanupError(RuntimeError):
    """Indicate that publication committed but temporary-file cleanup failed.

    Args:
        destination: Final destination that already contains audited bytes.
        message: Human-readable cleanup context.
    """

    def __init__(self, destination: Path, message: str) -> None:
        """Initialize the error with its published destination.

        Args:
            destination: Final destination containing the committed output.
            message: Human-readable cleanup context.
        """
        if not isinstance(destination, Path) or not destination.name:
            raise ValueError("destination must be a pathlib.Path with a filename")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string")
        self.destination = destination
        super().__init__(message)


def _publish_no_clobber(temp_output: Path, destination: Path) -> None:
    """Atomically publish a temporary file without replacing a destination.

    The temporary output is always created in the destination directory, so a
    hard link provides an atomic no-overwrite operation on the same filesystem.

    Args:
        temp_output: Completed temporary scrub output.
        destination: Final destination that must not already exist.

    Returns:
        None.

    Raises:
        FileExistsError: If the destination is already occupied.
        OSError: If publication fails before the destination is committed.
        PublicationCleanupError: If publication succeeded but temporary-file
            cleanup failed.
        ValueError: If paths are invalid or reside in different directories.
    """
    if not isinstance(temp_output, Path) or not temp_output.is_file():
        raise ValueError("temp_output must be an existing file")
    if not isinstance(destination, Path) or not destination.name:
        raise ValueError("destination must be a pathlib.Path with a filename")
    if temp_output.parent.absolute() != destination.parent.absolute():
        raise ValueError("temp_output and destination must share a directory")
    os.link(temp_output, destination, follow_symlinks=False)
    _fsync_directory(destination.parent)
    try:
        temp_output.unlink()
    except OSError as exc:
        raise PublicationCleanupError(
            destination,
            f"Published {destination} but could not remove temporary output "
            f"{temp_output}: {exc}",
        ) from exc


class ArchiveError(RuntimeError):
    """Raised when an original cannot be archived without data loss.

    Args:
        message: Human-readable archival failure.
    """


def _archive_collision_candidate(source_path: Path, destination_directory: Path) -> Path:
    """Generate a recognisable, bounded archive name after a collision.

    Args:
        source_path: Original source whose extension is preserved.
        destination_directory: Directory that will contain the archive.

    Returns:
        Randomly suffixed candidate path that fits the filesystem name limit.

    Raises:
        ArchiveError: If the filesystem limit cannot retain any original stem.
    """
    token = secrets.token_hex(4)
    candidate_name = f"{source_path.stem}_{token}{source_path.suffix}"
    try:
        name_max = os.pathconf(destination_directory, "PC_NAME_MAX")
    except (OSError, ValueError):
        name_max = 255
    if len(os.fsencode(candidate_name)) <= name_max:
        return destination_directory / candidate_name

    suffix_with_token = f"_{token}{source_path.suffix}"
    stem_budget = name_max - len(os.fsencode(suffix_with_token))
    if stem_budget <= 0:
        raise ArchiveError(
            f"Filesystem filename limit cannot fit an archive hash and extension: "
            f"{destination_directory}"
        )

    truncated_stem: list[str] = []
    used_bytes = 0
    for character in source_path.stem:
        character_bytes = len(os.fsencode(character))
        if used_bytes + character_bytes > stem_budget:
            break
        truncated_stem.append(character)
        used_bytes += character_bytes
    if not truncated_stem:
        raise ArchiveError(
            f"Filesystem filename limit cannot retain the original archive name: "
            f"{source_path.name}"
        )

    candidate_name = f"{''.join(truncated_stem)}{suffix_with_token}"
    return destination_directory / candidate_name


def _archive_no_clobber(
    source_path: Path,
    destination_directory: Path,
    max_rerolls: int = MAX_COLLISION_REROLLS,
) -> Path:
    """Copy an original into an archive without replacing any destination.

    A temporary copy is created on the destination filesystem so publication
    remains atomic even when source and archive are separate bind mounts. The
    source is removed only after the archive entry is safely published.

    Args:
        source_path: Existing non-symlink file to archive.
        destination_directory: Existing archive directory.
        max_rerolls: Random filename attempts after the original name collides.

    Returns:
        Published archive path.

    Raises:
        ValueError: If an argument is invalid.
        ArchiveError: If copying, publication, or source removal fails.
    """
    if not isinstance(source_path, Path) or not source_path.name:
        raise ValueError("source_path must be a pathlib.Path with a filename")
    if source_path.is_symlink() or not source_path.is_file():
        raise ArchiveError(f"Archive source is missing or not a regular file: {source_path}")
    if not isinstance(destination_directory, Path):
        raise ValueError("destination_directory must be a pathlib.Path")
    if destination_directory.is_symlink() or not destination_directory.is_dir():
        raise ArchiveError(
            f"Archive destination is missing, not a directory, or a symlink: "
            f"{destination_directory}"
        )
    if not isinstance(max_rerolls, int) or isinstance(max_rerolls, bool) or max_rerolls < 0:
        raise ValueError("max_rerolls must be a non-negative integer")

    descriptor: int | None = None
    temporary_path: Path | None = None
    published_path: Path | None = None
    try:
        descriptor, raw_temporary_path = tempfile.mkstemp(
            dir=destination_directory,
            prefix=".scrubexif_archive_",
            suffix=source_path.suffix,
        )
        os.close(descriptor)
        descriptor = None
        temporary_path = Path(raw_temporary_path)
        archive_temp = temporary_path
        shutil.copy2(source_path, archive_temp, follow_symlinks=False)
        with archive_temp.open("rb") as temporary_file:
            os.fsync(temporary_file.fileno())
        if sha256_file(source_path) != sha256_file(archive_temp):
            raise ArchiveError(
                f"Archive copy digest mismatch for {source_path}; retaining source"
            )

        for attempt in range(max_rerolls + 1):
            candidate = (
                destination_directory / source_path.name
                if attempt == 0
                else _archive_collision_candidate(source_path, destination_directory)
            )
            try:
                _publish_no_clobber(archive_temp, candidate)
                temporary_path = None
                published_path = candidate
                break
            except FileExistsError:
                continue
            except PublicationCleanupError as exc:
                raise ArchiveError(
                    f"Archived {source_path} to {exc.destination}, but could not "
                    f"remove the temporary archive entry: {exc}"
                ) from exc

        if published_path is None:
            raise ArchiveError(
                f"Could not reserve an archive name after {max_rerolls} random re-rolls "
                f"for {source_path}"
            )

        try:
            source_path.unlink()
        except OSError as exc:
            raise ArchiveError(
                f"Archived {source_path} to {published_path}, but could not remove "
                f"the source: {exc}"
            ) from exc
        return published_path
    except ArchiveError:
        raise
    except (OSError, shutil.Error) as exc:
        raise ArchiveError(f"Failed to archive {source_path}: {exc}") from exc
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError as exc:
                log.warning("Failed to close archive temporary descriptor: %s", exc)
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning(
                    "Failed to remove archive temporary file %s: %s",
                    temporary_path,
                    exc,
                )


# Scrub operations

