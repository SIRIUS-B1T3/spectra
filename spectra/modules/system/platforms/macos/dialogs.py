"""macOS dosya/klasör seçicileri: osascript (AppleScript) üzerinden `choose file`/`choose folder`."""
from __future__ import annotations


def _as(s: str) -> str:               # AppleScript dizesi: ters bölü ve çift tırnağı kaçır (enjeksiyon güvenliği)
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def build(kind, title, filters, start_dir, start_name, multiple, *, run):
    """Komutu kurar ve `run(cmd)` (dialogs.py'nin `_run`'ı) ile çalıştırıp çıktıyı döner."""
    loc = f"default location POSIX file {_as(start_dir)}"
    exts = [e for _, x in filters for e in x]
    typ = f" of type {{{', '.join(_as(e) for e in exts)}}}" if exts and kind == "open" else ""
    if kind == "save":
        nm = f" default name {_as(start_name)}" if start_name else ""
        script = f"POSIX path of (choose file name with prompt {_as(title)}{nm} {loc})"
    else:
        what = "choose folder" if kind == "folder" else "choose file"
        if multiple:
            script = (f"set f to {what} with prompt {_as(title)} {loc}{typ} with multiple selections allowed\n"
                      "set out to \"\"\nrepeat with i in f\nset out to out & POSIX path of i & linefeed\nend repeat\nreturn out")
        else:
            script = f"POSIX path of ({what} with prompt {_as(title)} {loc}{typ})"
    out = run(["osascript", "-e", script])
    if kind == "folder" and out:
        out = "\n".join(l.rstrip("/") if len(l) > 1 else l for l in out.splitlines())
    return out
