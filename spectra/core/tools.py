"""Araç bulucu: çekirdek↔DevKit sözleşmesi (çalışma anında keşif + uyumluluk denetimi).

Çekirdek DevKit paketlerini doğrudan import etmez; bu modül üzerinden bulur, yanındaki
`tool.json` manifest'ini okur, `requires_spectra` ve `probe_protocol` uyumluluğunu doğrular.
Uyumsuz araç yüklenmez ve `sys.modules`/`sys.path` kirletilmez.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Optional

KNOWN_TOOLS: dict[str, str] = {
    "prism": "spectra_prism",
}


class ToolError(RuntimeError):
    """Araç yükleme/uyumluluk temel hatası."""


class ToolMissing(ToolError):
    """İstenen araç kurulu veya görünür değil."""


class ToolIncompatible(ToolError):
    """Araç bulundu ancak çekirdek sürümü veya probe protokolü ile uyumsuz."""


def spectra_home() -> Path:
    """Kullanıcı Spectra kök dizini (tek doğruluk kaynağı).

    Öncelik: `SPECTRA_HOME` → Windows `%LOCALAPPDATA%\\Spectra` → `~/.spectra`.
    """
    env = os.environ.get("SPECTRA_HOME", "").strip()
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        if base:
            return Path(base) / "Spectra"
        return Path.home() / "AppData" / "Local" / "Spectra"
    return Path.home() / ".spectra"


def _resolve_link(link_path: Path) -> Optional[Path]:
    """`tools/<ad>/link` dosyası (metin yol) veya dizin/sembolik bağ olabilir."""
    if not link_path.exists() and not link_path.is_symlink():
        return None
    if link_path.is_dir():
        return link_path.resolve()
    try:
        target = link_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(target).expanduser() if target else None


def resolve_tool_root(name: str, *, home: Optional[Path] = None) -> Optional[Path]:
    """Araç kök dizinini çözümle:
    1. `SPECTRA_TOOL_<AD>` ortam değişkeni
    2. `<home>/tools/<ad>/link` (yerel geliştirme bağı — `current`'tan öncelikli)
    3. `<home>/tools/<ad>/current`
    4. None → pip ile kurulu paket aranır.
    """
    env_key = f"SPECTRA_TOOL_{name.upper().replace('-', '_')}"
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return Path(env_val).expanduser()

    base = (home if home is not None else spectra_home()) / "tools" / name
    linked = _resolve_link(base / "link")
    if linked is not None:
        return linked

    current = _resolve_link(base / "current")
    if current is not None:
        return current

    return None


def read_manifest_beside(mod: ModuleType) -> dict[str, Any]:
    """Yüklenen paket modülünün yanındaki `tool.json` manifest'ini okur."""
    candidates: list[Path] = []
    mod_file = getattr(mod, "__file__", None)
    if mod_file:
        pkg_dir = Path(mod_file).resolve().parent
        candidates.append(pkg_dir / "tool.json")
        candidates.append(pkg_dir.parent / "tool.json")
    for p in getattr(mod, "__path__", []) or []:
        pd = Path(p).resolve()
        if pd / "tool.json" not in candidates:
            candidates.append(pd / "tool.json")
        if pd.parent / "tool.json" not in candidates:
            candidates.append(pd.parent / "tool.json")

    for cand in candidates:
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ToolIncompatible(f"bozuk tool.json ({cand}): {exc}") from exc
            if not isinstance(data, dict):
                raise ToolIncompatible(f"tool.json nesne (dict) olmalı: {cand}")
            return data

    raise ToolIncompatible(f"'{mod.__name__}' yanında tool.json bulunamadı")


def check_compat(
    manifest: dict[str, Any],
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> tuple[bool, str]:
    """Manifest'in mevcut çekirdek sürümü ve probe protokolü ile uyumluluğunu denetler."""
    if not isinstance(manifest, dict):
        return False, "manifest nesne (dict) değil"

    # Lazy import: çekirdek açılışında semver yüklenmez
    from .semver import Range, SemVerError, Version

    if spectra_version is None:
        from .. import __version__ as _ver
        spectra_version = _ver
    if protocol is None:
        from .probe import PROTOCOL_VERSION as _proto
        protocol = _proto

    for key in ("name", "version", "requires_spectra", "probe_protocol"):
        if key not in manifest or manifest[key] in (None, ""):
            return False, f"manifest alanı eksik: '{key}'"

    try:
        Version.parse(str(manifest["version"]))
    except SemVerError as exc:
        return False, f"geçersiz araç sürümü: {exc}"

    try:
        req = Range(str(manifest["requires_spectra"]))
        cur_ver = Version.parse(str(spectra_version))
    except SemVerError as exc:
        return False, f"geçersiz sürüm aralığı/sürüm: {exc}"

    if not req.satisfies(cur_ver):
        return (
            False,
            f"requires_spectra={manifest['requires_spectra']!r} mevcut Spectra {spectra_version} ile uyumsuz",
        )

    proto_spec = manifest["probe_protocol"]
    if not isinstance(proto_spec, dict):
        return False, "probe_protocol nesne (dict) olmalı"
    p_min = proto_spec.get("min")
    p_max = proto_spec.get("max")
    if (
        not isinstance(p_min, int)
        or isinstance(p_min, bool)
        or not isinstance(p_max, int)
        or isinstance(p_max, bool)
        or p_min > p_max
    ):
        return False, f"geçersiz probe_protocol aralığı: {proto_spec!r}"
    if not (p_min <= protocol <= p_max):
        return (
            False,
            f"probe_protocol [{p_min}, {p_max}] mevcut protokol v{protocol} ile uyumsuz",
        )

    return True, ""


def _rollback(prev_modules: set[str], prev_path: list[str]) -> None:
    for key in list(sys.modules.keys()):
        if key not in prev_modules:
            sys.modules.pop(key, None)
    sys.path[:] = prev_path
    importlib.invalidate_caches()


def load(
    name: str,
    *,
    home: Optional[Path] = None,
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> ModuleType:
    """Verilen aracı bulur, manifest uyumluluğunu doğrular ve modülü döner.

    Kurulu değilse `ToolMissing`, uyumsuzsa `ToolIncompatible` fırlatır (sızıntı olmadan).
    """
    pkg = KNOWN_TOOLS.get(name, name)
    root = resolve_tool_root(name, home=home)

    prev_modules = set(sys.modules.keys())
    prev_path = list(sys.path)
    added_root = False

    try:
        if root is not None:
            if not root.is_dir():
                raise ToolMissing(
                    f"Araç '{name}' yolu bulunamadı: {root}. Kurmak için: spectra devkit install"
                )
            # Kök değiştiyse eski modülü önbellekten temizle
            for k in list(sys.modules.keys()):
                if k == pkg or k.startswith(pkg + "."):
                    sys.modules.pop(k, None)
            sys.path.insert(0, str(root))
            added_root = True
            importlib.invalidate_caches()

        try:
            mod = importlib.import_module(pkg)
        except ModuleNotFoundError as exc:
            if exc.name == pkg or (exc.name and pkg.startswith(exc.name + ".")):
                raise ToolMissing(
                    f"Araç '{name}' ({pkg}) kurulu değil. Kurmak için: spectra devkit install"
                ) from exc
            raise

        manifest = read_manifest_beside(mod)
        ok, reason = check_compat(
            manifest,
            spectra_version=spectra_version,
            protocol=protocol,
        )
        if not ok:
            raise ToolIncompatible(f"Araç '{name}' uyumsuz: {reason}")
        return mod
    except Exception:
        if added_root or pkg not in prev_modules:
            _rollback(prev_modules, prev_path)
        raise


def load_submodule(
    name: str,
    sub: str,
    *,
    home: Optional[Path] = None,
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> ModuleType:
    """Önce aracı `load()` ile doğrular, ardından `<paket>.<sub>` alt modülünü import eder.

    `__init__.py` alt modülü import etmese bile güvenle çalışır.
    """
    mod = load(name, home=home, spectra_version=spectra_version, protocol=protocol)
    return importlib.import_module(f"{mod.__name__}.{sub}")


__all__ = [
    "KNOWN_TOOLS",
    "ToolError",
    "ToolMissing",
    "ToolIncompatible",
    "spectra_home",
    "resolve_tool_root",
    "read_manifest_beside",
    "check_compat",
    "load",
    "load_submodule",
]
