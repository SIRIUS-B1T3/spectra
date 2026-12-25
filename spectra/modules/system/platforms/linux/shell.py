"""Linux: `xdg-open` ile dosya/URL açma; dosya yöneticisinde gösterme (org.freedesktop.FileManager1, yoksa xdg-open)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def open_path(p: Path, *, detached) -> None:
    detached(["xdg-open", str(p)])


def reveal(p: Path, *, detached) -> bool:
    if p.is_file() and shutil.which("gdbus"):             # org.freedesktop.FileManager1 (KDE Dolphin, GNOME Dosyalar…)
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1", "--object-path", "/org/freedesktop/FileManager1",
                            "--method", "org.freedesktop.FileManager1.ShowItems", f"['{p.as_uri()}']", ""], capture_output=True, timeout=5)
        if r.returncode == 0: return True
    detached(["xdg-open", str(p.parent if p.is_file() else p)])
    return True
