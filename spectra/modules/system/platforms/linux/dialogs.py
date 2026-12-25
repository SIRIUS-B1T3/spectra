"""Linux dosya/klasör seçicileri: kdialog/zenity (KDE'de kdialog öncelikli; yoksa tkinter)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path


from ...errors import DialogUnavailable


def _kde() -> bool:
    return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()


def build(kind, title, filters, start_dir, start_name, multiple, *, run):
    """Bulunan araca göre komutu kurup `run(cmd)` (dialogs.py'nin `_run`'ı) ile çalıştırır; hiçbiri yoksa tkinter'a düşer."""
    start = str(Path(start_dir) / start_name) if start_name else start_dir + "/"
    order = ["kdialog", "zenity"] if _kde() else ["zenity", "kdialog"]
    for tool in order:
        if not shutil.which(tool): continue
        if tool == "zenity":
            cmd = ["zenity", "--file-selection", f"--title={title or 'Seç'}", f"--filename={start}"]
            if kind == "folder": cmd.append("--directory")
            elif kind == "save": cmd += ["--save", "--confirm-overwrite"]
            if multiple: cmd += ["--multiple", "--separator=\n"]
            for n, x in filters: cmd.append(f"--file-filter={n} | " + " ".join(f"*.{e} *.{e.upper()}" for e in x))
            return run(cmd)
        flt = "\n".join(f"{' '.join('*.' + e for e in x)}|{n}" for n, x in filters)
        mode = {"open": "--getopenfilename", "folder": "--getexistingdirectory", "save": "--getsavefilename"}[kind]
        cmd = ["kdialog", "--title", title or "Seç", mode, start]
        if kind != "folder" and flt: cmd.append(flt)
        if multiple: cmd += ["--multiple", "--separate-output"]
        return run(cmd)
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        raise DialogUnavailable("Dosya seçici bulunamadı (kdialog, zenity veya tkinter kurun). Yolu elle yazabilirsiniz.")
    root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
    ft = [(n, " ".join("*." + e for e in x)) for n, x in filters] + [("Tüm dosyalar", "*.*")]
    try:
        if kind == "folder": res = filedialog.askdirectory(title=title, initialdir=start_dir)
        elif kind == "save": res = filedialog.asksaveasfilename(title=title, initialdir=start_dir, initialfile=start_name, filetypes=ft)
        elif multiple: res = "\n".join(filedialog.askopenfilenames(title=title, initialdir=start_dir, filetypes=ft))
        else: res = filedialog.askopenfilename(title=title, initialdir=start_dir, filetypes=ft)
    finally:
        root.destroy()
    return res or None
