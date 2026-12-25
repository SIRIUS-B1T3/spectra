"""Standart kullanıcı dizinleri (indirilenler, belgeler…) — platforma özgü gerçek konumlar.

Platforma özgü arama mantığı artık `platforms/{windows,macos,linux}/paths.py` içindedir. `_xdg` burada Linux
uygulamasının bir takma adı olarak dışa aktarılır: testler onu doğrudan çağırır (`paths._xdg(home)`)."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from ._loader import load as _load

_linux_paths = _load("linux", "paths", __package__)
_mac_paths = _load("macos", "paths", __package__)
_win_paths = _load("windows", "paths", __package__)


def _xdg(home: Path) -> dict[str, str]:
    return _linux_paths.xdg_dirs(home)


def standard_dirs() -> dict[str, str]:
    home = Path.home()
    if sys.platform == "win32": d = _win_paths.standard_dirs(home)
    elif sys.platform == "darwin": d = _mac_paths.standard_dirs(home)
    else: d = _linux_paths.standard_dirs(home)
    return {"home": str(home), "temp": tempfile.gettempdir(), **d}
