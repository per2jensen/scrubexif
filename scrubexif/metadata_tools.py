# SPDX-License-Identifier: GPL-3.0-or-later
"""ExifTool/jpegtran helpers for the scrub pipeline."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType

from .jpeg_audit import audit_jpeg, canonicalize_jfif_app0
from .outcomes import ProcessingPhase
from .subprocess_tools import (
    ToolMissingError,
    ToolTerminatedError,
    ToolTimeoutError,
    tool_timeout,
)
from .summary import _abort_run

log = logging.getLogger("scrubexif")

# ----------------------------
# EXIF config
# ----------------------------

# Camera tags to extract from the source JPEG and restore after stripping.
# ImageSize is a composite tag derived from the JPEG SOF segment, which
# jpegtran preserves intact — no need to round-trip it through EXIF.
TAGS_TO_EXTRACT: tuple[str, ...] = (
    "ExposureTime",
    "FNumber",
    "FocalLength",
    "ISO",
    "Orientation",
)

# Conservative limits (UTF-8 bytes) to avoid bloated EXIF/XMP segments.
MAX_COPYRIGHT_BYTES = 1024
MAX_COMMENT_BYTES = 4096


def _truncate_utf8(label: str, value: str, max_bytes: int) -> str:
    """
    Truncate a string to at most max_bytes UTF-8 bytes.

    Args:
        label: Human-readable name used in the warning log message.
        value: String to truncate.
        max_bytes: Maximum byte length of the result.

    Returns:
        The original string if it fits, otherwise a valid UTF-8 truncation.
    """
    data = value.encode("utf-8")
    if len(data) <= max_bytes:
        return value
    log.warning(
        "%s too long (%d bytes); truncating to %d bytes.",
        label,
        len(data),
        max_bytes,
    )
    truncated = data[:max_bytes]
    # Trim to a valid UTF-8 boundary.
    while truncated and (truncated[-1] & 0xC0) == 0x80:
        truncated = truncated[:-1]
    return truncated.decode("utf-8", errors="ignore")


def build_stamp_args(copyright_text: str | None,
                     comment_text: str | None) -> list[str]:
    """
    Build exiftool arguments to stamp copyright and/or comment into a JPEG.

    Args:
        copyright_text: Copyright notice, or None to skip.
        comment_text: Comment string, or None to skip.

    Returns:
        List of exiftool tag-assignment arguments.
    """
    args: list[str] = []
    if copyright_text is not None:
        value = _truncate_utf8("Copyright notice", copyright_text, MAX_COPYRIGHT_BYTES)
        args.append(f"-EXIF:Copyright={value}")
        args.append(f"-XMP-dc:Rights={value}")
    if comment_text is not None:
        value = _truncate_utf8("Comment", comment_text, MAX_COMMENT_BYTES)
        args.append(f"-EXIF:UserComment={value}")
        args.append(f"-XMP-dc:Description={value}")
    return args


# ----------------------------
# jpegtran-based pipeline
# ----------------------------

def check_jpegtran() -> None:
    """Verify that jpegtran is available on PATH.

    Returns:
        None.

    Raises:
        ControlledRunExit: If jpegtran is unavailable.
    """
    if not shutil.which("jpegtran"):
        _abort_run(
            "jpegtran_missing",
            ProcessingPhase.PREFLIGHT,
            "jpegtran not found on PATH. Install libjpeg-turbo-progs "
            "(Debian/Ubuntu) or equivalent.",
        )


def check_exiftool() -> None:
    """Verify that exiftool is available on PATH.

    Returns:
        None.

    Raises:
        ControlledRunExit: If exiftool is unavailable.
    """
    if not shutil.which("exiftool"):
        _abort_run(
            "exiftool_missing",
            ProcessingPhase.PREFLIGHT,
            "exiftool not found on PATH. Install libimage-exiftool-perl "
            "(Debian/Ubuntu) or equivalent.",
        )


def extract_wanted_tags(
    input_path: Path,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, object]:
    """
    Extract the whitelist of EXIF tag values from a JPEG.

    Uses exiftool with -n to obtain raw numeric values suitable for
    round-tripping back into a clean JPEG via explicit tag assignments.
    Tags absent from the source are silently omitted from the result.

    Args:
        input_path: Path to the source JPEG.
        runner: Optional subprocess runner, defaulting to ``subprocess.run``.

    Returns:
        Dict mapping tag name to raw value (str, int, or float).

    Raises:
        RuntimeError: If exiftool exits non-zero.
    """
    tag_args = [f"-{tag}" for tag in TAGS_TO_EXTRACT]
    cmd = ["exiftool", "-j", "-n"] + tag_args + [str(input_path.absolute())]
    process_runner = runner if runner is not None else subprocess.run
    try:
        if runner is None:
            result = process_runner(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=tool_timeout(),
            )
        else:
            result = process_runner(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
    except subprocess.TimeoutExpired as exc:
        raise ToolTimeoutError(
            f"exiftool tag extraction timed out after {exc.timeout:g}s"
        ) from exc
    except FileNotFoundError as exc:
        raise ToolMissingError("exiftool") from exc
    if result.returncode < 0:
        raise ToolTerminatedError(
            f"exiftool tag extraction was terminated by signal {-result.returncode}"
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"exiftool tag extraction failed: {result.stderr.strip()}"
        )
    if result.stderr.strip():
        raise RuntimeError(
            f"exiftool tag extraction emitted a warning: {result.stderr.strip()}"
        )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("exiftool tag extraction returned invalid JSON") from exc
    if not data:
        return {}
    if len(data) != 1 or not isinstance(data[0], dict):
        raise RuntimeError("exiftool tag extraction returned an unexpected JSON structure")

    requested_tags = set(TAGS_TO_EXTRACT)
    extracted = {k: v for k, v in data[0].items() if k != "SourceFile"}
    unexpected_tags = sorted(set(extracted) - requested_tags)
    if unexpected_tags:
        raise RuntimeError(
            "exiftool tag extraction returned unexpected keys: "
            + ", ".join(unexpected_tags)
        )
    for tag, value in extracted.items():
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise RuntimeError(
                f"exiftool tag extraction returned an invalid value for {tag}: "
                f"{type(value).__name__}"
            )
    return extracted


def extract_icc_profile(input_path: Path, icc_path: Path) -> bool:
    """
    Extract the ICC colour profile from a JPEG to a binary file.

    Args:
        input_path: Source JPEG.
        icc_path: Destination path for the raw ICC profile bytes.

    Returns:
        True if an ICC profile was found and written; False if none present.

    Raises:
        RuntimeError: If exiftool fails or the output file cannot be written.
    """
    cmd = ["exiftool", "-b", "-ICC_Profile", str(input_path.absolute())]
    try:
        with open(icc_path, "wb") as f:
            result = subprocess.run(
                cmd, stdout=f, stderr=subprocess.PIPE, timeout=tool_timeout()
            )
    except subprocess.TimeoutExpired as exc:
        icc_path.unlink(missing_ok=True)
        raise ToolTimeoutError(
            f"exiftool ICC extraction timed out after {exc.timeout:g}s"
        ) from exc
    except FileNotFoundError as exc:
        icc_path.unlink(missing_ok=True)
        raise ToolMissingError("exiftool") from exc
    except OSError as e:
        raise RuntimeError(
            f"Failed to write ICC profile to {icc_path}: {e}"
        ) from e
    if result.returncode < 0:
        icc_path.unlink(missing_ok=True)
        raise ToolTerminatedError(
            f"exiftool ICC extraction was terminated by signal {-result.returncode}"
        )
    if result.returncode != 0:
        icc_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"exiftool ICC extraction failed: "
            f"{result.stderr.decode(errors='replace').strip()}"
        )
    if result.stderr.strip():
        icc_path.unlink(missing_ok=True)
        raise RuntimeError(
            "exiftool ICC extraction emitted a warning: "
            f"{result.stderr.decode(errors='replace').strip()}"
        )
    if not icc_path.exists() or icc_path.stat().st_size == 0:
        icc_path.unlink(missing_ok=True)
        return False
    return True


_ORIENTATION_TRANSFORMS: Mapping[int, tuple[str, ...]] = MappingProxyType({
    1: (),
    2: ("-flip", "horizontal"),
    3: ("-rotate", "180"),
    4: ("-flip", "vertical"),
    5: ("-transpose",),
    6: ("-rotate", "90"),
    7: ("-transverse",),
    8: ("-rotate", "270"),
})


def orientation_transform(input_path: Path) -> tuple[str, ...]:
    """Return jpegtran arguments that normalize the stored EXIF orientation.

    Paranoia scrubbing removes the EXIF ``Orientation`` tag while leaving the
    pixel data untouched, which would rotate the photo in viewers that rely on
    that tag. Applying the matching lossless transform first keeps the visible
    image upright after the tag is gone.

    Args:
        input_path: Source JPEG to inspect.

    Returns:
        jpegtran transform arguments, or an empty tuple when the source is
        already oriented normally or its orientation cannot be determined.
    """
    try:
        audit = audit_jpeg(input_path)
        values = audit.approved_tag_values().get("Orientation")
    except (OSError, ValueError):
        return ()
    if not values:
        return ()
    try:
        orientation = int(values[0])
    except (TypeError, ValueError):
        return ()
    return _ORIENTATION_TRANSFORMS.get(orientation, ())


def run_jpegtran(
    input_path: Path,
    output_path: Path,
    strict: bool = False,
    transform: tuple[str, ...] = (),
) -> None:
    """Discard copyable JPEG metadata with a lossless jpegtran transform.

    ``jpegtran -copy none`` discards input APP and COM metadata, while the
    encoder may retain or generate structural markers such as JFIF APP0.
    Optional lossless transforms (``-rotate``, ``-flip``, ``-transpose``,
    ``-transverse``) are applied to the pixel data before metadata is dropped.

    Args:
        input_path: Source JPEG (not modified).
        output_path: Destination path for the stripped JPEG.
        strict: Whether libjpeg warnings must abort processing immediately.
        transform: Optional jpegtran transform arguments.

    Raises:
        ValueError: If an argument has an invalid type or path.
        RuntimeError: If jpegtran exits non-zero or produces no output.
    """
    if not isinstance(input_path, Path) or not input_path.is_file():
        raise ValueError("input_path must be an existing regular file")
    if not isinstance(output_path, Path):
        raise ValueError("output_path must be a pathlib.Path")
    if not isinstance(strict, bool):
        raise ValueError("strict must be a boolean")
    if not isinstance(transform, tuple) or any(
        not isinstance(argument, str) for argument in transform
    ):
        raise ValueError("transform must be a tuple of jpegtran arguments")

    cmd = [
        "jpegtran",
    ]
    if strict:
        cmd.append("-strict")
    cmd.extend(transform)
    cmd.extend([
        "-copy", "none",
        "-outfile", str(output_path.absolute()),
        str(input_path.absolute()),
    ])
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=tool_timeout()
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolTimeoutError(
            f"jpegtran timed out after {exc.timeout:g}s"
        ) from exc
    except FileNotFoundError as exc:
        raise ToolMissingError("jpegtran") from exc
    except OSError as exc:
        raise RuntimeError(f"Failed to run jpegtran: {exc}") from exc
    if result.returncode < 0:
        raise ToolTerminatedError(
            f"jpegtran was terminated by signal {-result.returncode}"
        )
    if result.returncode != 0:
        raise RuntimeError(
            f"jpegtran failed: {result.stderr.strip() or 'unknown error'}"
        )
    if strict and result.stderr.strip():
        raise RuntimeError(
            f"jpegtran emitted output in strict mode: {result.stderr.strip()}"
        )
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError("jpegtran produced no output file")


def _canonicalize_paranoia_output(output_path: Path) -> None:
    """Atomically replace an output JPEG's JFIF data with the canonical header.

    Args:
        output_path: Existing private staging JPEG produced by jpegtran.

    Returns:
        None.

    Raises:
        ValueError: If output_path is invalid.
        RuntimeError: If the JPEG cannot be canonicalized or replaced safely.
    """
    if not isinstance(output_path, Path) or not output_path.is_file():
        raise ValueError("output_path must be an existing regular file")

    temporary_path: Path | None = None
    descriptor: int | None = None
    try:
        canonical_bytes = canonicalize_jfif_app0(output_path.read_bytes())
        descriptor, raw_path = tempfile.mkstemp(
            dir=output_path.parent,
            prefix=".scrubexif_jfif_",
            suffix=output_path.suffix,
        )
        temporary_path = Path(raw_path)
        with os.fdopen(descriptor, "wb") as temporary_file:
            descriptor = None
            temporary_file.write(canonical_bytes)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, output_path)
        temporary_path = None
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"Failed to canonicalize paranoia JFIF header: {exc}"
        ) from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def build_tag_writeback_cmd(
    output_path: Path,
    tags: dict[str, object],
    icc_path: Path | None,
    copyright_text: str | None,
    comment_text: str | None,
) -> list[str]:
    """
    Build an exiftool command to write back preserved tags and ICC profile.

    The command modifies the file at output_path in-place using
    -overwrite_original.

    Args:
        output_path: JPEG to write into.
        tags: Dict of tag name to raw value as returned by extract_wanted_tags.
        icc_path: Path to a raw ICC profile binary, or None to skip.
        copyright_text: Optional copyright string to stamp.
        comment_text: Optional comment string to stamp.

    Returns:
        argv list ready for subprocess.run.
    """
    # -n: write raw numeric values; without it exiftool mis-applies inverse
    # print-conversion on integer tags (e.g. Orientation=1 stores as 3).
    cmd = ["exiftool", "-overwrite_original", "-P", "-n"]
    if icc_path is not None:
        cmd.append(f"-icc_profile<={icc_path.absolute()}")
    for tag, value in tags.items():
        if value is None:
            continue
        cmd.append(f"-EXIF:{tag}={value}")
    cmd += build_stamp_args(copyright_text, comment_text)
    cmd.append(str(output_path.absolute()))
    return cmd


