#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Backwards-compatible re-export surface for scrubexif.

The implementation now lives in focused modules. This module re-exports
the historical public and test-facing names so existing imports and
``scrub.X`` attribute access keep working.
"""

from .__about__ import (
    __license__ as __license__,
)
from .__about__ import (
    __version__ as __version__,
)
from .cli import (
    _emit_final_summary as _emit_final_summary,
)
from .cli import (
    _execute_operational_run as _execute_operational_run,
)
from .cli import (
    _non_negative_integer as _non_negative_integer,
)
from .cli import (
    _positive_float as _positive_float,
)
from .cli import (
    _positive_integer as _positive_integer,
)
from .cli import (
    _run as _run,
)
from .cli import (
    _run_inner as _run_inner,
)
from .cli import (
    main as main,
)
from .cli import (
    require_force_for_root as require_force_for_root,
)
from .context import (
    ScrubContext as ScrubContext,
)
from .context import (
    default_context as default_context,
)
from .discovery import (
    _build_rename_plan_or_exit as _build_rename_plan_or_exit,
)
from .discovery import (
    _discover_inputs as _discover_inputs,
)
from .discovery import (
    _discovery_revalidation_failure as _discovery_revalidation_failure,
)
from .discovery import (
    _filesystem_identity as _filesystem_identity,
)
from .discovery import (
    _finalize_auto_result as _finalize_auto_result,
)
from .discovery import (
    _is_pipeline_path as _is_pipeline_path,
)
from .discovery import (
    _iter_regular_files_in_dir as _iter_regular_files_in_dir,
)
from .discovery import (
    _iter_revalidated_paths as _iter_revalidated_paths,
)
from .discovery import (
    _iter_scope_regular_paths as _iter_scope_regular_paths,
)
from .discovery import (
    _normalized_discovery_path as _normalized_discovery_path,
)
from .discovery import (
    _planned_outcome as _planned_outcome,
)
from .discovery import (
    _record_discovery_outcomes as _record_discovery_outcomes,
)
from .discovery import (
    _revalidate_or_record as _revalidate_or_record,
)
from .discovery import (
    _skipped_outcome as _skipped_outcome,
)
from .discovery import (
    _unsupported_outcome as _unsupported_outcome,
)
from .discovery import (
    find_jpegs_in_dir as find_jpegs_in_dir,
)
from .discovery import (
    iter_jpegs_in_dir as iter_jpegs_in_dir,
)
from .display import (
    DEBUG_ENV_VARS as DEBUG_ENV_VARS,
)
from .display import (
    print_tags as print_tags,
)
from .display import (
    setup_logger as setup_logger,
)
from .display import (
    show_version as show_version,
)
from .filesystem import (
    is_file_stable as is_file_stable,
)
from .filesystem import (
    is_probably_temp as is_probably_temp,
)
from .jpeg_audit import (
    audit_jpeg as audit_jpeg,
)
from .jpeg_audit import (
    scrubbed_output_violations as scrubbed_output_violations,
)
from .metadata_tools import (
    MAX_COMMENT_BYTES as MAX_COMMENT_BYTES,
)
from .metadata_tools import (
    MAX_COPYRIGHT_BYTES as MAX_COPYRIGHT_BYTES,
)
from .metadata_tools import (
    TAGS_TO_EXTRACT as TAGS_TO_EXTRACT,
)
from .metadata_tools import (
    _canonicalize_paranoia_output as _canonicalize_paranoia_output,
)
from .metadata_tools import (
    _truncate_utf8 as _truncate_utf8,
)
from .metadata_tools import (
    build_tag_writeback_cmd as build_tag_writeback_cmd,
)
from .metadata_tools import (
    check_jpegtran as check_jpegtran,
)
from .metadata_tools import (
    extract_icc_profile as extract_icc_profile,
)
from .metadata_tools import (
    extract_wanted_tags as extract_wanted_tags,
)
from .metadata_tools import (
    run_jpegtran as run_jpegtran,
)
from .modes import (
    _preview_scrub as _preview_scrub,
)
from .modes import (
    auto_scrub as auto_scrub,
)
from .modes import (
    manual_scrub as manual_scrub,
)
from .modes import (
    simple_scrub as simple_scrub,
)
from .outcomes import (
    FileOutcome as FileOutcome,
)
from .outcomes import (
    InputClassification as InputClassification,
)
from .outcomes import (
    OutcomeKind as OutcomeKind,
)
from .outcomes import (
    ProcessingPhase as ProcessingPhase,
)
from .outcomes import (
    RunFailure as RunFailure,
)
from .outcomes import (
    RunReport as RunReport,
)
from .outcomes import (
    RunReportValidationError as RunReportValidationError,
)
from .outcomes import (
    SourceDisposition as SourceDisposition,
)
from .outcomes import (
    validate_reason_code as validate_reason_code,
)
from .paths import (
    FORBIDDEN_OUTPUT_ROOTS as FORBIDDEN_OUTPUT_ROOTS,
)
from .paths import (
    _dirs_same as _dirs_same,
)
from .paths import (
    _format_path_with_host as _format_path_with_host,
)
from .paths import (
    _format_relative_path_with_host as _format_relative_path_with_host,
)
from .paths import (
    _is_forbidden_output_create_path as _is_forbidden_output_create_path,
)
from .paths import (
    _is_path_within as _is_path_within,
)
from .paths import (
    _resolve_mount_source as _resolve_mount_source,
)
from .paths import (
    _resolve_mount_source_from_text as _resolve_mount_source_from_text,
)
from .paths import (
    _resolve_own_host_path as _resolve_own_host_path,
)
from .paths import (
    _unescape_mountinfo as _unescape_mountinfo,
)
from .paths import (
    check_dir_safety as check_dir_safety,
)
from .paths import (
    guard_auto_mode_dirs as guard_auto_mode_dirs,
)
from .paths import (
    resolve_cli_path as resolve_cli_path,
)
from .paths import (
    resolve_output_dir as resolve_output_dir,
)
from .pipeline import (
    _audit_scrubbed_output as _audit_scrubbed_output,
)
from .pipeline import (
    _copy_audited_output_to_destination as _copy_audited_output_to_destination,
)
from .pipeline import (
    _create_temp_output as _create_temp_output,
)
from .pipeline import (
    _do_scrub_pipeline as _do_scrub_pipeline,
)
from .pipeline import (
    _sha256_file as _sha256_file,
)
from .pipeline import (
    scrub_file as scrub_file,
)
from .publication import (
    ArchiveError as ArchiveError,
)
from .publication import (
    PublicationCleanupError as PublicationCleanupError,
)
from .publication import (
    _archive_collision_candidate as _archive_collision_candidate,
)
from .publication import (
    _archive_no_clobber as _archive_no_clobber,
)
from .publication import (
    _publish_no_clobber as _publish_no_clobber,
)
from .rename_planner import (
    DEFAULT_MAX_PLAN_BYTES as DEFAULT_MAX_PLAN_BYTES,
)
from .rename_planner import (
    DEFAULT_MAX_PLAN_FILES as DEFAULT_MAX_PLAN_FILES,
)
from .rename_planner import (
    DEFAULT_MAX_PLAN_SECONDS as DEFAULT_MAX_PLAN_SECONDS,
)
from .rename_planner import (
    MAX_COLLISION_REROLLS as MAX_COLLISION_REROLLS,
)
from .rename_planner import (
    RenamePlan as RenamePlan,
)
from .rename_planner import (
    RenamePlanLimits as RenamePlanLimits,
)
from .rename_planner import (
    RenamePlanningError as RenamePlanningError,
)
from .rename_planner import (
    build_rename_plan as build_rename_plan,
)
from .rename_planner import (
    resolve_unique_destination as resolve_unique_destination,
)
from .renaming import (
    validate_rename_format as validate_rename_format,
)
from .state import (
    StateStore as StateStore,
)
from .state import (
    mark_seen as mark_seen,
)
from .state import (
    prune_state as prune_state,
)
from .state import (
    resolve_state_path as resolve_state_path,
)
from .summary import (
    ControlledRunExit as ControlledRunExit,
)
from .summary import (
    DiscoveredInput as DiscoveredInput,
)
from .summary import (
    ScrubResult as ScrubResult,
)
from .summary import (
    ScrubSummary as ScrubSummary,
)
from .summary import (
    _abort_run as _abort_run,
)
from .summary import (
    _format_machine_summary as _format_machine_summary,
)
from .summary import (
    _scrub_result_to_file_outcome as _scrub_result_to_file_outcome,
)

if __name__ == "__main__":
    raise SystemExit(main())
