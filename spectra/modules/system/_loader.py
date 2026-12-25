"""İsteğe bağlı platform alt paketi yükleyici.

Derleme sırasında hedef olmayan `platforms/<os>/` klasörleri atıldığında `system` modülü
çökmeden yüklenebilmelidir. Yalnızca hedef platform paketinin KENDİSİ yoksa `_Missing`
döner; paketin içindeki gerçek bir `ImportError` / `ModuleNotFoundError` ASLA yutulmaz.
"""
from __future__ import annotations

import importlib
from typing import Any


class _Missing:
    """Bu dağıtımda bulunmayan platform alt paketi için yer tutucu."""

    def __init__(self, platform: str, part: str) -> None:
        self._platform = platform
        self._part = part

    def __getattr__(self, attr: str) -> Any:
        if attr.startswith("__") and attr.endswith("__"):
            raise AttributeError(attr)

        def _fail(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError(
                f"system modülünün '{self._platform}' platform paketi bu dağıtımda yok "
                f"(istenen: platforms.{self._platform}.{self._part}.{attr})"
            )

        return _fail


def load(platform: str, part: str, package: str) -> Any:
    """`{package}.platforms.{platform}.{part}` modülünü yükler.

    Yalnız platform paketinin/modülünün kendisi yoksa `_Missing` döner;
    içerideki gerçek import hatalarını yeniden fırlatır.
    """
    target = f"{package}.platforms.{platform}.{part}"
    allowed_missing = {
        f"{package}.platforms",
        f"{package}.platforms.{platform}",
        target,
    }
    try:
        return importlib.import_module(f".platforms.{platform}.{part}", package=package)
    except ModuleNotFoundError as exc:
        if exc.name in allowed_missing:
            return _Missing(platform, part)
        raise


__all__ = ["_Missing", "load"]
