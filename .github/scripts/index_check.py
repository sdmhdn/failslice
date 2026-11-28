"""Compare built distributions with what a package index already holds for that version.

Used by release.yml before each upload, so that a re-dispatched release never publishes
or skips a file whose bytes differ from the build:

- a local file absent from the index is kept for upload;
- a local file the index lists with the same SHA-256 is downloaded and hashed; if the
  bytes match it is removed from the upload directory (already published, verified);
- a listed file with a different SHA-256, a downloaded file whose bytes differ, a yanked
  file, or an index file not built here is an error: the release needs a human;
- for PyPI, every built file must first be on TestPyPI with the same SHA-256 (the
  rehearsal), so PyPI receives exactly the bytes that were tried there.

The index's JSON API may serve a cached listing; skips are therefore based on downloaded
bytes, not on the listing alone. Writes `upload=true|false` to $GITHUB_OUTPUT. Lives
under .github/ on purpose: it is not part of the sdist, so changing it does not change
the published artifacts.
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
from dataclasses import dataclass
from pathlib import Path

INDEXES = {"testpypi": "https://test.pypi.org", "pypi": "https://pypi.org"}
REHEARSAL = {"pypi": "testpypi"}  # target -> index whose files it must match
USER_AGENT = "failslice-release-check"


@dataclass(frozen=True)
class RemoteFile:
    sha256: str
    url: str
    yanked: bool = False


Fetch = Callable[[str], dict[str, RemoteFile] | None]
Download = Callable[[str], bytes]


class InconsistentRelease(Exception):
    """The index holds files for this version that do not match the local build."""


def plan(local: dict[str, str], remote: dict[str, str] | None) -> tuple[list[str], list[str]]:
    """Split local files (name -> sha256) into (to_upload, listed_with_same_hash).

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


def check_rehearsal(
    local: dict[str, str], rehearsal: str, remote: dict[str, RemoteFile] | None
) -> None:
    """Every local file must be on the rehearsal index with the same SHA-256, and no more."""
    if not remote:
        raise InconsistentRelease(f"not on {rehearsal}: publish there first (the rehearsal)")
    problems = [f"{name}: not on {rehearsal}" for name in sorted(local) if name not in remote]
    problems += [
        f"{name}: {rehearsal} has sha256 {remote[name].sha256}, local build has {sha}"
        for name, sha in sorted(local.items())
        if name in remote and remote[name].sha256 != sha
    ]
    problems += [
        f"{name}: on {rehearsal} but not in the local build"
        for name in sorted(remote)
        if name not in local
    ]
    problems += [
        f"{name}: yanked on {rehearsal}"
        for name in sorted(remote)
        if name in local and remote[name].yanked
    ]
    if problems:
        raise InconsistentRelease("\n".join(problems))


def fetch_release(url: str) -> dict[str, RemoteFile] | None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    return {
        f["filename"]: RemoteFile(f["digests"]["sha256"], f["url"], bool(f.get("yanked")))
        for f in data["urls"]
    }


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        body: bytes = response.read()
    return body


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def release_url(index: str, project: str, version: str) -> str:
    return f"{INDEXES[index]}/pypi/{project}/{version}/json"


def run(
    index: str,
    project: str,
    version: str,
    directory: Path,
    fetch: Fetch,
    get: Download | None = None,
) -> bool:
    """Prune verified, already-published files from `directory`; return whether any remain."""
    get = get or download  # looked up at call time
    # Only distributions: `uv build` also writes a .gitignore into its output directory.
    local = {
        p.name: sha256_bytes(p.read_bytes())
        for p in sorted(directory.iterdir())
        if p.is_file() and p.name.endswith((".whl", ".tar.gz"))
    }
    if not local:
        raise InconsistentRelease(f"no files in {directory}")
    rehearsal = REHEARSAL.get(index)
    if rehearsal:
        check_rehearsal(local, rehearsal, fetch(release_url(rehearsal, project, version)))
        print(f"every file matches the {rehearsal} rehearsal by sha256")
    remote = fetch(release_url(index, project, version)) or {}
    upload, present = plan(local, {n: f.sha256 for n, f in remote.items()})
    problems = []
    for name in present:
        if remote[name].yanked:
            problems.append(f"{name}: yanked on {index}; a skip would leave it uninstallable")
            continue
        got = sha256_bytes(get(remote[name].url))
        if got != local[name]:
            problems.append(f"{name}: listed on {index}, but the download has sha256 {got}")
    if problems:
        raise InconsistentRelease("\n".join(problems))
    for name in present:
        print(f"downloaded from {index}, same sha256, not uploaded again: {name}")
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
