# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable runtime context for scrubexif path resolution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ScrubContext:
    """Resolved runtime directories and display flags for one invocation."""

    photos_root: Path
    input_dir: Path
    output_dir: Path
    processed_dir: Path
    errors_dir: Path
    show_container_paths: bool = False


def default_context() -> ScrubContext:
    """Return the container layout context, rooted at the configured photos root.

    Returns:
        Context with the conventional input, output, processed, and errors
        subdirectories beneath ``SCRUBEXIF_PHOTOS_ROOT`` (default ``/photos``).
    """
    root = Path(os.environ.get("SCRUBEXIF_PHOTOS_ROOT", "/photos"))
    return ScrubContext(
        photos_root=root,
        input_dir=root / "input",
        output_dir=root / "output",
        processed_dir=root / "processed",
        errors_dir=root / "errors",
        show_container_paths=False,
    )
