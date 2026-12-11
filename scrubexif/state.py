# SPDX-License-Identifier: GPL-3.0-or-later
"""Stability-state persistence for scrubexif."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path

log = logging.getLogger("scrubexif")

DEFAULT_STALE_STATE_TEMP_AGE_SECONDS = 86400.0

# One persisted stability observation per source path. Values are JSON-friendly
# primitives: size (int) plus mtime and observation time (float).
StateEntry = dict[str, float | int]
StateMap = dict[str, StateEntry]


def _validate_writable_path(path: Path) -> Path | None:
    """Return ``path`` when its parent is writable, otherwise ``None``.

    Args:
        path: Candidate state file path.

    Returns:
        The input path when a temporary file can be created beside it.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=True):
            return path
    except Exception:
        return None


def _resolve_state_path_from_env() -> Path | None:
    """Resolve the state path from environment and writable defaults.

    Priority: ``SCRUBEXIF_STATE``, then ``/photos/.scrubexif_state.json``,
    then ``/tmp/.scrubexif_state.json``. Returns ``None`` when no candidate is
    writable, which disables state and falls back to mtime-only stability.

    Returns:
        Resolved writable state path, or ``None`` to disable state.
    """
    env = os.getenv("SCRUBEXIF_STATE")
    if env:
        choice = env.strip().lower()
        if choice in {"disabled", "none", "-"}:
            log.info("SCRUBEXIF_STATE=%s disables state tracking.", env)
            return None
        env_path = Path(env)
        candidate = _validate_writable_path(env_path)
        if candidate:
            return candidate
        log.warning(
            "SCRUBEXIF_STATE=%s is not writable; disabling state (mtime-only).",
            env_path,
        )
        return None

    for path in (
        Path("/photos/.scrubexif_state.json"),
        Path("/tmp/.scrubexif_state.json"),
    ):
        candidate = _validate_writable_path(path)
        if candidate:
            log.info("State path auto-selected: %s", candidate)
            return candidate

    log.warning("No writable state path found; disabling state (mtime-only).")
    return None


def resolve_state_path(cli_override: str | None = None) -> Path | None:
    """Resolve the state path from a CLI override or the environment.

    Args:
        cli_override: Raw ``--state-file`` value, or ``None`` to use the
            environment and writable defaults. ``"disabled"``, ``"none"``, and
            ``"-"`` disable state.

    Returns:
        Resolved writable state path, or ``None`` to disable state.
    """
    if cli_override is None:
        return _resolve_state_path_from_env()

    choice = cli_override.strip().lower()
    if choice in {"disabled", "none", "-"}:
        return None

    requested = Path(cli_override)
    candidate = _validate_writable_path(requested)
    if candidate is None:
        log.warning(
            "Requested --state-file %s is not writable; disabling state (mtime-only).",
            cli_override,
        )
        return None
    return candidate


class StateStore:
    """Load and persist stability state for a single invocation."""

    __slots__ = ("_warned_disabled", "path")

    def __init__(self, path: Path | None) -> None:
        """Initialize a store bound to one resolved state path.

        Args:
            path: Resolved writable state path, or ``None`` to disable state.

        Raises:
            ValueError: If ``path`` is neither ``Path`` nor ``None``.
        """
        if path is not None and not isinstance(path, Path):
            raise ValueError("path must be a Path or None")
        self.path = path
        self._warned_disabled = False

    def load(self) -> StateMap:
        """Return the persisted state mapping, or an empty dict when disabled.

        Returns:
            Loaded state mapping, or ``{}`` when absent or disabled.
        """
        if self.path is None:
            return {}
        try:
            with open(self.path, encoding="utf-8") as state_file:
                data = json.load(state_file)
                if isinstance(data, dict):
                    return data
        except FileNotFoundError:
            return {}
        except Exception as exc:
            log.warning("State load failed: %s", exc)
        return {}

    def save(self, state: StateMap) -> None:
        """Persist state atomically, disabling further saves after a failure.

        Args:
            state: JSON-serializable stability-state mapping.

        Returns:
            None.
        """
        if self.path is None:
            if not self._warned_disabled:
                log.info("State disabled: using mtime-only stability.")
                self._warned_disabled = True
            return

        state_file = self.path
        descriptor: int | None = None
        temporary: Path | None = None
        try:
            descriptor, raw_tmp = tempfile.mkstemp(
                dir=state_file.parent,
                prefix=f".{state_file.name}.",
                suffix=".tmp",
            )
            temporary = Path(raw_tmp)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                descriptor = None
                json.dump(state, stream, separators=(",", ":"), ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, state_file)
            temporary = None
        except (OSError, TypeError, ValueError) as exc:
            if not self._warned_disabled:
                log.warning(
                    "State save failed at %s: %s. Falling back to mtime-only.",
                    state_file,
                    exc,
                )
                self._warned_disabled = True
            self.path = None  # stop future attempts
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError as exc:
                    log.warning("Failed to close state temporary descriptor: %s", exc)
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as exc:
                    log.warning(
                        "Failed to remove state temporary file %s: %s",
                        temporary,
                        exc,
                    )

    def cleanup_stale_temporary_files(
        self,
        max_age_seconds: float = DEFAULT_STALE_STATE_TEMP_AGE_SECONDS,
    ) -> int:
        """Remove stale temporary files left beside the state file.

        Args:
            max_age_seconds: Minimum age before a temporary file is stale.

        Returns:
            Number of stale temporary files removed.
        """
        if self.path is None:
            return 0
        prefix = f".{self.path.name}."
        now = time.time()
        removed = 0
        try:
            entries = list(self.path.parent.iterdir())
        except OSError as exc:
            log.warning(
                "Could not scan state directory %s: %s",
                self.path.parent,
                exc,
            )
            return 0
        for entry in entries:
            if not entry.name.startswith(prefix):
                continue
            try:
                age = now - entry.stat().st_mtime
            except OSError:
                continue
            if age < max_age_seconds:
                continue
            try:
                entry.unlink()
            except OSError as exc:
                log.warning(
                    "Failed to remove stale state temporary file %s: %s",
                    entry,
                    exc,
                )
                continue
            removed += 1
        return removed


def prune_state(state: StateMap) -> None:
    """Drop state entries whose on-disk source no longer exists.

    Args:
        state: Stability-state mapping mutated in place.

    Returns:
        None.
    """
    for key in [key for key in state if not Path(key).exists()]:
        state.pop(key, None)


def mark_seen(path: Path, state: StateMap) -> None:
    """Record the current size, mtime, and observation time for a path.

    Args:
        path: Observed regular file path.
        state: Stability-state mapping mutated in place.

    Returns:
        None.
    """
    try:
        stat_result = path.stat()
    except FileNotFoundError:
        return
    key = str(path.resolve())
    state[key] = {
        "size": stat_result.st_size,
        "mtime": stat_result.st_mtime,
        "seen": time.time(),
    }
