# SPDX-License-Identifier: GPL-3.0-or-later

import os
from pathlib import Path

import pytest
from PIL import Image

from tests._docker import docker_available

os.environ.setdefault("SCRUBEXIF_STABLE_SECONDS", "0")

SAMPLE_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 100  # Minimal fake JPEG header


def create_fake_jpeg(path: Path, color: str = "white"):
    image = Image.new("RGB", (10, 10), color)
    image.save(path, "JPEG", quality=85)


def pytest_collection_modifyitems(config, items):
    """Skip Docker-dependent tests when the daemon is unreachable.

    Args:
        config: Pytest configuration object.
        items: Collected test items about to be run.

    Returns:
        None.
    """
    if docker_available():
        return
    skip_docker = pytest.mark.skip(reason="Docker daemon unavailable")
    for item in items:
        if item.get_closest_marker("docker") is not None:
            item.add_marker(skip_docker)
