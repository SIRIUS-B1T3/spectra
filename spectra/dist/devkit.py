"""DevKit (Prism) kurucu, güncelleyici ve yerel bağ (link) yöneticisi.

Yerleşim: `<home>/tools/prism/{<version>/, current, link}`
- `current` ve `link` mutlak yol taşıyan metin dosyalarıdır (atomik `os.replace`, Windows uyumlu).
- `SHA256SUMS` zorunludur; özet eksik veya uyuşmazsa hiçbir şey kurulmaz.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

from ..core import tools
from ..core.semver import SemVerError, Version
from . import feed, home as home_mod

TOOL_NAME = "prism"
PKG_NAME = "spectra_prism"
MAX_KEPT_VERSIONS = 2


class DevkitError(RuntimeError):
    """DevKit kurulum, uyumluluk veya yönetim hatası."""


def _tool_dir(home: Optional[Path] = None) -> Path:
    base = home if home is not None else tools.spectra_home()
    return base / "tools" / TOOL_NAME


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _find_asset(assets: dict[str, str], suffix: str) -> tuple[str, str] | None:
    for name, url in assets.items():
        if name.endswith(suffix):
            return name, url
    return None


def _read_wheel_manifest(wheel_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            raw = zf.read(f"{PKG_NAME}/tool.json")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        raise DevkitError(f"wheel içinde {PKG_NAME}/tool.json okunamadı: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DevkitError(f"wheel içindeki tool.json bozuk: {exc}") from exc
    if not isinstance(data, dict):
        raise DevkitError("wheel içindeki tool.json nesne (dict) olmalı")
    return data


def _extract_manifest_from_release_json(data: Any) -> Optional[dict[str, Any]]:
    if not isinstance(data, dict):
        return None
    tool_list = data.get("tools")
    if isinstance(tool_list, list):
        for item in tool_list:
            if isinstance(item, dict) and item.get("name") == TOOL_NAME:
                return item
    return None


def _verify_file_sha256(path: Path, expected: str) -> None:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected.lower():
        raise DevkitError(
            f"SHA-256 uyuşmazlığı ({path.name}): beklenen={expected.lower()}, gerçek={actual}"
        )


def choose(
    releases: list[feed.Release],
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
    *,
    fetch: Optional[Callable[[str], bytes]] = None,
) -> tuple[feed.Release, dict[str, Any]]:
    """Verilen sürümlerden mevcut çekirdekle en yeni UYUMLU DevKit sürümünü seçer.

    `release.json` varsa wheel indirmeden uyumluluk denetlenir.
    """
    if not releases:
        raise DevkitError("hiç DevKit sürümü bulunamadı")

    get_bytes = fetch or (lambda u: feed.http_get(u))
    reasons: list[str] = []

    for rel in releases:
        manifest: Optional[dict[str, Any]] = None
        if "release.json" in rel.assets:
            try:
                rj = json.loads(get_bytes(rel.assets["release.json"]).decode("utf-8"))
                manifest = _extract_manifest_from_release_json(rj)
            except Exception as exc:
                reasons.append(f"{rel.version}: release.json okunamadı ({exc})")
                continue
        else:
            whl = _find_asset(rel.assets, ".whl")
            if whl is None:
                reasons.append(f"{rel.version}: .whl dosyası yok")
                continue
            with tempfile.NamedTemporaryFile(suffix=".whl", delete=False) as tf:
                tmp_whl = Path(tf.name)
                try:
                    tf.write(get_bytes(whl[1]))
                    tf.flush()
                finally:
                    pass
            try:
                manifest = _read_wheel_manifest(tmp_whl)
            except DevkitError as exc:
                reasons.append(f"{rel.version}: {exc}")
                continue
            finally:
                tmp_whl.unlink(missing_ok=True)

        if manifest is None:
            reasons.append(f"{rel.version}: release.json içinde '{TOOL_NAME}' aracı yok")
            continue

        ok, why = tools.check_compat(manifest, spectra_version=spectra_version, protocol=protocol)
        if ok:
            return rel, manifest
        reasons.append(f"{rel.version}: {why}")

    detail = "\n  - ".join(reasons)
    raise DevkitError(f"mevcut Spectra ile uyumlu DevKit sürümü bulunamadı:\n  - {detail}")


def _validate_manifest_for_install(
    manifest: dict[str, Any],
    *,
    expected_version: Optional[Version],
    spectra_version: Optional[str],
    protocol: Optional[int],
) -> Version:
    if manifest.get("name") != TOOL_NAME:
        raise DevkitError(
            f"beklenmeyen araç adı: {manifest.get('name')!r} (beklenen: {TOOL_NAME!r})"
        )
    ok, why = tools.check_compat(manifest, spectra_version=spectra_version, protocol=protocol)
    if not ok:
        raise DevkitError(f"DevKit uyumsuz: {why}")
    ver = Version.parse(str(manifest["version"]))
    if expected_version is not None and ver != expected_version:
        raise DevkitError(
            f"tool.json sürümü ({ver}) yayın sürümüyle ({expected_version}) uyuşmuyor"
        )
    return ver


def _installed_version_dirs(tdir: Path) -> list[tuple[Version, Path]]:
    if not tdir.is_dir():
        return []
    found: list[tuple[Version, Path]] = []
    for child in tdir.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            found.append((Version.parse(child.name), child))
        except SemVerError:
            continue
    found.sort(key=lambda pair: pair[0], reverse=True)
    return found


def _prune_old_versions(tdir: Path, keep_active: Path) -> list[str]:
    removed: list[str] = []
    keep_resolved = keep_active.resolve()
    versions = _installed_version_dirs(tdir)
    kept = 0
    for _ver, path in versions:
        if path.resolve() == keep_resolved or kept < MAX_KEPT_VERSIONS:
            kept += 1
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path.name)
    return removed


def _install_vsix(path: Path, run: Optional[Callable[..., Any]] = None) -> bool:
    """VS Code eklentisini (.vsix) kurar. `run=None` çağrı anında `subprocess.run` olarak çözülür."""
    code_bin = shutil.which("code")
    if not code_bin:
        print("[devkit] 'code' komutu PATH'te bulunamadı; .vsix kurulumu atlandı.")
        return False
    runner = run or subprocess.run
    runner([code_bin, "--install-extension", str(path), "--force"], check=True)
    return True


def _install_wheel_into_home(
    wheel_path: Path,
    *,
    expected_version: Optional[Version],
    home: Optional[Path],
    spectra_version: Optional[str],
    protocol: Optional[int],
) -> tuple[Version, Path]:
    manifest = _read_wheel_manifest(wheel_path)
    ver = _validate_manifest_for_install(
        manifest,
        expected_version=expected_version,
        spectra_version=spectra_version,
        protocol=protocol,
    )

    tdir = _tool_dir(home)
    tmp_dir = tdir / f".tmp-{secrets.token_hex(6)}"
    target_dir = tdir / str(ver)
    backup_dir: Optional[Path] = None

    try:
        feed.safe_extract_zip(wheel_path, tmp_dir)
        if not (tmp_dir / PKG_NAME / "tool.json").is_file():
            raise DevkitError(f"açılan wheel içinde {PKG_NAME}/tool.json bulunamadı")

        if target_dir.exists():
            backup_dir = tdir / f".bak-{secrets.token_hex(6)}"
            os.replace(target_dir, backup_dir)
        os.replace(tmp_dir, target_dir)
        _atomic_write_text(tdir / "current", str(target_dir.resolve()) + "\n")
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        _prune_old_versions(tdir, target_dir)
        return ver, target_dir
    except Exception:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
            try:
                os.replace(backup_dir, target_dir)
            except OSError:
                pass
        raise


def install(
    *,
    version: Optional[str] = None,
    channel: str = "stable",
    from_file: Optional[Path] = None,
    home: Optional[Path] = None,
    vsix: bool = False,
    run: Optional[Callable[..., Any]] = None,
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> dict[str, Any]:
    """DevKit (Prism) kurar. `SHA256SUMS` her durumda zorunludur."""
    if from_file is not None:
        whl_path = Path(from_file).resolve()
        if not whl_path.is_file():
            raise DevkitError(f"wheel dosyası bulunamadı: {whl_path}")
        sums_path = whl_path.parent / "SHA256SUMS"
        if not sums_path.is_file():
            raise DevkitError(f"SHA256SUMS zorunlu ancak bulunamadı: {sums_path}")
        sums = feed.parse_sums(sums_path.read_text(encoding="utf-8"))
        if whl_path.name not in sums:
            raise DevkitError(f"SHA256SUMS içinde '{whl_path.name}' girdisi yok")
        _verify_file_sha256(whl_path, sums[whl_path.name])
        ver, target_dir = _install_wheel_into_home(
            whl_path,
            expected_version=None,
            home=home,
            spectra_version=spectra_version,
            protocol=protocol,
        )
        return {"version": str(ver), "path": str(target_dir), "vsix_installed": False}

    url = home_mod.feed_url("devkit", home=home)
    raw_releases = feed.get_json(url)
    releases = feed.parse_releases(raw_releases, channel=channel)

    if version is not None:
        want = Version.parse(version, allow_v=True)
        releases = [r for r in releases if r.version == want]
        if not releases:
            raise DevkitError(f"istenen DevKit sürümü bulunamadı: {version}")

    rel, _manifest = choose(releases, spectra_version=spectra_version, protocol=protocol)

    if "SHA256SUMS" not in rel.assets:
        raise DevkitError(f"{rel.tag} yayınında SHA256SUMS eksik — kurulum reddedildi")
    sums_text = feed.http_get(rel.assets["SHA256SUMS"]).decode("utf-8")
    sums = feed.parse_sums(sums_text)

    whl_asset = _find_asset(rel.assets, ".whl")
    if whl_asset is None:
        raise DevkitError(f"{rel.tag} yayınında .whl dosyası yok")
    whl_name, whl_url = whl_asset
    if whl_name not in sums:
        raise DevkitError(f"SHA256SUMS içinde '{whl_name}' girdisi yok — kurulum reddedildi")

    with tempfile.TemporaryDirectory(prefix="spectra-dk-") as dl_tmp:
        dl_dir = Path(dl_tmp)
        whl_dest = feed.download(whl_url, dl_dir / whl_name, sha256=sums[whl_name])
        ver, target_dir = _install_wheel_into_home(
            whl_dest,
            expected_version=rel.version,
            home=home,
            spectra_version=spectra_version,
            protocol=protocol,
        )
        vsix_installed = False
        if vsix:
            vsix_asset = _find_asset(rel.assets, ".vsix")
            if vsix_asset is not None:
                vname, vurl = vsix_asset
                if vname not in sums:
                    raise DevkitError(f"SHA256SUMS içinde '{vname}' girdisi yok")
                vpath = feed.download(vurl, dl_dir / vname, sha256=sums[vname])
                vsix_installed = _install_vsix(vpath, run=run)
        return {"version": str(ver), "path": str(target_dir), "vsix_installed": vsix_installed}


def status(
    *,
    home: Optional[Path] = None,
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> dict[str, Any]:
    tdir = _tool_dir(home)
    link_p = tools._resolve_link(tdir / "link")
    cur_p = tools._resolve_link(tdir / "current")
    installed = [str(v) for v, _ in _installed_version_dirs(tdir)]

    active = link_p or cur_p
    cur_ver: Optional[str] = None
    compat = {"ok": False, "reason": "kurulu değil"}
    if active is not None and (active / PKG_NAME / "tool.json").is_file():
        try:
            manifest = json.loads((active / PKG_NAME / "tool.json").read_text(encoding="utf-8"))
            cur_ver = str(manifest.get("version") or "") or None
            ok, reason = tools.check_compat(
                manifest, spectra_version=spectra_version, protocol=protocol
            )
            compat = {"ok": ok, "reason": reason}
        except (OSError, json.JSONDecodeError) as exc:
            compat = {"ok": False, "reason": f"bozuk tool.json: {exc}"}

    return {
        "link": str(link_p) if link_p else None,
        "current": str(cur_p) if cur_p else None,
        "current_version": cur_ver,
        "installed": installed,
        "compat": compat,
    }


def update(
    *,
    channel: str = "stable",
    home: Optional[Path] = None,
    vsix: bool = False,
    run: Optional[Callable[..., Any]] = None,
    spectra_version: Optional[str] = None,
    protocol: Optional[int] = None,
) -> dict[str, Any]:
    st = status(home=home, spectra_version=spectra_version, protocol=protocol)
    cur_ver = Version.parse(st["current_version"]) if st["current_version"] else None

    url = home_mod.feed_url("devkit", home=home)
    releases = feed.parse_releases(feed.get_json(url), channel=channel)
    rel, _manifest = choose(releases, spectra_version=spectra_version, protocol=protocol)

    if cur_ver is not None and rel.version <= cur_ver:
        return {"updated": False, "version": str(cur_ver), "latest": str(rel.version)}

    res = install(
        version=str(rel.version),
        channel=channel,
        home=home,
        vsix=vsix,
        run=run,
        spectra_version=spectra_version,
        protocol=protocol,
    )
    return {"updated": True, **res}


def remove(*, home: Optional[Path] = None) -> bool:
    tdir = _tool_dir(home)
    if not tdir.exists():
        return False
    shutil.rmtree(tdir)
    return True


def link(path: Path | str, *, home: Optional[Path] = None) -> Path:
    target = Path(path).expanduser().resolve()
    if not (target / PKG_NAME).is_dir():
        raise DevkitError(f"geçersiz DevKit kaynak yolu ({PKG_NAME}/ bulunamadı): {target}")
    tdir = _tool_dir(home)
    _atomic_write_text(tdir / "link", str(target) + "\n")
    return target


def unlink(*, home: Optional[Path] = None) -> bool:
    lp = _tool_dir(home) / "link"
    if lp.exists() or lp.is_symlink():
        lp.unlink()
        return True
    return False


__all__ = [
    "DevkitError",
    "choose",
    "install",
    "update",
    "remove",
    "link",
    "unlink",
    "status",
    "_install_vsix",
]
