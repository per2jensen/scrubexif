# scrubexif — safe usage examples

This page shows the main ways to run scrubexif. Every command is written as a
complete, hardened `docker run` invocation so you can copy and paste it without
accidentally running as root, writing to the wrong place, or leaving a
container writable.

The goal is the same everywhere: remove privacy-sensitive JPEG metadata
(GPS, serial numbers, maker notes, and more) without ever publishing an
unaudited result.

## Read this first

- **Check the exit status.** `0` means success, `1` means a controlled failure,
  `2` is a command-line syntax error, `130` is a handled `SIGINT`, and `143` is
  a handled `SIGTERM`. Do not publish output if the command did not exit `0`.
- **Do not run as root.** The image refuses root unless `ALLOW_ROOT=1` is set.
  Every example below passes your own UID/GID so the mounted files are owned by
  you.
- **scrubexif does not inspect pixels, sidecar files, or filenames** (unless
  `--rename` is used). It cannot remove faces, license plates, text in the
  image, or information stored next to the JPEG. For high-stakes use, verify the
  resulting files yourself before publishing them.
- **Default mode preserves a few technical tags and the ICC colour profile.**
  Use `--paranoia` when you want maximum metadata removal.

## Why the Docker flags look like this

Every example uses the same hardening flags:

- `--rm` removes the container after it exits.
- `--user "$(id -u):$(id -g)"` runs as your user, not root, so files land with
  your ownership.
- `--read-only` makes the container root filesystem read-only.
- `--security-opt no-new-privileges` prevents privilege escalation inside the
  container.
- `--tmpfs /tmp` provides a writable, ephemeral `/tmp` (required by scrubexif).
- `-v ...` mounts only the directories you intend to touch.

Cloud/FUSE folders (pCloud Drive, rclone, sshfs, Google Drive mounts) cannot be
bind-mounted into the container; copy them to a regular local directory first.

Replace `per2jensen/scrubexif:0.8.2` with the exact immutable tag you have
verified. Prefer a pinned tag over `:latest` for reproducible, auditable runs.

## Modes at a glance

| Mode / flag | What it does | Destructive? |
|---|---|---|
| Default safe mode | Writes scrubbed copies to `output/` (or `-o DIR`); originals untouched | No |
| `--clean-inline` | Replaces the selected files in place | Yes |
| `--from-input` (auto mode) | Intake pipeline: `input/` → `output/`, originals to `processed/`, duplicates to `errors/` | Moves/deletes originals |
| `--preview` | Scrubs a disposable copy and reports, without publishing | No |
| `--dry-run` | Prints the plan without scrubbing or writing | No |
| `--rename FORMAT` | Replaces identifying output filenames | Only with `--clean-inline` or output modes |
| `--paranoia` | Removes EXIF/XMP/IPTC/ICC; writes one canonical JFIF header | Only with `--clean-inline` or output modes |
| `--show-tags` | Prints metadata before/after | No |
| `--copyright`, `--comment` | Stamps text into EXIF/XMP | Only with `--clean-inline` or output modes |

## Default safe mode — copy the current directory

Scrubs every `*.jpg` / `*.jpeg` (any case) in the current directory and writes
clean copies to `$PWD/output/`. Originals are never modified. The run is
refused if `output/` already exists, to avoid clobbering a previous result.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2
```

## Default safe mode — write to a specific directory

`-o` writes to a directory you choose. The path is relative to the photos
root — the directory you bind-mount at `/photos` — not to your shell's
`$PWD`. Because `-o` is explicit, a pre-existing directory is accepted.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  -o scrubbed
```

Results land in `$PWD/scrubbed/` here because this example mounts `$PWD` at
`/photos`. If you mount a different directory there, `-o` resolves inside that
directory instead. Displayed paths are host paths by default; add
`--show-container-paths` to also see the `/photos/...` form.

## Default safe mode — recurse into subdirectories

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --recursive
```

All results are flattened into `output/`: nested directory structure is not
preserved, and two files with the same name in different folders will collide
(one becomes a duplicate or a collision). Use `--rename` for unique names when
your tree may contain repeated filenames.

## Clean-inline mode — replace files in place (destructive)

This overwrites the selected files. There is no output directory and no undo.
Make sure the originals are backed up.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --clean-inline --recursive
```

## Auto mode — batch intake (PhotoPrism style)

Auto mode processes a watched intake directory. Create the four host
directories first; they must exist and be writable by your UID.

```bash
mkdir -p input output processed errors
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD/input:/photos/input" \
  -v "$PWD/output:/photos/output" \
  -v "$PWD/processed:/photos/processed" \
  -v "$PWD/errors:/photos/errors" \
  per2jensen/scrubexif:0.8.2 \
  --from-input
```

What happens in auto mode:

- stable JPEGs in `input/` are scrubbed into `output/`;
- originals are moved to `processed/`;
- verified duplicates are moved to `errors/` by default;
- same-name/different-content collisions are moved to `errors/` and exit
  nonzero;
- files that look temporary or are still being written are skipped until a
  later run.

Two different "delete" flags apply to different situations:

- `--delete-original` deletes the original after a **successful** scrub instead
  of archiving it to `processed/`.
- `--on-duplicate delete` deletes the incoming original only when it is a
  **verified duplicate** of an existing output.

Use `--on-duplicate fail` to reject duplicates instead of moving them, and
`--stable-seconds 300` to raise the "still being uploaded" window.

## Preview mode — check the result without publishing

Scrubs a disposable copy and audits it, but writes nothing and modifies
nothing.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --preview --recursive
```

## Dry run — see the plan without scrubbing files

Prints the intended actions without running the scrub pipeline or writing any
scrubbed file. Default safe mode may still create an empty `output/` directory.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --dry-run --recursive
```

## Rename — remove identifying filenames

Filenames can leak capture time or camera model. `--rename` replaces the output
name with a format string. `%r8` is an 8-character random hex name; `%u` is a
UUID; `%Y` and `%m` use the EXIF year and month.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --clean-inline --rename "%r8" --recursive
```

With `--paranoia`, `%r8` is implied when no `--rename` is given.

## Paranoia mode — maximum metadata removal

Removes EXIF, XMP, IPTC, and the ICC profile, then writes one canonical JFIF
header. The EXIF orientation is applied first so photos do not appear rotated.
In default safe mode this writes **copies** to `output/` with randomized
filenames (because `--paranoia` implies `--rename "%r8"`); the originals are not
touched. Add `--clean-inline` only if you want the originals replaced in place.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --paranoia --recursive
```

## Inspect metadata before and after

Use `--show-tags before` with `--dry-run` to inspect without modifying files.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  image.jpg --show-tags before --dry-run
```

To see both before and after a real scrub, use `--show-tags both`.

## Stamp copyright or comment

`--copyright` and `--comment` write text into EXIF/XMP. They cannot be combined
with `--paranoia`.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  --copyright "© 2026 Example" --comment "For the website"
```

## Quiet mode

Suppress all output on success; failures still print diagnostics and the final
summary to standard error.

```bash
docker run --rm \
  --user "$(id -u):$(id -g)" \
  --read-only --security-opt no-new-privileges \
  --tmpfs /tmp \
  -v "$PWD:/photos" \
  per2jensen/scrubexif:0.8.2 \
  -q
```

## Always verify the result

Scrubexif's own independent audit already runs before publication, but for
anything you intend to publish, verify the output yourself with a second,
independent toolchain.

First check metadata with Exiv2, an implementation unrelated to ExifTool:

```bash
exiv2 -pa output/photo.jpg
```

Then get a privacy-focused second opinion from mat2, which lists the
"harmful" metadata it would remove:

```bash
mat2 -s output/photo.jpg
```

Finally confirm the file actually decodes as a valid JPEG:

```bash
djpeg -outfile /dev/null output/photo.jpg && echo "decodes OK"
```

Confirm the sensitive tags you care about are absent and that only the
technical tags you expected remain. For maximum metadata removal, run with
`--paranoia` and re-check.

These tools are packaged separately; on Debian/Ubuntu install them with
`sudo apt-get install exiv2 mat2 libjpeg-turbo-progs`.
