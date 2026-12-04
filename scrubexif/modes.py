# SPDX-License-Identifier: GPL-3.0-or-later
"""Auto, simple, and manual operation modes."""

import logging
import os
import shutil
import tempfile
from functools import partial
from pathlib import Path

from . import pipeline
from .context import (
    ScrubContext,
    default_context,
)
from .discovery import (
    _build_rename_plan_or_exit,
    _discover_inputs,
    _finalize_auto_result,
    _iter_revalidated_paths,
    _planned_outcome,
    _record_discovery_outcomes,
    _revalidate_or_record,
)
from .display import (
    print_tags,
)
from .filesystem import (
    is_file_stable,
    is_probably_temp,
)
from .outcomes import (
    FileOutcome,
    InputClassification,
    OutcomeKind,
    ProcessingPhase,
)
from .paths import (
    _format_path_with_host,
    check_dir_safety,
)
from .pipeline import (
    _audit_scrubbed_output,
    _create_temp_output,
)
from .rename_planner import (
    RenamePlanLimits,
)
from .state import (
    StateStore,
    mark_seen,
    prune_state,
)
from .summary import (
    ScrubSummary,
    _abort_run,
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


def _preview_scrub(
    source_path: Path,
    show_tags_mode: str | None,
    paranoia: bool,
    copyright_text: str | None,
    comment_text: str | None,
    intended_output_path: Path | None = None,
    ctx: ScrubContext | None = None,
) -> FileOutcome:
    """Scrub a disposable copy and display its resulting metadata.

    Args:
        source_path: Source JPEG that must remain untouched.
        show_tags_mode: Requested tag display mode.
        paranoia: Whether to use the maximum-scrubbing pipeline.
        copyright_text: Optional copyright value to stamp.
        comment_text: Optional comment value to stamp.
        intended_output_path: Destination the equivalent real run would use.

    Returns:
        Validated preview success or failure outcome.
    """
    if ctx is None:
        ctx = default_context()
    preview_fd, preview_tmp_str = tempfile.mkstemp(suffix=source_path.suffix)
    os.close(preview_fd)
    preview_input = Path(preview_tmp_str)
    preview_output: Path | None = None
    succeeded = False
    diagnostic: str | None = None

    try:
        preview_output = _create_temp_output(preview_input.parent, source_path.suffix)
        shutil.copy(source_path, preview_input)
        pipeline._do_scrub_pipeline(
            preview_input,
            preview_output,
            paranoia=paranoia,
            copyright_text=copyright_text,
            comment_text=comment_text,
        )
        _audit_scrubbed_output(
            preview_output,
            paranoia,
            copyright_text,
            comment_text, ctx=ctx
        )
        if show_tags_mode in {"before", "both"}:
            print_tags(source_path, label="before", ctx=ctx)
        if show_tags_mode in {"after", "both"}:
            print_tags(preview_output, label="after", ctx=ctx)
        succeeded = True
    except (OSError, RuntimeError, ValueError) as exc:
        diagnostic = f"Preview scrub failed: {exc}"
        print(f"❌ {diagnostic}")
    finally:
        preview_input.unlink(missing_ok=True)
        if preview_output is not None:
            preview_output.unlink(missing_ok=True)

    if succeeded:
        print(
            f"📊 Preview complete for {_format_path_with_host(source_path, ctx=ctx)} "
            "— original file was not modified."
        )
        return FileOutcome(
            input_path=source_path,
            input_classification=InputClassification.ELIGIBLE_JPEG,
            kind=OutcomeKind.PREVIEWED,
            reason_code="preview_audited",
            phase=ProcessingPhase.VERIFICATION,
            intended_output_path=intended_output_path,
        )
    return FileOutcome(
        input_path=source_path,
        input_classification=InputClassification.ELIGIBLE_JPEG,
        kind=OutcomeKind.FAILED,
        reason_code="preview_failed",
        phase=ProcessingPhase.VERIFICATION,
        intended_output_path=intended_output_path,
        diagnostic=diagnostic or "Preview scrub failed without a diagnostic",
    )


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

