# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview mode: scrub a disposable copy and report the resulting metadata."""

import os
import shutil
import tempfile
from pathlib import Path

from .. import pipeline
from ..context import (
    ScrubContext,
    default_context,
)
from ..display import (
    print_tags,
)
from ..outcomes import (
    FileOutcome,
    InputClassification,
    OutcomeKind,
    ProcessingPhase,
)
from ..paths import (
    _format_path_with_host,
)
from ..pipeline import (
    _audit_scrubbed_output,
    _create_temp_output,
)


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
