from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from .schema import SCHEMA, defaults_from, format_issue, validate   # noqa: E402

# Varsayılanlar şemadan türetilir (tek doğruluk kaynağı: schema.py)
DEFAULTS: dict[str, Any] = defaults_from(SCHEMA)


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Config:
    def __init__(self, data: dict | None = None):
        self.raw = data or {}
        self.data = deep_merge(DEFAULTS, self.raw)

    @classmethod
    def load(cls, path: Path) -> "Config":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {})

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur: return default
            cur = cur[part]
        return cur

    def __getitem__(self, k: str) -> Any: return self.data[k]

    def issues(self, user: dict | None = None):
        """Şemaya göre sorunlar: bilinmeyen anahtar, yanlış tip, geçersiz değer (hiçbiri çalışmayı durdurmaz; uyarı olarak basılır)."""
        return validate(user if user is not None else self.raw, SCHEMA)

    def unknown_keys(self, user: dict | None = None) -> list[tuple[str, str | None]]:
        """Yalnız TANIMSIZ anahtarlar → [("build.nuitka_flgs", "build.nuitka_flags")]. (Eskiden sessizce yok sayılıyordu.)"""
        return [(i.path, i.hint) for i in self.issues(user) if i.kind == "unknown"]

    def warn(self, tag: str = "config", log=print) -> int:
        n = 0
        for i in self.issues(): log(format_issue(i, tag)); n += 1
        return n


CONFIG_FILENAME = "spectra.config.json"


def find_config_file(root: Path) -> Path:
    """`root` altındaki proje config dosyasının yolu (`Config.load` eksik dosyada {} döner, çağıran taraf "yok"
    durumunu kendi ele alır)."""
    return root / CONFIG_FILENAME


_MODES = ("embedded", "copy", "package")
_ALIAS = re.compile(r"^[A-Za-z0-9_-]+$")


def resource_entries(cfg: "Config") -> list[dict]:
    """`resources` bir dict (eski biçim: tek, gömülü dizin) ya da liste olabilir:
    [{"dir": "resources/media", "mode": "package", "alias": "bundle", "target": "app|user", "codegen": true}].
    Alias, `res://` şeması altında bir ÖNEK olur (`res://bundle/x.mp4`); "res" takma adı kök (önek yok) demektir."""
    raw = cfg.get("resources")
    items = raw if isinstance(raw, list) else [raw if isinstance(raw, dict) else {}]
    out, seen = [], set()
    for it in items:
        mode = it.get("mode", "embedded")
        if mode not in _MODES: raise ValueError(f"resources: geçersiz mode {mode!r} (embedded|copy|package)")
        d = str(it.get("dir") or "resources")
        alias = it.get("alias") or ("res" if mode == "embedded" and "res" not in seen else Path(d).name)
        if not _ALIAS.match(alias): raise ValueError(f"resources: geçersiz alias {alias!r}")
        if alias in seen: raise ValueError(f"resources: alias {alias!r} birden fazla kez tanımlı")
        seen.add(alias)
        if it.get("target", "app") not in ("app", "user"): raise ValueError("resources: target 'app' veya 'user' olmalı")
        out.append({"dir": d, "mode": mode, "alias": alias, "prefix": "" if alias == "res" else alias,
                    "target": it.get("target", "app"), "codegen": bool(it.get("codegen", True))})
    return out


def platform_data_dir(app_id: str) -> Path:
    if sys.platform == "win32": base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin": base = Path.home() / "Library" / "Application Support"
    else: base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / app_id
