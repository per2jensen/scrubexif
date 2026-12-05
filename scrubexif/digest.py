# SPDX-License-Identifier: GPL-3.0-or-later
"""Incremental SHA-256 digest helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path


def sha256_file(path: Path) -> str:
    """Calculate a file's SHA-256 digest without loading it all into memory.

    Args:
        path: Existing regular file to hash.

    Returns:
        Lowercase hexadecimal SHA-256 digest.

    Raises:
        OSError: If the file cannot be read.
        ValueError: If path is invalid or not a regular file.
    """
    if not isinstance(path, Path) or not path.is_file():
        raise ValueError("path must be an existing regular file")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
