"""Tests of repo/folder sources: GitHub URL parsing, safe unpacking, file walking, fetch flow. Offline (no network, no git)."""
import io
import os
import tarfile
import zipfile
from pathlib import Path

import pytest

from pipeline.document_sources import github_repo
from pipeline.document_sources.archive import safe_extract_tar, safe_extract_zip
from pipeline.document_sources.errors import SourceError
from pipeline.document_sources.file_walker import walk_files
from pipeline.document_sources.github_repo import RepoRef, fetch_repo, parse_github_url
from pipeline.document_sources.local_folder import resolve_folder

SHA = "a" * 40



@pytest.mark.parametrize("url,expected", [
    ("https://github.com/psf/requests", RepoRef("psf", "requests")),
    ("https://github.com/psf/requests.git", RepoRef("psf", "requests")),
    ("https://github.com/psf/requests/", RepoRef("psf", "requests")),
    ("github.com/psf/requests", RepoRef("psf", "requests")),
    ("psf/requests", RepoRef("psf", "requests")),
    ("git@github.com:psf/requests.git", RepoRef("psf", "requests")),
    ("https://github.com/psf/requests/tree/main", RepoRef("psf", "requests", "main")),
    ("https://github.com/psf/requests/tree/v2.0/src/requests", RepoRef("psf", "requests", "v2.0", "src/requests")),
    ("https://github.com/psf/requests/blob/main/src/a.py", RepoRef("psf", "requests", "main", "src")),
])
def test_parse_accepts_github_url_shapes(url, expected):
    assert parse_github_url(url) == expected


def test_explicit_ref_beats_url_ref():
    assert parse_github_url("https://github.com/o/r/tree/main", ref="feature/x").ref == "feature/x"


@pytest.mark.parametrize("url", [
    "", "https://gitlab.com/o/r", "https://evilgithub.com/o/r", "https://github.com.evil.com/o/r",
    "https://github.com/onlyowner", "ftp://github.com/o/r", "https://user:pw@github.com/o/r",
    "https://github.com:8080/o/r", "https://github.com/o/r/tree/main/../../etc", "https://github.com/-bad-/r",
    "https://github.com/o/..",
])
def test_parse_rejects_bad_urls(url):
    with pytest.raises(SourceError) as e:
        parse_github_url(url)
    assert e.value.code == "invalid_url"



def _tar(path: Path, entries):
    """entries: (name, bytes | None for dir | ('link', target))"""
    with tarfile.open(path, "w:gz") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif isinstance(data, tuple):
                info.type = tarfile.SYMTYPE
                info.linkname = data[1]
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))


def test_tar_strips_single_root_and_skips_symlinks(tmp_path):
    _tar(tmp_path / "a.tgz", [
        ("o-r-abc", None), ("o-r-abc/a.py", b"x=1\n"), ("o-r-abc/pkg/b.py", b"y=2\n"),
        ("o-r-abc/link", ("link", "/etc/passwd")),
    ])
    res = safe_extract_tar(tmp_path / "a.tgz", tmp_path / "out")
    assert (tmp_path / "out" / "a.py").read_text() == "x=1\n"
    assert (tmp_path / "out" / "pkg" / "b.py").exists()
    assert not (tmp_path / "out" / "link").exists()
    assert (res.files, res.skipped) == (2, 1)


@pytest.mark.parametrize("bad", ["../evil.py", "root/../../evil.py", "/abs.py", "C:/abs.py", "..\\evil.py"])
def test_tar_rejects_traversal_and_absolute(tmp_path, bad):
    _tar(tmp_path / "a.tgz", [("root/ok.py", b"1"), (bad, b"x")])
    with pytest.raises(SourceError) as e:
        safe_extract_tar(tmp_path / "a.tgz", tmp_path / "out")
    assert e.value.code == "unsafe_archive"
    assert not (tmp_path / "evil.py").exists()


def test_tar_byte_and_file_caps(tmp_path):
    _tar(tmp_path / "a.tgz", [("r/a.py", b"x" * 100), ("r/b.py", b"x" * 100)])
    with pytest.raises(SourceError) as e:
        safe_extract_tar(tmp_path / "a.tgz", tmp_path / "o1", max_bytes=150)
    assert e.value.code == "too_large"
    with pytest.raises(SourceError) as e:
        safe_extract_tar(tmp_path / "a.tgz", tmp_path / "o2", max_files=1)
    assert e.value.code == "too_large"


def test_tar_not_an_archive(tmp_path):
    (tmp_path / "a.tgz").write_bytes(b"not a tar")
    with pytest.raises(SourceError) as e:
        safe_extract_tar(tmp_path / "a.tgz", tmp_path / "out")
    assert e.value.code == "unsafe_archive"


def _zip(path: Path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)


def test_zip_strips_root_and_extracts(tmp_path):
    _zip(tmp_path / "p.zip", [("proj/a.py", "x=1"), ("proj/d/b.py", "y=2")])
    safe_extract_zip(tmp_path / "p.zip", tmp_path / "out")
    assert (tmp_path / "out" / "a.py").exists() and (tmp_path / "out" / "d" / "b.py").exists()


def test_zip_without_shared_root_keeps_layout(tmp_path):
    _zip(tmp_path / "p.zip", [("a.py", "x"), ("d/b.py", "y")])
    safe_extract_zip(tmp_path / "p.zip", tmp_path / "out")
    assert (tmp_path / "out" / "a.py").exists() and (tmp_path / "out" / "d" / "b.py").exists()


@pytest.mark.parametrize("bad", ["../evil.py", "p/../../evil.py", "/abs.py"])
def test_zip_rejects_traversal(tmp_path, bad):
    _zip(tmp_path / "p.zip", [("p/ok.py", "1"), (bad, "x")])
    with pytest.raises(SourceError) as e:
        safe_extract_zip(tmp_path / "p.zip", tmp_path / "out")
    assert e.value.code == "unsafe_archive"


def test_zip_skips_symlink_entries(tmp_path):
    with zipfile.ZipFile(tmp_path / "p.zip", "w") as zf:
        zf.writestr("p/a.py", "x=1")
        link = zipfile.ZipInfo("p/link")
        link.external_attr = (0o120777 << 16)
        zf.writestr(link, "/etc/passwd")
    res = safe_extract_zip(tmp_path / "p.zip", tmp_path / "out")
    assert (tmp_path / "out" / "a.py").exists() and not (tmp_path / "out" / "link").exists() and res.skipped == 1


def test_zip_bomb_stopped_by_bytes_actually_written(tmp_path):
    _zip(tmp_path / "p.zip", [("p/big.py", "0" * 1_000_000)])
    with pytest.raises(SourceError) as e:
        safe_extract_zip(tmp_path / "p.zip", tmp_path / "out", max_bytes=100_000)
    assert e.value.code == "too_large"



def _touch(root: Path, rel: str, content="x = 1\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content.encode() if isinstance(content, str) else content)
    return p


def test_walker_picks_code_and_docs_sorted_and_counts_skips(tmp_path):
    _touch(tmp_path, "b.py")
    _touch(tmp_path, "a.py")
    _touch(tmp_path, "README.md", "# hi\n")
    _touch(tmp_path, "data.json", "{}")
    _touch(tmp_path, "node_modules/x/index.py")
    _touch(tmp_path, ".git/hooks/pre.py")
    _touch(tmp_path, "venv/lib/y.py")
    _touch(tmp_path, "pkg/mod.py")
    res = walk_files(tmp_path)
    assert [f.rel for f in res.files] == ["README.md", "a.py", "b.py", "pkg/mod.py"]
    assert {f.rel: f.kind for f in res.files}["README.md"] == "doc"
    assert {f.rel: f.kind for f in res.files}["a.py"] == "code"
    assert res.skipped["skipped_dir"] == 3 and res.skipped["other_extension"] == 1


def test_walker_skips_binary_minified_big_empty_and_lockfiles(tmp_path):
    _touch(tmp_path, "ok.py")
    _touch(tmp_path, "bin.py", b"abc\x00def")
    _touch(tmp_path, "min.py", "a=1;" * 600)
    _touch(tmp_path, "app.min.py", "x=1\n")
    _touch(tmp_path, "big.py", "x=1\n" * 1000)
    _touch(tmp_path, "empty.py", "")
    res = walk_files(tmp_path, max_file_bytes=3000)
    assert [f.rel for f in res.files] == ["ok.py"]
    assert res.skipped["binary"] == 1 and res.skipped["minified"] == 2
    assert res.skipped["too_large"] == 1 and res.skipped["empty"] == 1


def test_walker_honors_root_and_nested_gitignore(tmp_path):
    _touch(tmp_path, ".gitignore", "secret.py\ngenerated/\n*.tmp.py\n")
    _touch(tmp_path, "keep.py")
    _touch(tmp_path, "secret.py")
    _touch(tmp_path, "generated/g.py")
    _touch(tmp_path, "x.tmp.py")
    _touch(tmp_path, "sub/.gitignore", "local.py\n")
    _touch(tmp_path, "sub/local.py")
    _touch(tmp_path, "sub/keep2.py")
    _touch(tmp_path, "other/local.py")
    res = walk_files(tmp_path)
    assert [f.rel for f in res.files] == ["keep.py", "other/local.py", "sub/keep2.py"]
    assert res.skipped["gitignored"] == 4
    assert [f.rel for f in walk_files(tmp_path, respect_gitignore=False).files].count("secret.py") == 1


def test_walker_file_cap_sets_truncated(tmp_path):
    for i in range(5):
        _touch(tmp_path, f"f{i}.py")
    res = walk_files(tmp_path, max_files=3)
    assert [f.rel for f in res.files] == ["f0.py", "f1.py", "f2.py"] and res.truncated
    assert not walk_files(tmp_path, max_files=5).truncated


def test_walker_include_ext_override(tmp_path):
    _touch(tmp_path, "a.py")
    _touch(tmp_path, "b.md", "# t\n")
    assert [f.rel for f in walk_files(tmp_path, include_ext=(".md",)).files] == ["b.md"]


def test_walker_skips_symlinks(tmp_path):
    real = _touch(tmp_path, "real.py")
    try:
        os.symlink(real, tmp_path / "link.py")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    assert [f.rel for f in walk_files(tmp_path).files] == ["real.py"]



def test_resolve_folder_allowlist(tmp_path):
    root = tmp_path / "projects"
    (root / "app").mkdir(parents=True)
    (tmp_path / "outside").mkdir()
    assert resolve_folder(str(root / "app"), roots=[root.resolve()]) == (root / "app").resolve()
    for bad in (tmp_path / "outside", root / ".." / "outside"):
        with pytest.raises(SourceError) as e:
            resolve_folder(str(bad), roots=[root.resolve()])
        assert e.value.code == "path_not_allowed"


def test_resolve_folder_without_roots_denies_unless_allow_any(tmp_path, monkeypatch):
    monkeypatch.delenv("SCAN_ALLOWED_ROOTS", raising=False)
    with pytest.raises(SourceError):
        resolve_folder(str(tmp_path))
    assert resolve_folder(str(tmp_path), allow_any=True) == tmp_path.resolve()


def test_resolve_folder_missing_and_file(tmp_path):
    f = _touch(tmp_path, "a.py")
    for bad in (str(tmp_path / "nope"), str(f), "", "a\x00b"):
        with pytest.raises(SourceError):
            resolve_folder(bad, allow_any=True)


def test_resolve_folder_symlink_cannot_escape_root(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    with pytest.raises(SourceError) as e:
        resolve_folder(str(root / "link"), roots=[root.resolve()])
    assert e.value.code == "path_not_allowed"



class FakeResp:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.is_redirect = status in (301, 302, 307)
        self.is_permanent_redirect = status == 301

    @property
    def text(self):
        return self._body.decode()

    def iter_content(self, n):
        for i in range(0, len(self._body), n):
            yield self._body[i:i + n]

    def close(self):
        pass


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, **kw):
        self.calls.append((url, dict(headers or {})))
        for suffix, resp in self.routes:
            if url.endswith(suffix):
                return resp() if callable(resp) else resp
        return FakeResp(404)


def _tar_bytes(entries) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _happy_session(extra=()):
    tgz = _tar_bytes([("o-r-aaaaaaa/a.py", b"x=1\n"), ("o-r-aaaaaaa/src/b.py", b"y=2\n")])
    return FakeSession([
        *extra,
        ("/commits/HEAD", FakeResp(200, SHA.encode())),
        (f"/tarball/{SHA}", FakeResp(302, headers={"Location": f"https://codeload.github.com/o/r/legacy.tar.gz/{SHA}"})),
        (f"legacy.tar.gz/{SHA}", FakeResp(200, tgz, {"Content-Length": str(len(tgz))})),
    ])


def test_fetch_repo_downloads_unpacks_and_never_leaks_token(tmp_path):
    session = _happy_session()
    got = fetch_repo(RepoRef("o", "r"), tmp_path, token="tok", session=session)
    assert (got.commit_sha, got.method) == (SHA, "tarball")
    assert (got.repo_root / "a.py").exists() and got.scan_root == got.repo_root
    by_host = {url.split("/")[2]: h for url, h in session.calls}
    assert by_host["api.github.com"]["Authorization"] == "Bearer tok"
    assert "Authorization" not in by_host["codeload.github.com"]


def test_fetch_repo_subpath(tmp_path):
    got = fetch_repo(RepoRef("o", "r", subpath="src"), tmp_path, session=_happy_session())
    assert got.scan_root.name == "src" and (got.scan_root / "b.py").exists()
    (tmp_path / "2").mkdir()
    with pytest.raises(SourceError) as e:
        fetch_repo(RepoRef("o", "r", subpath="nope"), tmp_path / "2", session=_happy_session())
    assert e.value.code == "not_found"


def test_fetch_refuses_redirect_to_foreign_host(tmp_path):
    session = FakeSession([
        ("/commits/HEAD", FakeResp(200, SHA.encode())),
        (f"/tarball/{SHA}", FakeResp(302, headers={"Location": "https://evil.example.com/x.tgz"})),
    ])
    with pytest.raises(SourceError) as e:
        fetch_repo(RepoRef("o", "r"), tmp_path, session=session, allow_clone_fallback=False)
    assert e.value.code == "invalid_url"
    assert not any("evil.example.com" in u for u, _ in session.calls)


def test_fetch_refuses_declared_oversize(tmp_path, monkeypatch):
    monkeypatch.setattr(github_repo, "SCAN_MAX_ARCHIVE_BYTES", 10)
    session = FakeSession([
        ("/commits/HEAD", FakeResp(200, SHA.encode())),
        (f"/tarball/{SHA}", FakeResp(200, b"x" * 50, {"Content-Length": "5000"})),
    ])
    with pytest.raises(SourceError) as e:
        github_repo.download_tarball(RepoRef("o", "r"), SHA, tmp_path / "a.tgz", session=session, max_bytes=10)
    assert e.value.code == "too_large"


def test_fetch_not_found_hints_at_token(tmp_path):
    with pytest.raises(SourceError) as e:
        fetch_repo(RepoRef("o", "r"), tmp_path, session=FakeSession([]), allow_clone_fallback=False)
    assert e.value.code == "not_found" and "GITHUB_TOKEN" in e.value.message


def test_fetch_rate_limit_falls_back_to_clone(tmp_path, monkeypatch):
    session = FakeSession([("/commits/HEAD", FakeResp(403, headers={"x-ratelimit-remaining": "0"}))])

    def fake_clone(ref, dest, max_bytes):
        dest.mkdir(parents=True)
        (dest / "a.py").write_text("x=1\n")
        return SHA

    monkeypatch.setattr(github_repo, "_clone", fake_clone)
    got = fetch_repo(RepoRef("o", "r"), tmp_path, session=session)
    assert (got.method, got.commit_sha) == ("clone", SHA) and (got.repo_root / "a.py").exists()


def test_fetch_clone_failure_reraises_api_error(tmp_path, monkeypatch):
    session = FakeSession([("/commits/HEAD", FakeResp(403, headers={"x-ratelimit-remaining": "0"}))])
    monkeypatch.setattr(github_repo, "_clone", lambda *a: (_ for _ in ()).throw(SourceError("git_failed", "boom")))
    with pytest.raises(SourceError) as e:
        fetch_repo(RepoRef("o", "r"), tmp_path, session=session)
    assert e.value.code == "rate_limited"


def test_fetch_auth_failure_does_not_fall_back(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(github_repo, "_clone", lambda *a: called.append(1))
    with pytest.raises(SourceError) as e:
        fetch_repo(RepoRef("o", "r"), tmp_path, token="bad", session=FakeSession([("/commits/HEAD", FakeResp(401))]))
    assert e.value.code == "auth_failed" and not called
