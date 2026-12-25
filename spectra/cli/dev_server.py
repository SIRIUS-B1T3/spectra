"""`spectra dev`: venv → (npm install) → Vite → backend (hot-reload) → kaynak kod üretimi."""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from ..core.config import Config, find_config_file, resource_entries
from ..core.resource_watcher import PollingWatcher, generate as gen_resources
from . import env_manager as em


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def wait_port(port: int, timeout: float = 40) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try: socket.create_connection(("127.0.0.1", port), 0.3).close(); return True
        except OSError: time.sleep(0.2)
    return False


def sdk_dir() -> Path | None:
    for p in (Path(__file__).resolve().parents[1] / "js_sdk", em.SPECTRA_PARENT / "js_sdk"):
        if (p / "package.json").exists():
            return p
    return None


def ensure_frontend_deps(fe: Path, cfg: Config, log=print) -> None:
    """`@spectra/api` yer tutucusunu (şablon ham haliyle çalıştırılsa bile) doldurur ve gerekiyorsa npm install çalıştırır."""
    pj = fe / "package.json"
    if not pj.exists(): return
    txt, changed = pj.read_text(encoding="utf-8"), False
    if "__FW_JS_SDK__" in txt or '"file:../../js_sdk"' in txt:
        sdk = sdk_dir()
        if not sdk:
            raise SystemExit("[dev] @spectra/api bulunamadı: spectra paketinde js_sdk/ yok. "
                             "frontend/package.json içindeki @spectra/api yolunu elle verin.")
        new_txt = txt.replace("__FW_JS_SDK__", sdk.as_posix()).replace('"file:../../js_sdk"', f'"file:{sdk.as_posix()}"')
        if new_txt != txt:
            pj.write_text(new_txt, encoding="utf-8"); txt, changed = new_txt, True
            log(f"[dev] @spectra/api → file:{sdk.as_posix()}")
    missing = "@spectra/api" in txt and not (fe / "node_modules" / "@spectra" / "api").exists()
    if changed or missing or not (fe / "node_modules").exists():
        log("[dev] npm install …"); subprocess.run(npm(cfg.get("frontend.install_command")), cwd=fe, check=True)


def npm(cfg_cmd: list[str]) -> list[str]:
    exe = shutil.which(cfg_cmd[0]) or shutil.which(cfg_cmd[0] + ".cmd")
    if not exe: raise SystemExit(f"'{cfg_cmd[0]}' bulunamadı. Node.js kurun: https://nodejs.org")
    return [exe, *cfg_cmd[1:]]


def run_dev(root: Path, driver: str | None = None, inspect: str | None = None) -> int:
    import signal
    def _term(*_): raise KeyboardInterrupt          # SIGTERM/SIGHUP → temiz kapanış (alt süreçler sahipsiz kalmasın)
    for sg in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None)):
        if sg is not None:
            try: signal.signal(sg, _term)
            except (ValueError, OSError): pass
    cfg_path = find_config_file(root)
    cfg = Config.load(cfg_path)
    from ..core.schema import write_schema; write_schema(root, only_if_present=True)      # spectra güncellenince IDE şeması da yenilensin
    cfg.warn("dev")
    py = em.ensure_env(root)
    fe = root / cfg.get("frontend.dir")
    vite = None; env_extra = {"FW_MODE": "dev"}
    if driver: env_extra["FW_DRIVER"] = driver
    if inspect: env_extra["FW_INSPECT"] = inspect          # Prism (DevKit): yalnız geliştirmede

    # kaynak üretimi (resources/ → tipler) ve izleyici
    srcs = [(root / e["dir"], e["prefix"]) for e in resource_entries(cfg) if e["codegen"]]
    ts_out = cfg.get("frontend.resources_ts_out")
    regen = lambda *_: gen_resources(srcs, root / cfg.get("backend.resources_py_out"), (root / ts_out) if ts_out else None)
    regen(); res_watch = PollingWatcher([p for p, _ in srcs], lambda c: (regen(), print(f"[dev] resources güncellendi → tipler yeniden üretildi")))
    res_watch.start()

    if (fe / "package.json").exists():
        ensure_frontend_deps(fe, cfg)
        port = cfg.get("frontend.dev_port") or free_port()
        vite = em.popen(npm(cfg.get("frontend.dev_command")) + ["--", "--port", str(port), "--strictPort", "--host", "127.0.0.1"], fe, em.child_env(root))
        print(f"[dev] Vite başlatıldı (port {port}) …")
        if not wait_port(port): em.kill_tree(vite); raise SystemExit("[dev] Vite zamanında açılmadı")
        env_extra["FW_DEV_URL"] = f"http://127.0.0.1:{port}"

    entry = root / cfg.get("backend.entry")
    watch = PollingWatcher([root / "backend", root / cfg.get("plugins.dir"), cfg_path], lambda c: restart.append(True),
                           suffixes=(".py", ".json", ".js"))
    restart: list[bool] = []
    watch.start()
    code = 0; proc = None
    try:
        while True:
            restart.clear()
            print("[dev] backend başlatılıyor …")
            proc = em.popen([str(py), str(entry)], root, em.child_env(root, env_extra))
            while proc.poll() is None and not restart: time.sleep(0.2)
            if restart:
                print("[dev] değişiklik algılandı → backend yeniden başlatılıyor"); em.kill_tree(proc); continue
            code = proc.returncode
            if code == 0: break                                  # pencere kapatıldı
            print(f"[dev] backend {code} koduyla çıktı; değişiklik bekleniyor …")
            while not restart: time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        watch.stop(); res_watch.stop()
        if proc: em.kill_tree(proc)
        if vite: em.kill_tree(vite)
    return code
