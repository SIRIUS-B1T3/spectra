"""Linux sürücüsü: GTK3 + WebKit2GTK (4.1 / 4.0) — yalnızca ctypes.

Not: GTK4 + WebKitGTK 6.0 (farklı API) yol haritasındadır; bugün GTK3 her dağıtımda mevcut
ve WebKit2GTK 4.1 hâlâ yaygın olduğu için ilk hedef budur.
"""
from __future__ import annotations

import ctypes as C
import os
import sys
import threading
from ctypes import CFUNCTYPE, c_char_p, c_double, c_int, c_long, c_size_t, c_ssize_t, c_uint, c_ulong, c_void_p
from typing import Optional

from .base import Driver, WindowConfig

P = c_void_p


def _lib_with_errors(*names: str):
    errs: list[str] = []
    for n in names:
        try: return C.CDLL(n), []
        except OSError as e: errs.append(f"{n}: {e}")
    return None, errs


def _lib(*names: str):
    lib, _ = _lib_with_errors(*names)
    return lib


def _fn(lib, name: str, res, *args):
    try: f = getattr(lib, name)
    except AttributeError: return None
    f.restype, f.argtypes = res, list(args)
    return f


class _GdkEventButton(C.Structure):
    _fields_ = [("type", c_int), ("window", P), ("send_event", C.c_int8), ("time", C.c_uint32),
                ("x", c_double), ("y", c_double), ("axes", P), ("state", c_uint), ("button", c_uint),
                ("device", P), ("x_root", c_double), ("y_root", c_double)]


class _GdkEventWindowState(C.Structure):
    _fields_ = [("type", c_int), ("window", P), ("send_event", C.c_int8), ("changed", c_uint), ("new_state", c_uint)]


_EDGES = {"nw": 0, "n": 1, "ne": 2, "w": 3, "e": 4, "sw": 5, "s": 6, "se": 7}
_SRC_FUNC = CFUNCTYPE(c_int, P)
_SCHEME_CB = CFUNCTYPE(None, P, P)
_MSG_CB = CFUNCTYPE(None, P, P, P)
_LOAD_CB = CFUNCTYPE(None, P, c_int, P)
_POLICY_CB = CFUNCTYPE(c_int, P, P, c_int, P)
_EVENT_CB = CFUNCTYPE(c_int, P, P, P)
_NOARG_CB = CFUNCTYPE(None, P, P)
_CTXMENU_CB = CFUNCTYPE(c_int, P, P, P, P, P)


class LinuxWebKitDriver(Driver):
    platform = "linux"

    def __init__(self, cfg: WindowConfig, handler):
        super().__init__(cfg, handler)
        load_errs: list[str] = []
        def _load(*names: str):
            lib, errs = _lib_with_errors(*names)
            if not lib: load_errs.extend(errs)
            return lib

        self.gobj = _load("libgobject-2.0.so.0"); self.glib = _lib("libglib-2.0.so.0")
        self.gio = _lib("libgio-2.0.so.0"); self.gtk = _load("libgtk-3.so.0"); self.gdk = _lib("libgdk-3.so.0")
        self.wk = _load("libwebkit2gtk-4.1.so.0", "libwebkit2gtk-4.0.so.37")
        self.jsc = _lib("libjavascriptcoregtk-4.1.so.0", "libjavascriptcoregtk-4.0.so.18")
        self.soup = _lib("libsoup-3.0.so.0", "libsoup-2.4.so.1")
        if not (self.gtk and self.wk and self.gobj):
            detail = ("\n  dlopen ayrıntısı:\n    - " + "\n    - ".join(load_errs)) if load_errs else ""
            raise RuntimeError(
                "GTK3/WebKit2GTK yüklenemedi. Kurulum:\n"
                "  Debian/Ubuntu: sudo apt install libgtk-3-0 libwebkit2gtk-4.1-0\n"
                "  Fedora:        sudo dnf install gtk3 webkit2gtk4.1\n"
                "  Arch:          sudo pacman -S gtk3 webkit2gtk-4.1" + detail)
        self._keep: list = []                     # callback'lerin GC'lenmesini önler
        self.window = self.view = self.ucm = self._ctx = None
        self._extra: dict[str, dict] = {}         # ikincil pencereler (paylaşılan WebKitWebContext)
        self._last_btn = (1, 0.0, 0.0, 0)         # (button, x_root, y_root, time)
        self._ready = threading.Event()
        self._bind()
        self._pre_init()

    # ---------------------------------------------------------------- ctypes bağları
    def _bind(self) -> None:
        g, k, w = self.gobj, self.gtk, self.wk
        self.g_signal_connect = _fn(g, "g_signal_connect_data", c_ulong, P, c_char_p, P, P, P, c_int)
        self.g_idle_add = _fn(self.glib, "g_idle_add", c_uint, P, P)
        self.g_free = _fn(self.glib, "g_free", None, P)
        self.g_bytes_new = _fn(self.glib, "g_bytes_new", P, c_char_p, c_size_t)
        self.g_bytes_unref = _fn(self.glib, "g_bytes_unref", None, P)
        self.g_mis_from_bytes = _fn(self.gio, "g_memory_input_stream_new_from_bytes", P, P)
        self.g_object_unref = _fn(g, "g_object_unref", None, P)
        self.gtk_init_check = _fn(k, "gtk_init_check", c_int, P, P)
        self.gtk_widget_get_window = _fn(k, "gtk_widget_get_window", P, P)
        self.gdk_win_set_decor = _fn(self.gdk, "gdk_window_set_decorations", None, P, c_int) if self.gdk else None
        self.gdk_screen_get_default = _fn(self.gdk, "gdk_screen_get_default", P)
        self.gdk_screen_is_composited = _fn(self.gdk, "gdk_screen_is_composited", c_int, P)
        self.gdk_screen_get_rgba_visual = _fn(self.gdk, "gdk_screen_get_rgba_visual", P, P)
        self.gtk_widget_set_visual = _fn(k, "gtk_widget_set_visual", None, P, P)
        self.gtk_widget_set_app_paintable = _fn(k, "gtk_widget_set_app_paintable", None, P, c_int)
        self.gtk_css_new = _fn(k, "gtk_css_provider_new", P)
        self.gtk_css_load = _fn(k, "gtk_css_provider_load_from_data", c_int, P, c_char_p, c_ssize_t, P)
        self.gtk_ctx_add_provider = _fn(k, "gtk_style_context_add_provider_for_screen", None, P, P, c_uint)
        self.wk_set_bg = _fn(self.wk, "webkit_web_view_set_background_color", None, P, P)
        g = self.gio
        self.g_bus_get_sync = _fn(g, "g_bus_get_sync", P, c_int, P, P)
        self.g_dbus_call_sync = _fn(g, "g_dbus_connection_call_sync", P, P, c_char_p, c_char_p, c_char_p, c_char_p, P, P, c_int, c_int, P, P)
        self.g_dbus_subscribe = _fn(g, "g_dbus_connection_signal_subscribe", c_uint, P, c_char_p, c_char_p, c_char_p, c_char_p, c_char_p, c_int, P, P, P)
        self.g_variant_new_parsed = _fn(self.glib, "g_variant_new_parsed", P, c_char_p)
        self.g_variant_child = _fn(self.glib, "g_variant_get_child_value", P, P, c_size_t)
        self.g_variant_u32 = _fn(self.glib, "g_variant_get_uint32", c_uint, P)
        self.g_variant_bool = _fn(self.glib, "g_variant_get_boolean", c_int, P)
        self.g_variant_unref = _fn(self.glib, "g_variant_unref", None, P)
        self.g_error_free = _fn(self.glib, "g_error_free", None, P)
        for n, res, *a in [("gtk_menu_new", P), ("gtk_menu_item_new_with_label", P, c_char_p), ("gtk_separator_menu_item_new", P),
                           ("gtk_menu_shell_append", None, P, P), ("gtk_widget_set_sensitive", None, P, c_int)]:
            setattr(self, n, _fn(k, n, res, *a))
        self.appind = _lib("libayatana-appindicator3.so.1", "libappindicator3.so.1")
        a = self.appind
        self.ai_new = _fn(a, "app_indicator_new_with_path", P, c_char_p, c_char_p, c_int, c_char_p) if a else None
        self.ai_status = _fn(a, "app_indicator_set_status", None, P, c_int) if a else None
        self.ai_menu = _fn(a, "app_indicator_set_menu", None, P, P) if a else None
        self.ai_title = _fn(a, "app_indicator_set_title", None, P, c_char_p) if a else None
        self.ai_icon = _fn(a, "app_indicator_set_icon_full", None, P, c_char_p, c_char_p) if a else None
        self.ai_secondary = _fn(a, "app_indicator_set_secondary_activate_target", None, P, P) if a else None
        self.cairo = _lib("libcairo.so.2")
        self.cairo_set_operator = _fn(self.cairo, "cairo_set_operator", None, P, c_int) if self.cairo else None
        self.cairo_set_source_rgba = _fn(self.cairo, "cairo_set_source_rgba", None, P, c_double, c_double, c_double, c_double) if self.cairo else None
        self.cairo_paint = _fn(self.cairo, "cairo_paint", None, P) if self.cairo else None
        self.g_unix_signal_add = _fn(self.glib, "g_unix_signal_add", c_uint, c_int, P, P)
        self.gtk_main = _fn(k, "gtk_main", None); self.gtk_main_quit = _fn(k, "gtk_main_quit", None)
        for n, res, *a in [
            ("gtk_window_new", P, c_int), ("gtk_window_set_title", None, P, c_char_p),
            ("gtk_window_set_default_size", None, P, c_int, c_int), ("gtk_window_set_decorated", None, P, c_int),
            ("gtk_window_set_resizable", None, P, c_int), ("gtk_window_set_position", None, P, c_int),
            ("gtk_widget_set_size_request", None, P, c_int, c_int), ("gtk_container_add", None, P, P),
            ("gtk_widget_show_all", None, P), ("gtk_widget_show", None, P), ("gtk_widget_hide", None, P),
            ("gtk_widget_destroy", None, P), ("gtk_window_iconify", None, P), ("gtk_window_maximize", None, P),
            ("gtk_window_unmaximize", None, P), ("gtk_window_fullscreen", None, P), ("gtk_window_unfullscreen", None, P),
            ("gtk_window_present", None, P), ("gtk_window_resize", None, P, c_int, c_int),
            ("gtk_window_set_icon_from_file", c_int, P, c_char_p, P),
            ("gtk_window_begin_move_drag", None, P, c_int, c_int, c_int, c_uint),
            ("gtk_window_begin_resize_drag", None, P, c_int, c_int, c_int, c_int, c_uint),
        ]:
            setattr(self, n, _fn(k, n, res, *a))
        wk = self.wk
        self.wk_ctx_default = _fn(wk, "webkit_web_context_get_default", P)
        self.wk_dm_new = getattr(wk, "webkit_website_data_manager_new", None)
        if self.wk_dm_new: self.wk_dm_new.restype = P
        self.wk_ctx_new_dm = _fn(wk, "webkit_web_context_new_with_website_data_manager", P, P)
        self.wk_register_scheme = _fn(wk, "webkit_web_context_register_uri_scheme", None, P, c_char_p, P, P, P)
        self.wk_sec = _fn(wk, "webkit_web_context_get_security_manager", P, P)
        self.wk_sec_cors = _fn(wk, "webkit_security_manager_register_uri_scheme_as_cors_enabled", None, P, c_char_p)
        self.wk_sec_secure = _fn(wk, "webkit_security_manager_register_uri_scheme_as_secure", None, P, c_char_p)
        self.wk_view_new = _fn(wk, "webkit_web_view_new_with_context", P, P)
        self.wk_get_ucm = _fn(wk, "webkit_web_view_get_user_content_manager", P, P)
        self.wk_load_uri = _fn(wk, "webkit_web_view_load_uri", None, P, c_char_p)
        self.wk_eval = _fn(wk, "webkit_web_view_evaluate_javascript", None, P, c_char_p, c_ssize_t, c_char_p, c_char_p, P, P, P)
        self.wk_run_js = _fn(wk, "webkit_web_view_run_javascript", None, P, c_char_p, P, P, P) if not self.wk_eval else None
        self.wk_settings = _fn(wk, "webkit_web_view_get_settings", P, P)
        self.wk_set_dev = _fn(wk, "webkit_settings_set_enable_developer_extras", None, P, c_int)
        self.wk_set_console = _fn(wk, "webkit_settings_set_enable_write_console_messages_to_stdout", None, P, c_int)
        self.wk_set_media_stream = _fn(wk, "webkit_settings_set_enable_media_stream", None, P, c_int)
        self.wk_set_webrtc = _fn(wk, "webkit_settings_set_enable_webrtc", None, P, c_int)
        self.wk_set_mediasource = _fn(wk, "webkit_settings_set_enable_mediasource", None, P, c_int)
        self.wk_set_webaudio = _fn(wk, "webkit_settings_set_enable_webaudio", None, P, c_int)
        self.wk_set_webgl = _fn(wk, "webkit_settings_set_enable_webgl", None, P, c_int)
        self.wk_set_autoplay_gesture = _fn(wk, "webkit_settings_set_media_playback_requires_user_gesture", None, P, c_int)
        self.wk_set_clipboard = _fn(wk, "webkit_settings_set_javascript_can_access_clipboard", None, P, c_int)
        self.wk_set_user_agent = _fn(wk, "webkit_settings_set_user_agent", None, P, c_char_p)
        self.wk_perm_allow = _fn(wk, "webkit_permission_request_allow", None, P)
        self.wk_perm_deny = _fn(wk, "webkit_permission_request_deny", None, P)
        self.wk_script_new = _fn(wk, "webkit_user_script_new", P, c_char_p, c_int, c_int, P, P)
        self.wk_add_script = _fn(wk, "webkit_user_content_manager_add_script", None, P, P)
        self.wk_reg_handler = _fn(wk, "webkit_user_content_manager_register_script_message_handler", c_int, P, c_char_p)
        self.wk_js_value = _fn(wk, "webkit_javascript_result_get_js_value", P, P)
        self.jsc_to_string = _fn(self.jsc, "jsc_value_to_string", P, P) if self.jsc else None
        self.wk_resp_new = _fn(wk, "webkit_uri_scheme_response_new", P, P, c_ssize_t)
        self.wk_resp_status = _fn(wk, "webkit_uri_scheme_response_set_status", None, P, c_uint, c_char_p)
        self.wk_resp_ctype = _fn(wk, "webkit_uri_scheme_response_set_content_type", None, P, c_char_p)
        self.wk_resp_headers = _fn(wk, "webkit_uri_scheme_response_set_http_headers", None, P, P)
        self.wk_req_finish_resp = _fn(wk, "webkit_uri_scheme_request_finish_with_response", None, P, P)
        self.wk_req_finish = _fn(wk, "webkit_uri_scheme_request_finish", None, P, P, c_ssize_t, c_char_p)
        self.wk_req_uri = _fn(wk, "webkit_uri_scheme_request_get_uri", c_char_p, P)
        self.wk_req_method = _fn(wk, "webkit_uri_scheme_request_get_http_method", c_char_p, P)
        self.wk_req_headers = _fn(wk, "webkit_uri_scheme_request_get_http_headers", P, P)
        self.wk_pd_action = _fn(wk, "webkit_navigation_policy_decision_get_navigation_action", P, P)
        self.wk_action_req = _fn(wk, "webkit_navigation_action_get_request", P, P)
        self.wk_req_get_uri = _fn(wk, "webkit_uri_request_get_uri", c_char_p, P)
        self.wk_pd_ignore = _fn(wk, "webkit_policy_decision_ignore", None, P)
        self.wk_pd_use = _fn(wk, "webkit_policy_decision_use", None, P)
        s = self.soup
        self.soup_hdr_new = _fn(s, "soup_message_headers_new", P, c_int) if s else None
        self.soup_hdr_append = _fn(s, "soup_message_headers_append", None, P, c_char_p, c_char_p) if s else None
        self.soup_hdr_get = _fn(s, "soup_message_headers_get_one", c_char_p, P, c_char_p) if s else None

    def _webkit_version(self):
        wk = getattr(self, "wk", None)
        try: return (int(wk.webkit_get_major_version()), int(wk.webkit_get_minor_version())) if wk else None
        except Exception: return None

    def _apply_gpu_policy(self, version=None) -> str:
        """WebKitGTK'nin DMABuf/GBM render yolu bazı sürücü kombinasyonlarında (özellikle NVIDIA özel sürücüsü + Wayland, hibrit GPU)
        "Failed to create GBM buffer" ile çizimi kilitler. Basamaklı çözüm (kullanıcının kendi değişkenleri her zaman önceliklidir):
          native   → dokunma · compat → DMABuf kapalı (WEBKIT_DISABLE_DMABUF_RENDERER) · software → ek olarak hızlandırmalı kompozisyon kapalı
          auto     → NVIDIA özel sürücüsü yüklüyse: WebKitGTK ≥ 2.54 ise native (kullanıcı raporu), değilse software; NVIDIA yoksa native.
        Neden software: NVIDIA'da yalnız DMABuf'ı kapatmak (compat) GBM hatasını giderir ama hızlandırmalı kompozisyon açık kaldığı için
        WebKitGTK yalnız geçersiz kılınan (dirty) bölgeleri çizebilir; değişmeyen alanlar boş kalır. software bunu garanti eder (CPU render).
        Donanım hızlandırma isteyen NVIDIA kullanıcıları `linux_gpu: "compat"` ile geri alabilir.   Geçersiz kılma: config `linux_gpu` / FW_LINUX_GPU."""
        env = os.environ
        mode = env.get("FW_LINUX_GPU") or self.cfg.linux_gpu or "auto"
        self.gpu_reason = ""
        if mode == "auto":
            nv = os.path.exists("/proc/driver/nvidia/version"); ver = version or self._webkit_version()
            if not nv: mode, self.gpu_reason = "native", " (auto)"
            elif ver and ver >= (2, 54): mode, self.gpu_reason = "native", f" (auto: NVIDIA var ama WebKitGTK {ver[0]}.{ver[1]} ≥ 2.54; KDE'de native sorunsuz raporlandı)"
            else: mode, self.gpu_reason = "software", " (auto: NVIDIA sürücüsü + eski/bilinmeyen WebKitGTK)"
        if mode in ("compat", "software"): env.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
        if mode == "software": env.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
        self.gpu_mode = mode
        return mode

    def _pre_init(self) -> None:
        """GDK arka ucu GTK başlamadan seçilmelidir. Çerçevesiz pencere + Wayland oturumunda XWayland tercih edilir:
        GTK3'ün Wayland'de başlık çubuğunu kapatması (KWin/GNOME'da) güvenilir değil; X11'de _MOTIF_WM_HINTS ile garantili.
        `window.linux_backend` = "wayland" ile ya da GDK_BACKEND ortam değişkeniyle geçersiz kılınabilir."""
        cfg, env = self.cfg, os.environ
        self._apply_gpu_policy()
        if not env.get("GDK_BACKEND"):
            if cfg.linux_backend in ("x11", "wayland"): env["GDK_BACKEND"] = cfg.linux_backend
            elif cfg.linux_backend == "auto" and not cfg.decorations and env.get("WAYLAND_DISPLAY") and env.get("DISPLAY"):
                env["GDK_BACKEND"] = "x11"
        if not self.gtk_init_check(None, None):
            raise RuntimeError("GTK başlatılamadı (DISPLAY/WAYLAND_DISPLAY tanımlı mı?)")
        self._screen = self.gdk_screen_get_default()
        self._rgba = None
        if cfg.transparent and self._screen and self.gdk_screen_is_composited(self._screen):
            self._rgba = self.gdk_screen_get_rgba_visual(self._screen)
        self.transparent_active = bool(self._rgba)
        self._dbus_conn = None; self._indicator = None; self._tray_ptrs: dict = {}; self._tray_menu_ptr = None; self._tray_icon_name = None
        self._tray_avail = None; self._sig_subscribed = False        # D-Bus'a YALNIZ tepsi/bildirim gerçekten kullanılınca dokunulur

    # ---------------------------------------------------------------- D-Bus
    @property
    def tray_available(self) -> bool:
        """Tepsi: appindicator kütüphanesi + StatusNotifierWatcher (KDE'de hazır; GNOME'da uzantı). İlk erişimde, tembel hesaplanır."""
        if self._tray_avail is None:
            host = bool(os.environ.get("FW_TRAY_FORCE")) or self._name_has_owner(b"org.kde.StatusNotifierWatcher")
            self._tray_avail = bool(self.appind and self.ai_new and host)
        return self._tray_avail

    def _dbus(self):
        if self._dbus_conn is None:
            if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):         # `dbus-launch` ile otomatik daemon başlatma → sahipsiz süreç bırakır
                sock = f"/run/user/{os.getuid()}/bus"
                if os.path.exists(sock): os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={sock}"
                else: self._dbus_conn = False; return None
            err = P()
            self._dbus_conn = self.g_bus_get_sync(2, None, C.byref(err)) or False            # G_BUS_TYPE_SESSION
            if err: self.g_error_free(err)
        return self._dbus_conn or None

    def _call(self, name: bytes, path: bytes, iface: bytes, method: bytes, params: bytes):
        conn = self._dbus()
        if not conn: return None
        err = P()
        res = self.g_dbus_call_sync(conn, name, path, iface, method, self.g_variant_new_parsed(params), None, 0, 2000, None, C.byref(err))
        if err: self.g_error_free(err)
        return res

    def _name_has_owner(self, name: bytes) -> bool:
        res = self._call(b"org.freedesktop.DBus", b"/org/freedesktop/DBus", b"org.freedesktop.DBus", b"NameHasOwner", b"('" + name + b"',)")
        if not res: return False
        ch = self.g_variant_child(res, 0); ok = bool(self.g_variant_bool(ch)); self.g_variant_unref(ch); self.g_variant_unref(res)
        return ok

    @staticmethod
    def _gv(s) -> str:     # GVariant metin biçimi için güvenli tek tırnaklı dize
        return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "") + "'"

    def notify(self, n: dict):
        """org.freedesktop.Notifications.Notify; servis yoksa `notify-send` yedeği."""
        if not self._sig_subscribed: self._sig_subscribed = True; self._subscribe_notification_signals()    # tıklama sinyali: ilk bildirimde
        icon = n.get("icon") or ""
        urg = {"low": 0, "normal": 1, "critical": 2}.get(n.get("urgency", "normal"), 1)
        q = self._gv
        txt = (f"({q(n.get('app_name') or self.cfg.title)}, uint32 {int(n.get('replace_id') or 0)}, {q(icon)}, {q(n['title'])}, {q(n.get('body', ''))}, "
               f"['default', {q('Open')}], {{'urgency': <byte {urg}>, 'suppress-sound': <{'true' if n.get('silent') else 'false'}>}}, int32 -1)")
        res = self._call(b"org.freedesktop.Notifications", b"/org/freedesktop/Notifications", b"org.freedesktop.Notifications", b"Notify", txt.encode())
        if res:
            ch = self.g_variant_child(res, 0); nid = int(self.g_variant_u32(ch)); self.g_variant_unref(ch); self.g_variant_unref(res)
            return nid
        import shutil, subprocess
        exe = shutil.which("notify-send")
        if not exe: return None
        cmd = [exe, "-a", str(n.get("app_name") or self.cfg.title), "-u", {0: "low", 1: "normal", 2: "critical"}[urg]]
        if icon: cmd += ["-i", icon]
        subprocess.Popen(cmd + [str(n["title"]), str(n.get("body", ""))])
        return 0

    def _subscribe_notification_signals(self) -> None:
        conn = self._dbus()
        if not conn: return
        proto = CFUNCTYPE(None, P, c_char_p, c_char_p, c_char_p, c_char_p, P, P)
        def on_sig(_c, _s, _o, _i, _name, params, _u):
            try:
                ch = self.g_variant_child(params, 0); nid = int(self.g_variant_u32(ch)); self.g_variant_unref(ch)
                self.handler.on_notification_click(nid)
            except Exception:
                import traceback; traceback.print_exc()
        cb = proto(on_sig); self._keep.append(cb)
        self.g_dbus_subscribe(conn, None, b"org.freedesktop.Notifications", b"ActionInvoked", b"/org/freedesktop/Notifications", None, 0, C.cast(cb, P), None, None)

    # ---------------------------------------------------------------- tepsi
    def set_tray(self, icon, tooltip, menu) -> bool:
        if not self.tray_available: return False
        return bool(self.call_sync(lambda: self._set_tray(icon, tooltip, menu)))

    def _set_tray(self, icon, tooltip, menu) -> bool:
        import hashlib
        base = os.path.join(self.cfg.data_dir or "/tmp", "tray"); os.makedirs(base, exist_ok=True)
        name = "theme-application-x-executable"
        if icon:   # AppIndicator simgeyi DİSKTEN okur: çalışma anında tek, küçük bir dosya (OS gereği)
            name = "fwtray-" + hashlib.sha1(icon).hexdigest()[:10]
            fp = os.path.join(base, name + ".png")
            if not os.path.exists(fp): open(fp, "wb").write(icon)
        # menü
        m = self.gtk_menu_new(); self._tray_ptrs = {}; first = None
        act = CFUNCTYPE(None, P, P); self._tray_act = act(lambda w, ud: self.handler.on_tray("menu", self._tray_ptrs.get(w)))
        for it in menu:
            w = self.gtk_separator_menu_item_new() if it.get("separator") else self.gtk_menu_item_new_with_label(it["label"].encode())
            if not it.get("separator"):
                self.gtk_widget_set_sensitive(w, 1 if it.get("enabled", True) else 0)
                self._tray_ptrs[w] = it["id"]
                self.g_signal_connect(w, b"activate", C.cast(self._tray_act, P), None, None, 0)
                if first is None or it["id"] == "show": first = w if (first is None or it["id"] == "show") else first
            self.gtk_menu_shell_append(m, w)
        self.gtk_widget_show_all(m)
        if self._indicator is None:
            self._indicator = self.ai_new(self.cfg.app_id.encode(), name.encode(), 0, base.encode())
            self.ai_status(self._indicator, 1)                                              # ACTIVE
        elif icon: self.ai_icon(self._indicator, name.encode(), b"")
        self.ai_menu(self._indicator, m); self.ai_title(self._indicator, (tooltip or self.cfg.title).encode())
        if first and self.ai_secondary: self.ai_secondary(self._indicator, first)           # orta tık → "Show"
        old, self._tray_menu_ptr = self._tray_menu_ptr, m
        if old: self.gtk_widget_destroy(old)
        return True

    def _connect(self, obj, sig: bytes, proto, fn) -> None:
        cb = proto(fn); self._keep.append(cb)
        self.g_signal_connect(obj, sig, C.cast(cb, P), None, None, 0)

    # ---------------------------------------------------------------- oluşturma
    def create(self) -> None:
        cfg = self.cfg
        # kalıcı veri dizini (localStorage, çerezler, IndexedDB)
        ctx = None
        if cfg.data_dir and self.wk_dm_new and self.wk_ctx_new_dm:
            os.makedirs(cfg.data_dir, exist_ok=True)
            mgr = self.wk_dm_new(b"base-data-directory", os.path.join(cfg.data_dir, "data").encode(),
                                 b"base-cache-directory", os.path.join(cfg.data_dir, "cache").encode(), None)
            ctx = self.wk_ctx_new_dm(mgr)
        ctx = ctx or self.wk_ctx_default()
        self._ctx = ctx
        # şema işleyicileri
        self._scheme_cb = _SCHEME_CB(self._on_scheme); self._keep.append(self._scheme_cb)
        for sch in (b"app", b"res"):
            self.wk_register_scheme(ctx, sch, C.cast(self._scheme_cb, P), None, None)
        sec = self.wk_sec(ctx) if self.wk_sec else None
        if sec:
            for sch in (b"app", b"res"):
                if self.wk_sec_cors: self.wk_sec_cors(sec, sch)
                if self.wk_sec_secure: self.wk_sec_secure(sec, sch)
        # pencere
        self.window = self.gtk_window_new(0)
        self.gtk_window_set_title(self.window, cfg.title.encode())
        self.gtk_window_set_default_size(self.window, cfg.width, cfg.height)
        self.gtk_window_set_decorated(self.window, 1 if cfg.decorations else 0)
        self.gtk_window_set_resizable(self.window, 1 if cfg.resizable else 0)
        if cfg.min_width or cfg.min_height: self.gtk_widget_set_size_request(self.window, cfg.min_width, cfg.min_height)
        if cfg.center: self.gtk_window_set_position(self.window, 1)
        if cfg.icon and os.path.exists(cfg.icon): self.gtk_window_set_icon_from_file(self.window, cfg.icon.encode(), None)
        if self.transparent_active:        # RGBA görsel + saydam GTK penceresi + saydam webview arka planı
            self.gtk_widget_set_visual(self.window, self._rgba); self.gtk_widget_set_app_paintable(self.window, 1)
            self._clear_on = bool(self.cairo_paint) and (os.environ.get("FW_LINUX_DRAW_CLEAR") == "1" or self.cfg.linux_transparent_clear)
            if self._clear_on: self._connect(self.window, b"draw", _EVENT_CB, self._on_draw)
            css = self.gtk_css_new(); self.gtk_css_load(css, b"window, window.background { background: transparent; }", -1, None)
            self.gtk_ctx_add_provider(self._screen, css, 800)
        # webview
        self.view = self.wk_view_new(ctx)
        if self.transparent_active and self.wk_set_bg: self.wk_set_bg(self.view, C.byref((c_double * 4)(0.0, 0.0, 0.0, 0.0)))
        self.ucm = self.wk_get_ucm(self.view)
        script = self.wk_script_new(cfg.init_script.encode(), 1, 0, None, None)   # TOP_FRAME, DOCUMENT_START
        self.wk_add_script(self.ucm, script)
        self.wk_reg_handler(self.ucm, b"fw")
        self._connect(self.ucm, b"script-message-received::fw", _MSG_CB, self._on_message)
        self._connect(self.view, b"decide-policy", _POLICY_CB, self._on_policy)
        self._connect(self.view, b"permission-request", _EVENT_CB, self._on_permission)
        self._connect(self.view, b"button-press-event", _EVENT_CB, self._on_button)
        self._configure_view_settings(self.view, devtools=cfg.devtools)
        if not cfg.devtools: self._connect(self.view, b"context-menu", _CTXMENU_CB, lambda *a: 1)
        if not cfg.decorations:        # pencere yöneticisi ilk hint'i kaçırırsa: realize/map anında ve show_all sonrasında tekrar uygula
            self._connect(self.window, b"realize", _NOARG_CB, lambda *a: self._apply_decorations())
            self._connect(self.window, b"map-event", _EVENT_CB, lambda *a: (self._apply_decorations(), 0)[1])
        self._connect(self.window, b"delete-event", _EVENT_CB, self._on_delete)
        self._connect(self.window, b"window-state-event", _EVENT_CB, self._on_state)
        self._connect(self.window, b"destroy", _NOARG_CB, lambda *a: (setattr(self, "_dead", True), self.gtk_main_quit()))
        self.gtk_container_add(self.window, self.view)
        self._drain_cb = _SRC_FUNC(self._on_idle); self._keep.append(self._drain_cb)
        self.main_thread = threading.get_ident()
        self.gtk_widget_show_all(self.window)
        self._apply_decorations()
        self.diag = (f"linux render: backend={os.environ.get('GDK_BACKEND') or 'auto'} gpu={self.gpu_mode}{self.gpu_reason} "
                     f"transparent={'on' if self.transparent_active else 'off'} clear={'on' if getattr(self, '_clear_on', False) else 'off'}")

    def _apply_decorations(self) -> None:
        """GTK özelliği + doğrudan GDK (_MOTIF_WM_HINTS) — X11'de WM'ye hint'i garanti eder; Wayland'de CSD'yi kapatır."""
        want = 1 if self.cfg.decorations else 0
        self.gtk_window_set_decorated(self.window, want)
        if not want and self.gdk_win_set_decor:
            gw = self.gtk_widget_get_window(self.window)
            if gw: self.gdk_win_set_decor(gw, 0)

    def run(self) -> None:
        if self.g_unix_signal_add:                         # Ctrl+C / SIGTERM → pencereyi yok et → shutdown kancaları çalışır, süreç temiz çıkar
            self._sig_cb = _SRC_FUNC(lambda _d: (self.gtk_widget_destroy(self.window), 0)[1])
            for sg in (2, 15): self.g_unix_signal_add(sg, C.cast(self._sig_cb, P), None)
        self.gtk_main()

    def _on_draw(self, _w, cr, _ud) -> int:
        self.cairo_set_operator(cr, 1)                     # CAIRO_OPERATOR_SOURCE: mevcut pikselleri değiştir (karıştırma)
        self.cairo_set_source_rgba(cr, 0.0, 0.0, 0.0, 0.0)
        self.cairo_paint(cr)
        self.cairo_set_operator(cr, 2)                     # OVER'a geri dön; çocuk widget'lar (webview) normal çizer
        return 0

    def _on_idle(self, _d) -> int:
        self._drain(); return 0

    def _wake(self) -> None:
        self.g_idle_add(C.cast(self._drain_cb, P), None)

    def quit(self) -> None:
        self.dispatch(lambda: self.gtk_widget_destroy(self.window))

    # ---------------------------------------------------------------- olay geri çağrıları
    def _on_message(self, _m, jsres, _ud) -> None:
        try:
            val = self.wk_js_value(jsres) if self.wk_js_value else jsres
            sptr = self.jsc_to_string(val)
            text = C.string_at(sptr).decode("utf-8", "replace"); self.g_free(sptr)
            self.handler.on_message(text)
        except Exception:
            import traceback; traceback.print_exc()

    def _on_scheme(self, req, _ud) -> None:
        try:
            url = self.wk_req_uri(req).decode()
            method = (self.wk_req_method(req) or b"GET").decode() if self.wk_req_method else "GET"
            hdrs = {}
            if self.wk_req_headers and self.soup_hdr_get:
                hp = self.wk_req_headers(req)
                if hp:
                    for h in (b"Range", b"Accept"):
                        v = self.soup_hdr_get(hp, h)
                        if v: hdrs[h.decode()] = v.decode()
            r = self.handler.on_resource(url, method, hdrs)
            if r is None:
                from ..core.vfs import Response
                r = Response(404, {"Content-Type": "text/plain"}, b"not found")
            body = r.body
            gb = self.g_bytes_new(body, len(body))
            stream = None
            resp = None
            try:
                stream = self.g_mis_from_bytes(gb)
                self.g_bytes_unref(gb)
                gb = None
                ctype = r.headers.get("Content-Type", "application/octet-stream").encode()
                if self.wk_resp_new and self.soup_hdr_new and self.wk_req_finish_resp:
                    resp = self.wk_resp_new(stream, len(body))
                    self.g_object_unref(stream)
                    stream = None
                    self.wk_resp_status(resp, r.status, b"OK")
                    self.wk_resp_ctype(resp, ctype)
                    sh = self.soup_hdr_new(1)
                    # set_http_headers() mevcut başlıkları DEĞİŞTİRİR ve sh'nin sahipliğini devralır (transfer full)
                    for k, v in r.headers.items(): self.soup_hdr_append(sh, k.encode(), str(v).encode())
                    self.wk_resp_headers(resp, sh)
                    self.wk_req_finish_resp(req, resp)
                else:
                    self.wk_req_finish(req, stream, len(body), ctype)
            finally:
                if resp is not None: self.g_object_unref(resp)
                if stream is not None: self.g_object_unref(stream)
                if gb is not None: self.g_bytes_unref(gb)
        except Exception:
            import traceback; traceback.print_exc()

    def _allowed(self, uri: str) -> bool:
        sch = uri.split(":", 1)[0].lower()
        if sch in ("app", "res", "about", "blob", "data"): return True
        return any(uri.startswith(o) for o in self.cfg.allowed_origins)

    def _on_policy(self, view, decision, dtype, _ud) -> int:
        if dtype not in (0, 1): return 0                     # yalnızca gezinme / yeni pencere
        try:
            act = self.wk_pd_action(decision)
            uri = self.wk_req_get_uri(self.wk_action_req(act)).decode()
        except Exception:
            return 0
        if dtype == 0 and self._allowed(uri): return 0
        self.wk_pd_ignore(decision)
        self.handler.on_navigation_blocked(uri)
        self.open_external(uri)
        return 1

    def _configure_view_settings(self, view, *, devtools: bool) -> None:
        st = self.wk_settings(view) if self.wk_settings else None
        if not st:
            return
        wv = getattr(self.cfg, "webview", None) or {}
        if self.wk_set_media_stream: self.wk_set_media_stream(st, 1 if wv.get("media_stream", False) else 0)
        if self.wk_set_webrtc: self.wk_set_webrtc(st, 1 if wv.get("webrtc", False) else 0)
        if self.wk_set_mediasource: self.wk_set_mediasource(st, 1 if wv.get("mediasource", True) else 0)
        if self.wk_set_webaudio: self.wk_set_webaudio(st, 1 if wv.get("webaudio", True) else 0)
        if self.wk_set_webgl: self.wk_set_webgl(st, 1 if wv.get("webgl", True) else 0)
        if self.wk_set_autoplay_gesture:
            # autoplay=True → kullanıcı tıklaması gerekmesin (0); autoplay=False → varsayılan (1)
            self.wk_set_autoplay_gesture(st, 0 if wv.get("autoplay", False) else 1)
        if self.wk_set_clipboard: self.wk_set_clipboard(st, 1 if wv.get("clipboard", True) else 0)
        ua = wv.get("user_agent")
        if ua and self.wk_set_user_agent:
            self.wk_set_user_agent(st, str(ua).encode("utf-8"))
        # Dinamik kaçış kapağı: spectra.config.json -> webview.webkit_settings
        extra = wv.get("webkit_settings")
        if isinstance(extra, dict) and getattr(self, "wk", None) is not None:
            for raw_key, val in extra.items():
                norm = str(raw_key).strip().replace("-", "_")
                if not norm.replace("_", "").isalnum():
                    print(f"[spectra] geçersiz webkit_settings anahtarı atlandı: {raw_key!r}", file=sys.stderr)
                    continue
                fname = norm if norm.startswith("webkit_settings_set_") else f"webkit_settings_set_{norm}"
                if isinstance(val, bool):
                    fn = _fn(self.wk, fname, None, P, c_int)
                    if fn: fn(st, 1 if val else 0)
                    else: print(f"[spectra] bilinmeyen WebKitGTK ayarı atlandı: {raw_key!r}", file=sys.stderr)
                elif isinstance(val, int):
                    fn = _fn(self.wk, fname, None, P, c_int)
                    if fn: fn(st, val)
                    else: print(f"[spectra] bilinmeyen WebKitGTK ayarı atlandı: {raw_key!r}", file=sys.stderr)
                elif isinstance(val, str):
                    fn = _fn(self.wk, fname, None, P, c_char_p)
                    if fn: fn(st, val.encode("utf-8"))
                    else: print(f"[spectra] bilinmeyen WebKitGTK ayarı atlandı: {raw_key!r}", file=sys.stderr)
                else:
                    print(f"[spectra] desteklenmeyen webkit_settings değer tipi ({raw_key!r}): {type(val).__name__}", file=sys.stderr)
        if self.wk_set_dev: self.wk_set_dev(st, 1 if devtools else 0)
        if devtools and self.wk_set_console and os.environ.get("FW_MODE") == "dev":
            self.wk_set_console(st, 1)

    def _on_permission(self, _view, req, _ud) -> int:
        if not req:
            return 0
        wv = getattr(self.cfg, "webview", None) or {}
        mode = str(wv.get("permissions", "auto")).lower()
        if mode == "allow":
            if self.wk_perm_allow: self.wk_perm_allow(req); return 1
        elif mode == "deny":
            if self.wk_perm_deny: self.wk_perm_deny(req); return 1
        else:  # auto: webrtc veya media_stream açıksa onayla
            if (wv.get("webrtc") or wv.get("media_stream")) and self.wk_perm_allow:
                self.wk_perm_allow(req); return 1
        return 0

    def _on_button(self, _w, ev, _ud) -> int:
        e = _GdkEventButton.from_address(ev)
        self._last_btn = (e.button or 1, e.x_root, e.y_root, e.time)
        return 0

    def _on_delete(self, *_a) -> int:
        if not self.handler.on_close_requested():          # close_to_tray: pencereyi yok etme, gizle
            self.gtk_widget_hide(self.window); return 1
        try: self.handler.on_closing()
        except Exception: pass
        return 0

    def _on_state(self, _w, ev, _ud) -> int:
        e = _GdkEventWindowState.from_address(ev)
        if e.changed & 4: self.maximized = bool(e.new_state & 4)
        return 0

    # ---------------------------------------------------------------- API
    def navigate(self, url: str) -> None:
        self.dispatch(lambda: self.wk_load_uri(self.view, url.encode()))

    def eval_js(self, js: str) -> None:
        def go():
            if getattr(self, "_dead", False): return          # pencere yok edildikten sonra WebKit'e dokunma
            b = js.encode()
            if self.wk_eval: self.wk_eval(self.view, b, len(b), None, None, None, None, None)
            else: self.wk_run_js(self.view, b, None, None, None)
        self.dispatch(go)

    def set_title(self, t): self.dispatch(lambda: self.gtk_window_set_title(self.window, t.encode()))
    def minimize(self): self.dispatch(lambda: self.gtk_window_iconify(self.window))
    def set_maximized(self, on): self.dispatch(lambda: (self.gtk_window_maximize if on else self.gtk_window_unmaximize)(self.window))
    def set_fullscreen(self, on): self.dispatch(lambda: (self.gtk_window_fullscreen if on else self.gtk_window_unfullscreen)(self.window))
    def set_size(self, w, h): self.dispatch(lambda: self.gtk_window_resize(self.window, w, h))
    def show(self, visible=True): self.dispatch(lambda: (self.gtk_widget_show if visible else self.gtk_widget_hide)(self.window))
    def focus(self): self.dispatch(lambda: self.gtk_window_present(self.window))
    def close(self): self.quit()

    def start_drag(self):
        def go():
            b, x, y, t = self._last_btn
            self.gtk_window_begin_move_drag(self.window, b, int(x), int(y), t)
        self.dispatch(go)

    def start_resize(self, edge: str):
        if edge not in _EDGES: return
        def go():
            b, x, y, t = self._last_btn
            self.gtk_window_begin_resize_drag(self.window, _EDGES[edge], b, int(x), int(y), t)
        self.dispatch(go)

    # ---------------------------------------------------------------- çoklu pencere (paylaşılan WebKitWebContext)
    def open_window(self, win_id: str, url: str, *, title: str = "", width: int = 800, height: int = 600,
                    resizable: bool = True, decorations: bool = True, devtools: bool = False) -> bool:
        if not win_id or win_id == "main" or self._ctx is None:
            return False
        return bool(self.call_sync(lambda: self._open_extra(win_id, url, title, width, height, resizable, decorations, devtools)))

    def _open_extra(self, win_id: str, url: str, title: str, width: int, height: int,
                    resizable: bool, decorations: bool, devtools: bool) -> bool:
        import json as _json
        if win_id in self._extra:
            self.gtk_window_present(self._extra[win_id]["win"])
            if url:
                self.wk_load_uri(self._extra[win_id]["view"], url.encode())
            return True
        win = self.gtk_window_new(0)
        self.gtk_window_set_title(win, (title or self.cfg.title).encode())
        self.gtk_window_set_default_size(win, int(width), int(height))
        self.gtk_window_set_decorated(win, 1 if decorations else 0)
        self.gtk_window_set_resizable(win, 1 if resizable else 0)
        self.gtk_window_set_position(win, 1)
        if self.cfg.icon and os.path.exists(self.cfg.icon):
            self.gtk_window_set_icon_from_file(win, self.cfg.icon.encode(), None)
        view = self.wk_view_new(self._ctx)
        ucm = self.wk_get_ucm(view)
        init = f"window.__SPECTRA_WINDOW_ID__={_json.dumps(win_id)};\n" + self.cfg.init_script
        script = self.wk_script_new(init.encode(), 1, 0, None, None)
        self.wk_add_script(ucm, script)
        self.wk_reg_handler(ucm, b"fw")
        keep: list = []
        def _c(obj, sig, proto, fn):
            cb = proto(fn); keep.append(cb)
            self.g_signal_connect(obj, sig, C.cast(cb, P), None, None, 0)
        _c(ucm, b"script-message-received::fw", _MSG_CB, self._on_message)
        _c(view, b"decide-policy", _POLICY_CB, self._on_policy)
        _c(view, b"permission-request", _EVENT_CB, self._on_permission)
        _c(win, b"destroy", _NOARG_CB, lambda _w, _u: self._extra.pop(win_id, None))
        self._configure_view_settings(view, devtools=devtools)
        self.gtk_container_add(win, view)
        self._extra[win_id] = {"win": win, "view": view, "ucm": ucm, "keep": keep}
        if url:
            self.wk_load_uri(view, url.encode())
        self.gtk_widget_show_all(win)
        return True

    def close_window(self, win_id: str) -> bool:
        if win_id not in self._extra:
            return False
        def _do():
            rec = self._extra.pop(win_id, None)
            if rec: self.gtk_widget_destroy(rec["win"])
            return rec is not None
        return bool(self.call_sync(_do))

    def focus_window(self, win_id: str) -> bool:
        if win_id == "main":
            self.focus(); return True
        if win_id not in self._extra:
            return False
        self.dispatch(lambda: self.gtk_window_present(self._extra[win_id]["win"]) if win_id in self._extra else None)
        return True

    def list_windows(self) -> list[str]:
        return ["main", *list(self._extra.keys())]

    def eval_js_window(self, win_id: str, js: str) -> bool:
        if win_id == "main":
            self.eval_js(js); return True
        if win_id not in self._extra:
            return False
        def _do():
            rec = self._extra.get(win_id)
            if not rec: return
            b = js.encode()
            if self.wk_eval: self.wk_eval(rec["view"], b, len(b), None, None, None, None, None)
            else: self.wk_run_js(rec["view"], b, None, None, None)
        self.dispatch(_do)
        return True
