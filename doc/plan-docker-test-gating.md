# Plan: Consistent Docker test gating via a centralized availability check

## Problem

`pytest.ini` defines a `docker` marker, but the default `addopts` does not
exclude it (only `soak`, `nightly`, `private`, and `dockerhub` are excluded).
Most Docker-daemon-dependent tests are not marked at all and call `docker`
directly, so a default `pytest -q` on a machine without a reachable daemon
fails with dozens of Docker socket errors. The only daemon detection is
post-hoc stderr sniffing in `tests/test_security.py`.

## Approach

Keep Docker-dependent tests in the default selection, but skip them cleanly at
collection time when the daemon is unreachable. CI (GitHub Actions, which has a
working daemon and builds the image first) keeps running them unchanged.

## Changes

1. `tests/_docker.py`: add a cached `docker_available()` helper that probes
   `docker info` once per session and returns whether the daemon is reachable.
2. `tests/conftest.py`: add `pytest_collection_modifyitems` that adds
   `skip("Docker daemon unavailable")` to every item carrying the `docker`
   marker when `docker_available()` is false.
3. Mark Docker-daemon-dependent tests consistently:
   - Module-level `pytestmark = pytest.mark.docker` for the fully-container
     modules: `test_auto_mode_container`, `test_auto_mode_exif_removal`,
     `test_duplicate_handling`, `test_metadata_stamping`, `test_paranoia_gps`,
     `test_preflight_checks_container`, `test_state_file_option`,
     `test_summary_output`.
   - Per-test `@pytest.mark.docker` for mixed modules that also contain
     daemon-free tests: `test_manual_mode` (8 tests), `test_smoke_container`
     (7 tests), `test_security` (5 tests).
   - Add `docker` to the existing markers of `test_soak` and
     `test_nightly_stability`.
4. `tests/test_security.py`: remove `_skip_if_docker_unavailable` and the
   inline stderr skip blocks, relying on the marker and collection hook.

## Out of scope

- No change to `pytest.ini` `addopts`; Docker tests remain in the default run.
- Fake-`docker`-on-PATH tests (`test_make_dev_nuke`, `test_photoprism_wrapper`,
  `test_check_version_guards`, `test_refresh_source_boundary`) stay unmarked.
- `test_private_assets` and `test_corrupted_inputs` markers are already in
  place and are not reworked here.
- Image build/`ensure_image` behavior is unchanged.
