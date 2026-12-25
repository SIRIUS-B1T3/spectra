"""Sistem tepsisi (tray) soyutlaması + "arka plana al" davranışı."""
from __future__ import annotations

import re
from typing import Any, Optional

DEFAULT_MENU = [{"id": "show", "label": "Show"}, {"separator": True}, {"id": "quit", "label": "Quit"}]


def _clean(items: list) -> list[dict]:
    out = []
    for it in items:
        if not isinstance(it, dict): raise ValueError("tray menü öğesi dict olmalı")
        if it.get("separator"): out.append({"separator": True}); continue
        if not isinstance(it.get("id"), str) or not isinstance(it.get("label"), str):
            raise ValueError(f"tray öğesi 'id' ve 'label' (str) ister: {it!r}")
        out.append({"id": it["id"], "label": it["label"], "enabled": bool(it.get("enabled", True))})
    return out


class Tray:
    """`app.tray` — menü/ipucu değiştirir; olaylar `@app.on("tray")` ile {event, id} olarak gelir.
    Yerleşik öğeler: id="show" (pencereyi göster) ve id="quit" (uygulamadan çık)."""

    def __init__(self, app):
        self.app, self.items, self.tooltip, self.ready = app, None, None, False

    @property
    def available(self) -> bool:
        d = self.app.driver
        return bool(d and d.tray_available)

    def setup(self) -> None:
        cfg = self.app.config
        if not cfg.get("tray.enabled"): return
        self.items = _clean(cfg.get("tray.menu") or DEFAULT_MENU)
        self.tooltip = cfg.get("tray.tooltip") or self.app.name
        if not self.available:
            self.app.log("sistem tepsisi bu ortamda kullanılamıyor → close_to_tray devre dışı (`spectra doctor` ayrıntı verir)")
            return
        self._apply()

    def _icon(self) -> Optional[bytes]:
        vfs, path = self.app.vfs, self.app.config.get("tray.icon")
        names = [path.removeprefix("res://")] if path else [n for n in vfs.listing("res") if re.search(r"(^|/)(tray|icon|logo)\.(png|ico)$", n)]
        for n in names:
            try: return vfs.read("res", n)
            except FileNotFoundError: continue
        return None

    def _apply(self) -> bool:
        self.ready = bool(self.app.driver.set_tray(self._icon(), self.tooltip or "", self.items or DEFAULT_MENU))
        return self.ready

    def set_menu(self, items: list) -> bool:
        self.items = _clean(items); return self._apply() if self.available else False

    def set_tooltip(self, text: str) -> bool:
        self.tooltip = text; return self._apply() if self.available and self.items is not None else False

    def handle(self, event: str, item_id: Optional[str]) -> None:        # sürücüden (GUI thread)
        app = self.app
        if event in ("click", "double-click") or (event == "menu" and item_id == "show"):
            app.window.show(); app.window.focus()
        elif event == "menu" and item_id == "quit":
            app.quit()
        payload = {"event": event, "id": item_id}
        app._dispatch_events("tray", payload); app.emit("tray", payload)
