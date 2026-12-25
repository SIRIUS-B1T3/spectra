"""Oto-Venv + bağımlılık senkronizasyonu. Geliştirme ve derleme DAİMA proje .venv'i ile çalışır."""
from __future__ import annotations

import json
import subprocess
import sys
import venv
from pathlib import Path

SPECTRA_PARENT = Path(__file__).resolve().parents[2]       # `spectra` paketinin üst dizini (PYTHONPATH için)


def venv_python(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _requirements(root: Path) -> list[str]:
    deps: list[str] = []
    pp = root / "pyproject.toml"
    if pp.exists():
        try:
            import tomllib
            deps += tomllib.loads(pp.read_text(encoding="utf-8")).get("project", {}).get("dependencies", [])
        except Exception as e:
            print(f"[env] pyproject.toml okunamadı: {e}", file=sys.stderr)
    rq = root / "requirements.txt"
    if rq.exists():
        deps += [l.strip() for l in rq.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
    return deps


def ensure_env(root: Path, extra: list[str] | None = None, log=print) -> Path:
    """.venv yoksa oluşturur; bağımlılıklar değiştiyse `pip install` çalıştırır. venv python yolunu döner."""
    py = venv_python(root)
    if not py.exists():
        log(f"[env] .venv oluşturuluyor ({sys.version.split()[0]}) …")
        venv.EnvBuilder(with_pip=True, clear=False, symlinks=sys.platform != "win32").create(root / ".venv")
    deps = sorted(set(_requirements(root) + (extra or [])))
    stamp = root / ".venv" / ".fw_deps.json"
    try: have = set(json.loads(stamp.read_text()).get("deps", [])) if stamp.exists() else set()
    except (ValueError, OSError): have = set()
    missing = [d for d in deps if d not in have]           # yalnız EKSİKLER: ensure_env(root) ↔ ensure_env(root, extra=[nuitka]) arası ping-pong yok
    if missing:
        log(f"[env] {len(missing)} bağımlılık kuruluyor: {', '.join(missing)}")
        r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", *missing])
        if r.returncode != 0: raise SystemExit("[env] pip install başarısız")
        stamp.write_text(json.dumps({"deps": sorted(have | set(deps))}))
    return py


def child_env(root: Path, extra: dict | None = None) -> dict:
    import os
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SPECTRA_PARENT) + os.pathsep + env.get("PYTHONPATH", "")
    env["FW_PROJECT_ROOT"] = str(root)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"            # savunma amaçlı: Python'un kendi yol/konsol kodlaması her zaman UTF-8 olsun
    env["PYTHONIOENCODING"] = "utf-8"  # (Nuitka'nın kendi C araç zincirindeki olası UTF-8 sorununu DÜZELTMEZ — bkz. buildenv.check_build_path)
    env.update(extra or {})
    return env


def kill_tree(p: subprocess.Popen) -> None:
    if p.poll() is not None: return
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            import os, signal
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        p.wait(timeout=5)
    except Exception:
        try: p.kill()
        except Exception: pass


def popen(cmd, cwd: Path, env: dict) -> subprocess.Popen:
    kw = {"start_new_session": True} if sys.platform != "win32" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return subprocess.Popen(cmd, cwd=str(cwd), env=env, **kw)
