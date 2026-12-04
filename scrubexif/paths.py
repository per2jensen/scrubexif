# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-path resolution, display formatting, and safety checks."""

import logging
import os
import tempfile
from pathlib import Path

from .context import (
    ScrubContext,
    default_context,
)
from .outcomes import (
    ProcessingPhase,
)
from .summary import (
    _abort_run,
)

log = logging.getLogger("scrubexif")


def _unescape_mountinfo(value: str) -> str:
    return (
        value.replace(r"\040", " ")
        .replace(r"\011", "\t")
        .replace(r"\012", "\n")
        .replace(r"\134", "\\")
    )


def _resolve_mount_source_from_text(
    mountinfo_text: str,
    path: Path,
) -> str | None:
    """Resolve a bind-mount source from parsed mountinfo text.

    Args:
        mountinfo_text: Complete ``/proc/self/mountinfo`` content.
        path: Mount point whose source path is requested.

    Returns:
        Source path, or None when no usable entry matches.

    Raises:
        ValueError: If an argument has the wrong type.
    """
    if not isinstance(mountinfo_text, str):
        raise ValueError("mountinfo_text must be a string")
    if not isinstance(path, Path):
        raise ValueError("path must be a pathlib.Path")

    for line in mountinfo_text.splitlines():
        if " - " not in line:
            continue
        pre, post = line.rstrip("\n").split(" - ", 1)
        pre_fields = pre.split()
        if len(pre_fields) < 5:
            continue
        root = _unescape_mountinfo(pre_fields[3])
        mount_point = _unescape_mountinfo(pre_fields[4])
        if mount_point != str(path):
            continue
        if root.startswith("/"):
            return root
        post_fields = post.split()
        if len(post_fields) >= 2 and post_fields[1].startswith("/"):
            return _unescape_mountinfo(post_fields[1])
    return None


def _resolve_mount_source(
    path: Path,
    mountinfo_path: Path = Path("/proc/self/mountinfo"),
) -> str | None:
    """Best-effort resolve a bind-mount source path for a mount point.

    Args:
        path: Mount point whose source path is requested.
        mountinfo_path: Path to the mountinfo file to read.

    Returns:
        Source path, or None if mountinfo is unavailable or unhelpful.
    """
    try:
        with open(mountinfo_path, encoding="utf-8") as mountinfo_file:
            return _resolve_mount_source_from_text(mountinfo_file.read(), path)
    except OSError:
        return None




def _resolve_own_host_path(path: Path, ctx: ScrubContext | None = None) -> str:
    """Resolve *path* to its host source via its own mount entry.

    Falls back to str(path) if no mount entry exists for the path.
    """
    if ctx is None:
        ctx = default_context()
    own_host = _resolve_mount_source(path)
    if own_host:
        if ctx.show_container_paths:
            return f"{path} (host: {own_host})"
        return own_host
    return str(path)


def _format_path_with_host(path: Path, ctx: ScrubContext | None = None) -> str:
    """Return the host-side representation of *path* for display."""
    if ctx is None:
        ctx = default_context()
    host_root = _resolve_mount_source(ctx.photos_root)
    if not host_root:
        return _resolve_own_host_path(path, ctx=ctx)
    try:
        rel = path.relative_to(ctx.photos_root)
    except ValueError:
        return _resolve_own_host_path(path, ctx=ctx)
    host_path = Path(host_root) / rel
    if ctx.show_container_paths:
        return f"{path} (host: {host_path})"
    return str(host_path)


def _format_relative_path_with_host(path: Path, ctx: ScrubContext | None = None) -> str:
    """Like _format_path_with_host but shows the relative container path."""
    if ctx is None:
        ctx = default_context()
    host_root = _resolve_mount_source(ctx.photos_root)
    if not host_root:
        return _resolve_own_host_path(path, ctx=ctx)
    try:
        rel = path.relative_to(ctx.photos_root)
    except ValueError:
        return _resolve_own_host_path(path, ctx=ctx)
    host_path = Path(host_root) / rel
    if ctx.show_container_paths:
        return f"{rel} (host: {host_path})"
    return str(host_path)


# Logger

FORBIDDEN_OUTPUT_ROOTS = (
    Path("/usr"),
    Path("/var"),
    Path("/boot"),
    Path("/dev"),
    Path("/etc"),
    Path("/root"),
    Path("/lib"),
    Path("/lib32"),
    Path("/lib64"),
    Path("/libx32"),
    Path("/libexec"),
)


def _is_path_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _is_forbidden_output_create_path(path: Path) -> bool:
    resolved = path.resolve(strict=False)
    return any(_is_path_within(resolved, root) for root in FORBIDDEN_OUTPUT_ROOTS)


def resolve_output_dir(raw: Path, ctx: ScrubContext | None = None) -> Path:
    """Resolve and validate a requested output directory.

    Args:
        raw: Absolute output path or path relative to the photos root.

    Returns:
        Validated absolute or explicitly supplied output path.

    Raises:
        ControlledRunExit: If the path escapes the allowed root, is unsafe, or
            conflicts with an existing non-directory entry.
    """
    if ctx is None:
        ctx = default_context()
    if raw.is_absolute():
        candidate = raw
    else:
        candidate = (ctx.photos_root / raw).resolve(strict=False)
        try:
            candidate.relative_to(ctx.photos_root)
        except ValueError:
            _abort_run(
                "output_path_escape",
                ProcessingPhase.PREFLIGHT,
                f"Output path escapes allowed root {ctx.photos_root}: {raw}",
                input_path=candidate,
            )

    if candidate.is_symlink():
        _abort_run(
            "output_path_symlink",
            ProcessingPhase.PREFLIGHT,
            f"Output directory is a symlink (not allowed): {candidate}",
            input_path=candidate,
        )
    if candidate.exists() and not candidate.is_dir():
        _abort_run(
            "output_path_not_directory",
            ProcessingPhase.PREFLIGHT,
            f"Output path is not a directory: {candidate}",
            input_path=candidate,
        )
    if not candidate.exists() and _is_forbidden_output_create_path(candidate):
        _abort_run(
            "forbidden_output_path",
            ProcessingPhase.PREFLIGHT,
            f"Refusing to create output directory under system path: {candidate}",
            input_path=candidate,
        )

    return candidate


def check_dir_safety(path: Path, label: str, ctx: ScrubContext | None = None) -> None:
    """Validate that a required directory is safe and writable.

    Args:
        path: Directory to validate.
        label: Human-readable directory role for diagnostics.

    Returns:
        None.

    Raises:
        ControlledRunExit: If the path is missing, unsafe, or not writable.
    """
    if ctx is None:
        ctx = default_context()
    display_path = _format_path_with_host(path, ctx=ctx)
    if not path.exists():
        _abort_run(
            "required_directory_missing",
            ProcessingPhase.PREFLIGHT,
            f"{label} directory does not exist: {display_path}",
            input_path=path,
        )
    if not path.is_dir():
        _abort_run(
            "required_path_not_directory",
            ProcessingPhase.PREFLIGHT,
            f"{label} path is not a directory: {display_path}",
            input_path=path,
        )
    if path.is_symlink():
        _abort_run(
            "required_directory_symlink",
            ProcessingPhase.PREFLIGHT,
            f"{label} is a symbolic link (not allowed): {display_path}",
            input_path=path,
        )
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path,
            prefix=".scrubexif_write_test_",
            delete=True,
        ) as test_file:
            test_file.write("test")
            test_file.flush()
    except OSError as exc:
        log.error("Directory write probe failed for %s: %s", path, exc)
        _abort_run(
            "required_directory_not_writable",
            ProcessingPhase.PREFLIGHT,
            f"{label} directory is not writable: {display_path}",
            input_path=path,
        )


def _dirs_same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except FileNotFoundError:
        return False
    except OSError:
        try:
            return a.resolve() == b.resolve()
        except Exception:
            return False


def guard_auto_mode_dirs(on_duplicate: str, ctx: ScrubContext | None = None) -> None:
    """Reject auto-mode directories that resolve to the same location.

    Args:
        on_duplicate: Active duplicate policy.

    Returns:
        None.

    Raises:
        ControlledRunExit: If directories required to be distinct overlap.
    """
    if ctx is None:
        ctx = default_context()
    pairs = [
        (ctx.input_dir, "input", ctx.output_dir, "output"),
        (ctx.input_dir, "input", ctx.processed_dir, "processed"),
        (ctx.output_dir, "output", ctx.processed_dir, "processed"),
    ]
    if on_duplicate == "move":
        pairs.extend([
            (ctx.errors_dir, "errors", ctx.input_dir, "input"),
            (ctx.errors_dir, "errors", ctx.output_dir, "output"),
            (ctx.errors_dir, "errors", ctx.processed_dir, "processed"),
        ])

    for left, left_label, right, right_label in pairs:
        if _dirs_same(left, right):
            left_path = _format_path_with_host(left, ctx=ctx)
            right_path = _format_path_with_host(right, ctx=ctx)
            _abort_run(
                "auto_directory_overlap",
                ProcessingPhase.PREFLIGHT,
                f"Auto mode requires distinct directories; {left_label} and "
                f"{right_label} resolve to the same path "
                f"({left_path} == {right_path}).",
                input_path=left,
            )


def resolve_cli_path(raw: Path, ctx: ScrubContext | None = None) -> Path:
    """
    Convert user-supplied CLI paths into absolute paths under /photos.
    Reject anything that escapes the allowed root to avoid clobbering arbitrary files.
    """
    if ctx is None:
        ctx = default_context()
    candidate = raw if raw.is_absolute() else ctx.photos_root / raw
    if candidate.is_symlink():
        _abort_run(
            "input_path_symlink",
            ProcessingPhase.PREFLIGHT,
            f"Symlinks are not allowed: {candidate}",
            input_path=candidate,
        )
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError:
        _abort_run(
            "input_path_missing",
            ProcessingPhase.PREFLIGHT,
            f"Path does not exist: {candidate}",
            input_path=candidate,
        )
    except OSError as e:
        _abort_run(
            "input_path_resolution_failed",
            ProcessingPhase.PREFLIGHT,
            f"Failed to resolve path {raw}: {e}",
            input_path=candidate,
        )

    try:
        resolved.relative_to(ctx.photos_root)
    except ValueError:
        _abort_run(
            "input_path_escape",
            ProcessingPhase.PREFLIGHT,
            f"Path escapes allowed root {ctx.photos_root}: {raw}",
            input_path=resolved,
        )
    return resolved


