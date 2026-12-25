"""Dev-only: VFS'i 127.0.0.1 üzerinden HTTP ile sunar.

Sayfa Vite'tan (`http://127.0.0.1:PORT`) geldiğinde `res://` / `app://` gibi özel şemalar, WebKit'in
origin/CORS kuralları motor sürümüne ve dağıtıma göre değiştiği için kırılgandır. Bridge bu durumda
`res://x` → `http://127.0.0.1:<port>/<token>/res/x` olarak yeniden yazar; düz cross-origin HTTP + CORS
her motorda aynı davranır. Üretimde kullanılmaz (üretim sayfası zaten `app://` kökenlidir).
Yol önekindeki rastgele token, başka yerel süreçlerin/sayfaların tahmin edip okumasını zorlaştırır.
"""
from __future__ import annotations

import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .vfs import VFS


class DevResourceServer:
    def __init__(self, vfs: VFS):
        self.vfs, self.token = vfs, secrets.token_urlsafe(9)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _serve(self, method: str):
                path = urlsplit(self.path).path
                prefix = f"/{outer.token}/"
                parts = path[len(prefix):].split("/", 1) if path.startswith(prefix) else []
                if len(parts) != 2 and method != "OPTIONS" or (parts and parts[0] not in ("app", "res")):
                    self.send_response(403); self.end_headers(); return
                hdrs = {k: v for k, v in self.headers.items()}
                r = vfs.handle("http://x.invalid/", "OPTIONS") if method == "OPTIONS" else \
                    vfs.handle(f"{parts[0]}://localhost/{parts[1]}", method, hdrs)
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() != "content-security-policy": self.send_header(k, v)
                if "Content-Length" not in r.headers: self.send_header("Content-Length", str(len(r.body)))
                self.end_headers()
                if method != "HEAD": self.wfile.write(r.body)
            def do_GET(self): self._serve("GET")
            def do_HEAD(self): self._serve("HEAD")
            def do_OPTIONS(self): self._serve("OPTIONS")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}/{self.token}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name="fw-devres").start()

    @property
    def scheme_map(self) -> dict:
        return {"res://": self.base + "res/", "app://localhost/": self.base + "app/"}

    def close(self) -> None:
        self.httpd.shutdown()
