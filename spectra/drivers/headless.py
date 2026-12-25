"""Pencere açmayan sürücü: CI / test / sunucu ortamı için. Gelen/giden mesajları kaydeder."""
from __future__ import annotations

import threading
from .base import Driver


class HeadlessDriver(Driver):
    platform = "headless"
    tray_available = True

    def __init__(self, cfg, handler):
        super().__init__(cfg, handler)
        self.sent: list[str] = []; self.js: list[str] = []; self._stop_evt = threading.Event()
        self.url = ""; self.title = cfg.title; self.visible = True
        self.notifications: list = []; self.tray_calls: list = []; self._nid = 0

    def create(self): pass
    def run(self):
        self.main_thread = threading.get_ident()
        while not self._stop_evt.wait(0.01): self._drain()
    def _wake(self): pass
    def quit(self): self._stop_evt.set()
    def navigate(self, url): self.url = url
    def eval_js(self, js): self.js.append(js)
    def post_message(self, text): self.sent.append(text)
    def set_title(self, t): self.title = t
    def minimize(self): pass
    def set_maximized(self, on): self.maximized = on
    def set_fullscreen(self, on): pass
    def set_size(self, w, h): pass
    def show(self, visible=True): self.visible = visible
    def notify(self, n):
        self._nid += 1; self.notifications.append({**n, "id": self._nid}); return self._nid
    def set_tray(self, icon, tooltip, menu): self.tray_calls.append((icon, tooltip, menu)); return True
    def focus(self): pass
    def close(self): self.handler.on_closing(); self.quit()
    def start_drag(self): pass
    def start_resize(self, edge): pass
