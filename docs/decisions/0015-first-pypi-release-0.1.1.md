# ADR 0015: English-only PyPI pages; the first PyPI release is 0.1.1

- Status: accepted (owner decision, 2026-11-29; amends ADR 0013 on the README)
- Date: 2026-11-29

## Context

The TestPyPI rehearsal of 0.1.0 (run 46249021430) published both distributions. On their
project pages the README's Persian section was hard to read: PyPI renders the long
description without per-paragraph text direction, so every Persian line that contains an
English word or a code span is laid out in the wrong order. The `failslice-mcp` page was
also too short to tell a visitor what the server does.

The long description is part of each built file's metadata. Changing it means new files,
which cannot be uploaded under 0.1.0: TestPyPI already holds 0.1.0 with the old bytes,
and the release workflow publishes to PyPI only the exact bytes rehearsed on TestPyPI
(ADR 0014).

## Decision

- The README, which is also the `failslice` PyPI page, is English only. The top links
  point to the documentation and to the complete Persian guide (`docs/guide-fa.md`),
  which GitHub lays out correctly. The guide stays the single detailed Persian source.
- The `failslice-mcp` README describes what the package is, client setup, the tools and
  the safety rules, and links to `docs/mcp.md` for the full reference.
- The version becomes 0.1.1 and is rehearsed on TestPyPI again before PyPI. 0.1.0 stays on
  TestPyPI as the rehearsal and is never uploaded to PyPI; the tag `v0.1.0` stays where it
  is.

## Consequences

The first version on PyPI is 0.1.1. The README no longer carries a Persian summary;
Persian readers follow one link. The library code of 0.1.1 equals 0.1.0 apart from the
version number.
