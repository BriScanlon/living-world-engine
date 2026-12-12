"""The code a helper machine runs (#140): the engine's backend, packaged by the engine itself so a helper always has
exactly the engine's version (``tarball``), and a fingerprint of it (``code_version``) both sides can compare. The
battle-map worker (``battlemap/`` beside the backend) goes in as ``battlemap/`` (#159), so a helper can run it."""
from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

SKIP_DIRS = {"tests", "__pycache__", ".pytest_cache", "data", ".venv", "venv"}
SKIP_FILES = {"Dockerfile", "pytest.ini", ".env"}
EXTRA = ("battlemap",)  # folders beside the backend that go in too, under their own name
EXTRA_SKIP = {"assets", "work"}  # a worker's local textures and job folders, if a checkout has them


def _walk(root: Path, prefix: str, skip: set[str]) -> list[tuple[str, Path]]:
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if not p.is_file() or any(part in skip or part.startswith(".") for part in rel.parts[:-1]) \
                or p.name in SKIP_FILES or p.name.startswith(".") or p.suffix in (".pyc", ".part"):
            continue
        out.append((prefix + rel.as_posix(), p))
    return out


def entries(root: Path) -> list[tuple[str, Path]]:
    """The files a helper needs as (path in the package, file), sorted: the backend's (everything but tests, caches
    and local data) and the ``EXTRA`` folders: beside the backend on the engine, inside the code folder on a helper,
    so both sides fingerprint the same files."""
    out = _walk(root, "", SKIP_DIRS)
    for extra in EXTRA:
        beside = root.parent / extra
        if not (root / extra).is_dir() and beside.is_dir():
            out += _walk(beside, extra + "/", SKIP_DIRS | EXTRA_SKIP)
    return sorted(out)


def files(root: Path) -> list[Path]:
    return [p for _, p in entries(root)]


def code_version(root: Path) -> str:
    """A short fingerprint of those files (names and contents, line endings as stored)."""
    h = hashlib.sha256()
    for rel, p in entries(root):
        h.update(rel.encode() + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:12]


def tarball(root: Path) -> bytes:
    """Those files as a .tar.gz (paths in the package, fixed times: the same code, the same bytes)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for rel, p in entries(root):
            data = p.read_bytes()
            info = tarfile.TarInfo(rel)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def backend_root() -> Path:
    return Path(__file__).resolve().parent.parent
