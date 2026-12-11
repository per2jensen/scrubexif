# SPDX-License-Identifier: GPL-3.0-or-later
"""Command-line interface and run orchestration."""

import argparse
import contextlib
import io
import logging
import os
import signal
import sys
import tempfile
from pathlib import Path

from . import modes, paths
from .__about__ import __version__
from .context import (
    ScrubContext,
    default_context,
)
from .display import (
    DEBUG_ENV_VARS,
    setup_logger,
    show_version,
)
from .filesystem import (
    remove_stale_scrubexif_entries,
)
from .metadata_tools import (
    check_exiftool,
    check_jpegtran,
)
from .outcomes import (
    ProcessingPhase,
    RunFailure,
    RunReportValidationError,
)
from .rename_planner import (
    DEFAULT_MAX_PLAN_BYTES,
    DEFAULT_MAX_PLAN_FILES,
    DEFAULT_MAX_PLAN_SECONDS,
    RenamePlanLimits,
)
from .renaming import (
    rename_format_uses_datetime,
    validate_rename_format,
)
from .state import (
    StateStore,
    resolve_state_path,
)
from .summary import (
    ControlledRunExit,
    ScrubSummary,
    _abort_run,
)

log = logging.getLogger("scrubexif")


class TerminationRequested(BaseException):
    """Raised by the SIGTERM handler to unwind an interrupted run.

    Inherits BaseException rather than Exception so broad per-file ``except
    Exception`` handlers cannot swallow an interruption and continue the batch.
    """

    def __init__(self, signum: int) -> None:
        """Initialize the interruption with its originating signal number."""
        self.signum = signum
        super().__init__(f"termination signal {signum}")


def _raise_termination(signum: int, frame: object) -> None:
    """Translate SIGTERM into a catchable exception in the main thread."""
    del frame
    raise TerminationRequested(signum)


def require_force_for_root() -> None:
    """Reject root execution unless the explicit override is enabled.

    Returns:
        None.

    Raises:
        ControlledRunExit: If root execution was not explicitly authorized.
    """
    if os.geteuid() == 0 and os.environ.get("ALLOW_ROOT") != "1":
        _abort_run(
            "root_execution_not_allowed",
            ProcessingPhase.PREFLIGHT,
            "Running as root is not allowed unless ALLOW_ROOT=1 is set.",
        )


# CLI

def _emit_final_summary(summary: ScrubSummary) -> bool:
    """Validate and emit exactly one final report representation.

    Args:
        summary: Invocation summary owned by the runner.

    Returns:
        True when the normal summary was valid and emitted; otherwise False.
    """
    if not isinstance(summary, ScrubSummary):
        raise ValueError("summary must be a ScrubSummary")
    try:
        summary.print()
    except (RunReportValidationError, ValueError) as exc:
        print(f"❌ Summary validation failed: {exc}", file=sys.stderr)
        print("SCRUBEXIF_SUMMARY_ERROR reason=summary_validation_failed")
        return False
    return True


def _execute_operational_run(
    args: argparse.Namespace,
    summary: ScrubSummary,
) -> int:
    """Execute one operational invocation and own its final report.

    Args:
        args: Parsed operational command-line arguments.
        summary: Fresh invocation summary created by the runner.

    Returns:
        Zero on complete success, 130 on SIGINT, 143 on SIGTERM, and one on any
        other recorded or summary-validation failure.

    Raises:
        Exception: Re-raises unexpected defects after recording and reporting
            the aborted run.
        ValueError: If an entry argument has the wrong type.
    """
    if not isinstance(args, argparse.Namespace):
        raise ValueError("args must be an argparse.Namespace")
    if not isinstance(summary, ScrubSummary):
        raise ValueError("summary must be a ScrubSummary")

    interruption_status: int | None = None
    previous_handler = signal.signal(signal.SIGTERM, _raise_termination)
    try:
        try:
            _run_inner(args, summary)
        except ControlledRunExit as exc:
            summary.report.record_run_failure(exc.failure)
        except TerminationRequested:
            diagnostic = "Run terminated by SIGTERM"
            print(f"❌ {diagnostic}", file=sys.stderr)
            summary.record_interrupted_active_input(
                f"{diagnostic} while the input was being processed"
            )
            summary.report.record_run_failure(
                RunFailure(
                    reason_code="run_interrupted",
                    phase=ProcessingPhase.SCRUB,
                    diagnostic=diagnostic,
                    interrupted=True,
                )
            )
            interruption_status = 143
        except KeyboardInterrupt:
            diagnostic = "Run interrupted by the user"
            print(f"❌ {diagnostic}", file=sys.stderr)
            summary.record_interrupted_active_input(
                f"{diagnostic} while the input was being processed"
            )
            summary.report.record_run_failure(
                RunFailure(
                    reason_code="run_interrupted",
                    phase=ProcessingPhase.SCRUB,
                    diagnostic=diagnostic,
                    interrupted=True,
                )
            )
            interruption_status = 130
        except SystemExit as exc:
            status = exc.code if isinstance(exc.code, int) else 1
            diagnostic = (
                "Operational component exited without a typed failure "
                f"(status={status})"
            )
            print(f"❌ {diagnostic}", file=sys.stderr)
            summary.report.record_run_failure(
                RunFailure(
                    reason_code="untyped_operational_exit",
                    phase=ProcessingPhase.PREFLIGHT,
                    diagnostic=diagnostic,
                )
            )
        except Exception as exc:
            diagnostic = f"Unexpected {type(exc).__name__}: {exc}"
            log.exception("Unexpected operational failure: %s", exc)
            print(f"❌ {diagnostic}", file=sys.stderr)
            summary.report.record_run_failure(
                RunFailure(
                    reason_code="unexpected_operational_failure",
                    phase=ProcessingPhase.SCRUB,
                    diagnostic=diagnostic,
                )
            )
            _emit_final_summary(summary)
            raise
    finally:
        signal.signal(signal.SIGTERM, previous_handler)

    if not _emit_final_summary(summary):
        return 1
    if summary.report.interrupted:
        return interruption_status if interruption_status is not None else 130
    return 1 if summary.report.errors else 0


def _run(args: argparse.Namespace) -> int:
    """Run parsed CLI arguments with reporting and quiet-mode guarantees.

    Args:
        args: Parsed command-line arguments.

    Returns:
        Process exit status for the invocation.

    Raises:
        Exception: Re-raises unexpected operational defects after reporting.
        ValueError: If args is not an argparse.Namespace.
    """
    if not isinstance(args, argparse.Namespace):
        raise ValueError("args must be an argparse.Namespace")
    if args.version:
        show_version()
        return 0

    summary = ScrubSummary()
    if not args.quiet:
        return _execute_operational_run(args, summary)

    args.log_level = "crit"
    args.debug = False
    output_buffer = io.StringIO()
    try:
        with (
            contextlib.redirect_stdout(output_buffer),
            contextlib.redirect_stderr(output_buffer),
        ):
            exit_code = _execute_operational_run(args, summary)
    except Exception:
        sys.stderr.write(output_buffer.getvalue())
        raise
    if exit_code != 0:
        sys.stderr.write(output_buffer.getvalue())
    return exit_code


def _run_inner(args: argparse.Namespace, summary: ScrubSummary) -> None:
    """Perform one invocation without owning final reporting or exit status.

    Args:
        args: Parsed operational command-line arguments.
        summary: Invocation summary owned by the outer runner.

    Returns:
        None.

    Raises:
        ControlledRunExit: If a controlled operational failure occurs.
        ValueError: If an entry argument has the wrong type.
    """
    if not isinstance(args, argparse.Namespace):
        raise ValueError("args must be an argparse.Namespace")
    if not isinstance(summary, ScrubSummary):
        raise ValueError("summary must be a ScrubSummary")

    require_force_for_root()
    if args.debug:
        args.log_level = "debug"

    setup_logger(args.log_level)
    environment_warnings = getattr(args, "environment_warnings", ())
    if not isinstance(environment_warnings, (list, tuple)):
        raise ValueError("environment_warnings must be a list or tuple")
    for warning in environment_warnings:
        if not isinstance(warning, str) or not warning.strip():
            raise ValueError("environment_warnings must contain non-empty strings")
        log.warning("%s", warning)
    log.info("scrubexif %s", __version__)

    ctx = default_context()
    ctx = ScrubContext(
        photos_root=ctx.photos_root,
        input_dir=ctx.input_dir,
        output_dir=(
            paths.resolve_output_dir(args.output, ctx=ctx)
            if args.output
            else ctx.output_dir
        ),
        processed_dir=ctx.processed_dir,
        errors_dir=ctx.errors_dir,
        show_container_paths=args.show_container_paths,
    )
    stale_roots = [
        ctx.input_dir,
        ctx.output_dir,
        ctx.processed_dir,
        ctx.errors_dir,
    ]
    try:
        stale_roots.insert(0, Path(tempfile.gettempdir()))
    except OSError as exc:
        log.warning(
            "Could not resolve the system temporary directory; "
            "skipping its stale-entry scan: %s",
            exc,
        )
    remove_stale_scrubexif_entries(stale_roots)

    if log.isEnabledFor(logging.DEBUG):
        log.debug("Debug logging enabled")
        formatted_args: dict[str, object] = {}
        for key, value in vars(args).items():
            if isinstance(value, Path):
                formatted_args[key] = str(value)
            elif isinstance(value, list):
                formatted_args[key] = [
                    str(v) if isinstance(v, Path) else v for v in value
                ]
            else:
                formatted_args[key] = value
        log.debug("CLI arguments: %s", formatted_args)
        env_snapshot = {name: os.getenv(name) for name in DEBUG_ENV_VARS}
        log.debug("Environment snapshot: %s", env_snapshot)

    # Resolve/override state-file from CLI
    state_store = StateStore(resolve_state_path(args.state_file))
    state_store.cleanup_stale_temporary_files()

    check_jpegtran()

    # Resolve effective rename format: explicit --rename beats --paranoia default.
    rename_format: str | None = args.rename
    if rename_format is None and args.paranoia:
        rename_format = "%r8"
    if rename_format is not None:
        try:
            validate_rename_format(rename_format)
        except SystemExit as exc:
            failure = RunFailure(
                reason_code="invalid_rename_format",
                phase=ProcessingPhase.PREFLIGHT,
                diagnostic="Rename format validation failed",
            )
            raise ControlledRunExit(failure) from exc
    rename_counter: dict[str, int] = {"n": 0}
    rename_plan_limits = RenamePlanLimits(
        max_files=args.rename_plan_max_files,
        max_seconds=args.rename_plan_timeout_seconds,
        max_database_bytes=args.rename_plan_max_mib * 1024 * 1024,
    )

    # Paranoia mode deliberately restores no user-supplied metadata, so stamps
    # are incompatible even though a canonical JFIF structural header remains.
    if args.paranoia and (args.copyright or args.comment):
        _abort_run(
            "invalid_option_combination",
            ProcessingPhase.PREFLIGHT,
            "--paranoia does not restore stamped metadata. --copyright and --comment "
            "cannot be combined with --paranoia.",
        )

    # Mode sanity checks
    if args.clean_inline and args.from_input:
        _abort_run(
            "invalid_option_combination",
            ProcessingPhase.PREFLIGHT,
            "--clean-inline and --from-input cannot be used together.",
        )
    if args.output and args.clean_inline:
        _abort_run(
            "invalid_option_combination",
            ProcessingPhase.PREFLIGHT,
            "--output cannot be used with --clean-inline.",
        )
    if args.output and args.from_input:
        _abort_run(
            "invalid_option_combination",
            ProcessingPhase.PREFLIGHT,
            "--output cannot be used with --from-input.",
        )
    if args.preview and args.from_input:
        _abort_run(
            "invalid_option_combination",
            ProcessingPhase.PREFLIGHT,
            "--preview cannot be used with --from-input auto mode.",
        )

    # Emit the *exact* banner lines tests expect
    if state_store.path is None:
        print("🔎 [INFO] State path: disabled")
        print("🔎 [INFO] State disabled: using mtime-only stability.")
    else:
        print(f"🔎 [INFO] State path: {state_store.path}")

    if args.preview and args.show_tags is None:
        args.show_tags = "both"

    if (
        not args.paranoia
        or args.show_tags is not None
        or (rename_format is not None and rename_format_uses_datetime(rename_format))
    ):
        check_exiftool()

    if args.from_input:
        paths.guard_auto_mode_dirs(args.on_duplicate, ctx=ctx)
        modes.auto_scrub(
            summary=summary,
            state_store=state_store,
            dry_run=args.dry_run,
            delete_original=args.delete_original,
            show_tags_mode=args.show_tags,
            paranoia=args.paranoia,
            max_files=args.max_files,
            on_duplicate=args.on_duplicate,
            stable_seconds=args.stable_seconds,
            copyright_text=args.copyright,
            comment_text=args.comment,
            rename_format=rename_format,
            rename_counter=rename_counter,
            rename_plan_limits=rename_plan_limits, ctx=ctx
        )
    elif args.clean_inline:
        if args.files:
            resolved_files = [paths.resolve_cli_path(f, ctx=ctx) for f in args.files]
        else:
            resolved_files = [ctx.photos_root]

        modes.manual_scrub(
            resolved_files,
            summary=summary,
            recursive=args.recursive,
            dry_run=args.dry_run,
            show_tags_mode=args.show_tags,
            paranoia=args.paranoia,
            max_files=args.max_files,
            preview=args.preview,
            copyright_text=args.copyright,
            comment_text=args.comment,
            rename_format=rename_format,
            rename_counter=rename_counter,
            rename_plan_limits=rename_plan_limits, ctx=ctx
        )
    else:
        resolved_explicit = (
            [paths.resolve_cli_path(f, ctx=ctx) for f in args.files] if args.files else None
        )
        modes.simple_scrub(
            summary=summary,
            recursive=args.recursive,
            dry_run=args.dry_run,
            preview=args.preview,
            show_tags_mode=args.show_tags,
            paranoia=args.paranoia,
            max_files=args.max_files,
            output_explicit=bool(args.output),
            copyright_text=args.copyright,
            comment_text=args.comment,
            rename_format=rename_format,
            rename_counter=rename_counter,
            rename_plan_limits=rename_plan_limits,
            explicit_files=resolved_explicit, ctx=ctx
        )

    return


def _positive_integer(raw_value: str) -> int:
    """Parse a strictly positive command-line integer.

    Args:
        raw_value: Raw argparse value.

    Returns:
        Positive integer.

    Raises:
        argparse.ArgumentTypeError: If the value is not a positive integer.
    """
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be an integer") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return value


def _non_negative_integer(raw_value: str) -> int:
    """Parse a non-negative command-line integer.

    Args:
        raw_value: Raw argparse value.

    Returns:
        Integer greater than or equal to zero.

    Raises:
        argparse.ArgumentTypeError: If the value is not a non-negative integer.
    """
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be an integer") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("value must be zero or greater")
    return value


def _positive_float(raw_value: str) -> float:
    """Parse a strictly positive command-line number.

    Args:
        raw_value: Raw argparse value.

    Returns:
        Positive floating-point number.

    Raises:
        argparse.ArgumentTypeError: If the value is not positive and finite.
    """
    try:
        value = float(raw_value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("value must be a number") from exc
    if not value > 0 or not value < float("inf"):
        raise argparse.ArgumentTypeError("value must be positive and finite")
    return value


_ON_DUPLICATE_CHOICES = ("move", "fail", "delete")
_DEFAULT_STABLE_SECONDS = 120
_DEFAULT_DUPLICATE_POLICY = "move"


def _env_stable_seconds(warnings: list[str] | None = None) -> int:
    """Resolve the SCRUBEXIF_STABLE_SECONDS default with safe fallback.

    Args:
        warnings: Optional fresh list that receives a diagnostic when fallback
            behavior is required.

    Returns:
        Non-negative stability window from the environment or the default.

    Raises:
        ValueError: If warnings is not a list or None.
    """
    if warnings is not None and not isinstance(warnings, list):
        raise ValueError("warnings must be a list or None")
    raw = os.getenv("SCRUBEXIF_STABLE_SECONDS", str(_DEFAULT_STABLE_SECONDS))
    try:
        value = int(raw)
    except ValueError:
        message = (
            f"SCRUBEXIF_STABLE_SECONDS={raw!r} is not an integer; "
            f"using {_DEFAULT_STABLE_SECONDS}."
        )
        if warnings is not None:
            warnings.append(message)
        return _DEFAULT_STABLE_SECONDS
    if value < 0:
        message = (
            f"SCRUBEXIF_STABLE_SECONDS={raw!r} is negative; "
            f"using {_DEFAULT_STABLE_SECONDS}."
        )
        if warnings is not None:
            warnings.append(message)
        return _DEFAULT_STABLE_SECONDS
    return value


def _env_duplicate_policy(warnings: list[str] | None = None) -> str:
    """Resolve the SCRUBEXIF_ON_DUPLICATE default with safe fallback.

    Args:
        warnings: Optional fresh list that receives a diagnostic when fallback
            behavior is required.

    Returns:
        One of the documented duplicate policies.

    Raises:
        ValueError: If warnings is not a list or None.
    """
    if warnings is not None and not isinstance(warnings, list):
        raise ValueError("warnings must be a list or None")
    raw = os.getenv("SCRUBEXIF_ON_DUPLICATE", _DEFAULT_DUPLICATE_POLICY)
    if raw in _ON_DUPLICATE_CHOICES:
        return raw
    message = (
        f"SCRUBEXIF_ON_DUPLICATE={raw!r} is not one of "
        f"{'/'.join(_ON_DUPLICATE_CHOICES)}; using "
        f"{_DEFAULT_DUPLICATE_POLICY!r}."
    )
    if warnings is not None:
        warnings.append(message)
    return _DEFAULT_DUPLICATE_POLICY


def main(argv: list[str] | None = None) -> int:
    stdout = sys.stdout
    if hasattr(stdout, "reconfigure"):
        stdout.reconfigure(line_buffering=True)
    environment_warnings: list[str] = []
    parser = argparse.ArgumentParser(description="Scrub EXIF metadata from JPEGs.")
    parser.add_argument("files", nargs="*", type=Path, help="Files or directories")
    parser.add_argument("--from-input", action="store_true", help="Use auto mode")
    parser.add_argument(
        "--clean-inline",
        action="store_true",
        help=(
            "Scrub (destructive) in-place. This flag is required to modify "
            "originals."
        ),
    )
    parser.add_argument(
        "--rename",
        metavar="FORMAT",
        default=None,
        help=(
            "Format string for output filename "
            "(e.g. '%%r8', '850_%%r6', '%%Y%%m_%%r6'). "
            "Implied '%%r8' when --paranoia is set. "
            "With --clean-inline, the file is scrubbed then renamed in the "
            "same directory."
        ),
    )
    parser.add_argument("--debug", action="store_true", help="Enable verbose debug logging")
    parser.add_argument("-r", "--recursive", action="store_true", help="Recurse into directories")
    parser.add_argument(
        "--show-tags",
        choices=["before", "after", "both"],
        help="Show metadata before/after",
    )
    parser.add_argument(
        "--paranoia",
        action="store_true",
        help=(
            "Do not restore EXIF, XMP, IPTC, or ICC after jpegtran discards "
            "input APP metadata. "
            "Write and verify one canonical JFIF header. "
            "Incompatible with --copyright and --comment."
        ),
    )
    parser.add_argument("--preview", action="store_true",
                        help=("Scrub and audit all in-scope JPEGs in temporary "
                              "storage without publishing or modifying sources; "
                              "not available in --from-input auto mode"))
    parser.add_argument("--show-container-paths", action="store_true",
                        help="Include container paths alongside host paths in output")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="Suppress all output on success")
    parser.add_argument(
        "--max-files",
        type=_non_negative_integer,
        metavar="N",
        help=(
            "Limit JPEG operation attempts; unsupported and skipped files do "
            "not consume the limit"
        ),
    )
    parser.add_argument(
        "--rename-plan-max-files",
        type=_positive_integer,
        default=DEFAULT_MAX_PLAN_FILES,
        metavar="N",
        help=(
            "Stop rename planning before more than N files are indexed "
            f"(default: {DEFAULT_MAX_PLAN_FILES})"
        ),
    )
    parser.add_argument(
        "--rename-plan-timeout-seconds",
        type=_positive_float,
        default=DEFAULT_MAX_PLAN_SECONDS,
        metavar="SECONDS",
        help=(
            "Stop rename planning after this duration "
            f"(default: {DEFAULT_MAX_PLAN_SECONDS:g})"
        ),
    )
    parser.add_argument(
        "--rename-plan-max-mib",
        type=_positive_integer,
        default=DEFAULT_MAX_PLAN_BYTES // (1024 * 1024),
        metavar="MIB",
        help=(
            "Maximum temporary rename-plan database size "
            f"(default: {DEFAULT_MAX_PLAN_BYTES // (1024 * 1024)} MiB)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List actions without performing them",
    )
    parser.add_argument("--on-duplicate", choices=list(_ON_DUPLICATE_CHOICES),
                        default=_env_duplicate_policy(environment_warnings),
                        help=("Verified duplicate handling in auto mode. "
                              "Defaults to 'move' into /photos/errors; "
                              "'fail' leaves the source untouched and returns nonzero; "
                              "'delete' requires explicit selection."))
    parser.add_argument(
        "--delete-original",
        action="store_true",
        help="Delete original after scrub (auto mode)",
    )
    parser.add_argument("--copyright", metavar="TEXT",
                        help="Stamp a copyright notice into EXIF and XMP metadata")
    parser.add_argument("--comment", metavar="TEXT",
                        help="Stamp a comment into EXIF and XMP metadata")
    parser.add_argument(
        "--log-level",
        choices=["debug", "info", "warn", "error", "crit"],
        default="info",
        help="Set log verbosity",
    )
    parser.add_argument(
        "--stable-seconds",
        type=_non_negative_integer,
        default=_env_stable_seconds(environment_warnings),
        help=(
            "Only process files whose mtime age ≥ this many seconds "
            "(default: 120)"
        ),
    )
    parser.add_argument(
        "--state-file",
        metavar="PATH|disabled",
        default=None,
        help=(
            "Override stability state file path. "
            "Use 'disabled' (or '-', 'none') to force mtime-only. "
            "If not provided, uses SCRUBEXIF_STATE or auto-detected writable "
            "path."
        ),
    )
    parser.add_argument("-o", "--output", type=Path,
                        help="Write scrubbed files to this directory (default safe mode)")
    parser.add_argument("-v", "--version", action="store_true", help="Show version and license")
    args = parser.parse_args(argv)
    args.environment_warnings = environment_warnings

    return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
