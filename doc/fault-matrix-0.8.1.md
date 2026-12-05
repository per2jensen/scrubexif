# Fault matrix — 0.8.1

Companion to `doc/plan-0.8.1-fault-resilience.md`. This is the testable
inventory for the 0.8.1 milestone: one row per failure boundary, the filesystem
invariant to assert, the expected reported outcome, and current coverage.

## How to read the tables

- **Expected outcome** uses the 0.8.0 typed model: a terminal `OutcomeKind`
  plus a stable reason code for per-input failures, or a run-level `RunFailure`
  for failures not attributable to one classified input. Exit status is `0` on
  success, `1` on any failure, and `130` on interruption.
- **`published=1`** means the destination refers to the audited bytes even when
  the terminal outcome is `FAILED`.
- **Coverage** is one of `existing`, `partial`, or `missing`, with the
  committed test files observed on 2026-12-05. The exact test name per row is
  confirmed when the row is implemented.

## A. Subprocess faults (exiftool, jpegtran)

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| A1 | jpegtran missing from PATH | No file modified; no output published | Run-level `jpegtran_missing` (PREFLIGHT); exit 1 | existing (`test_jpegtran.py`, `test_preflight_checks_container.py`) |
| A2 | exiftool missing from PATH | Source untouched; no partial output | Run-level `exiftool_missing` when the mode needs it; point-of-use `FAILED tool_missing` if it disappears mid-run | existing (`test_subprocess_tools.py`) |
| A3 | exiftool/jpegtran nonzero exit | Source untouched; destination not published; staging cleaned | `FAILED scrub_failed` | existing (`test_jpegtran.py`, `test_scrub_file_behavior.py`, `test_corrupted_inputs.py`) |
| A4 | exiftool/jpegtran warning on stderr | Fail closed; no publication | `FAILED scrub_failed` | existing (`test_jpegtran.py`, `test_scrub_file_behavior.py`) |
| A5 | malformed JSON, unexpected keys, invalid values | Fail closed; no publication | `FAILED scrub_failed` | existing (`test_scrub_file_behavior.py`, `test_metadata_stamping.py`) |
| A6 | subprocess hangs indefinitely | Bounded run; no indefinite block | `FAILED tool_timeout` via `subprocess.run(timeout=...)` | existing (`test_subprocess_tools.py`) |
| A7 | subprocess terminated (`SIGKILL`) | Fail closed; no partial publish | `FAILED tool_terminated` (distinct from nonzero) | existing (`test_subprocess_tools.py`) |

## B. Input read failure / source mutation

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| B1 | source unreadable at scrub time | Source untouched; no publish | `FAILED source_unavailable` | existing (`test_source_and_temp_lifecycle.py`) |
| B2 | source mutates between discovery and processing | Discovery identity revalidated | `FAILED input_changed_after_discovery` (DISCOVERY) | existing (`test_discovery.py`, `test_nightly_stability.py`) |
| B3 | source mutates during processing | Output reflects one consistent source, or fail closed | `FAILED source_changed_during_processing` | existing (`test_source_and_temp_lifecycle.py`) |
| B4 | source disappears during processing | Fail closed; staging cleaned | `FAILED source_changed_during_processing` (post-pipeline revalidation) or `scrub_failed` (subprocess) | existing (`test_source_and_temp_lifecycle.py`) |

## C. Private temporary-directory lifecycle

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| C1 | operation temp dir creation failure | No publish; no stray files | `FAILED temp_dir_creation_failed` | existing (`test_source_and_temp_lifecycle.py`) |
| C2 | private staging write failure (disk full) | Staging cleaned; no publish | `FAILED temporary_storage_failed` (ENOSPC/EDQUOT) | existing (`test_source_and_temp_lifecycle.py`) |
| C3 | audit parse or policy violation | No publish; source untouched | `FAILED scrub_failed` | existing (`test_scrub_file_behavior.py`, `test_corrupted_inputs.py`) |
| C4 | temp dir cleanup failure | Failure reported; no mistaken results | Logged diagnostic; scrub outcome unaffected | existing (`test_source_and_temp_lifecycle.py`) |

## D. Destination staging and publication

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| D1 | staging create/copy/fsync failure | No publish; `.part` cleaned | `FAILED storage_full` / `permission_denied` / `filesystem_error` | existing (`test_filesystem_faults.py`) |
| D2 | staging digest mismatch vs audited bytes | No publish; `.part` cleaned | `FAILED scrub_failed` | existing (`test_scrub_file_behavior.py`) |
| D3 | destination appears concurrently (non-rename) | Never overwrite; source untouched | `FAILED destination_appeared` | existing (`test_scrub_file_behavior.py`, `test_discovery.py`) |
| D4 | late rename destination conflict | Reassign up to reroll limit, then fail | `FAILED rename_destination_appeared` / `rename_reassignment_failed` | existing (`test_rename_integration.py`) |
| D5 | publication temp unlink fails after link | Destination holds audited bytes; `published=1` | `FAILED publication_cleanup_failed` | existing (`test_scrub_file_behavior.py`) |
| D6 | in-place replace failure | Original intact until replace; fail closed | `FAILED storage_full` / `permission_denied` / `filesystem_error` | existing (`test_filesystem_faults.py`) |
| D7 | directory fsync after link/replace | Committed directory entry durable across crash | Best-effort directory `fsync`, logged on failure | existing (`test_filesystem_faults.py`) |

## E. Disk full and inode exhaustion

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| E1 | `ENOSPC` in private temp/output/processed/errors | No half-published output; no lost original | `temporary_storage_failed` (private temp), `storage_full` (staging), `ArchiveError` reasons (archive) | existing (`test_source_and_temp_lifecycle.py`, `test_filesystem_faults.py`, `test_archive_safety.py`) |
| E2 | inode exhaustion (`ENOSPC` on link/mkstemp) | No half-published output; no lost original | `storage_full` | existing (`test_filesystem_faults.py`) |
| E3 | `ENOSPC` in state location | Stability state degrades safely, run continues | State save disables further saves | existing (`test_filesystem_faults.py`, `test_state_resolution.py`) |

## F. Read-only directories and permission changes

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| F1 | read-only output/processed/errors at runtime | Fail closed; no partial publish | `permission_denied` for output/processed; a missing/unwritable errors dir fails closed only when a duplicate/collision actually needs it | existing (`test_filesystem_faults.py`, `test_scrub_file_behavior.py`, `test_archive_safety.py`, container read-only in `test_security.py`) |
| F2 | permission change between preflight and use | Fail closed; no partial publish | `permission_denied` | existing (`test_filesystem_faults.py`) |

## G. Concurrent destination changes

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| G1 | existing destination replaced after audit before decision | Never use stale audit as duplicate evidence | Re-hash before decision; `FAILED existing_output_changed` if changed | existing (`test_fault_resilience_remaining.py`) |

## H. Cross-filesystem archive

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| H1 | archive copy failure (read/copy) | Source retained; archive temp cleaned | `FAILED source_archive_failed` / `duplicate_move_failed` / `destination_collision` | existing (`test_archive_safety.py`) |
| H2 | archive publication collision / reroll exhaustion | No overwrite; source retained | `FAILED` | existing (`test_archive_safety.py`) |
| H3 | archive source removal failure after publish | Archive entry exists; source also remains (no loss) | `FAILED` with published archive path; source unchanged | existing (`test_archive_safety.py`) |
| H4 | cross-filesystem copy digest verification before source removal | Archive bytes equal source bytes before unlink; forced mismatch retains source | Verify digest; `ArchiveError` (surfaces as `source_archive_failed` / `duplicate_move_failed` / `destination_collision`) with source retained | existing (`test_fault_resilience_remaining.py`) |

## I. Interruption (`SIGINT`, `SIGTERM`)

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| I1 | `SIGINT` before/after audit, during publication, during finalization | Exactly one summary; exit 130; no half-published output; partial temp identifiable | Run-level `run_interrupted`, `interrupted=1`, exit 130 | existing (`test_run_lifecycle.py`) |
| I2 | `SIGTERM` | Summary emitted; correct exit status | Run-level `run_interrupted`, `interrupted=1`, exit 143 | existing (`test_fault_resilience_remaining.py`) |
| I3 | interruption during the publication commit point | No torn link/replace; either committed (`published=1`) or absent | Atomic `os.link`/`os.replace` cannot be interrupted mid-syscall, so no torn state | by construction |

## J. Restart with stale operation-owned files

| # | Boundary / failure | Filesystem invariant | Expected outcome | Coverage |
|---|---|---|---|---|
| J1 | stale `.scrubexif_*` remnants from a killed run | Remnants recognized as operation-owned and removable, never mistaken for user files | Startup scan removes only `.scrubexif_*` entries older than 24h | existing (`test_fault_resilience_remaining.py`) |
| J2 | stale state temporary file | State temp never loaded as state; cleaned | Startup cleanup removes stale `.{name}.*` temp files | existing (`test_fault_resilience_remaining.py`) |

## Implementation order

Rows above map onto the plan's steps 2–6 in this order:

1. A2, A6, A7 — subprocess preflight, timeouts, and terminated handling.
2. I1, I2, I3 — cooperative signal handling and interruption accounting.
3. D7, C4, J1, J2 — directory `fsync` and stale temporary cleanup.
4. E1, E2, F1, F2, B3, B4, G1, H4 — filesystem edge cases and the remaining
   digest-verification boundary.
