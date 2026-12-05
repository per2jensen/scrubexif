# SPDX-License-Identifier: GPL-3.0-or-later
"""Filesystem helpers for temp-file and stability detection."""

from __future__ import annotations

import logging
import shutil
import time
from collections.abc import Iterable
from pathlib import Path

from .state import StateMap

log = logging.getLogger("scrubexif")

SCRUBEXIF_TEMP_PREFIX = ".scrubexif_"
DEFAULT_STALE_SCRUBEXIF_AGE_SECONDS = 86400.0


def remove_stale_scrubexif_entries(
    directories: Iterable[Path],
    max_age_seconds: float = DEFAULT_STALE_SCRUBEXIF_AGE_SECONDS,
) -> int:
    """Remove operation-owned temporary entries older than a threshold.

    Only top-level entries whose names start with ``.scrubexif_`` are
    considered, so unrelated user files are never touched. Fresh entries that
    may belong to a concurrent run are left in place.

    Args:
        directories: Directories to scan for stale operation-owned entries.
        max_age_seconds: Minimum age before an entry is considered stale.

    Returns:
        Number of stale entries removed.
    """
    removed = 0
    now = time.time()
    for directory in directories:
        if not directory.is_dir() or directory.is_symlink():
            continue
        for entry in directory.iterdir():
            if not entry.name.startswith(SCRUBEXIF_TEMP_PREFIX):
                continue
            try:
                age = now - entry.stat().st_mtime
            except OSError:
                continue
            if age < max_age_seconds:
                continue
            try:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                elif entry.is_file():
                    entry.unlink()
                else:
                    continue
            except OSError as exc:
                log.warning(
                    "Failed to remove stale temporary entry %s: %s",
                    entry,
                    exc,
                )
                continue
            log.info("Removed stale scrubexif temporary entry %s", entry)
            removed += 1
    return removed

# ----------------------------
# Temp/partial detection
# ----------------------------

TEMP_SUFFIXES = frozenset({
    ".tmp", ".part", ".partial", ".crdownload", ".download", ".upload", ".cache",
    ".swp", ".swx", ".lck"
})
TEMP_PREFIXES = frozenset({".", "~", "._"})


def is_probably_temp(path: Path) -> bool:
    name = path.name
    if any(name.startswith(p) for p in TEMP_PREFIXES):
        return True
    low = name.lower()
    if path.suffix.lower() in TEMP_SUFFIXES:
        return True
    return any(low.endswith(suf) for suf in TEMP_SUFFIXES)


def is_file_stable(path: Path, state: StateMap, stable_seconds: int) -> bool:
    """
    Stable if:
      1) mtime age >= stable_seconds, and
      2) if previously seen, size+mtime unchanged since last run.
    """
    reason = "ok"
    try:
        st = path.stat()
    except FileNotFoundError:
        if log.isEnabledFor(logging.DEBUG):
            log.debug("Stability check: %s missing -> unstable", path)
        return False

    now = time.time()
    key = str(path.resolve())
    prev = state.get(key)
    age = now - st.st_mtime

    stable = True
    if stable_seconds > 0 and age < stable_seconds:
        stable = False
        reason = f"age<{stable_seconds}"
    elif prev and (prev.get("size") != st.st_size or prev.get("mtime") != st.st_mtime):
        stable = False
        reason = "changed"

    if log.isEnabledFor(logging.DEBUG):
        prev_seen = prev.get("seen") if prev else None
        prev_age = (now - prev_seen) if prev_seen else None
        log.debug(
            "Stability check: %s size=%d age=%.2fs threshold=%ds prev=%s -> %s (%s)",
            path,
            st.st_size,
            age,
            stable_seconds,
            {"size": prev.get("size") if prev else None,
             "mtime": prev.get("mtime") if prev else None,
             "seen_age": prev_age},
            stable,
            reason,
        )

    return stable


