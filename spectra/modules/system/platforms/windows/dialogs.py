"""Windows dosya/klasör seçicileri: PowerShell + WinForms (ek GUI kütüphanesi gerekmez)."""
from __future__ import annotations


def build(kind, title, filters, start_dir, start_name, multiple, *, run):
    """Komutu kurar ve `run(cmd)` (dialogs.py'nin `_run`'ı) ile çalıştırıp çıktıyı döner."""
    flt = "|".join(f"{n} ({';'.join('*.' + e for e in x)})|{';'.join('*.' + e for e in x)}" for n, x in filters)
    flt = (flt + "|" if flt else "") + "Tüm dosyalar (*.*)|*.*"
    q = lambda s: str(s).replace("'", "''")
    pre = ("Add-Type -AssemblyName System.Windows.Forms; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "$o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true}; ")          # diyalog diğer pencerelerin ARKASINDA kalmasın
    if kind == "folder":
        body = (f"$d=New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description='{q(title)}'; $d.SelectedPath='{q(start_dir)}'; "
                "if($d.ShowDialog($o) -eq 'OK'){$d.SelectedPath}")
    else:
        cls = "SaveFileDialog" if kind == "save" else "OpenFileDialog"
        body = (f"$d=New-Object System.Windows.Forms.{cls}; $d.Title='{q(title)}'; $d.Filter='{q(flt)}'; "
                f"$d.InitialDirectory='{q(start_dir)}'; $d.FileName='{q(start_name)}'; ")
        if multiple: body += "$d.Multiselect=$true; "
        body += "if($d.ShowDialog($o) -eq 'OK'){[string]::Join(\"`n\", $d.FileNames)}"
    return run(["powershell", "-NoProfile", "-STA", "-Command", pre + body])
