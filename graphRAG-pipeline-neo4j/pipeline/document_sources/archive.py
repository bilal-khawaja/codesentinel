"""Safe unpacking of untrusted tar/zip archives (GitHub tarballs, uploaded zips).

Refuses path traversal and absolute paths, skips symlinks/hardlinks/devices (never created), and
caps file count and total bytes actually written, so a zip bomb or a lying header cannot fill the disk."""
import re
import shutil
import stat
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from ..shared.constants import SCAN_MAX_EXTRACTED_BYTES, SCAN_MAX_EXTRACTED_FILES
from .errors import SourceError

_CHUNK = 64 * 1024
_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass
class ExtractResult:
    root: Path
    files: int
    bytes: int
    skipped: int


def _split(name: str) -> List[str]:
    name = name.replace("\\", "/")
    if name.startswith("/") or _DRIVE.match(name):
        raise SourceError("unsafe_archive", f"Archive entry has an absolute path: {name!r}")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise SourceError("unsafe_archive", f"Archive entry escapes the target folder: {name!r}")
    return parts


def _single_root(all_parts: List[List[str]]) -> bool:
    """True when every entry lives under one shared top-level folder (GitHub tarballs, most zips)."""
    tops = {p[0] for p in all_parts if p}
    return len(tops) == 1 and any(len(p) > 1 for p in all_parts)


class _Budget:
    def __init__(self, max_files: int, max_bytes: int):
        self.max_files, self.max_bytes = max_files, max_bytes
        self.files = 0
        self.bytes = 0

    def add_file(self):
        self.files += 1
        if self.files > self.max_files:
            raise SourceError("too_large", f"Archive has more than {self.max_files} files")

    def add_bytes(self, n: int):
        self.bytes += n
        if self.bytes > self.max_bytes:
            raise SourceError("too_large", f"Archive unpacks to more than {self.max_bytes // (1024 * 1024)} MB")


def _copy(src, target: Path, budget: _Budget):
    with open(target, "wb") as out:
        while chunk := src.read(_CHUNK):
            budget.add_bytes(len(chunk))
            out.write(chunk)


def _target(dest: Path, parts: List[str]) -> Path:
    target = dest.joinpath(*parts)
    if not target.resolve().is_relative_to(dest.resolve()):
        raise SourceError("unsafe_archive", f"Archive entry escapes the target folder: {'/'.join(parts)!r}")
    return target


def _write_entry(src_open, target: Path, budget: _Budget) -> bool:
    """Write one file. False when the OS refuses the name (reserved or invalid on this platform)."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with src_open() as src:
            _copy(src, target, budget)
        return True
    except OSError:
        target.unlink(missing_ok=True)
        return False


def safe_extract_tar(
    archive: Path, dest: Path,
    max_files: int = SCAN_MAX_EXTRACTED_FILES, max_bytes: int = SCAN_MAX_EXTRACTED_BYTES,
) -> ExtractResult:
    dest.mkdir(parents=True, exist_ok=True)
    budget, skipped = _Budget(max_files, max_bytes), 0
    try:
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            parsed = [(m, _split(m.name)) for m in members]
            strip = 1 if _single_root([p for _, p in parsed]) else 0
            for member, parts in parsed:
                parts = parts[strip:]
                if not parts:
                    continue
                if member.isdir():
                    _target(dest, parts).mkdir(parents=True, exist_ok=True)
                elif member.isreg():
                    budget.add_file()
                    if not _write_entry(lambda m=member: tar.extractfile(m), _target(dest, parts), budget):
                        skipped += 1
                else:
                    skipped += 1
    except tarfile.TarError as e:
        raise SourceError("unsafe_archive", f"Not a readable tar archive: {e}") from e
    return ExtractResult(dest, budget.files, budget.bytes, skipped)


def safe_extract_zip(
    archive: Path, dest: Path,
    max_files: int = SCAN_MAX_EXTRACTED_FILES, max_bytes: int = SCAN_MAX_EXTRACTED_BYTES,
) -> ExtractResult:
    dest.mkdir(parents=True, exist_ok=True)
    budget, skipped = _Budget(max_files, max_bytes), 0
    try:
        with zipfile.ZipFile(archive) as zf:
            parsed = [(i, _split(i.filename)) for i in zf.infolist()]
            strip = 1 if _single_root([p for _, p in parsed]) else 0
            for info, parts in parsed:
                parts = parts[strip:]
                if not parts:
                    continue
                if info.is_dir():
                    _target(dest, parts).mkdir(parents=True, exist_ok=True)
                    continue
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if kind and kind != stat.S_IFREG:
                    skipped += 1
                    continue
                budget.add_file()
                if not _write_entry(lambda i=info: zf.open(i), _target(dest, parts), budget):
                    skipped += 1
    except zipfile.BadZipFile as e:
        raise SourceError("unsafe_archive", f"Not a readable zip archive: {e}") from e
    return ExtractResult(dest, budget.files, budget.bytes, skipped)


def remove_tree(path: Optional[Path]):
    if path:
        shutil.rmtree(path, ignore_errors=True)
