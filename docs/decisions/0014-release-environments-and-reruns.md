# ADR 0014: One environment per distribution, verified re-dispatch, PyPI matches TestPyPI

- Status: accepted (amends ADR 0013, "Release" and "Consequences"; Claude draft, independent
  Codex review)
- Date: 2026-11-28

## Context

The first release run (45069357872, `target=testpypi`, tag `v0.1.0` at `2f512f4`)
uploaded `failslice` 0.1.0 to TestPyPI, then the `failslice-mcp` upload failed with "400
Non-user identities cannot create new projects". Both upload jobs ran in the `testpypi`
environment, so their OIDC tokens had identical claims, and the shim's token was
authorized through the core's publisher, which cannot create the missing `failslice-mcp`
project. (The error alone does not show the exact publisher configuration on TestPyPI;
separate environments remove the ambiguity whatever it was.)

Two further gaps: a re-dispatch rebuilds the artifacts, and nothing checked that the
files later uploaded to PyPI are the bytes rehearsed on TestPyPI (for example if a newer
`hatchling` changed the build).

## Decision

- The shim's upload job runs in its own environment, `<target>-mcp` (`testpypi-mcp`,
  `pypi-mcp`), with the same protection as the core's (required reviewer, tags `v*`
  only). Each project's publisher on each index names its own environment.
- Before each upload, `.github/scripts/index_check.py` compares the built files with the
  index's files for that version:
  - files the index lists with the same SHA-256 are downloaded and hashed, and only if
    the bytes match are they left out of the upload (the JSON listing may be cached);
  - a different SHA-256, a different download, a yanked file, or an index file this
    build did not produce fails the job;
  - for PyPI, every built file must already be on TestPyPI with the same SHA-256, and
    TestPyPI may hold no other files for that version.
  `skip-existing` is not used: it skips by name without comparing bytes. (Warehouse
  itself accepts a byte-identical re-upload and refuses a different file under an
  existing name; the check makes the outcome explicit and fails before any upload.)
- `v0.1.0` is to be moved to the commit with the workflow fix (`f6f681c`), which changes only `.github/`, a directory the sdist does
  not include. Builds are reproducible: a clean build of `f6f681c` gives the SHA-256 of
  the files already on TestPyPI (wheel `68f79ae1…c74559`, sdist `e7a1d5d9…175f9`). The
  tag has not been used for anything on PyPI.

## Consequences

A release that fails halfway is finished by fixing the cause and dispatching again on the
same tag. Each upload job asks for its own approval. The yanked status comes from the index's JSON
listing, which may be cached for a while after a yank (yanked files stay downloadable),
so a re-dispatch right after a yank can still treat the files as published; yanking is a
deliberate maintainer action and every upload is approved by the maintainer. PyPI cannot be published before
TestPyPI holds the same bytes. A tag may be moved only before anything built from it is
on PyPI; after the move, the earlier TestPyPI run and its attestations still name
`2f512f4`, which this ADR records. Changes to the docs, tests or scripts that ship in the
sdist land after the tagged commit, or with a new version.
