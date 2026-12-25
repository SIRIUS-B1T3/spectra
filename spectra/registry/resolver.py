"""Geri izlemeli, deterministik modül sürüm çözümleyici."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Optional

from .. import __version__ as _SPECTRA_VERSION
from ..core.semver import Range, SemVerError, Version
from .index import MultiIndex, RegistryError


class ResolveError(RegistryError):
    """Bağımlılık çözümleme başarısız."""


def _current_platform() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def _current_python_version() -> str:
    vi = sys.version_info
    return f"{vi.major}.{vi.minor}.{vi.micro}"


@dataclass(frozen=True)
class ResolvedModule:
    id: str
    version: str
    url: str
    sha256: str
    tree_sha256: str
    source: str
    requires: dict[str, str] = field(default_factory=dict)
    python_packages: list[str] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    yanked: bool = False


def _candidates_for(
    mod_id: str,
    constraints: list[str],
    index: MultiIndex,
    *,
    locked: dict[str, str],
    allow_yanked: bool,
    spectra_version: Version,
    python_version: Version,
    platform: str,
) -> tuple[list[tuple[Version, dict[str, Any]]], list[str]]:
    entry = index.get_module(mod_id)
    if entry is None:
        return [], [f"'{mod_id}' hiçbir kaynakta bulunamadı"]

    ranges = [Range(c) for c in constraints]
    locked_ver = locked.get(mod_id)
    out: list[tuple[Version, dict[str, Any]]] = []
    reasons: list[str] = []

    for vstr, info in entry["versions"].items():
        try:
            ver = Version.parse(vstr)
        except SemVerError:
            continue

        yanked = bool(info.get("yanked", False))
        if yanked and not allow_yanked and vstr != locked_ver:
            reasons.append(f"{vstr}: yanked (geri çekilmiş)")
            continue

        if not all(r.satisfies(ver) for r in ranges):
            reasons.append(f"{vstr}: aralık uyumsuz ({', '.join(constraints)})")
            continue

        req_sp = info.get("requires_spectra")
        if req_sp:
            try:
                if not Range(str(req_sp)).satisfies(spectra_version):
                    reasons.append(f"{vstr}: requires_spectra={req_sp} (mevcut: {spectra_version})")
                    continue
            except SemVerError:
                reasons.append(f"{vstr}: geçersiz requires_spectra={req_sp!r}")
                continue

        req_py = info.get("python_requires")
        if req_py:
            try:
                if not Range(str(req_py)).satisfies(python_version):
                    reasons.append(f"{vstr}: python_requires={req_py} (mevcut: {python_version})")
                    continue
            except SemVerError:
                reasons.append(f"{vstr}: geçersiz python_requires={req_py!r}")
                continue

        plats = info.get("platforms")
        if isinstance(plats, list) and plats and platform not in plats:
            reasons.append(f"{vstr}: platform uyumsuz ({plats}, mevcut: {platform})")
            continue

        out.append((ver, info))

    # Deterministik sıralama: en yeni sürüm önce; kilitteki sürüm uyumluysa EN BAŞTA (tercih edilir)
    out.sort(key=lambda pair: pair[0], reverse=True)
    if locked_ver:
        out.sort(key=lambda pair: 0 if str(pair[0]) == locked_ver else 1)
    return out, reasons


def resolve(
    requirements: dict[str, str],
    index: MultiIndex,
    *,
    locked: Optional[dict[str, str]] = None,
    allow_yanked: bool = False,
    spectra_version: Optional[str] = None,
    python_version: Optional[str] = None,
    platform: Optional[str] = None,
) -> dict[str, ResolvedModule]:
    """Geri izlemeli, deterministik modül çözümleyici."""
    sp_ver = Version.parse(spectra_version or _SPECTRA_VERSION, allow_v=True)
    py_ver = Version.parse(python_version or _current_python_version(), allow_v=True)
    plat = platform or _current_platform()
    locked_map = dict(locked or {})
    failures: list[str] = []

    def backtrack(
        chosen: dict[str, tuple[Version, dict[str, Any]]],
        constraints: dict[str, list[str]],
    ) -> Optional[dict[str, tuple[Version, dict[str, Any]]]]:
        # Henüz seçilmemiş ilk modülü deterministik (alfabetik) sırayla bul
        pending = sorted(m for m in constraints if m not in chosen)
        if not pending:
            return chosen

        mod_id = pending[0]
        cands, reasons = _candidates_for(
            mod_id,
            constraints[mod_id],
            index,
            locked=locked_map,
            allow_yanked=allow_yanked,
            spectra_version=sp_ver,
            python_version=py_ver,
            platform=plat,
        )
        if not cands:
            failures.append(f"{mod_id} ({', '.join(constraints[mod_id])}): " + ("; ".join(reasons[:4]) or "uygun aday yok"))
            return None

        for ver, info in cands:
            new_chosen = dict(chosen)
            new_chosen[mod_id] = (ver, info)
            new_constraints = {k: list(v) for k, v in constraints.items()}

            # Geçişli bağımlılıkları ekle ve mevcut seçimleri yeniden doğrula
            deps = info.get("requires") or {}
            conflict = False
            for dep_id, dep_rng in sorted(deps.items()):
                new_constraints.setdefault(dep_id, []).append(str(dep_rng))
                if dep_id in new_chosen:
                    dep_ver = new_chosen[dep_id][0]
                    if not Range(str(dep_rng)).satisfies(dep_ver):
                        conflict = True
                        failures.append(f"{mod_id}@{ver} → {dep_id} {dep_rng} çakışması (seçili: {dep_ver})")
                        break
            if conflict:
                continue

            res = backtrack(new_chosen, new_constraints)
            if res is not None:
                return res
        return None

    init_constraints = {k: [v] for k, v in sorted(requirements.items())}
    solved = backtrack({}, init_constraints)
    if solved is None:
        detail = "\n  - ".join(failures[:8]) if failures else "uygun sürüm kombinasyonu yok"
        raise ResolveError(f"modül bağımlılıkları çözülemedi:\n  - {detail}")

    out: dict[str, ResolvedModule] = {}
    for mod_id in sorted(solved):
        ver, info = solved[mod_id]
        out[mod_id] = ResolvedModule(
            id=mod_id,
            version=str(ver),
            url=str(info.get("url") or ""),
            sha256=str(info.get("sha256") or ""),
            tree_sha256=str(info.get("tree_sha256") or ""),
            source=str(info.get("_source") or ""),
            requires=dict(info.get("requires") or {}),
            python_packages=list(info.get("python_packages") or []),
            platforms=list(info.get("platforms") or []),
            yanked=bool(info.get("yanked", False)),
        )
    return out


__all__ = ["ResolveError", "ResolvedModule", "resolve"]
