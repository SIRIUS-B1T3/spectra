"""Spectra çekirdeği için sürüm denetimi (`spectra self check`) ve kendini güncelleme (`spectra self update`)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

from .. import __version__ as _SPECTRA_VERSION
from ..core import tools
from ..core.i18n import t
from ..core.semver import Version
from . import devkit, feed, home as home_mod


class SelfUpdateError(RuntimeError):
    """Kendini güncelleme hatası."""


def is_source_checkout(pkg_file: Optional[Path] = None) -> bool:
    """`spectra` paketi bir kaynak kod kopyasından mı çalışıyor (site-packages dışında `pyproject.toml` var)?"""
    p = Path(pkg_file or __file__).resolve()
    parts_lower = {part.lower() for part in p.parts}
    if "site-packages" in parts_lower or "dist-packages" in parts_lower:
        return False
    # spectra/spectra/dist/selfupdate.py → parent.parent.parent = spectra/
    for parent in p.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "spectra" / "__init__.py").is_file():
            return True
    return False


def _read_wheel_metadata_version(wheel_path: Path) -> Version:
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            meta_names = [n for n in zf.namelist() if n.endswith(".dist-info/METADATA")]
            if not meta_names:
                raise SelfUpdateError(t("self_meta_missing"))
            raw = zf.read(meta_names[0]).decode("utf-8", errors="replace")
    except (OSError, zipfile.BadZipFile) as exc:
        raise SelfUpdateError(t("self_meta_read_err", err=exc)) from exc

    for line in raw.splitlines():
        if line.startswith("Version:"):
            val = line.split(":", 1)[1].strip()
            return Version.parse(val, allow_v=True)
    raise SelfUpdateError(t("self_meta_no_ver"))


def _win32_try_unlink(path: Path) -> None:
    try:
        if path.exists() or path.is_symlink():
            path.unlink()
    except OSError:
        pass


def _win32_move_aside(exe_path: Path) -> Optional[Path]:
    """Windows çalışan .exe dosyasının üzerine yazmaya izin vermez ama adını değiştirmeye izin verir."""
    if not exe_path.is_file():
        return None
    backup = exe_path.with_name(exe_path.name + ".old")
    _win32_try_unlink(backup)
    try:
        os.replace(exe_path, backup)
        return backup
    except OSError:
        return None


def _win32_sync_bin_exe(venv_exe: Path, bin_exe: Path) -> bool:
    """pip yükseltmesi sonrası `venv/Scripts/spectra.exe` ikilisini `bin/spectra.exe` ile senkronize eder."""
    if not venv_exe.is_file():
        return False
    try:
        if bin_exe.exists() and bin_exe.resolve() == venv_exe.resolve():
            return False
    except OSError:
        pass
    bin_exe.parent.mkdir(parents=True, exist_ok=True)
    _win32_move_aside(bin_exe)
    shutil.copy2(venv_exe, bin_exe)
    return True


def check(
    *,
    channel: str = "stable",
    home: Optional[Path] = None,
    current_version: Optional[str] = None,
) -> dict[str, Any]:
    cur = Version.parse(current_version or _SPECTRA_VERSION, allow_v=True)
    url = home_mod.feed_url("core", home=home)
    releases = feed.parse_releases(feed.get_json(url), channel=channel)
    if not releases:
        return {"current": str(cur), "latest": None, "update_available": False}
    latest = releases[0]
    return {
        "current": str(cur),
        "latest": str(latest.version),
        "update_available": latest.version > cur,
        "notes": latest.notes,
        "release_url": latest.html_url,
    }


def update(
    *,
    force: bool = False,
    channel: str = "stable",
    home: Optional[Path] = None,
    run: Optional[Callable[..., Any]] = None,
    current_version: Optional[str] = None,
    platform: Optional[str] = None,
) -> dict[str, Any]:
    """En yeni Spectra sürümünü SHA256SUMS + METADATA doğrulamasıyla kurar."""
    if not force and is_source_checkout():
        raise SelfUpdateError(t("self_source_checkout"))

    cur = Version.parse(current_version or _SPECTRA_VERSION, allow_v=True)
    url = home_mod.feed_url("core", home=home)
    releases = feed.parse_releases(feed.get_json(url), channel=channel)
    if not releases:
        raise SelfUpdateError(t("self_no_releases"))

    rel = releases[0]
    if not force and rel.version <= cur:
        return {
            "updated": False,
            "current": str(cur),
            "latest": str(rel.version),
            "devkit_warning": None,
            "notes": rel.notes,
            "release_url": rel.html_url,
        }

    if "SHA256SUMS" not in rel.assets:
        raise SelfUpdateError(t("self_missing_sums", tag=rel.tag))
    sums = feed.parse_sums(feed.http_get(rel.assets["SHA256SUMS"]).decode("utf-8"))

    whl_asset = next(((n, u) for n, u in rel.assets.items() if n.endswith(".whl")), None)
    if whl_asset is None:
        raise SelfUpdateError(t("self_missing_whl", tag=rel.tag))
    whl_name, whl_url = whl_asset
    if whl_name not in sums:
        raise SelfUpdateError(t("self_missing_sum_entry", name=whl_name))

    plat = platform or sys.platform
    with tempfile.TemporaryDirectory(prefix="spectra-self-") as dl_tmp:
        whl_path = feed.download(whl_url, Path(dl_tmp) / whl_name, sha256=sums[whl_name])
        meta_ver = _read_wheel_metadata_version(whl_path)
        if meta_ver != rel.version:
            raise SelfUpdateError(t("self_meta_mismatch", meta=meta_ver, rel=rel.version))

        venv_exe = Path(sys.executable).parent / "spectra.exe"
        bin_exe = (home or home_mod.spectra_home()) / "bin" / "spectra.exe"
        if plat == "win32" and run is None:
            _win32_try_unlink(venv_exe.with_name(venv_exe.name + ".old"))
            _win32_try_unlink(bin_exe.with_name(bin_exe.name + ".old"))
            _win32_move_aside(venv_exe)

        argv = [sys.executable, "-m", "pip", "install", "--upgrade", "--no-deps", str(whl_path)]
        runner = run or subprocess.run
        runner(argv, check=True)

        if plat == "win32" and run is None:
            _win32_sync_bin_exe(venv_exe, bin_exe)

    # Yükseltme sonrası kurulu DevKit uyumsuz kalacaksa uyar
    devkit_warning: Optional[str] = None
    st = devkit.status(home=home, spectra_version=str(rel.version))
    if (st["link"] or st["current"]) and not st["compat"]["ok"]:
        devkit_warning = t(
            "self_devkit_incompat",
            dk_ver=st["current_version"],
            sp_ver=rel.version,
            reason=st["compat"]["reason"],
        )
        print(f"[self] {devkit_warning}")

    return {
        "updated": True,
        "previous": str(cur),
        "version": str(rel.version),
        "devkit_warning": devkit_warning,
        "notes": rel.notes,
        "release_url": rel.html_url,
    }


__all__ = ["SelfUpdateError", "is_source_checkout", "check", "update"]
