"""resources/ → tip güvenli sabitler (generated_resources.py + generated_resources.ts).

Not: Spec `.d.ts` istiyordu; ancak `Resources.LOGO_PNG` gibi bir *değer* çalışma anında
da gerekir. Bu yüzden `as const` nesne içeren bir `.ts` üretilir; tipler de oradan türetilir.
"""
from __future__ import annotations

import keyword
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .typegen import write_if_changed


def scan(root: Path) -> dict[str, str]:
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
    return scan_paths(files)


def scan_paths(files: list[str]) -> dict[str, str]:
    """{'LOGO_PNG': 'icons/logo.png', …} — çakışmada üst dizin adı öne eklenir."""
    def ident(parts: list[str]) -> str:
        s = re.sub(r"[^0-9A-Za-z]+", "_", "_".join(parts)).strip("_").upper() or "RES"
        if s[0].isdigit() or keyword.iskeyword(s): s = "_" + s
        return s
    out: dict[str, str] = {}
    for f in files:
        parts = f.split("/"); depth = 1
        while True:
            name = ident(parts[-depth:])
            if name not in out or depth >= len(parts):
                if name in out:                       # tamamen aynı → numaralandır
                    i = 2
                    while f"{name}_{i}" in out: i += 1
                    name = f"{name}_{i}"
                break
            depth += 1
        out[name] = f
    return out


def generate(sources, py_out: Path, ts_out: Optional[Path]) -> bool:
    """sources: Path ya da [(dizin, alias_öneki), …]. Önek `res://<önek>/…` yolunu oluşturur."""
    if isinstance(sources, (str, Path)): sources = [(Path(sources), "")]
    files: list[str] = []
    for root, prefix in sources:
        if Path(root).is_dir():
            files += [(prefix + "/" if prefix else "") + p.relative_to(root).as_posix() for p in sorted(Path(root).rglob("*")) if p.is_file()]
    m = scan_paths(sorted(files))
    py = ['"""⚠ OTO-ÜRETİLEN (resource watcher). Elle düzenlemeyin."""', "", "class Resources:"]
    py += [f'    {k} = "res://{v}"' for k, v in m.items()] or ["    pass"]
    py += ["", f"ALL = ({', '.join(repr('res://' + v) for v in m.values())}{',' if len(m) == 1 else ''})", ""]
    ts = ["// ⚠ OTO-ÜRETİLEN (resource watcher). Elle düzenlemeyin.", "export const Resources = {"]
    ts += [f'  {k}: "res://{v}",' for k, v in m.items()]
    ts += ["} as const;", "export type ResourcePath = (typeof Resources)[keyof typeof Resources];", ""]
    a = write_if_changed(py_out, "\n".join(py))
    b = write_if_changed(ts_out, "\n".join(ts)) if ts_out else False
    return a or b


def snapshot(root: Path) -> dict:
    return {str(p): (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file()} if root.is_dir() else {}


class PollingWatcher(threading.Thread):
    """Bağımlılıksız (stdlib) dosya izleyici; watchdog gerektirmez."""
    def __init__(self, roots: list[Path], on_change: Callable[[set[str]], None], interval: float = 0.4,
                 suffixes: Optional[tuple] = None):
        super().__init__(daemon=True, name="fw-watch")
        self.roots, self.on_change, self.interval, self.suffixes = roots, on_change, interval, suffixes
        self._halt = threading.Event()
        self._last = self._snap()

    def _snap(self) -> dict:
        s: dict = {}
        for r in self.roots:
            if r.is_file(): s[str(r)] = (r.stat().st_mtime_ns, r.stat().st_size); continue
            if not r.is_dir(): continue
            for p in r.rglob("*"):
                if not p.is_file() or any(x in p.parts for x in ("node_modules", "__pycache__", ".venv", ".git", "dist")): continue
                if self.suffixes and p.suffix not in self.suffixes: continue
                try: st = p.stat()
                except OSError: continue
                s[str(p)] = (st.st_mtime_ns, st.st_size)
        return s

    def run(self) -> None:
        while not self._halt.wait(self.interval):
            cur = self._snap()
            if cur != self._last:
                changed = {k for k in cur.keys() | self._last.keys() if cur.get(k) != self._last.get(k)}
                self._last = cur
                time.sleep(0.05)                       # yazma bitmesini bekle (debounce)
                try: self.on_change(changed)
                except Exception: import traceback; traceback.print_exc()

    def stop(self) -> None: self._halt.set()
