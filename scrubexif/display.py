# SPDX-License-Identifier: GPL-3.0-or-later
"""User-facing logging, version, and metadata display helpers."""

import logging
import subprocess
from pathlib import Path

from .__about__ import (
    __license__,
    __version__,
)
from .context import (
    ScrubContext,
    default_context,
)
from .paths import (
    _format_path_with_host,
)
from .subprocess_tools import tool_timeout


def setup_logger(level: str = "info") -> logging.Logger:
    level_map = {
        "debug": logging.DEBUG,
        "info": logging.INFO,
        "warn": logging.WARNING,
        "error": logging.ERROR,
        "crit": logging.CRITICAL,
    }
    logger = logging.getLogger("scrubexif")
    logger.setLevel(level_map.get(level.lower(), logging.INFO))
    handler = logging.StreamHandler()
    formatter = logging.Formatter("🔎 [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False
    return logger


log = logging.getLogger("scrubexif")

DEBUG_ENV_VARS = (
    "ALLOW_ROOT",
    "SCRUBEXIF_STATE",
    "SCRUBEXIF_ON_DUPLICATE",
    "SCRUBEXIF_STABLE_SECONDS",
    "SCRUBEXIF_IMAGE",
    "SCRUBEXIF_AUTOBUILD",
    "SCRUBEXIF_SUBPROCESS_TIMEOUT_SECONDS",
)


def show_version() -> None:
    """Print version and license values sourced from ``__about__.py``.

    Returns:
        None.
    """
    print(f"scrubexif {__version__}")
    print(__license__)


# Safety checks

def print_tags(file: Path, label: str = "", ctx: ScrubContext | None = None) -> None:
    if ctx is None:
        ctx = default_context()
    try:
        result = subprocess.run(
            ["exiftool", "-a", "-G1", "-s", str(file.absolute())],   # security advice on https://exiftool.org/
            capture_output=True, text=True, timeout=tool_timeout()
        )
        print(f"\n📸 Tags {label} {_format_path_with_host(file, ctx=ctx)}:")
        print(result.stdout.strip())
    except subprocess.TimeoutExpired as exc:
        print(f"❌ Failed to read tags: exiftool timed out after {exc.timeout:g}s")
    except FileNotFoundError:
        print("❌ Failed to read tags: exiftool not found")
    except Exception as e:
        print(f"❌ Failed to read tags: {e}")


# Temp output handling

