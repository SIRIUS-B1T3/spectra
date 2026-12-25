"""macOS: `open` ile açma; `open -R` ile Finder'da gösterme."""
from __future__ import annotations

from pathlib import Path


def open_path(p: Path, *, detached) -> None:
    detached(["open", str(p)])


def reveal(p: Path, *, detached) -> bool:
    detached(["open", "-R", str(p)] if p.is_file() else ["open", str(p)])
    return True
