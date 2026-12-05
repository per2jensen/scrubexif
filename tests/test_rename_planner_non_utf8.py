# SPDX-License-Identifier: GPL-3.0-or-later
"""Rename planning must handle non-UTF-8 filesystem filenames."""

from __future__ import annotations

import os
from pathlib import Path

from scrubexif.rename_planner import RenamePlanLimits, build_rename_plan


def test_build_rename_plan_handles_non_utf8_source_name(tmp_path: Path) -> None:
    """A Latin-1 byte in a source name must not break the SQLite plan."""
    # 0xF8 is 'ø' in Latin-1; os.fsdecode turns it into a surrogateescape str.
    source = tmp_path / os.fsdecode(b"foto_\xf8.jpg")
    source.write_bytes(b"\xff\xd8\xff\xd9")
    output_dir = tmp_path / "out"
    output_dir.mkdir()

    with build_rename_plan(
        [source],
        "%r8",
        output_dir,
        {"n": 0},
        RenamePlanLimits(),
    ) as plan:
        entries = list(plan)

    assert len(entries) == 1
    assert entries[0].source_path == source
    assert entries[0].destination_path.parent == output_dir
    assert entries[0].destination_path.suffix == ".jpg"
