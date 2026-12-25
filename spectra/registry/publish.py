"""Modül doğrulama, deterministik zip paketleme ve depo indeksi (`index.json`) üretimi."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any, Optional

from ..core.integrity import file_sha256, iter_tree_files, tree_sha256
from ..core.semver import Range, SemVerError, Version
from .index import INDEX_SCHEMA, RegistryError
from .manifest import validate_module_id

_FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)


class ImmutabilityError(RegistryError):
    """Yayınlanmış bir (id, sürüm) içeriği değiştirilmeye çalışıldı (D-007)."""


def validate_module_dir(mod_dir: Path) -> dict[str, Any]:
    """Bir modül klasörünün `module.json` ve giriş noktası tutarlılığını doğrular."""
    mod_dir = Path(mod_dir).resolve()
    mj_path = mod_dir / "module.json"
    if not mj_path.is_file():
        raise RegistryError(f"module.json bulunamadı: {mod_dir}")
    try:
        mj = json.loads(mj_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RegistryError(f"module.json bozuk ({mj_path}): {exc}") from exc
    if not isinstance(mj, dict):
        raise RegistryError(f"module.json nesne (dict) olmalı: {mj_path}")

    mod_id = validate_module_id(str(mj.get("id") or ""))
    ver_str = str(mj.get("version") or "").strip()
    try:
        Version.parse(ver_str)
    except SemVerError as exc:
        raise RegistryError(f"geçersiz modül sürümü ({mod_id}): {exc}") from exc

    entry = str(mj.get("entry") or "__init__.py")
    if not (mod_dir / entry).is_file():
        raise RegistryError(f"modül giriş dosyası yok ({mod_id}): {entry}")

    for field_name in ("requires_spectra", "python_requires"):
        if mj.get(field_name):
            try:
                Range(str(mj[field_name]))
            except SemVerError as exc:
                raise RegistryError(f"geçersiz {field_name} ({mod_id}): {exc}") from exc

    reqs = mj.get("requires") or {}
    if not isinstance(reqs, dict):
        raise RegistryError(f"requires nesne (dict) olmalı ({mod_id})")
    for dep_id, dep_rng in reqs.items():
        validate_module_id(dep_id)
        try:
            Range(str(dep_rng))
        except SemVerError as exc:
            raise RegistryError(f"geçersiz bağımlılık aralığı ({mod_id} -> {dep_id}): {exc}") from exc

    return mj


def deterministic_zip(src_dir: Path, out_zip: Path) -> tuple[str, str]:
    """Sıralı yollar + sabit zaman damgasıyla deterministik zip üretir; `(zip_sha256, tree_sha256)` döner."""
    src_dir = Path(src_dir).resolve()
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files = iter_tree_files(src_dir)
    t_sha = tree_sha256(src_dir)

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel_posix, fpath in files:
            zi = zipfile.ZipInfo(filename=rel_posix, date_time=_FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, fpath.read_bytes())

    return file_sha256(out_zip), t_sha


def _discover_module_dirs(modules_root: Path) -> list[Path]:
    modules_root = Path(modules_root).resolve()
    if not modules_root.is_dir():
        raise RegistryError(f"modül kökü bulunamadı: {modules_root}")
    found = sorted(p.parent for p in modules_root.rglob("module.json"))
    if not found:
        raise RegistryError(f"{modules_root} altında hiç module.json bulunamadı")
    return found


def build_registry(
    modules_root: Path,
    out_dir: Path,
    *,
    base_url: str = "",
    previous: Optional[Path] = None,
) -> dict[str, Any]:
    """`modules_root` altındaki modüllerden deterministik `archives/*.zip` ve `index.json` üretir.

    `previous` verilirse: önceki indeksteki `(id, sürüm)` girdileri korunur; aynı `(id, sürüm)`
    FARKLI özetle tekrar yayınlanmaya çalışılırsa `ImmutabilityError` fırlatılır (D-007).
    """
    out_dir = Path(out_dir).resolve()
    archives_dir = out_dir / "archives"
    archives_dir.mkdir(parents=True, exist_ok=True)

    prev_modules: dict[str, dict[str, Any]] = {}
    if previous is not None:
        prev_path = Path(previous)
        if prev_path.is_dir():
            prev_path = prev_path / "index.json"
        if prev_path.is_file():
            prev_data = json.loads(prev_path.read_text(encoding="utf-8"))
            prev_modules = prev_data.get("modules") or {}

    merged: dict[str, dict[str, Any]] = {}
    for mod_id, entry in prev_modules.items():
        merged[mod_id] = {
            "description": str(entry.get("description") or ""),
            "versions": dict(entry.get("versions") or {}),
        }

    for mod_dir in _discover_module_dirs(modules_root):
        mj = validate_module_dir(mod_dir)
        mod_id = str(mj["id"])
        ver = str(mj["version"])
        zip_name = f"{mod_id}-{ver}.zip"
        zip_path = archives_dir / zip_name
        z_sha, t_sha = deterministic_zip(mod_dir, zip_path)

        prev_ver = (merged.get(mod_id, {}).get("versions") or {}).get(ver)
        if prev_ver is not None:
            old_sha = str(prev_ver.get("sha256") or "").lower()
            old_tree = str(prev_ver.get("tree_sha256") or "").lower()
            if (old_sha and old_sha != z_sha) or (old_tree and old_tree != t_sha):
                raise ImmutabilityError(
                    f"yayınlanmış sürüm değiştirilemez: {mod_id}@{ver} "
                    f"(önceki sha256={old_sha}, yeni={z_sha})"
                )

        url = f"{base_url.rstrip('/')}/archives/{zip_name}" if base_url else f"archives/{zip_name}"
        rec: dict[str, Any] = {
            "url": url,
            "sha256": z_sha,
            "tree_sha256": t_sha,
            "requires": dict(mj.get("requires") or {}),
        }
        for opt in ("requires_spectra", "python_requires", "python_packages", "platforms", "yanked"):
            if opt in mj:
                rec[opt] = mj[opt]

        mod_entry = merged.setdefault(mod_id, {"description": str(mj.get("description") or ""), "versions": {}})
        if mj.get("description"):
            mod_entry["description"] = str(mj["description"])
        mod_entry["versions"][ver] = rec

    index_obj = {
        "schema_version": INDEX_SCHEMA,
        "modules": {k: merged[k] for k in sorted(merged)},
    }
    (out_dir / "index.json").write_text(json.dumps(index_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return index_obj


__all__ = ["ImmutabilityError", "validate_module_dir", "deterministic_zip", "build_registry"]
