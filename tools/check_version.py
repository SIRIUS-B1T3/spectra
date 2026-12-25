"""`pyproject.toml` ve `spectra/__init__.py` (ve varsa git etiketi) sürüm tutarlılığını doğrular."""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    py = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    py_ver = py["project"]["version"]

    init_text = (ROOT / "spectra" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', init_text, re.M)
    if not m:
        raise SystemExit("spectra/__init__.py içinde __version__ bulunamadı")
    init_ver = m.group(1)

    errors: list[str] = []
    if py_ver != init_ver:
        errors.append(f"sürüm uyuşmazlığı: pyproject.toml={py_ver!r}, spectra/__init__.py={init_ver!r}")
    if argv:
        tag = argv[0].lstrip("v")
        if tag != py_ver:
            errors.append(f"etiket uyuşmazlığı: tag={argv[0]!r}, sürüm={py_ver!r}")

    if errors:
        for e in errors:
            print("HATA:", e, file=sys.stderr)
        return 1
    print(f"OK: spectra {py_ver}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
