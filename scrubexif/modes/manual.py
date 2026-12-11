# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual mode: scrub explicitly selected JPEG pathnames in place."""

import logging
from functools import partial
from pathlib import Path

from .. import pipeline
from ..context import (
    ScrubContext,
    default_context,
)
from ..discovery import (
    _build_rename_plan_or_exit,
    _discover_inputs,
    _iter_revalidated_paths,
    _planned_outcome,
    _record_discovery_outcomes,
    _revalidate_or_record,
)
from ..display import (
    print_tags,
)
from ..paths import (
    _format_path_with_host,
)
from ..rename_planner import (
    RenamePlanLimits,
)
from ..summary import (
    ScrubSummary,
)
from .preview import (
    _preview_scrub,
)

log = logging.getLogger("scrubexif")


def manual_scrub(
    files: list[Path],
    summary: ScrubSummary,
    recursive: bool,
    ctx: ScrubContext | None = None,
    dry_run: bool = False,
    show_tags_mode: str | None = None,
    paranoia: bool = True,
    max_files: int | None = None,
    preview: bool = False,
    copyright_text: str | None = None,
    comment_text: str | None = None,
    rename_format: str | None = None,
    rename_counter: dict[str, int] | None = None,
    rename_plan_limits: RenamePlanLimits | None = None,
) -> ScrubSummary:
    """Scrub explicitly selected JPEG pathnames in place.

    Args:
        files: Explicit regular files or directory roots in discovery order.
        summary: Report-backed summary owned by this invocation.
        recursive: Whether directory inputs are traversed recursively.
        dry_run: Whether admitted JPEGs are planned without publication.
        show_tags_mode: Optional before/after metadata display mode.
        paranoia: Whether the maximum-scrubbing policy is active.
        max_files: Maximum JPEG candidates admitted for operation attempts.
        preview: Whether admitted JPEGs are scrubbed only in temporary storage.
        copyright_text: Optional copyright metadata to retain.
        comment_text: Optional comment metadata to retain.
        rename_format: Optional validated in-place naming format.
        rename_counter: Per-invocation sequential rename state.
        rename_plan_limits: Resource limits for disk-backed rename planning.

    Returns:
        The supplied summary after all discovered outcomes are recorded.

    Raises:
        SystemExit: If rename planning fails.
        ValueError: If a discovery or processing argument is invalid.
    """
    if ctx is None:
        ctx = default_context()
    if not isinstance(preview, bool):
        raise ValueError("preview must be a boolean")

    if not files and not recursive:
        print("⚠️ No files provided and --recursive not set.")
        return summary

    discovered = _discover_inputs(
        files,
        recursive=recursive,
        exclude_pipeline_paths=False,
        max_files=max_files, ctx=ctx
    )
    admitted = _record_discovery_outcomes(summary, discovered)
    admitted_by_path = {entry.path: entry for entry in admitted}

    if log.isEnabledFor(logging.DEBUG):
        log.debug(
            "Manual discovery examined %d entries and admitted %d JPEGs",
            len(discovered),
            len(admitted),
        )

    if rename_format is not None:
        counter = rename_counter if rename_counter is not None else {"n": 0}
        limits = rename_plan_limits or RenamePlanLimits()
        source_paths = _iter_revalidated_paths(summary, admitted, ctx=ctx)
        with _build_rename_plan_or_exit(
            source_paths,
            rename_format,
            None,
            counter,
            limits,
        ) as rename_plan:
            if rename_plan.count == 0:
                print("⚠️ No JPEGs matched.")
                return summary

            for entry in rename_plan:
                discovered_entry = admitted_by_path.get(entry.source_path)
                if discovered_entry is None:
                    raise RuntimeError(
                        f"Rename plan returned an undiscovered source: "
                        f"{entry.source_path}"
                    )
                source_path = entry.source_path
                summary.begin_input(discovered_entry.path)
                if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
                    continue
                if preview:
                    print(
                        f"🔍 Would scrub: {_format_path_with_host(source_path, ctx=ctx)} "
                        f"→ {entry.destination_path.name}"
                    )
                    summary.record(
                        _preview_scrub(
                            source_path,
                            show_tags_mode,
                            paranoia,
                            copyright_text,
                            comment_text,
                            intended_output_path=entry.destination_path, ctx=ctx
                        )
                    )
                    continue
                if dry_run:
                    if show_tags_mode in {"before", "both"}:
                        print_tags(source_path, label="before", ctx=ctx)
                    if show_tags_mode in {"after", "both"}:
                        print(
                            "⚠️ Cannot show tags *after* scrub in dry-run mode "
                            "(no scrub performed)."
                        )
                    print(
                        f"🔍 Would scrub: {_format_path_with_host(source_path, ctx=ctx)} "
                        f"→ {entry.destination_path.name}"
                    )
                    summary.record(
                        _planned_outcome(source_path, entry.destination_path)
                    )
                    continue

                result = pipeline.scrub_file(
                    source_path,
                    output_path=None,
                    delete_original=False,
                    dry_run=False,
                    show_tags_mode=show_tags_mode,
                    paranoia=paranoia,
                    on_duplicate=None,
                    copyright_text=copyright_text,
                    comment_text=comment_text,
                    planned_rename_path=entry.destination_path,
                    rename_destination_allocator=partial(
                        rename_plan.reassign_destination,
                        entry.entry_id,
                    ), ctx=ctx
                )
                summary.update(result)
        return summary

    if not admitted:
        print("⚠️ No JPEGs matched.")
        return summary

    for discovered_entry in admitted:
        summary.begin_input(discovered_entry.path)
        if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
            continue
        f = discovered_entry.path
        if preview:
            print(f"🔍 Would scrub: {_format_path_with_host(f, ctx=ctx)}")
            summary.record(
                _preview_scrub(
                    f,
                    show_tags_mode,
                    paranoia,
                    copyright_text,
                    comment_text,
                    intended_output_path=f, ctx=ctx
                )
            )
            continue
        if dry_run:
            if show_tags_mode in {"before", "both"}:
                print_tags(f, label="before", ctx=ctx)
            if show_tags_mode in {"after", "both"}:
                print("⚠️  Cannot show tags *after* scrub in dry-run mode (no scrub performed).")
            print(f"🔍 Would scrub: {_format_path_with_host(f, ctx=ctx)}")
            summary.record(_planned_outcome(f, f))
            continue

        result = pipeline.scrub_file(f,
                            output_path=None,
                            delete_original=False,
                            dry_run=False,
                            show_tags_mode=show_tags_mode,
                            paranoia=paranoia,
                            on_duplicate=None,
                            copyright_text=copyright_text,
                            comment_text=comment_text,
                            rename_format=rename_format,
                            rename_counter=rename_counter, ctx=ctx)

        summary.update(result)

    return summary


# Root guard
