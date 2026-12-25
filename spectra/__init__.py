"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.5.7"   # Linux standalone auditwheel mangled .so koruma düzeltmesi (libxcb-9065bb12 vb.)

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
