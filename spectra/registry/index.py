"""Çoklu modül deposu indeksi: ilk kaynak kazanır (dependency confusion koruması) + çevrimdışı önbellek."""
from __future__ import annotations

import hashlib
import json
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from ..core.tools import spectra_home
from ..dist import feed

INDEX_SCHEMA = 1


class RegistryError(RuntimeError):
    """Modül deposu erişim, şema veya doğrulama hatası."""


def _index_url(base: str) -> str:
    b = base.strip()
    if b.endswith(".json"):
        return b
    return b.rstrip("/") + "/index.json"


def _resolve_asset_url(base_index_url: str, raw_url: str) -> str:
    if urllib.parse.urlparse(raw_url).scheme:
        return raw_url
    return urllib.parse.urljoin(base_index_url, raw_url)


def _validate_index(data: Any, url: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise RegistryError(f"depo indeksi nesne (dict) olmalı: {url}")
    sv = data.get("schema_version", 1)
    if not isinstance(sv, int) or isinstance(sv, bool) or sv > INDEX_SCHEMA or sv < 1:
        raise RegistryError(
            f"desteklenmeyen depo indeks şeması (schema_version={sv!r}, desteklenen <= {INDEX_SCHEMA}): {url}"
        )
    mods = data.get("modules")
    if not isinstance(mods, dict):
        raise RegistryError(f"depo indeksinde 'modules' nesnesi yok: {url}")
    return data


class MultiIndex:
    """Sıralı kaynak listesini birleştirir.

    Güvenlik kuralı (D-007): Bir modül kimliği **yalnız onu içeren İLK kaynaktan** gelir;
    sonraki kaynaklarda aynı kimlik olsa bile yok sayılır (dependency confusion önlemi).
    """

    def __init__(self, sources: list[str], *, home: Optional[Path] = None):
        self.sources = [s.strip() for s in sources if isinstance(s, str) and s.strip()]
        self._home = home
        self._modules: dict[str, dict[str, Any]] = {}
        self._owners: dict[str, str] = {}
        self._loaded = False

    def _cache_file(self, url: str) -> Path:
        base = self._home if self._home is not None else spectra_home()
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
        return base / "registry-cache" / f"{key}.json"

    def _fetch_one(self, base_url: str) -> tuple[str, dict[str, Any]]:
        url = _index_url(base_url)
        cfile = self._cache_file(url)
        try:
            data = feed.get_json(url)
            validated = _validate_index(data, url)
            try:
                cfile.parent.mkdir(parents=True, exist_ok=True)
                cfile.write_text(json.dumps(validated, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return url, validated
        except RegistryError:
            raise
        except Exception as exc:
            if cfile.is_file():
                try:
                    cached = json.loads(cfile.read_text(encoding="utf-8"))
                    return url, _validate_index(cached, url)
                except Exception:
                    pass
            raise RegistryError(f"depo indeksi alınamadı ({url}): {exc}") from exc

    def load(self) -> "MultiIndex":
        if self._loaded:
            return self
        self._modules = {}
        self._owners = {}
        for src in self.sources:
            url, idx = self._fetch_one(src)
            for mod_id, entry in idx["modules"].items():
                if mod_id in self._modules:
                    # İLK KAYNAK KAZANIR: sonraki kaynak aynı modül kimliğini ezemez
                    continue
                if not isinstance(entry, dict):
                    continue
                vers_raw = entry.get("versions") or {}
                vers_norm: dict[str, dict[str, Any]] = {}
                for vstr, vinfo in vers_raw.items():
                    if not isinstance(vinfo, dict):
                        continue
                    rec = dict(vinfo)
                    if "url" in rec and isinstance(rec["url"], str):
                        rec["url"] = _resolve_asset_url(url, rec["url"])
                    rec["_source"] = src
                    vers_norm[vstr] = rec
                self._modules[mod_id] = {
                    "id": mod_id,
                    "description": str(entry.get("description") or ""),
                    "source": src,
                    "versions": vers_norm,
                }
                self._owners[mod_id] = src
        self._loaded = True
        return self

    def get_module(self, mod_id: str) -> Optional[dict[str, Any]]:
        self.load()
        return self._modules.get(mod_id)

    def source_of(self, mod_id: str) -> Optional[str]:
        self.load()
        return self._owners.get(mod_id)

    def all_modules(self) -> dict[str, dict[str, Any]]:
        self.load()
        return dict(self._modules)


__all__ = ["INDEX_SCHEMA", "RegistryError", "MultiIndex"]
