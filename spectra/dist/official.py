"""Resmî dağıtım sabitleri.

`GITHUB_OWNER` kaynak kodda kasıtlı olarak boştur; release iş akışı yayın anında
`sed` ile doldurur (bkz. memory-bank/decisions.md D-006).
"""
from __future__ import annotations

GITHUB_OWNER: str = "SIRIUS-B1T3"
API_BASE: str = "https://api.github.com"
REPO_NAMES: dict[str, str] = {
    "core": "spectra",
    "devkit": "spectra-devkit",
    "modules": "spectra-modules",
}

__all__ = ["GITHUB_OWNER", "API_BASE", "REPO_NAMES"]
