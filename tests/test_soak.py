# SPDX-License-Identifier: GPL-3.0-or-later
"""Long-running auto-mode soak against real JPEG assets.

This soak runs the real container in auto mode against real, committed camera
fixtures by default, and can be pointed at your own photos with ``SOAK_ASSET``
or ``SOAK_ASSET_DIR``. It verifies that:

- fresh uploads are deferred by the stability gate;
- outputs pass the independent normal-mode audit;
- sensitive tags present in the source (GPS, serials, owner/artist) are gone;
- verified duplicates are handled without errors;
- corrupted inputs fail closed and are archived for inspection.

Control via env (defaults shown):
  SOAK_MINUTES=10
  SOAK_INTERVAL_SEC=30
  SOAK_STABLE_SECONDS=120
  SOAK_BATCH=3
  SOAK_ASSET=tests/assets/sample_with_gps_exif.jpg   # single file override
  SOAK_ASSET_DIR=tests/assets/camera                 # directory of real JPEGs

Mark: pytest -m soak
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from scrubexif.jpeg_audit import audit_jpeg, scrubbed_output_violations
from tests._docker import mk_mounts, run_container

pytestmark = [pytest.mark.soak, pytest.mark.docker]

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSET_DIR = REPO_ROOT / "tests" / "assets" / "camera"
FALLBACK_ASSET = REPO_ROOT / "tests" / "assets" / "sample_with_gps_exif.jpg"


def _env_int(name: str, default: int) -> int:
    """Read a non-negative integer environment override."""
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _collect_assets() -> list[Path]:
    """Return the real JPEG assets to feed the soak.

    Precedence: ``SOAK_ASSET``, then ``SOAK_ASSET_DIR``, then the committed
    camera corpus, then the GPS-bearing fallback fixture.
    """
    single = os.getenv("SOAK_ASSET")
    if single:
        return [Path(single)]

    directory = os.getenv("SOAK_ASSET_DIR")
    if directory:
        assets = _jpeg_files(Path(directory))
        if assets:
            return assets

    assets = _jpeg_files(DEFAULT_ASSET_DIR)
    if assets:
        return assets
    return [FALLBACK_ASSET]


def _jpeg_files(directory: Path) -> list[Path]:
    """Return JPEG files directly under *directory*, any filename case."""
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg"}
    )


def _stats(output: Path, processed: Path) -> tuple[int, int]:
    """Return the number of scrubbed outputs and archived originals."""
    return len(_jpeg_files(output)), len(_jpeg_files(processed))


def _parse_summary(cp: subprocess.CompletedProcess[str]) -> dict[str, str]:
    """Extract the schema-2 summary fields from a container run."""
    for line in cp.stdout.splitlines():
        if line.startswith("SCRUBEXIF_SUMMARY "):
            fields: dict[str, str] = {}
            for token in line.split()[1:]:
                key, _, value = token.partition("=")
                fields[key] = value
            return fields
    raise AssertionError(f"no SCRUBEXIF_SUMMARY in output:\n{cp.stdout}\n{cp.stderr}")


def _exiftool_tags(path: Path) -> dict[str, object]:
    """Read ExifTool tag names for one file, returning an empty dict on failure."""
    result = subprocess.run(
        ["exiftool", "-j", "-n", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        return {}
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {}
    if not data or not isinstance(data[0], dict):
        return {}
    return data[0]


def _sensitive_keys(tags: dict[str, object]) -> set[str]:
    """Return tag names that scrubexif should remove in normal mode."""
    return {
        key
        for key in tags
        if any(token in key.upper() for token in ("GPS", "SERIAL", "OWNER", "ARTIST"))
    }


def _assert_scrubbed_output(path: Path, source_sensitive: set[str]) -> None:
    """Assert an output passes the independent audit and lost sensitive tags."""
    audit = audit_jpeg(path)
    violations = scrubbed_output_violations(
        audit,
        paranoia=False,
        copyright_text=None,
        comment_text=None,
    )
    assert not violations, f"scrubbed output failed audit: {violations}"
    if source_sensitive:
        remaining = source_sensitive & set(_exiftool_tags(path))
        assert not remaining, f"sensitive tags survived scrub: {sorted(remaining)}"


def test_real_time_soak(tmp_path: Path) -> None:
    """Run the container repeatedly and verify real scrub progress over time."""
    minutes = _env_int("SOAK_MINUTES", 10)
    interval = _env_int("SOAK_INTERVAL_SEC", 30)
    stable = _env_int("SOAK_STABLE_SECONDS", 120)
    batch = _env_int("SOAK_BATCH", 3)
    assets = _collect_assets()

    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    processed_dir = tmp_path / "processed"
    errors_dir = tmp_path / "errors"
    state_dir = tmp_path / "state"
    for directory in (input_dir, output_dir, processed_dir, errors_dir, state_dir):
        directory.mkdir()

    mounts = mk_mounts(input_dir, output_dir, processed_dir) + [
        "-v",
        f"{errors_dir}:/photos/errors",
        "-v",
        f"{state_dir}:/photos/state",
    ]
    main_envs = {
        "SCRUBEXIF_STABLE_SECONDS": str(stable),
        "SCRUBEXIF_STATE": "/photos/state/soak.json",
    }
    # Fault-injection cycles bypass the age gate with a fresh, throwaway state.
    fault_envs = {
        "SCRUBEXIF_STABLE_SECONDS": "0",
        "SCRUBEXIF_STATE": "/tmp/.scrubexif_state.fault.json",
    }

    deadline = time.time() + minutes * 60
    cycle = 0
    produced = 0
    scrub_checked = False
    first_output_name: str | None = None
    last_out = 0
    last_proc = 0

    while time.time() < deadline:
        cycle += 1
        for index in range(batch):
            produced += 1
            shutil.copy(
                assets[(produced - 1) % len(assets)],
                input_dir / f"soak_{cycle:04d}_{index:02d}.jpg",
            )

        cp = run_container(
            mounts=mounts,
            args=["--from-input", "--log-level", "info"],
            capture_output=True,
            envs=main_envs,
        )
        summary = _parse_summary(cp)
        assert summary["schema"] == "2"

        cur_out, cur_proc = _stats(output_dir, processed_dir)
        if cycle == 1 and stable > 0:
            assert cp.returncode == 0, cp.stdout + cp.stderr
            assert cur_out == 0, "fresh uploads bypassed the stability gate"
        else:
            assert cp.returncode == 0, cp.stdout + cp.stderr
            assert int(summary["errors"]) == 0, cp.stdout

        if cur_out > 0 and not scrub_checked:
            out_file = _jpeg_files(output_dir)[0]
            original = processed_dir / out_file.name
            source_sensitive = (
                _sensitive_keys(_exiftool_tags(original))
                if original.exists()
                else set()
            )
            _assert_scrubbed_output(out_file, source_sensitive)
            first_output_name = out_file.name
            scrub_checked = True

        assert cur_out >= last_out
        assert cur_proc >= last_proc
        last_out, last_proc = cur_out, cur_proc
        time.sleep(interval)

    assert last_out > 0
    assert last_proc >= last_out
    assert first_output_name is not None

    # Verified-duplicate path: re-upload the original under the same name.
    original = processed_dir / first_output_name
    assert original.exists()
    shutil.copy(original, input_dir / first_output_name)
    cp = run_container(
        mounts=mounts,
        args=["--from-input"],
        capture_output=True,
        envs=fault_envs,
    )
    summary = _parse_summary(cp)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert int(summary["duplicates_handled"]) >= 1, cp.stdout
    assert int(summary["errors"]) == 0, cp.stdout
    assert (errors_dir / first_output_name).exists()

    # Corrupted-input path: must fail closed and archive the original.
    corrupt = input_dir / "corrupt_final.jpg"
    corrupt.write_bytes(b"definitely-not-a-jpeg")
    cp = run_container(
        mounts=mounts,
        args=["--from-input"],
        capture_output=True,
        envs=fault_envs,
    )
    summary = _parse_summary(cp)
    assert cp.returncode == 1, cp.stdout + cp.stderr
    assert int(summary["errors"]) >= 1, cp.stdout
    assert not corrupt.exists()
    assert (processed_dir / corrupt.name).exists()
