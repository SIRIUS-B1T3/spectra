"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.6.0"   # Yerel 0 MB alert/confirm diyalogları + paylaşılan WebView çoklu pencere API'si

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
