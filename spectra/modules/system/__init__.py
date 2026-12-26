"""`system` modülü: yerel diyaloglar, dosya/URL açma, standart dizinler, pano, sistem bilgisi.

Derleyiciden BAĞIMSIZ güncellenebilir: aynı kimlikli (`module.json: id=system`) daha yüksek sürümlü bir dizin
`<veri dizini>/modules/system/` ya da `<uygulama>/modules/system/` altına konursa, ikilideki bu sürümün yerine o yüklenir.
RPC adları: system.pick_file · pick_files · pick_folder · save_file · open_url · open_path · reveal · paths · clipboard_read · clipboard_write · info
Python: `app.system.pick_file(...)`.
"""
from __future__ import annotations

import locale
import os
import platform
import sys
from typing import Any

from . import clipboard, dialogs, paths, shell
from .clipboard import clipboard_read, clipboard_write
from .dialogs import FileFilter, alert, confirm, pick, pick_file, pick_files, pick_folder, save_file
from .errors import DialogUnavailable
from .shell import open_path, open_url, reveal

__version__ = "1.1.0"
_app_data: str = ""


def dirs() -> dict[str, str]:
    """Standart dizinler: home, temp, desktop, documents, downloads, music, pictures, videos (+ app_data)."""
    d = paths.standard_dirs()
    if _app_data: d["app_data"] = _app_data
    return d


def info() -> dict[str, Any]:
    """İşletim sistemi/oturum bilgisi."""
    return {"os": {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform), "os_version": platform.version(), "arch": platform.machine(),
            "python": platform.python_version(), "desktop": os.environ.get("XDG_CURRENT_DESKTOP") or "", "session": os.environ.get("XDG_SESSION_TYPE") or "",
            "locale": (locale.getlocale()[0] or ""), "hostname": platform.node()}


def register(api) -> None:
    global _app_data
    _app_data = str(api.app.data_dir)
    shell.policy["allow_open_executables"] = bool(api.app.config.get("system.allow_open_executables"))
    for fn in (pick_file, pick_files, pick_folder, save_file, alert, confirm, open_url, open_path, reveal, clipboard_read, clipboard_write, info):
        api.bind(fn)
    api.bind(dirs, name="paths")
