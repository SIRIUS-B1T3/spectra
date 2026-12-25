"""`system` modülü ortak hata sınıfları (platform alt paketlerinden bağımsız)."""
from __future__ import annotations


class DialogUnavailable(RuntimeError):
    """Hiçbir yerel dosya/klasör seçici aracı (kdialog, zenity, tkinter vb.) bulunamadı."""


__all__ = ["DialogUnavailable"]
