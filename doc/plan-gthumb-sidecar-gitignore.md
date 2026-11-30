# Plan: Ignore and remove gThumb .comments sidecars

## Background

gThumb stores per-image comments, tags, and ratings in
`<folder>/.comments/<image>.xml` sidecar files. These are local application
state, not test fixtures, so they should not be committed. Two such directories
appeared under `tests/assets/`:

- `tests/assets/.comments/sample_with_exif.jpg.xml`
- `tests/assets/camera/.comments/fixture-*.jpg.xml` (7 files)

## Decision

Ignore the `.comments` directories and delete the files. gThumb regenerates
them locally whenever it needs to, so nothing is lost and no XML or JSON
parsing has to be introduced into the codebase.

## Steps

1. Add a `.comments/` ignore rule to `.gitignore`.
2. Delete `tests/assets/.comments/` and `tests/assets/camera/.comments/`.
3. Confirm `git status` no longer lists the files and the ignore rule matches.
