"""App: yaşam döngüsü, bootstrap, VFS/Router/Plugin kablolaması ve pencere kontrolü."""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import re
import secrets
import socket
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from urllib.parse import urlsplit

from .. import __version__
from ..drivers.base import DriverHandler, WindowConfig, create_driver
from .config import CONFIG_FILENAME, Config, find_config_file, platform_data_dir, resource_entries
from . import probe
from .devserver import DevResourceServer
from .plugin_manager import PluginManager
from .modules import ModuleManager
from .pylibs import PackageError, Packages
from .tray import Tray
from .resource_watcher import PollingWatcher, generate as generate_resources
from .router import CallContext, RpcError, Router, dumps
from .typegen import generate_api_dts, write_if_changed
from .vfs import VFS, Response, app_dir, appended_candidate, load_embedded, open_appended


class Abort(Exception):
    """Bootstrap sırasında uygulamayı pencere açmadan sonlandırır."""


class BootstrapContext:
    def __init__(self, app: "App"):
        self.app, self.config, self.root, self.mode = app, app.config, app.root, app.mode
        self.data_dir = app.data_dir
        self.state: dict[str, Any] = {}
        self._sock: Optional[socket.socket] = None

    def abort(self, reason: str = "") -> None:
        raise Abort(reason)

    def single_instance(self, key: str | None = None, on_second: Callable[[list], None] | None = None) -> bool:
        """True: bu ilk örnek. False: başka örnek var (ona 'second-instance' iletildi) → abort() çağırın."""
        key = key or self.config.get("app.id")
        port = 49152 + (sum(key.encode()) * 2654435761 % 16000)
        magic = b"FW-SINGLE:" + key.encode()
        s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0 if sys.platform == "win32" else 1)
        try:
            if sys.platform == "win32": s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", 0), 1)
            s.bind(("127.0.0.1", port)); s.listen(4)
        except OSError:
            try:
                c = socket.create_connection(("127.0.0.1", port), timeout=1)
                c.sendall(magic + b"\n" + json.dumps(sys.argv[1:]).encode() + b"\n"); c.close()
                return False
            except OSError:
                return True                                  # port başka bir şey tarafından tutuluyor
        self._sock = s                                       # process ömrü boyunca açık = kilit

        def serve():
            while True:
                try: conn, _ = s.accept()
                except OSError: return
                try:
                    data = conn.makefile("rb").read(65536).split(b"\n")
                    if data[0] == magic:
                        argv = json.loads(data[1] or b"[]")
                        if on_second: on_second(argv)
                        self.app._dispatch_events("second-instance", argv)
                        self.app.window.show(); self.app.window.focus()
                except Exception: traceback.print_exc()
                finally: conn.close()
        threading.Thread(target=serve, daemon=True, name="fw-single").start()
        return True


class WindowHandle:
    """`app.window` — her thread'den güvenle çağrılabilir."""
    def __init__(self, app: "App"): self._app = app
    @property
    def _d(self): return self._app.driver
    def minimize(self): self._d.minimize()
    def maximize(self): self._d.set_maximized(True)
    def unmaximize(self): self._d.set_maximized(False)
    def toggle_maximize(self): self._d.toggle_maximize()
    def fullscreen(self, on: bool = True): self._d.set_fullscreen(on)
    def close(self): self._d.request_close()          # close_to_tray açıksa gizler; gerçekten kapatmak için app.quit()
    def show(self): self._d.show(True) if self._app.driver else None
    def hide(self): self._d.show(False)
    def focus(self): self._d.focus() if self._app.driver else None
    def set_title(self, t: str): self._d.set_title(t)
    def set_size(self, w: int, h: int): self._d.set_size(w, h)
    @property
    def is_maximized(self) -> bool: return bool(self._d.maximized)


class _Handler(DriverHandler):
    def __init__(self, app: "App"): self.app = app
    def on_message(self, text): self.app._on_js_message(text)
    def on_resource(self, url, method, headers):
        if not probe.wants("vfs"): return self.app.vfs.handle(url, method, headers)
        with probe.span("vfs", "resource", url=url.split("?", 1)[0], method=method) as sp:         # GUI thread'inin bloke kaldığı süre
            r = self.app.vfs.handle(url, method, headers)
            if r is not None: sp.set(status=r.status, bytes=len(r.body) if r.body else int((r.headers or {}).get("Content-Length", 0) or 0))
        return r
    def on_closing(self): self.app._on_closing()
    def on_navigation_blocked(self, url): self.app.log(f"navigasyon engellendi: {url}")
    def on_close_requested(self):
        if self.app._hide_on_close():
            self.app.emit("window-hidden", None); self.app._dispatch_events("window-hidden", None); return False
        return True
    def on_notification_click(self, nid): self.app._on_notification_click(nid)
    def on_tray(self, event, item_id): self.app.tray.handle(event, item_id)


class App:
    def __init__(self, name: str | None = None, root: str | Path | None = None):
        self.root = Path(root or os.environ.get("FW_PROJECT_ROOT") or self._guess_root())
        # Gömülü içerik kaynağı (öncelik sırası): ikiliye eklenmiş zip → `_fw_embedded` Base64 modülü
        blob = load_embedded(); appended = None
        if blob is None:
            cand = appended_candidate(); appended = open_appended(cand) if cand else None
        self.embedded = blob is not None or appended is not None
        self.vfs_blob = blob
        if self.embedded:
            self.vfs = VFS(dev=False)
            if blob is not None: self.vfs.mount_blob(blob)
            else: self.vfs.mount_zipfile(appended)
            self.config = Config(json.loads(self.vfs.read("app", CONFIG_FILENAME)))
        else:
            self.config = Config.load(find_config_file(self.root))
        env = os.environ.get("FW_MODE")
        self.mode: Literal["dev", "prod"] = env if env in ("dev", "prod") else ("prod" if self.embedded else "dev")
        self.dev = self.mode == "dev"
        if not self.embedded:
            self.vfs = VFS(dev=self.dev, csp=self.config.get("security.csp"))
        else:
            self.vfs.csp = self.config.get("security.csp") or self.vfs.csp
        if name: self.config.data["app"]["name"] = name
        self.name = self.config.get("app.name")
        self.data_dir = Path(os.environ["FW_DATA_DIR"]) if os.environ.get("FW_DATA_DIR") else platform_data_dir(self.config.get("app.id"))
        self.router = Router(app=self, dev=self.dev)
        self.router.on_error = self._on_rpc_error
        self.plugins = PluginManager(self)
        self.tray = Tray(self)
        self.modules = ModuleManager(self)
        self.packages = Packages(self)
        self._quitting = False; self._shutdown_done = False
        self._notifs: dict[int, dict] = {}; self._tag_ids: dict[str, int] = {}
        self.window = WindowHandle(self)
        self.driver = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.prism = None                                   # Prism (DevKit) — yalnız `spectra dev --inspect` ile
        self.token = secrets.token_urlsafe(18)
        self._bootstrap: list[Callable] = []
        self._shutdown: list[Callable] = []
        self._listeners: dict[str, list[Callable]] = {}
        self._ready = False
        self._scheme_map: dict = {}
        self.res_server: Optional[DevResourceServer] = None
        self._pending_events: list[str] = []
        self._lock = threading.Lock()
        self._register_builtins()

    # ------------------------------------------------------------------ public API
    def bind(self, fn: Callable | None = None, *, name: str | None = None):
        """@app.bind  veya  @app.bind(name="x")  — JS'den invoke("x") ile çağrılır."""
        return self.router.bind(fn, name=name)

    def on(self, event: str):
        """JS'in emit(event) ile yolladığı olayları dinler."""
        def deco(f): self._listeners.setdefault(event, []).append(f); return f
        return deco

    def on_bootstrap(self, fn: Callable[[BootstrapContext], Any]): self._bootstrap.append(fn); return fn
    def on_shutdown(self, fn: Callable[[], Any]): self._shutdown.append(fn); return fn

    def emit(self, name: str, payload: Any = None, *, window: Optional[str] = None) -> None:
        """Python → JS olayı (thread-safe). `window` verilmezse tüm açık pencerelere yayınlar."""
        msg = dumps({"jsonrpc": "2.0", "method": "event", "params": {"name": name, "payload": payload}})
        with self._lock:
            if not self._ready or self.driver is None: self._pending_events.append(msg); return
        if window is None:
            self.driver.post_message_all(msg)
        else:
            self.driver.post_message_to(window, msg)

    def open_window(self, win_id: str, path_or_url: str = "", *, title: str = "", width: int = 800, height: int = 600,
                    resizable: bool = True, decorations: bool = True, devtools: Optional[bool] = None) -> bool:
        """Aynı süreçte, paylaşılan WebView ortamıyla ikincil bir pencere açar."""
        if self.driver is None: return False
        if not path_or_url:
            url = self.dev_url or self.driver.url_for("app", "index.html")
        elif "://" in path_or_url:
            url = path_or_url
        elif self.dev_url:
            url = self.dev_url.rstrip("/") + "/" + path_or_url.lstrip("/")
        else:
            url = self.driver.url_for("app", path_or_url)
        dt = bool(self.config.get("window.devtools") if self.dev else self.config.get("window.devtools_in_prod")) if devtools is None else bool(devtools)
        return self.driver.open_window(win_id, url, title=title or self.name, width=width, height=height,
                                       resizable=resizable, decorations=decorations, devtools=dt)

    def close_window(self, win_id: str) -> bool:
        return bool(self.driver and self.driver.close_window(win_id))

    def focus_window(self, win_id: str) -> bool:
        return bool(self.driver and self.driver.focus_window(win_id))

    def list_windows(self) -> list[str]:
        return self.driver.list_windows() if self.driver else []

    def spawn(self, coro):
        """Arka plan asenkron görevi başlatır (Spectra'nın asyncio loop'unda)."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    @property
    def system(self):
        """Yerleşik/güncellenebilir `system` modülü (diyaloglar, pano, dosya açma…): `app.system.pick_file(...)`. Devre dışıysa None."""
        return self.modules.get("system")

    def eval_js(self, js: str) -> None: self.driver.eval_js(js)

    def notify(self, title: str, body: str = "", *, icon: str | None = None, tag: str | None = None, data: Any = None,
               urgency: Literal["low", "normal", "critical"] = "normal", silent: bool = False) -> bool:
        """Yerel (OS) bildirimi gösterir; her thread'den çağrılabilir. Aynı `tag` önceki bildirimin yerini alır.
        Tıklanınca `@app.on("notification-click")` olayı {id, tag, data} ile gelir ve pencere öne alınır."""
        if not self.config.get("notifications.enabled") or self.driver is None: return False
        n = {"title": str(title), "body": str(body), "icon": icon, "urgency": urgency, "silent": bool(silent),
             "replace_id": self._tag_ids.get(tag, 0) if tag else 0, "app_name": self.name}
        try: nid = self.driver.notify(n)
        except Exception: self.log(f"bildirim gösterilemedi:\n{traceback.format_exc()}"); return False
        if nid is None: return False
        if nid:
            self._notifs[nid] = {"tag": tag, "data": data}
            if tag: self._tag_ids[tag] = nid
            while len(self._notifs) > 200: self._notifs.pop(next(iter(self._notifs)))
        return True

    def quit(self) -> None:
        """Uygulamadan gerçekten çıkar (close_to_tray'i atlar)."""
        self._quitting = True
        if self.driver: self.driver.close()

    def _hide_on_close(self) -> bool:
        return bool(not self._quitting and self.config.get("tray.close_to_tray") and self.tray.ready)

    def _on_notification_click(self, nid: int) -> None:
        info = self._notifs.get(nid, {})
        if self.config.get("notifications.focus_on_click"): self.window.show(); self.window.focus()
        payload = {"id": nid, "tag": info.get("tag"), "data": info.get("data")}
        self._dispatch_events("notification-click", payload); self.emit("notification-click", payload)

    def dev_error(self, title: str, detail: str = "", message: str = "") -> None:
        if self.dev: self.emit("spectra:dev-error", {"title": title, "message": message or title, "detail": detail})

    def log(self, *a) -> None: print("[spectra]", *a, file=sys.stderr, flush=True)

    def read_resource(self, path: str) -> bytes:
        return self.vfs.read("res", path[6:] if path.startswith("res://") else path)

    def read_resource_text(self, path: str, encoding: str = "utf-8") -> str:
        return self.read_resource(path).decode(encoding)

    def driver_url(self, scheme: str, path: str = "") -> str:
        base = "app://localhost/" if scheme == "app" else "res://"
        m = self._scheme_map or (self.driver.scheme_map if self.driver else {})
        return m.get(base, base) + path.lstrip("/")

    def _resolve_window_icon(self, w: dict) -> Optional[str]:
        """Pencere/görev çubuğu simgesini sürücülerin (GTK/Win32/Cocoa) ihtiyaç duyduğu GERÇEK bir dosya yoluna çözer.

        `window.icon` ayarlanmışsa VFS'ten (`res://…`) okunur; ayarlanmamışsa tray ile AYNI kuralla `resources`
        içinde icon/logo deseni aranır (bkz. tray.py: Tray._icon) — böylece bir proje yalnız `resources/icons/logo.png`
        koyup HİÇBİR anahtar yazmadan hem tepsi hem pencere simgesini otomatik alır; aksi halde sistemin varsayılan
        simgesi görünür (iki mekanizma arasındaki bu tutarsızlık yaygın bir şaşkınlık kaynağıydı).

        Baytlar `self.root / yol` ile DEĞİL, VFS üzerinden okunur: paketlenmiş (gömülü) derlemede kaynaklar diskte
        `self.root`'a göre bir dosya DEĞİL, ikiliye gömülü VFS blob'udur — ham dosya-yolu erişimi yalnız geliştirme
        modunda çalışırdı ve derleme sonrası sessizce varsayılan simgeye düşerdi. Bulunan bayt dizisi, içerik özetiyle
        adlandırılmış bir dosyaya veri dizinine önbelleklenir (tray'in tepsi simgesini önbelleklemesiyle aynı desen)."""
        path = w.get("icon")
        if path:
            names = [str(path).removeprefix("res://").removeprefix("/")]
        else:
            names = [n for n in self.vfs.listing("res") if re.search(r"(^|/)(icon|logo)\.(png|ico)$", n)]
        for n in names:
            try: data = self.vfs.read("res", n)
            except FileNotFoundError: continue
            cache = self.data_dir / "icon"; cache.mkdir(parents=True, exist_ok=True)
            fp = cache / (f"fwicon-{hashlib.sha1(data).hexdigest()[:10]}{Path(n).suffix}")
            if not fp.exists(): fp.write_bytes(data)
            return str(fp)
        if path:          # açıkça verilmiş ama VFS'te yoksa: eski davranışla uyumlu ham yol denemesi (geliştirmede kaynak dizini dışı özel yollar için)
            raw = self.root / path
            return str(raw) if raw.exists() else None
        return None

    # ------------------------------------------------------------------ iç
    @staticmethod
    def _guess_root() -> Path:
        main = getattr(sys.modules.get("__main__"), "__file__", None) or sys.argv[0]
        p = Path(main).resolve().parent if main else Path.cwd()
        for c in [p, *p.parents]:
            if (c / CONFIG_FILENAME).exists(): return c
        return p

    def _register_builtins(self) -> None:
        r, app = self.router, self
        def w(name, fn): r.add(name, fn)
        w("window.minimize", lambda: app.window.minimize())
        w("window.maximize", lambda: app.window.maximize())
        w("window.unmaximize", lambda: app.window.unmaximize())
        w("window.toggleMaximize", lambda: app.window.toggle_maximize())
        w("window.close", lambda: app.window.close())
        w("window.startDrag", lambda screenX=0.0, screenY=0.0: app.driver.start_drag())
        r.add("window.startResize", self._cmd_start_resize)
        r.add("window.setTitle", self._cmd_set_title)
        r.add("window.setSize", self._cmd_set_size)
        r.add("window.fullscreen", self._cmd_fullscreen)
        r.add("window.isMaximized", self._cmd_is_max)
        r.add("window.hide", self._cmd_hide)
        r.add("window.show", self._cmd_show)
        r.add("window.focus", self._cmd_focus)
        r.add("window.open", self._cmd_win_open)
        r.add("window.closeId", self._cmd_win_close_id)
        r.add("window.focusId", self._cmd_win_focus_id)
        r.add("window.list", self._cmd_win_list)
        r.add("app.notify", self._cmd_notify)
        r.add("app.quit", self._cmd_quit)
        r.add("app.capabilities", self._cmd_caps)
        r.add("tray.setMenu", self._cmd_tray_menu)
        r.add("tray.setTooltip", self._cmd_tray_tip)
        r.add("packages.list", self._cmd_pkg_list)
        r.add("packages.check", self._cmd_pkg_check)
        r.add("packages.update", self._cmd_pkg_update)
        r.add("spectra.modules", self._cmd_modules)
        r.add("spectra.ready", self._cmd_ready)
        r.add("spectra.emit", self._cmd_emit)
        r.add("spectra.uiError", self._cmd_ui_error)
        r.add("spectra.plugins", self._cmd_plugins)
        r.add("spectra.info", self._cmd_info)

    def _cmd_start_resize(self, edge: Literal["n", "s", "e", "w", "ne", "nw", "se", "sw"]) -> None:
        self.driver.start_resize(edge)
    def _cmd_set_title(self, title: str) -> None: self.window.set_title(title)
    def _cmd_set_size(self, width: int, height: int) -> None: self.window.set_size(width, height)
    def _cmd_fullscreen(self, on: bool = True) -> None: self.window.fullscreen(on)
    def _cmd_is_max(self) -> bool: return self.window.is_maximized
    def _cmd_modules(self) -> list[dict]: return self.modules.describe()
    def _cmd_pkg_list(self) -> list[dict]: return self.packages.list()
    def _cmd_pkg_check(self, name: str) -> dict: return self._pkg(self.packages.check, name)
    def _cmd_pkg_update(self, name: str, version: Optional[str] = None) -> dict: return self._pkg(self.packages.update, name, version)
    @staticmethod
    def _pkg(fn, *a):
        try: return fn(*a)
        except PackageError as e: raise RpcError(str(e), code=2001)
    def _cmd_hide(self) -> None: self.window.hide()
    def _cmd_show(self) -> None: self.window.show(); self.window.focus()
    def _cmd_focus(self) -> None: self.window.focus()
    def _cmd_win_open(self, id: str, url: str = "", title: str = "", width: int = 800, height: int = 600,
                      resizable: bool = True, decorations: bool = True, devtools: Optional[bool] = None) -> bool:
        return self.open_window(id, url, title=title, width=width, height=height, resizable=resizable, decorations=decorations, devtools=devtools)
    def _cmd_win_close_id(self, id: str) -> bool: return self.close_window(id)
    def _cmd_win_focus_id(self, id: str) -> bool: return self.focus_window(id)
    def _cmd_win_list(self) -> list[str]: return self.list_windows()
    def _cmd_quit(self) -> None: self.quit()
    def _cmd_notify(self, title: str, body: str = "", tag: Optional[str] = None, data: Any = None,
                    urgency: Literal["low", "normal", "critical"] = "normal", silent: bool = False) -> bool:
        return self.notify(title, body, tag=tag, data=data, urgency=urgency, silent=silent)
    def _cmd_caps(self) -> dict:
        return {"notifications": bool(self.config.get("notifications.enabled")), "tray": self.tray.available,
                "closeToTray": self._hide_on_close(), "platform": sys.platform}
    def _cmd_tray_menu(self, items: list[dict[str, Any]]) -> bool: return self.tray.set_menu(items)
    def _cmd_tray_tip(self, text: str) -> bool: return self.tray.set_tooltip(text)
    def _cmd_emit(self, name: str, payload: Any = None) -> None: self._dispatch_events(name, payload)
    def _cmd_ui_error(self, message: str, kind: str = "error", source: str = "", line: int = 0, col: int = 0, stack: str = "") -> None:
        self.log(f"UI {kind}: {message}" + (f" ({source}:{line})" if source else ""))
        if probe.wants("error"):
            site = {"file": source, "line": int(line or 0)} if source else None
            probe.emit("error", "ui-exception", site=site, kind=kind, message=message, source=source, line=int(line or 0), col=int(col or 0), stack=stack[:2000])
        self._dispatch_events("ui-error", {"kind": kind, "message": message, "source": source, "line": int(line or 0), "col": int(col or 0), "stack": stack})
    def _cmd_plugins(self) -> list[dict]: return self.plugins.info()
    def _cmd_info(self) -> dict:
        return {"name": self.name, "version": self.config.get("app.version"), "spectra": __version__,
                "mode": self.mode, "platform": sys.platform}

    def _cmd_ready(self, url: str = "") -> None:
        if probe.wants("lifecycle"): probe.emit("lifecycle", "ui-ready", url=url.split("?", 1)[0])
        with self._lock:
            self._ready = True; pending, self._pending_events = self._pending_events, []
        for m in pending: self.driver.post_message(m)
        self._dispatch_events("ready", {"url": url})

    def _dispatch_events(self, name: str, payload: Any) -> None:
        for f in list(self._listeners.get(name, [])):
            try:
                res = f(payload) if len(inspect.signature(f).parameters) else f()
                if inspect.isawaitable(res): self.spawn(res)
            except Exception: self.log(f"event '{name}' dinleyicisi hata verdi:\n{traceback.format_exc()}")

    def _on_rpc_error(self, method: str, exc: BaseException, tb: str) -> None:
        self.log(f"RPC '{method}': {type(exc).__name__}: {exc}")

    def _on_js_message(self, text: str) -> None:        # GUI thread
        try: msg = json.loads(text)
        except ValueError: return
        if not isinstance(msg, dict) or msg.pop("_fw", None) != self.token:
            self.log("token'sız/yanlış IPC mesajı reddedildi"); return
        asyncio.run_coroutine_threadsafe(self._process(msg), self.loop)

    async def _process(self, msg: dict) -> None:
        resp = await self.router.handle(msg)
        if resp is not None: self.driver.post_message_all(resp)

    def _on_closing(self) -> None:
        if self._shutdown_done: return
        if probe.wants("lifecycle"): probe.emit("lifecycle", "closing")
        self._shutdown_done = True
        for f in self._shutdown:
            try:
                r = f()
                if inspect.isawaitable(r): asyncio.run_coroutine_threadsafe(r, self.loop).result(5)
            except Exception: self.log(f"shutdown hook hatası:\n{traceback.format_exc()}")

    def _start_loop(self) -> None:
        self.loop = asyncio.new_event_loop()
        def run(): asyncio.set_event_loop(self.loop); self.loop.run_forever()
        threading.Thread(target=run, daemon=True, name="fw-asyncio").start()

    def _mount(self) -> None:
        entries = resource_entries(self.config)
        if self.embedded: self._mount_external(entries); return
        r = self.root
        for e in entries: self.vfs.mount_dir("res", r / e["dir"], prefix=e["prefix"])      # geliştirme: tüm modlar canlı dizin
        pl = r / self.config.get("plugins.dir")
        if pl.is_dir(): self.vfs.mount_dir("app", pl, prefix="plugins")
        fe = r / self.config.get("frontend.dir")
        if not self.dev_url:
            dist = fe / self.config.get("frontend.dist")
            self.vfs.mount_dir("app", dist if (dist / "index.html").exists() else fe)
        if self.dev:
            def missing(scheme, path, near):
                if scheme == "res":
                    hint = f"\nBunu mu demek istediniz? {', '.join('res://' + n for n in near)}" if near else ""
                    self.dev_error("res:// kaynağı bulunamadı", message=f"res://{path}{hint}")
            self.vfs.on_missing = missing

    def _mount_external(self, entries: list[dict]) -> None:
        """Üretim: `package` → yandaki <alias>.pak (tembel, yerinde okunur), `copy` → gerçek dizin (isteğe bağlı kullanıcı dizinine tohumlanır)."""
        base, packs = app_dir(), self.vfs.manifest().get("packs", {})
        for e in entries:
            if e["mode"] == "package":
                p, meta = base / f"{e['alias']}.pak", packs.get(e["alias"])
                try:
                    if not p.is_file(): raise FileNotFoundError(str(p))
                    if meta and p.stat().st_size != meta["size"]:
                        raise OSError(f"boyut uyuşmazlığı (beklenen {meta['size']}, bulunan {p.stat().st_size}) — eksik/bozuk dağıtım?")
                    if meta and os.environ.get("FW_VERIFY_PAK"):
                        import hashlib
                        h = hashlib.sha256()
                        with open(p, "rb") as f:
                            for ch in iter(lambda: f.read(1 << 20), b""): h.update(ch)
                        if h.hexdigest() != meta["sha256"]: raise OSError("sha256 uyuşmuyor")
                    self.vfs.mount_pak(p, "res", e["prefix"])
                except Exception as ex:
                    self.log(f"paket kaynağı '{e['alias']}' bağlanamadı: {ex}")
            elif e["mode"] == "copy":
                src = base / e["dir"]
                if e["target"] == "user":                    # kurulum dizini salt okunur olabilir → yazılabilir kullanıcı kopyası
                    dst = self.data_dir / "resources" / e["alias"]
                    self._seed(src, dst); src = dst
                if src.is_dir(): self.vfs.mount_dir("res", src, prefix=e["prefix"])
                else: self.log(f"copy kaynağı '{e['alias']}' bulunamadı: {src}")

    @staticmethod
    def _seed(src: Path, dst: Path) -> int:
        """Yalnız eksik dosyaları kopyalar; kullanıcının düzenlediği dosyalara ASLA dokunmaz."""
        import shutil
        n = 0
        if src.is_dir():
            for f in src.rglob("*"):
                t = dst / f.relative_to(src)
                if f.is_file() and not t.exists():
                    t.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(f, t); n += 1
        return n

    def open_resource(self, path: str):
        """Seek edilebilir akış (büyük medya/veri). Paketli kaynaklar belleğe alınmadan diskten okunur."""
        return self.vfs.open("res", path[6:] if path.startswith("res://") else path)

    def resource_path(self, path: str) -> Optional[Path]:
        """Kaynak gerçek bir dosyaysa (copy/dev) yolunu döner; gömülü/paketliyse None (örn. sqlite dosyası için `copy` kullanın)."""
        return self.vfs.real_path("res", path[6:] if path.startswith("res://") else path)

    @property
    def dev_url(self) -> Optional[str]:
        return os.environ.get("FW_DEV_URL") or self.config.get("frontend.dev_url") if self.dev else None

    # ------------------------------------------------------------------ Prism (DevKit)
    def _attach_prism(self) -> None:
        """Yalnız geliştirmede ve `spectra dev --inspect` ile (FW_INSPECT) etkinleşir. Prism `core.tools` üzerinden
        bulunur ve uyumluluğu doğrulanır; yoksa veya uyumsuzsa uygulama normal çalışır."""
        spec = os.environ.get("FW_INSPECT")
        if not spec or not self.dev: return
        from . import tools
        try:
            prism_mod = tools.load("prism")
            attach = prism_mod.attach
        except tools.ToolIncompatible as e:
            self.log(f"Prism uyumsuz — inceleme kapalı: {e}"); return
        except tools.ToolMissing:
            self.log("Prism kurulu değil — kurmak için: spectra devkit install (inceleme kapalı)."); return
        try:
            self.prism = attach(self, profile=None if spec in ("1", "true", "yes") else spec)
            open_ui_fn = getattr(prism_mod, "open_ui", None)
            if callable(open_ui_fn):
                self.bind(lambda: open_ui_fn(self.root), name="prism.open_ui")
        except Exception as e: self.log(f"Prism başlatılamadı: {type(e).__name__}: {e}")

    # ------------------------------------------------------------------ codegen
    def generate_types(self) -> None:
        if not self.dev and not os.environ.get("FW_TYPEGEN"): return
        types_out = self.config.get("frontend.types_out")
        if types_out: write_if_changed(self.root / types_out, generate_api_dts(self.router))
        srcs = [(self.root / e["dir"], e["prefix"]) for e in resource_entries(self.config) if e["codegen"] and (self.root / e["dir"]).is_dir()]
        if srcs:
            ts_out = self.config.get("frontend.resources_ts_out")
            generate_resources(srcs, self.root / self.config.get("backend.resources_py_out"), (self.root / ts_out) if ts_out else None)

    # ------------------------------------------------------------------ run
    def _init_script(self, drv_platform: str, scheme_map: dict) -> str:
        w = self.config["window"]
        cfg = {"token": self.token, "dev": self.dev, "platform": drv_platform, "decorations": bool(w["decorations"]),
               "resizable": bool(w["resizable"]), "transparent": bool(self.driver.transparent_active), "notificationPolyfill": bool(self.config.get("notifications.polyfill")), "schemeMap": scheme_map or None, "version": __version__}
        # Üretimde köprü, gömülü VFS blob'undan okunur (açık/düzenlenebilir bir .js dosyası olarak dağıtılmaz —
        # bkz. cli/compiler.py: assemble_blob). Geliştirmede paket kaynağından okunur.
        if self.embedded:
            js = self.vfs.read("app", "bridge/injected_bridge.js").decode("utf-8")
        else:
            js = (Path(__file__).resolve().parent.parent / "bridge" / "injected_bridge.js").read_text(encoding="utf-8")
        return f"window.__FW_CONFIG__={json.dumps(cfg)};\n{js}"

    def run(self, driver: str | None = None) -> int:
        self._start_loop()
        self._attach_prism()
        self._mount()
        if os.environ.get("FW_TYPEGEN"):
            self.modules.load_all(); self.plugins.load_all(); self.generate_types(); return 0
        self.modules.load_all()                  # bootstrap kancaları da app.system'i kullanabilsin
        try:
            ctx = BootstrapContext(self)
            for hook in self._bootstrap:
                r = hook(ctx)
                if inspect.isawaitable(r): asyncio.run_coroutine_threadsafe(r, self.loop).result()
        except Abort as e:
            if str(e): self.log(f"başlatma iptal edildi: {e}")
            return 0
        self.plugins.load_all()
        self.generate_types()

        w = self.config["window"]
        origins: list[str] = list(self.config.get("security.allow_origins", []))
        if self.dev_url:
            u = urlsplit(self.dev_url); origins.append(f"{u.scheme}://{u.netloc}")
        wc = WindowConfig(title=w["title"] or self.name, width=w["width"], height=w["height"], min_width=w["min_width"],
                          min_height=w["min_height"], resizable=w["resizable"], decorations=w["decorations"],
                          center=w["center"], devtools=bool(w["devtools"]) and self.dev or bool(w.get("devtools_in_prod")),
                          icon=self._resolve_window_icon(w), app_id=self.config.get("app.id"),
                          data_dir=str(self.data_dir / "webview"), allowed_origins=tuple(origins),
                          transparent=bool(w.get("transparent")), linux_backend=str(w.get("linux_backend", "auto")), linux_gpu=str(w.get("linux_gpu", "auto")), linux_transparent_clear=bool(w.get("linux_transparent_clear", False)),
                          webview=dict(self.config.get("webview") or {}))
        self.driver = create_driver(wc, _Handler(self), driver)
        self._scheme_map = dict(self.driver.scheme_map)
        if self.dev_url and not self._scheme_map and os.environ.get("FW_DEV_RES", "http") == "http":
            # Dev + http origin (Vite): özel şemalara güvenme; VFS'i yerel HTTP'den sun ve bridge URL'leri yeniden yazsın.
            self.res_server = DevResourceServer(self.vfs); self._scheme_map = self.res_server.scheme_map
        wc.init_script = self._init_script(self.driver.platform, self._scheme_map)
        self.driver.create()
        if self.dev and getattr(self.driver, "diag", None): self.log(self.driver.diag)      # etkin render ayarları tek satırda
        self.driver.navigate(self.dev_url or self.driver.url_for("app", "index.html"))
        self.tray.setup()

        watcher = None
        if self.dev and not self.dev_url:      # statik frontend: değişince sayfayı yenile
            fe = self.root / self.config.get("frontend.dir")
            watcher = PollingWatcher([fe, *[self.root / e["dir"] for e in resource_entries(self.config)]],
                                     lambda _c: self.emit("spectra:reload"))
            watcher.start()
        try:
            self.driver.run()
        finally:
            if watcher: watcher.stop()
            self._on_closing()
            if self.res_server: self.res_server.close()
        return 0
