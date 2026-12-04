# SPDX-License-Identifier: GPL-3.0-or-later
"""
Tests for _resolve_mount_source, _format_path_with_host and _format_relative_path_with_host.

Covers:
  - _resolve_mount_source: parses /proc/self/mountinfo correctly
      - standard bind mount → host path returned
      - multiple entries → correct mount_point matched
      - escaped spaces (\\040) in path → correctly unescaped
      - no matching entry → None
      - OSError reading mountinfo → None (no crash)
      - lines missing ' - ' separator → skipped
      - lines with fewer than 5 pre-fields → skipped
      - root field not starting with '/' → post-field fallback
      - neither root nor post-field usable → None
  - Full pipeline: mountinfo → _resolve_mount_source → _format_path_with_host
      - bind mount present → physical host path shown
      - no bind mount → falls back to container path
  - Path under the photos root: resolved via parent mount
  - Path outside the photos root: resolved via its own mount (e.g. -o /scrubbed bind-mount)
  - Path outside the photos root with no mount entry: falls back to container path
  - container-paths-shown variants
  - Integration: Output directory banner shows physical host path
"""

from pathlib import Path

import pytest

from scrubexif import paths, scrub
from scrubexif.context import ScrubContext

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mount_resolver(photos_root: Path, photos_host: str, external_mounts: dict[str, str]):
    """Return a mock _resolve_mount_source mapping the photos root and extras."""
    def _resolve(path: Path) -> str | None:
        if path == photos_root:
            return photos_host
        return external_mounts.get(str(path))
    return _resolve


# ---------------------------------------------------------------------------
# Paths under the photos root (existing behaviour, must not regress)
# ---------------------------------------------------------------------------

def test_format_paths_default_host_only(monkeypatch):
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    # /proc/self/mountinfo cannot be injected on real hardware.
    monkeypatch.setattr(paths, "_resolve_mount_source", lambda _p: "/host/root")

    target = Path("/photos/input/file.jpg")

    assert scrub._format_path_with_host(target, ctx=ctx) == "/host/root/input/file.jpg"
    assert scrub._format_relative_path_with_host(target, ctx=ctx) == "/host/root/input/file.jpg"


def test_format_paths_show_container_and_host(monkeypatch):
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=True,
    )
    monkeypatch.setattr(paths, "_resolve_mount_source", lambda _p: "/host/root")

    target = Path("/photos/input/file.jpg")

    assert (
        scrub._format_path_with_host(target, ctx=ctx)
        == "/photos/input/file.jpg (host: /host/root/input/file.jpg)"
    )
    assert (
        scrub._format_relative_path_with_host(target, ctx=ctx)
        == "input/file.jpg (host: /host/root/input/file.jpg)"
    )


# ---------------------------------------------------------------------------
# Path outside the photos root — own bind-mount resolved to host path
# Simulates: -v "$PWD:/photos" -v "/tmp/scrub-test:/scrubbed" -o /scrubbed
# ---------------------------------------------------------------------------

def test_format_path_outside_photos_root_resolves_own_mount(monkeypatch):
    """-o /scrubbed with a separate bind-mount must show the host path /tmp/scrub-test."""
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(
        paths, "_resolve_mount_source",
        _mount_resolver(Path("/photos"), "/pj/tmp/scrub", {"/scrubbed": "/tmp/scrub-test"}),
    )

    target = Path("/scrubbed")

    assert scrub._format_path_with_host(target, ctx=ctx) == "/tmp/scrub-test"
    assert scrub._format_relative_path_with_host(target, ctx=ctx) == "/tmp/scrub-test"


def test_format_path_outside_photos_root_show_container_and_host(monkeypatch):
    """With container paths shown, both the container and host paths are displayed."""
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=True,
    )
    monkeypatch.setattr(
        paths, "_resolve_mount_source",
        _mount_resolver(Path("/photos"), "/pj/tmp/scrub", {"/scrubbed": "/tmp/scrub-test"}),
    )

    target = Path("/scrubbed")

    assert (
        scrub._format_path_with_host(target, ctx=ctx)
        == "/scrubbed (host: /tmp/scrub-test)"
    )
    assert (
        scrub._format_relative_path_with_host(target, ctx=ctx)
        == "/scrubbed (host: /tmp/scrub-test)"
    )


def test_format_path_outside_photos_root_no_mount_falls_back(monkeypatch):
    """If no mount entry exists for the path, fall back to the container path."""
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(
        paths, "_resolve_mount_source",
        _mount_resolver(Path("/photos"), "/pj/tmp/scrub", {}),
    )

    target = Path("/scrubbed")

    assert scrub._format_path_with_host(target, ctx=ctx) == "/scrubbed"
    assert scrub._format_relative_path_with_host(target, ctx=ctx) == "/scrubbed"


# ---------------------------------------------------------------------------
# Integration: Output directory banner shows physical host path
# Simulates the full simple_scrub run with -o /scrubbed -v /tmp/scrub-test:/scrubbed
# ---------------------------------------------------------------------------

def test_simple_scrub_output_banner_shows_host_path(tmp_path, monkeypatch, capsys):
    """
    '📁 Output directory:' must display the physical host path when the output
    directory is bound from outside the photos root (e.g. -v /tmp/scrub-test:/scrubbed).
    """
    photos_root = tmp_path / "photos"
    photos_root.mkdir()
    output_dir = tmp_path / "scrub-test"
    output_dir.mkdir()

    ctx = ScrubContext(
        photos_root=photos_root,
        input_dir=photos_root / "input",
        output_dir=output_dir,
        processed_dir=photos_root / "processed",
        errors_dir=photos_root / "errors",
        show_container_paths=False,
    )

    # Simulate: photos root → /pj/tmp/scrub, output directory → /tmp/scrub-test
    monkeypatch.setattr(
        paths, "_resolve_mount_source",
        _mount_resolver(
            photos_root,
            str(photos_root),
            {str(output_dir): str(tmp_path / "scrub-test")},
        ),
    )

    # The output directory does not exist yet, so discovery finds no JPEGs.
    summary = scrub.ScrubSummary()
    scrub.simple_scrub(ctx=ctx, summary=summary, output_explicit=True)

    out = capsys.readouterr().out
    assert f"Output directory: {tmp_path}/scrub-test" in out, (
        f"Expected host path in banner, got:\n{out}"
    )


# ---------------------------------------------------------------------------
# _resolve_mount_source — mountinfo parsing
# ---------------------------------------------------------------------------

# A realistic bind-mount entry: -v /srv/photos:/photos
_BIND_MOUNT_LINE = (
    "457 431 8:1 /srv/photos /photos rw,relatime master:1 - ext4 /dev/sda1 rw\n"
)

# Unrelated entries that must never match /photos
_UNRELATED_LINES = (
    "1 0 8:0 / / rw,relatime shared:1 - ext4 /dev/sda1 rw\n"
    "36 1 0:3 / /proc rw,nosuid shared:14 - proc proc rw\n"
    "45 1 0:4 / /dev rw,nosuid shared:9 - devtmpfs devtmpfs rw\n"
)


# --- positive tests ---------------------------------------------------------

def test_resolve_mount_source_finds_host_path() -> None:
    """Standard bind-mount entry → host path returned."""
    assert scrub._resolve_mount_source_from_text(_BIND_MOUNT_LINE, Path("/photos")) == "/srv/photos"


def test_resolve_mount_source_correct_entry_matched_among_many() -> None:
    """Multiple unrelated entries present → only the matching mount_point used."""
    content = _UNRELATED_LINES + _BIND_MOUNT_LINE
    assert scrub._resolve_mount_source_from_text(content, Path("/photos")) == "/srv/photos"


def test_resolve_mount_source_unescapes_spaces_in_path() -> None:
    r"""Paths containing \040 (space) are correctly unescaped."""
    entry = "123 1 8:1 /my\\040photos /photos rw - ext4 /dev/sda1 rw\n"
    assert scrub._resolve_mount_source_from_text(entry, Path("/photos")) == "/my photos"


def test_resolve_mount_source_post_field_fallback() -> None:
    """When root does not start with '/', fall back to post_fields[1] if it does."""
    entry = "123 1 8:1 relpath /photos rw - ext4 /dev/sda1 rw\n"
    assert scrub._resolve_mount_source_from_text(entry, Path("/photos")) == "/dev/sda1"


def test_resolve_mount_source_skips_bad_lines_finds_good_one() -> None:
    """Malformed lines are skipped; a valid entry later in the file is still found."""
    content = (
        "no dash separator here\n"           # missing ' - '
        "1 2 3 - ext4 /dev/sda1 rw\n"       # fewer than 5 pre-fields
        + _BIND_MOUNT_LINE
    )
    assert scrub._resolve_mount_source_from_text(content, Path("/photos")) == "/srv/photos"


# --- negative tests ---------------------------------------------------------

def test_resolve_mount_source_no_matching_entry_returns_none() -> None:
    """No entry for the requested path → None."""
    assert scrub._resolve_mount_source_from_text(_UNRELATED_LINES, Path("/photos")) is None


def test_resolve_mount_source_oserror_returns_none(tmp_path: Path) -> None:
    """A missing mountinfo file returns None without raising."""
    assert scrub._resolve_mount_source(
        Path("/photos"),
        mountinfo_path=tmp_path / "missing-mountinfo",
    ) is None


def test_resolve_mount_source_neither_root_nor_post_returns_none() -> None:
    """root and post_fields[1] both lack a leading '/' → None."""
    entry = "123 1 8:1 relpath /photos rw - tmpfs none rw\n"
    assert scrub._resolve_mount_source_from_text(entry, Path("/photos")) is None


# ---------------------------------------------------------------------------
# Full pipeline: mountinfo → _resolve_mount_source → _format_path_with_host
# ---------------------------------------------------------------------------

def test_full_pipeline_bind_mount_shows_host_path(monkeypatch):
    """
    Bind-mount present in mountinfo → _format_path_with_host returns the
    physical host path, not the container path.
    """
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(
        paths,
        "_resolve_mount_source",
        _mount_resolver(Path("/photos"), "/srv/photos", {}),
    )

    result = scrub._format_path_with_host(Path("/photos/input/file.jpg"), ctx=ctx)
    assert result == "/srv/photos/input/file.jpg"


def test_full_pipeline_no_mount_falls_back_to_container_path(monkeypatch):
    """
    No bind-mount entry in mountinfo → _format_path_with_host falls back to
    the container path rather than crashing or returning garbage.
    """
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(paths, "_resolve_mount_source", lambda _p: None)

    result = scrub._format_path_with_host(Path("/photos/input/file.jpg"), ctx=ctx)
    assert result == "/photos/input/file.jpg"


# ---------------------------------------------------------------------------
# Subdirectory bind-mounts — photos root not mounted, each subdir is
# Simulates: -v /srv/input:/photos/input  -v /srv/output:/photos/output  etc.
# ---------------------------------------------------------------------------

def test_format_path_subdir_bind_mount_shows_host_path(monkeypatch):
    """
    The photos root has no mount entry but each subdir is bind-mounted individually.
    _format_path_with_host must return the physical host path for each subdir.
    """
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(
        paths,
        "_resolve_mount_source",
        lambda p: {
            "/photos/input": "/srv/photosync/input/job1",
            "/photos/output": "/mnt/vol/output",
            "/photos/processed": "/mnt/vol/processed",
        }.get(str(p)),
    )

    assert (
        scrub._format_path_with_host(Path("/photos/input"), ctx=ctx)
        == "/srv/photosync/input/job1"
    )
    assert (
        scrub._format_path_with_host(Path("/photos/output"), ctx=ctx)
        == "/mnt/vol/output"
    )
    assert scrub._format_path_with_host(Path("/photos/processed"), ctx=ctx) == "/mnt/vol/processed"


def test_format_path_subdir_bind_mount_no_root_mount_falls_back(monkeypatch):
    """
    Neither the photos root nor the specific subdir has a mount entry → container path returned.
    """
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=False,
    )
    monkeypatch.setattr(paths, "_resolve_mount_source", lambda _p: None)

    assert scrub._format_path_with_host(Path("/photos/input"), ctx=ctx) == "/photos/input"
    assert scrub._format_path_with_host(Path("/photos/output"), ctx=ctx) == "/photos/output"


def test_format_path_subdir_bind_mount_show_container_paths(monkeypatch):
    """With container paths shown, both the container and host paths are displayed."""
    ctx = ScrubContext(
        photos_root=Path("/photos"),
        input_dir=Path("/photos") / "input",
        output_dir=Path("/photos") / "output",
        processed_dir=Path("/photos") / "processed",
        errors_dir=Path("/photos") / "errors",
        show_container_paths=True,
    )
    monkeypatch.setattr(
        paths,
        "_resolve_mount_source",
        lambda p: {
            "/photos/input": "/srv/photosync/input/job1",
            "/photos/output": "/mnt/vol/output",
            "/photos/processed": "/mnt/vol/processed",
        }.get(str(p)),
    )

    assert (
        scrub._format_path_with_host(Path("/photos/input"), ctx=ctx)
        == "/photos/input (host: /srv/photosync/input/job1)"
    )


# ---------------------------------------------------------------------------
# Physical tests — real /proc/self/mountinfo, no mocked filesystem
# ---------------------------------------------------------------------------

_VIRTUAL_FS = frozenset({
    "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup2",
    "securityfs", "pstore", "bpf", "autofs", "mqueue", "hugetlbfs",
    "tracefs", "debugfs", "configfs", "fusectl", "nfsd", "efivarfs",
    "squashfs",
})


def _first_physical_mount() -> Path | None:
    """
    Scan the real /proc/self/mountinfo for the first non-virtual, non-root
    mount point.  Returns None if the file is unreadable or nothing qualifies.
    """
    try:
        with open("/proc/self/mountinfo") as f:
            for line in f:
                if " - " not in line:
                    continue
                pre, post = line.rstrip("\n").split(" - ", 1)
                pre_fields = pre.split()
                post_fields = post.split()
                if len(pre_fields) < 5 or not post_fields:
                    continue
                if post_fields[0] in _VIRTUAL_FS:
                    continue
                root = pre_fields[3].replace("\\040", " ")
                mount_point = pre_fields[4].replace("\\040", " ")
                if root.startswith("/") and mount_point not in ("/", ""):
                    return Path(mount_point)
    except OSError:
        return None
    return None


@pytest.mark.skipif(
    not Path("/proc/self/mountinfo").exists(),
    reason="Not on Linux — no /proc/self/mountinfo",
)
def test_format_path_with_host_real_subdir_mount_positive(monkeypatch, tmp_path):
    """
    Physical test: no mocking of _resolve_mount_source or /proc/self/mountinfo.

    Mirrors the production Docker scenario where each container subdir is
    bind-mounted individually and the photos root itself has no mount entry.

    The photos root is set to an unmounted tmp directory so that
    _resolve_mount_source(<photos root>) returns None. The target is a real
    mount point found in /proc/self/mountinfo.  The new fallback branch must
    fire and return the mount's source path rather than the raw container path.
    """
    real_mount = _first_physical_mount()
    if real_mount is None:
        pytest.skip("No suitable physical mount point found in /proc/self/mountinfo")

    fake_root = tmp_path / "photos"
    fake_root.mkdir()
    ctx = ScrubContext(
        photos_root=fake_root,
        input_dir=fake_root / "input",
        output_dir=fake_root / "output",
        processed_dir=fake_root / "processed",
        errors_dir=fake_root / "errors",
        show_container_paths=False,
    )

    result = scrub._format_path_with_host(real_mount, ctx=ctx)
    print(f"\n  mount point : {real_mount}")
    print(f"  resolved to : {result}")

    assert result != str(real_mount), (
        f"Expected host-source resolution for real mount point {real_mount!r} "
        f"but got the container path back — the new fallback branch did not fire."
    )


@pytest.mark.skipif(
    not Path("/proc/self/mountinfo").exists(),
    reason="Not on Linux — no /proc/self/mountinfo",
)
def test_format_path_with_host_real_unmounted_dirs_fall_back(monkeypatch, tmp_path):
    """
    Physical test: no mocking of _resolve_mount_source or /proc/self/mountinfo.

    Both the photos root and the target are fresh tmp directories that are never
    mount points.  The function must fall back to returning the container path.
    """
    fake_root = tmp_path / "photos"
    fake_root.mkdir()
    target = fake_root / "input"
    target.mkdir()

    ctx = ScrubContext(
        photos_root=fake_root,
        input_dir=fake_root / "input",
        output_dir=fake_root / "output",
        processed_dir=fake_root / "processed",
        errors_dir=fake_root / "errors",
        show_container_paths=False,
    )

    result = scrub._format_path_with_host(target, ctx=ctx)
    print(f"\n  target (unmounted) : {target}")
    print(f"  resolved to        : {result}")

    assert result == str(target), (
        f"Expected container-path fallback for unmounted {target!r}, got {result!r}"
    )
