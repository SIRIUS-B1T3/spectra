"""Probe: çekirdeğin gözlem kancası. Prism (DevKit) bunu dinler; çekirdek Prism'i BİLMEZ.

Sözleşme (kararlı yüzey — Prism ve üçüncü taraf araçlar yalnız buna dayanır):
  * `ENABLED`                     → çağrı noktaları `if probe.ENABLED:` ile korunur; kapalıyken maliyet tek bool okumasıdır.
  * `emit(cat, name, **fields)`   → anlık olay.
  * `span(cat, name, **fields)`   → süre ölçen bağlam yöneticisi (`with probe.span(...) as sp: sp.set(bytes=n)`).
  * `register_sink(fn)` / `set_categories(...)` → dinleyici ve kategori süzgeci (kapalı kategori olay OLUŞTURULMADAN elenir).

Olay biçimi (yalnız EKLEMELİ evrilir; tüketiciler bilmedikleri alanları yok saymalıdır):
  {"v": 1, "ts": epoch_s, "mono": perf_counter_s, "cat": str, "name": str, "thread": str,
   "site": {"file","line","func"} | None, "dur_ms": float (yalnız span), "f": {serbest alanlar}, "stack": [...] (isteğe bağlı)}
Alan değerleri JSON'a çevrilebilir olmalıdır. Parametre DEĞERLERİ/gizli veriler çağrı noktalarında ZATEN toplanmaz.
"""
from __future__ import annotations

import sys
import threading
import time
from typing import Any, Callable, Iterable, Optional

PROTOCOL_VERSION = 1                 # olay/RPC sözleşmesinin sürümü; geriye dönük uyumsuz değişimde artar
ENABLED = False

_sinks: list[Callable[[dict], None]] = []
_categories: Optional[frozenset[str]] = None      # None = tüm kategoriler
_span_hook: Any = None                            # Prism'in izleyicisi: start(span)/end(span)


def register_sink(fn: Callable[[dict], None]) -> None:
    global ENABLED
    if fn not in _sinks: _sinks.append(fn)
    ENABLED = True


def unregister_sink(fn: Callable[[dict], None]) -> None:
    global ENABLED
    if fn in _sinks: _sinks.remove(fn)
    ENABLED = bool(_sinks)


def set_categories(cats: Optional[Iterable[str]]) -> None:
    """None → hepsi. Aksi halde yalnız verilen kategoriler olay üretir (diğerleri toplama ANINDA elenir)."""
    global _categories
    _categories = None if cats is None else frozenset(cats)


def set_span_hook(hook: Any) -> None:
    global _span_hook
    _span_hook = hook


def wants(cat: str) -> bool:
    return ENABLED and (_categories is None or cat in _categories)


def _site(depth: int) -> Optional[dict]:
    try:
        f = sys._getframe(depth)
        return {"file": f.f_code.co_filename, "line": f.f_lineno, "func": f.f_code.co_name}
    except ValueError:
        return None


def _dispatch(ev: dict) -> None:
    for s in tuple(_sinks):
        try: s(ev)
        except Exception: pass                      # bir dinleyicinin hatası uygulamayı ASLA etkilemez


def emit(cat: str, name: str, **fields: Any) -> None:
    if not wants(cat): return
    _dispatch({"v": PROTOCOL_VERSION, "ts": time.time(), "mono": time.perf_counter(), "cat": cat, "name": name,
               "thread": threading.current_thread().name, "site": _site(2), "f": fields})


class _NoopSpan:
    __slots__ = ()
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def set(self, **kw): pass


_NOOP = _NoopSpan()


class Span:
    __slots__ = ("cat", "name", "f", "t0", "tid", "site", "stack", "thread")

    def __init__(self, cat: str, name: str, fields: dict, site: Optional[dict]):
        self.cat, self.name, self.f, self.site, self.stack = cat, name, fields, site, None
        self.t0 = 0.0; self.tid = 0; self.thread = ""

    def set(self, **kw: Any) -> None:
        self.f.update(kw)

    def __enter__(self) -> "Span":
        self.tid = threading.get_ident(); self.thread = threading.current_thread().name
        hook = _span_hook
        if hook is not None:
            try: hook.start(self)
            except Exception: pass
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, et, ev, tb) -> bool:
        t1 = time.perf_counter()
        hook = _span_hook
        if hook is not None:
            try: hook.end(self)
            except Exception: pass
        if et is not None: self.f["error"] = et.__name__
        ev_ = {"v": PROTOCOL_VERSION, "ts": time.time(), "mono": t1, "cat": self.cat, "name": self.name, "thread": self.thread,
               "site": self.site, "dur_ms": (t1 - self.t0) * 1000.0, "f": self.f}
        if self.stack: ev_["stack"] = self.stack
        _dispatch(ev_)
        return False


def span(cat: str, name: str, **fields: Any):
    if not wants(cat): return _NOOP
    return Span(cat, name, fields, _site(2))
