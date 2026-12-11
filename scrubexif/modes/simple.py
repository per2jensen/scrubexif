# SPDX-License-Identifier: GPL-3.0-or-later
"""Default safe mode: write or preview scrubbed copies without touching sources."""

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
from ..outcomes import (
    ProcessingPhase,
)
from ..paths import (
    _format_path_with_host,
    check_dir_safety,
)
from ..rename_planner import (
    RenamePlanLimits,
)
from ..summary import (
    ScrubSummary,
    _abort_run,
)
from .preview import (
    _preview_scrub,
)

log = logging.getLogger("scrubexif")


def simple_scrub(
    summary: ScrubSummary,
    ctx: ScrubContext | None = None,
    recursive: bool = False,
    dry_run: bool = False,
    show_tags_mode: str | None = None,
    paranoia: bool = True,
    max_files: int | None = None,
    output_explicit: bool = False,
    copyright_text: str | None = None,
    comment_text: str | None = None,
    rename_format: str | None = None,
    rename_counter: dict[str, int] | None = None,
    rename_plan_limits: RenamePlanLimits | None = None,
    explicit_files: list[Path] | None = None,
    preview: bool = False,
) -> ScrubSummary:
    """Write or preview scrubbed copies while leaving sources unchanged.

    Args:
        summary: Report-backed summary owned by this invocation.
        recursive: Whether directory inputs are traversed recursively.
        dry_run: Whether admitted JPEGs are planned without publication.
        show_tags_mode: Optional before/after metadata display mode.
        paranoia: Whether the maximum-scrubbing policy is active.
        max_files: Maximum JPEG candidates admitted for operation attempts.
        output_explicit: True when the caller supplied -o on the CLI. A
            pre-existing output directory is accepted in that case because the
            user stated intent (e.g. via a bind-mount). When False (default)
            a pre-existing directory is refused to prevent accidental clobbering.
        copyright_text: Optional copyright metadata to retain.
        comment_text: Optional comment metadata to retain.
        rename_format: Optional validated output naming format.
        rename_counter: Per-invocation sequential rename state.
        rename_plan_limits: Resource limits for disk-backed rename planning.
        explicit_files: When set, process only these resolved paths instead of
            scanning the photos root. Internal pipeline directories remain excluded.
        preview: Whether admitted JPEGs are scrubbed only in temporary storage.

    Returns:
        The supplied summary after all discovered outcomes are recorded.

    Raises:
        SystemExit: If directory safety validation or rename planning fails.
        ValueError: If a discovery or processing argument is invalid.
    """
    if ctx is None:
        ctx = default_context()
    if not isinstance(preview, bool):
        raise ValueError("preview must be a boolean")

    if explicit_files is not None:
        operation = "Previewing" if preview else "Scrubbing"
        print(
            f"🚀 Default safe mode: {operation} "
            f"{len(explicit_files)} explicit file(s)"
        )
    else:
        operation = "Previewing" if preview else "Scrubbing"
        print(
            f"🚀 Default safe mode: {operation} JPEGs in "
            f"{_format_path_with_host(ctx.photos_root, ctx=ctx)}"
        )
    output_label = "Planned output directory" if preview else "Output directory"
    print(f"📁 {output_label}: {_format_path_with_host(ctx.output_dir, ctx=ctx)}")

    # Safety: /photos must exist and be usable
    check_dir_safety(ctx.photos_root, "Photos root", ctx=ctx)

    if not preview:
        if ctx.output_dir.exists():
            if not output_explicit:
                _abort_run(
                    "unexpected_existing_output_directory",
                    ProcessingPhase.PREFLIGHT,
                    "Output directory already exists: "
                    f"{_format_path_with_host(ctx.output_dir, ctx=ctx)}. Refusing to run in "
                    "default safe mode; remove it or use "
                    "--clean-inline/--from-input.",
                    input_path=ctx.output_dir,
                )
            # output_explicit=True: user passed -o, pre-existing directory is intentional
        else:
            try:
                ctx.output_dir.mkdir(parents=True, exist_ok=False)
            except OSError as exc:
                _abort_run(
                    "output_directory_create_failed",
                    ProcessingPhase.PREFLIGHT,
                    "Failed to create output directory "
                    f"{_format_path_with_host(ctx.output_dir, ctx=ctx)}: {exc}",
                    input_path=ctx.output_dir,
                )

        check_dir_safety(ctx.output_dir, "Output", ctx=ctx)

    discovery_roots = explicit_files if explicit_files is not None else [ctx.photos_root]
    discovered = _discover_inputs(
        discovery_roots,
        recursive=recursive,
        exclude_pipeline_paths=True,
        max_files=max_files, ctx=ctx
    )
    admitted = _record_discovery_outcomes(summary, discovered)
    admitted_by_path = {entry.path: entry for entry in admitted}

    if log.isEnabledFor(logging.DEBUG):
        log.debug(
            "Default safe-mode discovery examined %d entries and admitted %d "
            "JPEGs (explicit=%s, recursive=%s)",
            len(discovered),
            len(admitted),
            explicit_files is not None,
            recursive,
        )

    if rename_format is not None:
        counter = rename_counter if rename_counter is not None else {"n": 0}
        limits = rename_plan_limits or RenamePlanLimits()
        source_paths = _iter_revalidated_paths(summary, admitted, ctx=ctx)
        with _build_rename_plan_or_exit(
            source_paths,
            rename_format,
            ctx.output_dir,
            counter,
            limits,
        ) as rename_plan:
            if rename_plan.count == 0:
                print("⚠️ No eligible JPEGs found in default safe mode.")
                return summary

            for entry in rename_plan:
                discovered_entry = admitted_by_path.get(entry.source_path)
                if discovered_entry is None:
                    raise RuntimeError(
                        f"Rename plan returned an undiscovered source: "
                        f"{entry.source_path}"
                    )
                summary.begin_input(discovered_entry.path)
                if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
                    continue
                if preview:
                    print(
                        f"🔍 [default] Would scrub: "
                        f"{_format_path_with_host(entry.source_path, ctx=ctx)} "
                        f"→ {_format_path_with_host(entry.destination_path, ctx=ctx)}"
                    )
                    summary.record(
                        _preview_scrub(
                            entry.source_path,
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
                        print_tags(entry.source_path, label="before", ctx=ctx)
                    if show_tags_mode in {"after", "both"}:
                        print(
                            "⚠️ Cannot show tags *after* scrub in dry-run mode "
                            "(no scrub performed)."
                        )
                    print(
                        f"🔍 [default] Would scrub: "
                        f"{_format_path_with_host(entry.source_path, ctx=ctx)} "
                        f"→ {_format_path_with_host(entry.destination_path, ctx=ctx)}"
                    )
                    summary.record(
                        _planned_outcome(
                            entry.source_path,
                            entry.destination_path,
                        )
                    )
                    continue

                result = pipeline.scrub_file(
                    entry.source_path,
                    output_path=ctx.output_dir,
                    delete_original=False,
                    dry_run=False,
                    show_tags_mode=show_tags_mode,
                    paranoia=paranoia,
                    on_duplicate="skip",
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
        print("⚠️ No eligible JPEGs found in default safe mode.")
        return summary

    for discovered_entry in admitted:
        summary.begin_input(discovered_entry.path)
        if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
            continue
        f = discovered_entry.path
        dst = ctx.output_dir / f.name

        if preview:
            print(
                f"🔍 [default] Would scrub: {_format_path_with_host(f, ctx=ctx)} "
                f"→ {_format_path_with_host(dst, ctx=ctx)}"
            )
            summary.record(
                _preview_scrub(
                    f,
                    show_tags_mode,
                    paranoia,
                    copyright_text,
                    comment_text,
                    intended_output_path=dst, ctx=ctx
                )
            )
            continue

        if dry_run:
            if show_tags_mode in {"before", "both"}:
                print_tags(f, label="before", ctx=ctx)
            if show_tags_mode in {"after", "both"}:
                print("⚠️  Cannot show tags *after* scrub in dry-run mode (no scrub performed).")
            print(
                f"🔍 [default] Would scrub: {_format_path_with_host(f, ctx=ctx)} "
                f"-> {_format_path_with_host(dst, ctx=ctx)}"
            )
            summary.record(_planned_outcome(f, dst))
            continue

        result = pipeline.scrub_file(
            f,
            output_path=ctx.output_dir,
            delete_original=False,
            dry_run=False,
            show_tags_mode=show_tags_mode,
            paranoia=paranoia,
            on_duplicate="skip",  # safe mode: never delete or move originals
            copyright_text=copyright_text,
            comment_text=comment_text,
            rename_format=rename_format,
            rename_counter=rename_counter, ctx=ctx
        )
        summary.update(result)

    return summary
