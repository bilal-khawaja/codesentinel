"""Pick the files worth ingesting from an unpacked repo or project folder.

Skips vendored/build folders, .gitignore'd paths, symlinks, binaries, lockfiles, minified and oversized files.
Output order is sorted, so scans are reproducible and the file cap cuts at a stable point."""
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pathspec

from ..code_parsing.language_spec import LANGUAGE_SPECS, get_spec_for_path
from ..shared.constants import SCAN_MAX_FILE_BYTES, SCAN_MAX_FILES

DOC_EXTENSIONS = (".md", ".rst")
SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "venv", ".venv", "env", "__pycache__", ".tox", ".nox",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", "site-packages", ".idea", ".vscode",
    "vendor", "third_party", ".eggs", "htmlcov", ".next", ".gradle", "target", "coverage",
})
LOCKFILES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Pipfile.lock",
    "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum",
})
_MINIFIED_AVG_LINE = 500


def default_include_ext() -> Tuple[str, ...]:
    return tuple(ext for spec in LANGUAGE_SPECS for ext in spec.extensions) + DOC_EXTENSIONS


@dataclass(frozen=True)
class ScanFile:
    path: Path
    rel: str
    size: int
    kind: str


@dataclass
class WalkResult:
    files: List[ScanFile] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)
    truncated: bool = False


def _read_head(path: Path, n: int = 8192) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


def _looks_binary_or_minified(path: Path) -> Optional[str]:
    try:
        head = _read_head(path)
    except OSError:
        return "unreadable"
    if b"\x00" in head:
        return "binary"
    if head and len(head) / (head.count(b"\n") + 1) > _MINIFIED_AVG_LINE:
        return "minified"
    return None


def _load_ignore(directory: Path) -> Optional[pathspec.PathSpec]:
    gi = directory / ".gitignore"
    if not gi.is_file():
        return None
    try:
        lines = gi.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    return pathspec.PathSpec.from_lines("gitwildmatch", lines)


def _ignored(specs: List[Tuple[Path, pathspec.PathSpec]], path: Path, is_dir: bool) -> bool:
    for base, spec in specs:
        rel = path.relative_to(base).as_posix()
        if spec.match_file(rel + "/" if is_dir else rel):
            return True
    return False


def walk_files(
    root: Path,
    include_ext: Optional[Tuple[str, ...]] = None,
    max_file_bytes: int = SCAN_MAX_FILE_BYTES,
    max_files: int = SCAN_MAX_FILES,
    respect_gitignore: bool = True,
    accept: Optional[Callable[[Path], bool]] = None,
) -> WalkResult:
    """`accept` picks files by itself, lock files included, in place of the extension list."""
    root = Path(root)
    exts = tuple(e.lower() for e in (include_ext or default_include_ext()))
    result = WalkResult()
    specs_by_dir: Dict[Path, List[Tuple[Path, pathspec.PathSpec]]] = {}

    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        specs = specs_by_dir.pop(here, [])
        if respect_gitignore:
            own = _load_ignore(here)
            if own:
                specs = specs + [(here, own)]

        kept = []
        for d in sorted(dirnames):
            sub = here / d
            if d in SKIP_DIRS or d.endswith(".egg-info"):
                result.skipped["skipped_dir"] += 1
            elif sub.is_symlink():
                result.skipped["symlink"] += 1
            elif specs and _ignored(specs, sub, True):
                result.skipped["gitignored"] += 1
            else:
                kept.append(d)
                specs_by_dir[sub] = specs
        dirnames[:] = kept

        for name in sorted(filenames):
            path = here / name
            if not (accept(path) if accept else path.suffix.lower() in exts):
                result.skipped["other_extension"] += 1
                continue
            if name in LOCKFILES and not accept:
                result.skipped["lockfile"] += 1
                continue
            if path.is_symlink():
                result.skipped["symlink"] += 1
                continue
            if specs and _ignored(specs, path, False):
                result.skipped["gitignored"] += 1
                continue
            try:
                size = path.stat().st_size
            except OSError:
                result.skipped["unreadable"] += 1
                continue
            if size > max_file_bytes:
                result.skipped["too_large"] += 1
                continue
            if size == 0:
                result.skipped["empty"] += 1
                continue
            if ".min." in name.lower():
                result.skipped["minified"] += 1
                continue
            bad = _looks_binary_or_minified(path)
            if bad:
                result.skipped[bad] += 1
                continue
            if len(result.files) >= max_files:
                result.truncated = True
                return result
            result.files.append(ScanFile(
                path, path.relative_to(root).as_posix(), size,
                "code" if get_spec_for_path(str(path)) else "doc",
            ))
    return result
