"""Proje modül manifesti (`spectra.json`) okuma, doğrulama ve atomik yazma."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from ..core.semver import Range, SemVerError

MANIFEST_FILE = "spectra.json"
_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class ManifestError(ValueError):
    """Geçersiz `spectra.json` veya modül belirtimi."""


def validate_module_id(mod_id: str) -> str:
    if not isinstance(mod_id, str) or not _ID_RE.match(mod_id):
        raise ManifestError(f"geçersiz modül kimliği: {mod_id!r}")
    return mod_id


def parse_spec(spec: str) -> tuple[str, str]:
    """`'system@^1.1.0'` veya `'system'` → `('system', '^1.1.0')` / `('system', '*')`."""
    if not isinstance(spec, str) or not spec.strip():
        raise ManifestError(f"boş modül belirtimi: {spec!r}")
    s = spec.strip()
    if "@" in s:
        mod_id, rng = s.split("@", 1)
        mod_id, rng = mod_id.strip(), rng.strip()
    else:
        mod_id, rng = s, "*"
    validate_module_id(mod_id)
    try:
        Range(rng)
    except SemVerError as exc:
        raise ManifestError(f"geçersiz sürüm aralığı ({spec!r}): {exc}") from exc
    return mod_id, rng


def validate_manifest(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ManifestError("spectra.json nesne (dict) olmalı")
    out: dict[str, Any] = dict(data)

    mods = out.get("modules", {})
    if not isinstance(mods, dict):
        raise ManifestError("'modules' nesne (dict) olmalı")
    clean_mods: dict[str, str] = {}
    for k, v in mods.items():
        validate_module_id(k)
        if not isinstance(v, str) or not v.strip():
            raise ManifestError(f"modül '{k}' sürüm aralığı metin olmalı: {v!r}")
        try:
            Range(v)
        except SemVerError as exc:
            raise ManifestError(f"modül '{k}' geçersiz sürüm aralığı ({v!r}): {exc}") from exc
        clean_mods[k] = v.strip()
    out["modules"] = clean_mods

    if "registries" in out:
        regs = out["registries"]
        if not isinstance(regs, list) or not all(isinstance(r, str) and r.strip() for r in regs):
            raise ManifestError("'registries' boş olmayan URL listesi olmalı")

    if "overrides" in out:
        ov = out["overrides"]
        if not isinstance(ov, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in ov.items()):
            raise ManifestError("'overrides' {modül_kimliği: yol} eşlemesi olmalı")

    return out


def load_manifest(root: Path) -> dict[str, Any]:
    path = Path(root) / MANIFEST_FILE
    if not path.is_file():
        return {"modules": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"{path} okunamadı: {exc}") from exc
    return validate_manifest(raw)


def save_manifest(root: Path, data: dict[str, Any]) -> Path:
    validated = validate_manifest(data)
    path = Path(root) / MANIFEST_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(validated, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".spectra-json-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


__all__ = [
    "MANIFEST_FILE",
    "ManifestError",
    "validate_module_id",
    "parse_spec",
    "validate_manifest",
    "load_manifest",
    "save_manifest",
]
