"""Linux: XDG kullanıcı dizinleri (`~/.config/user-dirs.dirs`), yoksa `~/<Ad>` varsayılanı."""
from __future__ import annotations

import os
from pathlib import Path

_KEYS = {"desktop": "DESKTOP", "documents": "DOCUMENTS", "downloads": "DOWNLOAD", "music": "MUSIC", "pictures": "PICTURES", "videos": "VIDEOS"}


def xdg_dirs(home: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    f = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "user-dirs.dirs"
    try: lines = f.read_text(encoding="utf-8").splitlines()
    except OSError: lines = []
    for line in lines:
        line = line.strip()
        if line.startswith("XDG_") and "_DIR=" in line:
            k, v = line.split("=", 1); key = k[4:-4]
            out[key] = v.strip().strip('"').replace("$HOME", str(home))
    return {n: out.get(x) or str(home / n.capitalize() if n != "videos" else home / "Videos") for n, x in _KEYS.items()}


def standard_dirs(home: Path) -> dict[str, str]:
    return xdg_dirs(home)
