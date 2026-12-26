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
        self._extra: dict[str, dict] = {}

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

    def open_window(self, win_id, url, *, title="", width=800, height=600, resizable=True, decorations=True, devtools=False):
        self._extra[win_id] = {"url": url, "title": title or win_id, "width": width, "height": height,
                               "resizable": resizable, "decorations": decorations, "devtools": devtools,
                               "js": [], "sent": [], "focused": True}
        return True

    def close_window(self, win_id):
        return self._extra.pop(win_id, None) is not None

    def focus_window(self, win_id):
        if win_id in self._extra:
            self._extra[win_id]["focused"] = True
            return True
        return win_id == "main"

    def list_windows(self):
        return ["main", *self._extra.keys()]

    def eval_js_window(self, win_id, js):
        if win_id == "main":
            self.eval_js(js); return True
        if win_id in self._extra:
            self._extra[win_id]["js"].append(js); return True
        return False

    def post_message_to(self, win_id, text):
        if win_id == "main":
            self.post_message(text); return True
        if win_id in self._extra:
            self._extra[win_id]["sent"].append(text); return True
        return False
