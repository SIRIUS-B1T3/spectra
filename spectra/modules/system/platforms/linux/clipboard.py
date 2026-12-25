"""Linux pano: wl-copy/wl-paste (Wayland) ya da xclip/xsel (X11)."""
from __future__ import annotations

import os
import shutil
import subprocess

HINT = "Pano aracı bulunamadı: Wayland için `wl-clipboard`, X11 için `xclip` (veya `xsel`) kurun."


def _tools(write: bool) -> list[list[str]]:
    wl = [["wl-copy"]] if write else [["wl-paste", "--no-newline"]]
    x = ([["xclip", "-selection", "clipboard", "-in"], ["xsel", "--clipboard", "--input"]] if write
         else [["xclip", "-selection", "clipboard", "-out"], ["xsel", "--clipboard", "--output"]])
    order = (wl + x) if os.environ.get("WAYLAND_DISPLAY") else (x + wl)
    return [c for c in order if shutil.which(c[0])]


def write(text: str) -> bool:
    tools = _tools(True)
    if not tools: raise RuntimeError(HINT)
    # stdout/stderr DEVNULL: xclip/wl-copy panoyu sunmak için arka planda kalır; borular açık kalırsa bekleme takılır
    r = subprocess.run(tools[0], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                       env={**os.environ, "LANG": os.environ.get("LANG", "en_US.UTF-8")})
    return r.returncode == 0


def read() -> str:
    tools = _tools(False)
    if not tools: raise RuntimeError(HINT)
    r = subprocess.run(tools[0], capture_output=True, timeout=10)
    return r.stdout.decode("utf-8", "replace")
