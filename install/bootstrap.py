#!/usr/bin/env python3
"""Spectra kurucu (yalnız Python >=3.10 stdlib).

Kullanım:
  python3 bootstrap.py [--channel stable|beta] [--home DIR] [--from-file WHL] [--modify-path]

Güvenlik:
- SHA256SUMS zorunludur; özet eksik veya uyuşmazsa venv OLUŞTURULMAZ.
- Kabuk profilini (`~/.bashrc`/`~/.zshrc`) varsayılan olarak DEĞİŞTİRMEZ (`--modify-path` gerekir).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

OWNER = "SIRIUS-B1T3"
PLACEHOLDER = "__OWN" + "ER__"
REPO = "spectra"
API_BASE = "https://api.github.com"
ALLOWED_SCHEMES = {"https", "http", "file"}


def _spectra_home(override: str | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    env = os.environ.get("SPECTRA_HOME", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(base) / "Spectra").resolve()
    return (Path.home() / ".spectra").resolve()


def _resolve_owner() -> str:
    env = os.environ.get("SPECTRA_OWNER", "").strip()
    if env:
        return env
    if OWNER and OWNER != PLACEHOLDER:
        return OWNER
    raise SystemExit("[install] GitHub sahibi tanımlı değil (SPECTRA_OWNER ayarlayın).")


def _http_get(url: str) -> bytes:
    scheme = urllib.parse.urlparse(url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SystemExit(f"[install] izin verilmeyen URL şeması: {scheme!r}")
    req = urllib.request.Request(url, headers={"User-Agent": "spectra-bootstrap/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _parse_sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", s)
        if not m:
            raise SystemExit(f"[install] geçersiz SHA256SUMS satırı: {line!r}")
        out[m.group(2).strip()] = m.group(1).lower()
    return out


def _pick_release(releases: list[dict], channel: str) -> dict:
    for r in releases:
        if not isinstance(r, dict) or r.get("draft"):
            continue
        if r.get("prerelease") and channel != "beta":
            continue
        return r
    raise SystemExit(f"[install] '{channel}' kanalında uygun sürüm bulunamadı.")


def _acquire_verified_wheel(args, tmp_dir: Path) -> Path:
    if args.from_file:
        whl = Path(args.from_file).expanduser().resolve()
        if not whl.is_file():
            raise SystemExit(f"[install] wheel bulunamadı: {whl}")
        sums_path = whl.parent / "SHA256SUMS"
        if not sums_path.is_file():
            raise SystemExit(f"[install] SHA256SUMS zorunlu ancak yok: {sums_path}")
        sums = _parse_sums(sums_path.read_text(encoding="utf-8"))
        if whl.name not in sums:
            raise SystemExit(f"[install] SHA256SUMS içinde '{whl.name}' yok.")
        if _sha256_file(whl) != sums[whl.name]:
            raise SystemExit(f"[install] SHA-256 uyuşmazlığı: {whl.name}")
        return whl

    feed_url = os.environ.get("SPECTRA_FEED_CORE", "").strip()
    if not feed_url:
        feed_url = f"{API_BASE}/repos/{_resolve_owner()}/{REPO}/releases"
    releases = json.loads(_http_get(feed_url).decode("utf-8"))
    rel = _pick_release(releases, args.channel)
    assets = {a["name"]: a["browser_download_url"] for a in (rel.get("assets") or []) if "name" in a and "browser_download_url" in a}
    if "SHA256SUMS" not in assets:
        raise SystemExit("[install] yayında SHA256SUMS yok — kurulum reddedildi.")
    sums = _parse_sums(_http_get(assets["SHA256SUMS"]).decode("utf-8"))
    whl_name = next((n for n in assets if n.endswith(".whl")), None)
    if not whl_name or whl_name not in sums:
        raise SystemExit("[install] yayında doğrulanabilir .whl yok — kurulum reddedildi.")
    whl_path = tmp_dir / whl_name
    whl_path.write_bytes(_http_get(assets[whl_name]))
    if _sha256_file(whl_path) != sums[whl_name]:
        whl_path.unlink(missing_ok=True)
        raise SystemExit(f"[install] SHA-256 uyuşmazlığı ({whl_name}) — kurulum reddedildi.")
    return whl_path


def _modify_unix_path(bin_dir: Path, home_dir: Path | None = None, shell: str | None = None) -> Path | None:
    if sys.platform == "win32":
        return None
    home = home_dir or Path.home()
    sh_name = Path(shell if shell is not None else os.environ.get("SHELL", "")).name
    if sh_name == "fish":
        rc = home / ".config" / "fish" / "config.fish"
        rc.parent.mkdir(parents=True, exist_ok=True)
        txt = rc.read_text(encoding="utf-8", errors="ignore") if rc.is_file() else ""
        if str(bin_dir) not in txt:
            rc.write_text(txt + f'\nfish_add_path "{bin_dir}"\n', encoding="utf-8")
            print(f"[install] PATH eklendi → {rc}")
        return rc

    line = f'\nexport PATH="{bin_dir}:$PATH"\n'
    preferred = ".zshrc" if sh_name == "zsh" else ".bashrc" if sh_name == "bash" else None
    candidates = [preferred] if preferred else []
    for name in (".zshrc", ".bashrc", ".profile"):
        if name not in candidates:
            candidates.append(name)

    target: Path | None = None
    for name in candidates:
        rc = home / name
        if rc.is_file():
            target = rc
            break
    if target is None and preferred:
        target = home / preferred
    if target is None:
        return None
    txt = target.read_text(encoding="utf-8", errors="ignore") if target.is_file() else ""
    if str(bin_dir) not in txt:
        target.write_text(txt + line, encoding="utf-8")
        print(f"[install] PATH eklendi → {target}")
    return target


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 10):
        raise SystemExit(f"[install] Python >= 3.10 gerekir (mevcut: {sys.version.split()[0]})")
    ap = argparse.ArgumentParser(prog="spectra-bootstrap")
    ap.add_argument("--channel", default="stable", choices=["stable", "beta"])
    ap.add_argument("--home", help="Spectra kök dizini (varsayılan: ~/.spectra)")
    ap.add_argument("--from-file", help="yerel .whl dosyasından kur (yanında SHA256SUMS zorunlu)")
    ap.add_argument("--modify-path", action="store_true", help="(Unix) kabuk profiline bin/ ekle")
    args = ap.parse_args(argv)

    home = _spectra_home(args.home)
    with tempfile.TemporaryDirectory(prefix="spectra-inst-") as td:
        # Önce wheel'i doğrula — hata olursa venv OLUŞTURULMAZ!
        whl = _acquire_verified_wheel(args, Path(td))

        venv_dir = home / "venv"
        if not venv_dir.is_dir():
            subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)

        vpy = venv_dir / ("Scripts" if sys.platform == "win32" else "bin") / ("python.exe" if sys.platform == "win32" else "python")
        subprocess.run([str(vpy), "-m", "pip", "install", "--upgrade", "--no-deps", str(whl)], check=True)

        bin_dir = home / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        src_bin = venv_dir / ("Scripts" if sys.platform == "win32" else "bin") / ("spectra.exe" if sys.platform == "win32" else "spectra")
        dst_bin = bin_dir / src_bin.name
        if dst_bin.exists() or dst_bin.is_symlink():
            dst_bin.unlink()
        try:
            dst_bin.symlink_to(src_bin)
        except OSError:
            shutil.copy2(src_bin, dst_bin)

        # -I ile izole sürüm raporu (yerel dizindeki spectra/ gölgeleyemesin)
        ver = subprocess.check_output(
            [str(vpy), "-I", "-m", "spectra.cli", "--version"],
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
        is_tr = (os.environ.get("SPECTRA_LANG") or os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower().startswith("tr")
        if sys.platform == "win32" and not os.environ.get("SPECTRA_LANG"):
            try:
                import ctypes
                is_tr = (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0xFF) == 0x1F
            except Exception:
                pass
        print(f"✔ {'kuruldu' if is_tr else 'installed'}: spectra {ver} -> {dst_bin}")
        if args.modify_path:
            _modify_unix_path(bin_dir)
        elif sys.platform == "win32":
            lbl = "ipucu (PATH)" if is_tr else "hint (PATH)"
            print(f'  {lbl} CMD:        setx PATH "%PATH%;{bin_dir}"')
            print(f'  {lbl} PowerShell: [Environment]::SetEnvironmentVariable("Path", $env:Path + ";{bin_dir}", "User")')
        else:
            lbl = "ipucu (PATH)" if is_tr else "hint (PATH)"
            print(f'  {lbl}: export PATH="{bin_dir}:$PATH"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
