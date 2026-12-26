"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.5.10"  # Linux paketli ikililer için otomatik sistem CA (SSL_CERT_FILE) bağlayıcısı

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
