#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare redacted real-camera fixtures for the committed test corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrubexif.jpeg_audit import audit_jpeg


NEUTRAL_GPS_LATITUDE = 90.0
NEUTRAL_GPS_LONGITUDE = 0.0
SYNTHETIC_SERIAL_PREFIX = "CAMERA-TEST"


def _sha256(path: Path) -> str:
    """Return a file's lowercase SHA-256 digest.

    Args:
        path: Existing regular file to hash.

    Returns:
        Hexadecimal digest of the file contents.
    """
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _jpeg_paths(directory: Path) -> list[Path]:
    """Return sorted, non-symlink JPEG files from a directory.

    Args:
        directory: Directory containing source camera photos.

    Returns:
        JPEG paths found directly in the directory.
    """
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file()
        and not path.is_symlink()
        and path.suffix.lower() in {".jpg", ".jpeg"}
    )


def _redact(
    source: Path,
    destination: Path,
    serial_prefix: str,
) -> None:
    """Copy and redact one source photo into a committed-safe fixture.

    Args:
        source: Original camera photo.
        destination: Redacted destination path.
        serial_prefix: Synthetic serial-number prefix for identifying fields.

    Raises:
        RuntimeError: If ExifTool or the independent audit cannot process the
            redacted fixture.
    """
    shutil.copy2(source, destination)
    serial = f"{serial_prefix}-{_sha256(source)[:12]}"
    command = [
        "exiftool",
        "-overwrite_original",
        "-gps:all=",
        "-EXIF:SerialNumber=",
        "-EXIF:LensSerialNumber=",
        "-EXIF:BodySerialNumber=",
        "-EXIF:CameraSerialNumber=",
        "-EXIF:InternalSerialNumber=",
        "-EXIF:OwnerName=",
        "-EXIF:Artist=",
        "-EXIF:Copyright=",
        "-EXIF:ImageUniqueID=",
        "-IFD0:HostComputer=",
        "-EXIF:LensModel=",
        "-EXIF:LensInfo=",
        "-EXIF:LensMake=",
        "-XMP-dc:Rights=",
        "-XMP-dc:Creator=",
        "-XMP-dc:Publisher=",
        "-XMP-xmp:CreatorTool=",
        "-XMP-xmpMM:DerivedFrom=",
        "-XMP:History=",
        "-XMP:all=",
        "-MakerNotes:all=",
        "-IPTC:all=",
        "-Comment=",
        "-ThumbnailImage=",
        "-PreviewImage=",
        "-IFD1:all=",
        "-MPF:all=",
        "-Photoshop:all=",
        "-MPImage2=",
        "-JpgFromRaw=",
        "-OtherImage=",
        f"-EXIF:SerialNumber={serial}",
        f"-EXIF:LensSerialNumber={serial}-LENS",
        "-EXIF:Make=FixtureCamera",
        "-EXIF:Model=FixtureModel",
        f"-GPSLatitude={NEUTRAL_GPS_LATITUDE}",
        "-GPSLatitudeRef=N",
        f"-GPSLongitude={NEUTRAL_GPS_LONGITUDE}",
        "-GPSLongitudeRef=E",
        "-GPSAltitude=0",
        "-GPSMapDatum=WGS-84",
        "-XMP-dc:Rights=FixtureRights",
        "-XMP-dc:Description=FixtureDescription",
        "-IPTC:City=FixtureCity",
        "-IPTC:Caption-Abstract=FixtureCaption",
        str(destination),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"exiftool failed for {source}: {result.stderr.strip()}"
        )

    audit = audit_jpeg(destination)
    if not audit.gps_present():
        raise RuntimeError(f"Redacted fixture lost synthetic GPS data: {destination}")
    if audit.embedded_image_present():
        raise RuntimeError(f"Redacted fixture retained an embedded image: {destination}")


def _verify(destination: Path, serial_prefix: str) -> dict[str, object]:
    """Verify a redacted fixture contains only approved synthetic metadata.

    Args:
        destination: Redacted fixture path.
        serial_prefix: Synthetic serial-number prefix to expect.

    Returns:
        Verification facts recorded in the manifest.

    Raises:
        RuntimeError: If verification fails or ExifTool is unavailable.
    """
    result = subprocess.run(
        ["exiftool", "-j", "-n", str(destination)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(f"exiftool verification failed: {result.stderr.strip()}")
    try:
        records = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("exiftool verification returned invalid JSON") from exc
    if len(records) != 1 or not isinstance(records[0], dict):
        raise RuntimeError("exiftool verification returned an unexpected record")

    tags = records[0]
    if float(tags.get("GPSLatitude", 0)) != NEUTRAL_GPS_LATITUDE:
        raise RuntimeError(f"Redacted fixture has unexpected GPS latitude: {destination}")
    if float(tags.get("GPSLongitude", 0)) != NEUTRAL_GPS_LONGITUDE:
        raise RuntimeError(f"Redacted fixture has unexpected GPS longitude: {destination}")
    serial = str(tags.get("SerialNumber", ""))
    if not serial.startswith(serial_prefix):
        raise RuntimeError(f"Redacted fixture has unexpected serial number: {destination}")
    forbidden_tags = {
        "OwnerName",
        "Artist",
        "Copyright",
        "ImageUniqueID",
        "HostComputer",
        "LensModel",
        "LensInfo",
        "LensMake",
        "Publisher",
        "CreatorTool",
        "DerivedFrom",
        "History",
        "Comment",
    }
    for forbidden_tag in forbidden_tags:
        if forbidden_tag in tags or any(
            key.endswith(f":{forbidden_tag}") for key in tags
        ):
            raise RuntimeError(
                f"Redacted fixture retained {forbidden_tag}: {destination}"
            )

    return {
        "gps_latitude": NEUTRAL_GPS_LATITUDE,
        "gps_longitude": NEUTRAL_GPS_LONGITUDE,
        "serial": serial,
    }


def main(argv: list[str] | None = None) -> int:
    """Run the fixture preparation workflow.

    Args:
        argv: Command-line arguments, or None to use ``sys.argv``.

    Returns:
        Process exit status.
    """
    parser = argparse.ArgumentParser(
        description="Prepare privacy-safe real-camera JPEG fixtures for tests."
    )
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Manifest path (default: <output-dir>/manifest.json)",
    )
    parser.add_argument(
        "--serial-prefix",
        default=SYNTHETIC_SERIAL_PREFIX,
        help=f"Synthetic serial prefix (default: {SYNTHETIC_SERIAL_PREFIX})",
    )
    args = parser.parse_args(argv)

    input_dir = args.input_dir
    output_dir = args.output_dir
    if not input_dir.is_dir():
        print(f"❌ Input directory does not exist: {input_dir}", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("exiftool"):
        print("❌ exiftool is required to prepare fixtures", file=sys.stderr)
        return 1

    manifest_path = args.manifest if args.manifest is not None else output_dir / "manifest.json"
    manifest: list[dict[str, object]] = []
    for source in _jpeg_paths(input_dir):
        source_digest = _sha256(source)
        destination = output_dir / f"fixture-{source_digest[:12]}.jpg"
        if destination.exists():
            destination.unlink()
        _redact(source, destination, args.serial_prefix)
        facts = _verify(destination, args.serial_prefix)
        manifest.append(
            {
                "source_sha256": source_digest,
                "output": destination.name,
                "sha256": _sha256(destination),
                **facts,
            }
        )

    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"✅ Prepared {len(manifest)} redacted fixture(s) in {output_dir}")
    print(f"✅ Manifest written to {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
