"""Dizin ağacı bütünlüğü: deterministik `tree_sha256` hesaplama."""
from __future__ import annotations

import hashlib
from pathlib import Path

SKIP_DIRS = frozenset({"__pycache__", ".git"})
SKIP_FILES = frozenset({".spectra-meta.json"})
SKIP_SUFFIXES = frozenset({".pyc", ".pyo"})


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def iter_tree_files(root: Path) -> list[tuple[str, Path]]:
    """`root` altındaki tüm izlenen dosyaları deterministik POSIX göreceli yol sırasıyla döner."""
    root = Path(root).resolve()
    out: list[tuple[str, Path]] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if p.name in SKIP_FILES or p.suffix in SKIP_SUFFIXES:
            continue
        out.append((rel.as_posix(), p))
    out.sort(key=lambda item: item[0])
    return out


def tree_sha256(root: Path) -> str:
    """Sıralı `yol\\0dosya-sha256\\n` kayıtlarının SHA-256 özetini döner."""
    h = hashlib.sha256()
    for rel_posix, fpath in iter_tree_files(root):
        h.update(rel_posix.encode("utf-8"))
        h.update(b"\x00")
        h.update(file_sha256(fpath).encode("ascii"))
        h.update(b"\n")
    return h.hexdigest().lower()


__all__ = ["SKIP_DIRS", "SKIP_FILES", "SKIP_SUFFIXES", "file_sha256", "iter_tree_files", "tree_sha256"]
