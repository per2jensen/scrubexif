# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded subprocess helpers for external scrub tools."""

from __future__ import annotations

import logging
import math
import os
from typing import Final

log = logging.getLogger("scrubexif")

# Generous default so slow first runs and remote filesystems are not cut off,
# while still guaranteeing a hung tool cannot block a batch indefinitely.
DEFAULT_TOOL_TIMEOUT_SECONDS: Final[float] = 120.0
TOOL_TIMEOUT_ENV: Final[str] = "SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS"


class ToolTimeoutError(RuntimeError):
    """An external tool exceeded its configured wall-clock budget."""


class ToolTerminatedError(RuntimeError):
    """An external tool was terminated by a signal."""


class ToolMissingError(RuntimeError):
    """An external tool is not available on PATH."""


def tool_timeout() -> float | None:
    """Return the configured subprocess timeout, or None to disable it.

    The value comes from ``SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS``. A missing or
    unparseable value falls back to the default; a value less than or equal to
    zero disables the timeout.

    Returns:
        Positive timeout seconds, or None when the timeout is disabled.
    """
    raw = os.getenv(TOOL_TIMEOUT_ENV)
    if raw is None:
        return DEFAULT_TOOL_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        log.warning(
            "%s=%s is not a number; using default %.0f seconds.",
            TOOL_TIMEOUT_ENV,
            raw,
            DEFAULT_TOOL_TIMEOUT_SECONDS,
        )
        return DEFAULT_TOOL_TIMEOUT_SECONDS
    if not math.isfinite(seconds):
        log.warning(
            "%s=%s is not finite; using default %.0f seconds.",
            TOOL_TIMEOUT_ENV,
            raw,
            DEFAULT_TOOL_TIMEOUT_SECONDS,
        )
        return DEFAULT_TOOL_TIMEOUT_SECONDS
    if seconds <= 0:
        return None
    return seconds
