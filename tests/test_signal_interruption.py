# SPDX-License-Identifier: GPL-3.0-or-later
"""Real-signal interruption stress across the three scrub pipelines.

Spawns the CLI as a subprocess for auto, clean-inline, and ``-o`` pipelines,
each iteration on a fresh copy of real JPEGs, then delivers a random SIGINT or
SIGTERM at a random delay. Over many runs this lands interrupts at a variety of
points in discovery, scrubbing, audit, publication, and finalization.

Mark: ``pytest -m interrupt``
"""

from __future__ import annotations

import contextlib
import os
import random
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.interrupt

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSET_DIR = REPO_ROOT / "tests" / "assets" / "camera"
FALLBACK_ASSET = REPO_ROOT / "tests" / "assets" / "sample_with_gps_exif.jpg"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _jpeg_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg"}
    )


def _assets() -> list[Path]:
    """Return the real JPEG assets to scrub, with a private-photos override."""
    directory = os.getenv("INTERRUPT_ASSET_DIR")
    if directory:
        assets = _jpeg_files(Path(directory))
        if assets:
            return assets
    assets = _jpeg_files(DEFAULT_ASSET_DIR)
    return assets or [FALLBACK_ASSET]


def _subprocess_env(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["SCRUBEXIF_PHOTOS_ROOT"] = str(root)
    env["SCRUBEXIF_STABLE_SECONDS"] = "0"
    return env


def _spawn(root: Path, argv: list[str]) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "scrubexif.cli", *argv],
        cwd=REPO_ROOT,
        env=_subprocess_env(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _prepare_pipeline(
    pipeline: str,
    work: Path,
    assets: list[Path],
    batch: int,
) -> tuple[Path, list[str]]:
    """Create a fresh input layout and return the photos root and CLI args."""
    root = work / pipeline
    root.mkdir(parents=True)
    if pipeline == "auto":
        for name in ("input", "output", "processed", "errors"):
            (root / name).mkdir()
        for index in range(batch):
            shutil.copy2(
                assets[index % len(assets)],
                root / "input" / f"photo_{index:02d}.jpg",
            )
        return root, ["--from-input", "--state-file", "disabled"]

    for index in range(batch):
        shutil.copy2(
            assets[index % len(assets)],
            root / f"photo_{index:02d}.jpg",
        )
    if pipeline == "output":
        return root, ["-o", "out", "--state-file", "disabled"]
    return root, ["--clean-inline", "--recursive", "--state-file", "disabled"]


def test_interruptions_across_pipelines(tmp_path: Path) -> None:
    """Signal each pipeline repeatedly and verify fast, correct interruption."""
    seed = _env_int("INTERRUPT_SEED", 42)
    iterations = _env_int("INTERRUPT_ITERATIONS", 10)
    batch = _env_int("INTERRUPT_BATCH", 30)
    min_delay = _env_float("INTERRUPT_MIN_DELAY", 0.5)
    max_delay = _env_float("INTERRUPT_MAX_DELAY", 2.5)
    latency_bound = _env_float("INTERRUPT_LATENCY_BOUND", 10.0)
    assets = _assets()

    rng = random.Random(seed)
    interrupted = 0
    completed_early = 0
    latencies: list[float] = []

    for pipeline in ("auto", "output", "inline"):
        for iteration in range(iterations):
            work = tmp_path / f"{pipeline}_{iteration:02d}"
            root, argv = _prepare_pipeline(pipeline, work, assets, batch)
            proc = _spawn(root, argv)

            delay = rng.uniform(min_delay, max_delay)
            sig = rng.choice([signal.SIGINT, signal.SIGTERM])
            time.sleep(delay)
            with contextlib.suppress(ProcessLookupError):
                os.kill(proc.pid, sig)

            started = time.monotonic()
            try:
                out, err = proc.communicate(timeout=latency_bound)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                pytest.fail(
                    f"{pipeline} iteration {iteration} did not exit within "
                    f"{latency_bound}s after a signal"
                )
            latency = time.monotonic() - started

            expected = 130 if sig == signal.SIGINT else 143
            if proc.returncode == expected:
                latencies.append(latency)
                assert "interrupted=1" in out
                assert "schema=2" in out
                interrupted += 1
            elif proc.returncode == 0:
                completed_early += 1
            else:
                pytest.fail(
                    f"{pipeline} iteration {iteration} exited {proc.returncode} "
                    f"after {sig}:\n{out}\n{err}"
                )

    assert interrupted >= iterations, (
        f"only {interrupted} of {3 * iterations} runs were interrupted"
    )
    if latencies:
        mean = sum(latencies) / len(latencies)
        print(
            f"interrupt latency: min={min(latencies):.3f}s "
            f"max={max(latencies):.3f}s mean={mean:.3f}s "
            f"(interrupted={interrupted}, completed_early={completed_early})"
        )
