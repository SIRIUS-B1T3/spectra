"""Windows sürücüsü: Win32 (CreateWindowEx) + WebView2 (WebView2Loader.dll, ham COM vtable'ları).

⚠ Bu dosya Linux CI makinesinde yazıldı; Windows'ta henüz çalıştırılarak doğrulanmadı.
COM vtable indeksleri resmî WebView2 SDK başlıklarına göre sabitlenmiştir (aşağıdaki sabitlere bakın).

Tasarım kararları:
* Özel şema yerine `https://app.localhost/` ve `https://res.localhost/` sanal host'ları
  `WebResourceRequested` ile yakalanır (fetch/CORS/ESM sorunsuz; ek SDK kaydı gerekmez).
  `res://` biçimi bridge'in `schemeMap` yeniden yazımıyla desteklenir.
* WebView2Loader.dll SDK ile gelir (sistemde yoktur): `spectra fetch-loader` NuGet'ten indirir.
* Frameless: WS_THICKFRAME + WM_NCCALCSIZE ile istemci alanı tüm pencere olur (snap/gölge korunur).
"""
from __future__ import annotations

import ctypes as C
import os
import platform
import sys
import threading
import uuid
from ctypes import POINTER, byref, c_int, c_int64, c_long, c_size_t, c_ssize_t, c_uint, c_void_p, c_wchar_p, wintypes as W
from pathlib import Path
from typing import Optional

from .base import Driver, WindowConfig

HERE = Path(__file__).resolve().parent
E_NOINTERFACE, E_FAIL = C.c_long(0x80004002).value, C.c_long(0x80004005).value
_IID_IMARSHAL = uuid.UUID("00000003-0000-0000-C000-000000000046").bytes_le

# ---- Win32 sabitleri
WM_DESTROY, WM_SIZE, WM_MOVE, WM_SETFOCUS, WM_CLOSE, WM_GETMINMAXINFO, WM_NCCALCSIZE = 0x2, 0x5, 0x3, 0x7, 0x10, 0x24, 0x83
WM_NCLBUTTONDOWN, WM_APP_DISPATCH = 0xA1, 0x8001
WS_OVERLAPPEDWINDOW, WS_POPUP, WS_THICKFRAME, WS_MAXIMIZEBOX, WS_CLIPCHILDREN = 0xCF0000, 0x80000000, 0x40000, 0x10000, 0x2000000
SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE, SW_HIDE, SW_SHOW = 6, 3, 9, 0, 5
HT = {"w": 10, "e": 11, "n": 12, "nw": 13, "ne": 14, "s": 15, "sw": 16, "se": 17}
HTCAPTION = 2

WM_TRAY, NIM_ADD, NIM_MODIFY, NIM_DELETE = 0x8002, 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
LRESULT = c_ssize_t


class NOTIFYICONDATAW(C.Structure):
    _fields_ = [("cbSize", c_uint), ("hWnd", W.HWND), ("uID", c_uint), ("uFlags", c_uint), ("uCallbackMessage", c_uint),
                ("hIcon", c_void_p), ("szTip", C.c_wchar * 128), ("dwState", c_uint), ("dwStateMask", c_uint),
                ("szInfo", C.c_wchar * 256), ("uVersion", c_uint), ("szInfoTitle", C.c_wchar * 64), ("dwInfoFlags", c_uint),
                ("guidItem", C.c_ubyte * 16), ("hBalloonIcon", c_void_p)]
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, c_uint, W.WPARAM, W.LPARAM)


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", c_uint), ("style", c_uint), ("lpfnWndProc", WNDPROC), ("cbClsExtra", c_int), ("cbWndExtra", c_int),
                ("hInstance", W.HINSTANCE), ("hIcon", W.HANDLE), ("hCursor", W.HANDLE), ("hbrBackground", W.HANDLE),
                ("lpszMenuName", c_wchar_p), ("lpszClassName", c_wchar_p), ("hIconSm", W.HANDLE)]


class RECT(C.Structure):
    _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]


# ---------------------------------------------------------------------------- yükleyici yardımcıları
def _arch() -> str:
    m = platform.machine().lower()
    return "arm64" if "arm" in m else ("x64" if sys.maxsize > 2 ** 32 else "x86")


def find_loader() -> Optional[str]:
    cands = [os.environ.get("FW_WEBVIEW2_LOADER"), HERE / "bin" / _arch() / "WebView2Loader.dll",
             Path(sys.executable).parent / "WebView2Loader.dll", Path(sys.argv[0]).resolve().parent / "WebView2Loader.dll"]
    for c in cands:
        if c and Path(c).exists(): return str(c)
    return None


def fetch_loader() -> str:
    """NuGet'teki Microsoft.Web.WebView2 paketinden WebView2Loader.dll'i indirir."""
    import io, urllib.request, zipfile
    dest = HERE / "bin" / _arch(); dest.mkdir(parents=True, exist_ok=True)
    data = urllib.request.urlopen("https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2", timeout=60).read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        (dest / "WebView2Loader.dll").write_bytes(z.read(f"runtimes/win-{_arch()}/native/WebView2Loader.dll"))
    return str(dest / "WebView2Loader.dll")


def runtime_version() -> Optional[str]:
    try:
        import winreg
        for hive, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
                          (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")):
            try:
                with winreg.OpenKey(hive, sub) as k: return winreg.QueryValueEx(k, "pv")[0]
            except OSError: continue
    except ImportError: pass
    return None


# ---------------------------------------------------------------------------- COM yardımcıları
PTR = C.sizeof(c_void_p)


def vcall(obj: int, idx: int, argtypes: list, *args) -> int:
    """COM metodunu vtable indeksiyle çağırır; HRESULT döner."""
    vtbl = c_void_p.from_address(obj).value
    fn = c_void_p.from_address(vtbl + idx * PTR).value
    return C.WINFUNCTYPE(c_long, c_void_p, *argtypes)(fn)(obj, *args)


def release(obj) -> None:
    if obj: vcall(obj, 2, [])


def check(hr: int, what: str) -> None:
    if hr < 0: raise OSError(f"{what} başarısız (HRESULT 0x{hr & 0xFFFFFFFF:08X})")


class ComCallback:
    """Tek metotlu (Invoke) COM geri çağrı nesnesi: IUnknown + Invoke. Ömrü modül boyunca korunur."""
    _alive: list = []

    def __init__(self, argtypes: list, fn):
        QI = C.WINFUNCTYPE(c_long, c_void_p, c_void_p, POINTER(c_void_p))
        AR = C.WINFUNCTYPE(c_uint, c_void_p)
        INV = C.WINFUNCTYPE(c_long, c_void_p, *argtypes)

        def qi(this, riid, ppv):
            if C.string_at(riid, 16) == _IID_IMARSHAL: ppv[0] = None; return E_NOINTERFACE
            ppv[0] = this; return 0

        def invoke(this, *a):
            try: fn(*a); return 0
            except Exception:
                import traceback; traceback.print_exc(); return E_FAIL
        self._fns = (QI(qi), AR(lambda t: 2), AR(lambda t: 1), INV(invoke))
        self._vtbl = (c_void_p * 4)(*[C.cast(f, c_void_p) for f in self._fns])
        self._obj = c_void_p(C.addressof(self._vtbl))
        self.ptr = C.addressof(self._obj)
        ComCallback._alive.append(self)


def _wstr(p: int) -> str:
    s = C.wstring_at(p) if p else ""
    if p: C.windll.ole32.CoTaskMemFree(c_void_p(p))
    return s


# ---------------------------------------------------------------------------- sürücü
class Win32WebView2Driver(Driver):
    platform = "win32"
    tray_available = True
    scheme_map = {"app://localhost/": "https://app.localhost/", "res://": "https://res.localhost/"}

    def __init__(self, cfg: WindowConfig, handler):
        super().__init__(cfg, handler)
        self.u32, self.k32, self.ole = C.windll.user32, C.windll.kernel32, C.windll.ole32
        self.hwnd = 0; self.env = self.ctrl = self.core = 0
        self._after_ready: list = []
        self._extra: dict[str, dict] = {}
        self._extra_by_hwnd: dict[int, str] = {}
        self._tray_added = False; self._hicon = None; self._tip = ""; self._menu: list = []; self._nid = 0; self._closing = False
        self._noop = None
        self._setup_prototypes()

    def _setup_prototypes(self) -> None:
        u = self.u32
        u.DefWindowProcW.restype = LRESULT; u.DefWindowProcW.argtypes = [W.HWND, c_uint, W.WPARAM, W.LPARAM]
        u.PostMessageW.argtypes = [W.HWND, c_uint, W.WPARAM, W.LPARAM]
        u.SendMessageW.restype = LRESULT; u.SendMessageW.argtypes = [W.HWND, c_uint, W.WPARAM, W.LPARAM]
        u.CreateWindowExW.restype = W.HWND
        u.CreateWindowExW.argtypes = [c_uint, c_wchar_p, c_wchar_p, c_uint, c_int, c_int, c_int, c_int, W.HWND, W.HANDLE, W.HINSTANCE, c_void_p]
        u.GetClientRect.argtypes = [W.HWND, POINTER(RECT)]
        u.ShowWindow.argtypes = [W.HWND, c_int]
        u.SetWindowPos.argtypes = [W.HWND, W.HWND, c_int, c_int, c_int, c_int, c_uint]
        u.SetWindowTextW.argtypes = [W.HWND, c_wchar_p]
        u.IsZoomed.argtypes = [W.HWND]
        u.GetDpiForWindow.argtypes = [W.HWND]; u.GetDpiForWindow.restype = c_uint
        self.k32.GetModuleHandleW.restype = W.HINSTANCE
        self.ole.CoTaskMemFree.argtypes = [c_void_p]
        sh = C.windll.shell32; sh.Shell_NotifyIconW.argtypes = [c_uint, POINTER(NOTIFYICONDATAW)]
        u.CreateIconFromResourceEx.restype = c_void_p; u.CreateIconFromResourceEx.argtypes = [c_char_p_t, c_uint, c_int, c_uint, c_int, c_int, c_uint]
        u.CreatePopupMenu.restype = c_void_p; u.AppendMenuW.argtypes = [c_void_p, c_uint, c_size_t, c_wchar_p]
        u.TrackPopupMenu.argtypes = [c_void_p, c_uint, c_int, c_int, c_int, W.HWND, c_void_p]; u.DestroyMenu.argtypes = [c_void_p]

    # -------------------------------------------------------------- oluşturma
    def create(self) -> None:
        try: C.windll.user32.SetProcessDpiAwarenessContext(c_void_p(-4))      # PerMonitorV2
        except Exception: pass
        loader = find_loader()
        if not loader:
            raise RuntimeError("WebView2Loader.dll bulunamadı. `spectra fetch-loader` çalıştırın "
                               "veya FW_WEBVIEW2_LOADER ortam değişkenini ayarlayın.")
        if not runtime_version():
            raise RuntimeError("WebView2 Runtime kurulu değil: https://go.microsoft.com/fwlink/p/?LinkId=2124703")
        self.ole.CoInitializeEx(None, 2)                                         # STA
        self.loader = C.WinDLL(loader)
        self.main_thread = threading.get_ident()
        self._create_window()
        self._noop = ComCallback([c_long, c_wchar_p], lambda hr, s: None)
        self._create_env()

    def _create_window(self) -> None:
        cfg, u = self.cfg, self.u32
        hinst = self.k32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._proc)
        self._wm_taskbar = u.RegisterWindowMessageW("TaskbarCreated")
        wc = WNDCLASSEXW(); wc.cbSize = C.sizeof(wc); wc.lpfnWndProc = self._wndproc; wc.hInstance = hinst
        wc.hCursor = u.LoadCursorW(None, c_void_p(32512)); wc.lpszClassName = "FWWindow"; wc.hbrBackground = 0
        wc.hIcon = 0
        if not u.RegisterClassExW(byref(wc)) and C.GetLastError() != 1410: raise OSError("RegisterClassEx başarısız")
        scale = (C.windll.user32.GetDpiForSystem() or 96) / 96
        w, h = int(cfg.width * scale), int(cfg.height * scale)
        style = WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN
        if not cfg.resizable: style &= ~(WS_THICKFRAME | WS_MAXIMIZEBOX)
        x = y = 0x80000000 - 2 ** 32       # CW_USEDEFAULT
        if cfg.center:
            r = RECT(); u.SystemParametersInfoW(0x30, 0, byref(r), 0)
            x, y = r.left + ((r.right - r.left) - w) // 2, r.top + ((r.bottom - r.top) - h) // 2
        self.hwnd = u.CreateWindowExW(0, "FWWindow", cfg.title, style, x, y, w, h, None, None, hinst, None)
        if not self.hwnd: raise OSError("CreateWindowEx başarısız")
        if not cfg.decorations:
            try:   # 1px DWM çerçevesi → gölge
                m = (c_int * 4)(0, 0, 1, 0); C.windll.dwmapi.DwmExtendFrameIntoClientArea(W.HWND(self.hwnd), m)
            except Exception: pass
            u.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x27)                     # FRAMECHANGED|NOMOVE|NOSIZE|NOZORDER
        if cfg.icon and os.path.exists(cfg.icon):
            ic = u.LoadImageW(None, cfg.icon, 1, 0, 0, 0x10 | 0x40)               # IMAGE_ICON, LR_LOADFROMFILE|LR_DEFAULTSIZE
            if ic: u.SendMessageW(self.hwnd, 0x80, 1, ic); u.SendMessageW(self.hwnd, 0x80, 0, ic)
        u.ShowWindow(self.hwnd, SW_SHOW); u.UpdateWindow(self.hwnd)

    def _create_env(self) -> None:
        user_data = os.path.join(self.cfg.data_dir or os.path.join(os.environ.get("LOCALAPPDATA", "."), self.cfg.app_id), "EBWebView")
        os.makedirs(user_data, exist_ok=True)
        self._h_env = ComCallback([c_long, c_void_p], self._on_env)
        fn = self.loader.CreateCoreWebView2EnvironmentWithOptions
        fn.argtypes = [c_wchar_p, c_wchar_p, c_void_p, c_void_p]; fn.restype = c_long
        check(fn(None, user_data, None, self._h_env.ptr), "CreateCoreWebView2EnvironmentWithOptions")

    def _on_env(self, hr: int, env: int) -> None:
        check(hr, "WebView2 ortamı")
        self.env = env; vcall(env, 1, [])                                         # AddRef
        self._h_ctrl = ComCallback([c_long, c_void_p], self._on_controller)
        check(vcall(env, 3, [W.HWND, c_void_p], self.hwnd, self._h_ctrl.ptr), "CreateCoreWebView2Controller")

    def _on_controller(self, hr: int, ctrl: int) -> None:
        check(hr, "WebView2 denetleyicisi")
        self.ctrl = ctrl; vcall(ctrl, 1, [])
        core = c_void_p()
        check(vcall(ctrl, 25, [POINTER(c_void_p)], byref(core)), "get_CoreWebView2"); self.core = core.value
        # ayarlar
        st = c_void_p(); vcall(self.core, 3, [POINTER(c_void_p)], byref(st))
        dev = 1 if self.cfg.devtools else 0
        vcall(st.value, 12, [c_int], dev)                                         # put_AreDevToolsEnabled
        vcall(st.value, 14, [c_int], dev)                                         # put_AreDefaultContextMenusEnabled
        vcall(st.value, 10, [c_int], 0)                                           # put_IsStatusBarEnabled
        vcall(st.value, 18, [c_int], 0)                                           # put_IsZoomControlEnabled
        release(st.value)
        tok = c_int64()
        # mesajlar / kaynaklar / gezinme
        self._h_msg = ComCallback([c_void_p, c_void_p], self._on_web_message)
        vcall(self.core, 34, [c_void_p, POINTER(c_int64)], self._h_msg.ptr, byref(tok))
        self._h_res = ComCallback([c_void_p, c_void_p], self._on_resource)
        vcall(self.core, 55, [c_void_p, POINTER(c_int64)], self._h_res.ptr, byref(tok))
        for pat in ("https://app.localhost/*", "https://res.localhost/*"):
            vcall(self.core, 57, [c_wchar_p, c_int], pat, 0)                      # AddWebResourceRequestedFilter(ALL)
        self._h_nav = ComCallback([c_void_p, c_void_p], self._on_nav_starting)
        vcall(self.core, 7, [c_void_p, POINTER(c_int64)], self._h_nav.ptr, byref(tok))
        self._h_perm = ComCallback([c_void_p, c_void_p], self._on_permission_requested)
        vcall(self.core, 15, [c_void_p, POINTER(c_int64)], self._h_perm.ptr, byref(tok))  # add_PermissionRequested
        self._h_newwin = ComCallback([c_void_p, c_void_p], self._on_new_window)
        vcall(self.core, 44, [c_void_p, POINTER(c_int64)], self._h_newwin.ptr, byref(tok))
        vcall(self.core, 27, [c_wchar_p, c_void_p], self.cfg.init_script, self._noop.ptr)   # AddScriptToExecuteOnDocumentCreated
        self._resize()
        for f in self._after_ready: f()
        self._after_ready.clear()

    # -------------------------------------------------------------- COM olayları
    def _on_web_message(self, sender: int, args: int) -> None:
        p = c_void_p()
        if vcall(args, 5, [POINTER(c_void_p)], byref(p)) >= 0 and p.value:         # TryGetWebMessageAsString
            self.handler.on_message(_wstr(p.value))

    def _on_resource(self, sender: int, args: int) -> None:
        req = c_void_p(); vcall(args, 3, [POINTER(c_void_p)], byref(req))
        u = c_void_p(); vcall(req.value, 3, [POINTER(c_void_p)], byref(u)); url = _wstr(u.value)
        m = c_void_p(); vcall(req.value, 5, [POINTER(c_void_p)], byref(m)); method = _wstr(m.value)
        headers = {}
        hh = c_void_p()
        if vcall(req.value, 9, [POINTER(c_void_p)], byref(hh)) >= 0 and hh.value:
            for name in ("Range", "Accept"):
                v = c_void_p()
                if vcall(hh.value, 3, [c_wchar_p, POINTER(c_void_p)], name, byref(v)) >= 0 and v.value: headers[name] = _wstr(v.value)
            release(hh.value)
        release(req.value)
        r = self.handler.on_resource(url, method, headers)
        if r is None:
            from ..core.vfs import Response
            r = Response(404, {}, b"not found")
        stream = C.windll.shlwapi.SHCreateMemStream
        stream.restype = c_void_p; stream.argtypes = [c_char_p_t, c_uint]
        st = stream(r.body, len(r.body))
        hdr = "\r\n".join(f"{k}: {v}" for k, v in r.headers.items())
        resp = c_void_p()
        reason = {200: "OK", 206: "Partial Content", 204: "No Content", 404: "Not Found", 403: "Forbidden"}.get(r.status, "OK")
        check(vcall(self.env, 4, [c_void_p, c_int, c_wchar_p, c_wchar_p, POINTER(c_void_p)], st, r.status, reason, hdr, byref(resp)), "CreateWebResourceResponse")
        vcall(args, 5, [c_void_p], resp.value)                                     # put_Response
        release(resp.value); release(st)

    def _on_nav_starting(self, sender: int, args: int) -> None:
        u = c_void_p(); vcall(args, 3, [POINTER(c_void_p)], byref(u)); uri = _wstr(u.value)
        low = uri.lower()
        ok = low.startswith(("https://app.localhost", "https://res.localhost", "about:", "data:", "blob:")) or \
            any(uri.startswith(o) for o in self.cfg.allowed_origins)
        if not ok:
            vcall(args, 8, [c_int], 1)                                             # put_Cancel
            self.handler.on_navigation_blocked(uri); self.open_external(uri)

    def _on_new_window(self, sender: int, args: int) -> None:
        u = c_void_p(); vcall(args, 3, [POINTER(c_void_p)], byref(u)); uri = _wstr(u.value)
        vcall(args, 6, [c_int], 1)                                                 # put_Handled
        self.open_external(uri)

    def _on_permission_requested(self, sender: int, args: int) -> None:
        wv = getattr(self.cfg, "webview", None) or {}
        mode = str(wv.get("permissions", "auto")).lower()
        # COREWEBVIEW2_PERMISSION_STATE: 0=DEFAULT, 1=ALLOW, 2=DENY
        if mode == "allow":
            vcall(args, 7, [c_int], 1)                                             # put_State(ALLOW)
        elif mode == "deny":
            vcall(args, 7, [c_int], 2)                                             # put_State(DENY)
        elif wv.get("webrtc") or wv.get("media_stream"):
            vcall(args, 7, [c_int], 1)                                             # auto: ALLOW

    # -------------------------------------------------------------- pencere prosedürü
    def _proc(self, hwnd, msg, wp, lp) -> int:
        u = self.u32
        try:
            if msg == WM_APP_DISPATCH: self._drain(); return 0
            if msg == WM_SIZE:
                self.maximized = wp == 2; self._resize(); return 0
            if msg == WM_MOVE and self.ctrl: vcall(self.ctrl, 23, []); return 0
            if msg == WM_SETFOCUS and self.ctrl: vcall(self.ctrl, 12, [c_int], 0); return 0
            if msg == WM_GETMINMAXINFO and (self.cfg.min_width or self.cfg.min_height):
                s = (u.GetDpiForWindow(hwnd) or 96) / 96
                mm = (c_long * 10).from_address(lp); mm[6], mm[7] = int(self.cfg.min_width * s), int(self.cfg.min_height * s); return 0
            if msg == WM_NCCALCSIZE and wp and not self.cfg.decorations:
                if u.IsZoomed(hwnd):               # büyütülmüşken pencere ekranın dışına taşar → kenar kalınlığı kadar içeri çek
                    rc = RECT.from_address(lp)
                    fx = u.GetSystemMetrics(32) + u.GetSystemMetrics(92); fy = u.GetSystemMetrics(33) + u.GetSystemMetrics(92)
                    rc.left += fx; rc.top += fy; rc.right -= fx; rc.bottom -= fy
                return 0
            if msg == WM_CLOSE:
                if not self._closing and not self.handler.on_close_requested():      # close_to_tray: gizle, yok etme
                    u.ShowWindow(hwnd, SW_HIDE); return 0
                try: self.handler.on_closing()
                except Exception: pass
                u.DestroyWindow(hwnd); return 0
            if msg == WM_TRAY:
                ev = lp & 0xFFFF
                if ev == 0x202: self.handler.on_tray("click", None)                  # WM_LBUTTONUP
                elif ev == 0x203: self.handler.on_tray("double-click", None)         # WM_LBUTTONDBLCLK
                elif ev == 0x205: self._tray_menu()                                  # WM_RBUTTONUP
                elif ev == 0x405: self.handler.on_notification_click(self._nid)      # NIN_BALLOONUSERCLICK
                return 0
            if msg == self._wm_taskbar and self._tray_added: self._tray_added = False; self._tray_apply()   # explorer yeniden başladı
            if msg == WM_DESTROY:
                self._tray_remove(); u.PostQuitMessage(0); return 0
        except Exception:
            import traceback; traceback.print_exc()
        return u.DefWindowProcW(hwnd, msg, wp, lp)

    def _resize(self) -> None:
        if not self.ctrl: return
        r = RECT(); self.u32.GetClientRect(self.hwnd, byref(r))
        vcall(self.ctrl, 6, [RECT], r)                                             # put_Bounds

    # -------------------------------------------------------------- Driver API
    def run(self) -> None:
        msg = W.MSG()
        while self.u32.GetMessageW(byref(msg), None, 0, 0) > 0:
            self.u32.TranslateMessage(byref(msg)); self.u32.DispatchMessageW(byref(msg))

    def _wake(self) -> None: self.u32.PostMessageW(self.hwnd, WM_APP_DISPATCH, 0, 0)
    def quit(self) -> None:
        def go(): self._closing = True; self.u32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        self.dispatch(go)

    # ---------------------------------------------------------------- tepsi + bildirim (Shell_NotifyIcon)
    def _make_icon(self, data):
        if data:
            if data[:4] == b"\x00\x00\x01\x00" and len(data) > 22:          # .ico dosyası → ilk görüntünün baytları
                size, off = int.from_bytes(data[14:18], "little"), int.from_bytes(data[18:22], "little"); data = data[off:off + size]
            h = self.u32.CreateIconFromResourceEx(data, len(data), 1, 0x00030000, 0, 0, 0)   # PNG/DIB bellekten, diske yazmadan
            if h: return h
        return self.u32.LoadIconW(None, c_void_p(32512))                                      # IDI_APPLICATION

    def _nid_base(self, flags: int) -> "NOTIFYICONDATAW":
        d = NOTIFYICONDATAW(); d.cbSize = C.sizeof(d); d.hWnd = self.hwnd; d.uID = 1; d.uFlags = flags
        d.uCallbackMessage = WM_TRAY; d.hIcon = self._hicon; d.szTip = (self._tip or self.cfg.title)[:127]
        return d

    def _tray_apply(self) -> None:
        d = self._nid_base(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        C.windll.shell32.Shell_NotifyIconW(NIM_MODIFY if self._tray_added else NIM_ADD, byref(d)); self._tray_added = True

    def _tray_remove(self) -> None:
        if self._tray_added:
            C.windll.shell32.Shell_NotifyIconW(NIM_DELETE, byref(self._nid_base(0))); self._tray_added = False

    def set_tray(self, icon, tooltip, menu) -> bool:
        def go():
            self._hicon = self._make_icon(icon); self._tip = tooltip; self._menu = menu; self._tray_apply()
        self.dispatch(go); return True

    def _tray_menu(self) -> None:
        u = self.u32; h = u.CreatePopupMenu(); ids = {}
        for i, it in enumerate(self._menu, 1):
            if it.get("separator"): u.AppendMenuW(h, 0x800, 0, None); continue
            ids[i] = it["id"]; u.AppendMenuW(h, 0 if it.get("enabled", True) else 1, i, it["label"])
        pt = W.POINT(); u.GetCursorPos(byref(pt)); u.SetForegroundWindow(self.hwnd)
        cmd = u.TrackPopupMenu(h, 0x100 | 0x2 | 0x20, pt.x, pt.y, 0, self.hwnd, None)           # RETURNCMD|RIGHTBUTTON|BOTTOMALIGN
        u.PostMessageW(self.hwnd, 0, 0, 0); u.DestroyMenu(h)
        if cmd in ids: self.handler.on_tray("menu", ids[cmd])

    def notify(self, n: dict):
        """Balon/toast bildirimi (Windows 10/11'de toast olarak görünür). Tıklama: NIN_BALLOONUSERCLICK."""
        def go():
            if not self._tray_added:                        # tepsi kapalıysa bildirim için simge gerekir
                if self._hicon is None: self._hicon = self._make_icon(None)
                self._tray_apply()
            self._nid += 1
            d = self._nid_base(NIF_INFO); d.szInfoTitle = str(n["title"])[:63]; d.szInfo = str(n.get("body", ""))[:255]
            d.dwInfoFlags = {"critical": 3, "low": 0}.get(n.get("urgency"), 1) | (0x10 if n.get("silent") else 0)   # NIIF_ERROR/INFO, NIIF_NOSOUND
            C.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, byref(d))
        self.dispatch(go); return self._nid + 1

    def _when_ready(self, f) -> None:
        def go(): f() if self.core else self._after_ready.append(f)
        self.dispatch(go)

    def navigate(self, url: str) -> None: self._when_ready(lambda: vcall(self.core, 5, [c_wchar_p], url))
    def eval_js(self, js: str) -> None: self._when_ready(lambda: vcall(self.core, 29, [c_wchar_p, c_void_p], js, self._noop.ptr))
    def post_message(self, text: str) -> None: self._when_ready(lambda: vcall(self.core, 33, [c_wchar_p], text))   # PostWebMessageAsString

    def set_title(self, t): self.dispatch(lambda: self.u32.SetWindowTextW(self.hwnd, t))
    def minimize(self): self.dispatch(lambda: self.u32.ShowWindow(self.hwnd, SW_MINIMIZE))
    def set_maximized(self, on): self.dispatch(lambda: self.u32.ShowWindow(self.hwnd, SW_MAXIMIZE if on else SW_RESTORE))
    def set_size(self, w, h):
        s = (self.u32.GetDpiForWindow(self.hwnd) or 96) / 96
        self.dispatch(lambda: self.u32.SetWindowPos(self.hwnd, None, 0, 0, int(w * s), int(h * s), 0x16))
    def show(self, visible=True): self.dispatch(lambda: self.u32.ShowWindow(self.hwnd, SW_SHOW if visible else SW_HIDE))
    def focus(self): self.dispatch(lambda: (self.u32.ShowWindow(self.hwnd, SW_RESTORE if self.u32.IsIconic(self.hwnd) else SW_SHOW), self.u32.SetForegroundWindow(self.hwnd)))
    def close(self): self.quit()

    def set_fullscreen(self, on: bool) -> None:
        def go():
            u = self.u32; GWL_STYLE = -16
            if on:
                self._prev = (u.GetWindowLongW(self.hwnd, GWL_STYLE), RECT()); u.GetWindowRect(self.hwnd, byref(self._prev[1]))
                u.SetWindowLongW(self.hwnd, GWL_STYLE, self._prev[0] & ~WS_OVERLAPPEDWINDOW)
                u.SetWindowPos(self.hwnd, None, 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1), 0x24)
            elif getattr(self, "_prev", None):
                st, r = self._prev
                u.SetWindowLongW(self.hwnd, GWL_STYLE, st)
                u.SetWindowPos(self.hwnd, None, r.left, r.top, r.right - r.left, r.bottom - r.top, 0x24)
        self.dispatch(go)

    def start_drag(self) -> None:
        def go():
            self.u32.ReleaseCapture()
            self.u32.PostMessageW(self.hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
        self.dispatch(go)

    def start_resize(self, edge: str) -> None:
        if edge not in HT or not self.cfg.resizable: return
        def go():
            self.u32.ReleaseCapture()
            self.u32.PostMessageW(self.hwnd, WM_NCLBUTTONDOWN, HT[edge], 0)
        self.dispatch(go)

    # -------------------------------------------------------------- çoklu pencere (paylaşılan CoreWebView2Environment)
    def _extra_proc(self, hwnd, msg, wp, lp):
        wid = self._extra_by_hwnd.get(hwnd)
        rec = self._extra.get(wid) if wid else None
        if msg == WM_SIZE and rec and rec.get("ctrl"):
            r = RECT(); self.u32.GetClientRect(hwnd, byref(r))
            vcall(rec["ctrl"], 6, [RECT], r)
            return 0
        if msg == WM_DESTROY and wid:
            self._extra_by_hwnd.pop(hwnd, None)
            old = self._extra.pop(wid, None)
            if old and old.get("ctrl"):
                try: vcall(old["ctrl"], 24, [])
                except Exception: pass
            return 0
        return self.u32.DefWindowProcW(hwnd, msg, wp, lp)

    def open_window(self, win_id: str, url: str, *, title: str = "", width: int = 800, height: int = 600,
                    resizable: bool = True, decorations: bool = True, devtools: bool = False) -> bool:
        if not win_id or win_id == "main" or not self.env:
            return False
        return bool(self.call_sync(lambda: self._open_extra(win_id, url, title, width, height, resizable, decorations, devtools)))

    def _open_extra(self, win_id: str, url: str, title: str, width: int, height: int,
                    resizable: bool, decorations: bool, devtools: bool) -> bool:
        import json as _json
        u = self.u32
        if win_id in self._extra:
            rec = self._extra[win_id]
            u.ShowWindow(rec["hwnd"], SW_SHOW); u.SetForegroundWindow(rec["hwnd"])
            if url and rec.get("core"): vcall(rec["core"], 5, [c_wchar_p], url)
            return True
        hinst = self.k32.GetModuleHandleW(None)
        if not getattr(self, "_extra_wndproc", None):
            self._extra_wndproc = WNDPROC(self._extra_proc)
            wc = WNDCLASSEXW(); wc.cbSize = C.sizeof(wc); wc.lpfnWndProc = self._extra_wndproc
            wc.hInstance = hinst; wc.hCursor = u.LoadCursorW(None, c_void_p(32512)); wc.lpszClassName = "FWExtraWindow"
            u.RegisterClassExW(byref(wc))
        scale = (C.windll.user32.GetDpiForSystem() or 96) / 96
        w, h = int(width * scale), int(height * scale)
        style = (WS_OVERLAPPEDWINDOW if decorations else (WS_POPUP | WS_THICKFRAME)) | WS_CLIPCHILDREN
        if not resizable: style &= ~(WS_THICKFRAME | WS_MAXIMIZEBOX)
        r = RECT(); u.SystemParametersInfoW(0x30, 0, byref(r), 0)
        x, y = r.left + ((r.right - r.left) - w) // 2, r.top + ((r.bottom - r.top) - h) // 2
        hwnd = u.CreateWindowExW(0, "FWExtraWindow", title or self.cfg.title, style, x, y, w, h, None, None, hinst, None)
        if not hwnd: return False
        rec: dict = {"hwnd": hwnd, "ctrl": 0, "core": 0, "cbs": [], "pending": []}
        self._extra[win_id] = rec; self._extra_by_hwnd[hwnd] = win_id
        def _on_ctrl(hr: int, ctrl: int):
            if hr < 0 or not ctrl: return
            rec["ctrl"] = ctrl; vcall(ctrl, 1, [])
            core = c_void_p(); vcall(ctrl, 25, [POINTER(c_void_p)], byref(core)); rec["core"] = core.value
            st = c_void_p(); vcall(rec["core"], 3, [POINTER(c_void_p)], byref(st))
            dev = 1 if devtools else 0
            vcall(st.value, 12, [c_int], dev); vcall(st.value, 14, [c_int], dev); release(st.value)
            tok = c_int64()
            h_msg = ComCallback([c_void_p, c_void_p], self._on_web_message)
            h_res = ComCallback([c_void_p, c_void_p], self._on_resource)
            h_nav = ComCallback([c_void_p, c_void_p], self._on_nav_starting)
            h_perm = ComCallback([c_void_p, c_void_p], self._on_permission_requested)
            rec["cbs"].extend([h_msg, h_res, h_nav, h_perm])
            vcall(rec["core"], 34, [c_void_p, POINTER(c_int64)], h_msg.ptr, byref(tok))
            vcall(rec["core"], 55, [c_void_p, POINTER(c_int64)], h_res.ptr, byref(tok))
            for pat in ("https://app.localhost/*", "https://res.localhost/*"):
                vcall(rec["core"], 57, [c_wchar_p, c_int], pat, 0)
            vcall(rec["core"], 7, [c_void_p, POINTER(c_int64)], h_nav.ptr, byref(tok))
            vcall(rec["core"], 15, [c_void_p, POINTER(c_int64)], h_perm.ptr, byref(tok))
            init = f"window.__SPECTRA_WINDOW_ID__={_json.dumps(win_id)};\n" + self.cfg.init_script
            vcall(rec["core"], 27, [c_wchar_p, c_void_p], init, self._noop.ptr)
            cr = RECT(); u.GetClientRect(hwnd, byref(cr)); vcall(ctrl, 6, [RECT], cr)
            if url: vcall(rec["core"], 5, [c_wchar_p], url)
            for fn in rec["pending"]: fn()
            rec["pending"].clear()
        h_ctrl = ComCallback([c_long, c_void_p], _on_ctrl); rec["cbs"].append(h_ctrl)
        vcall(self.env, 3, [W.HWND, c_void_p], hwnd, h_ctrl.ptr)
        u.ShowWindow(hwnd, SW_SHOW); u.UpdateWindow(hwnd)
        return True

    def close_window(self, win_id: str) -> bool:
        if win_id not in self._extra: return False
        self.dispatch(lambda: self.u32.DestroyWindow(self._extra[win_id]["hwnd"]) if win_id in self._extra else None)
        return True

    def focus_window(self, win_id: str) -> bool:
        if win_id == "main": self.focus(); return True
        if win_id not in self._extra: return False
        def _do():
            rec = self._extra.get(win_id)
            if rec: self.u32.ShowWindow(rec["hwnd"], SW_SHOW); self.u32.SetForegroundWindow(rec["hwnd"])
        self.dispatch(_do); return True

    def list_windows(self) -> list[str]:
        return ["main", *list(self._extra.keys())]

    def eval_js_window(self, win_id: str, js: str) -> bool:
        if win_id == "main": self.eval_js(js); return True
        if win_id not in self._extra: return False
        def _do():
            rec = self._extra.get(win_id)
            if not rec: return
            fn = lambda: vcall(rec["core"], 29, [c_wchar_p, c_void_p], js, self._noop.ptr)
            fn() if rec.get("core") else rec["pending"].append(fn)
        self.dispatch(_do); return True

    def post_message_to(self, win_id: str, text: str) -> bool:
        if win_id == "main": self.post_message(text); return True
        if win_id not in self._extra: return False
        def _do():
            rec = self._extra.get(win_id)
            if not rec: return
            fn = lambda: vcall(rec["core"], 33, [c_wchar_p], text)
            fn() if rec.get("core") else rec["pending"].append(fn)
        self.dispatch(_do); return True


c_char_p_t = C.c_char_p
