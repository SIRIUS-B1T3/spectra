"""Sanal Dosya Sistemi: `app://localhost/…` (UI) ve `res://…` (kaynaklar).

Kaynak türleri (hepsi aynı arayüzden, TEMBEL (lazy) okunur — arşiv asla bütün olarak RAM'e yığılmaz):
  * embedded : küçük/çekirdek UI. Üretimde (a) ikilinin sonuna eklenmiş ham zip (`mount_zipfile`) ya da
               (b) derlenen `_fw_embedded` modülündeki Base64 blob (`mount_blob`) → RAM'den servis.
  * package  : ağır varlıklar (video/ses/model). Yanda duran `<alias>.pak` (STORED zip); yalnız istenen bayt
               aralığı `seek+read` ile diskten okunur (`mount_pak`).
  * copy     : gerçek dosya sistemi dizini (kullanıcı düzenleyebilir) (`mount_dir`).
Geliştirmede hepsi canlı dizin olarak bağlanır.

Windows/WebView2'de özel şemalar güvenilir değildir → `https://app.localhost/` ve `https://res.localhost/`
sanal host'larına eşlenir; bu modül her iki biçimi de çözer.
"""
from __future__ import annotations

import base64
import difflib
import io
import json
import mimetypes
import os
import posixpath
import re
import struct
import sys
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import unquote, urlsplit

SCHEMES = ("app", "res")
_HOSTS = {"app.localhost": "app", "res.localhost": "res"}
_MIME = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8",
         ".json": "application/json", ".wasm": "application/wasm", ".svg": "image/svg+xml", ".webp": "image/webp",
         ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".map": "application/json",
         ".webmanifest": "application/manifest+json", ".sql": "text/plain; charset=utf-8", ".md": "text/markdown",
         ".txt": "text/plain; charset=utf-8", ".ico": "image/x-icon", ".mp4": "video/mp4", ".webm": "video/webm",
         ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav", ".m4a": "audio/mp4"}
_NOCOMPRESS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff", ".woff2", ".mp4", ".webm", ".zip", ".gz", ".mp3", ".ogg", ".m4a",
               ".mov", ".mkv", ".avif", ".bin", ".onnx", ".pak"}
RANGE_CHUNK = 8 * 1024 * 1024        # disk destekli (lazy) kaynaklarda tek Range yanıtının üst sınırı → bellek tavanı

DEFAULT_CSP = ("default-src 'self' app: res: data: blob: https://app.localhost https://res.localhost; "
               "script-src 'self' app: https://app.localhost 'wasm-unsafe-eval'; "
               "style-src 'self' app: https://app.localhost 'unsafe-inline'; "
               "img-src 'self' app: res: data: blob: https://app.localhost https://res.localhost; "
               "media-src 'self' app: res: blob: https://app.localhost https://res.localhost; "
               "connect-src 'self' app: res: https: http: ws: wss:; object-src 'none'; base-uri 'self'")


@dataclass
class Response:
    status: int = 200
    headers: dict = field(default_factory=dict)
    body: bytes = b""


def guess_mime(path: str) -> str:
    ext = posixpath.splitext(path)[1].lower()
    return _MIME.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"


# ----------------------------------------------------------------------------- paketleme
def pack(entries: dict[str, bytes], store_all: bool = False) -> bytes:
    """{'app/index.html': b'…', 'res/x.png': b'…'} -> zip blob (bellekte)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in sorted(entries):
            ext = posixpath.splitext(name)[1].lower()
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), entries[name],
                       zipfile.ZIP_STORED if (store_all or ext in _NOCOMPRESS) else zipfile.ZIP_DEFLATED, 6)
    return buf.getvalue()


def build_pak(out: Path, files: dict[str, Path]) -> None:
    """Dosyaları RAM'e yüklemeden (akış) STORED zip olarak `.pak`'a yazar → her üye diskten doğrudan aranabilir."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            z.write(files[name], name, compress_type=zipfile.ZIP_STORED)


def _is_compiled() -> bool:
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def real_executable() -> Path:
    """Nuitka standalone `sys.executable`'ı sahte `<dizin>/python` yapabildiğinden gerçek çalıştırılabilir yolu döner."""
    env = os.environ.get("FW_EXE_PATH")
    if env:
        return Path(env).resolve()
    if sys.platform.startswith("linux"):
        try:
            p = Path(os.path.realpath("/proc/self/exe"))
            if p.is_file():
                return p
        except OSError:
            pass
    if sys.argv and sys.argv[0]:
        try:
            p = Path(sys.argv[0]).resolve()
            if p.is_file():
                return p
        except OSError:
            pass
    return Path(sys.executable).resolve()


def app_dir() -> Path:
    """Çalıştırılabilirin bulunduğu dizin (yan dosyalar: .pak, copy dizinleri)."""
    env = os.environ.get("FW_APP_DIR")
    if env: return Path(env)
    return real_executable().parent if _is_compiled() else Path(sys.argv[0] or ".").resolve().parent


def load_embedded() -> Optional[bytes]:
    """Derleyicinin ürettiği `_fw_embedded` modülündeki Base64 blob'u çözer (yoksa None).
    Parça parça çözülür (tek dev string birleştirmesi yok) ve çözüm sonrası Base64 sabitleri serbest bırakılır."""
    try:
        import _fw_embedded as m  # type: ignore
    except ImportError:
        return None
    blob = b"".join(base64.b64decode(p) for p in m.BLOB_PARTS)           # parça boyutu 4'ün katı → güvenle bağımsız çözülür
    try:
        m.BLOB_PARTS = ()
        sys.modules.pop("_fw_embedded", None)
    except Exception:
        pass
    return blob


def open_appended(path: str | os.PathLike) -> Optional[tuple[zipfile.ZipFile, io.BufferedReader]]:
    """İkilinin SONUNA eklenmiş ham zip'i açar (yalnız merkezi dizin okunur; içerik belleğe alınmaz)."""
    try:
        f = open(path, "rb")
        zf = zipfile.ZipFile(f)
    except (OSError, zipfile.BadZipFile):
        return None
    if "app/__manifest__.json" not in zf.NameToInfo:
        f.close(); return None
    return zf, f


def appended_candidate() -> Optional[str]:
    env = os.environ.get("FW_EXE_PATH")
    if env: return env
    return str(real_executable()) if _is_compiled() else None


def normalize(path: str) -> Optional[str]:
    p = unquote(path).replace("\\", "/")
    if "\x00" in p: return None
    parts = [s for s in p.split("/") if s not in ("", ".")]
    if ".." in parts: return None                       # path traversal reddi
    return "/".join(parts)


# ----------------------------------------------------------------------------- kaynak soyutlaması
class _Src:
    lazy = False                                         # True: disk destekli → Range yanıtları RANGE_CHUNK ile sınırlanır
    size = 0
    def read(self, a: int = 0, b: Optional[int] = None) -> bytes: raise NotImplementedError
    def real_path(self) -> Optional[Path]: return None
    def open(self) -> io.BufferedIOBase: return io.BytesIO(self.read())


class _Mem(_Src):
    def __init__(self, data: bytes): self.data, self.size = data, len(data)
    def read(self, a=0, b=None): return self.data if (a == 0 and b is None) else self.data[a:b]


class _File(_Src):
    lazy = True
    def __init__(self, p: Path): self._p, self.size = p, p.stat().st_size
    def read(self, a=0, b=None):
        with open(self._p, "rb") as f:
            f.seek(a); return f.read(-1 if b is None else max(0, b - a))
    def real_path(self): return self._p
    def open(self): return open(self._p, "rb")


class _SliceReader(io.RawIOBase):
    """Zip üyesi (STORED) için seek edilebilir akış; veri diskten ihtiyaç anında okunur."""
    def __init__(self, mount: "_ZipMount", off: int, size: int): self.m, self.off, self.size, self.pos = mount, off, size, 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos
    def seek(self, n, whence=0):
        self.pos = max(0, min(self.size, n if whence == 0 else self.pos + n if whence == 1 else self.size + n)); return self.pos
    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0: return 0
        buf[:n] = self.m.read_at(self.off + self.pos, n); self.pos += n; return n


class _ZipMount:
    """Zip arşivi (blob / ikiliye eklenmiş / .pak). Merkezi dizin bir kez okunur; üyeler tembel okunur.
    Okuma, TEK kilit altında `seek+read` ile yapılır (Windows'ta os.pread yok); zipfile.read() kullanılmaz."""
    def __init__(self, zf: zipfile.ZipFile, fobj, scheme: Optional[str], prefix: str, lazy: bool):
        self.zf, self.f, self.scheme, self.prefix, self.lazy = zf, fobj, scheme, prefix.strip("/"), lazy
        self.lock = threading.Lock(); self._off: dict[str, int] = {}
        self.infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}

    def read_at(self, off: int, n: int) -> bytes:
        with self.lock:
            self.f.seek(off); return self.f.read(n)

    def data_offset(self, info: zipfile.ZipInfo) -> int:
        o = self._off.get(info.filename)
        if o is None:
            h = self.read_at(info.header_offset, 30)
            if h[:4] != b"PK\x03\x04": raise OSError("zip yerel başlığı bozuk")
            fl, el = struct.unpack("<HH", h[26:30]); o = self._off[info.filename] = info.header_offset + 30 + fl + el
        return o

    def key(self, scheme: str, path: str) -> Optional[str]:
        if self.scheme is None: return f"{scheme}/{path}"                 # blob: 'app/x', 'res/y'
        if scheme != self.scheme: return None
        if self.prefix:
            if not path.startswith(self.prefix + "/"): return None
            return path[len(self.prefix) + 1:]
        return path

    def get(self, scheme: str, path: str) -> Optional["_ZipSrc"]:
        k = self.key(scheme, path)
        info = self.infos.get(k) if k is not None else None
        return _ZipSrc(self, info) if info else None

    def names(self, scheme: str) -> list[str]:
        if self.scheme is None: return [n.split("/", 1)[1] for n in self.infos if n.startswith(scheme + "/")]
        if scheme != self.scheme: return []
        return [(self.prefix + "/" if self.prefix else "") + n for n in self.infos]


class _ZipSrc(_Src):
    def __init__(self, m: _ZipMount, info: zipfile.ZipInfo): self.m, self.info, self.size, self.lazy = m, info, info.file_size, m.lazy
    def read(self, a=0, b=None):
        off, info = self.m.data_offset(self.info), self.info
        if info.compress_type == zipfile.ZIP_STORED:
            end = self.size if b is None else min(b, self.size)
            return self.m.read_at(off + a, max(0, end - a))
        if info.compress_type == zipfile.ZIP_DEFLATED:
            data = zlib.decompressobj(-15).decompress(self.m.read_at(off, info.compress_size))
            return data if (a == 0 and b is None) else data[a:b]
        raise OSError(f"desteklenmeyen zip sıkıştırması: {info.compress_type}")
    def open(self):
        if self.info.compress_type == zipfile.ZIP_STORED: return io.BufferedReader(_SliceReader(self.m, self.m.data_offset(self.info), self.size))
        return io.BytesIO(self.read())


# ----------------------------------------------------------------------------- VFS
class VFS:
    def __init__(self, dev: bool = False, csp: Optional[str] = None, spa_fallback: bool = True):
        self.dev, self.spa_fallback = dev, spa_fallback
        self.csp = csp if csp is not None else (None if dev else DEFAULT_CSP)
        self._virtual: dict[str, tuple[bytes, Optional[str]]] = {}
        self._dirs: list[tuple[str, str, Path]] = []          # (scheme, prefix, root)
        self._zips: list[_ZipMount] = []
        self.max_range_chunk = RANGE_CHUNK
        self.on_missing: Optional[Callable[[str, str, list], None]] = None

    # -- mount API
    def mount_blob(self, blob: bytes) -> None:
        """RAM'deki zip blob'u (Base64 modülünden). `io.BytesIO(bytes)` kopyalamaz (yazılana kadar paylaşır)."""
        bio = io.BytesIO(blob); self._zips.append(_ZipMount(zipfile.ZipFile(bio), bio, None, "", lazy=False))

    def mount_zipfile(self, opened: tuple[zipfile.ZipFile, io.BufferedReader]) -> None:
        """İkiliye eklenmiş zip: merkezi dizin RAM'de, içerik diskte kalır."""
        zf, f = opened; self._zips.append(_ZipMount(zf, f, None, "", lazy=True))

    def mount_pak(self, path: Path, scheme: str = "res", prefix: str = "") -> None:
        f = open(path, "rb"); self._zips.append(_ZipMount(zipfile.ZipFile(f), f, scheme, prefix, lazy=True))

    def mount_dir(self, scheme: str, root: Path, prefix: str = "") -> None:
        self._dirs.insert(0, (scheme, prefix.strip("/"), Path(root)))   # sonradan eklenen öncelikli

    def add_virtual(self, scheme: str, path: str, data: bytes | str, mime: Optional[str] = None) -> None:
        if isinstance(data, str): data = data.encode()
        self._virtual[f"{scheme}/{path.strip('/')}"] = (data, mime)

    # -- arama
    def _find(self, scheme: str, path: str) -> Optional[_Src]:
        key = f"{scheme}/{path}"
        if key in self._virtual: return _Mem(self._virtual[key][0])
        for sch, prefix, root in self._dirs:
            if sch != scheme: continue
            rel = path
            if prefix:
                if not path.startswith(prefix + "/"): continue
                rel = path[len(prefix) + 1:]
            f = (root / rel).resolve()
            try: f.relative_to(root.resolve())
            except ValueError: continue
            if f.is_file(): return _File(f)
        for m in self._zips:
            s = m.get(scheme, path)
            if s: return s
        return None

    def _checked(self, scheme: str, path: str) -> Optional[_Src]:
        p = normalize(path)
        return self._find(scheme, p) if p is not None else None

    def read(self, scheme: str, path: str) -> bytes:
        s = self._checked(scheme, path)
        if s is None: raise FileNotFoundError(f"{scheme}://{path}")
        return s.read()

    def open(self, scheme: str, path: str):
        """Seek edilebilir ikili akış (büyük medya/veri için; tümünü belleğe almaz)."""
        s = self._checked(scheme, path)
        if s is None: raise FileNotFoundError(f"{scheme}://{path}")
        return s.open()

    def real_path(self, scheme: str, path: str) -> Optional[Path]:
        """Kaynak gerçek bir dosyaysa (copy/dev) yolu; gömülü/paketliyse None (ör. sqlite için)."""
        s = self._checked(scheme, path)
        return s.real_path() if s else None

    def exists(self, scheme: str, path: str) -> bool:
        return self._checked(scheme, path) is not None

    def size(self, scheme: str, path: str) -> int:
        s = self._checked(scheme, path)
        if s is None: raise FileNotFoundError(f"{scheme}://{path}")
        return s.size

    def listing(self, scheme: str) -> list[str]:
        names = {k.split("/", 1)[1] for k in self._virtual if k.startswith(scheme + "/")}
        for sch, prefix, root in self._dirs:
            if sch == scheme and root.is_dir():
                names |= {(prefix + "/" if prefix else "") + f.relative_to(root).as_posix()
                          for f in root.rglob("*") if f.is_file() and "node_modules" not in f.parts}
        for m in self._zips: names |= set(m.names(scheme))
        return sorted(names)

    # -- HTTP benzeri servis
    @staticmethod
    def parse_url(url: str) -> Optional[tuple[str, str]]:
        u = urlsplit(url)
        if u.scheme in SCHEMES: scheme, path = u.scheme, (u.path if u.netloc in ("", "localhost") else u.netloc + u.path)
        elif u.scheme in ("http", "https") and u.hostname in _HOSTS: scheme, path = _HOSTS[u.hostname], u.path
        else: return None
        return scheme, path

    def handle(self, url: str, method: str = "GET", headers: Optional[dict] = None) -> Response:
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        parsed = self.parse_url(url)
        base = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
                "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges, Content-Type"}   # fetch() Range yanıtını okuyabilsin
        if parsed is None: return Response(400, base, b"bad url")
        scheme, raw = parsed
        if method == "OPTIONS":
            return Response(204, {**base, "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                                  "Access-Control-Allow-Headers": "*"}, b"")
        path = normalize(raw)
        if path is None: return Response(403, base, b"forbidden")
        if scheme == "app" and path == "": path = "index.html"
        src = self._find(scheme, path)
        if src is None and scheme == "app" and self.spa_fallback and "." not in posixpath.basename(path) \
                and "text/html" in headers.get("accept", "text/html"):
            path, src = "index.html", self._find("app", "index.html")
        if src is None:
            if self.on_missing:
                near = difflib.get_close_matches(path, self.listing(scheme), n=3)
                self.on_missing(scheme, path, near)
            return Response(404, {**base, "Content-Type": "text/plain"}, f"Not found: {scheme}://{path}".encode())
        h = {**base, "Content-Type": guess_mime(path), "Accept-Ranges": "bytes"}
        if self.csp and scheme == "app" and path.endswith(".html"): h["Content-Security-Policy"] = self.csp
        total, status, a, b = src.size, 200, 0, None
        m = re.match(r"bytes=(\d*)-(\d*)$", headers.get("range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1): start, end = int(m.group(1)), int(m.group(2) or total - 1)
            else: start, end = max(total - int(m.group(2)), 0), total - 1
            end = min(end, total - 1)
            if start > end or start >= total: return Response(416, {**h, "Content-Range": f"bytes */{total}"}, b"")
            if src.lazy and m.group(1) and end - start + 1 > self.max_range_chunk:
                end = start + self.max_range_chunk - 1          # sunucu daha az bayt dönebilir (RFC 9110): bellek tavanı
            a, b, status = start, end + 1, 206
            h["Content-Range"] = f"bytes {start}-{end}/{total}"
        n = (b if b is not None else total) - a
        h["Content-Length"] = str(n)
        return Response(status, h, b"" if method == "HEAD" else src.read(a, b))

    def manifest(self) -> dict:
        try: return json.loads(self.read("app", "__manifest__.json"))
        except Exception: return {}
