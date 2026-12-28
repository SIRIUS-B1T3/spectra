"""Mobil sürücü (Android WebView / iOS WKWebView): yerel loopback HTTP + SSE köprüsü (sıfır dış bağımlılık).

Nasıl çalışır?
  1. Yalnız `127.0.0.1:<rastgele_port>` üzerinde oturum token'ıyla korunan hafif bir `ThreadingHTTPServer` açar.
  2. `/app/<yol>` → VFS `app://` (HTML sayfalarının `<head>` başına `init_script` + `__SPECTRA_MOBILE__` enjekte edilir).
  3. `/res/<yol>` → VFS `res://` (HTTP Range destekli).
  4. `POST /_fw/rpc` (`X-FW-Token` zorunlu) → `handler.on_message(body)` (JSON-RPC 2.0).
  5. `GET /_fw/events?token=<token>` → SSE (Server-Sent Events) akışı ile Python → JS olayları ve RPC yanıtları.

Android (Kotlin WebView) ve iOS (Swift WKWebView) kabukları yalnızca gömülü Python'u başlatıp
`driver.entry_url` adresini WebView'da açar. Aynı sürücü Linux/Windows/macOS'ta `FW_DRIVER=android`
ile doğrudan tarayıcıda ve CI testlerinde de doğrulanabilir.
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from .base import Driver, DriverHandler, WindowConfig


def _inject_mobile_head(html_bytes: bytes, base_url: str, token: str, init_script: str) -> bytes:
    cfg = json.dumps({"base": base_url, "token": token})
    tag = f"<script>window.__SPECTRA_MOBILE__={cfg};\n{init_script}\n</script>"
    txt = html_bytes.decode("utf-8", errors="replace")
    low = txt.lower()
    idx = low.find("<head>")
    if idx != -1:
        pos = idx + len("<head>")
        return (txt[:pos] + tag + txt[pos:]).encode("utf-8")
    return (tag + txt).encode("utf-8")


class MobileWebViewDriver(Driver):
    """Android / iOS yerel WebView kabuğu için loopback HTTP + SSE sürücüsü."""

    tray_available = False

    def __init__(self, cfg: WindowConfig, handler: DriverHandler, *, mobile_os: str = "android"):
        super().__init__(cfg, handler)
        self.platform = mobile_os
        self._bridge_token = secrets.token_urlsafe(24)
        self._srv: Optional[ThreadingHTTPServer] = None
        self._srv_thread: Optional[threading.Thread] = None
        self._stop_evt = threading.Event()
        self._clients_lock = threading.Lock()
        self._clients: list[queue.SimpleQueue] = []
        self._port = 0
        self.entry_url = ""
        self.scheme_map: dict[str, str] = {}

    def _auth_ok(self, provided: str) -> bool:
        return bool(provided) and hmac.compare_digest(provided, self._bridge_token)

    def _broadcast_sse(self, event_name: str, data: str) -> None:
        payload = f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")
        with self._clients_lock:
            for q in list(self._clients):
                q.put(payload)

    def create(self) -> None:
        drv = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _send(self, status: int, body: bytes, ctype: str = "application/octet-stream", extra: Optional[dict] = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if extra:
                    for k, v in extra.items():
                        if k.lower() not in ("content-type", "content-length", "transfer-encoding"):
                            self.send_header(k, str(v))
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                if path == "/_fw/health":
                    out = json.dumps({"ok": True, "platform": drv.platform, "url": drv.entry_url}).encode("utf-8")
                    self._send(200, out, "application/json")
                    return
                if path == "/_fw/events":
                    qs = urllib.parse.parse_qs(parsed.query)
                    tok = (qs.get("token") or [""])[0]
                    if not drv._auth_ok(tok):
                        self._send(403, b"forbidden", "text/plain")
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    q: queue.SimpleQueue = queue.SimpleQueue()
                    with drv._clients_lock:
                        drv._clients.append(q)
                    try:
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while not drv._stop_evt.is_set():
                            try:
                                chunk = q.get(timeout=0.5)
                            except queue.Empty:
                                continue
                            if chunk is None:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    except OSError:
                        pass
                    finally:
                        with drv._clients_lock:
                            if q in drv._clients:
                                drv._clients.remove(q)
                    return

                if path.startswith("/app/"):
                    vfs_url = "app://localhost/" + path[5:]
                elif path == "/" or path == "/app":
                    vfs_url = "app://localhost/index.html"
                elif path.startswith("/res/"):
                    vfs_url = "res://" + path[5:]
                else:
                    self._send(404, b"not found", "text/plain")
                    return

                hdrs = {k: v for k, v in self.headers.items() if k.lower() in ("range", "accept")}
                resp = drv.handler.on_resource(vfs_url, "GET", hdrs)
                if resp is None:
                    self._send(404, b"not found", "text/plain")
                    return
                body = resp.body
                ctype = resp.headers.get("Content-Type", "application/octet-stream")
                if vfs_url.startswith("app://") and "text/html" in ctype.lower():
                    body = _inject_mobile_head(body, f"http://127.0.0.1:{drv._port}", drv._bridge_token, drv.cfg.init_script)
                self._send(resp.status, body, ctype, resp.headers)

            def do_POST(self):
                if self.path != "/_fw/rpc":
                    self._send(404, b"not found", "text/plain")
                    return
                tok = self.headers.get("X-FW-Token", "")
                if not drv._auth_ok(tok):
                    self._send(403, b"forbidden", "text/plain")
                    return
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n).decode("utf-8", errors="replace") if n > 0 else ""
                drv.dispatch(lambda: drv.handler.on_message(raw))
                self._send(202, b'{"accepted":true}', "application/json")

        port = int(os.environ.get("FW_MOBILE_PORT", "0") or "0")
        self._srv = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._port = int(self._srv.server_address[1])
        base = f"http://127.0.0.1:{self._port}"
        self.scheme_map = {"app://localhost/": f"{base}/app/", "res://": f"{base}/res/"}
        self.entry_url = f"{base}/app/index.html"
        os.environ["FW_MOBILE_URL"] = self.entry_url
        self._srv_thread = threading.Thread(target=self._srv.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True, name="fw-mobile-http")
        self._srv_thread.start()

    def run(self) -> None:
        self.main_thread = threading.get_ident()
        while not self._stop_evt.wait(0.02):
            self._drain()

    def _wake(self) -> None:
        pass

    def quit(self) -> None:
        self._stop_evt.set()
        with self._clients_lock:
            for q in list(self._clients):
                q.put(None)
        if self._srv:
            try:
                self._srv.shutdown()
                self._srv.server_close()
            except Exception:
                pass
            self._srv = None

    def navigate(self, url: str) -> None:
        self.entry_url = url

    def eval_js(self, js: str) -> None:
        self._broadcast_sse("eval", json.dumps(js))

    def post_message(self, text: str) -> None:
        self._broadcast_sse("msg", text)

    # Mobil pencerede masaüstü pencere API'leri güvenli no-op'tur
    def set_title(self, t: str) -> None: pass
    def minimize(self) -> None: pass
    def set_maximized(self, on: bool) -> None: pass
    def set_fullscreen(self, on: bool) -> None: pass
    def set_size(self, w: int, h: int) -> None: pass
    def show(self, visible: bool = True) -> None: pass
    def focus(self) -> None: pass
    def close(self) -> None:
        self.handler.on_closing()
        self.quit()
    def start_drag(self) -> None: pass
    def start_resize(self, edge: str) -> None: pass


__all__ = ["MobileWebViewDriver"]
