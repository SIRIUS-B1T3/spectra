"""`spectra` komutu: new | dev | build | typegen | doctor | fetch-loader."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .. import __version__
from ..core.config import CONFIG_FILENAME, find_config_file
from ..core.i18n import cli_error, format_main_help, suggest, t as _t


def _root(arg: str | None) -> Path:
    p = Path(arg or os.getcwd()).resolve()
    for c in [p, *p.parents]:
        if (c / CONFIG_FILENAME).exists(): return c
    raise SystemExit(cli_error(_t("config_not_found", file=CONFIG_FILENAME)))


TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
DEFAULT_TEMPLATE = "hello"


def list_templates() -> dict[str, dict]:
    """Kullanılabilir şablonlar: ad → template.json (başlık/açıklama/needs_node). `_` ile başlayanlar (ör. `_base`) ortak katmandır."""
    import json
    out: dict[str, dict] = {}
    for d in sorted(TEMPLATES.iterdir()) if TEMPLATES.is_dir() else []:
        if d.is_dir() and not d.name.startswith("_"):
            try: out[d.name] = json.loads((d / "template.json").read_text(encoding="utf-8"))
            except (OSError, ValueError): out[d.name] = {"title": d.name, "description": "", "needs_node": False}
    return out


def scaffold(dest: Path, template: str, display_name: str) -> None:
    """`_base` + seçilen şablonu `dest`'e bindirir (şablon, base'i ezer), adı/kimliği yerleştirir, gerekirse kaynak kodunu üretir."""
    import json
    avail = list_templates()
    if template not in avail:
        hint = suggest(template, avail.keys())
        raise SystemExit(cli_error(_t("unknown_template", name=template, avail=", ".join(avail)), hint))
    ign = shutil.ignore_patterns("node_modules", ".venv", "__pycache__", "dist", "build", "generated_*", "template.json")
    for layer in (TEMPLATES / "_base", TEMPLATES / template):
        if layer.is_dir(): shutil.copytree(layer, dest, ignore=ign, dirs_exist_ok=True)
    slug = "".join(c for c in display_name.lower() if c.isalnum()) or "app"
    pyp = dest / "pyproject.toml"
    if pyp.exists(): pyp.write_text(pyp.read_text(encoding="utf-8").replace("__APP_SLUG__", slug), encoding="utf-8")
    cfgp = dest / CONFIG_FILENAME; cfg = json.loads(cfgp.read_text(encoding="utf-8"))
    cfg["app"].update(name=display_name, id=f"com.example.{slug}")
    cfg = {"$schema": "./spectra.schema.json", **{k: v for k, v in cfg.items() if k != "$schema"}}
    cfgp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    from ..core.schema import write_schema; write_schema(dest)
    pj = dest / "frontend" / "package.json"
    if pj.exists():
        from .dev_server import sdk_dir
        sdk = sdk_dir()
        pj.write_text(pj.read_text(encoding="utf-8").replace("__FW_JS_SDK__", sdk.as_posix() if sdk else "../../js_sdk"), encoding="utf-8")
    if (dest / "resources").is_dir():                       # yalnız kaynak dizini olan şablonlarda (ör. example) kod üret
        from ..core.resource_watcher import generate
        ts = cfg.get("frontend", {}).get("resources_ts_out", "frontend/src/generated_resources.ts")
        generate(dest / "resources", dest / "backend" / "generated_resources.py", (dest / ts) if ts else None)


def cmd_new(a):
    if a.list:
        for n, m in list_templates().items():
            tag = _t("default_tag") if n == DEFAULT_TEMPLATE else ""
            print(f"  {n:<9}{tag:<13}{m.get('title', '')} — {m.get('description', '')}")
        return
    if not a.name: raise SystemExit(cli_error(_t("project_name_required")))
    dest = Path(a.name).resolve()
    if dest.exists() and any(dest.iterdir()): raise SystemExit(cli_error(_t("dir_not_empty", path=dest)))
    scaffold(dest, a.template, Path(a.name).name)
    meta = list_templates()[a.template]
    note = _t("needs_node_note") if meta.get("needs_node") else ""
    print(f"{_t('project_created', path=dest, template=a.template)}\n{_t('project_next', name=a.name)}{note}")


def cmd_dev(a):
    from .dev_server import run_dev
    raise SystemExit(run_dev(_root(a.path), a.driver, a.inspect))


def cmd_prism(a):
    from ..core import tools
    try:
        cli_mod = tools.load_submodule("prism", "cli")
        run = cli_mod.run
    except tools.ToolIncompatible as e:
        raise SystemExit(f"[prism] {e}")
    except tools.ToolMissing as e:
        raise SystemExit(f"[prism] {e}")
    raise SystemExit(run(a, _root(a.path)))


def cmd_build(a):
    from .compiler import run_build
    run_build(_root(a.path), blob_only=a.blob_only, no_frontend=a.no_frontend, target=a.target, archive=a.archive, skip_preflight=a.skip_preflight, locked=a.locked)


def cmd_typegen(a):
    from . import env_manager as em
    root = _root(a.path); py = em.ensure_env(root)
    from ..core.config import Config
    entry = root / Config.load(find_config_file(root)).get("backend.entry")
    subprocess.run([str(py), str(entry)], cwd=root, env=em.child_env(root, {"FW_TYPEGEN": "1", "FW_DRIVER": "headless"}), check=True)
    print(_t("typegen_done"))


def cmd_schema(a):
    from ..core.schema import write_schema
    root = _root(a.path); write_schema(root)
    print(f"{_t('schema_written', path=root / 'spectra.schema.json')}\n{_t('schema_hint')}")


def cmd_docs(a):
    from ..core.schema import config_markdown
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True); out.write_text(config_markdown(), encoding="utf-8"); print(f"✔ {out}")


def cmd_ci(a):
    from .buildenv import github_workflow
    from ..core.config import Config
    root = _root(a.path); cfg = Config.load(find_config_file(root)); out = cfg.get("build.output")
    needs_node = (root / cfg.get("frontend.dir") / "package.json").exists()
    dst = root / ".github" / "workflows" / "build.yml"; dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(github_workflow(a.framework, a.python, out, needs_node=needs_node), encoding="utf-8")
    print(_t("ci_written", path=dst.relative_to(root)))


def cmd_doctor(a):
    ok = lambda b: "✔" if b else "✘"
    print(f"spectra {__version__} · Python {sys.version.split()[0]} · {sys.platform}")
    print(f"{ok(shutil.which('node'))} node   {ok(shutil.which('npm') or shutil.which('npm.cmd'))} npm")
    if sys.platform.startswith("linux"):
        from ..drivers.linux_webkit import _lib
        print(f"{ok(_lib('libgtk-3.so.0'))} libgtk-3   {ok(_lib('libwebkit2gtk-4.1.so.0', 'libwebkit2gtk-4.0.so.37'))} libwebkit2gtk (4.1/4.0)")
        print(f"   oturum={os.environ.get('XDG_SESSION_TYPE')} masaüstü={os.environ.get('XDG_CURRENT_DESKTOP')} "
              f"DISPLAY={os.environ.get('DISPLAY')} WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY')} GDK_BACKEND={os.environ.get('GDK_BACKEND')}")
        wk = _lib('libwebkit2gtk-4.1.so.0', 'libwebkit2gtk-4.0.so.37')
        if wk:
            v = [getattr(wk, f"webkit_get_{n}_version")() for n in ("major", "minor", "micro")]
            print(f"   WebKitGTK {v[0]}.{v[1]}.{v[2]}")
        ai = _lib('libayatana-appindicator3.so.1', 'libappindicator3.so.1')
        print(f"{ok(ai)} libayatana-appindicator3 (sistem tepsisi) — KDE'de hazır; GNOME'da 'AppIndicator' uzantısı gerekir. Yoksa close_to_tray otomatik kapanır.")
        nv = os.path.exists("/proc/driver/nvidia/version")
        gpu_note = "YÜKLÜ → linux_gpu=auto, software seçer" if nv else "yok → linux_gpu=auto, native seçer"
        print(f"   NVIDIA özel sürücüsü: {gpu_note}  (FW_LINUX_GPU={os.environ.get('FW_LINUX_GPU')})")
        print("   Başlık çubuğu sorunu için: pencereye `xprop _MOTIF_WM_HINTS` ile tıklayın (decorations=false iken `0x2, 0x0, 0x0, …` beklenir).")
        from .buildenv import host_name, install_hint, preflight
        errs, warns = preflight("nuitka", "standalone")
        print(f"{ok(not errs)} derleme ön koşulları (Nuitka): " + ("tamam" if not errs else "eksik var"))
        for m in errs + warns: print("   -", m)
    elif sys.platform == "win32":
        from ..drivers.win32_webview2 import find_loader, runtime_version
        print(f"{ok(find_loader())} WebView2Loader.dll ({find_loader() or 'spectra fetch-loader çalıştırın'})")
        print(f"{ok(runtime_version())} WebView2 Runtime {runtime_version() or '(https://go.microsoft.com/fwlink/p/?LinkId=2124703)'}")
    else:
        print("WKWebView sistemle birlikte gelir.")


def cmd_fetch_loader(a):
    from ..drivers.win32_webview2 import fetch_loader
    print("✔", fetch_loader())


def cmd_devkit(a):
    from ..dist import devkit, feed, home as home_mod
    try:
        act = a.dk_action
        if act == "install":
            res = devkit.install(
                version=a.version,
                channel=a.channel,
                from_file=Path(a.from_file) if a.from_file else None,
                vsix=a.vsix,
            )
            print(_t("devkit_installed", version=res["version"], path=res["path"]))
        elif act == "update":
            res = devkit.update(channel=a.channel, vsix=a.vsix)
            if res["updated"]:
                print(_t("devkit_updated", version=res["version"]))
            else:
                print(_t("devkit_uptodate", version=res["version"]))
        elif act == "remove":
            print(_t("devkit_removed") if devkit.remove() else _t("devkit_not_installed"))
        elif act == "link":
            target = devkit.link(a.target)
            print(_t("devkit_linked", target=target))
        elif act == "unlink":
            print(_t("devkit_unlinked") if devkit.unlink() else _t("devkit_no_link"))
        elif act == "status":
            st = devkit.status()
            active = st["link"] or st["current"] or _t("devkit_not_installed")
            compat = _t("devkit_status_compat") if st["compat"]["ok"] else _t("devkit_status_incompat", reason=st["compat"]["reason"])
            print(_t("devkit_status_line", version=st["current_version"] or "—", compat=compat))
            print(_t("devkit_active_path", path=active))
            if st["installed"]:
                print(_t("devkit_installed_list", versions=", ".join(st["installed"])))
    except (devkit.DevkitError, feed.FeedError, home_mod.NotConfigured, ValueError) as exc:
        raise SystemExit(f"[devkit] {cli_error(str(exc))}")


def cmd_mobile(a):
    from .mobile import build_android, init_android, mobile_doctor, run_android, sync_android
    act = a.mob_action
    if act == "doctor":
        d = mobile_doctor()
        ok = lambda v: "✔" if v else "✘"
        print(f"{ok(d['java'])} java   {ok(d['gradle'])} gradle   {ok(d['adb'])} adb   {ok(d['android_home'])} ANDROID_HOME   {ok(d['xcodebuild'])} xcodebuild")
        return
    root = _root(a.path)
    if act == "init":
        out = init_android(root, overwrite=bool(a.force))
        print(f"✔ oluşturuldu: {out.relative_to(root)} (Android Gradle + Kotlin + Chaquopy)")
    elif act == "sync":
        info = sync_android(root, dev_url=getattr(a, "dev_url", None))
        print(f"✔ senkronize edildi: {info['android_dir']} ({info['bundle_bytes'] / 1024:.1f} KiB, {info['files']} dosya)")
    elif act == "build":
        raise SystemExit(build_android(root, release=bool(a.release)))
    elif act == "run":
        raise SystemExit(run_android(root, release=bool(a.release), dev_url=getattr(a, "dev_url", None), serial=getattr(a, "serial", None)))


def _print_release_notes(res: dict) -> None:
    notes = (res.get("notes") or "").strip()
    if notes:
        lines = [ln.rstrip() for ln in notes.splitlines() if ln.strip()][:8]
        print("\nSürüm notları:")
        for ln in lines:
            print(f"  {ln}")
    url = (res.get("release_url") or "").strip()
    if url:
        print(f"  Tam sürüm notu: {url}")


def cmd_update(a):
    """Birleşik güncelleme: Spectra çekirdeği + kurulu DevKit + (proje içindeyse) modül durumu."""
    from ..dist import devkit, feed, home as home_mod, selfupdate
    only = getattr(a, "only", None)
    check_only = bool(getattr(a, "check", False))
    channel = getattr(a, "channel", "stable")
    force = bool(getattr(a, "force", False))
    vsix = bool(getattr(a, "vsix", False))

    # 1. Spectra çekirdek
    if only in (None, "core"):
        try:
            if check_only:
                res = selfupdate.check(channel=channel)
                if res["update_available"]:
                    print(_t("self_update_available", current=res["current"], latest=res["latest"]))
                    _print_release_notes(res)
                else:
                    print(_t("self_uptodate", current=res["current"]))
            else:
                res = selfupdate.update(force=force, channel=channel)
                if res["updated"]:
                    print(_t("self_updated", previous=res["previous"], version=res["version"]))
                    _print_release_notes(res)
                else:
                    print(_t("self_uptodate", current=res["current"]))
        except (selfupdate.SelfUpdateError, feed.FeedError, home_mod.NotConfigured, ValueError) as exc:
            if only == "core":
                raise SystemExit(f"[update/core] {cli_error(str(exc))}")
            print(f"[update/core] {cli_error(str(exc))}")

    # 2. DevKit (Prism + opsiyonel VS Code eklentisi) — yalnızca kuruluysa veya --only devkit ise
    if only in (None, "devkit"):
        try:
            st = devkit.status()
            if only == "devkit" or st["current"] or st["link"]:
                if check_only:
                    cur = st["current_version"] or "yok"
                    compat = _t("devkit_status_compat") if st["compat"]["ok"] else _t("devkit_status_incompat", reason=st["compat"]["reason"])
                    print(_t("devkit_status_line", version=cur, compat=compat))
                else:
                    res = devkit.update(channel=channel, vsix=vsix)
                    if res["updated"]:
                        print(_t("devkit_updated", version=res["version"]))
                    else:
                        print(_t("devkit_uptodate", version=res["version"]))
        except (devkit.DevkitError, feed.FeedError, home_mod.NotConfigured, ValueError) as exc:
            if only == "devkit":
                raise SystemExit(f"[update/devkit] {cli_error(str(exc))}")
            print(f"[update/devkit] {cli_error(str(exc))}")

    # 3. Proje modülleri (yalnızca bir Spectra projesinin içindeysek bilgi amaçlı denetle)
    if only is None and (Path.cwd() / "spectra.json").is_file():
        try:
            from ..registry import client as reg_client
            outdated = reg_client.outdated(Path.cwd())
            if outdated:
                names = ", ".join(f"{o['id']} ({o['current']} -> {o['latest']})" for o in outdated)
                print(f"[update/modules] güncel olmayan modüller: {names} (güncellemek için: spectra add <modül>)")
        except Exception:
            pass


def cmd_gen(a):
    act = a.gen_action
    if act == "types":
        cmd_typegen(a)
    elif act == "schema":
        cmd_schema(a)
    elif act == "docs":
        cmd_docs(a)
    elif act == "ci":
        cmd_ci(a)


def cmd_self(a):
    from ..dist import feed, home as home_mod, selfupdate
    try:
        act = a.self_action
        if act == "check":
            res = selfupdate.check(channel=a.channel)
            if res["update_available"]:
                print(_t("self_update_available", current=res["current"], latest=res["latest"]))
                _print_release_notes(res)
            else:
                print(_t("self_uptodate", current=res["current"]))
        elif act == "update":
            res = selfupdate.update(force=a.force, channel=a.channel)
            if res["updated"]:
                print(_t("self_updated", previous=res["previous"], version=res["version"]))
                _print_release_notes(res)
            else:
                print(_t("self_uptodate", current=res["current"]))
    except (selfupdate.SelfUpdateError, feed.FeedError, home_mod.NotConfigured, ValueError) as exc:
        raise SystemExit(f"[self] {cli_error(str(exc))}")


class _SpectraParser(argparse.ArgumentParser):
    def __init__(self, *args, is_root: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self._is_root = is_root

    def format_help(self) -> str:
        if self._is_root:
            return format_main_help(__version__)
        return super().format_help()

    def error(self, message: str) -> None:
        import re
        hint = None
        m = re.search(r"invalid choice: '([^']+)' \(choose from ([^)]+)\)", message)
        if m:
            bad = m.group(1)
            choices = [c.strip().strip("'\"") for c in m.group(2).split(",")]
            prefix = f"{self.prog} " if self.prog else ""
            hint = suggest(bad, choices, prefix=prefix)
        self.exit(2, cli_error(_t("cli_invalid_arg", msg=message), hint) + "\n")


def main(argv=None):
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    ap = _SpectraParser(prog="spectra", description=_t("cli_desc"), is_root=True)
    ap.add_argument("--version", action="version", version=__version__)
    sp = ap.add_subparsers(dest="cmd", metavar="<command>")
    s = sp.add_parser("new", help="şablondan yeni proje"); s.add_argument("name", nargs="?")
    s.add_argument("-t", "--template", default=DEFAULT_TEMPLATE, help=f"şablon (varsayılan: {DEFAULT_TEMPLATE}; liste: --list)")
    s.add_argument("--list", action="store_true", help="şablonları listele"); s.set_defaults(f=cmd_new)
    s = sp.add_parser("dev", help="geliştirme sunucusu (hot-reload)"); s.add_argument("--path"); s.add_argument("--driver", help="headless|linux|win32|darwin")
    s.add_argument("--inspect", nargs="?", const="1", default=None, metavar="PROFİL", help="Prism'i aç (minimal|balanced|performance|deep); izlemek için: spectra prism tail"); s.set_defaults(f=cmd_dev)
    s = sp.add_parser("prism", help="Prism (DevKit): çalışan `spectra dev --inspect` oturumunu izle/yönet"); s.add_argument("--path"); s.set_defaults(f=cmd_prism)
    ps = s.add_subparsers(dest="action", required=True)
    t = ps.add_parser("tail", help="anomalileri canlı izle"); t.add_argument("--events", action="store_true", help="ham olayları da göster"); t.add_argument("--no-replay", action="store_true")
    ps.add_parser("status", help="oturum/profil/kural özeti")
    t = ps.add_parser("snapshot", help="son olayların JSON görüntüsü"); t.add_argument("--seconds", type=float)
    t = ps.add_parser("export", help="oturumu .prism/sessions altına (veya yola) döker"); t.add_argument("path", nargs="?")
    t = ps.add_parser("hooks", help="kategorileri/profili göster veya değiştir"); t.add_argument("--profile"); t.add_argument("--set", help="virgüllü kategori listesi (örn. ipc,vfs,error)"); t.add_argument("--persist", action="store_true")
    t = ps.add_parser("rules", help="kuralları listele/eşik değiştir"); t.add_argument("code", nargs="?"); t.add_argument("--warn", type=float); t.add_argument("--error", type=float)
    t.add_argument("--enable", action="store_true"); t.add_argument("--disable", action="store_true"); t.add_argument("--persist", action="store_true")
    t = ps.add_parser("ui", help="Prism görsel teşhis panelini aç (native pencere veya --browser)")
    t.add_argument("--browser", action="store_true", help="native pencere yerine varsayılan tarayıcıda aç")
    t.add_argument("--port", type=int, default=0, help="yerel HTTP portu (varsayılan: rastgele)")
    s = sp.add_parser("build", help="üretim paketi"); s.add_argument("--path"); s.add_argument("--blob-only", action="store_true", help="derleyiciyi çalıştırma, yalnızca VFS blob/stage üret")
    s.add_argument("--no-frontend", action="store_true")
    s.add_argument("--target", default="native", choices=["native", "linux", "windows", "macos"], help="yalnız bu makinenin platformu geçerli (çapraz derleme yok)")
    s.add_argument("--archive", action="store_true", help="<ad>-<sürüm>-<platform>-<mimari>.tar.gz|zip üret")
    s.add_argument("--skip-preflight", action="store_true", help="sistem bağımlılığı denetimini atla")
    s.add_argument("--locked", action="store_true", help="spectra.lock uyuşmazsa derlemeyi durdur"); s.set_defaults(f=cmd_build)
    s = sp.add_parser("mobile", help="mobil proje iskeleti, Android derleme ve cihaza yükleme (init|sync|build|run|doctor)"); s.add_argument("--path"); s.set_defaults(f=cmd_mobile)
    ms = s.add_subparsers(dest="mob_action", required=True)
    t = ms.add_parser("init", help="Android Gradle/Kotlin projesi üret"); t.add_argument("target", choices=["android"]); t.add_argument("--force", action="store_true")
    t = ms.add_parser("sync", help="VFS + backend'i Android projesine senkronize et"); t.add_argument("target", choices=["android"]); t.add_argument("--dev-url", help="UI hot reload için yerel dev sunucu URL'si (ör. http://127.0.0.1:5173)")
    t = ms.add_parser("build", help="Android APK derle"); t.add_argument("target", choices=["android"]); t.add_argument("--release", action="store_true")
    t = ms.add_parser("run", help="APK derle, bağlı Android cihaza/emülatöre yükle ve başlat")
    t.add_argument("target", choices=["android"]); t.add_argument("--release", action="store_true")
    t.add_argument("--dev-url", help="adb reverse ile bilgisayardaki dev sunucusuna bağlan (UI hot reload, ör. http://127.0.0.1:5173)")
    t.add_argument("--serial", help="birden fazla cihaz bağlıysa ADB cihaz seri numarası")
    ms.add_parser("doctor", help="mobil derleme araçlarını denetle (java/gradle/adb/ANDROID_HOME)")
    s = sp.add_parser("schema", help="IDE için spectra.schema.json yaz (otomatik tamamlama)"); s.add_argument("--path"); s.set_defaults(f=cmd_schema)
    s = sp.add_parser("docs", help="config başvuru belgesini şemadan üret"); s.add_argument("--out", default="docs/config.md"); s.set_defaults(f=cmd_docs)
    s = sp.add_parser("ci", help="CI iş akışı üret (platform matrisi)"); s.add_argument("provider", choices=["github"])
    default_fw = f"https://github.com/SIRIUS-B1T3/spectra/releases/download/v{__version__}/spectra-{__version__}-py3-none-any.whl"
    s.add_argument("--path"); s.add_argument("--framework", default=default_fw, help="pip belirteci (varsayılan: resmi GitHub release .whl)")
    s.add_argument("--python", default="3.12"); s.set_defaults(f=cmd_ci)
    s = sp.add_parser("typegen", help="TS/Python tiplerini yeniden üret"); s.add_argument("--path"); s.set_defaults(f=cmd_typegen)
    s = sp.add_parser("doctor", help="ortam denetimi"); s.set_defaults(f=cmd_doctor)
    s = sp.add_parser("fetch-loader", help="(Windows) WebView2Loader.dll indir"); s.set_defaults(f=cmd_fetch_loader)
    s = sp.add_parser("devkit", help="DevKit (Prism) kurulumu ve yönetimi"); s.set_defaults(f=cmd_devkit)
    ds = s.add_subparsers(dest="dk_action", required=True)
    t = ds.add_parser("install", help="uyumlu en yeni DevKit sürümünü kur")
    t.add_argument("--version", help="belirli sürüm (ör. 0.1.0)")
    t.add_argument("--channel", default="stable", choices=["stable", "beta"])
    t.add_argument("--from-file", help="yerel .whl dosyasından kur (yanında SHA256SUMS zorunlu)")
    t.add_argument("--vsix", action="store_true", help="VS Code eklentisini de kur")
    t = ds.add_parser("update", help="daha yeni uyumlu DevKit sürümüne güncelle")
    t.add_argument("--channel", default="stable", choices=["stable", "beta"])
    t.add_argument("--vsix", action="store_true", help="VS Code eklentisini de kur")
    ds.add_parser("remove", help="kurulu DevKit sürümlerini kaldır")
    t = ds.add_parser("link", help="yerel DevKit kaynak dizinini bağla"); t.add_argument("target")
    ds.add_parser("unlink", help="yerel DevKit bağını kaldır")
    ds.add_parser("status", help="kurulu DevKit durumunu göster")
    s = sp.add_parser("update", help="Spectra çekirdeğini ve kurulu tüm araçları toplu güncelle")
    s.add_argument("--check", action="store_true", help="kurmadan yalnızca yeni sürümleri denetle")
    s.add_argument("--only", choices=["core", "devkit"], help="yalnızca belirtilen bileşeni güncelle")
    s.add_argument("--vsix", action="store_true", help="DevKit güncellenirken VS Code eklentisini de kur")
    s.add_argument("--force", action="store_true", help="kaynak kopyası korumasını/sürüm kontrolünü aş")
    s.add_argument("--channel", default="stable", choices=["stable", "beta"])
    s.set_defaults(f=cmd_update)
    s = sp.add_parser("gen", help="kod/şema/belge/CI üreticileri (types|schema|docs|ci)"); s.set_defaults(f=cmd_gen)
    gs = s.add_subparsers(dest="gen_action", required=True)
    t = gs.add_parser("types", help="TS/Python tip tanımlarını yenile"); t.add_argument("--path")
    t = gs.add_parser("schema", help="IDE için spectra.schema.json yaz"); t.add_argument("--path")
    t = gs.add_parser("docs", help="yapılandırma başvuru belgesini şemadan üret"); t.add_argument("--out", default="docs/config.md")
    t = gs.add_parser("ci", help="CI iş akışı üret (GitHub Actions)"); t.add_argument("provider", nargs="?", default="github", choices=["github"])
    t.add_argument("--path"); t.add_argument("--framework", default=f"https://github.com/SIRIUS-B1T3/spectra/releases/download/v{__version__}/spectra-{__version__}-py3-none-any.whl")
    t.add_argument("--python", default="3.12")
    s = sp.add_parser("self", help="(eski) Spectra çekirdeğini denetle/güncelle — yeni: spectra update"); s.set_defaults(f=cmd_self)
    ss = s.add_subparsers(dest="self_action", required=True)
    t = ss.add_parser("check", help="yeni Spectra sürümünü denetle")
    t.add_argument("--channel", default="stable", choices=["stable", "beta"])
    t = ss.add_parser("update", help="Spectra'yı en yeni sürüme güncelle")
    t.add_argument("--force", action="store_true", help="kaynak kopyası korumasını/sürüm kontrolünü aş")
    t.add_argument("--channel", default="stable", choices=["stable", "beta"])
    from .pkgcmds import register_subparsers as _reg_pkgcmds
    _reg_pkgcmds(sp, _root)
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return
    a.f(a)


if __name__ == "__main__":
    main()
