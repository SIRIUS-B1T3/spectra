"""Eklenti motoru: namespace izolasyonlu RPC + dinamik ESM UI yükleme.

Uyarı (dürüst sınır): Eklentiler aynı Python sürecinde çalışır. Namespace izolasyonu
*yanlışlıkla çakışmayı* ve API yüzeyini sınırlar; kötü niyetli koda karşı güvenlik sınırı DEĞİLDİR.
`permissions` bildirimleri bu sürümde yalnızca bildirimseldir.
"""
from __future__ import annotations

import json
import re
import sys
import traceback
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")


@dataclass
class PluginManifest:
    id: str
    name: str = ""
    version: str = "0.0.0"
    main: Optional[str] = "main.py"
    ui: Optional[str] = None
    slots: list = field(default_factory=list)
    permissions: list = field(default_factory=list)

    @classmethod
    def parse(cls, raw: dict) -> "PluginManifest":
        if not _NAME.match(str(raw.get("id", ""))): raise ValueError("plugin.json: geçersiz 'id'")
        known = {k: raw[k] for k in ("id", "name", "version", "main", "ui", "slots", "permissions") if k in raw}
        return cls(**known)


class PluginAPI:
    """Eklentiye verilen SINIRLI yüzey: yalnızca kendi namespace'inde komut/olay kaydedebilir."""
    def __init__(self, mgr: "PluginManager", m: PluginManifest):
        self._mgr, self.manifest, self.id = mgr, m, m.id
        self.logger = lambda *a: print(f"[plugin:{m.id}]", *a, file=sys.stderr)

    def bind(self, fn: Callable | None = None, *, name: str | None = None):
        def deco(f):
            n = name or f.__name__
            if not _NAME.match(n): raise ValueError(f"plugin komut adı geçersiz: {n!r}")
            self._mgr.app.router.add(f"plugin:{self.id}:{n}", f)
            return f
        return deco(fn) if fn else deco

    def on(self, event: str):
        return self._mgr.app.on(f"plugin:{self.id}:{event}")

    def emit(self, event: str, payload: Any = None) -> None:
        self._mgr.app.emit(f"plugin:{self.id}:{event}", payload)

    def read_asset(self, path: str) -> bytes:
        return self._mgr.app.vfs.read("app", f"plugins/{self.id}/{path}")

    @property
    def data_dir(self) -> Path:
        p = self._mgr.app.data_dir / "plugins" / self.id; p.mkdir(parents=True, exist_ok=True); return p

    def has_permission(self, perm: str) -> bool: return perm in self.manifest.permissions


class PluginManager:
    def __init__(self, app):
        self.app = app
        self.plugins: dict[str, PluginManifest] = {}
        self.errors: dict[str, str] = {}

    def discover(self) -> list[PluginManifest]:
        vfs, found = self.app.vfs, []
        enabled, disabled = self.app.config.get("plugins.enabled"), set(self.app.config.get("plugins.disabled", []))
        for name in vfs.listing("app"):
            m = re.match(r"^plugins/([^/]+)/plugin\.json$", name)
            if not m: continue
            try:
                man = PluginManifest.parse(json.loads(vfs.read("app", name)))
                if man.id != m.group(1): raise ValueError(f"id '{man.id}' dizin adıyla ('{m.group(1)}') eşleşmiyor")
            except Exception as e:
                self.errors[m.group(1)] = f"manifest: {e}"; self.app.log(f"plugin {m.group(1)}: {e}"); continue
            if man.id in disabled or (isinstance(enabled, list) and man.id not in enabled): continue
            found.append(man)
        return found

    def load_all(self) -> None:
        for man in self.discover():
            try:
                self._load(man); self.plugins[man.id] = man
            except Exception:
                self.errors[man.id] = traceback.format_exc()
                self.app.log(f"plugin '{man.id}' yüklenemedi:\n{self.errors[man.id]}")
                self.app.dev_error(f"Plugin load failed: {man.id}", traceback.format_exc(limit=3))

    def _load(self, man: PluginManifest) -> None:
        if not man.main: return
        rel = f"plugins/{man.id}/{man.main}"
        src = self.app.vfs.read("app", rel).decode("utf-8")
        disk = self.app.root / self.app.config.get("plugins.dir") / man.id / man.main
        mod = types.ModuleType(f"fw_plugin_{man.id.replace('-', '_').replace('.', '_')}")
        mod.__file__ = str(disk) if disk.exists() else f"vfs://{rel}"
        exec(compile(src, mod.__file__, "exec"), mod.__dict__)            # bellekten: diske çıkarılmaz
        reg = getattr(mod, "register", None)
        if not callable(reg): raise RuntimeError(f"{rel}: 'register(api)' fonksiyonu yok")
        reg(PluginAPI(self, man))

    def info(self) -> list[dict]:
        out = []
        for m in self.plugins.values():
            out.append({"id": m.id, "name": m.name or m.id, "version": m.version, "slots": m.slots,
                        "ui_url": self.app.driver_url("app", f"plugins/{m.id}/{m.ui}") if m.ui else None})
        return out
