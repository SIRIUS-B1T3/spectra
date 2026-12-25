"""macOS pano: pbcopy / pbpaste (sistemle birlikte gelir, ek bağımlılık gerekmez)."""
from __future__ import annotations

import os
import subprocess


def write(text: str) -> bool:
    r = subprocess.run(["pbcopy"], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                       env={**os.environ, "LANG": os.environ.get("LANG", "en_US.UTF-8")})
    return r.returncode == 0


def read() -> str:
    r = subprocess.run(["pbpaste"], capture_output=True, timeout=10)
    return r.stdout.decode("utf-8", "replace")
