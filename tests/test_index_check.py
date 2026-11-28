"""The release workflow's index check (.github/scripts/index_check.py, ADR 0014)."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "index_check.py"

if not SCRIPT.exists():  # the sdist does not ship .github/
    pytest.skip("release scripts are not part of this tree", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("index_check", SCRIPT)
assert _spec and _spec.loader
ic = importlib.util.module_from_spec(_spec)
sys.modules["index_check"] = ic
_spec.loader.exec_module(ic)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "pkg-1.0-py3-none-any.whl").write_bytes(b"wheel")
    (tmp_path / "pkg-1.0.tar.gz").write_bytes(b"sdist")
    (tmp_path / ".gitignore").write_text("*\n")  # uv build writes one; not a distribution
    return tmp_path


WHL, SDIST = "pkg-1.0-py3-none-any.whl", "pkg-1.0.tar.gz"
BYTES = {WHL: b"wheel", SDIST: b"sdist"}


def _files(names: tuple[str, ...] = (WHL, SDIST), **override: ic.RemoteFile) -> dict:
    files = {n: ic.RemoteFile(_sha(BYTES[n]), f"https://files/{n}") for n in names}
    return files | override


def _get(url: str) -> bytes:
    return BYTES[url.rsplit("/", 1)[1]]


def _fetch(by_index: dict[str, dict | None]):
    def fetch(url: str) -> dict | None:
        host = url.split("/")[2]
        return by_index["testpypi" if host == "test.pypi.org" else "pypi"]

    return fetch


def test_new_version_uploads_everything(dist: Path) -> None:
    urls: list[str] = []

    def fetch(url: str) -> None:
        urls.append(url)

    assert ic.run("testpypi", "pkg", "1.0", dist, fetch, _get) is True
    assert urls == ["https://test.pypi.org/pypi/pkg/1.0/json"]
    assert {p.name for p in dist.iterdir()} == {WHL, SDIST, ".gitignore"}


def test_identical_files_are_downloaded_verified_and_not_uploaded_again(dist: Path) -> None:
    got: list[str] = []

    def get(url: str) -> bytes:
        got.append(url)
        return _get(url)

    assert ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(), get) is False
    assert set(got) == {f"https://files/{SDIST}", f"https://files/{WHL}"}
    assert not list(dist.glob("pkg-*"))


def test_partial_release_uploads_only_the_missing_file(dist: Path) -> None:
    assert ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files((WHL,)), _get) is True
    assert [p.name for p in dist.glob("pkg-*")] == [SDIST]


def test_stale_listing_is_caught_by_the_download(dist: Path) -> None:
    def get(url: str) -> bytes:
        raise OSError("404 from the file host")

    with pytest.raises(OSError, match="404"):
        ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(), get)
    with pytest.raises(ic.InconsistentRelease, match="the download has sha256"):
        ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(), lambda _u: b"other")
    assert {p.name for p in dist.glob("pkg-*")} == {WHL, SDIST}


def test_yanked_file_is_not_treated_as_published(dist: Path) -> None:
    yanked = ic.RemoteFile(_sha(b"wheel"), f"https://files/{WHL}", yanked=True)
    with pytest.raises(ic.InconsistentRelease, match="yanked on testpypi"):
        ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(**{WHL: yanked}), _get)
    assert {p.name for p in dist.glob("pkg-*")} == {WHL, SDIST}


def test_different_bytes_on_the_index_fail_and_touch_nothing(dist: Path) -> None:
    other = ic.RemoteFile(_sha(b"other wheel"), "u")
    with pytest.raises(ic.InconsistentRelease, match=WHL):
        ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(**{WHL: other}), _get)
    assert {p.name for p in dist.glob("pkg-*")} == {WHL, SDIST}


def test_index_file_not_built_here_fails(dist: Path) -> None:
    extra = {"pkg-1.0-cp312.whl": ic.RemoteFile("0" * 64, "u")}
    with pytest.raises(ic.InconsistentRelease, match="not in the local build"):
        ic.run("testpypi", "pkg", "1.0", dist, lambda _u: _files(**extra), _get)


def test_empty_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(ic.InconsistentRelease, match="no files"):
        ic.run("pypi", "pkg", "1.0", tmp_path, lambda _url: None, _get)


def test_pypi_requires_the_exact_testpypi_rehearsal(dist: Path) -> None:
    ok = _fetch({"testpypi": _files(), "pypi": None})
    assert ic.run("pypi", "pkg", "1.0", dist, ok, _get) is True
    assert {p.name for p in dist.glob("pkg-*")} == {WHL, SDIST}

    other = ic.RemoteFile(_sha(b"rebuilt"), "u")
    yanked = ic.RemoteFile(_sha(b"wheel"), "u", yanked=True)
    extra = ic.RemoteFile("0" * 64, "u")
    for testpypi, message in (
        (None, "publish there first"),
        (_files((WHL,)), f"{SDIST}: not on testpypi"),
        (_files(**{WHL: other}), "testpypi has sha256"),
        (_files(**{WHL: yanked}), "yanked on testpypi"),
        (_files(**{"pkg-1.0-cp312.whl": extra}), "on testpypi but not in the local build"),
    ):
        fetch = _fetch({"testpypi": testpypi, "pypi": None})
        with pytest.raises(ic.InconsistentRelease, match=message):
            ic.run("pypi", "pkg", "1.0", dist, fetch, _get)


def test_testpypi_needs_no_rehearsal(dist: Path) -> None:
    urls: list[str] = []

    def fetch(url: str) -> None:
        urls.append(url)

    ic.run("testpypi", "pkg", "1.0", dist, fetch, _get)
    assert len(urls) == 1


def test_main_writes_the_step_output(
    dist: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(ic, "fetch_release", lambda _url: _files())
    monkeypatch.setattr(ic, "download", _get)
    args = ["--index", "testpypi", "--project", "pkg", "--version", "1.0", "--dir", str(dist)]
    assert ic.main(args) == 0
    assert out.read_text() == "upload=false\n"


def test_main_reports_a_mismatch_as_exit_1(
    dist: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(
        ic, "fetch_release", lambda _url: _files(**{WHL: ic.RemoteFile("0" * 64, "u")})
    )
    args = ["--index", "testpypi", "--project", "pkg", "--version", "1.0", "--dir", str(dist)]
    assert ic.main(args) == 1
    assert "index has sha256" in capsys.readouterr().err


def test_release_workflow_uses_the_check_and_separate_environments() -> None:
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    core, mcp = wf.split("  publish-core:\n")[1].split("  publish-mcp:\n")
    assert "name: ${{ inputs.target }}\n" in core
    assert "name: ${{ inputs.target }}-mcp\n" in mcp
    for job, project in ((core, "failslice"), (mcp, "failslice-mcp")):
        assert f'index_check.py --index "$TARGET" --project {project}' in job
        assert "if: steps.check.outputs.upload == 'true'" in job
    assert "skip-existing" not in wf  # never skip a file without comparing its bytes
