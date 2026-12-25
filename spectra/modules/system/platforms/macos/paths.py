"""macOS: klasik `~/Desktop`, `~/Documents` vb. (yerelleştirilmiş `~/Library` takma adları değil)."""
from __future__ import annotations

from pathlib import Path

_MAC = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "music": "Music", "pictures": "Pictures", "videos": "Movies"}


def standard_dirs(home: Path) -> dict[str, str]:
    return {n: str(home / v) for n, v in _MAC.items()}
