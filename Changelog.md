# Changelog

## 0.9.0 - 2026-12-12

### Fixed

- Final image builds now upgrade installed Ubuntu packages after refreshing
  apt metadata, so refreshes include published security updates even before
  Canonical rebuilds the `ubuntu:24.04` base tag.
- `SIGINT` and `SIGTERM` now record the classified JPEG currently being
  processed as a failed input with reason code `interrupted`, instead of leaving
  the in-flight file out of `jpeg_total`, `examined`, and `failed`.
- `--stable-seconds` now rejects negative values instead of silently disabling
  the stability gate.
- Malformed `SCRUBEXIF_STABLE_SECONDS` and `SCRUBEXIF_ON_DUPLICATE` environment
  values now fall back to their documented defaults with a warning instead of
  crashing or being silently accepted. Fallback warnings are emitted only on
  operational runs, so `--help`, `--version`, and successful `--quiet` runs
  remain silent.
- `SCRUBEXIF_STATE=disabled` (and `none`, `-`) now disables state tracking,
  matching the `--state-file` CLI values.

### Tests

- The full local test gate now installs the pinned Syft and Grype releases,
  generates an SPDX SBOM, refreshes a temporary vulnerability database, and
  fails on High or Critical findings after the pytest suite passes.

## 0.8.2 - 2026-12-05

v0.8.1 was not released, the changes have been folded into v0.8.2

### Added

- Paranoia scrubbing now losslessly normalizes EXIF orientation before
  stripping metadata, so photos whose display depended on the Orientation tag
  no longer appear rotated after scrubbing.
- doc/EXAMPLES.md provides examples of most ways to use `scrubexif`.

### Changed

- Cross-filesystem archival now verifies that the copied archive bytes match
  the source digest before removing the source, retaining the source on any
  mismatch.
- Existing destinations are re-hashed immediately before a duplicate decision,
  so a concurrently replaced destination fails closed instead of using stale
  audit evidence.
- `SIGTERM` is now handled cooperatively: the run emits exactly one summary
  and exits 143, matching the existing `SIGINT` (130) behavior.
- Startup now removes stale `.scrubexif_*` operation files and stale state
  temporary files older than 24 hours, without touching unrelated files.
- Publication now performs a best-effort directory `fsync` after the atomic
  link and after in-place replacement, so committed directory entries survive
  power loss where the filesystem supports it.
- Auto mode no longer requires an `errors` directory to exist at startup; a
  missing or unwritable errors directory fails closed only when a duplicate or
  collision actually needs it.
- Filesystem errors at staging or publication boundaries are mapped to stable
  `storage_full`, `permission_denied`, or `filesystem_error` outcomes.
- Scrub processing now snapshots the source JPEG before the pipeline and
  revalidates it afterwards, so a source that mutates or disappears mid-scrub
  fails closed instead of producing output from an inconsistent read.
- Private operation directories are created and removed explicitly rather than
  through `TemporaryDirectory`, so creation and cleanup failures can be
  reported distinctly.
- External tool subprocesses (`exiftool` and `jpegtran`) now run with a bounded
  default timeout, overridable via `SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS`, and
  a missing `exiftool` is preflighted whenever the selected mode needs it.
- The CLI now logs its version at the start of every operational run, so
  wrapper logs (e.g. Nautilus) record which scrubexif release processed a batch.
- Completed type annotations on the public API (including `scrub_file`) and
  typed the stability-state map so `mypy --strict` passes on `scrubexif`.
- Added Ruff and mypy configuration with a `dev` extras group, then linted and
  reflowed the package and tests to satisfy Ruff with a 100-column limit.
- Split the 3,491-line `scrub.py` into focused modules (`paths`, `display`,
  `publication`, `pipeline`, `discovery`, `modes`, `cli`) with `scrub.py` kept
  as a backwards-compatible re-export shim and the console entry point moved to
  `scrubexif.cli:main`.
- Decomposed `scrub_file()` into destination-resolution, duplicate-policy, and
  original-removal helpers while keeping the staging/publish loop inline.
- Split the staging/publish loop into audit-existing, stage-scrubbed, and
  publish-staged helpers, bringing `scrub_file()` down to 265 lines, with new
  physical positive/negative tests for each helper.
- Turned `modes.py` into a `modes/` package (`auto`, `simple`, `manual`, and a
  shared `preview` module) with `__init__` re-exporting the public mode names.
- Removed a vestigial `find_jpegs_in_dir` test stub and documented the remaining
  monkeypatches (OS-level failure simulation or external-binary isolation).

### Fixed

- The independent JPEG auditor now tolerates zero-denominator TIFF rationals
  (`0/0`) found in some real camera files, decoding them as zero instead of
  failing to parse the file.
- ExifTool renders some multi-valued tags (such as a padded ISO array
  `125 0 0`) as a space-separated string; tag extraction now collapses these to
  the leading value so writeback produces the single-valued tag the independent
  audit expects.
- Rename planning now stores filesystem paths as bytes, so filenames containing
  non-UTF-8 bytes (for example Latin-1 characters such as `ø`) no longer crash
  the SQLite-backed rename plan.
- ExifTool `[minor]` warnings during ICC extraction (such as `Error reading
  PreviewImage`) no longer fail the scrub when the ICC profile was extracted
  correctly or is absent; non-minor warnings and extraction failures still fail
  closed.
- `SIGTERM` during a file now stops the run instead of being swallowed by the
  per-file error handler; `TerminationRequested` inherits `BaseException`, so
  the batch no longer continues after a termination signal.
- The startup stale-temp scan no longer crashes when the system temporary
  directory cannot be resolved (for example in a read-only container without a
  writable `/tmp`); it logs a warning and skips that scan.
- A stale or corrupted archive copy can no longer cause the original to be
  removed; the source is retained and the failure is reported.
- A destination that changes between audit and duplicate handling now yields
  `existing_output_changed` instead of risking a wrong duplicate decision.
- Disk-full and permission failures during destination staging or in-place
  publication now fail closed with distinct outcomes instead of a generic
  failure.
- A full state location now disables further state saves without failing the
  run.
- Source mutation or disappearance during processing now yields
  `source_changed_during_processing` and an unreadable source yields
  `source_unavailable`, instead of a generic failure.
- Private temp-directory creation and write failures now yield
  `temp_dir_creation_failed` and `temporary_storage_failed`, and cleanup
  failures are logged without masking the scrub outcome.
- A hung or signal-killed `exiftool`/`jpegtran` now fails closed with distinct
  `tool_timeout` and `tool_terminated` outcomes instead of blocking indefinitely
  or collapsing into a generic failure.
- The wheel now discovers the `scrubexif.modes` subpackage, so the rebuilt
  container image imports `scrubexif.scrub` instead of failing with a missing
  `modes` module.
- Publication now reports a committed audited output with `published=1` when
  removing the destination-side temporary file fails after the atomic link,
  instead of misreporting a failed scrub with no publication fact.
- Rename validation now rejects zero-length `%r` and `%n` tokens before any
  file is modified, so formats such as `%r0` can no longer produce broken
  destination names.

### Tests

- Rewrote the soak test to use real camera fixtures (with `SOAK_ASSET` and
  `SOAK_ASSET_DIR` overrides), verify one scrubbed output per run against the
  independent audit and ExifTool, persist stability state on the host, assert
  the stability gate deferred fresh uploads, and exercise verified-duplicate
  and corrupted-input paths.
- Added tests for destination re-verification, archive digest mismatch,
  `SIGTERM` interruption accounting, and stale temporary-file cleanup.
- Added filesystem-fault tests covering directory `fsync`, `ENOSPC`,
  permission-denied, generic OSError, errors-directory preflight, and
  state-save disk-full behavior.
- Added source-stability and private temp-directory lifecycle tests covering
  mutation, disappearance, unreadable sources, creation/write failures, and
  cleanup.
- Added bounded-subprocess tests covering timeout, termination, missing-tool
  detection, and the timeout environment override.
- Added orientation-normalization tests covering all eight EXIF orientations,
  absent and unparseable orientation handling, and paranoia dimension checks.
- Replaced replaceable OS-operation monkeypatch tests with real filesystem,
  PATH, subprocess, parser, and injected-runner conditions, retaining only the
  four ``Path.unlink`` failures that cannot be triggered portably on a real
  filesystem. Permission-based cases skip when running as root.
- Added a privacy-safe camera fixture preparation script that strips real
  identifying fields, injects neutral 90°N/0°E GPS and synthetic serial values,
  and writes a reproducibility manifest.
- Gated Docker-daemon-dependent tests behind a centralized availability check
  and consistent `docker` markers, so the default suite skips cleanly when the
  Docker socket is unavailable instead of failing with socket errors.

## 0.8.0 - 2026-10-16

### Added

- A validated immutable outcome and run-accounting model now distinguishes
  scrubbed, duplicate-handled, unsupported, planned, previewed, skipped, and
  failed inputs while preserving publication and duplicate-verification facts.
- Machine-readable summaries now declare `schema=2` first and expose every
  reconciled terminal outcome, publication fact, duplicate fact, run error,
  and interruption state.
- A `dev-nuke` Make target can remove all reclaimable Docker build caches and
  unused images before performing a fully uncached development-image build.

### Changed

- Scrub operations now return immutable typed outcomes with validated stable
  reason codes instead of unrestricted status strings.
- Run accounting now records typed terminal outcomes through one `RunReport`
  instead of allowing mode-specific counter mutation.
- Discovery now classifies supported and unsupported inputs in one bounded pass,
  deduplicates repeated pathnames while retaining distinct hard-link aliases,
  and excludes skipped JPEGs from the `--max-files` limit.
- Dry-run, preview, duplicate, collision, and post-publication failures now use
  distinct terminal outcomes while retaining publication and verification facts.
- Preview now scrubs and audits every in-scope JPEG in disposable storage in
  either default safe or clean-inline mode, honors `--max-files`, reports
  planned destinations, and remains unavailable in auto mode.
- Final report validation, emission, and exit-status calculation now occur at
  one runner boundary for successful and controlled failing operational runs.
- Bundled automation wrappers now require and reconcile summary schema 2,
  reject legacy or malformed summaries, and use publication and duplicate facts
  directly instead of inferring them from schema-1 counters.
- The demo wrapper now defaults to the schema-2-compatible 0.8.0 image and
  accepts an explicit `SCRUBEXIF_IMAGE` override.
- User documentation now matches the schema-2 contract, current CLI modes,
  Docker tag lifecycle, hardening requirements, and exact signing identities.
- Paranoia mode now treats jpegtran warnings as fatal and replaces JFIF APP0
  data with one canonical version 1.01, unitless 1x1 header without a thumbnail.

### Fixed

- The PhotoPrism wrapper now validates and mounts a dedicated errors directory
  required by the default duplicate-preservation policy.
- Paranoia output auditing now rejects missing, duplicated, malformed, or
  noncanonical JFIF APP0 headers.

## 0.7.28 - 2026-10-10

### Added

- Run summaries now report unsupported regular files and a reconciled examined-file count without changing the existing JPEG `total` meaning.
- README documentation for the GNOME Files (Nautilus) wrapper and its right-click workflow.

### Changed

- Desktop notifications now distinguish clean success, warnings, errors, duplicate-only runs, and unsupported-only runs with appropriate icons and urgency.
- The demo wrapper parses only the current invocation and preserves the Docker exit status instead of risking reuse of an older logged summary.

## 0.7.27 - 2026-09-12

### Added

- Every completed JPEG is now independently parsed against the active normal or paranoia metadata policy before publication.
- Release testing now has an explicit fail-closed privacy gate covering malformed metadata, silent pipeline failures, duplicates, collisions, and corrupted input.

### Changed

- Scrub and ICC intermediates now stay outside the output directory; only independently audited bytes enter a hidden destination staging file before atomic publication.
- Verified duplicates now move to `errors/` by default. Strict `--on-duplicate fail` retains the source and returns nonzero; explicit `delete` acts only after output audit and byte-identity verification.

#### Fixed

- Same-name files with different scrubbed content are now preserved in `errors/`, reported as collisions, and make the run fail; they are never treated as duplicates.
- Existing outputs that fail the privacy audit are left untouched, while the incoming source remains in `input/` and the run fails closed.
- ExifTool warnings, unexpected tag keys, invalid tag values, write-back warnings, and non-allowlisted output metadata now fail the scrub instead of being accepted silently.
- Manual and clean-inline modes now accept their explicit “duplicate policy not applicable” sentinel while output-directory modes still require a validated policy.

## 0.7.26 - 2026-08-01

### Added

- Docker integration coverage now executes successful, conflicting, and resource-limited rename plans through the packaged CLI.
- Private real-photo coverage now verifies exact EXIF and ICC preservation, complete privacy stripping, embedded-image removal, rendered pixels, container batching, and byte-for-byte idempotency.
- A fail-closed standard-library JPEG/TIFF/XMP/ICC auditor now cross-checks ExifTool on real photos and rejects malformed marker, IFD, XMP, and ICC structures.
- Corrupted-input coverage now uses deterministic invalid JPEGs and verifies exact outputs, archive integrity, diagnostics, and summary counters.

### Changed

- Rename batches are now fully planned in a bounded, disk-backed index before any file is modified, with progress reporting and configurable file, time, and storage circuit breakers.
- Syft and Grype are pinned to reviewed releases, checked monthly for updates, and recorded in build history for each new image.
- Dependabot checks GitHub Actions references weekly.
- Manual releases now validate tagged `main` source, rebuild without cache, test the final image, scan and attest one SBOM, and create one GitHub release with both audit assets.
- Release and refresh publication now resolve digests from Docker Hub, persist immutable audit metadata before moving `latest`, and retain a valid audited image if the mutable-tag update fails.

### Fixed

- Rename collisions now re-roll random names up to three times, reject unresolved batch collisions before scrubbing, and transparently reassign late collisions without overwriting concurrent files or repeating the scrub.
- Originals moved to `processed/` or `errors/` now use cross-filesystem-safe, atomic no-overwrite archival; occupied names receive random suffixes and archival failures leave the source recoverable.
- Writable probes and state, preview, scrub, and archive temporary files are freshly and exclusively reserved instead of relying on predictable paths.
- File-level scrub, preview, archive, and post-processing failures now consistently return a non-zero exit status; quiet mode replays buffered failure diagnostics to standard error.
- `--version` now prints the version and complete license text directly from `scrubexif/__about__.py`, without initializing runtime state.
- Docker Hub tag-existence checks now fail closed on authentication or registry errors instead of treating lookup failures as permission to overwrite an immutable tag.
- Refresh audit commits and annotated Git tags are pushed atomically.
- Weekly refreshes now keep stable application source and current orchestration tooling in separate, validated checkouts.
- Refresh dependency builds now run in a disposable source export, leaving the stable checkout immutable.

## 0.7.25 - 2026-07-29

### Added

- Saturday image refresh workflow rebuilds the latest stable release against current Ubuntu packages, then tests, scans, signs, attests, and publishes it as both an immutable `x.y.z-N` tag and `:latest`.
- Refresh build history includes committed SBOM and SARIF audit files without changing README, project-page, or table-version examples.

### Fixed

- Refresh provenance now records the source commit rather than the annotated release-tag object.
- Grype build-history summaries now report vulnerability severities instead of SARIF display levels and support gzip-compressed reports.
- Docker Hub rollback now deletes through the Registry API and treats an already-absent manifest as successful cleanup.

### Changed

- Scheduled refresh SBOM and SARIF files are gzip-compressed before commit to limit working-tree growth.

## 0.7.24 - 2026-07-26

### Changed

- bumped version number to rebuild image

## 0.7.23 - 2026-06-10

### Added

- Demo shell script added. It shows how to non-desctructively scrub JPEGs in a directory.
- Built now to include a fix for an openssl vuln

## 0.7.22 - 2026-05-08

### Fixed

- Positional file arguments can now be combined with `-o <dir>` without requiring `--clean-inline`. Previously this combination was incorrectly rejected; it now routes to the safe copy-to-output mode as expected.

### Added

- :latest Docker tag now used, from v0.7.22 and onwards.

## 0.7.21 - 2026-04-25

### Added

- Github Pages `index.html` added to main

### Changed

- `release.yml` & `Makefile` refactored and updating `index.html`
- --auto mode now prints physical paths in it's output (not internal container paths)
- refactoring the physical path resolution

## 0.7.20 - 2026-04-18

### Breaking

- `--paranoia` now implies `--rename "%r8"` when no `--rename` is given.
  Output files are renamed to an 8-character random hex name. An explicit
  `--rename` always takes precedence.

### Added

- `--rename FORMAT` — rename output files using a format string. Tokens: `%r`
  (random hex), `%u` (UUID), `%n` (sequential counter per invocation), `%Y`
  (year from EXIF DateTimeOriginal), `%m` (month from EXIF DateTimeOriginal).
  Deliberate omissions: `%d`, `%H`, `%M`, `%S` are not supported — allowing
  day or time-of-day in the output filename defeats the purpose of the tool.
  If `%Y` or `%m` is used and a file has no EXIF DateTimeOriginal, the file is
  fully scrubbed and the filename falls back to a UUID v4 with a warning.
  Full specification: [doc/rename-spec.md](https://github.com/per2jensen/scrubexif/blob/main/doc/rename-spec.md)

### Changed

- README and DETAILS updated with `--rename` examples and flag reference.

## 0.7.19 - 2026-04-11

### Fixed

- `write_cosign_badge.py`: success badge color changed to bright pink (`ff69b4`) with message "ok"; failure badge color changed to dull gray (`9e9e9e`) with message "failed".
- `write_cosign_badge.py`: script is now idempotent — reads existing badge and skips the write if all fields already match, preventing spurious git diffs.
- `release.yml`: SBOM attestation step (`cosign attest`) now runs before the failure badge and rollback steps so its outcome is available to both. Rollback and failure badge now trigger on either image signing failure (`cosign_sign`) or SBOM attestation failure (`cosign_attest`), removing the image from Docker Hub in both cases to prevent a partially-attested release from remaining publicly available.

### Deleted

- `make release` target removed from Makefile — superseded by the `release.yml` GitHub Actions workflow and dangerous to run locally (no cosign, no SBOM, no Grype).

## 0.7.19 - 2026-04-01

### Fixed

- `simple_scrub` no longer deletes originals on a second run: duplicates are now skipped (output preserved, original untouched) instead of being deleted.
- Removed `on_duplicate` parameter from `simple_scrub`; safe mode always uses `skip` policy.
- `log-build-json` Makefile target and `update_build_log.py` now skip writing to `build-history.json` when `FINAL_VERSION=dev`, preventing dev builds from polluting the release history. Previously, the guard in the `release` target was dead code (dependency ran before the check); fixed with a Make-level `ifeq` in `log-build-json` and an early return in the Python script.
- Manually cleaned up build_history.json to remove the "dev" builds

### Tests

- `test_scrub_file_skip_leaves_original_untouched`: verifies `on_duplicate="skip"` returns `status="skipped"` and leaves original byte-identical.
- `test_simple_scrub_second_run_skips_and_preserves_originals`: verifies a second run skips already-scrubbed files without touching originals.
- `test_simple_scrub_on_duplicate_delete_ignored_originals_safe`: verifies `--on-duplicate delete` is never forwarded to `simple_scrub`.

## 0.7.17 - 2026-04-01

### Added

- Tests: expanded symlink security coverage, strengthened assertions to verify file content/metadata instead of existence, and added positive+negative tests for all documented CLI argument constraints (`--clean-inline`, `--from-input`, `--output`, positional files).
- Tests: positive+negative tests proving `--paranoia` is incompatible with `--copyright`/`--comment`, and that each flag is correctly forwarded to the scrubbing layer.
- Tests: positive+negative tests for the `-o` pre-existing directory behaviour.
- `_format_path_with_host` and `_format_relative_path_with_host` now correctly resolve the physical host path for output directories mounted outside `/photos` (e.g. `-v "/tmp/scrub-test:/scrubbed" -o /scrubbed`).
- Tests: path display tests covering output directories outside `PHOTOS_ROOT`, with and without `SHOW_CONTAINER_PATHS`.
- README: updated `-o` examples to use a top-level independent bind-mount (`-v "/tmp/scrub-test:/scrubbed"`) with a note explaining why nesting under `/photos` should be avoided.

### Fixed

- `-o <dir>` now accepts a pre-existing directory when the user explicitly supplies the flag (e.g. via a bind-mount), while still refusing a pre-existing default output directory as a safety guard.
- Output directory banner showed the container path instead of the host path when `-o` pointed outside `/photos`.

## 0.7.16 - 2026-03-31

### Added

- `cosign` of released image and SBOM. See more at [DETAILS.md](https://github.com/per2jensen/scrubexif/blob/main/doc/DETAILS.md#image-signing-and-supply-chain-verification)

## 0.7.15 - 2026-03-29

### Added

- More paranoia (!), `jpegtran` now used to strip JPEGS of metadata. This ensures all APP segmenst are removed, including those `exiftool` does not "know".

- New pipeline for scrubbing. Save some metadata tags using `exiftool`, strip everything using `jpegtran`,  add the saved metadata using `exiftool`.

- --paranoia cannot be used with --copyright and --comment,  `scrubexif` fails immediately.

## 0.7.14 - 2026-02-22

### Added

- New `--comment` option to stamp comments into EXIF and XMP metadata (replaces existing values; truncates long input with warning).
- New `--copyright` option to stamp copyright notices into EXIF and XMP metadata (replaces existing values; truncates long input with warning).
- Release workflow now attaches Grype SARIF reports to GitHub Releases in addition to SBOMs.

### Changed

- Metadata preservation restricted to EXIF + XMP tag groups while still preserving `ColorSpaceTags` for accurate color.
- Updated README and DETAILS with corrected behavior, examples, and option lists; supply chain transparency text now matches actual artifacts.

### Tests

- Integration coverage for comment/copyright stamping, truncation warnings, and removal of disallowed metadata sections/tags.

### Docs

- README: fixed CI badge link, example version typo, auto-mode flow notes, and clarified release artifacts.
- DETAILS: corrected examples to require `--clean-inline` where needed; full CLI reference added and alphabetized.

## 0.7.13 - 2026-02-13

### Added

- `-o`, `--output` option in default safe mode to write scrubbed files to a custom directory (created if missing).
- Output path safety guard: refuse to create output dirs under system paths and reject symlinks/escape attempts.
- Hard promise: scrubbing now writes to a temp file and only moves into place on success.

### Fixed

- ExifTool failures/exceptions now clean up temp outputs and keep originals untouched.

### Tests

- Unit tests covering no-output-on-failure and in-place failure behavior.
- Docker/integration test ensuring corrupted inputs never appear in output.
- Simple mode unit stubs updated to account for temp output behavior.

### Docs

- README updated with the hard promise, failure handling, and `--output` examples.

## 0.7.12 - 2026-01-16

- Image refreshed

## 0.7.11 - 2025-12-20

### Breaking

- Default behavior now uses safe copy mode (previous `--simple`) and refuses to run if `/<current_directory>/output` already exists.
- `--simple` flag removed; in-place scrubbing now requires `--clean-inline`.

### Added

- `--clean-inline` to explicitly allow destructive in-place scrubbing.
- `--show-container-paths` to include container paths alongside host paths in output.
- `-q`, `--quiet` to suppress all output on success (errors still print to stderr).
- Host-path output for directories and files to make copy/paste work outside containers.

### Changed

- Default output now prints host paths only unless `--show-container-paths` is set.
- Tests updated to reflect new defaults and output formatting.

## 0.7.10 - 2025-12-03

### Fixed

- State path resolution now correctly creates parent directories, enabling stability state files to be written instead of silently falling back to mtime-only mode.
- Explicit state paths that are unwritable now log a warning and disable state rather than quietly relocating the file to a fallback path.

### Added

- Unit coverage for state resolution: positive (writable env path) and negative (unwritable env path) cases to guard against regressions.
- Additional tests for auto path selection: /tmp fallback when /photos is unwritable, and disabling state when no writable defaults exist.

## 0.7.9 - 2025-11-30

### Added

- Machine-readable summary output. `SCRUBEXIF_SUMMARY` line is now emitted at the end of every run with `total= scrubbed= skipped= errors= duplicates_* duration=` fields for automation and integration scripts.
- Test case. Verify the various counters reported are correct.
- Duration reporting. All runs now include a precise `Duration:` field in the human-readable summary.
- Integration script. A hardened example (`scripts/run_scrubexif_photoprism.sh`) was added for users who want automatic SOOC → scrubbed → PhotoPrism indexing. It only triggers `photoprism index` when `scrubbed > 0`.
- Documentation: `doc/DETAILS.md` updated with a full Integration Script section, security notes on `ALLOW_ROOT`, systemd examples, and recommended directory layout.

### Changed

- Image build is now staged. Make `scrubexif` a pip wheel in stage 1, copy it over in stage 2. This should make `syft` pick it up when scanning the image and add `scrubexif` to the SBOM.
- Build metadata logging is now more comprehensive. The `log-build-json` target archives a detailed record of each build in `doc/build-history.json`, including the git revision, image digest, and a summary of vulnerability scans from Grype. This provides a complete and auditable history of all releases.


## 0.7.8 - 2025-11-09

### Added

- **Supply chain transparency**. SBOM and Grype vuln summary now linked in the README.md for all to study.
- Nightly test now includes soak.sh
- Be clear that GPL 3 license means no guarantees on scrubexif code or docs
- Automating housekeeping on release

### Security

- Call exiftool with path on input file names, security advice from [exiftool website](http://exiftool.com)

## 0.7.7 - 2025-11-08

### Added

- Grype findings summary added to docs/build-history.json

## 0.7.6 - 2025-11-08

### Added

- Automated release workflow that runs Syft SBOM generation plus Grype vulnerability scanning before publishing Docker images and GitHub releases
- SBOM artifact upload and hardened release gate so every tag ships with provenance and scan results
- The workflow fails if Grype finds vulnerablilities >= High

## 0.7.5 - 2025-11-06

### Added

- Expanded `--debug` logging with environment snapshots and per-file stability timing to aid troubleshooting
- Integration test covering mixed valid/corrupted JPEG batches to ensure graceful recovery

### Improved

- README and DETAILS quick-start examples now include `--tmpfs /tmp` for writable scratch space
- Dockerfile trims pip install step and runs `python3 -m scrubexif.scrub` directly, reducing installed surface area
- Auto mode now relocates failed scrubs into `processed/` with an explicit warning, preventing retry loops on broken inputs
- ExifTool stderr handling tolerates non-UTF8 noise emitted by bad files, keeping long runs alive

## 0.7.4 - 2025-11-05

### Added

- Integration test `test_auto_mode_scrubs_with_hardening_flags` to verify auto mode succeeds under `--read-only` and `--security-opt no-new-privileges`
- Embedded minimal JPEG fixture for container tests so the hardened run covers real data writes

### Improved

- README and DETAILS quick-start examples now default to the hardened Docker flags
- DETAILS now documents what the hardening flags do, when they matter, and common pitfalls (tmpfs for `/tmp`, ensuring mount writability)

### Security

- Formalized hardened launch guidance across docs to drive consistent `--read-only` + `no-new-privileges` usage

## 0.7.3 - 2025-11-04

### Added

- New `--debug` CLI flag to enable verbose logging without remembering `--log-level` values

### Fixed

- `scrub_file` now passes the full destination filename to ExifTool, so auto mode writes into `/output/<name>.jpg` and duplicate reporting uses the correct path
- Added bulk auto-mode coverage that seeds 50 JPEGs with EXIF/XMP/IPTC/GPS data and confirms every output is scrubbed in the container suite

### Security

- Refuse to scrub into symlinked output files or move originals onto symlink targets

## 0.7.2 - 2025-11-03

### Security

- Hardened manual-mode path handling to keep CLI inputs confined to `/photos`
- Added regression tests exercising container breakout attempts
- Reject symlinked JPEGs in manual and auto flows to block host-path traversal
- Refuse to scrub into symlinked output files or move originals onto symlink targets

### Fixed

- Auto mode no longer crashes when `--delete-original` removes the source before moving to `/photos/processed`
- Preview mode now closes temporary files before copying so Windows runs succeed

## 0.7.1 - 2025-11-02

### Added

- New `--state-file` CLI option to override `SCRUBEXIF_STATE`
- Documentation split: short README + full `doc/DETAILS.md`
- Added summary tests validating state-file override logic
- Added `SCRUBEXIF_AUTOBUILD` explanation + behavior matrix

### Improved

- Default read-only container path resolution for state file
- Test suite reliability for auto-mode stability logic
- Soak-test framework (not run by default)
- Log messages for state disable, override, and fallback

### Fixed

- `run_container()` regression from state-file refactor
- Stability path resolution in `main()` flow
- Minor path sanitization and quoting issues
- README truncation on Docker Hub due to length

### Notes

- This release tightens container behavior and test rigor
- Full documentation moved to `doc/DETAILS.md` for clarity
- Recommended upgrade for automation users

## 0.7.0 — 2025-11-01

### Added

- Full container-integration test suite using shared `_docker.py` harness
- Soak test script with real JPEG inputs to validate long-run stability
- Automatic “final flush” option for soak scenario to clear pending files
- Persistent stability-window behavior across test and soak runs
- Support for mounting processed and errors dirs in tests

### Improved

- Auto-mode: Stability logic hardened for CI and real ingest pipelines
- Duplicate handling tests now cover delete and move paths
- Container log level made explicit in tests (`--log-level debug|info`)
- Deterministic temp state path in CI for reproducibility
- Makefile test defaults exclude soak/nightly paths via pytest markers
- Developer Docker build workflows with stable tag strategy
- Introduced centralized Docker run flags via `_docker.py`

### Fixed

- Tests now use real JPEGs instead of synthetic 4-byte placeholders
- Stability-window false positives during soak runs
- Marker confusion: nightly/soak now explicitly applied at file scope
- Input file lingering after scrub in edge cases
- False duplicate detections in transient mounts
- ExifTool JSON parsing errors from invalid fake test files

### Notes

- This release finalizes the CI-safe, read-only, tmpfs-backed execution model
- All standard tests pass in <10s; soak runs intentionally long form
- No breaking CLI changes

## 0.6.x

- Previous refactors and incremental container improvements
