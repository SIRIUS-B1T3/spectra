"""URL / dosya aç, dosya yöneticisinde göster. Güvenli varsayılanlar: yalnız http(s)/mailto URL'leri; çalıştırılabilir/betik
dosyaları açılmaz. Platforma özgü komutlar artık `platforms/{windows,macos,linux}/shell.py` içindedir."""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from ._loader import load as _load

_linux_shell = _load("linux", "shell", __package__)
_macos_shell = _load("macos", "shell", __package__)
_windows_shell = _load("windows", "shell", __package__)

BLOCKED_EXT = {".exe", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".msi", ".msp", ".lnk", ".url",
               ".reg", ".hta", ".cpl", ".jar", ".sh", ".bash", ".zsh", ".run", ".bin", ".appimage", ".desktop", ".command", ".app", ".pkg",
               ".dmg", ".workflow", ".scpt", ".py", ".pyw", ".pl", ".rb"}
policy = {"allow_open_executables": False}          # register() config'ten doldurur


def _detached(cmd: list[str]) -> None:
    kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


def open_url(url: str) -> bool:
    """Varsayılan tarayıcıda açar. Yalnız http, https, mailto."""
    if urlsplit(url).scheme.lower() not in ("http", "https", "mailto"):
        raise ValueError("yalnız http, https ve mailto adresleri açılabilir")
    return bool(webbrowser.open(url))


def _existing(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.exists(): raise FileNotFoundError(f"yol yok: {path}")
    return p.resolve()


def _impl():
    if sys.platform == "win32": return _windows_shell
    if sys.platform == "darwin": return _macos_shell
    return _linux_shell


def open_path(path: str) -> bool:
    """Dosya/klasörü sistemin varsayılan uygulamasıyla açar. Çalıştırılabilir/betik uzantıları `system.allow_open_executables` olmadan reddedilir."""
    p = _existing(path)
    if not policy["allow_open_executables"] and (p.suffix.lower() in BLOCKED_EXT or (p.is_dir() and p.suffix.lower() == ".app")):
        raise PermissionError(f"'{p.suffix}' uzantılı dosyalar güvenlik gereği açılmaz (config: system.allow_open_executables)")
    _impl().open_path(p, detached=_detached)
    return True


def reveal(path: str) -> bool:
    """Dosyayı dosya yöneticisinde seçili gösterir (klasörse içini açar)."""
    p = _existing(path)
    return _impl().reveal(p, detached=_detached)
