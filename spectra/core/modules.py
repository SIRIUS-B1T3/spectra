"""Modüller: derleyiciden BAĞIMSIZ, güncellenebilir yetenek paketleri (ör. `system`: diyaloglar, pano, dosya açma).

Bir modül = `module.json` + Python kaynağı. İkilide yerleşik bir sürüm bulunur (`spectra.modules.<id>`); aynı kimlikli DAHA YÜKSEK sürümlü bir dizin
şu yerlerde varsa o yüklenir (yeniden derleme/paketleme gerekmez):
    <kullanıcı veri dizini>/modules/<id>/   (en öncelikli)   ·   <proje>/modules/<id>/ (yalnız dev)   ·   modules.external_dirs
    <çalıştırılabilirin yanı>/modules/<id>/
Dış modül yüklenirken hata verirse sıradaki aday (sonunda yerleşik sürüm) denenir: bozuk bir güncelleme uygulamayı bozmaz.
Güvenlik notu: dış modüller uygulamayla aynı yetkide Python kodu çalıştırır; istemiyorsanız `modules.allow_external: false`.

Komutlar `<id>.<ad>` adıyla kaydedilir (eklentilerin `plugin:<id>:<ad>` adlarından ayrıdır).
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from .integrity import tree_sha256
from .pylibs import ver_key
from .vfs import app_dir

BUILTIN = ("system",)
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_PRIORITY = {"user": 0, "project": 1, "registry": 2, "extra": 3, "app": 4, "builtin": 5}


@dataclass
class Candidate:
    id: str
    version: str
    source: str                  # user | project | extra | app | builtin
    path: Optional[Path] = None
    entry: str = "__init__.py"
    spectra_min: str = "0"


class ModuleAPI:
    """Modüle verilen yüzey: kendi `<id>.` ad alanında komut/olay kaydeder."""
    def __init__(self, mgr: "ModuleManager", cand: Candidate):
        self._mgr, self.app, self.id, self.version = mgr, mgr.app, cand.id, cand.version

    def bind(self, fn: Optional[Callable] = None, *, name: Optional[str] = None):
        def deco(f):
            n = name or f.__name__
            if not re.match(r"^[A-Za-z0-9_]+$", n): raise ValueError(f"modül komut adı geçersiz: {n!r}")
            self.app.router.add(f"{self.id}.{n}", f)
            return f
        return deco(fn) if fn else deco

    def on(self, event: str): return self.app.on(f"{self.id}:{event}")
    def emit(self, event: str, payload: Any = None) -> None: self.app.emit(f"{self.id}:{event}", payload)
    def log(self, *a) -> None: self.app.log(f"[module:{self.id}]", *a)


class ModuleManager:
    def __init__(self, app):
        self.app = app
        self.loaded: dict[str, Any] = {}          # id -> modül nesnesi
        self.info: dict[str, Candidate] = {}      # id -> yüklenen aday
        self.errors: dict[str, list[str]] = {}

    def __getitem__(self, id_: str) -> Any: return self.loaded[id_]
    def get(self, id_: str) -> Any: return self.loaded.get(id_)

    def search_dirs(self) -> list[tuple[str, Path]]:
        cfg = self.app.config
        if not cfg.get("modules.allow_external"): return []
        dirs = [("user", self.app.data_dir / "modules")]
        if self.app.dev: dirs.append(("project", self.app.root / "modules"))
        for d in cfg.get("modules.external_dirs") or []:
            p = Path(d); dirs.append(("extra", p if p.is_absolute() else self.app.root / p))
        dirs.append(("app", app_dir() / "modules"))
        return dirs

    def _read_candidate(self, d: Path, source: str) -> Optional[Candidate]:
        try:
            m = json.loads((d / "module.json").read_text(encoding="utf-8"))
            if not _ID.match(str(m.get("id", ""))): raise ValueError("geçersiz id")
            entry = m.get("entry") or ("__init__.py" if (d / "__init__.py").exists() else "main.py")
            if not (d / entry).is_file(): raise FileNotFoundError(entry)
            min_v = m.get("spectra_min", "0")
            return Candidate(m["id"], str(m.get("version", "0")), source, d, entry, str(min_v))
        except Exception as e:
            self.errors.setdefault(d.name, []).append(f"module.json: {e}"); self.app.log(f"modül '{d.name}' ({source}) atlandı: {e}")
            return None

    def _registry_dirs(self) -> list[Path]:
        """Geliştirme modunda `spectra.json` + `spectra.lock` (ve overrides) üzerinden önbellekteki modülleri bulur."""
        if not self.app.dev or not self.app.config.get("modules.allow_external"):
            return []
        root = self.app.root
        if not (root / "spectra.json").is_file():
            return []
        out: list[Path] = []
        try:
            manifest = json.loads((root / "spectra.json").read_text(encoding="utf-8"))
        except Exception:
            return []
        overrides = manifest.get("overrides") or {}
        for ov_id, ov_rel in overrides.items():
            p = (root / str(ov_rel)).resolve()
            if (p / "module.json").is_file():
                out.append(p)
        lock_path = root / "spectra.lock"
        if not lock_path.is_file():
            return out
        try:
            lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
        except Exception:
            return out
        from .tools import spectra_home
        cache_root = spectra_home() / "modules-cache"
        for mod_id, entry in sorted((lock_data.get("modules") or {}).items()):
            if mod_id in overrides or not isinstance(entry, dict):
                continue
            ver = str(entry.get("version") or "")
            p = cache_root / mod_id / ver
            if not (p / "module.json").is_file():
                continue
            expected = str(entry.get("tree_sha256") or "").lower()
            if expected and tree_sha256(p) != expected:
                self.app.log(f"modül '{mod_id}' (registry önbellek) özet uyuşmazlığı — atlandı")
                continue
            out.append(p)
        return out

    def _embedded_lock(self) -> Optional[dict[str, Any]]:
        try:
            if self.app.vfs is not None:
                raw = self.app.vfs.read("app", "modules.lock.json")
                data = json.loads(raw.decode("utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        p = app_dir() / "modules.lock.json"
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return None

    def _verify_app_candidate(self, c: Candidate) -> tuple[bool, str]:
        mode = str(self.app.config.get("modules.verify") or "lock-only")
        if mode == "off":
            return True, ""
        lock = self._embedded_lock()
        if lock is None:
            if mode == "strict":
                return False, "modules.lock.json yok (modules.verify=strict)"
            return True, ""
        entry = lock.get(c.id)
        if not isinstance(entry, dict) or not entry.get("tree_sha256"):
            return False, f"'{c.id}' gömülü modules.lock.json içinde kayıtlı değil"
        expected = str(entry["tree_sha256"]).lower()
        actual = tree_sha256(c.path) if c.path is not None else ""
        if actual != expected:
            return False, f"ağaç SHA-256 uyuşmazlığı (beklenen={expected[:12]}…, gerçek={actual[:12]}…)"
        return True, ""

    def candidates(self) -> dict[str, list[Candidate]]:
        out: dict[str, list[Candidate]] = {}
        for id_ in BUILTIN:
            try: ver = importlib.import_module(f"spectra.modules.{id_}").__version__
            except Exception: self.errors.setdefault(id_, []).append("yerleşik modül içe aktarılamadı\n" + traceback.format_exc(limit=2)); continue
            out.setdefault(id_, []).append(Candidate(id_, ver, "builtin"))
        for source, base in self.search_dirs():
            if not base.is_dir(): continue
            for d in sorted(p for p in base.iterdir() if (p / "module.json").is_file()):
                c = self._read_candidate(d, source)
                if c is not None: out.setdefault(c.id, []).append(c)
        for d in self._registry_dirs():
            c = self._read_candidate(d, "registry")
            if c is not None: out.setdefault(c.id, []).append(c)
        return out

    def load_all(self) -> None:
        from .. import __version__
        disabled = set(self.app.config.get("modules.disabled") or [])
        for id_, cands in self.candidates().items():
            if id_ in disabled: continue
            for c in sorted(cands, key=lambda c: (tuple(-x for x in ver_key(c.version)), _PRIORITY[c.source])):
                if ver_key(c.spectra_min) > ver_key(__version__):
                    self.errors.setdefault(id_, []).append(f"{c.source} {c.version}: spectra >= {c.spectra_min} ister"); continue
                if c.source == "app":
                    ok, why = self._verify_app_candidate(c)
                    if not ok:
                        self.errors.setdefault(id_, []).append(f"app {c.version}: REDDEDİLDİ ({why})")
                        self.app.log(f"modül '{id_}' (app) REDDEDİLDİ: {why}")
                        continue
                try:
                    mod = self._import(c); mod.register(ModuleAPI(self, c))
                except Exception:
                    tb = traceback.format_exc(limit=3)
                    self.errors.setdefault(id_, []).append(f"{c.source} {c.version}:\n{tb}")
                    self.app.log(f"modül '{id_}' {c.source} {c.version} yüklenemedi → sıradaki aday denenecek\n{tb}")
                    self._unregister(id_); continue
                self.loaded[id_], self.info[id_] = mod, c
                break

    def _unregister(self, id_: str) -> None:                       # yarım kalan kayıtları temizle (aday değişirken çakışma olmasın)
        for k in [k for k in self.app.router.commands if k.startswith(f"{id_}.")]: del self.app.router.commands[k]

    @staticmethod
    def _import(c: Candidate):
        if c.source == "builtin": return importlib.import_module(f"spectra.modules.{c.id}")
        name = f"fwmod_{c.id}"
        for k in [k for k in sys.modules if k == name or k.startswith(name + ".")]: del sys.modules[k]
        spec = importlib.util.spec_from_file_location(name, c.path / c.entry, submodule_search_locations=[str(c.path)])
        mod = importlib.util.module_from_spec(spec); sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    def describe(self) -> list[dict]:
        return [{"id": i, "version": c.version, "source": c.source, "path": str(c.path) if c.path else None} for i, c in self.info.items()]
