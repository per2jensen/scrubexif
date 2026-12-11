# scrubexif

<div align="center">

<!-- 📦 Project Metadata -->
<a href="https://github.com/per2jensen/scrubexif/releases"><img alt="Tag" src="https://img.shields.io/github/v/tag/per2jensen/scrubexif"/></a>
<a href="https://github.com/per2jensen/scrubexif/actions/workflows/CI.yml"><img alt="CI" src="https://github.com/per2jensen/scrubexif/actions/workflows/CI.yml/badge.svg"/></a>
<img alt="License" src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue"/>

<!-- 🐳 Docker Hub Stats -->
<img alt="Docker Pulls" src="https://img.shields.io/docker/pulls/per2jensen/scrubexif"/>
<img alt="Base OS" src="https://img.shields.io/badge/base%20image-ubuntu%2024.04-brightgreen"/>

<!-- 📊 GitHub ClonePulse Analytics -->
<a href="https://github.com/per2jensen/scrubexif/blob/main/clonepulse/weekly_clones.png">
  <img alt="# clones" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/per2jensen/scrubexif/main/clonepulse/badge_clones.json"/>
</a>
<a href="https://github.com/per2jensen/scrubexif/blob/main/clonepulse/weekly_clones.png">
  <img alt="Milestone" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/per2jensen/scrubexif/main/clonepulse/milestone_badge.json"/>
</a>

<sub>🎯 Stats powered by <a href="https://github.com/per2jensen/clonepulse">ClonePulse</a></sub>

</div>

`scrubexif` is a lightweight, Dockerized EXIF cleaner designed for fast publishing of JPEG photos without leaking sensitive metadata.

It removes most embedded EXIF, IPTC, and XMP data while preserving useful tags like exposure settings — ideal for privacy-conscious photographers who still want to share some technical info.

**GitHub**: [per2jensen/scrubexif](https://github.com/per2jensen/scrubexif)

**Docker Hub**: [per2jensen/scrubexif](https://hub.docker.com/r/per2jensen/scrubexif)

## Table of Contents

- [scrubexif](#scrubexif)
  - [Table of Contents](#table-of-contents)
  - [Quick Start](#quick-start)
    - [Build \& Run Locally](#build--run-locally)
    - [Default safe mode (copy)](#default-safe-mode-copy)
    - [Machine-readable summary schema 2](#machine-readable-summary-schema-2)
  - [Output scrubbed jpegs to a dir/](#output-scrubbed-jpegs-to-a-dir)
    - [Repeating a run with `-o`](#repeating-a-run-with--o)
    - [Recursively scrub nested folders](#recursively-scrub-nested-folders)
  - [Clean-inline mode (`--clean-inline`)](#clean-inline-mode---clean-inline)
    - [Manually scrub one or more `.jpg` / `.jpeg` files in-place (**destructive**).](#manually-scrub-one-or-more-jpg--jpeg-files-in-place-destructive)
    - [Scrub all JPEGs **in-place** (**destructively**) in the current directory (`-v "$PWD:/photos"`).](#scrub-all-jpegs-in-place-destructively-in-the-current-directory--v-pwdphotos)
    - [Scrub **in-place** (**destructively**) recursively current directory and nested directories:](#scrub-in-place-destructively-recursively-current-directory-and-nested-directories)
  - [Auto mode (`--from-input`)](#auto-mode---from-input)
    - [Example](#example)
    - [Duplicate Handling](#duplicate-handling)
  - [Options](#options)
  - [Exit status](#exit-status)
  - [Environment variables](#environment-variables)
  - [Features](#features)
    - [Metadata Preservation Strategy](#metadata-preservation-strategy)
    - [`--paranoia` Mode](#--paranoia-mode)
    - [Inspecting Metadata with `--show-tags`](#inspecting-metadata-with---show-tags)
    - [Preview Mode (`--preview`)](#preview-mode---preview)
    - [Filename sanitisation (`--rename`)](#filename-sanitisation---rename)
      - [Format string tokens](#format-string-tokens)
      - [Examples](#examples)
      - [Integration with existing flags](#integration-with-existing-flags)
      - [Missing EXIF DateTimeOriginal](#missing-exif-datetimeoriginal)
      - [Limits and validation](#limits-and-validation)
  - [What It Cleans](#what-it-cleans)
  - [Work on stable files](#work-on-stable-files)
    - [Stability gate](#stability-gate)
    - [State tracking](#state-tracking)
    - [Temp/partial file filter](#temppartial-file-filter)
      - [Scope](#scope)
    - [Configuration](#configuration)
  - [Integration (optional)](#integration-optional)
    - [Integration script](#integration-script)
    - [Example systemd service and timer](#example-systemd-service-and-timer)
  - [User Privileges and Running as Root](#user-privileges-and-running-as-root)
  - [Hardening \& Recommendations](#hardening--recommendations)
  - [Known limitations](#known-limitations)
  - [Docker Images](#docker-images)
    - [Weekly image refresh](#weekly-image-refresh)
  - [Viewing Metadata](#viewing-metadata)
  - [Inspecting the Image Itself](#inspecting-the-image-itself)
  - [Image Signing and Supply Chain Verification](#image-signing-and-supply-chain-verification)
    - [The problem cosign solves](#the-problem-cosign-solves)
    - [Installing cosign](#installing-cosign)
    - [Verifying a release image](#verifying-a-release-image)
    - [Verifying the SBOM attestation](#verifying-the-sbom-attestation)
    - [Checking the Rekor transparency log entry](#checking-the-rekor-transparency-log-entry)
    - [What a verified certificate looks like](#what-a-verified-certificate-looks-like)
    - [Why sign by digest, not tag?](#why-sign-by-digest-not-tag)
    - [Supply chain artefacts in build-history.json](#supply-chain-artefacts-in-build-historyjson)
  - [Dev setup](#dev-setup)
  - [Test Image](#test-image)
  - [See version and license](#see-version-and-license)
  - [License](#license)
  - [Related Tools](#related-tools)
  - [Feedback](#feedback)
  - [Project Homepage](#project-homepage)
  - [Reference](#reference)
    - [CLI Options (`scrubexif.py`)](#cli-options-scrubexifpy)

## Quick Start

There are three operating modes: default safe-copy mode, destructive
`--clean-inline` mode, and intake-oriented `--from-input` auto mode.

### Build & Run Locally

```bash
# build an image from the Dockerfile in this repo
docker build -t scrubexif:local .

# inspect CLI usage exported by python -m scrubexif.scrub
docker run --rm --read-only --security-opt no-new-privileges scrubexif:local --help

# scrub the current directory with hardened defaults
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  scrubexif:local
```

Arguments placed after the image name are passed straight through to the
`python3 -m scrubexif.scrub` entrypoint, so all CLI flags shown below work the
same whether you use the published image or a locally built one.

### Default safe mode (copy)

Scrub named files, they are saved in output/

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION 001_4888.jpg 001_4789.jpg
```

Example output from a schema-2 image (scrubexif 0.8.0 or newer):

```text
📊 Summary:
  Total JPEGs found        : 2
  Successfully scrubbed    : 2
  Duplicates handled       : 0
  Dry-run plans            : 0
  Previews completed       : 0
  Skipped                  : 0
  Failed inputs            : 0
  Run errors               : 0
  Errors                   : 0
  Unsupported files        : 0
  Outputs published        : 2
  Verified duplicates      : 0
  Files examined           : 2
  Duration                 : 0.48s
SCRUBEXIF_SUMMARY schema=2 total=2 jpeg_total=2 scrubbed=2 duplicates_handled=0 unsupported=0 planned=0 previewed=0 skipped=0 failed=0 errors=0 verified_duplicates=0 duplicates_deleted=0 duplicates_moved=0 duplicates_unchanged=0 duplicates_missing=0 published=2 run_errors=0 interrupted=0 examined=2 duration=0.482
```

### Machine-readable summary schema 2

The final `SCRUBEXIF_SUMMARY` line is a versioned automation contract.
`schema=2` is always its first field. Schema 2 retains several field names from
0.7.x but deliberately changes their meanings to follow terminal outcomes. It
is not semantically backward compatible: consumers must require schema 2 and
reject schema-1, missing, or unknown versions.

| Field | Meaning |
| --- | --- |
| `schema` | Summary contract version; exactly `2`. |
| `total` | Alias for `jpeg_total` throughout 0.8.x. |
| `jpeg_total` | Eligible JPEG inputs assigned a terminal outcome. |
| `scrubbed` | Complete successful scrub operations. |
| `duplicates_handled` | Verified duplicates whose requested non-failing policy completed. |
| `unsupported` | Examined regular files outside the supported JPEG scope. |
| `planned` | Successful dry-run plans; these are not scrubbed files. |
| `previewed` | Successful disposable scrub-and-audit previews. |
| `skipped` | Eligible JPEGs deliberately excluded without another terminal outcome. |
| `failed` | Classified inputs whose requested operation failed. |
| `errors` | Aggregate of `failed + run_errors`. |
| `verified_duplicates` | Inputs independently verified byte-identical, including policy failures. |
| `duplicates_deleted` | Verified duplicate sources observed deleted. |
| `duplicates_moved` | Verified duplicate sources observed moved. |
| `duplicates_unchanged` | Verified duplicate sources observed unchanged. |
| `duplicates_missing` | Verified duplicate sources observed missing. |
| `published` | New audited outputs published, including outputs followed by later failure. |
| `run_errors` | Controlled failures not assignable to a classified input. |
| `interrupted` | `1` when a recorded run failure represents interruption; otherwise `0`. |
| `examined` | Inputs assigned exactly one terminal outcome. |
| `duration` | Non-negative elapsed run time in seconds. |

Consumers must require exactly this field set, with no missing, duplicated, or
unknown fields. All fields except `duration` are non-negative decimal integers;
`duration` is a finite, non-negative decimal number. A valid summary obeys these
identities and bounds:

```text
total = jpeg_total
examined = scrubbed + duplicates_handled + unsupported + planned + previewed + skipped + failed
jpeg_total = scrubbed + duplicates_handled + planned + previewed + skipped + failed
verified_duplicates = duplicates_deleted + duplicates_moved + duplicates_unchanged + duplicates_missing
errors = failed + run_errors
duplicates_handled <= verified_duplicates
published <= scrubbed + failed
interrupted in {0, 1}
interrupted = 1 implies run_errors > 0
```

`published` and `verified_duplicates` are facts rather than terminal outcomes.
For example, a successfully published output followed by failed source archival
has `failed=1` and `published=1`, not `scrubbed=1`. Classification follows the
filename extension: a `.png` is unsupported, while invalid content named `.jpg`
or `.jpeg` is a processing failure.

---
Scrub named files, they are saved in a specified directory using the `-o` option

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION -o scrub-test 001_4888.jpg 001_4789.jpg
```

Example output from a schema-2 image (scrubexif 0.8.0 or newer):

```text
📊 Summary:
  Total JPEGs found        : 2
  Successfully scrubbed    : 2
  Duplicates handled       : 0
  Dry-run plans            : 0
  Previews completed       : 0
  Skipped                  : 0
  Failed inputs            : 0
  Run errors               : 0
  Errors                   : 0
  Unsupported files        : 0
  Outputs published        : 2
  Verified duplicates      : 0
  Files examined           : 2
  Duration                 : 0.49s
SCRUBEXIF_SUMMARY schema=2 total=2 jpeg_total=2 scrubbed=2 duplicates_handled=0 unsupported=0 planned=0 previewed=0 skipped=0 failed=0 errors=0 verified_duplicates=0 duplicates_deleted=0 duplicates_moved=0 duplicates_unchanged=0 duplicates_missing=0 published=2 run_errors=0 interrupted=0 examined=2 duration=0.485
```

## Output scrubbed jpegs to a dir/

Scrub all JPEGs in the current directory and write cleaned copies to `output/`.
Originals are left untouched. This mode refuses to run if `output/` already exists.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION
```

Scrub all JPEGs in the current directory and write cleaned copies to `specific-dir/`.
Originals are left untouched. Providing `-o specific-dir` makes `scrubexif` use
that directory, creating it if necessary. Unlike the implicit `output/`
directory, an explicitly selected output directory may already exist. Existing
files are never overwritten.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION \
  -o specific-dir
```

`-o` (and the implicit `output/`) is resolved relative to the photos root —
the directory mounted at `/photos` — not the shell's working directory.
Displayed paths are host paths by default; pass `--show-container-paths` to
include the container path.

### Repeating a run with `-o`

When output names are preserved, a later run checks each destination
independently and continues through the batch:

- If the destination filename is unused, scrubexif publishes the newly scrubbed
  and audited file.
- If the destination exists, scrubexif audits it, scrubs and audits the source
  in temporary storage, and compares the two results by SHA-256. If they are
  identical, both files remain unchanged, the input is counted as a handled
  duplicate, and that file succeeds.
- If the two scrubbed results differ, scrubexif reports a filename collision.
  The original and existing output remain unchanged, that file fails, and the
  completed run returns a nonzero status.
- If the existing destination fails its privacy audit, is a symlink, or cannot
  otherwise be accepted safely, scrubexif leaves both files unchanged and
  reports a failure. Atomic no-overwrite publication also protects a
  destination that appears while the source is being processed.

For example, suppose a first run processes 100 JPEGs from `dir/` into
`new_dir/`. Ten originals are then modified without changing their filenames.
Running the same command again handles the 90 unchanged results as verified
duplicates. If the ten modifications survive scrubbing, those files are
reported as collisions: none of the 100 existing outputs are replaced, all
originals remain untouched, and the run returns nonzero. A change only to
metadata that scrubexif removes may produce an identical scrubbed result; such
a file is handled as a duplicate instead of a collision.

`--on-duplicate` controls auto mode (`--from-input`); it does not make `-o`
replace files. There is currently no overwrite or replace-existing option.
With `--rename` (including the random rename implied by `--paranoia`), repeat
behavior follows the rename collision rules: random names may produce
additional outputs, while an occupied deterministic name can abort planning.

### Recursively scrub nested folders

All scrubbed JPEGs, including files discovered in nested directories, are
flattened into `$PWD/output/`. Nested directory structure is not preserved;
same-named files from different folders follow the duplicate and collision
rules described above.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --recursive
```

## Clean-inline mode (`--clean-inline`)

### Manually scrub one or more `.jpg` / `.jpeg` files in-place (**destructive**).

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --clean-inline "file1.jpg" "file2.jpeg"
```

### Scrub all JPEGs **in-place** (**destructively**) in the current directory (`-v "$PWD:/photos"`).

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --clean-inline
```

### Scrub **in-place** (**destructively**) recursively current directory and nested directories:

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --clean-inline --recursive
```

## Auto mode (`--from-input`)

Scrubs everything in a predefined input directory and saves output to another — useful for batch processing.

You **must** mount four volumes when using the default duplicate policy:

- `/photos/input` — input directory (e.g. `$PWD/input`)
- `/photos/output` — scrubbed files saved here
- `/photos/processed` — originals are moved here (or deleted if `--delete-original` is used)
- `/photos/errors` — verified duplicates and same-name content collisions are preserved here
- Any file ExifTool cannot scrub (e.g. corrupted JPEG) is logged and moved to `/photos/processed` so it does not loop

Moves into `/photos/processed` and `/photos/errors` use collision-safe archival.
An existing file, directory entry, or symlink is never replaced. Instead, the
new original is copied to a fresh temporary file on the archive filesystem and
atomically published under a random-suffixed name. Only then is the intake
source removed. If copying, publication, or source removal fails, scrubexif
reports an error and retains at least the source; a source-removal failure may
intentionally leave both safe copies.

### Example

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD/input:/photos/input" \
  -v "$PWD/output:/photos/output" \
  -v "$PWD/processed:/photos/processed" \
  -v "$PWD/errors:/photos/errors" \
  per2jensen/scrubexif:$VERSION --from-input
```

### Duplicate Handling

The filename alone never establishes that an upload is a duplicate. When the
destination name already exists, scrubexif first audits the existing output,
scrubs the incoming source in private staging, audits that result, and compares
the two audited byte streams by SHA-256:

- **Verified duplicate (identical audited bytes):** `--on-duplicate move` is the
  default and preserves the incoming original in `/photos/errors`. The run
  succeeds. `--on-duplicate delete` must be selected explicitly and deletes the
  source only after verification. `--on-duplicate fail` leaves the source in
  input and returns nonzero for users who prefer that stricter behavior.
- **Same filename, different content:** the default `move` policy preserves the
  incoming original in `/photos/errors`, reports a collision—not a duplicate—and
  returns a nonzero final status. With `delete`, scrubexif does not delete a
  non-duplicate; it leaves the source in input and returns nonzero.
- **Existing output fails audit:** scrubexif stops processing that file
  fail-closed. It does not trust, replace, or modify the existing output, and it
  leaves the incoming source in `/photos/input`. Other batch files may continue,
  but the final status is nonzero.

> **`--delete-original` is not the same as `--on-duplicate delete`**
>
> `--delete-original` deletes the original after a **successful** scrub instead
> of archiving it to `/photos/processed`. It applies to every file that scrubs
> cleanly, whether or not a duplicate existed.
>
> `--on-duplicate delete` deletes the incoming original only when it is a
> **verified duplicate** of an existing output. It never deletes the original
> of a successful non-duplicate scrub.

The `/photos/errors` mount is therefore required for the default `move` action.
If preserving a duplicate or collision there fails, the source stays in input
and the run reports an error.

```bash
# Preserve verified duplicates and collisions in /photos/errors (the default)
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --read-only --security-opt no-new-privileges \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --tmpfs /tmp \
  -v "$PWD/input:/photos/input" \
  -v "$PWD/output:/photos/output" \
  -v "$PWD/processed:/photos/processed" \
  -v "$PWD/errors:/photos/errors" \
  per2jensen/scrubexif:$VERSION --from-input --on-duplicate move
```

The `-v "$PWD/errors:/photos/errors"` mount is required by the default
`--on-duplicate move` policy.

## Options

- `--delete-original` — delete originals instead of moving them
- `--clean-inline` — scrub in-place (destructive); positional files/directories otherwise use safe-copy mode
- `--output PATH` — override output directory in default safe mode (not allowed with `--from-input` or `--clean-inline`)
- `--rename FORMAT` — rename output files using a format string; see [Filename sanitisation](#filename-sanitisation---rename) and [`doc/rename-spec.md`](https://github.com/per2jensen/scrubexif/blob/main/doc/rename-spec.md)
- `--rename-plan-max-files N` — stop rename planning after N files (default: 250,000)
- `--rename-plan-timeout-seconds SECONDS` — stop rename planning after this duration (default: 1,800)
- `--rename-plan-max-mib MIB` — stop rename planning when its temporary index exceeds MIB (default: 512)
- `-q`, `--quiet` — suppress all output on success
- `--on-duplicate {move|fail|delete}` - move verified duplicates by default, fail while retaining the source, or explicitly delete only after verification
- `--dry-run` - show what would be scrubbed, but don’t write files
- `--debug` - shortcut for `--log-level debug`; also enables extra diagnostic logging (takes precedence if `--log-level` is also supplied)
- `--log-level` - choices=["debug", "info", "warn", "error", "crit"], default="info"
- `--max-files N` - limit JPEG operation attempts; unsupported, temporary, unstable, and other skipped files do not consume the limit
- `--paranoia` - discard input APP metadata without restoring EXIF/XMP/IPTC/ICC; write and verify one canonical JFIF APP0 header
- `--preview` - scrub and audit every in-scope JPEG in temporary storage without publishing output or modifying sources; unavailable with `--from-input`
- `--copyright` - stamp a copyright notice into EXIF and XMP (replaces existing values)
- `--comment` - stamp a comment into EXIF and XMP (replaces existing values)
- `--show-container-paths` - include container paths alongside host paths in output
- `-r`, `--recursive` - Recurse into directories
- `--show-tags` - choices=["before", "after", "both"], show metadata tags before, after, or both for each image
- `--stable-seconds SECS` - auto-mode minimum mtime age; previously seen files must also have unchanged size and mtime (default: 120 seconds)
- `--state-file PATH|disabled` — Override stability tracking path or disable persistence entirely
- positional files/dirs — Optional list of files or directories (relative to `/photos` when running in Docker); default mode writes copies while `--clean-inline` replaces sources
- `--from-input` — Run in auto mode, consuming `/photos/input` and emitting to `/photos/output`
- `-v`, `--version` - show version and license

`--max-files` counts a JPEG when it is admitted for a scrub, dry-run plan, or
preview attempt. That slot remains consumed if the later attempt fails.
Unsupported files and JPEGs skipped as temporary or unstable do not consume a
slot, so discovery continues past them while looking for admitted candidates.
Discovery stops immediately after admitting `N` candidates; later directory
entries are outside the run and are not included in summary counters.
`--max-files 0` examines no entries.

Distinct hard-link pathnames are processed as distinct inputs. Scrubexif uses
filesystem identity to detect aliases and replacement races, but it does not
deduplicate those names: atomically replacing one hard-link directory entry
does not sanitize the other entries. Repeated references to the same resolved
pathname, including overlaps between an explicit file and directory, are
processed only once.

## Exit status

Exit status `0` means the run completed without scrub or post-processing
errors. Exit status `1` is returned when any file fails to scrub or audit, a
preview fails, a same-name file has different content, an existing output fails
audit, a destination conflict cannot be resolved, or an original cannot be
archived/deleted safely. Expected skips and verified duplicates handled by the
selected policy are not errors. With `--quiet`, successful output is
suppressed; on failure, the buffered diagnostics and final summary are written
to standard error.

Argument syntax errors reported by the command-line parser exit `2`. A handled
keyboard interruption (`SIGINT`) exits `130` and records `interrupted=1` in the
schema-2 summary; a handled termination (`SIGTERM`) exits `143` and records
`interrupted=1` as well. Help, version, and argument-parser exits occur before
an operational run and therefore do not emit `SCRUBEXIF_SUMMARY`; operational
runs emit exactly one final schema-2 summary, including controlled failures and
interruptions. If a classified JPEG is in flight when the signal arrives, it is
also recorded as one `failed` input with reason code `interrupted`; the
run-level interruption remains a separate `run_errors` fact.

The scrub pipeline and ICC extraction run in a fresh private system temporary
directory outside the output folder. The completed JPEG is independently parsed
against the active normal or paranoia policy before any of its bytes enter the
output folder. Only audited bytes are copied to a fresh, exclusively created
`.part` file on the destination filesystem, verified again by digest, and
atomically published. Writable-directory probes, state updates, previews, and
archive copies likewise reserve operation-owned temporary files and clean up
only those paths. Archive copies are digest-verified against the source before
the source is removed. After the atomic link or replacement, scrubexif performs
a best-effort directory `fsync` for crash durability. At startup it removes
stale operation-owned `.scrubexif_*` entries and state temporary files older
than 24 hours, leaving fresh and unrelated files untouched.

## Environment variables

| Variable | Purpose |
|---------|--------|
| `ALLOW_ROOT` | Permit execution as root (must be `1`) |
| `SCRUBEXIF_AUTOBUILD` | Auto-build `scrubexif:dev` on first test run when running pytest |
| `SCRUBEXIF_ON_DUPLICATE` | Duplicate policy (`move`/`fail`/`delete`) for auto mode; default `move`; invalid values warn and fall back to `move` |
| `SCRUBEXIF_STABLE_SECONDS` | Default stability window; malformed or negative values warn and fall back to `120` |
| `SCRUBEXIF_STATE` | Path to persistent mtime state tracking; `disabled`, `none`, or `-` disables state; supports CLI override |
| `SCRUBEXIF_PHOTOS_ROOT` | Override the `/photos` root for non-container runs |
| `SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS` | Wall-clock timeout for external tool calls; a value ≤ 0 disables it (default: 120) |
| `SCRUBEXIF_IMAGE` | Container image used by the demo and integration scripts |

Examples:

```sh
# Build image explicitly
make dev

# Standard test run (auto-build allowed)
pytest

# Strict run: fail if dev image is missing
SCRUBEXIF_AUTOBUILD=0 pytest
```

Scrub all `.jpg` files in subdirectories:

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --recursive
```

Dry-run (planning only):

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --dry-run
```

Mix recursion and dry-run:

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --recursive --dry-run
```

In clean-inline mode, files are scrubbed in place and replace the originals.
Auto-mode duplicate handling does not apply.

## Features

- Case insensitive, works on .jpg, .JPG, .jpeg & .JPEG
- Removes most EXIF, IPTC, and XMP metadata
- **Preserves** useful photography tags:
  - `ExposureTime`, `FNumber`, `ISO`
  - `Orientation`
  - `FocalLength`
- Reports `ImageSize` from the scrubbed JPEG structure rather than restoring it from EXIF
- Show tags before & after (see below)
- Preserves Color profile, with a compromise in scrubbing (see below)
- A --paranoia option to scrub color profile tags (see below)
- A --preview option to check tag before/after scrub (see below)
- An --on-duplicate option controlling what to do if a file in /output is already there
- Uses [ExifTool](https://exiftool.org/) inside a minimal Ubuntu base image
- Docker-friendly for pipelines and automation

### Metadata Preservation Strategy

By default, `scrubexif` preserves selected technical metadata such as **exposure settings**, **ISO**, **focal length**, **orientation**, and **color profile** information. Image dimensions remain available from the JPEG structure. Preserving the ICC profile helps images render consistently in color-managed environments.

For users who want stricter metadata minimization, an optional `--paranoia` mode is available.

### `--paranoia` Mode

When enabled, `--paranoia` disables ICC preservation and does not restore
EXIF, XMP, IPTC, or ICC data after jpegtran discards the input APP metadata.
It also runs jpegtran in strict mode and replaces all surviving recognized JFIF
APP0 data with exactly one canonical JFIF 1.01 header: unspecified density,
1x1 aspect ratio, and no thumbnail. Missing, duplicated, malformed, unknown,
or altered APP0 data in the completed output fails the independent audit.
Removing the ICC profile may degrade color rendering. JPEG structural fields
remain, and scrubexif does not inspect pixels, sidecars, or filenames unless
`--rename` is used.

Because `--paranoia` removes the EXIF `Orientation` tag, scrubexif first
losslessly applies the matching jpegtran orientation transform (rotate, flip,
transpose, or transverse) so the visible image stays upright after the tag is
gone. Sources whose orientation is already normal, absent, or unreadable are
left untransformed.

| Mode         | ICC Profile | Color Fidelity | Metadata policy |
|--------------|-------------|----------------|-----------------|
| *(default)*  | Preserved   | Best available | Selected technical tags restored |
| `--paranoia` | Removed     | May degrade     | No EXIF/XMP/IPTC/ICC restored; one canonical JFIF APP0 |

### Inspecting Metadata with `--show-tags`

The `--show-tags` option lets you inspect metadata **before**, **after**, or **both before and after** scrubbing. This is useful for:

- Auditing what data is present in your photos
- Verifying that scrubbed output removes private metadata
- Confirming what remains (e.g. focal length, exposure settings, etc.)

To inspect metadata without modifying files, pass `--dry-run`. Positional files
work in default safe-copy mode; `--clean-inline` is not required for selection.

```bash
# See tags BEFORE scrub (no modifications)
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION image.jpg --show-tags before --dry-run

# See both BEFORE and AFTER (scrub still happens)
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --clean-inline image.jpg --show-tags both
```

### Preview Mode (`--preview`)

The `--preview` option lets you **safely run and audit** the scrubbing process
on every JPEG selected by a normal non-auto invocation **without modifying the
original files or publishing output**. It works in default safe mode and with
`--clean-inline`; scrubexif rejects it only with `--from-input` auto mode,
whose stability, duplicate handling, state updates, and source-finalization
workflow is outside preview scope.

Preview is distinct from `--dry-run`: only explicit `--preview` runs the scrub
pipeline on a disposable copy of each admitted JPEG. A dry run records the
intended operations without running the pipeline or producing after-scrub
metadata, even when `--show-tags after` or `--show-tags both` is requested.
Preview uses normal discovery, recursion, filtering, and rename planning. It
attempts every eligible JPEG in scope unless `--max-files` sets a smaller bound;
unsupported and skipped files do not consume that bound.

This mode:

- Copies each original image to fresh temporary storage
- Scrubs and audits each temporary output with the selected policy
- Shows metadata **before and/or after** scrubbing
- Reports the destination and filename the equivalent real run would use
- Deletes all temporary files automatically
- Never creates the planned output directory, publishes output, alters sources,
  performs duplicate actions, or updates auto-mode state

The scrubbed preview files are intentionally not retained. After reviewing the
report, rerun the same command without `--preview` to publish the outputs or,
with `--clean-inline`, replace the selected sources.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION --preview --recursive --max-files 25 .
```

Combine `--preview --paranoia --show-tags both` to inspect that ICC profile
tags, including `ProfileID`, are absent after scrubbing.

### Filename sanitisation (`--rename`)

Filenames are a privacy vector that EXIF scrubbing alone does not address. A
filename like `2026-04-07_11-13-45.jpeg` reveals the exact capture time.
Camera-derived prefixes such as `D80_` or `Z50_` identify the device model.
`--rename` replaces the output filename with a format string you control, so
the original name never appears in the output.

**Design principle:** there is no auto-detection of prefixes or timestamps from
the original filename. If you want a prefix in the output, write it literally
in the format string. This makes behaviour explicit and predictable regardless
of what the camera named the file.

#### Format string tokens

| Token | Description |
|-------|-------------|
| `%r`  | Random hex string. Default length 8. Configure with `%r6`, `%r12`, etc. Maximum: 32. |
| `%u`  | RFC 4122 UUID v4 (e.g. `f47ac10b-58cc-4372-a567-0e02b2c3d479`). |
| `%n`  | Sequential counter per invocation. Zero-padded to 4 digits by default. Configure with `%n6`. Maximum: 12 digits. |
| `%Y`  | 4-digit year from EXIF `DateTimeOriginal` (e.g. `2026`). |
| `%m`  | 2-digit month from EXIF `DateTimeOriginal` (e.g. `04`). |
| `%%`  | Literal percent sign. |

Tokens `%d`, `%H`, `%M`, and `%S` are deliberately not supported — allowing
day or time-of-day in the output filename would undermine the purpose of the
tool. Using them produces an immediate error before any files are touched.

#### Examples

```bash
# Fully anonymous — 8-character random hex
--rename "%r8"                   # → d4e7b1a9.jpg

# Keep your camera prefix, remove the timestamp
--rename "D80_%r6"               # → D80_f3a91c.jpg

# Retain year and month only (sourced from EXIF DateTimeOriginal)
--rename "%Y%m_%r6"              # → 202604_f3a91c.jpg

# UUID — formally unique, visually unambiguous
--rename "%u"                    # → f47ac10b-58cc-4372-a567-0e02b2c3d479.jpg

# Sequential counter — one camera body at a time
--rename "D80_%n4"               # → D80_0001.jpg  D80_0002.jpg ...
```

#### Integration with existing flags

- `--paranoia` implies `--rename "%r8"` if no `--rename` is given. An explicit `--rename` always takes precedence.
- `--dry-run` prints proposed new filenames without modifying any files.
- `--clean-inline --rename` scrubs the file in place and renames it in the same directory. The original path disappears — this is intentional, since the user has explicitly opted into destructive in-place modification.
- Without `--rename`, original filenames are preserved (existing behaviour).

Before any scrub starts, rename mode makes two streaming passes through a
temporary SQLite index: first to inventory sources, then to reserve every
destination. This prevents a late collision from leaving a partially processed
batch without holding a very large directory hierarchy in memory. The initial
message warns that planning a large hierarchy may take time, and periodic
messages show the file count, elapsed time, and temporary-index size.

Existing files and other planned destinations are never overwritten. `%r`,
`%u`, and UUID fallbacks are re-rolled up to three times after a collision.
Deterministic formats such as literals, dates, or an occupied `%n` destination
abort the plan with a non-zero exit. Publication uses an atomic no-overwrite
operation as a final guard against a destination appearing after planning. A
late random-name collision is treated as normal active-filesystem activity:
scrubexif reserves another plan-safe name and publishes the already-scrubbed
temporary output there. It becomes an error only when no safe alternative can
be generated.

The planning circuit breakers default to 250,000 files, 1,800 seconds, and
512 MiB of temporary database storage. Adjust them with
`--rename-plan-max-files`, `--rename-plan-timeout-seconds`, and
`--rename-plan-max-mib`. A limit failure occurs before any source file is
modified.

#### Missing EXIF DateTimeOriginal

If `%Y` or `%m` is used and a file has no `EXIF DateTimeOriginal`, the file is
fully scrubbed as normal but the filename falls back to a UUID v4. A clear
warning is printed. The exit code is not affected — this is a handled fallback,
not an error.

```
WARNING: IMG_0042.jpeg — EXIF DateTimeOriginal absent,
         renamed to f47ac10b-58cc-4372-a567-0e02b2c3d479.jpg
```

#### Limits and validation

| Constraint | Limit |
|------------|-------|
| Prefix (literal chars before first token) | 16 chars |
| Postfix (literal chars after last token) | 16 chars |
| `%r` length | max 32 |
| `%n` digits | max 12 |
| Total expanded filename (before extension) | 64 chars |

Allowed literal characters: uppercase and lowercase letters, digits, hyphen
(`-`), underscore (`_`), space (` `). Dots, slashes, URL-encoded sequences, and
any other character produce an immediate error.

Full specification including validation order, collision handling, and
implementation notes → [`doc/rename-spec.md`](https://github.com/per2jensen/scrubexif/blob/main/doc/rename-spec.md)

## What It Cleans

The tool removes:

- GPS location data
- Camera serial numbers
- Software version strings
- Embedded thumbnails
- XMP/IPTC descriptive metadata
- MakerNotes contained in discarded input metadata

It **preserves** key tags important for photographers and viewers.

## Work on stable files

Scrubexif defers processing until a file is not changing. The use case I have built this for is uploading photos (jpegs from the camera) to a [photoprism](https://github.com/photoprism/photoprism) instance during dog shows to let owners quickly see the photos.

`Scrubexif` is started every 5 minutes by a systemd timer, and I could very well be uploading photos. `Scrubexif` takes (some) care not to start processing photos until they are finished being uploaded.

### Stability gate

A JPEG is eligible only if now - mtime >= stable_seconds (default 120).

If the file was seen before, its size and mtime must be unchanged since the last run.

A first-seen file whose mtime is already at least the threshold age is eligible
immediately. A younger file is deferred; on later runs it must be old enough
and, when a prior state entry exists, retain the recorded size and mtime.

### State tracking

A JSON file stores `{path: {size, mtime, seen}}` to remember previous runs:

- If you pass `--state-file` or set `SCRUBEXIF_STATE`, that exact path is used **only if writable**. If it is not writable, scrubexif logs a warning and disables state (mtime-only) instead of silently relocating it.
- When no explicit path is provided, scrubexif auto-selects `/photos/.scrubexif_state.json` if writable, otherwise `/tmp/.scrubexif_state.json`. The chosen auto path is logged; if neither is writable, state is disabled and mtime-only checks are used.
- Each run updates entries for observed files and prunes paths that no longer exist.
- Delete the state file to reset history.

### Temp/partial file filter

Filenames with common temp prefixes/suffixes are always skipped: prefixes ., ~, ._; suffixes .tmp, .part, .partial, .crdownload, .download, .upload, .cache, .swp, .swx, .lck, or names ending with any of those (e.g., photo.jpg.uploading).

These are still recorded in state but never processed while they look temporary.

#### Scope

Applies to auto mode (--from-input) only. Clean-inline mode stays unchanged.

Deferred temporary or unstable JPEGs contribute to the `skipped` summary field;
the diagnostic output records the specific reason. Duplicate and error handling
are otherwise unaffected.

### Configuration

CLI: `--stable-seconds N`.

Environment: `SCRUBEXIF_STABLE_SECONDS` if the flag is omitted. Default: 120.

## Integration (optional)

If you want scrubexif to automatically process newly arrived JPEG files and then trigger a PhotoPrism import, you can use the example script included in `scripts/run_scrubexif_photoprism.sh`.

This script:

- runs scrubexif in **auto mode** (`--from-input`)
- uses the hardened Docker flags recommended in this document
- requires scrubexif 0.8.0 or newer and a reconciled
  `SCRUBEXIF_SUMMARY schema=2` line
- **only triggers PhotoPrism indexing when new audited outputs were published**
- prevents overlapping runs through a lock file
- allows users to quickly integrate scrubexif into an existing SOOC → scrubbed → PhotoPrism pipeline

Legacy schema-1, missing, duplicated, malformed, or internally inconsistent
summaries fail closed and do not trigger PhotoPrism. The default image version
is `0.8.0`; set `SCRUBEXIF_VERSION` or `SCRUBEXIF_IMAGE` explicitly to select a
different schema-2-compatible image.

The script expects four host directories. Configure them with `INPUT_DIR`,
`OUTPUT_DIR`, `PROCESSED_DIR`, and `ERRORS_DIR`:

```text
/photos/input       # new JPEGs arrive here
/photos/output      # scrubbed JPEGs are written here
/photos/processed   # originals are moved here after scrub
/photos/errors      # verified duplicates and collisions are preserved here
```

These can be mapped to any host paths via `-v` mounts, as shown in the example.

### Integration script

The script in the repository **does not** set `ALLOW_ROOT=1`, for security reasons. If your system requires containers to run as root (e.g., some NAS systems), you can enable this explicitly by uncommenting the line shown in the script.

```bash
# -e ALLOW_ROOT=1 \
```

### Example systemd service and timer

```ini
[Unit]
Description=Run scrubexif and trigger PhotoPrism indexing

[Service]
Type=oneshot
ExecStart=/usr/local/bin/run_scrubexif_photoprism.sh
```

```ini
[Unit]
Description=Run scrubexif every 5 minutes

[Timer]
OnBootSec=300s
OnUnitActiveSec=5min
Unit=scrubexif.service

[Install]
WantedBy=timers.target
```

This makes scrubexif completely automatic in a PhotoPrism setup.

## User Privileges and Running as Root

By default, the `scrubexif` container runs as user ID 1000, not root. Confirm
the configured host directories are writable by that UID, or select a matching
non-root UID explicitly. The following command demonstrates the default user
without starting a photo-processing run:

```bash
VERSION=0.8.2; docker run --rm --read-only \
  --security-opt no-new-privileges --tmpfs /tmp \
  per2jensen/scrubexif:$VERSION --version
```

- Specify a custom UID with `--user $(id -u)` to match host permissions.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  per2jensen/scrubexif:$VERSION --version
```

## Hardening & Recommendations

Use these options when starting a container:

- [--read-only](https://docs.docker.com/reference/cli/docker/container/run/#read-only)
- [--security-opt no-new-privileges](https://docs.docker.com/reference/cli/docker/container/run/#security-opt)
- `--tmpfs /tmp`

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
mkdir -p input output processed errors
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD/input:/photos/input" \
  -v "$PWD/output:/photos/output" \
  -v "$PWD/processed:/photos/processed" \
  -v "$PWD/errors:/photos/errors" \
  per2jensen/scrubexif:$VERSION --from-input
```

What these flags do (and how they can bite you)

- **`--read-only`** mounts the container root filesystem as read-only so the image can’t be mutated at runtime. All app writes *must* land in writable mounts such as `/photos/*`.  
  - *Watch out*: Docker does not make `/tmp` writable automatically. Supply
    `--tmpfs /tmp`, and ensure custom state or duplicate-archive paths are on
    writable mounts.
- **`--security-opt no-new-privileges`** blocks any attempt to gain more privileges (e.g. via setuid binaries).  
  - *Watch out*: commands that expect to invoke `sudo`, or wrappers that rely on setuid/setgid helpers inside the container, will fail. `scrubexif` does not need them, but surrounding tooling might.

If you orchestrate with Kubernetes, set `readOnlyRootFilesystem: true` and `allowPrivilegeEscalation: false` to mirror these flags. Always verify that mounted host directories (input/output/processed/errors/state) stay writable by the container UID when the root filesystem is locked down.

Avoid using symbolic links for input, output, processed, or errors paths. Due to Docker's volume resolution behavior, symlinks are flattened and no longer detectable inside the container.

Ensure the input, output, processed, and errors directories exist on the host,
are not files or symlinks, and are writable by the container user.

## Known limitations

> Symlinked input paths are not detected inside the container

If you bind-mount a symbolic link (e.g. `-v $(pwd)/symlink:/photos/input`), Docker resolves the symlink before passing it to the container. For safety, avoid mounting symbolic links to any of the required directories.

> Host-path display may omit a top-level mount prefix

When a directory on a separate host mount (for example `/data/...`) is
bind-mounted at `/photos`, the host paths printed in messages are resolved from
the container's mount table and may appear relative to that mount (for example
`/billeder/...` instead of `/data/billeder/...`). The files are still written
to the mounted directory; only the displayed path is affected. Use
`--show-container-paths` to see the unambiguous `/photos/...` form.

> FUSE mounts cannot be bind-mounted into the container

Docker cannot bind-mount a directory that lives on a FUSE filesystem such as a
pCloud Drive, rclone, sshfs, or Google Drive mount, because the Docker daemon
cannot resolve the user's FUSE mount. The bind mount fails with an error like
`mkdir ...: file exists`. Copy the files to a regular local directory first, or
use a local sync folder if the provider offers one.

## Docker Images

Published images use immutable release or refresh tags. `latest` is a movable
convenience tag and points to the newest release or successful scheduled
refresh. A release failure rolls back the new release tag where possible and
does not move or delete the previously published `latest` image.

| Tag          | Description                                                   | Docker Hub | Example Usage  |
|--------------|---------------------------------------------------------------|------------|----------------|
| `:0.x.y`     | Immutable semantic-versioned application release              | ✅ Yes     | `docker pull per2jensen/scrubexif:0.7.28`   |
| `:0.x.y-N`   | Immutable Saturday rebuild of release `0.x.y`                  | ✅ Yes     | `docker pull per2jensen/scrubexif:0.7.28-1` |
| `:latest`    | Most recent signed and scanned release or Saturday refresh     | ✅ Yes     | `docker pull per2jensen/scrubexif:latest` |
| `:dev`       | Development version; may be broken or incomplete              | ❌ No      | `docker run --rm --read-only --security-opt no-new-privileges --tmpfs /tmp scrubexif:dev` |

### Weekly image refresh

At 04:37 UTC every Saturday, the image is rebuilt from the exact Git tag of
the latest stable release. The rebuild uses the current Ubuntu 24.04 packages
without changing the scrubexif application source or application version.

Before publication, the rebuilt image must pass the full test suite, CLI and
OCI-label checks, an SPDX SBOM generation, and a Grype gate that rejects High
or Critical vulnerabilities. The immutable refresh tag is pushed and signed
by digest with cosign before its SBOM attestation is attached. Only after those
steps succeed is `:latest` moved to the refreshed image.

Refreshes use numeric tags such as `0.7.28-1`, `0.7.28-2`, and so on. They do
not create GitHub Releases and do not update the stable version examples in
README.md, this document, or the project page. Their SBOM, SARIF report,
source revision, digest, Rekor entry, and workflow provenance are recorded in
`doc/build-history.json` and the repository audit directories. Scheduled
refresh SBOM and SARIF files are stored as `.gz` archives to limit checkout
size; the signed registry attestation still contains the original SPDX JSON.

🔄 The release and refresh pipelines automatically update build-history.json, which contains metadata for each uploaded image.

> Pull Images

Versioned image:

```bash
VERSION=0.8.2; docker pull per2jensen/scrubexif:$VERSION
```

Pull the movable `latest` image:

```bash
docker pull per2jensen/scrubexif:latest
```

Release and refresh images are published only after their respective test,
scan, signing, and attestation gates succeed.

>`:dev` is a local development tag and is not pushed to Docker Hub.

🧼 Run to scrub all .jpg and .jpeg files in the current directory

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run -it --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:$VERSION
```

🛠️ Show version and help

```bash
VERSION=0.8.2; docker run --rm --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  per2jensen/scrubexif:$VERSION --version
VERSION=0.8.2; docker run --rm --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  per2jensen/scrubexif:$VERSION --help
```

## Viewing Metadata

To inspect the metadata of an image before/after scrubbing:

```bash
exiftool "image.jpg"
```

Inside the container (optional):

The container path is `/photos/image.jpg` because the command bind-mounts the
current host directory at `/photos`.

```bash
RUN_AS_UID=${RUN_AS_UID:-$(id -u)}
RUN_AS_GID=${RUN_AS_GID:-$(id -g)}
if [ "$RUN_AS_UID" -eq 0 ]; then
    echo "Running as root is not allowed"
    exit 1
fi
VERSION=0.8.2; docker run --rm \
  --user "$RUN_AS_UID:$RUN_AS_GID" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  --entrypoint exiftool \
  per2jensen/scrubexif:$VERSION "/photos/image.jpg"
```

## Inspecting the Image Itself

To view embedded labels and metadata:

```bash
VERSION=0.8.2; docker inspect per2jensen/scrubexif:$VERSION | jq '.[0].Config.Labels'
```

You can also check the digest and ID:

```bash
VERSION=0.8.2; docker image inspect per2jensen/scrubexif:$VERSION --format '{{.RepoDigests}}'
```

## Image Signing and Supply Chain Verification

### The problem cosign solves

When you pull a Docker image, a signature lets you verify that its immutable
digest was signed under an expected identity and was not changed afterwards.
It does not establish that the source, workflow, runner, or signed content was
safe or uncompromised.

`scrubexif` uses [cosign](https://github.com/sigstore/cosign) keyless signing via the [Sigstore](https://sigstore.dev) public infrastructure. Every release image (starting with 0.7.16) is signed by the GitHub Actions workflow that built it, using a short-lived certificate issued from a GitHub OIDC identity. The signing event is recorded in the [Rekor](https://rekor.sigstore.dev) transparency log. The project does not store a long-lived image-signing private key.

When you verify an image, cosign checks three things simultaneously:

1. The cryptographic signature matches the image digest — confirming the image was not modified after signing
2. The signing certificate was issued to the exact GitHub Actions workflow in this repository — confirming it was not signed by some other party
3. The signing event is recorded in Rekor's append-only transparency log

### Installing cosign

**Linux (amd64):**
```bash
curl -sSfL https://github.com/sigstore/cosign/releases/latest/download/cosign-linux-amd64 \
  -o /usr/local/bin/cosign
chmod +x /usr/local/bin/cosign
```

**macOS (Homebrew):**
```bash
brew install cosign
```

**Windows:**
```powershell
winget install sigstore.cosign
```

Or download a binary directly from the [cosign releases page](https://github.com/sigstore/cosign/releases).

### Verifying a release image

For the current release image, require the exact release-workflow identity:

```bash
cosign verify per2jensen/scrubexif:0.7.28 \
  --certificate-identity="https://github.com/per2jensen/scrubexif/.github/workflows/release.yml@refs/heads/main" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com"
```

For an immutable weekly refresh tag such as `0.7.28-1`, replace the image tag
and require the refresh workflow instead:

```bash
cosign verify per2jensen/scrubexif:0.7.28-1 \
  --certificate-identity="https://github.com/per2jensen/scrubexif/.github/workflows/image-refresh.yml@refs/heads/main" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com"
```

Cosign output varies by version. When certificate details are displayed, these
fields are useful corroborating evidence:

| Field | What it proves |
|---|---|
| `Build Signer URI` | The exact workflow file that performed the signing |
| `GitHub Workflow SHA` | The Git commit the image was built from |
| `Run Invocation URI` | A direct link to the GitHub Actions run |
| `Runner Environment` | `github-hosted` — signed on GitHub's own infrastructure |
| `OIDC Issuer` | `token.actions.githubusercontent.com` — GitHub issued the identity token |
| `Source Repository URI` | `https://github.com/per2jensen/scrubexif` — your expected repository |

The `--certificate-identity` and issuer arguments make a mismatched signing
identity fail verification. Certificate claims are bound to the short-lived
certificate issued for that workflow run.

### Verifying the SBOM attestation

Each release also attaches the SPDX SBOM as a signed [in-toto attestation](https://in-toto.io/) directly to the image in the registry. You can retrieve and verify it:

```bash
cosign verify-attestation per2jensen/scrubexif:0.7.28 \
  --type spdxjson \
  --certificate-identity="https://github.com/per2jensen/scrubexif/.github/workflows/release.yml@refs/heads/main" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  | jq '.payload | @base64d | fromjson | .predicate.name'
```

This verifies that the attestation is bound to the selected image and was
signed under the expected release-workflow identity. It does not independently
prove the accuracy or completeness of the SBOM contents.

### Checking the Rekor transparency log entry

Every release's `doc/build-history.json` records the Rekor log URL for that release. You can also look it up directly:

```bash
# Get the image digest
DIGEST=$(docker inspect --format='{{index .RepoDigests 0}}' \
  per2jensen/scrubexif:0.7.16 | cut -d'@' -f2)

# Search Rekor for entries matching this digest
rekor-cli search --sha "$DIGEST"
```

Or simply visit the URL recorded in `build-history.json` under `cosign.rekor_log_entry` for that release — for example, the 0.7.16 entry is at `https://search.sigstore.dev/?logIndex=1203521350`.

### What a verified certificate looks like

Here is the actual certificate from the `0.7.16` release for reference:

```
Build Signer URI:          https://github.com/per2jensen/scrubexif/.github/workflows/release.yml@refs/heads/main
Build Signer Digest:       df28a7e75b33da47830aefe715a53dad738fc5fa
GitHub Workflow Trigger:   workflow_dispatch
GitHub Workflow Name:      Manual Docker Release
GitHub Workflow Repository: per2jensen/scrubexif
Runner Environment:        github-hosted
Source Repository URI:     https://github.com/per2jensen/scrubexif
Source Repository Ref:     refs/heads/main
OIDC Issuer:               https://token.actions.githubusercontent.com
Run Invocation URI:        https://github.com/per2jensen/scrubexif/actions/runs/23804852692/attempts/1
```

### Why sign by digest, not tag?

Docker tags are mutable — the same tag can point to a different image at any time. `scrubexif` signs the image by its immutable `sha256` digest, so the signature is permanently bound to a specific set of bytes. Even if someone pushed a different image under the same tag, the signature would not match and verification would fail.

### Supply chain artefacts in build-history.json

From release `0.7.16` onwards, each release or refresh entry in
`doc/build-history.json` includes:

```json
"cosign": {
  "signed": true,
  "rekor_log_entry": "https://search.sigstore.dev/?logIndex=1203521350",
  "image_digest": "per2jensen/scrubexif@sha256:b48daee1..."
},
"sbom": {
  "file": "sbom-0.7.16.spdx.json",
  "release_asset_url": "https://github.com/per2jensen/scrubexif/releases/download/v0.7.16/sbom-0.7.16.spdx.json"
},
"build": {
  "runner": "Linux-X64",
  "github_run_id": "23804852692",
  "github_run_url": "https://github.com/per2jensen/scrubexif/actions/runs/23804852692"
}
```

This gives every release and refresh a permanent, human-readable audit trail
linking the Docker image digest to the exact source commit, the CI run that
built it, the Sigstore transparency log entry, and the SBOM.

## Dev setup

On Ubuntu, create an isolated virtual environment and install the native tools
plus the project's test dependencies:

```bash
sudo apt-get update
sudo apt-get install -y libimage-exiftool-perl libjpeg-turbo-progs python3-venv
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

## Test Image

To verify that a specific scrubexif Docker image functions correctly, the test suite supports containerized testing using any image tag. By default, it uses the local tag  `scrubexif:dev` for testing. You can override this with the `SCRUBEXIF_IMAGE` environment variable.

Default behavior:

When running pytest, the following fallback is used if no override is set:

```python
IMAGE_TAG = os.getenv("SCRUBEXIF_IMAGE", "scrubexif:dev")
```

This means that the tests will attempt to run:

`docker run --read-only --security-opt no-new-privileges ... scrubexif:dev ...`

A good methodology is:

```bash
make dev-clean
make test
```

## See version and license

The `--version` option prints the version and a short license notice:

```bash
docker run --rm per2jensen/scrubexif:latest --version
```

The complete `LICENSE` file is packaged in the installed Python distribution at
`scrubexif-<version>.dist-info/licenses/LICENSE`. It is not copied into the
`scrubexif` package beside `scrub.py`.

To print the complete license from the image:

```bash
docker run --rm --entrypoint python3 per2jensen/scrubexif:latest -c \
  'from importlib.metadata import distribution; package = distribution("scrubexif"); license_text = package.read_text("licenses/LICENSE"); assert license_text is not None, "packaged LICENSE not found"; print(license_text, end="")'
```

From a shell inside the container, use the same Python lookup without the
`docker run` prefix:

```bash
python3 -c \
  'from importlib.metadata import distribution; package = distribution("scrubexif"); license_text = package.read_text("licenses/LICENSE"); assert license_text is not None, "packaged LICENSE not found"; print(license_text, end="")'
```

## License

Licensed under GNU GENERAL PUBLIC LICENSE v3, see the supplied file "LICENSE" for details.

THERE IS NO WARRANTY FOR THE PROGRAM, TO THE EXTENT PERMITTED BY APPLICABLE LAW, not even for MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See section 15 and section 16 in the supplied "LICENSE" file.

## Related Tools

- [ExifTool](https://github.com/exiftool/exiftool) — metadata inspection and editing
- [file-manager-scripts](https://github.com/per2jensen/file-manager-scripts) — Nautilus context-menu integration

`scrubexif` focuses on **automated, container-friendly workflows** with **safe defaults** for photographers.

## Feedback

Suggestions, issues, or pull requests are always welcome.  
Maintained by **Per Jensen**

## Project Homepage

Source code, issues, and Dockerfile available on GitHub:

👉 [https://github.com/per2jensen/scrubexif](https://github.com/per2jensen/scrubexif)

📦 **Docker Hub**: [per2jensen/scrubexif](https://hub.docker.com/r/per2jensen/scrubexif)

## Reference

### CLI Options (`scrubexif.py`)

All arguments are passed to `python3 -m scrubexif.scrub` inside the container.

| Option | Description |
|---|---|
| `--clean-inline` | Destructive, in-place scrubbing. Without it, positional inputs use safe-copy mode. |
| `--comment TEXT` | Stamp a comment into EXIF and XMP (replaces existing values; UTF-8 value truncated at 4,096 bytes with a warning). |
| `--copyright TEXT` | Stamp a copyright notice into EXIF and XMP (replaces existing values; UTF-8 value truncated at 1,024 bytes with a warning). |
| `--debug` | Shortcut for `--log-level debug`; enables extra diagnostic logging. |
| `--delete-original` | Auto mode only. Delete originals instead of moving them to `/photos/processed`. |
| `--dry-run` | Print planned actions without modifying files. |
| `files...` | Positional files/directories (relative to `/photos` in Docker). Safe-copy mode is the default; add `--clean-inline` only to replace sources. |
| `--from-input` | Auto mode. Reads `/photos/input`, writes to `/photos/output`, and moves originals to `/photos/processed` (or deletes with `--delete-original`). |
| `--log-level {debug,info,warn,error,crit}` | Set log verbosity (default: `info`). |
| `--max-files N` | Limit JPEG operation attempts. Unsupported and skipped files do not consume the limit. |
| `--on-duplicate {move,fail,delete}` | Auto-mode policy for verified duplicates. Default `move` preserves them in `/photos/errors`; `fail` leaves the source in input and returns nonzero; explicit `delete` removes it only after output audit and byte-identity verification. Same-name different content is always a nonzero collision. |
| `-o`, `--output` PATH | Override output directory in default safe mode. Not allowed with `--from-input` or `--clean-inline`. |
| `--paranoia` | Do not restore EXIF, XMP, IPTC, or ICC after input APP metadata is discarded. Write and verify one canonical JFIF APP0 header. |
| `--preview` | Scrub and audit every in-scope JPEG in disposable storage without publishing output or modifying sources. Honors `--max-files`; unavailable with `--from-input`. |
| `-q`, `--quiet` | Suppress all output on success. |
| `-r`, `--recursive` | Recurse into directories when scanning. |
| `--rename FORMAT` | Rename output files using a format string. Tokens: `%r` (hex), `%u` (UUID), `%n` (counter), `%Y` (year from EXIF), `%m` (month from EXIF). See [`doc/rename-spec.md`](https://github.com/per2jensen/scrubexif/blob/main/doc/rename-spec.md). |
| `--rename-plan-max-files N` | Stop rename planning if more than `N` source files would be indexed (default: 250,000). |
| `--rename-plan-timeout-seconds SECONDS` | Stop rename planning after this wall-clock duration (default: 1,800). |
| `--rename-plan-max-mib MIB` | Stop rename planning when its temporary SQLite index exceeds this size (default: 512 MiB). |
| `--show-container-paths` | Include container paths alongside host paths in output. |
| `--show-tags {before,after,both}` | Print metadata before/after scrub for each file. |
| `--stable-seconds SECS` | Auto mode: require at least this mtime age and, for previously seen files, unchanged size and mtime (default: 120). |
| `--state-file PATH\|disabled` | Override stability tracking path or disable persistence (`disabled`, `none`, or `-`). |
| `-v`, `--version` | Show version and license. |

**Constraints**

- `--from-input` cannot be used with `--clean-inline`.
- `--preview` cannot be used with `--from-input` auto mode.
- `--paranoia` cannot be combined with `--copyright` or `--comment`.
- `--output` cannot be used with `--clean-inline` or `--from-input`.
- `--max-files` must be non-negative. Rename-planning limits must be positive;
  the timeout must also be finite.
- Positional `files...` use default safe copy mode unless `--clean-inline` is supplied.
