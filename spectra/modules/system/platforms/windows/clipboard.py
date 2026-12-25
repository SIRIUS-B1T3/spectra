"""Windows pano: PowerShell Set-Clipboard / Get-Clipboard (ek bağımlılık gerekmez)."""
from __future__ import annotations

import os
import subprocess


_NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def write(text: str) -> bool:
    cmd = ["powershell", "-NoProfile", "-Command",
           "[Console]::InputEncoding=[Text.Encoding]::UTF8; $t=[Console]::In.ReadToEnd(); Set-Clipboard -Value $t"]
    r = subprocess.run(cmd, input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                       creationflags=_NO_WIN,
                       env={**os.environ, "LANG": os.environ.get("LANG", "en_US.UTF-8")})
    return r.returncode == 0


def read() -> str:
    cmd = ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"]
    r = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=_NO_WIN)
    return r.stdout.decode("utf-8", "replace").rstrip("\r\n")
