"""Kullanıcı Spectra kökü, yapılandırması ve besleme (feed) URL çözümlemesi."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from ..core.tools import spectra_home
from . import official


class NotConfigured(RuntimeError):
    """Resmî GitHub sahibi (owner) veya besleme URL'si yapılandırılmamış."""


def user_config_path(*, home: Optional[Path] = None) -> Path:
    base = home if home is not None else spectra_home()
    return base / "config.json"


def load_user_config(*, home: Optional[Path] = None) -> dict[str, Any]:
    """Kullanıcı `config.json` dosyasını okur; eksik/bozuk/dict-dışı ise `{}` döner."""
    path = user_config_path(home=home)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_user_config(cfg: dict[str, Any], *, home: Optional[Path] = None) -> Path:
    """Kullanıcı `config.json` dosyasını aynı dizinde geçici dosya üzerinden atomik yazar."""
    path = user_config_path(home=home)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path


def owner(*, home: Optional[Path] = None) -> str:
    """Sahip çözümleme önceliği: `SPECTRA_OWNER` → `~/.spectra/config.json` → `official.GITHUB_OWNER`."""
    env_owner = os.environ.get("SPECTRA_OWNER", "").strip()
    if env_owner:
        return env_owner
    cfg = load_user_config(home=home)
    cfg_owner = str(cfg.get("owner") or "").strip()
    if cfg_owner:
        return cfg_owner
    if official.GITHUB_OWNER.strip():
        return official.GITHUB_OWNER.strip()
    raise NotConfigured(
        "GitHub sahibi (owner) tanımlı değil. "
        "`SPECTRA_OWNER=<sahip>` ortam değişkenini ayarlayın veya "
        f"`{user_config_path(home=home)}` içine `{{\"owner\": \"<sahip>\"}}` yazın."
    )


def feed_url(kind: str, *, home: Optional[Path] = None) -> str:
    """Verilen tür (`core`, `devkit`, `modules`) için sürüm beslemesi URL'sini döner."""
    if kind not in official.REPO_NAMES:
        raise ValueError(f"bilinmeyen besleme türü: {kind!r} (geçerli: {sorted(official.REPO_NAMES)})")
    env_key = f"SPECTRA_FEED_{kind.upper()}"
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return env_val
    cfg = load_user_config(home=home)
    feeds = cfg.get("feeds")
    if isinstance(feeds, dict):
        cfg_val = str(feeds.get(kind) or "").strip()
        if cfg_val:
            return cfg_val
    return f"{official.API_BASE}/repos/{owner(home=home)}/{official.REPO_NAMES[kind]}/releases"


def default_registries(*, home: Optional[Path] = None) -> list[str]:
    cfg = load_user_config(home=home)
    regs = cfg.get("registries")
    if isinstance(regs, list):
        return [str(r) for r in regs if isinstance(r, str) and r.strip()]
    return [f"https://{owner(home=home).lower()}.github.io/{official.REPO_NAMES['modules']}/"]


__all__ = [
    "NotConfigured",
    "spectra_home",
    "user_config_path",
    "load_user_config",
    "save_user_config",
    "owner",
    "feed_url",
    "default_registries",
]
