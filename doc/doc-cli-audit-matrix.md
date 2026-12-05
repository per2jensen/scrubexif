# 0.8.2 documentation and CLI audit matrix

Companion to `doc/plan-0.8.2-doc-cli-audit.md`. Each row maps a documentation
claim to the implementation and to test coverage. Status is one of:

- `OK` — documentation matches the implementation and is covered by a test or
  by an existing example test.
- `GAP` — documentation disagrees with the implementation or omits behavior
  the implementation has.
- `VERIFY` — not yet confirmed against the code; to be completed during the
  audit.

## A. CLI options vs argparse

| Option | README | DETAILS | Parser | Status |
|---|---|---|---|---|
| `files...` (positional) | yes | yes | `nargs="*"` | OK |
| `--from-input` | yes | yes | store_true | OK |
| `--clean-inline` | yes | yes | store_true | OK |
| `--rename FORMAT` | yes | yes | string | OK |
| `--debug` | yes | yes | store_true | OK |
| `-r`, `--recursive` | yes | yes | store_true | OK |
| `--show-tags` | yes | yes | choices before/after/both | OK |
| `--paranoia` | yes | yes | store_true | OK |
| `--preview` | yes | yes | store_true | OK |
| `--show-container-paths` | yes | yes | store_true | OK |
| `-q`, `--quiet` | yes | yes | store_true | OK |
| `--max-files N` | yes | yes | non-negative int | OK |
| `--rename-plan-max-files N` | yes | yes | positive int, 250000 | OK |
| `--rename-plan-timeout-seconds` | yes | yes | positive float, 1800 | OK |
| `--rename-plan-max-mib` | yes | yes | positive int, 512 | OK |
| `--dry-run` | yes | yes | store_true | OK |
| `--on-duplicate` | yes | yes | choices move/fail/delete, default env or move | OK |
| `--delete-original` | yes | yes | store_true | OK |
| `--copyright TEXT` | yes | yes | string | OK |
| `--comment TEXT` | yes | yes | string | OK |
| `--log-level` | yes | yes | choices, default info | OK |
| `--stable-seconds` | yes | yes | int, env default 120 | OK |
| `--state-file` | yes | yes | string, disabled/none/- | OK |
| `-o`, `--output PATH` | yes | yes | path | OK |
| `-v`, `--version` | yes | yes | store_true | OK |

## B. Exit status

| Status | README | DETAILS | Implementation | Status |
|---|---|---|---|---|
| 0 success | yes | yes | `errors == 0` | OK |
| 1 failure | yes | yes | errors or summary-validation failure | OK |
| 2 syntax error | yes | yes | argparse `SystemExit(2)` | OK (`test_cli_arg_validation.py`) |
| 130 SIGINT | yes | yes | `interrupted` return | OK (`test_run_lifecycle.py`) |
| 143 SIGTERM | yes | yes | `TerminationRequested` return | OK |
| help/version/arg-errors emit no summary | yes | yes | pre-report exits | OK (`test_cli_version.py`) |

## C. Environment variables

| Variable | Documented | Implemented | Status |
|---|---|---|---|
| `ALLOW_ROOT` | yes | `require_force_for_root` | OK |
| `SCRUBEXIF_AUTOBUILD` | yes | `tests/_docker.py` | OK |
| `SCRUBEXIF_ON_DUPLICATE` | yes | argparse default | OK |
| `SCRUBEXIF_STABLE_SECONDS` | yes | argparse default | OK |
| `SCRUBEXIF_STATE` | yes | `state.resolve_state_path` | OK |
| `SCRUBEXIF_PHOTOS_ROOT` | yes | `context.default_context` | OK |
| `SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS` | yes | `subprocess_tools.tool_timeout` | OK |
| `SCRUBEXIF_IMAGE` | yes | scripts | OK |

## D. README behavioral claims

| Claim | Code | Status |
|---|---|---|
| Refuses when `$PWD/output` already exists | `simple_scrub` aborts unless `-o` | OK |
| `-o` accepts a pre-existing directory | `output_explicit=True` | OK |
| `--paranoia` implies `%r8` when no rename | `cli._run_inner` | OK |
| Rename defaults 250,000 / 1,800s / 512 MiB | `rename_planner` constants | OK |
| Rename collision re-roll up to three times | `MAX_COLLISION_REROLLS = 3` | OK |
| Default mode leaves failed sources in place | simple mode never moves originals | OK |
| Auto mode archives failed files in `processed/` | `discovery._finalize_auto_result` | OK |
| `-o` accepts a pre-existing output directory | `simple_scrub` `output_explicit` | OK |
| Manual in-place failure leaves original unchanged | atomic `os.replace` | OK |

## E. Mode behavior

| Claim | Code | Status |
|---|---|---|
| Default safe mode writes copies, never modifies originals | `modes/simple.py` | OK |
| Auto mode consumes input, emits output, archives originals | `modes/auto.py` | OK |
| Auto mode archives failed files in `processed/` when possible | `discovery._finalize_auto_result` | OK |
| Clean-inline replaces sources in place | `modes/manual.py` | OK |
| Dry-run never writes or scrubs | mode branches | OK |
| Preview scrubs a disposable copy, never publishes | `modes/preview.py` | OK |
| Preview rejected only with `--from-input` | `cli._run_inner` | OK |
| Quiet suppresses success, replays failure | `cli._run` | OK |

## F. Machine-readable summary schema 2

| Claim | Code | Status |
|---|---|---|
| Emits `SCRUBEXIF_SUMMARY schema=2` first | `summary._format_machine_summary` | OK |
| Counter field set is stable | `summary._SUMMARY_COUNTER_FIELDS` | OK (matches DETAILS schema table) |
| Reconciliation invariants | `outcomes.RunReport.validate` | OK |

## G. Source and output disposition per terminal outcome

| Claim | Code | Status |
|---|---|---|
| Distinct dispositions are validated | `outcomes` enum + `RunReport.validate` | OK |
| Full per-outcome disposition table in docs | `DETAILS.md` summary section | OK |

## H. Temporary-file, publication, archive, and restart behavior

| Claim | Code | Status |
|---|---|---|
| Private temp dir outside output | `_stage_scrubbed_output` | OK |
| Audited bytes only into `.part`, digest re-verified | `_copy_audited_output_to_destination` | OK |
| Atomic no-clobber publication | `publication._publish_no_clobber` | OK |
| Archive copy verified before source removal | `publication._archive_no_clobber` | OK |
| Best-effort directory `fsync` after link/replace | `publication._fsync_directory` | OK |
| Startup removal of stale `.scrubexif_*` and state temp files | `filesystem`/`state` | OK |

## I. Container mounts, permissions, UID/GID, filesystem layouts

| Claim | Code | Status |
|---|---|---|
| Default container UID 1000 | Dockerfile | OK (`USER 1000`) |
| Read-only + tmpfs + no-new-privileges hardening | Docker examples | OK |
| Symlinked mounts are flattened by Docker | documented known limitation | OK |
| Input/output/processed/errors must exist and be writable | auto-mode preflight | OK |

## J. Wrapper assumptions and summary-schema compatibility

| Claim | Code | Status |
|---|---|---|
| Wrappers require and validate schema 2 | `scripts/*.sh` parsers | OK |
| Legacy/malformed summaries fail closed | wrapper tests | OK |

## K. Safety boundaries

| Claim | Code | Status |
|---|---|---|
| Does not inspect pixels, sidecars, or filenames unless `--rename` | README/DETAILS | OK |
| JPEG-only; unsupported formats counted as unsupported | `discovery` classification | OK |
| High-stakes use requires independent verification | README/DETAILS | OK |
