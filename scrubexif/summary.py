# SPDX-License-Identifier: GPL-3.0-or-later
"""Run results and summary structs for scrubexif."""

from __future__ import annotations

import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import NoReturn

from .outcomes import (
    DuplicateDisposition,
    FileOutcome,
    InputClassification,
    OutcomeKind,
    ProcessingPhase,
    RunFailure,
    RunReport,
    SourceDisposition,
    validate_reason_code,
)

# ----------------------------
# Results and summary structs
# ----------------------------

_SUMMARY_SCHEMA_VERSION = 2
_SUMMARY_COUNTER_FIELDS = (
    "total",
    "jpeg_total",
    "scrubbed",
    "duplicates_handled",
    "unsupported",
    "planned",
    "previewed",
    "skipped",
    "failed",
    "errors",
    "verified_duplicates",
    "duplicates_deleted",
    "duplicates_moved",
    "duplicates_unchanged",
    "duplicates_missing",
    "published",
    "run_errors",
    "interrupted",
    "examined",
)

_SCRUB_RESULT_REASON_KINDS = MappingProxyType({
    "destination_appeared": OutcomeKind.FAILED,
    "destination_collision": OutcomeKind.FAILED,
    "destination_symlink": OutcomeKind.FAILED,
    "duplicate_deleted": OutcomeKind.DUPLICATE_HANDLED,
    "duplicate_delete_failed": OutcomeKind.FAILED,
    "duplicate_move_failed": OutcomeKind.FAILED,
    "duplicate_moved": OutcomeKind.DUPLICATE_HANDLED,
    "duplicate_policy_rejected": OutcomeKind.FAILED,
    "duplicate_unchanged": OutcomeKind.DUPLICATE_HANDLED,
    "existing_output_check_planned": OutcomeKind.PLANNED,
    "existing_output_changed": OutcomeKind.FAILED,
    "existing_output_unsafe": OutcomeKind.FAILED,
    "filesystem_error": OutcomeKind.FAILED,
    "output_published": OutcomeKind.SCRUBBED,
    "permission_denied": OutcomeKind.FAILED,
    "publication_cleanup_failed": OutcomeKind.FAILED,
    "rename_destination_appeared": OutcomeKind.FAILED,
    "rename_destination_conflict": OutcomeKind.FAILED,
    "rename_destination_symlink": OutcomeKind.FAILED,
    "rename_planning_failed": OutcomeKind.FAILED,
    "rename_publication_conflict": OutcomeKind.FAILED,
    "rename_reassignment_failed": OutcomeKind.FAILED,
    "renamed_source_removal_failed": OutcomeKind.FAILED,
    "scrub_failed": OutcomeKind.FAILED,
    "scrub_planned": OutcomeKind.PLANNED,
    "source_deletion_failed": OutcomeKind.FAILED,
    "source_changed_during_processing": OutcomeKind.FAILED,
    "source_unavailable": OutcomeKind.FAILED,
    "storage_full": OutcomeKind.FAILED,
    "temp_dir_creation_failed": OutcomeKind.FAILED,
    "temporary_storage_failed": OutcomeKind.FAILED,
    "tool_missing": OutcomeKind.FAILED,
    "tool_terminated": OutcomeKind.FAILED,
    "tool_timeout": OutcomeKind.FAILED,
})


class ControlledRunExit(SystemExit):
    """Carry one validated operational failure to the CLI runner.

    Args:
        failure: Run-level failure that must be recorded before final reporting.

    Raises:
        ValueError: If failure is not a RunFailure.
    """

    def __init__(self, failure: RunFailure) -> None:
        """Initialize a controlled nonzero exit.

        Args:
            failure: Run-level failure that must be recorded before reporting.

        Raises:
            ValueError: If failure is not a RunFailure.
        """
        if not isinstance(failure, RunFailure):
            raise ValueError("failure must be a RunFailure")
        self.failure = failure
        super().__init__(1)


def _abort_run(
    reason_code: str,
    phase: ProcessingPhase,
    diagnostic: str,
    *,
    input_path: Path | None = None,
) -> NoReturn:
    """Report and raise one controlled operational failure.

    Args:
        reason_code: Stable machine-readable failure reason.
        phase: Processing boundary where the failure occurred.
        diagnostic: Human-readable failure context without an icon prefix.
        input_path: Related path when one can be identified safely.

    Raises:
        ControlledRunExit: Always, carrying the validated run failure.
    """
    failure = RunFailure(
        reason_code=reason_code,
        phase=phase,
        diagnostic=diagnostic,
        input_path=input_path,
    )
    print(f"❌ {diagnostic}", file=sys.stderr)
    raise ControlledRunExit(failure)


@dataclass(frozen=True, slots=True)
class ScrubResult:
    """Describe the typed result returned by one scrub operation.

    This result is intentionally operation-scoped. A mode may still need to
    perform source finalization before constructing the terminal FileOutcome.

    Args:
        input_path: Source JPEG passed to the scrub operation.
        output_path: Intended, published, or verified output path when known.
        kind: Typed operation outcome.
        reason_code: Stable machine-readable explanation for the outcome.
        error_message: Human-readable diagnostic for a failed outcome.
        duplicate_path: Final archive path after moving a duplicate or collision.

    Raises:
        ValueError: If a field or field combination is invalid.
    """

    input_path: Path
    output_path: Path | None
    kind: OutcomeKind
    reason_code: str
    error_message: str | None = None
    duplicate_path: Path | None = None

    def __post_init__(self) -> None:
        """Validate the typed operation result.

        Raises:
            ValueError: If a field or field combination is invalid.
        """
        self._validate_path("input_path", self.input_path, required=True)
        self._validate_path("output_path", self.output_path, required=False)
        self._validate_path("duplicate_path", self.duplicate_path, required=False)
        if not isinstance(self.kind, OutcomeKind):
            raise ValueError("kind must be an OutcomeKind")
        validate_reason_code(self.reason_code)
        expected_kind = _SCRUB_RESULT_REASON_KINDS.get(self.reason_code)
        if expected_kind is None:
            raise ValueError(f"unsupported scrub result reason: {self.reason_code}")
        if self.kind is not expected_kind:
            raise ValueError(
                f"reason {self.reason_code} requires outcome {expected_kind.value}"
            )
        if self.kind in {
            OutcomeKind.SCRUBBED,
            OutcomeKind.DUPLICATE_HANDLED,
            OutcomeKind.PLANNED,
        } and self.output_path is None:
            raise ValueError(f"a {self.kind.value} scrub result requires output_path")
        if self.kind is OutcomeKind.FAILED:
            if not isinstance(self.error_message, str) or not self.error_message.strip():
                raise ValueError("a FAILED scrub result requires an error message")
        elif self.error_message is not None:
            raise ValueError("only a FAILED scrub result may have an error message")
        if self.duplicate_path is not None and self.reason_code not in {
            "destination_collision",
            "duplicate_moved",
        }:
            raise ValueError(
                "duplicate_path requires a moved duplicate or collision result"
            )
        if self.reason_code == "duplicate_moved" and self.duplicate_path is None:
            raise ValueError("duplicate_moved requires duplicate_path")

    @staticmethod
    def _validate_path(name: str, path: Path | None, required: bool) -> None:
        """Validate one result path without consulting filesystem state.

        Args:
            name: Field name used in validation messages.
            path: Candidate path.
            required: Whether None must be rejected.

        Returns:
            None.

        Raises:
            ValueError: If the path is missing or invalid.
        """
        if path is None:
            if required:
                raise ValueError(f"{name} must be a pathlib.Path")
            return
        if not isinstance(path, Path):
            raise ValueError(f"{name} must be a pathlib.Path or None")
        if not path.name or "\x00" in str(path):
            raise ValueError(f"{name} must identify a valid file path")

    def __repr__(self) -> str:
        """Return a concise diagnostic representation.

        Returns:
            String containing outcome, reason, paths, and error presence.
        """
        return (
            f"ScrubResult(kind={self.kind.value!r}, "
            f"reason={self.reason_code!r}, "
            f"input={self.input_path.name}, "
            f"output={self.output_path.name if self.output_path else 'n/a'}, "
            f"error={bool(self.error_message)})"
        )


@dataclass(frozen=True, slots=True)
class DiscoveredInput:
    """Describe one regular input observed by the unified discovery pass.

    Args:
        path: Normalized non-symlink pathname retained for processing.
        path_key: Normalized resolved pathname used only for path deduplication.
        classification: JPEG-candidate or unsupported-file classification.
        filesystem_identity: Captured ``(st_dev, st_ino)`` pair when reliable.
        skip_reason: Discovery reason when an eligible JPEG is not admitted.

    Raises:
        ValueError: If a field or field combination is invalid.
    """

    path: Path
    path_key: str
    classification: InputClassification
    filesystem_identity: tuple[int, int] | None
    skip_reason: str | None = None

    def __post_init__(self) -> None:
        """Validate the immutable discovery observation.

        Raises:
            ValueError: If a field or field combination is invalid.
        """
        if not isinstance(self.path, Path) or not self.path.name:
            raise ValueError("path must identify a file")
        if not isinstance(self.path_key, str) or not self.path_key:
            raise ValueError("path_key must be a non-empty string")
        if not isinstance(self.classification, InputClassification):
            raise ValueError("classification must be an InputClassification")
        if self.filesystem_identity is not None and (
            not isinstance(self.filesystem_identity, tuple)
            or len(self.filesystem_identity) != 2
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
                for value in self.filesystem_identity
            )
        ):
            raise ValueError(
                "filesystem_identity must contain non-negative device and inode"
            )
        if self.skip_reason is not None:
            validate_reason_code(self.skip_reason)
            if self.classification is not InputClassification.ELIGIBLE_JPEG:
                raise ValueError("only an eligible JPEG may have a skip_reason")

    @property
    def admitted(self) -> bool:
        """Return whether this JPEG consumes one processing-limit slot.

        Returns:
            True for an eligible JPEG admitted for an operation attempt.
        """
        return (
            self.classification is InputClassification.ELIGIBLE_JPEG
            and self.skip_reason is None
        )


def _scrub_result_to_file_outcome(
    result: ScrubResult,
    source_disposition: SourceDisposition | None = None,
) -> FileOutcome:
    """Convert one operation result into a terminal file outcome.

    Args:
        result: Validated result returned by ``scrub_file``.
        source_disposition: Observed final source disposition when the caller
            completed additional source finalization.

    Returns:
        Validated terminal outcome ready for ``RunReport.record``.

    Raises:
        ValueError: If result or source_disposition has an invalid type.
    """
    if not isinstance(result, ScrubResult):
        raise ValueError("result must be a ScrubResult")
    if source_disposition is not None and not isinstance(
        source_disposition,
        SourceDisposition,
    ):
        raise ValueError("source_disposition must be a SourceDisposition or None")

    duplicate_reasons = {
        "duplicate_deleted",
        "duplicate_delete_failed",
        "duplicate_move_failed",
        "duplicate_moved",
        "duplicate_policy_rejected",
        "duplicate_unchanged",
    }
    post_publication_reasons = {
        "renamed_source_removal_failed",
        "source_deletion_failed",
    }
    publication_cleanup_reasons = {
        "publication_cleanup_failed",
    }
    phase = ProcessingPhase.SCRUB
    if result.kind is OutcomeKind.PLANNED or result.reason_code in {
        "rename_destination_conflict",
        "rename_destination_symlink",
        "rename_planning_failed",
        "rename_reassignment_failed",
    }:
        phase = ProcessingPhase.PLANNING
    elif result.reason_code in duplicate_reasons:
        phase = ProcessingPhase.DUPLICATE_HANDLING
    elif result.reason_code in {
        "destination_collision",
        "existing_output_unsafe",
    }:
        phase = ProcessingPhase.VERIFICATION
    elif (
        result.reason_code in publication_cleanup_reasons
        or result.kind is OutcomeKind.SCRUBBED
        or result.reason_code in {
            "destination_appeared",
            "destination_symlink",
            "rename_destination_appeared",
            "rename_publication_conflict",
        }
    ):
        phase = ProcessingPhase.PUBLICATION
    if result.reason_code in post_publication_reasons:
        phase = ProcessingPhase.SOURCE_FINALIZATION

    observed_source = source_disposition
    if observed_source is None:
        observed_source = SourceDisposition.UNCHANGED
        if result.reason_code == "duplicate_deleted":
            observed_source = SourceDisposition.DELETED
        elif result.reason_code == "duplicate_moved":
            observed_source = SourceDisposition.MOVED
        elif (
            result.kind is OutcomeKind.SCRUBBED
            and result.output_path is not None
            and result.output_path.absolute() != result.input_path.absolute()
            and result.output_path.parent.absolute()
            == result.input_path.parent.absolute()
        ):
            observed_source = SourceDisposition.DELETED
        elif result.reason_code == "destination_collision" and result.duplicate_path:
            observed_source = SourceDisposition.MOVED

    duplicate_verified = result.reason_code in duplicate_reasons
    duplicate_disposition: DuplicateDisposition | None = None
    if duplicate_verified:
        duplicate_disposition = DuplicateDisposition(observed_source.value)

    published = (
        result.kind is OutcomeKind.SCRUBBED
        or result.reason_code in post_publication_reasons
        or result.reason_code in publication_cleanup_reasons
    )
    actual_output_path = None
    if published or duplicate_verified:
        actual_output_path = result.output_path

    return FileOutcome(
        input_path=result.input_path,
        input_classification=InputClassification.ELIGIBLE_JPEG,
        kind=result.kind,
        reason_code=result.reason_code,
        phase=phase,
        intended_output_path=result.output_path,
        actual_output_path=actual_output_path,
        published=published,
        duplicate_verified=duplicate_verified,
        source_disposition=observed_source,
        duplicate_disposition=duplicate_disposition,
        diagnostic=result.error_message,
    )


def _format_machine_summary(counts: dict[str, int], duration: float) -> str:
    """Format one complete schema-2 machine-readable summary.

    Args:
        counts: Validated `RunReport` counter snapshot.
        duration: Non-negative elapsed run time in seconds.

    Returns:
        Stable single-line schema-2 summary.

    Raises:
        ValueError: If counters or duration do not match the schema contract.
    """
    if not isinstance(counts, dict):
        raise ValueError("summary counts must be a dictionary")
    expected_fields = set(_SUMMARY_COUNTER_FIELDS)
    actual_fields = set(counts)
    if actual_fields != expected_fields:
        missing = sorted(expected_fields - actual_fields)
        unexpected = sorted(actual_fields - expected_fields)
        raise ValueError(
            f"summary counter fields do not match schema 2; "
            f"missing={missing}, unexpected={unexpected}"
        )
    if any(
        not isinstance(counts[field], int)
        or isinstance(counts[field], bool)
        or counts[field] < 0
        for field in _SUMMARY_COUNTER_FIELDS
    ):
        raise ValueError("summary counters must be non-negative integers")
    if (
        not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or not math.isfinite(duration)
        or duration < 0
    ):
        raise ValueError("summary duration must be a finite non-negative number")

    fields = [f"schema={_SUMMARY_SCHEMA_VERSION}"]
    fields.extend(f"{name}={counts[name]}" for name in _SUMMARY_COUNTER_FIELDS)
    fields.append(f"duration={duration:.3f}")
    return f"SCRUBEXIF_SUMMARY {' '.join(fields)}"


class ScrubSummary:
    """Present human and schema-2 summaries backed by one `RunReport`."""

    __slots__ = ("_report", "started_at")

    def __init__(self, report: RunReport | None = None) -> None:
        """Initialize a summary for one invocation.

        Args:
            report: Optional fresh report owned by the current invocation.

        Raises:
            ValueError: If report is not a RunReport.
        """
        if report is not None and not isinstance(report, RunReport):
            raise ValueError("report must be a RunReport or None")
        self._report = report if report is not None else RunReport()
        self.started_at = time.monotonic()

    @property
    def report(self) -> RunReport:
        """Return the underlying typed run report.

        Returns:
            Report that owns all accounting state for this invocation.
        """
        return self._report

    @property
    def total(self) -> int:
        """Return the JPEG-only total.

        Returns:
            Number of eligible JPEG inputs with terminal outcomes.
        """
        return self._report.total

    @property
    def scrubbed(self) -> int:
        """Return the successful-scrub count.

        Returns:
            Number of inputs whose complete scrub operation succeeded.
        """
        return self._report.scrubbed

    @property
    def skipped(self) -> int:
        """Return the skipped-input count.

        Returns:
            Number of eligible JPEG inputs deliberately excluded.
        """
        return self._report.skipped

    @property
    def duplicates_deleted(self) -> int:
        """Return the deleted verified-duplicate count.

        Returns:
            Number of verified duplicate sources deleted.
        """
        return self._report.duplicates_deleted

    @property
    def duplicates_moved(self) -> int:
        """Return the moved verified-duplicate count.

        Returns:
            Number of verified duplicate sources moved.
        """
        return self._report.duplicates_moved

    @property
    def errors(self) -> int:
        """Return the aggregate error count.

        Returns:
            Sum of failed inputs and run-level failures.
        """
        return self._report.errors

    @property
    def unsupported(self) -> int:
        """Return the unsupported-file count.

        Returns:
            Number of unsupported regular-file inputs.
        """
        return self._report.unsupported

    @property
    def examined(self) -> int:
        """Return the number of supported and unsupported files examined.

        Returns:
            Sum of JPEG candidates and unsupported regular files.
        """
        return self._report.examined

    def record(self, outcome: FileOutcome) -> None:
        """Record one terminal outcome through the sole accounting writer.

        Args:
            outcome: Validated terminal file outcome.

        Returns:
            None.

        Raises:
            ValueError: If the outcome is invalid or repeats an input path.
        """
        self._report.record(outcome)

    def begin_input(self, path: Path) -> None:
        """Mark one admitted JPEG as currently being processed.

        Args:
            path: Classified eligible JPEG entering the processing lifecycle.

        Returns:
            None.

        Raises:
            ValueError: If path is invalid.
            RunReportValidationError: If another input is already active.
        """
        self._report.begin_input(path)

    def record_interrupted_active_input(self, diagnostic: str) -> bool:
        """Record the active JPEG as failed before reporting an interruption.

        Args:
            diagnostic: Human-readable interruption context.

        Returns:
            True when an active input was recorded as failed; otherwise False.

        Raises:
            ValueError: If diagnostic is invalid.
            RunReportValidationError: If the interrupted outcome cannot be
                reconciled with the existing report.
        """
        return self._report.record_interrupted_active_input(diagnostic)

    def update(self, result: ScrubResult) -> None:
        """Add one JPEG processing result to the summary.

        Args:
            result: Completed JPEG processing result.

        Returns:
            None.
        """
        self.record(_scrub_result_to_file_outcome(result))

    def print(self) -> None:
        """Print human-readable and machine-readable run summaries.

        Returns:
            None.
        """
        duration = time.monotonic() - self.started_at
        counts = self._report.counts()
        machine_summary = _format_machine_summary(counts, duration)
        print("📊 Summary:")
        print(f"  Total JPEGs found        : {counts['jpeg_total']}")
        print(f"  Successfully scrubbed    : {counts['scrubbed']}")
        print(f"  Duplicates handled       : {counts['duplicates_handled']}")
        print(f"  Dry-run plans            : {counts['planned']}")
        print(f"  Previews completed       : {counts['previewed']}")
        print(f"  Skipped                  : {counts['skipped']}")
        print(f"  Failed inputs            : {counts['failed']}")
        print(f"  Run errors               : {counts['run_errors']}")
        print(f"  Errors                   : {counts['errors']}")
        print(f"  Unsupported files        : {counts['unsupported']}")
        print(f"  Outputs published        : {counts['published']}")
        print(f"  Verified duplicates      : {counts['verified_duplicates']}")
        print(f"  Files examined           : {counts['examined']}")
        if counts["duplicates_deleted"]:
            print(f"  Duplicates deleted       : {counts['duplicates_deleted']}")
        if counts["duplicates_moved"]:
            print(f"  Duplicates moved         : {counts['duplicates_moved']}")
        if counts["duplicates_unchanged"]:
            print(f"  Duplicates unchanged     : {counts['duplicates_unchanged']}")
        if counts["duplicates_missing"]:
            print(f"  Duplicates missing       : {counts['duplicates_missing']}")
        print(f"  Duration                 : {duration:.2f}s")
        print(machine_summary)


