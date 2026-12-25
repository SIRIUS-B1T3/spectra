"""Pano (metin). Windows: PowerShell · macOS: pbcopy/pbpaste · Linux: wl-copy/wl-paste (Wayland) ya da xclip/xsel (X11).

Platforma özgü komutlar artık `platforms/{windows,macos,linux}/clipboard.py` içindedir. `shutil` burada da içe
aktarılır çünkü testler `clipboard.shutil.which` üzerinden araç bulma davranışını yamalar (`shutil` tekil bir modül
nesnesi olduğundan hangi dosyanın import ettiği fark etmez, ama isim burada da erişilebilir olmalı)."""
from __future__ import annotations

import shutil  # noqa: F401  (testler clipboard.shutil.which'i yamar — tekil modül nesnesi, platforms/linux ile paylaşılır)
import sys

from ._loader import load as _load

_linux_clipboard = _load("linux", "clipboard", __package__)
_macos_clipboard = _load("macos", "clipboard", __package__)
_windows_clipboard = _load("windows", "clipboard", __package__)


def clipboard_write(text: str) -> bool:
    if sys.platform == "win32": return _windows_clipboard.write(text)
    if sys.platform == "darwin": return _macos_clipboard.write(text)
    return _linux_clipboard.write(text)


def clipboard_read() -> str:
    if sys.platform == "win32": return _windows_clipboard.read()
    if sys.platform == "darwin": return _macos_clipboard.read()
    return _linux_clipboard.read()
