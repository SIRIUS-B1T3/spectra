"""Yüksek seviyeli modül deposu istemcisi: restore, add, remove, outdated, search, assemble."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Any, Optional

from ..core.integrity import tree_sha256
from ..core.semver import Version
from ..dist import home as home_mod
from .cache import ModuleCache
from .index import MultiIndex, RegistryError
from .lock import load_lock, lock_satisfied_by, save_lock
from .manifest import load_manifest, parse_spec, save_manifest
from .resolver import resolve

_ALL_PLATFORMS = ("linux", "windows", "macos")


def _registries_for(manifest: dict[str, Any], registries: Optional[list[str]], home: Optional[Path]) -> list[str]:
    if registries is not None:
        return list(registries)
    if manifest.get("registries"):
        return list(manifest["registries"])
    return home_mod.default_registries(home=home)


def _current_platform() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def restore(
    root: Path,
    *,
    locked: bool = False,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
    spectra_version: Optional[str] = None,
    python_version: Optional[str] = None,
    platform: Optional[str] = None,
) -> dict[str, Path]:
    """Projedeki `spectra.json` + `spectra.lock` modüllerini merkezî önbelleğe getirir.

    - Kilit `spectra.json` ile tutarlıysa **ağa çıkmadan** birebir önbellekten doğrular/kurar.
    - `locked=True` iken kilit eksik veya uyumsuzsa hata fırlatır.
    """
    root = Path(root).resolve()
    manifest = load_manifest(root)
    lock_data = load_lock(root)
    cache = ModuleCache(home=home)
    overrides: dict[str, str] = manifest.get("overrides") or {}
    req_mods: dict[str, str] = {k: v for k, v in (manifest.get("modules") or {}).items() if k not in overrides}

    result: dict[str, Path] = {}
    for ov_id, ov_path in overrides.items():
        p = (root / ov_path).resolve()
        if not p.is_dir():
            raise RegistryError(f"override modül yolu yok ({ov_id}): {p}")
        result[ov_id] = p

    if not req_mods:
        if locked and lock_data and lock_data.get("modules"):
            raise RegistryError("spectra.lock, spectra.json ile uyumsuz (--locked)")
        return result

    if lock_satisfied_by(lock_data, manifest):
        assert lock_data is not None
        for mod_id, entry in sorted(lock_data["modules"].items()):
            result[mod_id] = cache.ensure(
                mod_id,
                str(entry["version"]),
                url=str(entry["url"]),
                sha256=str(entry["sha256"]),
                expected_tree_sha256=str(entry.get("tree_sha256") or ""),
            )
        return result

    if locked:
        raise RegistryError("spectra.lock eksik veya spectra.json ile uyumsuz (--locked)")

    idx = MultiIndex(_registries_for(manifest, registries, home), home=home)
    prev_locked = {k: str(v["version"]) for k, v in ((lock_data or {}).get("modules") or {}).items() if isinstance(v, dict) and v.get("version")}
    solved = resolve(
        req_mods,
        idx,
        locked=prev_locked,
        spectra_version=spectra_version,
        python_version=python_version,
        platform=platform,
    )

    new_lock_mods: dict[str, dict[str, Any]] = {}
    for mod_id, rm in solved.items():
        path = cache.ensure(
            mod_id,
            rm.version,
            url=rm.url,
            sha256=rm.sha256,
            expected_tree_sha256=rm.tree_sha256,
        )
        result[mod_id] = path
        new_lock_mods[mod_id] = {
            "version": rm.version,
            "url": rm.url,
            "sha256": rm.sha256,
            "tree_sha256": rm.tree_sha256 or tree_sha256(path),
            "source": rm.source,
            "requires": rm.requires,
            "python_packages": rm.python_packages,
        }

    save_lock(root, {"modules": new_lock_mods})
    return result


def add(
    root: Path,
    spec: str,
    *,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
    spectra_version: Optional[str] = None,
    python_version: Optional[str] = None,
    platform: Optional[str] = None,
) -> dict[str, Any]:
    """Modülü çözer, indirip doğrular; **yalnızca başarılı olursa** `spectra.json` ve `spectra.lock` güncellenir."""
    root = Path(root).resolve()
    mod_id, rng = parse_spec(spec)
    manifest = load_manifest(root)
    trial_manifest = {**manifest, "modules": {**(manifest.get("modules") or {}), mod_id: rng}}

    lock_data = load_lock(root)
    prev_locked = {k: str(v["version"]) for k, v in ((lock_data or {}).get("modules") or {}).items() if isinstance(v, dict) and v.get("version")}
    overrides = set((trial_manifest.get("overrides") or {}).keys())
    req_mods = {k: v for k, v in trial_manifest["modules"].items() if k not in overrides}

    idx = MultiIndex(_registries_for(trial_manifest, registries, home), home=home)
    solved = resolve(
        req_mods,
        idx,
        locked=prev_locked,
        spectra_version=spectra_version,
        python_version=python_version,
        platform=platform,
    )

    cache = ModuleCache(home=home)
    new_lock_mods: dict[str, dict[str, Any]] = {}
    for mid, rm in solved.items():
        path = cache.ensure(mid, rm.version, url=rm.url, sha256=rm.sha256, expected_tree_sha256=rm.tree_sha256)
        new_lock_mods[mid] = {
            "version": rm.version,
            "url": rm.url,
            "sha256": rm.sha256,
            "tree_sha256": rm.tree_sha256 or tree_sha256(path),
            "source": rm.source,
            "requires": rm.requires,
            "python_packages": rm.python_packages,
        }

    # Her şey doğrulandıktan SONRA manifest ve kilit yazılır
    if rng == "*" and mod_id in solved:
        trial_manifest["modules"][mod_id] = f"^{solved[mod_id].version}"
    save_manifest(root, trial_manifest)
    save_lock(root, {"modules": new_lock_mods})
    return {"id": mod_id, "version": solved[mod_id].version, "range": trial_manifest["modules"][mod_id]}


def remove(
    root: Path,
    mod_id: str,
    *,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
) -> bool:
    root = Path(root).resolve()
    manifest = load_manifest(root)
    mods = dict(manifest.get("modules") or {})
    if mod_id not in mods:
        return False
    mods.pop(mod_id)
    manifest["modules"] = mods
    save_manifest(root, manifest)
    if mods:
        restore(root, registries=registries, home=home)
    else:
        save_lock(root, {"modules": {}})
    return True


def outdated(
    root: Path,
    *,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
) -> list[dict[str, str]]:
    root = Path(root).resolve()
    manifest = load_manifest(root)
    lock_data = load_lock(root) or {"modules": {}}
    idx = MultiIndex(_registries_for(manifest, registries, home), home=home)
    rows: list[dict[str, str]] = []
    for mod_id, entry in sorted((lock_data.get("modules") or {}).items()):
        cur = Version.parse(str(entry["version"]))
        m = idx.get_module(mod_id)
        if not m:
            continue
        vers = [Version.parse(v) for v, info in m["versions"].items() if not info.get("yanked")]
        if not vers:
            continue
        latest = max(vers)
        if latest > cur:
            rows.append({"id": mod_id, "current": str(cur), "latest": str(latest)})
    return rows


def search(
    query: str = "",
    *,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
) -> list[dict[str, Any]]:
    regs = registries if registries is not None else home_mod.default_registries(home=home)
    idx = MultiIndex(regs, home=home)
    q = (query or "").strip().lower()
    out: list[dict[str, Any]] = []
    for mod_id, entry in sorted(idx.all_modules().items()):
        desc = entry.get("description") or ""
        if q and q not in mod_id.lower() and q not in desc.lower():
            continue
        vers = sorted((Version.parse(v) for v, i in entry["versions"].items() if not i.get("yanked")), reverse=True)
        out.append({
            "id": mod_id,
            "latest": str(vers[0]) if vers else None,
            "description": desc,
            "source": entry.get("source"),
        })
    return out


def python_requirements(root: Path) -> list[str]:
    lock_data = load_lock(Path(root))
    if not lock_data:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for entry in (lock_data.get("modules") or {}).values():
        for pkg in entry.get("python_packages") or []:
            if pkg not in seen:
                seen.add(pkg)
                out.append(pkg)
    return out


def assemble(
    root: Path,
    dest_dir: Path,
    *,
    target_platform: Optional[str] = None,
    locked: bool = False,
    registries: Optional[list[str]] = None,
    home: Optional[Path] = None,
) -> dict[str, dict[str, str]]:
    """Kilitli modülleri `dest_dir/<id>/` altına kopyalar, hedef-dışı `platforms/<os>/` klasörlerini atar
    ve dağıtılan ağaçların özetini (`modules.lock.json` biçimi) döner."""
    root = Path(root).resolve()
    dest_dir = Path(dest_dir).resolve()
    plat = target_platform or _current_platform()
    mod_paths = restore(root, locked=locked, registries=registries, home=home, platform=plat)
    lock_data = load_lock(root) or {"modules": {}}

    deployed_lock: dict[str, dict[str, str]] = {}
    for mod_id, src_path in sorted(mod_paths.items()):
        dst = dest_dir / mod_id
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src_path, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".spectra-meta.json"))
        # Hedef olmayan platforms/<os>/ klasörlerini at (D-008)
        plats_dir = dst / "platforms"
        if plats_dir.is_dir():
            for other in _ALL_PLATFORMS:
                if other != plat and (plats_dir / other).is_dir():
                    shutil.rmtree(plats_dir / other)
        ver = str(((lock_data.get("modules") or {}).get(mod_id) or {}).get("version") or "0.0.0")
        deployed_lock[mod_id] = {"version": ver, "tree_sha256": tree_sha256(dst)}

    return deployed_lock


__all__ = ["restore", "add", "remove", "outdated", "search", "python_requirements", "assemble"]
