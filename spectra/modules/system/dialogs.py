"""Yerel dosya/klasör seçiciler (kullanıcının `dialogs.py`'si temel alındı, genişletildi). Ek GUI kütüphanesi gerektirmez:
Windows → PowerShell (WinForms) · macOS → osascript · Linux → kdialog/zenity (KDE'de kdialog öncelikli; yoksa tkinter).
Gerçek dosya yolunu döner (tarayıcı <input type=file> yolu vermez). İptalde None / [].

Platforma özgü komut kurma mantığı artık `platforms/{windows,macos,linux}/dialogs.py` içindedir (her biri `build(...)`
adında SAF bir fonksiyon: yalnız komut kurar, dışarıdan verilen `run` ile çalıştırır). Burada kalan: hangi platformun
seçileceği (`_sys()`), gerçek süreç çalıştırma (`_run()`) ve ortak girdi/çıktı normalizasyonu — bunlar tüm
platformlarca paylaşılır, bu yüzden tek bir yerde kalmaları doğrudur (üç kopya olursa tutarsızlık riski doğar)."""
from __future__ import annotations

import platform
import subprocess
from pathlib import Path
from typing import Optional, TypedDict, Union

from ._loader import load as _load
from .errors import DialogUnavailable


class FileFilter(TypedDict):
    name: str          # "Video"
    exts: list[str]    # ["mp4", "mkv"]  (nokta/yıldız yazılsa da temizlenir)


def _sys() -> str:                    # test için ezilebilir
    return platform.system()


def _run(cmd: list[str]) -> Optional[str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return None
    out = r.stdout.strip("\r\n")
    return out if r.returncode == 0 and out.strip() else None


def _norm_filters(filters) -> list[tuple[str, list[str]]]:
    res = []
    for f in filters or []:
        exts = [str(e).lstrip(".*").lower() for e in f.get("exts", []) if e]
        if exts: res.append((str(f.get("name", "Dosyalar")), exts))
    return res


def _lines(out: Optional[str]) -> list[str]:
    return [l.strip() for l in (out or "").splitlines() if l.strip()]


_MODULES = {
    "Windows": _load("windows", "dialogs", __package__),
    "Darwin": _load("macos", "dialogs", __package__),
    "Linux": _load("linux", "dialogs", __package__),
}        # eşleşmeyen her şey → Linux


def pick(kind: str, title: str = "", filters=None, default: str = "", multiple: bool = False) -> Union[str, list[str], None]:
    """kind: open | folder | save. multiple=True → liste (open/folder). İptalde None (multiple: [])."""
    if kind not in ("open", "folder", "save"): raise ValueError(f"geçersiz kind: {kind!r}")
    flt = _norm_filters(filters)
    start = Path(default).expanduser() if default else None
    start_dir = str(start if start and start.is_dir() else (start.parent if start else Path.home()))
    start_name = start.name if start and not start.is_dir() else ""
    multiple = multiple and kind != "save"
    mod = _MODULES.get(_sys(), _MODULES["Linux"])
    out = mod.build(kind, title, flt, start_dir, start_name, multiple, run=_run)
    if multiple: return _lines(out)
    return (_lines(out) or [None])[0]


# ------------------------------------------------------------------ genel API
def pick_file(title: str = "", filters: Optional[list[FileFilter]] = None, default: str = "") -> Optional[str]:
    """Var olan bir dosyayı seçtirir; gerçek yolunu döner (iptalde None)."""
    return pick("open", title, filters, default)                                    # type: ignore[return-value]


def pick_files(title: str = "", filters: Optional[list[FileFilter]] = None, default: str = "") -> list[str]:
    """Birden çok dosya seçtirir; gerçek yollar listesi (iptalde [])."""
    return pick("open", title, filters, default, multiple=True)                    # type: ignore[return-value]


def pick_folder(title: str = "", default: str = "") -> Optional[str]:
    """Klasör seçtirir (iptalde None)."""
    return pick("folder", title, None, default)                                     # type: ignore[return-value]


def save_file(title: str = "", filters: Optional[list[FileFilter]] = None, default: str = "") -> Optional[str]:
    """Kaydetme yolu seçtirir (dosya henüz var olmayabilir; `default` bir dosya adı içerebilir)."""
    return pick("save", title, filters, default)                                    # type: ignore[return-value]


# ------------------------------------------------------------------ 0 MB WebView native mesaj/onay diyalogları
def _message_box(mode: str, title: str, message: str, kind: str = "info") -> bool:
    """WebView motoru kaldırmadan yerel OS mesaj/onay kutusu gösterir (Windows MessageBoxW / Linux kdialog|zenity / macOS osascript)."""
    if kind not in ("info", "warn", "error"):
        raise ValueError(f"geçersiz kind: {kind!r} (info | warn | error)")
    os_name = _sys()
    if os_name == "Windows":
        import ctypes
        icon = {"info": 0x40, "warn": 0x30, "error": 0x10}[kind]
        btns = 0x04 if mode == "confirm" else 0x00          # MB_YESNO | MB_OK
        res = ctypes.windll.user32.MessageBoxW(0, str(message), str(title or "Spectra"), btns | icon)
        return (res == 6) if mode == "confirm" else True    # IDYES = 6
    if os_name == "Darwin":
        esc = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
        ic = {"info": "note", "warn": "caution", "error": "stop"}[kind]
        if mode == "confirm":
            script = f'display dialog "{esc(message)}" with title "{esc(title)}" with icon {ic} buttons {{"Cancel", "OK"}} default button "OK"'
        else:
            script = f'display dialog "{esc(message)}" with title "{esc(title)}" with icon {ic} buttons {{"OK"}} default button "OK"'
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        return r.returncode == 0
    # Linux: KDE'de kdialog, GNOME/diğerlerinde zenity (sıfır WebView yükü)
    import os, shutil
    prefer_kde = "kde" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    order = ("kdialog", "zenity") if prefer_kde else ("zenity", "kdialog")
    for tool in order:
        if not shutil.which(tool):
            continue
        if tool == "kdialog":
            flag = "--yesno" if mode == "confirm" else {"info": "--msgbox", "warn": "--sorry", "error": "--error"}[kind]
            cmd = ["kdialog", "--title", str(title or "Spectra"), flag, str(message)]
        else:
            flag = "--question" if mode == "confirm" else {"info": "--info", "warn": "--warning", "error": "--error"}[kind]
            cmd = ["zenity", flag, "--title", str(title or "Spectra"), "--text", str(message)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        return r.returncode == 0
    raise DialogUnavailable("Mesaj kutusu için kdialog veya zenity bulunamadı")


def alert(title: str, message: str, kind: str = "info") -> bool:
    """Yerel OS bilgi/uyarı/hata mesaj kutusu (0 MB WebView yükü). kind: info | warn | error."""
    return _message_box("alert", title, message, kind)


def confirm(title: str, message: str, kind: str = "info") -> bool:
    """Yerel OS Evet/Hayır onay kutusu (0 MB WebView yükü). Onaylanırsa True, iptalde False."""
    return _message_box("confirm", title, message, kind)
