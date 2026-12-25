"""Windows: `os.startfile` ile açma; `explorer /select,` ile dosya gezgininde gösterme."""
from __future__ import annotations

import os
from pathlib import Path


def open_path(p: Path, *, detached) -> None:
    os.startfile(str(p))                                   # type: ignore[attr-defined]


def reveal(p: Path, *, detached) -> bool:
    detached(["explorer", "/select," + str(p)] if p.is_file() else ["explorer", str(p)])
    return True
