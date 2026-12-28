"""macOS sürücüsü: Cocoa + WKWebView, Objective-C runtime üzerinden ctypes ile.

⚠ DENEYSEL: Linux CI'da yazıldı, macOS'ta çalıştırılarak doğrulanmadı.
Bilinen sınırlar: (1) Navigasyon politikası (harici URL engelleme) henüz uygulanmıyor —
`WKNavigationDelegate` block gerektirir; (2) frameless modda yeniden boyutlandırma ve sürükleme
için yerel başlık çubuğu "şeffaf + gizli" tutulur (kenar boyutlandırmasını macOS yapar).
"""
from __future__ import annotations

import ctypes as C
import ctypes.util
import threading
from ctypes import CFUNCTYPE, c_bool, c_char_p, c_double, c_long, c_ulong, c_void_p

from .base import Driver, WindowConfig

objc = C.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
for _n in ("Foundation", "AppKit", "WebKit"):
    try: C.cdll.LoadLibrary(ctypes.util.find_library(_n))
    except Exception: pass
libsys = C.cdll.LoadLibrary(ctypes.util.find_library("System") or "libSystem.dylib")
objc.objc_getClass.restype = c_void_p; objc.sel_registerName.restype = c_void_p
objc.objc_allocateClassPair.restype = c_void_p; objc.objc_allocateClassPair.argtypes = [c_void_p, c_char_p, C.c_size_t]
objc.class_addMethod.argtypes = [c_void_p, c_void_p, c_void_p, c_char_p]
objc.objc_registerClassPair.argtypes = [c_void_p]
objc.objc_getProtocol.restype = c_void_p
objc.class_addProtocol.argtypes = [c_void_p, c_void_p]
CGFloat = c_double


class NSRect(C.Structure):
    _fields_ = [("x", CGFloat), ("y", CGFloat), ("w", CGFloat), ("h", CGFloat)]


class NSSize(C.Structure):
    _fields_ = [("w", CGFloat), ("h", CGFloat)]


def cls(n: str) -> int: return objc.objc_getClass(n.encode())
def sel(n: str) -> int: return objc.sel_registerName(n.encode())


def msg(obj, s: str, *args, res=c_void_p, types=None):
    f = objc.objc_msgSend
    f.restype = res; f.argtypes = [c_void_p, c_void_p] + (types if types is not None else [c_void_p] * len(args))
    return f(obj, sel(s), *args)


def nsstr(s: str) -> int: return msg(cls("NSString"), "stringWithUTF8String:", s.encode(), types=[c_char_p])
def pystr(ns) -> str: return (msg(ns, "UTF8String", res=c_char_p) or b"").decode("utf-8", "replace") if ns else ""


class DarwinWKWebViewDriver(Driver):
    platform = "darwin"
    tray_available = True

    def __init__(self, cfg: WindowConfig, handler):
        super().__init__(cfg, handler)
        self._keep: list = []
        self.win = self.web = self.app = None
        self.status_item = None; self._tray_items: list = []
        self._disp_cb = CFUNCTYPE(None, c_void_p)(lambda _c: self._drain()); 
        self._mainq = C.addressof(C.c_char.in_dll(libsys, "_dispatch_main_q"))
        libsys.dispatch_async_f.argtypes = [c_void_p, c_void_p, c_void_p]

    def _imp(self, proto, fn): cb = proto(fn); self._keep.append(cb); return C.cast(cb, c_void_p)

    def _make_class(self, name: str, methods: list[tuple[str, str, object]], protocols=()) -> int:
        k = objc.objc_allocateClassPair(cls("NSObject"), name.encode(), 0)
        for s, enc, imp in methods: objc.class_addMethod(k, sel(s), imp, enc.encode())
        for p in protocols:
            pr = objc.objc_getProtocol(p.encode())
            if pr: objc.class_addProtocol(k, pr)
        objc.objc_registerClassPair(k)
        return msg(msg(k, "alloc"), "init")

    def create(self) -> None:
        cfg = self.cfg
        self.main_thread = threading.get_ident()
        self.app = msg(cls("NSApplication"), "sharedApplication")
        msg(self.app, "setActivationPolicy:", 0, types=[c_long])
        if cfg.icon:       # Dock simgesi: Windows'un pencere sınıfı hIcon'u / Linux'un gtk_window_set_icon_from_file'ına karşılık gelir
            img = msg(msg(cls("NSImage"), "alloc"), "initWithContentsOfFile:", nsstr(cfg.icon))
            if img: msg(self.app, "setApplicationIconImage:", img)
        # --- mesaj + şema işleyicileri (yerel ObjC sınıfı)
        P3 = CFUNCTYPE(None, c_void_p, c_void_p, c_void_p, c_void_p)
        P3t = CFUNCTYPE(None, c_void_p, c_void_p, c_void_p)
        on_msg = self._imp(P3, lambda s, c, ucc, m: self.handler.on_message(pystr(msg(msg(m, "body"), "description"))))
        on_start = self._imp(P3, lambda s, c, web, task: self._on_scheme(task))
        on_stop = self._imp(P3, lambda s, c, web, task: None)
        on_close = self._imp(CFUNCTYPE(None, c_void_p, c_void_p, c_void_p), lambda s, c, n: (self.handler.on_closing(), msg(self.app, "terminate:", None)))
        on_tray = self._imp(P3t, lambda s, c, sender: self._tray_action(sender))
        on_should = self._imp(CFUNCTYPE(c_bool, c_void_p, c_void_p, c_void_p), lambda s, c, w: self._should_close())
        self.delegate = self._make_class("FWDelegate", [
            ("trayAction:", "v@:@", on_tray), ("windowShouldClose:", "B@:@", on_should),
            ("userContentController:didReceiveScriptMessage:", "v@:@@", on_msg),
            ("webView:startURLSchemeTask:", "v@:@@", on_start), ("webView:stopURLSchemeTask:", "v@:@@", on_stop),
            ("windowWillClose:", "v@:@", on_close)], ("WKScriptMessageHandler", "WKURLSchemeHandler", "NSWindowDelegate"))
        # --- WKWebView
        conf = msg(msg(cls("WKWebViewConfiguration"), "alloc"), "init")
        ucc = msg(conf, "userContentController")
        msg(ucc, "addScriptMessageHandler:name:", self.delegate, nsstr("fw"))
        us = msg(msg(cls("WKUserScript"), "alloc"), "initWithSource:injectionTime:forMainFrameOnly:", nsstr(cfg.init_script), 0, True,
                 types=[c_void_p, c_long, c_bool])
        msg(ucc, "addUserScript:", us)
        for sch in ("app", "res"): msg(conf, "setURLSchemeHandler:forURLScheme:", self.delegate, nsstr(sch))
        if cfg.devtools:
            prefs = msg(conf, "preferences"); msg(prefs, "setValue:forKey:", msg(cls("NSNumber"), "numberWithBool:", True, types=[c_bool]), nsstr("developerExtrasEnabled"))
        # --- pencere
        style = 1 | 2 | 4 | (8 if cfg.resizable else 0)                 # titled|closable|miniaturizable|resizable
        if not cfg.decorations: style |= 1 << 15                        # fullSizeContentView
        rect = NSRect(0, 0, cfg.width, cfg.height)
        self.win = msg(msg(cls("NSWindow"), "alloc"), "initWithContentRect:styleMask:backing:defer:", rect, style, 2, False,
                       types=[NSRect, c_ulong, c_ulong, c_bool])
        msg(self.win, "setTitle:", nsstr(cfg.title)); msg(self.win, "setDelegate:", self.delegate)
        if cfg.min_width: msg(self.win, "setContentMinSize:", NSSize(cfg.min_width, cfg.min_height), types=[NSSize])
        if not cfg.decorations:
            msg(self.win, "setTitlebarAppearsTransparent:", True, types=[c_bool]); msg(self.win, "setTitleVisibility:", 1, types=[c_long])
            for b in (0, 1, 2):                                          # close/mini/zoom düğmelerini gizle
                btn = msg(self.win, "standardWindowButton:", b, types=[c_long])
                if btn: msg(btn, "setHidden:", True, types=[c_bool])
        self.web = msg(msg(cls("WKWebView"), "alloc"), "initWithFrame:configuration:", rect, conf, types=[NSRect, c_void_p])
        ua = (getattr(cfg, "webview", None) or {}).get("user_agent")
        if ua: msg(self.web, "setCustomUserAgent:", nsstr(str(ua)))
        msg(self.web, "setAutoresizingMask:", 18, types=[c_ulong])      # width|height sizable
        msg(self.win, "setContentView:", self.web)
        if cfg.center: msg(self.win, "center")
        msg(self.win, "makeKeyAndOrderFront:", None); msg(self.app, "activateIgnoringOtherApps:", True, types=[c_bool])

    def _on_scheme(self, task) -> None:
        req = msg(task, "request"); url = pystr(msg(msg(req, "URL"), "absoluteString"))
        hdr = {}
        rng = msg(req, "valueForHTTPHeaderField:", nsstr("Range"))
        if rng: hdr["Range"] = pystr(rng)
        r = self.handler.on_resource(url, "GET", hdr)
        if r is None:
            from ..core.vfs import Response
            r = Response(404, {"Content-Type": "text/plain"}, b"not found")
        keys = [nsstr(k) for k in r.headers]; vals = [nsstr(str(v)) for v in r.headers.values()]
        arr_t = c_void_p * len(keys)
        d = msg(cls("NSDictionary"), "dictionaryWithObjects:forKeys:count:", arr_t(*vals), arr_t(*keys), len(keys), types=[c_void_p, c_void_p, c_ulong])
        resp = msg(msg(cls("NSHTTPURLResponse"), "alloc"), "initWithURL:statusCode:HTTPVersion:headerFields:",
                   msg(cls("NSURL"), "URLWithString:", nsstr(url)), r.status, nsstr("HTTP/1.1"), d, types=[c_void_p, c_long, c_void_p, c_void_p])
        msg(task, "didReceiveResponse:", resp)
        msg(task, "didReceiveData:", msg(cls("NSData"), "dataWithBytes:length:", r.body, len(r.body), types=[c_char_p, c_ulong]))
        msg(task, "didFinish")

    def _should_close(self) -> bool:                 # close_to_tray: pencereyi kapatma, gizle
        ok = self.handler.on_close_requested()
        if not ok: msg(self.win, "orderOut:", None)
        return bool(ok)

    # ---------------------------------------------------------------- tepsi (NSStatusItem) + bildirim (osascript)
    def set_tray(self, icon, tooltip, menu) -> bool:
        return bool(self.call_sync(lambda: self._set_tray(icon, tooltip, menu)))

    def _set_tray(self, icon, tip, items) -> bool:
        if self.status_item is None:
            bar = msg(cls("NSStatusBar"), "systemStatusBar")
            self.status_item = msg(bar, "statusItemWithLength:", -1.0, types=[CGFloat]); msg(self.status_item, "retain")
        btn = msg(self.status_item, "button")
        if icon:
            img = msg(msg(cls("NSImage"), "alloc"), "initWithData:", msg(cls("NSData"), "dataWithBytes:length:", icon, len(icon), types=[c_char_p, c_ulong]))
            msg(img, "setSize:", NSSize(18, 18), types=[NSSize]); msg(btn, "setImage:", img)
        else: msg(btn, "setTitle:", nsstr("●"))
        msg(btn, "setToolTip:", nsstr(tip))
        m = msg(msg(cls("NSMenu"), "alloc"), "init"); self._tray_items = items
        for i, it in enumerate(items):
            if it.get("separator"): msg(m, "addItem:", msg(cls("NSMenuItem"), "separatorItem")); continue
            mi = msg(msg(cls("NSMenuItem"), "alloc"), "initWithTitle:action:keyEquivalent:", nsstr(it["label"]), sel("trayAction:"), nsstr(""))
            msg(mi, "setTag:", i, types=[c_long]); msg(mi, "setTarget:", self.delegate)
            msg(mi, "setEnabled:", bool(it.get("enabled", True)), types=[c_bool]); msg(m, "addItem:", mi)
        msg(self.status_item, "setMenu:", m)
        return True

    def _tray_action(self, sender) -> None:
        i = msg(sender, "tag", res=c_long)
        if 0 <= i < len(self._tray_items): self.handler.on_tray("menu", self._tray_items[i].get("id"))

    def notify(self, n: dict):
        """osascript `display notification` (paket/imza gerektirmez). Tıklama olayı bu yöntemde yoktur."""
        import subprocess
        esc = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
        script = f"display notification {esc(n.get('body', ''))} with title {esc(n['title'])}" + ("" if n.get("silent") else ' sound name "default"')
        subprocess.Popen(["osascript", "-e", script]); return 0

    def run(self) -> None: msg(self.app, "run")
    def _wake(self) -> None: libsys.dispatch_async_f(self._mainq, None, C.cast(self._disp_cb, c_void_p))
    def quit(self) -> None: self.dispatch(lambda: msg(self.win, "close"))

    def navigate(self, url: str) -> None:
        self.dispatch(lambda: msg(self.web, "loadRequest:", msg(cls("NSURLRequest"), "requestWithURL:", msg(cls("NSURL"), "URLWithString:", nsstr(url)))))
    def eval_js(self, js: str) -> None: self.dispatch(lambda: msg(self.web, "evaluateJavaScript:completionHandler:", nsstr(js), None))
    def set_title(self, t): self.dispatch(lambda: msg(self.win, "setTitle:", nsstr(t)))
    def minimize(self): self.dispatch(lambda: msg(self.win, "miniaturize:", None))
    def set_maximized(self, on):
        def go():
            if bool(msg(self.win, "isZoomed", res=c_bool)) != on: msg(self.win, "zoom:", None)
            self.maximized = on
        self.dispatch(go)
    def set_fullscreen(self, on): self.dispatch(lambda: msg(self.win, "toggleFullScreen:", None))
    def set_size(self, w, h): self.dispatch(lambda: msg(self.win, "setContentSize:", NSSize(w, h), types=[NSSize]))
    def show(self, visible=True): self.dispatch(lambda: msg(self.win, "makeKeyAndOrderFront:" if visible else "orderOut:", None))
    def focus(self): self.dispatch(lambda: (msg(self.app, "activateIgnoringOtherApps:", True, types=[c_bool]), msg(self.win, "makeKeyAndOrderFront:", None)))
    def close(self): self.quit()
    def start_drag(self):      # NSApp.currentEvent: JS mousedown'a yanıt veren olay (en iyi çaba)
        self.dispatch(lambda: msg(self.win, "performWindowDragWithEvent:", msg(self.app, "currentEvent")))
    def start_resize(self, edge: str): pass          # macOS kenar boyutlandırmasını yerel olarak yapar


class NSSize(C.Structure):
    _fields_ = [("w", CGFloat), ("h", CGFloat)]
