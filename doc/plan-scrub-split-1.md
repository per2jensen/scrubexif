# Plan: Split scrub.py — phase 1 (three low-risk extractions)

> Status: ✅ Phase 1 and ✅ Phase 2 are both implemented and verified by the
> full test suite. The descriptions below document the starting state before
> the split.

## Original shape (before the split)

`scrubexif/scrub.py` is ~4,488 lines with ~90 module-level names. Its module
globals split into two groups:

- Immutable config/constants: `_SUMMARY_SCHEMA_VERSION`,
  `_SUMMARY_COUNTER_FIELDS`, `_SCRUB_RESULT_REASON_KINDS`, `DEBUG_ENV_VARS`,
  `FORBIDDEN_OUTPUT_ROOTS`, `TEMP_SUFFIXES`, `TEMP_PREFIXES`,
  `MAX_COPYRIGHT_BYTES`, `MAX_COMMENT_BYTES`, `TAGS_TO_EXTRACT`.
- Mutable runtime state: `PHOTOS_ROOT`, `INPUT_DIR`, `OUTPUT_DIR`,
  `PROCESSED_DIR`, `ERRORS_DIR`, `SHOW_CONTAINER_PATHS`, `STATE_FILE`,
  `_warned_state_disabled`.

The mutable group was actively monkeypatched by tests (for example
`monkeypatch.setattr(scrub, "STATE_FILE", ...)` and `scrub.PHOTOS_ROOT`), so
removing it cleanly needed coordinated test updates. Phase 1 extracted three
self-contained, behavior-preserving chunks and made their constants immutable;
the mutable globals were then removed in phase 2.

## Phase 1 extractions

All moved names stay importable from `scrubexif.scrub` via re-export, so the
existing `from scrubexif.scrub import ...` and `scrub.X` usage in tests keeps
working unchanged.

### 1. `scrubexif/summary.py` — results and summary structs

Move the "Results and summary structs" section (lines ~66–666):

- `_SUMMARY_SCHEMA_VERSION`, `_SUMMARY_COUNTER_FIELDS`,
  `_SCRUB_RESULT_REASON_KINDS`
- `ControlledRunExit`, `_abort_run`
- `ScrubResult`, `DiscoveredInput`
- `_scrub_result_to_file_outcome`
- `_format_machine_summary`
- `ScrubSummary`

Dependencies: stdlib only plus `.outcomes`. No dependency on the mutable
globals, so this is the simplest cut.

### 2. `scrubexif/metadata_tools.py` — exiftool/jpegtran helpers

Move the "EXIF config" and "jpegtran-based pipeline" helpers (lines ~1241–1562):

- `TAGS_TO_EXTRACT`, `MAX_COPYRIGHT_BYTES`, `MAX_COMMENT_BYTES`
- `_truncate_utf8`, `build_stamp_args`
- `check_jpegtran`
- `extract_wanted_tags`, `extract_icc_profile`
- `run_jpegtran`, `_canonicalize_paranoia_output`
- `build_tag_writeback_cmd`

`check_jpegtran` depends on `_abort_run` (now in `summary.py`) and
`ProcessingPhase` (from `.outcomes`). `_do_scrub_pipeline` stays in `scrub.py`
because it is the orchestration point tests monkeypatch directly; it will import
the moved helpers.

### 3. `scrubexif/filesystem.py` — temp/partial-file detection

Move the "Temp/partial detection" section (lines ~1166–1220):

- `TEMP_SUFFIXES`, `TEMP_PREFIXES`
- `is_probably_temp`
- `is_file_stable`

Dependencies: stdlib plus `log`. No mutable-global dependency.

## Small global cleanups included here

- `TAGS_TO_EXTRACT`: `list` → `tuple` (used read-only everywhere).
- `TEMP_SUFFIXES` / `TEMP_PREFIXES`: `set` → `frozenset`.

These are safe because every current use is read-only; they turn mutable
module-level containers into immutable ones without behavior change.

## Re-export contract

`scrub.py` keeps importing the moved symbols and exposing them at module level,
so these continue to work unchanged:

- `from scrubexif.scrub import TAGS_TO_EXTRACT, run_jpegtran, _do_scrub_pipeline`
- `from scrubexif.scrub import ScrubSummary, ScrubResult, _format_machine_summary`
- `from scrubexif.scrub import MAX_COMMENT_BYTES, MAX_COPYRIGHT_BYTES`
- `scrub.extract_wanted_tags(...)`, `scrub.is_file_stable(...)`, etc.

## Verification

- Run the full default test suite (`pytest -q`); no test is expected to change
  because the public import surface is preserved.
- Run `python -m compileall scrubexif` and check for import cycles by importing
  `scrubexif.scrub`.

## Phase 2 (complete)

Removed the mutable module globals:

1. ✅ `_warned_state_disabled` and `STATE_FILE` — `scrubexif/state.py` hosts
   `StateStore`, `resolve_state_path`, `prune_state`, and `mark_seen`;
   `scrub.py` no longer defines `STATE_FILE` or `_warned_state_disabled`.
2. ✅ `PHOTOS_ROOT`, `INPUT_DIR`, `OUTPUT_DIR`, `PROCESSED_DIR`, `ERRORS_DIR` —
   replaced by an immutable `ScrubContext` threaded through the mode functions,
   discovery, preview, and display helpers.
3. ✅ `SHOW_CONTAINER_PATHS` — now `ScrubContext.show_container_paths`.

The photos root is configurable at runtime via the `SCRUBEXIF_PHOTOS_ROOT`
environment variable (default `/photos`), which `default_context()` reads.
Tests now build a `ScrubContext` or set that environment variable instead of
monkeypatching module attributes.
