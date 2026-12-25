"""Spectra — Python backend + native OS webview frontend."""
__version__ = "0.5.1"   # Windows UTF-8 CLI, Linux standalone host-.so uyumluluğu, bootstrap $SHELL, CI şablonu

from .core.app import App, Abort, BootstrapContext          # noqa: E402
from .core.router import CallContext, RpcError              # noqa: E402

__all__ = ["App", "Abort", "BootstrapContext", "CallContext", "RpcError", "__version__"]
