"""Resolve a user-supplied project folder or zip for scanning.

The API must only read folders under SCAN_ALLOWED_ROOTS (os.pathsep separated). A local CLI user already has
filesystem access, so the CLI passes allow_any=True."""
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional

from ..shared.constants import SCAN_MAX_ARCHIVE_BYTES
from .archive import safe_extract_zip
from .errors import SourceError


def allowed_roots() -> List[Path]:
    raw = os.getenv("SCAN_ALLOWED_ROOTS", "")
    return [Path(p).resolve() for p in raw.split(os.pathsep) if p.strip()]


def resolve_folder(path: str, allow_any: bool = False, roots: Optional[List[Path]] = None) -> Path:
    """Real path of an existing folder. Symlinks are resolved first, so a link cannot point out of an allowed root."""
    if not path or "\x00" in path:
        raise SourceError("path_not_allowed", "Invalid folder path")
    try:
        folder = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError):
        raise SourceError("not_found", "Folder does not exist")
    if not folder.is_dir():
        raise SourceError("not_found", "Path is not a folder")
    if not allow_any:
        roots = roots if roots is not None else allowed_roots()
        if not roots or not any(folder == r or folder.is_relative_to(r) for r in roots):
            raise SourceError("path_not_allowed", "Folder is outside the allowed scan roots")
    return folder


@contextmanager
def unpacked_zip(zip_path: str) -> Iterator[Path]:
    """Unpack an uploaded zip into a temp dir (removed on exit) and yield the project root."""
    zp = Path(zip_path)
    if not zp.is_file():
        raise SourceError("not_found", "Zip file does not exist")
    if zp.stat().st_size > SCAN_MAX_ARCHIVE_BYTES:
        raise SourceError("too_large", f"Zip is larger than {SCAN_MAX_ARCHIVE_BYTES // (1024 * 1024)} MB")
    with tempfile.TemporaryDirectory(prefix="codesentinel_zip_") as tmp:
        yield safe_extract_zip(zp, Path(tmp) / "project").root
