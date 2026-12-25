"""Spectra çekirdek sürüm yayını için release.json üretir."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else ROOT / "dist" / "release.json"
    py = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    data = {
        "schema_version": 1,
        "name": py["project"]["name"],
        "version": py["project"]["version"],
        "requires_python": py["project"]["requires-python"],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
