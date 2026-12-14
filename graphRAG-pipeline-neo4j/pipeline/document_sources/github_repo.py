"""Fetch a GitHub repository into a temp folder for scanning.

Primary path: the REST tarball (no git needed, works for private repos with GITHUB_TOKEN).
Fallback: `git clone --depth 1` for public repos when the API is rate limited or unreachable.
Only GitHub hosts are ever contacted; the token is sent to api.github.com only, never to redirect targets."""
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import quote, urljoin, urlparse

import requests

from ..shared.constants import SCAN_MAX_ARCHIVE_BYTES, SCAN_MAX_EXTRACTED_BYTES, SCAN_MAX_EXTRACTED_FILES
from .archive import ExtractResult, safe_extract_tar
from .errors import SourceError

API_HOST = "api.github.com"
_GITHUB_HOSTS = {"github.com", "www.github.com"}
_DOWNLOAD_HOSTS = {API_HOST, "codeload.github.com"}
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_MAX_REDIRECTS = 5
_TIMEOUT = 30
_CLONE_TIMEOUT = 300


@dataclass(frozen=True)
class RepoRef:
    owner: str
    repo: str
    ref: Optional[str] = None
    subpath: str = ""

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass
class FetchedRepo:
    ref: RepoRef
    repo_root: Path
    scan_root: Path
    commit_sha: str
    method: str
    extract: Optional[ExtractResult] = None

    @property
    def name_prefix(self) -> str:
        return self.ref.full_name


def parse_github_url(url: str, ref: Optional[str] = None) -> RepoRef:
    """Accepts https://github.com/o/r[.git], .../tree/<ref>[/<path>], git@github.com:o/r.git and o/r.
    A branch name containing "/" is ambiguous in a /tree/ URL: pass it as `ref` instead (explicit wins)."""
    raw = (url or "").strip()
    if not raw:
        raise SourceError("invalid_url", "Empty GitHub URL")
    m = re.match(r"^git@([^:]+):(.+)$", raw)
    if m:
        host, path = m.group(1), m.group(2)
    elif re.match(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", raw):
        host, path = "github.com", raw
    else:
        p = urlparse(raw if "://" in raw else "https://" + raw)
        if p.scheme not in ("http", "https"):
            raise SourceError("invalid_url", "Only http(s) GitHub URLs are allowed")
        if p.username or p.password or p.port:
            raise SourceError("invalid_url", "Credentials or ports are not allowed in the URL")
        host, path = (p.hostname or ""), p.path
    if host.lower() not in _GITHUB_HOSTS:
        raise SourceError("invalid_url", f"Not a github.com URL: {host or raw!r}")

    parts = [s for s in path.split("/") if s]
    if len(parts) < 2:
        raise SourceError("invalid_url", "URL must look like https://github.com/<owner>/<repo>")
    owner, repo = parts[0], parts[1]
    repo = repo[:-4] if repo.endswith(".git") else repo
    if not _OWNER.match(owner) or not _REPO.match(repo) or repo in (".", ".."):
        raise SourceError("invalid_url", f"Invalid owner or repository name: {owner}/{repo}")

    url_ref, subpath = None, ""
    if len(parts) >= 4 and parts[2] in ("tree", "blob"):
        url_ref = parts[3]
        subpath = "/".join(parts[4:])
        if parts[2] == "blob":
            subpath = "/".join(parts[4:-1])
    if ".." in subpath.split("/"):
        raise SourceError("invalid_url", "Path must not contain '..'")
    return RepoRef(owner, repo, ref or url_ref, subpath)



def _headers(token: Optional[str], accept: str) -> dict:
    h = {"Accept": accept, "User-Agent": "codesentinel-scanner", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _raise_for_status(resp: requests.Response, what: str, has_token: bool):
    code = resp.status_code
    if code < 400:
        return
    if code == 404:
        hint = "" if has_token else " (private repos need GITHUB_TOKEN)"
        raise SourceError("not_found", f"{what} not found{hint}")
    if code == 401:
        raise SourceError("auth_failed", "GitHub rejected the token")
    if code in (403, 429):
        if resp.headers.get("x-ratelimit-remaining") == "0" or code == 429:
            raise SourceError("rate_limited", "GitHub API rate limit reached")
        raise SourceError("auth_failed", f"GitHub denied access to {what}")
    raise SourceError("network", f"GitHub returned HTTP {code} for {what}")


def _get(url: str, token: Optional[str], session, accept: str, stream: bool = False) -> requests.Response:
    """GET with manual redirects: every hop must be https on a GitHub host; the token only goes to the API host."""
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        p = urlparse(current)
        if p.scheme != "https" or (p.hostname or "") not in _DOWNLOAD_HOSTS:
            raise SourceError("invalid_url", f"Refusing to contact {p.hostname!r}")
        send_token = token if p.hostname == API_HOST else None
        try:
            resp = session.get(
                current, headers=_headers(send_token, accept), allow_redirects=False,
                stream=stream, timeout=_TIMEOUT,
            )
        except requests.RequestException as e:
            raise SourceError("network", f"Could not reach GitHub: {e}") from e
        if resp.is_redirect or resp.is_permanent_redirect:
            nxt = resp.headers.get("Location")
            resp.close()
            if not nxt:
                raise SourceError("network", "GitHub redirect without a Location")
            current = urljoin(current, nxt)
            continue
        return resp
    raise SourceError("network", "Too many redirects from GitHub")


def resolve_commit(ref: RepoRef, token: Optional[str] = None, session=None) -> str:
    """Full commit SHA for the requested ref (default branch HEAD when ref is None)."""
    session = session or requests
    target = quote(ref.ref, safe="/") if ref.ref else "HEAD"
    url = f"https://{API_HOST}/repos/{ref.owner}/{ref.repo}/commits/{target}"
    resp = _get(url, token, session, "application/vnd.github.sha")
    _raise_for_status(resp, f"{ref.full_name}@{ref.ref or 'HEAD'}", bool(token))
    sha = resp.text.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SourceError("network", "GitHub returned an unexpected commit id")
    return sha


def download_tarball(
    ref: RepoRef, sha: str, dest_file: Path, token: Optional[str] = None, session=None,
    max_bytes: int = SCAN_MAX_ARCHIVE_BYTES,
) -> int:
    session = session or requests
    url = f"https://{API_HOST}/repos/{ref.owner}/{ref.repo}/tarball/{sha}"
    resp = _get(url, token, session, "application/vnd.github+json", stream=True)
    try:
        _raise_for_status(resp, f"{ref.full_name}@{sha[:7]}", bool(token))
        declared = int(resp.headers.get("Content-Length") or 0)
        if declared > max_bytes:
            raise SourceError("too_large", f"Repository archive is {declared // (1024 * 1024)} MB, limit is {max_bytes // (1024 * 1024)} MB")
        written = 0
        with open(dest_file, "wb") as out:
            for chunk in resp.iter_content(64 * 1024):
                written += len(chunk)
                if written > max_bytes:
                    raise SourceError("too_large", f"Repository archive exceeds {max_bytes // (1024 * 1024)} MB")
                out.write(chunk)
        return written
    except requests.RequestException as e:
        raise SourceError("network", f"Download failed: {e}") from e
    finally:
        resp.close()



def _clone(ref: RepoRef, dest: Path, max_bytes: int) -> str:
    cmd = ["git", "-c", "core.hooksPath=" + ("NUL" if os.name == "nt" else "/dev/null"),
           "-c", "protocol.file.allow=never", "clone", "--depth", "1", "--no-tags", "--single-branch"]
    if ref.ref:
        cmd += ["--branch", ref.ref]
    cmd += ["--", f"https://github.com/{ref.owner}/{ref.repo}.git", str(dest)]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_CLONE_TIMEOUT, env=env)
    except FileNotFoundError as e:
        raise SourceError("git_failed", "git is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise SourceError("git_failed", "git clone timed out") from e
    if proc.returncode != 0:
        raise SourceError("git_failed", f"git clone failed: {proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else proc.returncode}")
    sha = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    shutil.rmtree(dest / ".git", ignore_errors=True)
    total = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file() and not f.is_symlink())
    if total > max_bytes:
        raise SourceError("too_large", f"Repository is larger than {max_bytes // (1024 * 1024)} MB")
    return sha



def _scan_root(repo_root: Path, subpath: str) -> Path:
    if not subpath:
        return repo_root
    root = (repo_root / subpath).resolve()
    if not root.is_relative_to(repo_root.resolve()) or not root.is_dir():
        raise SourceError("not_found", f"Folder {subpath!r} not found in the repository")
    return root


def fetch_repo(
    ref: RepoRef, workdir: Path, token: Optional[str] = None, session=None,
    allow_clone_fallback: bool = True,
) -> FetchedRepo:
    """Download and unpack into workdir/repo. Fallback to git clone only on rate limit or network failure."""
    token = token if token is not None else os.getenv("GITHUB_TOKEN") or None
    repo_root = workdir / "repo"
    try:
        sha = resolve_commit(ref, token, session)
        archive = workdir / "repo.tar.gz"
        download_tarball(ref, sha, archive, token, session)
        extract = safe_extract_tar(archive, repo_root, SCAN_MAX_EXTRACTED_FILES, SCAN_MAX_EXTRACTED_BYTES)
        archive.unlink(missing_ok=True)
        return FetchedRepo(ref, repo_root, _scan_root(repo_root, ref.subpath), sha, "tarball", extract)
    except SourceError as e:
        if not (allow_clone_fallback and e.code in ("rate_limited", "network")):
            raise
        first_error = e
    shutil.rmtree(repo_root, ignore_errors=True)
    try:
        sha = _clone(ref, repo_root, SCAN_MAX_EXTRACTED_BYTES)
    except SourceError:
        raise first_error
    return FetchedRepo(ref, repo_root, _scan_root(repo_root, ref.subpath), sha, "clone")


@contextmanager
def fetched_repo(url: str, ref: Optional[str] = None, token: Optional[str] = None, session=None) -> Iterator[FetchedRepo]:
    """Fetch into a fresh temp dir and delete it on exit, success or not."""
    parsed = parse_github_url(url, ref)
    with tempfile.TemporaryDirectory(prefix="codesentinel_repo_") as tmp:
        yield fetch_repo(parsed, Path(tmp), token=token, session=session)
