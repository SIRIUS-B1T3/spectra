"""Platform sürücüleri için soyut pencere API'si."""
from __future__ import annotations

import abc
import dataclasses
import queue
import sys
import threading
from typing import Callable, Optional

from ..core.vfs import Response


@dataclasses.dataclass
class WindowConfig:
    title: str = "App"
    width: int = 1000
    height: int = 700
    min_width: int = 0
    min_height: int = 0
    resizable: bool = True
    decorations: bool = True
    center: bool = True
    devtools: bool = False
    icon: Optional[str] = None
    app_id: str = "spectra.app"
    data_dir: Optional[str] = None            # WebView çerezleri/localStorage vb. kalıcı dizin
    init_script: str = ""                     # bridge (+config) — document-start'ta enjekte edilir
    transparent: bool = False                 # RGBA pencere (yuvarlak köşe için); kompozitör yoksa sessizce kapanır
    linux_backend: str = "auto"               # auto | x11 | wayland
    linux_transparent_clear: bool = False     # saydam pencerede her karede zemini temizle (yalnız artefakt görürseniz; bkz. README)
    linux_gpu: str = "auto"                   # auto | native | compat | software  (WebKitGTK DMABuf/GBM sorunları için)
    allowed_origins: tuple = ()               # ana çerçevede gezinmeye izin verilen origin'ler (dev server vb.)
    webview: dict = dataclasses.field(default_factory=dict)  # spectra.config.json -> webview ayarları ve izinleri


class DriverHandler:
    """App tarafından sağlanır; sürücü bu geri çağrıları GUI thread'inde tetikler."""
    on_message: Callable[[str], None]
    on_resource: Callable[[str, str, dict], Optional[Response]]
    on_closing: Callable[[], None]
    on_navigation_blocked: Callable[[str], None]
    on_close_requested: Callable[[], bool]            # False → pencere kapanmasın, gizlensin (tepsiye)
    on_notification_click: Callable[[int], None]
    on_tray: Callable[[str, Optional[str]], None]     # ("click"|"double-click"|"menu", item_id)


class Driver(abc.ABC):
    # `app://localhost/x` ↔ platformun gerçekten kullandığı URL
    scheme_map: dict[str, str] = {}
    platform = sys.platform
    transparent_active = False
    tray_available = False

    def __init__(self, cfg: WindowConfig, handler: DriverHandler):
        self.cfg, self.handler = cfg, handler
        self.main_thread: Optional[int] = None
        self._q: queue.SimpleQueue = queue.SimpleQueue()
        self.maximized = False

    # -- yaşam döngüsü
    @abc.abstractmethod
    def create(self) -> None: ...
    @abc.abstractmethod
    def run(self) -> None: ...                       # Ana event loop (bloklar)
    @abc.abstractmethod
    def _wake(self) -> None: ...                     # GUI thread'ini uyandır (thread-safe)
    @abc.abstractmethod
    def quit(self) -> None: ...

    # -- içerik
    @abc.abstractmethod
    def navigate(self, url: str) -> None: ...
    @abc.abstractmethod
    def eval_js(self, js: str) -> None: ...
    def post_message(self, text: str) -> None:
        import json
        self.eval_js("window.__spectra__._recv(" + json.dumps(text) + ")")

    # -- çoklu pencere (aynı süreç + paylaşılan WebView ortamı; platform sürücüleri ezer)
    def open_window(self, win_id: str, url: str, *, title: str = "", width: int = 800, height: int = 600,
                    resizable: bool = True, decorations: bool = True, devtools: bool = False) -> bool:
        return False

    def close_window(self, win_id: str) -> bool:
        return False

    def focus_window(self, win_id: str) -> bool:
        return False

    def list_windows(self) -> list[str]:
        return ["main"]

    def eval_js_window(self, win_id: str, js: str) -> bool:
        if win_id == "main":
            self.eval_js(js); return True
        return False

    def post_message_to(self, win_id: str, text: str) -> bool:
        import json
        if win_id == "main":
            self.post_message(text); return True
        return self.eval_js_window(win_id, "window.__spectra__._recv(" + json.dumps(text) + ")")

    def post_message_all(self, text: str) -> None:
        self.post_message(text)
        for wid in self.list_windows():
            if wid != "main":
                self.post_message_to(wid, text)

    # -- pencere
    @abc.abstractmethod
    def set_title(self, t: str) -> None: ...
    @abc.abstractmethod
    def minimize(self) -> None: ...
    @abc.abstractmethod
    def set_maximized(self, on: bool) -> None: ...
    @abc.abstractmethod
    def set_fullscreen(self, on: bool) -> None: ...
    @abc.abstractmethod
    def set_size(self, w: int, h: int) -> None: ...
    @abc.abstractmethod
    def show(self, visible: bool = True) -> None: ...
    @abc.abstractmethod
    def focus(self) -> None: ...
    @abc.abstractmethod
    def close(self) -> None: ...
    @abc.abstractmethod
    def start_drag(self) -> None: ...                # OS-native sürükleme
    @abc.abstractmethod
    def start_resize(self, edge: str) -> None: ...   # n,s,e,w,ne,nw,se,sw

    # -- bildirim / tepsi (platform sürücüleri ezer)
    def notify(self, n: dict) -> Optional[int]:
        """n: title, body, icon, urgency(low|normal|critical), silent, replace_id, app_name. → bildirim id'si (0: id yok), None: gösterilemedi."""
        return None

    def set_tray(self, icon: Optional[bytes], tooltip: str, menu: list) -> bool:
        """menu: [{"id","label","enabled","separator"}]. Tepsi yoksa False."""
        return False

    def request_close(self) -> None:
        """Kullanıcı 'kapat' dediğinde: tepsiye gizle ya da gerçekten kapat."""
        if self.handler.on_close_requested(): self.close()
        else: self.show(False)

    def toggle_maximize(self) -> None: self.set_maximized(not self.maximized)

    # -- thread güvenliği
    def dispatch(self, fn: Callable[[], None]) -> None:
        if self.main_thread == threading.get_ident(): fn(); return
        self._q.put(fn); self._wake()

    def _drain(self) -> None:
        import traceback
        while True:
            try: fn = self._q.get_nowait()
            except queue.Empty: return
            try: fn()
            except Exception: traceback.print_exc()

    def call_sync(self, fn: Callable[[], object], timeout: float = 5.0):
        if self.main_thread == threading.get_ident(): return fn()
        done, box = threading.Event(), []
        def w():
            try: box.append(fn())
            finally: done.set()
        self.dispatch(w)
        done.wait(timeout)
        return box[0] if box else None

    @staticmethod
    def open_external(url: str) -> None:
        import webbrowser
        if url.split(":", 1)[0] in ("http", "https", "mailto"): webbrowser.open(url)

    def url_for(self, scheme: str, path: str = "") -> str:
        base = "app://localhost/" if scheme == "app" else "res://"
        return self.scheme_map.get(base, base) + path.lstrip("/")


# Sürücü adı → modül yolu. `create_driver` (çalışma anı) ve derleyici (`spectra build`, bkz. cli/compiler.py) AYNI
# haritayı kullanır, böylece hedef platform için hangi sürücünün gerçekten gerekli olduğu TEK bir yerden gelir —
# derleyici bunu kopyalayıp ikinci bir kaynak-of-doğruluk yaratmak yerine buradan okur.
DRIVER_MODULES = {
    "headless": "spectra.drivers.headless",
    "win32": "spectra.drivers.win32_webview2",
    "darwin": "spectra.drivers.darwin_wkwebview",
    "linux": "spectra.drivers.linux_webkit",
    "android": "spectra.drivers.mobile_webview",
    "ios": "spectra.drivers.mobile_webview",
}


def default_driver_name(platform: Optional[str] = None) -> str:
    """`FW_DRIVER` ortam değişkeni verilmemişse `sys.platform`'tan (veya verilen `platform`'tan, derleyici kendi
    HEDEF platformu için sorgulayabilsin diye) hangi sürücünün kullanılacağını türetir."""
    return {"win32": "win32", "darwin": "darwin"}.get(platform or sys.platform, "linux")


def create_driver(cfg: WindowConfig, handler: DriverHandler, name: Optional[str] = None) -> Driver:
    import os
    name = name or os.environ.get("FW_DRIVER") or default_driver_name()
    if name == "headless":
        from .headless import HeadlessDriver; return HeadlessDriver(cfg, handler)
    if name == "win32":
        from .win32_webview2 import Win32WebView2Driver; return Win32WebView2Driver(cfg, handler)
    if name == "darwin":
        from .darwin_wkwebview import DarwinWKWebViewDriver; return DarwinWKWebViewDriver(cfg, handler)
    if name in ("android", "ios"):
        from .mobile_webview import MobileWebViewDriver; return MobileWebViewDriver(cfg, handler, mobile_os=name)
    from .linux_webkit import LinuxWebKitDriver; return LinuxWebKitDriver(cfg, handler)
