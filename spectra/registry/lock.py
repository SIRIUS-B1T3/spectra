"""Proje modül kilit dosyası (`spectra.lock`): kesin sürüm + arşiv/ağaç SHA-256."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from ..core.semver import Range, SemVerError, Version
from .index import RegistryError

LOCK_FILE = "spectra.lock"
LOCK_SCHEMA = 1


def load_lock(root: Path) -> Optional[dict[str, Any]]:
    path = Path(root) / LOCK_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RegistryError(f"{path} okunamadı: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("modules"), dict):
        raise RegistryError(f"{path} geçersiz biçim")
    sv = data.get("schema_version", 1)
    if sv != LOCK_SCHEMA:
        raise RegistryError(f"desteklenmeyen kilit şeması: {sv!r} (beklenen {LOCK_SCHEMA})")
    return data


def save_lock(root: Path, lock_data: dict[str, Any]) -> Path:
    path = Path(root) / LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": LOCK_SCHEMA,
        "modules": {k: lock_data["modules"][k] for k in sorted(lock_data.get("modules", {}))},
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".spectra-lock-", suffix=".tmp", dir=str(path.parent))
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


def lock_satisfied_by(lock_data: Optional[dict[str, Any]], manifest: dict[str, Any]) -> bool:
    """Kilit dosyası `spectra.json` gereksinimlerini ağa çıkmadan birebir karşılıyor mu?"""
    if not lock_data or not isinstance(lock_data.get("modules"), dict):
        return False
    locked_mods: dict[str, dict[str, Any]] = lock_data["modules"]
    req_mods: dict[str, str] = manifest.get("modules") or {}
    overrides = set((manifest.get("overrides") or {}).keys())

    # 1. Her doğrudan gereksinim (override olmayan) kilitte olmalı ve aralığı sağlamalı
    reachable: set[str] = set()
    queue_ids: list[str] = []
    for mod_id, rng_str in req_mods.items():
        if mod_id in overrides:
            continue
        entry = locked_mods.get(mod_id)
        if not isinstance(entry, dict) or not entry.get("version"):
            return False
        if not entry.get("sha256") or not entry.get("tree_sha256"):
            return False
        try:
            ver = Version.parse(str(entry["version"]))
            if not Range(rng_str).satisfies(ver):
                return False
        except SemVerError:
            return False
        queue_ids.append(mod_id)

    # 2. Geçişli bağımlılıklar da kilitte ve uyumlu olmalı
    while queue_ids:
        cur = queue_ids.pop(0)
        if cur in reachable:
            continue
        reachable.add(cur)
        entry = locked_mods.get(cur) or {}
        for dep_id, dep_rng in (entry.get("requires") or {}).items():
            if dep_id in overrides:
                continue
            dep_entry = locked_mods.get(dep_id)
            if not isinstance(dep_entry, dict) or not dep_entry.get("version"):
                return False
            try:
                if not Range(str(dep_rng)).satisfies(Version.parse(str(dep_entry["version"]))):
                    return False
            except SemVerError:
                return False
            if dep_id not in reachable:
                queue_ids.append(dep_id)

    # 3. Kilitte artık/erişilemeyen modül varsa kilit güncel değil
    if set(locked_mods.keys()) != reachable:
        return False
    return True


__all__ = ["LOCK_FILE", "LOCK_SCHEMA", "load_lock", "save_lock", "lock_satisfied_by"]
