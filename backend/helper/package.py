"""The code a helper machine runs (#140): the engine's backend, packaged by the engine itself so a helper always has
exactly the engine's version (``tarball``), and a fingerprint of it (``code_version``) both sides can compare."""
from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

SKIP_DIRS = {"tests", "__pycache__", ".pytest_cache", "data", ".venv", "venv"}
SKIP_FILES = {"Dockerfile", "pytest.ini", ".env"}


def files(root: Path) -> list[Path]:
    """The backend's files a helper needs, sorted (everything but tests, caches and local data)."""
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if not p.is_file() or any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]) \
                or p.name in SKIP_FILES or p.name.startswith(".") or p.suffix in (".pyc", ".part"):
            continue
        out.append(p)
    return sorted(out, key=lambda q: q.relative_to(root).as_posix())


def code_version(root: Path) -> str:
    """A short fingerprint of those files (names and contents, line endings as stored)."""
    h = hashlib.sha256()
    for p in files(root):
        h.update(p.relative_to(root).as_posix().encode() + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:12]


def tarball(root: Path) -> bytes:
    """Those files as a .tar.gz (paths relative to the backend folder, fixed times: the same code, the same bytes)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for p in files(root):
            data = p.read_bytes()
            info = tarfile.TarInfo(p.relative_to(root).as_posix())
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def backend_root() -> Path:
    return Path(__file__).resolve().parent.parent
