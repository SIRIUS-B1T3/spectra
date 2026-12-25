"""Merkezî modül önbelleği: atomik indirme/açma, `module.json` id/sürüm doğrulaması, bozuk önbellek onarımı."""
from __future__ import annotations

import json
import os
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from ..core.integrity import tree_sha256
from ..core.tools import spectra_home
from ..dist import feed
from .index import RegistryError


class ModuleCache:
    def __init__(self, home: Optional[Path] = None):
        base = home if home is not None else spectra_home()
        self.root = base / "modules-cache"

    def path_for(self, mod_id: str, version: str) -> Path:
        return self.root / mod_id / version

    def is_valid(self, mod_id: str, version: str, expected_tree_sha256: str) -> bool:
        p = self.path_for(mod_id, version)
        if not (p / "module.json").is_file():
            return False
        if not expected_tree_sha256:
            return False
        return tree_sha256(p) == expected_tree_sha256.lower()

    def ensure(
        self,
        mod_id: str,
        version: str,
        *,
        url: str,
        sha256: str,
        expected_tree_sha256: str = "",
    ) -> Path:
        target = self.path_for(mod_id, version)
        if target.is_dir():
            if expected_tree_sha256 and self.is_valid(mod_id, version, expected_tree_sha256):
                return target
            if not expected_tree_sha256 and (target / "module.json").is_file():
                return target
            # Bozuk/kurcalanmış önbellek: sil ve yeniden kur
            shutil.rmtree(target, ignore_errors=True)

        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = target.parent / f".tmp-{version}-{secrets.token_hex(6)}"
        try:
            with tempfile.TemporaryDirectory(prefix="spectra-mod-dl-") as dl_tmp:
                zip_path = feed.download(url, Path(dl_tmp) / f"{mod_id}-{version}.zip", sha256=sha256)
                feed.safe_extract_zip(zip_path, tmp_dir)

            mj_path = tmp_dir / "module.json"
            if not mj_path.is_file():
                raise RegistryError(f"modül arşivinde module.json yok: {mod_id}@{version}")
            try:
                mj = json.loads(mj_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise RegistryError(f"modül module.json bozuk ({mod_id}@{version}): {exc}") from exc

            if mj.get("id") != mod_id or str(mj.get("version")) != version:
                raise RegistryError(
                    f"module.json uyuşmazlığı: beklenen=({mod_id}, {version}), "
                    f"gerçek=({mj.get('id')!r}, {mj.get('version')!r})"
                )

            actual_tree = tree_sha256(tmp_dir)
            if expected_tree_sha256 and actual_tree != expected_tree_sha256.lower():
                raise RegistryError(
                    f"modül ağaç SHA-256 uyuşmazlığı ({mod_id}@{version}): "
                    f"beklenen={expected_tree_sha256.lower()}, gerçek={actual_tree}"
                )

            meta = {"id": mod_id, "version": version, "sha256": sha256.lower(), "tree_sha256": actual_tree}
            (tmp_dir / ".spectra-meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            os.replace(tmp_dir, target)
            return target
        except Exception:
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            raise


__all__ = ["ModuleCache"]
