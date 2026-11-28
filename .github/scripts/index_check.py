"""Compare built distributions with what a package index already holds for that version.

Used by release.yml before each upload, so a re-dispatched release does not try to upload
files the index already has (it refuses them) and never skips a file whose bytes differ:

- a local file absent from the index is kept for upload;
- a local file present on the index with the same SHA-256 is removed from the upload
  directory (already published, verified);
- a local file present with a different SHA-256, or an index file not built here, is an
  error: the release is inconsistent and needs a human.

Writes `upload=true|false` to $GITHUB_OUTPUT. Lives under .github/ on purpose: it is not
part of the sdist, so changing it does not change the published artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

INDEXES = {"testpypi": "https://test.pypi.org", "pypi": "https://pypi.org"}

Fetch = Callable[[str], dict[str, str] | None]


class InconsistentRelease(Exception):
    """The index holds files for this version that do not match the local build."""


def plan(local: dict[str, str], remote: dict[str, str] | None) -> tuple[list[str], list[str]]:
    """Split local files (name -> sha256) into (to_upload, already_published).

    `remote` is the index's files for the version (name -> sha256), or None if the
    version (or the project) does not exist there yet.
    """
    if not remote:
        return sorted(local), []
    problems = [
        f"{name}: index has sha256 {remote[name]}, local build has {sha}"
        for name, sha in sorted(local.items())
        if name in remote and remote[name] != sha
    ]
    problems += [
        f"{name}: on the index but not in the local build"
        for name in sorted(remote)
        if name not in local
    ]
    if problems:
        raise InconsistentRelease("\n".join(problems))
    upload = sorted(name for name in local if name not in remote)
    present = sorted(name for name in local if name in remote)
    return upload, present


def fetch_release(url: str) -> dict[str, str] | None:
    request = urllib.request.Request(url, headers={"User-Agent": "failslice-release-check"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return {f["filename"]: f["digests"]["sha256"] for f in data["urls"]}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(index: str, project: str, version: str, directory: Path, fetch: Fetch) -> bool:
    """Prune already-published files from `directory`; return whether anything is left."""
    # Only distributions: `uv build` also writes a .gitignore into its output directory.
    local = {
        p.name: sha256(p)
        for p in sorted(directory.iterdir())
        if p.is_file() and p.name.endswith((".whl", ".tar.gz"))
    }
    if not local:
        raise InconsistentRelease(f"no files in {directory}")
    remote = fetch(f"{INDEXES[index]}/pypi/{project}/{version}/json")
    upload, present = plan(local, remote)
    for name in present:
        print(f"already on {index} with the same sha256, not uploaded again: {name}")
        (directory / name).unlink()
    for name in upload:
        print(f"to upload to {index}: {name}")
    return bool(upload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--index", choices=sorted(INDEXES), required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        upload = run(args.index, args.project, args.version, args.dir, fetch_release)
    except InconsistentRelease as exc:
        print(f"error: {args.project} {args.version} on {args.index}:\n{exc}", file=sys.stderr)
        return 1
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"upload={'true' if upload else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
