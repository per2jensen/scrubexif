# Post-1.0 candidates

Behavior changes that are deliberately deferred until after the 1.0 release.
During the 0.9.x stabilization pass and the 1.0 freeze, scrubexif keeps its
current behavior; these items are out of scope for 1.0 and are recorded here so
they are not lost.

Each entry should capture the current behavior, the proposed change, and any
design questions that must be answered before implementation.

## 1. Preserve directory structure on recursive output

Status: candidate

Current behavior: `--recursive` in default safe mode (with or without
`-o DIR`) flattens every scrubbed file into the single output directory. The
relative source path is not recreated, so `a/IMG_0001.jpg` and
`b/IMG_0001.jpg` both target `out/IMG_0001.jpg` and collide or are treated as
duplicates.

Proposed change: add an option (for example `--preserve-paths`) that recreates
each source's relative directory layout under the output directory, producing
`out/a/IMG_0001.jpg` and `out/b/IMG_0001.jpg`.

Open questions:

- Should this be opt-in via a flag, or become the new default after 1.0?
- How should it interact with `--rename` (which already controls output names)?
- What is the correct handling for path components that would escape the
  output root, or for unusual names and symlinks encountered during traversal?
- How do the existing no-clobber, duplicate, and collision rules apply once
  relative paths are preserved?

When implemented, add an executable doc-example test and update DETAILS.md and
EXAMPLES.md, which currently document the flattening behavior.
