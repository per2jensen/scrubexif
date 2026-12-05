# SPDX-License-Identifier: GPL-3.0-or-later
"""Parse and normalize ExifTool extraction output.

This module is the home for ExifTool output idiosyncrasies, so new camera
quirks have one obvious place to be handled and tested without touching the
scrub pipeline or the independent policy audit.
"""

from __future__ import annotations

import json


def normalize_extracted_value(value: object) -> object:
    """Collapse a multi-value ExifTool string to its leading token.

    ExifTool's JSON output renders some multi-valued numeric tags as a single
    space-separated string (for example a padded ISO entry ``"125 0 0"``).
    For the allowlisted tags scrubexif preserves, only the first token is the
    meaningful value.

    Args:
        value: Raw extracted tag value.

    Returns:
        The value itself, or its first whitespace-separated token when it is a
        multi-token string.
    """
    if isinstance(value, str):
        parts = value.split()
        if len(parts) > 1:
            return parts[0]
    return value


def stderr_is_minor_only(stderr_text: str) -> bool:
    """Return True when every non-empty stderr line is an ExifTool minor warning.

    ExifTool prefixes non-fatal diagnostics with ``[minor]``. Anything else on
    stderr must fail closed.

    Args:
        stderr_text: Decoded stderr from an ExifTool invocation.

    Returns:
        True when stderr is empty or contains only minor warnings.
    """
    return all(
        "[minor]" in line.lower()
        for line in stderr_text.splitlines()
        if line.strip()
    )


def parse_extracted_tags(
    stdout: str,
    requested_tags: set[str],
) -> dict[str, object]:
    """Parse, validate, and normalize one ExifTool ``-j`` JSON record.

    Args:
        stdout: ExifTool ``-j`` JSON output text.
        requested_tags: Allowlisted tag names.

    Returns:
        Normalized extracted tag values keyed by tag name.

    Raises:
        RuntimeError: If the JSON is malformed, contains unexpected keys, or a
            value is not a plain number or string.
    """
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("exiftool tag extraction returned invalid JSON") from exc
    if not data:
        return {}
    if len(data) != 1 or not isinstance(data[0], dict):
        raise RuntimeError(
            "exiftool tag extraction returned an unexpected JSON structure"
        )

    extracted = {key: value for key, value in data[0].items() if key != "SourceFile"}
    unexpected_tags = sorted(set(extracted) - requested_tags)
    if unexpected_tags:
        raise RuntimeError(
            "exiftool tag extraction returned unexpected keys: "
            + ", ".join(unexpected_tags)
        )

    normalized: dict[str, object] = {}
    for tag, value in extracted.items():
        value = normalize_extracted_value(value)
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise RuntimeError(
                f"exiftool tag extraction returned an invalid value for {tag}: "
                f"{type(value).__name__}"
            )
        normalized[tag] = value
    return normalized
