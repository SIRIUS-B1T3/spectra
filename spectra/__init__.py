"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.6.4"   # UI JS hata yakalama (Prism P0302) + yerleşik system modülü listeleme + mobil docs

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
