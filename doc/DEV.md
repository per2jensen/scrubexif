

# Various DEV tips

## Linting, typing, and tests

Create a virtual environment and install the development tools:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Run the gates the same way CI does:

```bash
.venv/bin/ruff check scrubexif tests
.venv/bin/mypy scrubexif
python3 -m pytest -q
```

`ruff` and `mypy` configuration lives in `pyproject.toml`. The project targets
Python 3.10+ and enforces 100-column source, a curated Ruff rule set, and
`mypy --strict` on the `scrubexif` package.

## Preparing privacy-safe camera fixtures

Real camera JPEGs are the best way to exercise metadata, compression, and IFD
structures that synthetic images do not reproduce. Committing untouched camera
files is unsafe because they can contain GPS coordinates, serial numbers, owner
names, copyright text, and embedded thumbnails.

Use `scripts/prepare_camera_fixtures.py` to create a redacted corpus from local
camera photos:

```bash
python3 scripts/prepare_camera_fixtures.py \
  --input-dir /path/to/private/camera-photos \
  --output-dir tests/assets/camera \
  --manifest tests/assets/camera/manifest.json
```

The script copies every `.jpg` / `.jpeg` in the input directory and:

- removes real GPS, serial numbers, owner, artist, copyright, unique image IDs,
  host computer, lens model/info/make, publisher, creator tool, derived-from
  references, XMP rights/creator/history, IPTC, JPEG comments, maker notes, and
  embedded images;
- writes synthetic serial numbers with a `CAMERA-TEST-` prefix;
- writes `FixtureCamera` / `FixtureModel` as the camera make and model;
- writes neutral 90.0° N / 0.0° E GPS coordinates;
- writes controlled `FixtureRights`, `FixtureDescription`, `FixtureCity`, and
  `FixtureCaption` values into XMP and IPTC so removal tests have known data to
  prove they scrub;
- verifies the result with the independent JPEG auditor;
- records SHA-256 digests and the applied synthetic values in a manifest.

Keep the private originals out of the repository. `tests/private-assets/` is
already ignored by Git and remains the place for full-fidelity local testing.
Commit only the redacted `tests/assets/camera/` output and its manifest.

## Soak testing

`pytest -m soak` runs a real-time container soak of auto mode. It needs a
local Docker daemon and the `scrubexif:dev` image (set `SCRUBEXIF_IMAGE` to
use a different tag).

Controls (defaults in parentheses):

- `SOAK_MINUTES` (10)
- `SOAK_INTERVAL_SEC` (30)
- `SOAK_STABLE_SECONDS` (120)
- `SOAK_BATCH` (3)
- `SOAK_ASSET` — a single JPEG to use, or `SOAK_ASSET_DIR` — a directory of
  JPEGs

By default the soak feeds the redacted `tests/assets/camera/` fixtures. To
soak against your own photos:

```bash
SOAK_ASSET_DIR=/path/to/photos pytest -m soak
```

Each cycle uploads fresh JPEGs, runs the container in `--from-input` mode, and
checks that the stability gate deferred fresh files, that the schema-2 summary
reports no errors, and (once output appears) that one scrubbed output passes
the independent JPEG audit and no longer contains GPS/serial/owner/artist
tags. After the timed loop it also exercises a verified duplicate and a
corrupted input.

## Full test gate

`pytest-all-gates.sh` cleanly rebuilds the development image with
`make dev-nuke`, runs the complete suite in one pytest invocation (`-m ""`,
which overrides the default marker exclusions), then installs the Syft and
Grype versions pinned in `.github/security-tools.json`. It generates an SPDX
SBOM for the tested image, refreshes a temporary Grype database, and fails on
High or Critical findings.

Environment:

- `SCRUBEXIF_IMAGE` (default `scrubexif:dev`)
- `SKIP_REBUILD=1` — skip the dev-nuke rebuild and reuse an existing image
- `SOAK_ASSET_DIR` (default `tests/private-assets`)
- `SOAK_MINUTES`, `SOAK_INTERVAL_SEC`, `SOAK_STABLE_SECONDS`, `SOAK_BATCH`

The security gate requires network access to install the pinned tools and
download vulnerability data. Its tools, SBOM, SARIF report, and database cache
are created in a temporary directory and removed when the script exits.

```bash
./pytest-all-gates.sh
```

Skip the expensive rebuild when you only want to re-run the tests:

```bash
SKIP_REBUILD=1 ./pytest-all-gates.sh
```

`make dev-nuke` prunes all reclaimable Docker build caches and unused images
before rebuilding, so `SKIP_REBUILD=1` is the right choice for quick re-runs.

## Interruption stress test

`pytest -m interrupt` spawns the CLI as a real subprocess and delivers a random
`SIGINT` or `SIGTERM` at a random delay across the auto, `-o`, and
`--clean-inline` pipelines. It verifies the process exits 130/143 with a
schema-2 summary and measures the signal-to-exit latency.

Controls (defaults in parentheses):

- `INTERRUPT_ITERATIONS` (10) — runs per pipeline
- `INTERRUPT_BATCH` (30) — JPEGs copied per run
- `INTERRUPT_MIN_DELAY` (0.5), `INTERRUPT_MAX_DELAY` (2.5) — seconds before the signal
- `INTERRUPT_LATENCY_BOUND` (10) — maximum allowed seconds to exit after the signal
- `INTERRUPT_SEED` (42) — random seed for reproducible signal/delay choices
- `INTERRUPT_ASSET_DIR` — real photos to use (defaults to `tests/assets/camera`)

## Nautilus :dev copy

```bash
docker rm scrubexif-nautilus-dev-pin 2>/dev/null
docker rmi scrubexif:nautilus-dev    2> /dev/null

docker tag scrubexif:dev scrubexif:nautilus-dev
docker create \
  --name scrubexif-nautilus-dev-pin \
  scrubexif:nautilus-dev >/dev/null
```
