"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.5.2"   # Windows eşzamanlı self-update, TR/EN sistem dili i18n, teknik CLI mesajları

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
