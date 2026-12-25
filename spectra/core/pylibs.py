"""Harici (derlenmeyen) saf-Python paketleri: çalışma anında `sys.path`'e eklenir ve yeniden DERLEMEDEN güncellenir.

Neden: yt-dlp gibi büyük ve sık güncellenen kütüphaneleri Nuitka ile C'ye çevirmek hem bellek patlatır (OOM) hem de her güncellemede
yeniden paketleme gerektirir. Burada paket derlemeye hiç girmez; zip/wheel olarak yanda taşınır ve zipimport ile yüklenir.

Dizinler (öncelik sırası):  <kullanıcı veri dizini>/pylibs  →  <çalıştırılabilirin yanı>/pylibs
Her paket için bir arşiv (`<modül>.zip` ya da `<modül>-<sürüm>.whl`) + `<modül>.json` yan dosyası {name, module, version, file}.
Aynı modül iki yerde varsa SÜRÜMÜ YÜKSEK olan kazanır (eşitse kullanıcı dizini).
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from .config import platform_data_dir
from .vfs import app_dir

MAX_WHEEL = 200 * 2**20


class PackageError(Exception):
    pass


def module_name(name: str) -> str:
    return re.sub(r"[-.]+", "_", name).lower()


def ver_key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")) or (0,)


def _entries(d: Path, origin: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not d.is_dir(): return out
    for meta in sorted(d.glob("*.json")):
        try: m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError): continue
        arc = d / str(m.get("file", ""))
        if m.get("module") and arc.is_file():
            if m["module"] in out and ver_key(out[m["module"]]["version"]) >= ver_key(m.get("version", "")): continue
            out[m["module"]] = {**m, "path": str(arc), "origin": origin}
    return out


def user_dir(app_id: str) -> Path:
    return platform_data_dir(app_id) / "pylibs"


def bundled_dir() -> Path:
    return app_dir() / "pylibs"


def choose(app_id: str, user: bool = True) -> dict[str, dict]:
    """Her modül için kazanan kayıt: sürümü yüksek olan (eşitse kullanıcı dizini)."""
    bundled = _entries(bundled_dir(), "bundled")
    users = _entries(user_dir(app_id), "user") if user else {}
    chosen: dict[str, dict] = {}
    for mod in {*bundled, *users}:
        b, u = bundled.get(mod), users.get(mod)
        chosen[mod] = u if (u and (not b or ver_key(u["version"]) >= ver_key(b["version"]))) else b
    return chosen


def activate(app_id: str, user: bool = True) -> dict[str, dict]:
    """Paketleri `sys.path` başına ekler. Derlenmiş uygulamada backend import edilmeden ÖNCE çağrılır (giriş betiği)."""
    chosen = choose(app_id, user)
    for e in chosen.values():
        if e["path"] not in sys.path: sys.path.insert(0, e["path"])
    if chosen: importlib.invalidate_caches()
    return chosen


class Packages:
    """`app.packages` — bildirilen (packages.external) harici paketleri listeler, kontrol eder, günceller."""

    def __init__(self, app):
        self.app = app

    # -- yapılandırma
    def declared(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for it in self.app.config.get("packages.external") or []:
            e = {"name": it} if isinstance(it, str) else dict(it)
            e["module"] = e.get("module") or module_name(e["name"]); e["spec"] = e.get("spec") or e["name"]
            out[e["name"].lower()] = e
        return out

    def _decl(self, name: str) -> dict:
        d = self.declared().get(name.lower())
        if d is None:
            raise PackageError(f"'{name}' packages.external içinde bildirilmemiş (güvenlik: yalnız bildirilen paketler güncellenebilir)")
        return d

    def _user_dir(self) -> Path:
        return user_dir(self.app.config.get("app.id"))

    # -- durum
    def list(self) -> list[dict]:
        found = choose(self.app.config.get("app.id"), bool(self.app.config.get("packages.user_dir")))
        out = []
        for d in self.declared().values():
            e = found.get(d["module"])
            out.append({"name": d["name"], "module": d["module"], "version": e["version"] if e else None,
                        "source": e["origin"] if e else ("venv" if self._importable(d["module"]) else None), "loaded": d["module"] in sys.modules})
        return out

    @staticmethod
    def _importable(mod: str) -> bool:
        import importlib.util
        try: return importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError): return False

    def installed_version(self, name: str) -> Optional[str]:
        d = self._decl(name)
        best = choose(self.app.config.get("app.id"), bool(self.app.config.get("packages.user_dir"))).get(d["module"])
        if best: return best["version"]
        try:
            from importlib.metadata import version
            return version(d["name"])
        except Exception:
            return None

    # -- PyPI
    @staticmethod
    def _index() -> str:
        return os.environ.get("FW_PYPI_URL", "https://pypi.org/pypi").rstrip("/")

    def _fetch_json(self, url: str) -> dict:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "spectra", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise PackageError(f"PyPI yanıtı {e.code}: {url}") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise PackageError(f"PyPI'ye ulaşılamadı ({e})") from e

    def check(self, name: str) -> dict:
        d = self._decl(name)
        meta = self._fetch_json(f"{self._index()}/{d['name']}/json")
        latest, cur = meta["info"]["version"], self.installed_version(name)
        return {"name": d["name"], "installed": cur, "latest": latest, "update_available": bool(cur is None or ver_key(latest) > ver_key(cur))}

    def update(self, name: str, version: Optional[str] = None) -> dict:
        """PyPI'den saf-Python wheel indirir (sha256 doğrulamalı), kullanıcı dizinine yazar. Paket zaten import edildiyse etkisi
        uygulama yeniden başlatılınca görülür (`restart_required`)."""
        d = self._decl(name)
        url = f"{self._index()}/{d['name']}/{version}/json" if version else f"{self._index()}/{d['name']}/json"
        meta = self._fetch_json(url); ver = meta["info"]["version"]
        wheels = [u for u in meta.get("urls", []) if u.get("packagetype") == "bdist_wheel" and u["filename"].endswith("-none-any.whl")]
        if not wheels:
            raise PackageError(f"{d['name']} {ver}: saf-Python (none-any) wheel yok → bu paket yeniden derlenmeden güncellenemez")
        w = wheels[0]; host = urlsplit(w["url"]).hostname
        if host not in {urlsplit(self._index()).hostname, "files.pythonhosted.org"}:
            raise PackageError(f"izin verilmeyen indirme sunucusu: {host}")
        if w.get("size", 0) > MAX_WHEEL: raise PackageError("wheel çok büyük")
        ud = self._user_dir(); ud.mkdir(parents=True, exist_ok=True)
        tmp = ud / f".tmp-{secrets.token_hex(4)}"; h = hashlib.sha256(); n = 0
        try:
            req = urllib.request.Request(w["url"], headers={"User-Agent": "spectra"})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                for ch in iter(lambda: r.read(1 << 20), b""):
                    n += len(ch)
                    if n > MAX_WHEEL: raise PackageError("wheel çok büyük")
                    h.update(ch); f.write(ch)
            want = (w.get("digests") or {}).get("sha256")
            if not want or h.hexdigest() != want: raise PackageError("sha256 doğrulaması başarısız (indirme bozuk ya da değiştirilmiş)")
            fname = f"{d['module']}-{ver}.whl"; os.replace(tmp, ud / fname)
        except PackageError:
            raise
        except (urllib.error.URLError, OSError) as e:
            raise PackageError(f"indirme başarısız ({e})") from e
        finally:
            if tmp.exists(): tmp.unlink()
        prev = self.installed_version(name)
        for old in ud.glob(f"{d['module']}-*.whl"):
            if old.name != fname: old.unlink(missing_ok=True)
        (ud / f"{d['module']}.json").write_text(json.dumps({"name": d["name"], "module": d["module"], "version": ver, "file": fname}), encoding="utf-8")
        loaded = d["module"] in sys.modules
        if not loaded:
            p = str(ud / fname)
            if p not in sys.path: sys.path.insert(0, p)
            importlib.invalidate_caches()
        return {"name": d["name"], "module": d["module"], "version": ver, "previous": prev, "restart_required": loaded, "path": str(ud / fname)}
