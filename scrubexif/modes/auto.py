# SPDX-License-Identifier: GPL-3.0-or-later
"""Auto mode: stable JPEG intake with archival after a successful scrub."""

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
    _finalize_auto_result,
    _iter_revalidated_paths,
    _planned_outcome,
    _record_discovery_outcomes,
    _revalidate_or_record,
)
from ..display import (
    print_tags,
)
from ..filesystem import (
    is_file_stable,
    is_probably_temp,
)
from ..paths import (
    _format_path_with_host,
    check_dir_safety,
)
from ..rename_planner import (
    RenamePlanLimits,
)
from ..state import (
    StateStore,
    mark_seen,
    prune_state,
)
from ..summary import (
    ScrubSummary,
)

log = logging.getLogger("scrubexif")


def auto_scrub(
    summary: ScrubSummary,
    state_store: StateStore | None = None,
    ctx: ScrubContext | None = None,
    dry_run: bool = False,
    delete_original: bool = False,
    show_tags_mode: str | None = None,
    paranoia: bool = True,
    max_files: int | None = None,
    on_duplicate: str = "move",
    stable_seconds: int = 120,
    copyright_text: str | None = None,
    comment_text: str | None = None,
    rename_format: str | None = None,
    rename_counter: dict[str, int] | None = None,
    rename_plan_limits: RenamePlanLimits | None = None,
) -> ScrubSummary:
    """Process stable JPEGs from the managed auto-mode intake directory.

    Args:
        summary: Report-backed summary owned by this invocation.
        state_store: Resolved stability-state store, or ``None`` to disable
            state persistence for this invocation.
        dry_run: Whether admitted JPEGs are planned without publication.
        delete_original: Whether successful sources are deleted instead of archived.
        show_tags_mode: Optional before/after metadata display mode.
        paranoia: Whether the maximum-scrubbing policy is active.
        max_files: Maximum stable JPEG candidates admitted for operation attempts.
        on_duplicate: Policy for a verified existing identical output.
        stable_seconds: Minimum source modification age.
        copyright_text: Optional copyright metadata to retain.
        comment_text: Optional comment metadata to retain.
        rename_format: Optional validated output naming format.
        rename_counter: Per-invocation sequential rename state.
        rename_plan_limits: Resource limits for disk-backed rename planning.

    Returns:
        The supplied summary after all discovered outcomes are recorded.

    Raises:
        SystemExit: If safety validation or rename planning fails.
        ValueError: If a discovery or processing argument is invalid.
    """
    if ctx is None:
        ctx = default_context()
    store = state_store if state_store is not None else StateStore(None)
    print(f"🚀 Auto mode: Scrubbing JPEGs in {_format_path_with_host(ctx.input_dir, ctx=ctx)}")
    print(f"📁 Output directory: {_format_path_with_host(ctx.output_dir, ctx=ctx)}")
    print(f"📁 Processed directory: {_format_path_with_host(ctx.processed_dir, ctx=ctx)}")
    if on_duplicate == "move":
        print(f"📁 Errors directory: {_format_path_with_host(ctx.errors_dir, ctx=ctx)}")
    print(f"⏳ Stability threshold: {stable_seconds}s")
    if store.path is None:
        print("ℹ️ Stability state: mtime-only (no writable state file)")

    # Safety
    check_dir_safety(ctx.input_dir, "Input", ctx=ctx)
    check_dir_safety(ctx.output_dir, "Output", ctx=ctx)
    check_dir_safety(ctx.processed_dir, "Processed", ctx=ctx)

    if log.isEnabledFor(logging.DEBUG):
        log.debug(
            "Auto mode directories: input=%s output=%s processed=%s errors=%s",
            ctx.input_dir, ctx.output_dir, ctx.processed_dir, ctx.errors_dir
        )

    state = store.load()
    prune_state(state)

    def auto_skip_reason(path: Path) -> str | None:
        """Classify an eligible auto-mode JPEG before limit admission.

        Args:
            path: Eligible JPEG candidate observed during discovery.

        Returns:
            Stable skip reason for temporary or unstable input, otherwise None.
        """
        if is_probably_temp(path):
            return "temporary_input"
        if not is_file_stable(path, state, stable_seconds):
            return "unstable_input"
        return None

    discovered = _discover_inputs(
        [ctx.input_dir],
        recursive=False,
        exclude_pipeline_paths=False,
        max_files=max_files,
        skip_reason_for_jpeg=auto_skip_reason, ctx=ctx
    )
    admitted = _record_discovery_outcomes(summary, discovered)
    skipped_temp = 0
    skipped_unstable = 0
    for entry in discovered:
        if entry.skip_reason == "temporary_input":
            skipped_temp += 1
            mark_seen(entry.path, state)
        elif entry.skip_reason == "unstable_input":
            skipped_unstable += 1
            mark_seen(entry.path, state)

    if log.isEnabledFor(logging.DEBUG):
        log.debug(
            "Auto discovery admitted %d JPEGs (skipped temp=%d, unstable=%d)",
            len(admitted),
            skipped_temp,
            skipped_unstable,
        )

    if rename_format is not None:
        counter = rename_counter if rename_counter is not None else {"n": 0}
        limits = rename_plan_limits or RenamePlanLimits()
        source_paths = _iter_revalidated_paths(summary, admitted, ctx=ctx)
        admitted_by_path = {entry.path: entry for entry in admitted}
        with _build_rename_plan_or_exit(
            source_paths,
            rename_format,
            ctx.output_dir,
            counter,
            limits,
        ) as rename_plan:
            if rename_plan.count == 0:
                if skipped_temp or skipped_unstable:
                    print(
                        "ℹ️ Nothing eligible yet. Skipped: "
                        f"temp={skipped_temp}, unstable={skipped_unstable}."
                    )
                else:
                    print("⚠️ No JPEGs found — nothing to do.")
                store.save(state)
                return summary

            if not dry_run:
                ctx.output_dir.mkdir(parents=True, exist_ok=True)
                ctx.processed_dir.mkdir(parents=True, exist_ok=True)

            for plan_entry in rename_plan:
                discovered_entry = admitted_by_path.get(plan_entry.source_path)
                if discovered_entry is None:
                    raise RuntimeError(
                        f"Rename plan returned an undiscovered source: "
                        f"{plan_entry.source_path}"
                    )
                summary.begin_input(discovered_entry.path)
                if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
                    continue
                if dry_run:
                    if show_tags_mode in {"before", "both"}:
                        print_tags(plan_entry.source_path, label="before", ctx=ctx)
                    if show_tags_mode in {"after", "both"}:
                        print(
                            "⚠️ Cannot show tags *after* scrub in dry-run mode "
                            "(no scrub performed)."
                        )
                    print(
                        f"🔍 Would scrub: "
                        f"{_format_path_with_host(plan_entry.source_path, ctx=ctx)} "
                        f"→ {_format_path_with_host(plan_entry.destination_path, ctx=ctx)}"
                    )
                    summary.record(
                        _planned_outcome(
                            plan_entry.source_path,
                            plan_entry.destination_path,
                        )
                    )
                    continue

                result = pipeline.scrub_file(
                    plan_entry.source_path,
                    ctx.output_dir,
                    delete_original=delete_original,
                    show_tags_mode=show_tags_mode,
                    paranoia=paranoia,
                    on_duplicate=on_duplicate,
                    copyright_text=copyright_text,
                    comment_text=comment_text,
                    planned_rename_path=plan_entry.destination_path,
                    rename_destination_allocator=partial(
                        rename_plan.reassign_destination,
                        plan_entry.entry_id,
                    ), ctx=ctx
                )
                _finalize_auto_result(
                    plan_entry.source_path,
                    result,
                    summary,
                    delete_original,
                    state, ctx=ctx
                )

        store.save(state)
        return summary

    if not admitted:
        if skipped_temp or skipped_unstable:
            print(
                f"ℹ️ Nothing eligible yet. Skipped: temp={skipped_temp}, "
                f"unstable={skipped_unstable}."
            )
        else:
            print("⚠️ No JPEGs found — nothing to do.")
        store.save(state)
        return summary

    ctx.output_dir.mkdir(parents=True, exist_ok=True)
    ctx.processed_dir.mkdir(parents=True, exist_ok=True)

    for discovered_entry in admitted:
        summary.begin_input(discovered_entry.path)
        if not _revalidate_or_record(summary, discovered_entry, ctx=ctx):
            continue
        file = discovered_entry.path
        if dry_run:
            if show_tags_mode in {"before", "both"}:
                print_tags(file, label="before", ctx=ctx)
            if show_tags_mode in {"after", "both"}:
                print("⚠️  Cannot show tags *after* scrub in dry-run mode (no scrub performed).")
            print(f"🔍 Would scrub: {_format_path_with_host(file, ctx=ctx)}")
            summary.record(_planned_outcome(file, ctx.output_dir / file.name))
            continue

        result = pipeline.scrub_file(
            file,
            ctx.output_dir,
            delete_original=delete_original,
            show_tags_mode=show_tags_mode,
            paranoia=paranoia,
            on_duplicate=on_duplicate,
            copyright_text=copyright_text,
            comment_text=comment_text,
            rename_format=rename_format,
            rename_counter=rename_counter, ctx=ctx
        )

        _finalize_auto_result(file, result, summary, delete_original, state, ctx=ctx)

    store.save(state)
    return summary
