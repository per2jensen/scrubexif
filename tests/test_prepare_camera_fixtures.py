# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration tests for privacy-safe camera fixture preparation."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scrubexif.jpeg_audit import audit_jpeg


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "prepare_camera_fixtures.py"
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
SOURCE_IMAGE = ASSETS_DIR / "sample_with_gps_exif.jpg"
COMMITTED_FIXTURES_DIR = ASSETS_DIR / "camera"

skipif_no_exiftool = pytest.mark.skipif(
    not shutil.which("exiftool"),
    reason="exiftool not installed",
)


def _run_exiftool(arguments: list[str], path: Path) -> str:
    """Run ExifTool and return its JSON output as text."""
    result = subprocess.run(
        ["exiftool", "-j", "-G1", "-n", *arguments, str(path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _tag_value(tags: dict[str, object], tag_name: str) -> object:
    """Return one ExifTool value by its ungrouped tag name."""
    for key, value in tags.items():
        if key == tag_name or key.endswith(f":{tag_name}"):
            return value
    return None


def _seed_private_metadata(path: Path) -> None:
    """Set known private values that the preparation script must remove."""
    result = subprocess.run(
        [
            "exiftool",
            "-overwrite_original",
            "-GPSLatitude=12.5",
            "-GPSLatitudeRef=N",
            "-GPSLongitude=45.0",
            "-GPSLongitudeRef=E",
            "-EXIF:SerialNumber=REALSERIAL-123",
            "-EXIF:LensSerialNumber=REALLENS-456",
            "-EXIF:OwnerName=Private Owner",
            "-EXIF:Artist=Private Artist",
            "-EXIF:Copyright=Private Copyright",
            "-EXIF:ImageUniqueID=PRIVATE-UID",
            "-IFD0:HostComputer=PrivateHostComputer",
            "-EXIF:LensModel=PrivateLensModel",
            "-EXIF:LensInfo=10 20 3 4",
            "-EXIF:LensMake=PrivateLensMake",
            "-XMP-dc:Rights=PrivateRights",
            "-XMP-dc:Creator=Private Creator",
            "-XMP-dc:Publisher=Private Publisher <private@example.com>",
            "-XMP-xmp:CreatorTool=PrivateCreatorTool",
            "-XMP-xmpMM:DerivedFrom=PrivateDerivedFrom",
            "-XMP:History=PrivateHistory",
            "-IPTC:City=PrivateCity",
            "-IPTC:Caption-Abstract=PrivateCaption",
            "-Comment=PrivateComment",
            "-Make=RealMake",
            "-Model=RealModel",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@skipif_no_exiftool
def test_prepare_camera_fixtures_redacts_and_sets_neutral_gps(
    tmp_path: Path,
) -> None:
    """Redacted fixtures carry neutral GPS and synthetic serial values only."""
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "fixtures"
    manifest_path = tmp_path / "manifest.json"
    input_dir.mkdir()
    shutil.copy(SOURCE_IMAGE, input_dir / "photo.jpg")
    _seed_private_metadata(input_dir / "photo.jpg")

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--input-dir",
            str(input_dir),
            "--output-dir",
            str(output_dir),
            "--manifest",
            str(manifest_path),
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr or result.stdout
    outputs = list(output_dir.glob("*.jpg"))
    assert len(outputs) == 1

    audit = audit_jpeg(outputs[0])
    assert audit.gps_present()
    assert not audit.embedded_image_present()

    tags = json.loads(_run_exiftool([], outputs[0]))[0]
    assert _tag_value(tags, "GPSLatitude") == 90
    assert _tag_value(tags, "GPSLongitude") == 0
    assert str(_tag_value(tags, "SerialNumber")).startswith("CAMERA-TEST-")
    assert str(_tag_value(tags, "SerialNumber")) != "REALSERIAL-123"
    assert str(_tag_value(tags, "LensSerialNumber")).startswith("CAMERA-TEST-")
    assert str(_tag_value(tags, "LensSerialNumber")) != "REALLENS-456"
    assert _tag_value(tags, "Make") == "FixtureCamera"
    assert _tag_value(tags, "Model") == "FixtureModel"
    assert _tag_value(tags, "Rights") == "FixtureRights"
    assert _tag_value(tags, "Description") == "FixtureDescription"
    assert _tag_value(tags, "City") == "FixtureCity"
    assert _tag_value(tags, "Caption-Abstract") == "FixtureCaption"
    for forbidden_tag in (
        "OwnerName",
        "Artist",
        "Copyright",
        "ImageUniqueID",
        "Creator",
        "HostComputer",
        "LensModel",
        "LensInfo",
        "LensMake",
        "Publisher",
        "CreatorTool",
        "DerivedFrom",
        "History",
        "Comment",
    ):
        assert _tag_value(tags, forbidden_tag) is None, forbidden_tag

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest) == 1
    assert manifest[0]["output"] == outputs[0].name
    assert manifest[0]["gps_latitude"] == 90
    assert manifest[0]["gps_longitude"] == 0


@pytest.mark.skipif(
    not COMMITTED_FIXTURES_DIR.is_dir(),
    reason="committed camera fixtures not present",
)
@skipif_no_exiftool
def test_committed_camera_fixtures_are_privacy_safe() -> None:
    """Every committed camera fixture is neutral and matches its manifest."""
    files = sorted(
        path
        for path in COMMITTED_FIXTURES_DIR.iterdir()
        if path.suffix.lower() in {".jpg", ".jpeg"}
    )
    if not files:
        pytest.skip("committed camera fixtures directory is empty")

    manifest_path = COMMITTED_FIXTURES_DIR / "manifest.json"
    assert manifest_path.is_file(), "camera fixtures require a manifest"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_by_name = {entry["output"]: entry for entry in manifest}

    for fixture in files:
        audit = audit_jpeg(fixture)
        assert audit.gps_present(), fixture.name
        assert not audit.embedded_image_present(), fixture.name

        tags = json.loads(_run_exiftool([], fixture))[0]
        assert _tag_value(tags, "GPSLatitude") == 90, fixture.name
        assert _tag_value(tags, "GPSLongitude") == 0, fixture.name
        assert str(_tag_value(tags, "SerialNumber")).startswith("CAMERA-TEST-"), fixture.name
        assert str(_tag_value(tags, "LensSerialNumber")).startswith("CAMERA-TEST-"), fixture.name
        assert _tag_value(tags, "Make") == "FixtureCamera", fixture.name
        assert _tag_value(tags, "Model") == "FixtureModel", fixture.name
        assert _tag_value(tags, "Rights") == "FixtureRights", fixture.name
        assert _tag_value(tags, "Description") == "FixtureDescription", fixture.name
        assert _tag_value(tags, "City") == "FixtureCity", fixture.name
        assert _tag_value(tags, "Caption-Abstract") == "FixtureCaption", fixture.name
        for forbidden_tag in (
            "OwnerName",
            "Artist",
            "Copyright",
            "ImageUniqueID",
            "Creator",
            "HostComputer",
            "LensModel",
            "LensInfo",
            "LensMake",
            "Publisher",
            "CreatorTool",
            "DerivedFrom",
            "History",
            "Comment",
        ):
            assert _tag_value(tags, forbidden_tag) is None, fixture.name

        entry = manifest_by_name.get(fixture.name)
        assert entry is not None, fixture.name
        assert entry["sha256"] == hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert entry["gps_latitude"] == 90
        assert entry["gps_longitude"] == 0
