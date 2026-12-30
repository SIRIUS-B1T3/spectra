"""Güvenli HTTP indirme, SHA-256 doğrulama, güvenli zip açma ve GitHub sürüm çözümleme."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..core.semver import SemVerError, Version

ALLOWED_SCHEMES: set[str] = {"https", "http", "file"}
TOKEN_HOSTS: set[str] = {"api.github.com"}
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CHUNK_SIZE = 65536


class FeedError(RuntimeError):
    """Besleme, indirme, doğrulama veya arşiv güvenliği hatası."""


def _check_scheme(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise FeedError(f"izin verilmeyen URL şeması: {scheme!r} ({url!r})")
    return parsed


def _resolve_token(token: Optional[str]) -> Optional[str]:
    if token is not None:
        t = token.strip()
        return t or None
    for env_key in ("SPECTRA_GITHUB_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    return None


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Farklı ana makineye yönlendirmede `Authorization` başlığını düşürür ve şema beyaz listesini zorlar."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_parsed = urllib.parse.urlparse(req.full_url)
        new_abs = urllib.parse.urljoin(req.full_url, newurl)
        new_parsed = _check_scheme(new_abs)

        new_req = super().redirect_request(req, fp, code, msg, headers, new_abs)
        if new_req is None:
            return None

        if old_parsed.netloc.lower() != new_parsed.netloc.lower():
            for hdr_dict in (new_req.headers, new_req.unredirected_hdrs):
                for k in list(hdr_dict.keys()):
                    if k.lower() == "authorization":
                        hdr_dict.pop(k, None)
        return new_req


def _build_request(url: str, *, token: Optional[str] = None) -> urllib.request.Request:
    parsed = _check_scheme(url)
    req = urllib.request.Request(url, headers={"User-Agent": "spectra-dist/1.0"})
    tok = _resolve_token(token)
    if tok and parsed.netloc.lower() in {h.lower() for h in TOKEN_HOSTS}:
        req.add_header("Authorization", f"Bearer {tok}")
    return req


def _open(url: str, *, token: Optional[str] = None, timeout: float = 30.0):
    req = _build_request(url, token=token)
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    try:
        return opener.open(req, timeout=timeout)
    except FeedError:
        raise
    except urllib.error.HTTPError as exc:
        raise FeedError(f"HTTP {exc.code}: {url}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise FeedError(f"ağ/dosya hatası ({url}): {exc}") from exc


def http_get(
    url: str,
    *,
    token: Optional[str] = None,
    max_bytes: int = 16 * 1024 * 1024,
    timeout: float = 30.0,
) -> bytes:
    """URL'yi okur; `max_bytes` aşılırsa `FeedError` fırlatır."""
    with _open(url, token=token, timeout=timeout) as resp:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = resp.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise FeedError(f"boyut sınırı aşıldı (> {max_bytes} bayt): {url}")
            chunks.append(chunk)
        return b"".join(chunks)


def get_json(
    url: str,
    *,
    token: Optional[str] = None,
    max_bytes: int = 16 * 1024 * 1024,
    timeout: float = 30.0,
) -> Any:
    raw = http_get(url, token=token, max_bytes=max_bytes, timeout=timeout)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError(f"geçersiz JSON yanıtı ({url}): {exc}") from exc


def download(
    url: str,
    dest: Path,
    *,
    sha256: str,
    max_bytes: int = 200 * 1024 * 1024,
    token: Optional[str] = None,
    timeout: float = 60.0,
) -> Path:
    """URL'yi geçici dosyaya akıtarak SHA-256 doğrular ve atomik olarak `dest`'e taşır.

    Herhangi bir hata durumunda ne `dest` ne de geçici dosya bırakılır.
    """
    expected = (sha256 or "").strip().lower()
    if not _HEX64_RE.match(expected):
        raise FeedError(f"geçersiz beklenen SHA-256 özeti: {sha256!r}")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".dl-",
            suffix=".tmp",
            dir=str(dest.parent),
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            digest = hashlib.sha256()
            total = 0
            with _open(url, token=token, timeout=timeout) as resp:
                while True:
                    chunk = resp.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise FeedError(f"indirme boyut sınırı aşıldı (> {max_bytes} bayt): {url}")
                    digest.update(chunk)
                    fh.write(chunk)
            fh.flush()
            os.fsync(fh.fileno())

        actual = digest.hexdigest().lower()
        if actual != expected:
            raise FeedError(
                f"SHA-256 uyuşmazlığı ({url}): beklenen={expected}, gerçek={actual}"
            )
        os.replace(tmp_path, dest)
        tmp_path = None
        return dest
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def parse_sums(text: str) -> dict[str, str]:
    """`SHA256SUMS` biçimini (`<hex>  <ad>` veya `<hex> *<ad>`) çözümler."""
    out: dict[str, str] = {}
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if not m:
            raise FeedError(f"geçersiz SHA256SUMS satırı ({lineno}): {raw_line!r}")
        digest, name = m.group(1).lower(), m.group(2).strip()
        if not name:
            raise FeedError(f"SHA256SUMS dosya adı boş ({lineno})")
        out[name] = digest
    return out


def _validate_zip_member(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not name or "\\" in name:
        raise FeedError(f"güvensiz zip yolu (ters eğik çizgi/boş): {name!r}")
    if name.startswith("/") or _DRIVE_RE.match(name):
        raise FeedError(f"güvensiz mutlak/sürücü zip yolu: {name!r}")
    mode = (info.external_attr >> 16) & 0o170000
    if mode == stat.S_IFLNK:
        raise FeedError(f"zip içinde sembolik bağ yasak: {name!r}")
    parts = [p for p in name.split("/") if p]
    if any(p == ".." for p in parts):
        raise FeedError(f"zip-slip ('..') tespit edildi: {name!r}")
    return name


def safe_extract_zip(
    zip_path: Path,
    dest: Path,
    *,
    max_files: int = 10000,
    max_total: int = 512 * 1024 * 1024,
) -> Path:
    """Zip arşivini **hiçbir şey yazmadan önce** tüm girdileri doğrulayarak güvenli açar."""
    zip_path = Path(zip_path)
    dest = Path(dest)
    dest_resolved = dest.resolve()

    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except (OSError, zipfile.BadZipFile) as exc:
        raise FeedError(f"geçersiz zip arşivi ({zip_path}): {exc}") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise FeedError(f"zip dosya sayısı sınırı aşıldı ({len(infos)} > {max_files})")

        total_size = 0
        validated: list[tuple[zipfile.ZipInfo, Path]] = []
        for info in infos:
            name = _validate_zip_member(info)
            total_size += max(0, info.file_size)
            if total_size > max_total:
                raise FeedError(f"zip toplam boyut sınırı aşıldı (> {max_total} bayt)")
            target = (dest_resolved / name).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise FeedError(f"hedef dizin dışına taşan zip yolu: {name!r}")
            validated.append((info, target))

        # Doğrulama tamamen geçtikten SONRA diske yaz
        dest.mkdir(parents=True, exist_ok=True)
        for info, target in validated:
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    buf = src.read(_CHUNK_SIZE)
                    if not buf:
                        break
                    dst.write(buf)
    return dest


@dataclass(frozen=True)
class Release:
    tag: str
    version: Version
    prerelease: bool
    assets: dict[str, str]
    notes: str = ""
    html_url: str = ""


def parse_releases(data: Any, channel: str = "stable") -> list[Release]:
    """GitHub releases JSON listesini çözümler; taslakları, SemVer-olmayanları ve kanal-dışını eler."""
    if channel not in ("stable", "beta"):
        raise ValueError(f"bilinmeyen kanal: {channel!r} (geçerli: 'stable', 'beta')")
    if not isinstance(data, list):
        raise FeedError("releases yanıtı liste olmalı")

    out: list[Release] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if item.get("draft"):
            continue
        tag = str(item.get("tag_name") or "").strip()
        if not tag:
            continue
        try:
            ver = Version.parse(tag, allow_v=True)
        except SemVerError:
            continue
        is_pre = bool(item.get("prerelease")) or ver.is_prerelease
        if is_pre and channel != "beta":
            continue
        assets: dict[str, str] = {}
        for a in item.get("assets") or []:
            if isinstance(a, dict):
                aname = str(a.get("name") or "").strip()
                aurl = str(a.get("browser_download_url") or "").strip()
                if aname and aurl:
                    assets[aname] = aurl
        notes = str(item.get("body") or "").strip()
        html_url = str(item.get("html_url") or "").strip()
        out.append(Release(tag=tag, version=ver, prerelease=is_pre, assets=assets, notes=notes, html_url=html_url))

    out.sort(key=lambda r: r.version, reverse=True)
    return out


__all__ = [
    "ALLOWED_SCHEMES",
    "TOKEN_HOSTS",
    "FeedError",
    "Release",
    "http_get",
    "get_json",
    "download",
    "parse_sums",
    "safe_extract_zip",
    "parse_releases",
]
