"""Linux paketli ikililer için otomatik sistem CA sertifika yolu bağlayıcısı.

Ubuntu 22.04 üzerinde derlenen Nuitka/PyInstaller ikililerindeki `libcrypto.so.3`
içinde `OPENSSLDIR="/usr/lib/ssl"` sabit kodludur. Arch, Fedora, openSUSE gibi
dağıtımlarda `/usr/lib/ssl` bulunmadığından ilk HTTPS isteğinde
`CERTIFICATE_VERIFY_FAILED` oluşur. Bu modül `backend.main` import edilmeden
önce geçerli sistem CA paketini `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` olarak
bağlar (sıfır dış bağımlılık).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterable, Optional

LINUX_CA_CANDIDATES: tuple[str, ...] = (
    "/etc/ssl/certs/ca-certificates.crt",   # Arch, CachyOS, Debian, Ubuntu, Alpine, Gentoo
    "/etc/pki/tls/certs/ca-bundle.crt",     # Fedora, RHEL, CentOS, Rocky, Alma
    "/etc/ssl/ca-bundle.pem",               # openSUSE / SLES
    "/etc/ssl/cert.pem",                    # Arch, Alpine, genel fallback
)


def ensure_ca_bundle(
    *,
    platform: Optional[str] = None,
    candidates: Iterable[str] = LINUX_CA_CANDIDATES,
    ca_dir: str = "/etc/ssl/certs",
) -> Optional[str]:
    """Linux'ta geçerli `SSL_CERT_FILE` yoksa sistem CA paketini bulup ortama yazar."""
    plat = platform if platform is not None else sys.platform
    if not plat.startswith("linux"):
        return None

    cur = os.environ.get("SSL_CERT_FILE", "").strip()
    if cur and Path(cur).is_file():
        os.environ.setdefault("REQUESTS_CA_BUNDLE", cur)
        return cur

    chosen: Optional[str] = None
    for cand in candidates:
        if Path(cand).is_file():
            chosen = cand
            break

    if chosen is None:
        try:
            import certifi  # type: ignore
            w = certifi.where()
            if w and Path(w).is_file():
                chosen = w
        except Exception:
            pass

    if chosen:
        os.environ["SSL_CERT_FILE"] = chosen
        if not os.environ.get("REQUESTS_CA_BUNDLE") or not Path(os.environ["REQUESTS_CA_BUNDLE"]).is_file():
            os.environ["REQUESTS_CA_BUNDLE"] = chosen

    if Path(ca_dir).is_dir() and not os.environ.get("SSL_CERT_DIR"):
        os.environ["SSL_CERT_DIR"] = ca_dir

    return chosen


__all__ = ["LINUX_CA_CANDIDATES", "ensure_ca_bundle"]
