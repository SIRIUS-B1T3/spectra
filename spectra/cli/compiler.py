"""`spectra build`: hook'lar → frontend build → VFS blob → Nuitka/PyInstaller."""
from __future__ import annotations

import base64
import re  # noqa: F401  (üstteki WIN_MANIFEST şablonunda kullanılmıyor; aşağıdaki .desktop simge taraması için)
import zipfile
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .. import __version__
from ..drivers.base import DRIVER_MODULES, default_driver_name
from ..core import vfs as vfsmod
from ..core.config import CONFIG_FILENAME, Config, find_config_file, resource_entries
from . import env_manager as em
from .buildenv import auto_exclusions, backend_imports, check_target, make_archive, run_preflight, scan_heavy_imports, split_foreign, tune_nuitka
from .dev_server import ensure_frontend_deps, npm

WIN_MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
    <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
    <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
    <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage>
  </windowsSettings></application>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/></application></compatibility>
</assembly>
"""


class BuildContext:
    """build.py hook'larına verilen bağlam."""
    def __init__(self, root: Path, config: Config, stage: Path):
        self.root, self.config, self.stage = root, config, stage
        self.output: Path | None = None
        self.exe: Path | None = None
        self.app_dir: Path | None = None       # derlenmiş uygulamanın klasörü (ör. dist-app/AppName/)
        self.archive: Path | None = None
        self.assets: dict[str, bytes] = {}
        self.extra_args: list[str] = []         # seçili derleyiciye ham bayraklar (yanlış derleyicinin bayrağı uyarıyla atlanır)
        self.nuitka_args: list[str] = []        # yalnız Nuitka
        self.pyinstaller_args: list[str] = []   # yalnız PyInstaller
        self.compiler: str = "nuitka"           # kancalar için: seçili derleyici
        self.hidden_imports: list[str] = []     # derlemeye zorla eklenecek modüller (harici paketlerin stdlib ihtiyacı vb.)
        self.exclude_modules: list[str] = []    # derlemeden dışlanacak modüller (ör. 'yt_dlp'); derleyiciye göre çevrilir
        self.data: dict = {}

    # Kanca adları: `nuitka_flags`/`pyinstaller_flags` YALNIZ ilgili derleyiciye gider; `extra_flags`/`compiler_flags` = `extra_args` (seçili derleyiciye;
    # yanlış derleyicinin bayrakları uyarıyla atlanır). Kancada `ctx.compiler` ("nuitka" | "pyinstaller") ile dallanabilirsiniz.
    @property
    def nuitka_flags(self) -> list[str]: return self.nuitka_args
    @nuitka_flags.setter
    def nuitka_flags(self, v) -> None: self.nuitka_args = list(v)
    @property
    def pyinstaller_flags(self) -> list[str]: return self.pyinstaller_args
    @pyinstaller_flags.setter
    def pyinstaller_flags(self, v) -> None: self.pyinstaller_args = list(v)
    @property
    def extra_flags(self) -> list[str]: return self.extra_args
    @extra_flags.setter
    def extra_flags(self, v) -> None: self.extra_args = list(v)
    compiler_flags = extra_flags

    def add_virtual_asset(self, path: str, data: bytes | str, scheme: str = "app") -> None:
        """Diske yazmadan doğrudan VFS blob'una dosya gömer (ör. build-time üretilen sürüm bilgisi)."""
        self.assets[f"{scheme}/{path.strip('/')}"] = data.encode() if isinstance(data, str) else data

    def run(self, *cmd: str, cwd: Path | None = None) -> None:
        subprocess.run(list(cmd), cwd=str(cwd or self.root), check=True)

    def log(self, *a) -> None: print("[build]", *a)


def _dedupe(items) -> list[str]:
    seen, out = set(), []
    for i in items:
        if i not in seen: seen.add(i); out.append(i)
    return out


def _warn_foreign(compiler: str, dropped: list[str], ctx: "BuildContext") -> None:
    if dropped:
        other = "PyInstaller" if compiler == "Nuitka" else "Nuitka"
        ctx.log(f"⚠ {compiler} derleyicisine ait OLMAYAN bayraklar atlandı: {' '.join(dropped)}\n        → bunlar {other} bayraklarıdır. Derleyiciye özel bayrakları "
                f"build.{'nuitka' if other == 'Nuitka' else 'pyinstaller'}_flags içine yazın (ya da kancada `ctx.compiler` ile dallanın).")


def _pyi_user_flags(cfg: Config, ctx: "BuildContext") -> list[str]:
    raw = [*(cfg.get("build.extra_args") or []), *ctx.extra_args, *(cfg.get("build.pyinstaller_flags") or []), *ctx.pyinstaller_args]
    raw = [a for a in raw if not a.startswith("--nofollow-import-to=")]            # Nuitka'ya özel dışlama sözdizimi (excl zaten --exclude-module olur)
    kept, dropped = split_foreign("pyinstaller", raw); _warn_foreign("PyInstaller", dropped, ctx)
    return _dedupe(kept)


def _excluded(cfg: Config, ctx: "BuildContext") -> list[str]:
    """Dışlanacak modüller: build.exclude_modules + ctx.exclude_modules + ham `--nofollow-import-to=` / `--exclude-module` bayrakları."""
    mods = list(cfg.get("build.exclude_modules") or []) + list(ctx.exclude_modules)
    for f in [*(cfg.get("build.extra_args") or []), *(cfg.get("build.nuitka_flags") or []), *ctx.extra_args, *ctx.nuitka_args]:
        for pre in ("--nofollow-import-to=", "--exclude-module="):
            if f.startswith(pre): mods += [m for m in f[len(pre):].split(",") if m]
    return _dedupe(mods)


def _warn_excluded_imports(backend: Path, mods: list[str], ctx: "BuildContext") -> None:
    """Dışlanan modül backend'de ÜST DÜZEYDE (try/fonksiyon dışında) import ediliyorsa, derlenmiş ikili açılışta
    ModuleNotFoundError ile çöker. Derleme BAŞLAMADAN uyarır."""
    import ast
    for f in sorted(backend.rglob("*.py")):
        try: tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError): continue
        for node in tree.body:                      # yalnız modül düzeyi; try/if/fonksiyon içi dışarıda
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []
            for n in names:
                if any(n == m or n.startswith(m + ".") for m in mods):
                    ctx.log(f"⚠ {f.relative_to(backend.parent).as_posix()}:{node.lineno} '{n}' dışlandı ama üst düzeyde import ediliyor → "
                            f"derlenmiş uygulama açılışta çöker. İçe aktarmayı fonksiyon içine taşıyın ve ImportError'ı yakalayın.")


def _load_hooks(root: Path, cfg: Config):
    p = root / cfg.get("build.hooks")
    if not p.exists(): return None
    spec = importlib.util.spec_from_file_location("fw_build_hooks", p)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod


def _walk(base: Path, prefix: str, out: dict[str, bytes], skip=("node_modules", "__pycache__", ".git")) -> None:
    if not base.is_dir(): return
    for f in sorted(base.rglob("*")):
        if f.is_file() and not any(s in f.parts for s in skip):
            out[f"{prefix}/{f.relative_to(base).as_posix()}"] = f.read_bytes()


def external_modules(cfg: Config) -> list[str]:
    from ..core.pylibs import module_name
    out = []
    for it in cfg.get("packages.external") or []:
        e = {"name": it} if isinstance(it, str) else it
        out.append(e.get("module") or module_name(e["name"]))
    return out


_STDLIB_SCAN = r"""
import ast, importlib.util, json, pathlib, sys
std = set(sys.stdlib_module_names) - set(sys.builtin_module_names); out = set()
def ok(n):
    try: return importlib.util.find_spec(n) is not None
    except Exception: return False
for f in pathlib.Path(sys.argv[1]).rglob("*.py"):
    try: tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError: continue
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names if a.name.split(".")[0] in std}
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0 and n.module.split(".")[0] in std:
            out.add(n.module); out |= {n.module + "." + a.name for a in n.names if ok(n.module + "." + a.name)}
print(json.dumps(sorted(m for m in out if ok(m))))
"""


_MODNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")


def write_hidden_shim(stage: Path, names: list[str], ctx: "BuildContext") -> list[str]:
    """Derleyicinin kendi göremediği modülleri BAYRAK yerine normal `import` olarak gösterir.
    Neden bayrak değil: `--include-module=collections.abc` Python 3.14'te Nuitka'yı `FATAL: failed to locate module` ile durdurur; yalnız kök modül
    (`--include-module=xml`) ise alt modülleri (`xml.etree.ElementTree`) paketlemez. Burada ise derleyici bu importları kendi analiziyle izler.
    Fonksiyon hiç çağrılmaz; her import try/except içindedir."""
    ok = [n for n in names if _MODNAME.match(n)]
    for bad in sorted(set(names) - set(ok)): ctx.log(f"⚠ geçersiz modül adı atlandı: {bad!r}")
    if not ok: return []
    body = "".join(f"    try:\n        import {n}\n    except ImportError:\n        pass\n" for n in ok)
    (stage / "_fw_hidden.py").write_text('"""otomatik üretildi: derleyiciye görünmeyen modüller (çalıştırılmaz)."""\n\n\ndef _fw_hidden_imports():\n' + body, encoding="utf-8")
    return ok


def stdlib_imports(py: Path, pkg_dir: Path) -> list[str]:
    """Harici paketin kullandığı STANDART KÜTÜPHANE modülleri. Paket derleyici analizinden çıkarıldığı için bunları derleyici kendiliğinden
    göremez ve pakete katmaz (ör. yt-dlp → optparse, http.cookiejar…): çalışma anında ModuleNotFoundError olurdu."""
    r = subprocess.run([str(py), "-c", _STDLIB_SCAN, str(pkg_dir)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try: return json.loads(r.stdout)
    except ValueError: return []


def bundle_external_packages(root: Path, cfg: Config, ext: Path, ctx: "BuildContext | None" = None) -> dict:
    """packages.external → `<modül>.zip` + `<modül>.json` (derlenmez; çalışma anında zipimport ile yüklenir ve güncellenebilir)."""
    from ..core.pylibs import module_name
    items = cfg.get("packages.external") or []
    if not items: return {}
    py, out_dir, info = em.venv_python(root), ext / "pylibs", {}
    for it in items:
        e = {"name": it} if isinstance(it, str) else dict(it)
        mod, spec = e.get("module") or module_name(e["name"]), e.get("spec") or e["name"]
        tmp = ext.parent / "_pylibs_tmp" / mod; shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
        r = subprocess.run([str(py), "-m", "pip", "install", "--no-deps", "--disable-pip-version-check", "-q", "--target", str(tmp), spec])
        if r.returncode != 0: raise SystemExit(f"[build] packages.external: '{spec}' kurulamadı")
        native = [p.name for p in tmp.rglob("*") if p.suffix in (".so", ".pyd", ".dylib", ".dll")]
        if native:
            raise SystemExit(f"[build] packages.external: '{e['name']}' derlenmiş eklenti içeriyor ({native[0]}…): zipimport yalnız saf-Python yükler.\n"
                             f"        Seçenekler: Nuitka'ya bırakın (exclude etmeyin) ya da `resources` içinde mode=copy dizini olarak taşıyın.")
        ver = next((l.split(":", 1)[1].strip() for d in tmp.glob("*.dist-info") for l in (d / "METADATA").read_text(encoding="utf-8", errors="replace").splitlines() if l.startswith("Version:")), "0")
        out_dir.mkdir(parents=True, exist_ok=True); arc = out_dir / f"{mod}.zip"
        with zipfile.ZipFile(arc, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(tmp.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and p.relative_to(tmp).parts[0] != "bin": z.write(p, p.relative_to(tmp).as_posix())
        (out_dir / f"{mod}.json").write_text(json.dumps({"name": e["name"], "module": mod, "version": ver, "file": arc.name}), encoding="utf-8")
        if ctx is not None:
            std = stdlib_imports(py, tmp); ctx.hidden_imports += std
            if std: print(f"[build]   {e['name']} için {len(std)} standart kütüphane modülü derlemeye eklenecek")
        info[mod] = {"name": e["name"], "version": ver, "size": arc.stat().st_size, "sha256": hashlib.sha256(arc.read_bytes()).hexdigest()}
        print(f"[build] harici paket: {e['name']} {ver} → pylibs/{arc.name} ({arc.stat().st_size / 2**20:.1f} MiB, derlenmeyecek)")
        shutil.rmtree(tmp, ignore_errors=True)
    return info


def assemble_blob(root: Path, cfg: Config, ctx: BuildContext) -> tuple[bytes, dict]:
    entries: dict[str, bytes] = {}
    fe = root / cfg.get("frontend.dir"); dist = fe / cfg.get("frontend.dist")
    if (dist / "index.html").exists(): _walk(dist, "app", entries)
    elif (fe / "index.html").exists(): _walk(fe, "app", entries)          # build adımsız statik frontend
    else: raise SystemExit(f"[build] frontend çıktısı bulunamadı: {dist}/index.html")
    pl = root / cfg.get("plugins.dir")
    if pl.is_dir():
        for d in sorted(pl.iterdir()):
            if d.is_dir() and (d / "plugin.json").exists(): _walk(d, f"app/plugins/{d.name}", entries)
    packs, ext = {}, ctx.stage / "external"
    for e in resource_entries(cfg):
        base = root / e["dir"]
        if e["mode"] == "embedded":
            _walk(base, "res" + (f"/{e['prefix']}" if e["prefix"] else ""), entries)
        elif e["mode"] == "package":      # tek .pak (STORED zip): RAM'e yüklenmez, yerinde aranır
            files = {f.relative_to(base).as_posix(): f for f in sorted(base.rglob("*")) if f.is_file()} if base.is_dir() else {}
            out = ext / f"{e['alias']}.pak"; vfsmod.build_pak(out, files)
            h = hashlib.sha256()
            with open(out, "rb") as fh:
                for ch in iter(lambda: fh.read(1 << 20), b""): h.update(ch)
            packs[e["alias"]] = {"file": out.name, "size": out.stat().st_size, "sha256": h.hexdigest(), "files": len(files)}
            print(f"[build] package '{e['alias']}': {len(files)} dosya → {out.name} ({out.stat().st_size / 2**20:.1f} MiB)")
        else:                             # copy: ikilinin yanına açık dizin
            if base.is_dir(): shutil.copytree(base, ext / e["dir"], dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", ".git"))
    pylibs = bundle_external_packages(root, cfg, ext, ctx)
    emb = sum(len(v) for k, v in entries.items() if k.startswith("res/"))
    if emb > 32 * 2**20:
        print(f"[build] ⚠ gömülü kaynaklar {emb / 2**20:.0f} MiB: açılış süresi ve RAM artar. Büyük medya/veri için "
              f'resources içinde {{"mode": "package"}} kullanın.')
    entries.update(ctx.assets)
    entries[f"app/{CONFIG_FILENAME}"] = json.dumps(cfg.data).encode()
    # RPC köprüsü gömülü VFS blob'una konur, dağıtım dizininde AÇIK/düzenlenebilir bir .js dosyası olarak BIRAKILMAZ
    # — üretim sürümünde biri köprüyü sessizce değiştirip RPC yanıtlarına/isteklerine müdahale edemesin diye.
    entries["app/bridge/injected_bridge.js"] = (Path(__file__).resolve().parents[1] / "bridge" / "injected_bridge.js").read_bytes()
    manifest = {"spectra_version": __version__, "built_at": int(time.time()), "app": cfg.get("app"),
                "files": {k: hashlib.sha256(v).hexdigest()[:16] for k, v in sorted(entries.items())}, "packs": packs, "pylibs": pylibs}
    entries["app/__manifest__.json"] = json.dumps(manifest).encode()
    return vfsmod.pack(entries), manifest


def write_embedded_module(path: Path, blob: bytes, chunk: int = 1 << 16) -> None:
    b64 = base64.b64encode(blob).decode()
    parts = [b64[i:i + chunk] for i in range(0, len(b64), chunk)]
    path.write_text("# otomatik üretildi — gömülü VFS blob\nBLOB_PARTS = (\n" + "".join(f"  {p!r},\n" for p in parts) + ")\n")


def append_blob(exe: Path, blob: bytes) -> None:
    """Ham zip'i ikilinin SONUNA ekler. zipfile, öneklenmiş (self-extracting stili) arşivi ofset düzeltmesiyle açar.
    Windows imzalama bundan SONRA yapılmalıdır (after_build kancası); macOS ve onefile paketlerde desteklenmez."""
    with open(exe, "ab") as f: f.write(blob)


# Linux standalone derlemelerinde hedef sistemin GTK3/WebKit2GTK/Pango/libsoup kütüphaneleri çalışma anında
# dinamik yüklenir. Eski bir derleme ortamından (ör. ubuntu-22.04) `$ORIGIN` dizinine kopyalanan bu temel
# grafik/font/sıkıştırma/X11/C++ kütüphaneleri, daha yeni dağıtımlardaki (Arch/Fedora/Debian Testing) sistem
# GTK3/WebKit2GTK ile sembol çakışmasına yol açar (ör. FcConfigSetDefaultSubstitute, BrotliDecoderAttachDictionary).
# Yalnız standart (mangled olmayan) `lib<ad>.so(.N)*` dosyaları ayıklanır; Pillow/NumPy gibi wheel içi
# `libfoo-<hash>.so` dosyalarına dokunulmaz.
# Pillow/NumPy gibi auditwheel paketlerinin kendi ad-karma (.so) dosyaları (ör. libxcb-9065bb12.so.1.1.0)
# ASLA silinmemelidir.
_AUDITWHEEL_MANGLED_RE = re.compile(r"-[0-9a-f]{8}\.so(?:\.\d+)*$")

_LINUX_HOST_LIB_RE = re.compile(
    r"^lib("
    r"fontconfig|freetype|harfbuzz(?:-(?:subset|icu|gobject|cairo))?|png16|expat|uuid|fribidi|graphite2|"
    r"cairo(?:-gobject|-script-interpreter)?|pango(?:ft2|cairo|xft)?-1\.0|pixman-1|gdk_pixbuf-2\.0|"
    r"brotlidec|brotlicommon|brotlienc|z|zstd|lzma|ffi|sqlite3|stdc\+\+|gcc_s|"
    r"glib-2\.0|gobject-2\.0|gio-2\.0|gmodule-2\.0|gthread-2\.0|"
    r"gtk-3|gdk-3|atk-1\.0|atk-bridge-2\.0|"
    r"X11(?:-xcb)?|xcb(?:-(?:render|shm|glx|dri2|dri3|present|sync|xfixes|randr|shape|keysyms|icccm|image|util|xkb))?|"
    r"Xext|Xrender|Xau|Xdmcp|Xft|Xss|Xfixes|Xrandr|Xcursor|Xi|Xdamage|Xcomposite|Xinerama|"
    r"wayland-(?:client|cursor|egl|server)|xkbcommon(?:-x11)?|drm|GL(?:X|dispatch)?|EGL|gbm"
    r")\.so(?:\.\d+)*$"
)


def _prune_linux_host_libs(app_dir: Path, ctx: "BuildContext | None" = None) -> list[str]:
    """Linux standalone çıktı klasöründen sistem GTK3/WebKit2GTK ile çakışacak paketlenmiş `.so` dosyalarını temizler."""
    removed: list[str] = []
    if not app_dir.is_dir():
        return removed
    for p in sorted(app_dir.rglob("*.so*")):
        if not (p.is_file() or p.is_symlink()):
            continue
        if _AUDITWHEEL_MANGLED_RE.search(p.name):
            continue
        if _LINUX_HOST_LIB_RE.match(p.name):
            try:
                p.unlink()
                removed.append(p.relative_to(app_dir).as_posix())
            except OSError:
                pass
    if removed and ctx is not None:
        sample = ", ".join(removed[:6]) + ("…" if len(removed) > 6 else "")
        ctx.log(f"Linux sistem uyumluluğu: {len(removed)} çakışan .so ayıklandı ({sample})")
    return removed


def _write_linux_desktop_entry(cfg: Config, root: Path, exe: Path, icon_src: str | None) -> None:
    """`.deb`/paketleme araçlarının elle yeniden yazmak zorunda kalmadığı bir başlangıç noktası olarak `exe`'nin yanına
    bir `.desktop` girişi (+ varsa simgenin bir kopyası) bırakır. Yalnız Linux'ta ve ikili gerçekten üretildiğinde çağrılır.
    Masaüstü/launcher simgesi ve MIME/uygulama kaydı EKSİKLİĞİ, önceki derleme adımları kadar sık rastlanan bir
    "paketledim ama görev çubuğunda varsayılan simge çıkıyor" şikâyeti kaynağıdır — bu dosya çalışma anındaki
    `gtk_window_set_icon_from_file` ile birlikte o eksikliği kapatır (biri PENCERE simgesi, diğeri LAUNCHER/masaüstü
    simgesi içindir; ikisi de aynı kaynaktan beslenir)."""
    icon_line = ""
    if icon_src and Path(icon_src).exists():
        icon_dst = exe.parent / f"{exe.name}{Path(icon_src).suffix}"
        try:
            if not icon_dst.exists(): shutil.copy2(icon_src, icon_dst)
            icon_line = f"Icon={icon_dst.name}\n"
        except OSError:
            pass
    entry = (f"# Not: ~/.local/share/applications/ altına kurarken Exec ve Icon yollarını kurulum dizinine göre güncelleyin.\n"
             f"[Desktop Entry]\nType=Application\nName={cfg.get('app.name')}\nComment={cfg.get('window.title') or cfg.get('app.name')}\n"
             f"Exec=\"{exe.name}\"\n{icon_line}Terminal=false\nCategories=Utility;\n")
    try: (exe.parent / f"{cfg.get('app.id')}.desktop").write_text(entry, encoding="utf-8")
    except OSError: pass


def _sign_binary(cfg: Config, root: Path, exe: Path, ctx: "BuildContext") -> None:
    """`build.signing.{windows,macos}` yapılandırılmışsa ikiliyi imzalar; boşsa veya araç yoksa SESSİZCE atlar (derlemeyi
    çökertmez — imzasız bir ikili hâlâ kullanışlıdır, geliştirici önce bunu görsün ister). Yalnız kendi platformunun
    bölümü okunur: Windows derlemesi yalnız `signing.windows`'a bakar, macOS yalnız `signing.macos`'a."""
    if sys.platform == "win32":
        pfx = cfg.get("build.signing.windows.pfx")
        if not pfx: return
        pw_env = cfg.get("build.signing.windows.pfx_password_env")
        pw = os.environ.get(pw_env, "") if pw_env else ""
        signtool = shutil.which("signtool") or next(
            (str(p) for base in (Path(os.environ.get("ProgramFiles(x86)", "")) / "Windows Kits" / "10" / "bin").glob("*/x64/signtool.exe")), None)
        if not signtool: ctx.log("⚠ imzalama atlandı: signtool.exe bulunamadı (Windows SDK kurulu mu?)"); return
        cmd = [signtool, "sign", "/f", str(root / pfx), "/tr", cfg.get("build.signing.windows.timestamp_url"), "/td", "sha256", "/fd", "sha256"]
        if pw: cmd += ["/p", pw]
        cmd.append(str(exe))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ctx.log(f"imzalama (signtool): {'✔' if r.returncode == 0 else '⚠ başarısız — ' + r.stdout[-400:] + r.stderr[-400:]}")
    elif sys.platform == "darwin":
        identity = cfg.get("build.signing.macos.identity")
        if not identity: return
        if not shutil.which("codesign"): ctx.log("⚠ imzalama atlandı: codesign bulunamadı"); return
        cmd = ["codesign", "--force", "--deep", "--sign", identity]
        ent = cfg.get("build.signing.macos.entitlements")
        if ent: cmd += ["--entitlements", str(root / ent)]
        cmd.append(str(exe))
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ctx.log(f"imzalama (codesign): {'✔' if r.returncode == 0 else '⚠ başarısız — ' + r.stdout[-400:] + r.stderr[-400:]}")
    # Linux: işletim sistemi düzeyinde ikili imzalama kavramı yok; gerekiyorsa (ör. GPG) after_build(ctx) kancasından yapın.


def _finalize_output(out: Path, name: str, comp: str, mode: str, ctx: "BuildContext") -> Path | None:
    """Nuitka standalone çıktısını `__fw_entry__.dist/` yerine `<uygulama-adı>/` olarak yeniden adlandırır → dist-app/<Ad>/<Ad>."""
    ext = ".exe" if sys.platform == "win32" else ""
    if mode == "onefile":
        ctx.app_dir = out; p = out / f"{name}{ext}"
        return p if p.exists() else None
    if comp == "nuitka":
        raw, dst = out / "__fw_entry__.dist", out / name
        if raw.is_dir():
            if dst.is_dir(): shutil.rmtree(dst)
            elif dst.exists(): dst.unlink()
            raw.rename(dst); ctx.log(f"çıktı klasörü: {raw.name} → {name}/")
    ctx.app_dir = out / name; p = out / name / f"{name}{ext}"
    return p if p.exists() else None


def run_build(root: Path, blob_only: bool = False, no_frontend: bool = False, target: str = "native",
              archive: bool = False, skip_preflight: bool = False, locked: bool = False) -> Path:
    cfg = Config.load(find_config_file(root))
    from ..core.schema import write_schema; write_schema(root, only_if_present=True)
    cfg.warn("build")                                                      # yazım hatası / yanlış tip sessizce yok sayılmasın
    check_target(target)                                                    # çapraz derleme yok → açık hata + CI yönlendirmesi
    if not blob_only and not skip_preflight:
        run_preflight(cfg.get("build.compiler"), cfg.get("build.mode"), root=root)      # patchelf/gcc/ccache/yol kodlaması… derleme BAŞLAMADAN denetlenir
    stage = root / "build" / "stage"
    shutil.rmtree(stage, ignore_errors=True); stage.mkdir(parents=True)
    ctx = BuildContext(root, cfg, stage)
    hooks = _load_hooks(root, cfg)
    if hooks and hasattr(hooks, "before_build"): ctx.log("before_build"); hooks.before_build(ctx)

    extra_py: list[str] = []
    if (root / "spectra.json").is_file():
        from ..registry import client as reg_client
        from .buildenv import host_name
        deployed_lock = reg_client.assemble(root, stage / "external" / "modules", target_platform=host_name(), locked=locked)
        if deployed_lock:
            ctx.add_virtual_asset("modules.lock.json", json.dumps(deployed_lock, indent=2, ensure_ascii=False) + "\n")
            ctx.log(f"modüller paketlendi ({len(deployed_lock)}): {', '.join(sorted(deployed_lock))}")
        extra_py = reg_client.python_requirements(root)

    py = em.ensure_env(root, extra=extra_py or None)
    env = em.child_env(root, {"FW_TYPEGEN": "1", "FW_MODE": "dev", "FW_DRIVER": "headless"})
    ctx.log("tip/kaynak üretimi (typegen)")
    subprocess.run([str(py), str(root / cfg.get("backend.entry"))], cwd=root, env=env, check=True)

    fe = root / cfg.get("frontend.dir")
    if (fe / "package.json").exists() and not no_frontend:
        ensure_frontend_deps(fe, cfg)
        ctx.log("frontend build"); subprocess.run(npm(cfg.get("frontend.build_command")), cwd=fe, check=True)

    blob, manifest = assemble_blob(root, cfg, ctx)
    ctx.log(f"VFS blob: {len(blob) / 1024:.1f} KiB, {len(manifest['files'])} dosya")
    shutil.copytree(root / "backend", stage / "backend", ignore=shutil.ignore_patterns("__pycache__", "generated_*.pyc"))
    (stage / "backend" / "__init__.py").touch(exist_ok=True)
    embed = cfg.get("build.embed", "module")
    if embed == "append" and (cfg.get("build.mode") == "onefile" or sys.platform == "darwin" or cfg.get("build.compiler") not in ("nuitka", "pyinstaller")):
        ctx.log("⚠ embed=append yalnız standalone/onedir (Linux, Windows) için güvenli; onefile ve macOS imzası bozulur → 'module' kullanılıyor")
        embed = "module"
    if embed == "module": write_embedded_module(stage / "_fw_embedded.py", blob)
    ctx.compiler = cfg.get("build.compiler")
    hidden = write_hidden_shim(stage, _dedupe([*(cfg.get("build.include_modules") or []), *ctx.hidden_imports]), ctx)
    pre = "import _fw_hidden  # noqa: F401  (derleyici statik analizi için; çalışma anında etkisiz)\n" if hidden else ""
    if cfg.get("packages.external"):          # derlenmeyen paketler: backend import edilmeden ÖNCE sys.path'e (zipimport)
        pre += f"from spectra.core import pylibs as _pl\n_pl.activate({cfg.get('app.id')!r}, {bool(cfg.get('packages.user_dir'))!r})\n"
    (stage / "__fw_entry__.py").write_text(
        "import os, sys\nos.environ['FW_MODE'] = 'prod'\n"
        "_bdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backend')\n"
        "if os.path.isdir(_bdir) and _bdir not in sys.path:\n"
        "    sys.path.insert(0, _bdir)\n"
        "from spectra.core.vfs import real_executable as _real_exe\n"
        "os.environ.setdefault('FW_EXE_PATH', str(_real_exe()))\n"
        "from spectra.core.ssl_env import ensure_ca_bundle as _ensure_ca\n_ensure_ca()\n"
        + pre + "from backend import main as _m\nraise SystemExit(_m.app.run())\n")
    (stage / "app.manifest").write_text(WIN_MANIFEST)
    out = root / cfg.get("build.output"); out.mkdir(exist_ok=True)
    ctx.output = out
    if blob_only:
        ctx.log(f"blob-only: {stage}"); return stage

    name = cfg.get("app.name").replace(" ", "")
    comp = cfg.get("build.compiler")
    ext_mods = external_modules(cfg)
    # Hedef platform için GERÇEKTEN gereken sürücü — tek bir kaynaktan (drivers/base.py) gelir; çapraz derleme
    # zaten yasak olduğundan (check_target), derleme anındaki sys.platform her zaman gerçek hedeftir. "headless"
    # her zaman tutulur: küçüktür ve derlenmiş ikilinin kendisini (FW_DRIVER=headless ile) CI/duman testinden
    # geçirmek için kullanışlıdır. Diğer iki platformun sürücüsü DIŞLANIR — "frameworkün kendisi kontrolsüzce dahil
    # ediliyor" sorununun kökü buydu: `--include-package=spectra` tüm paketi (CLI'si, üç platformun TÜM sürücüleri
    # dahil) kör bir şekilde derlemeye sokuyordu. Bunu `--include-module` ile "pozitif" hedeflemek yerine (Nuitka'nın
    # Python 3.14 ile nokta'lı --include-module yollarında FATAL verdiği bilinen bir durum var, bkz. test_packages.py),
    # zaten güvenli olduğu kanıtlı `--nofollow-import-to` DIŞLAMA yoluyla yapılır — build.exclude_modules'ün kendisinin
    # kullandığı AYNI mekanizma.
    target_driver_modules = _dedupe([DRIVER_MODULES["headless"], DRIVER_MODULES[default_driver_name()]])
    auto_excl = ["spectra.cli", "spectra.dist", "spectra.registry", "spectra_prism", *(m for m in DRIVER_MODULES.values() if m not in target_driver_modules)]
    std_excl, std_hints = auto_exclusions(sys.platform, backend_imports(stage / "backend"))
    auto_excl += std_excl
    if std_excl: ctx.log("otomatik dışlandı (bu platformda ulaşılamaz): " + ", ".join(std_excl))
    for h in std_hints: ctx.log("⚠ " + h)
    excl = _dedupe([*_excluded(cfg, ctx), *ext_mods, *auto_excl])
    if excl:
        ctx.log("derlemeden dışlananlar:", ", ".join(excl))
        _warn_excluded_imports(stage / "backend", [m for m in excl if m not in ext_mods], ctx)
    if hidden: ctx.log(f"derleyiciye gösterilen ek modül (ima modülü): {len(hidden)} ({', '.join(hidden[:6])}{'…' if len(hidden) > 6 else ''})")
    if comp == "nuitka":
        heavy = [(n, mb) for n, mb in scan_heavy_imports(stage / "backend", em.venv_python(root)) if n not in excl]
        if heavy:
            ctx.log("⚠ Nuitka'nın C'ye çevireceği büyük paketler: " + ", ".join(f"{n} ({mb:.0f} MiB)" for n, mb in heavy) +
                    "\n        Bellek (OOM) ve süre için: saf-Python ise `packages.external`, değilse `build.exclude_modules` / `build.compiler: pyinstaller` düşünün.")
    if comp == "nuitka":
        py = em.ensure_env(root, extra=["nuitka", "zstandard"])
        # `--include-package-data=spectra` artık YOK: tek ihtiyacı olan injected_bridge.js artık VFS blob'una
        # gömülüyor (bkz. assemble_blob) — açık/düzenlenebilir bir dosya olarak dağıtılmıyor, bu yüzden Nuitka'ya
        # paket-verisi olarak ayrıca verilmesine gerek kalmadı.
        cmd = [str(py), "-m", "nuitka", "--assume-yes-for-downloads", "--follow-imports", "--include-package=backend",
               "--include-package=spectra", f"--output-dir={out}", f"--output-filename={name}",
               "--standalone" if cfg.get("build.mode") != "onefile" else "--onefile"]
        if sys.platform == "win32": cmd += ["--windows-console-mode=disable"]
        if cfg.get("build.upx"):
            if shutil.which("upx"): cmd.append("--enable-plugin=upx")
            else: ctx.log("⚠ build.upx açık ama 'upx' PATH'te yok; sıkıştırma atlanıyor (https://upx.github.io).")
        icon = cfg.get("window.icon")
        if icon:
            icon_path = str(root / icon)
            if sys.platform == "win32":
                cmd.append(f"--windows-icon-from-ico={icon_path}")
            elif sys.platform == "darwin":
                cmd.append(f"--macos-app-icon={icon_path}")                 # Dock/.app paketi simgesi; önceden hiç verilmiyordu
            elif cfg.get("build.mode") == "onefile":
                cmd.append(f"--linux-icon={icon_path}")                     # Nuitka'da yalnız --onefile başlatıcısı (AppImage tarzı) için anlamlıdır
            # standalone (varsayılan) modda Linux ikili dosyaları simge taşımaz: pencere simgesi çalışma anında
            # gtk_window_set_icon_from_file ile uygulanır (bkz. drivers/linux_webkit.py) ve masaüstü/görev çubuğu
            # simgesi için after_build aşamasında bir .desktop girişi üretilir (bkz. _write_linux_desktop_entry).
        raw = [*(cfg.get("build.extra_args") or []), *ctx.extra_args, *(cfg.get("build.nuitka_flags") or []), *ctx.nuitka_args]
        kept, dropped = split_foreign("nuitka", raw); _warn_foreign("Nuitka", dropped, ctx)
        user_flags = _dedupe([*kept, *(f"--nofollow-import-to={m}" for m in excl)])
        tuned, note = tune_nuitka(cfg, user_flags)
        if note: ctx.log("bellek ayarı:", note)
        # Nuitka, dışlanan modülün çalışma anında import edilmesini dağıtım modunda KASITLI engeller ("actively excluded from Nuitka compilation");
        # harici paketler tam olarak bunu yapar (zip'ten yükler) → bayrak yalnız harici paket varsa kapatılır.
        allow_ext = ["--no-deployment-flag=excluded-module-usage"] if ext_mods else []
        cmd += _dedupe([*user_flags, *tuned, *allow_ext, "--remove-output"]) + ["__fw_entry__.py"]
    elif comp == "pyinstaller":
        py = em.ensure_env(root, extra=["pyinstaller"])
        cmd = [str(py), "-m", "PyInstaller", "--noconfirm", "--windowed", "--name", name, "--distpath", str(out),
               "--paths", str(em.SPECTRA_PARENT), "--paths", str(stage / "backend"), "--collect-data", "spectra", "--hidden-import", "backend.main",
               "--manifest", "app.manifest", "--onedir" if cfg.get("build.mode") != "onefile" else "--onefile",
               *_pyi_user_flags(cfg, ctx), *(a for m in excl for a in ("--exclude-module", m)), "__fw_entry__.py"]
    else:
        raise SystemExit(f"[build] bilinmeyen derleyici: {comp}")
    ctx.log("derleme komutu:", " ".join(cmd[1:]))
    build_env = em.child_env(root, {"FW_MODE": "prod"})
    build_env["PYTHONPATH"] = str(stage / "backend") + os.pathsep + build_env.get("PYTHONPATH", "")
    subprocess.run(cmd, cwd=stage, env=build_env, check=True)
    exe = _finalize_output(out, name, comp, cfg.get("build.mode"), ctx)
    if exe is None: ctx.log("⚠ çalıştırılabilir bulunamadı; .pak/copy dosyaları ve (append ise) blob yerleştirilemedi")
    else:
        ctx.exe = exe
        if (stage / "external").is_dir(): shutil.copytree(stage / "external", exe.parent, dirs_exist_ok=True); ctx.log(f"yan kaynaklar → {exe.parent}")
        if embed == "append": append_blob(exe, blob); ctx.log(f"gömülü blob ikilinin sonuna eklendi ({len(blob) / 2**20:.1f} MiB, Base64 yok)")
        if sys.platform not in ("win32", "darwin"):
            if cfg.get("build.mode") != "onefile":
                _prune_linux_host_libs(exe.parent, ctx)
            icon_cfg = cfg.get("window.icon")
            icon_src = str(root / icon_cfg) if icon_cfg else next(
                (str(p) for entry in resource_entries(cfg) for p in (root / entry["dir"]).rglob("*")
                 if re.search(r"(^|[\\/])(icon|logo)\.(png|ico)$", p.as_posix())), None)
            _write_linux_desktop_entry(cfg, root, exe, icon_src)
            ctx.log(f".desktop girişi yazıldı → {exe.parent / (cfg.get('app.id') + '.desktop')} (masaüstüne/menüye kurmak için kopyalayın)")
        if sys.platform == "win32":
            # WebView2Loader.dll çalışma anında ctypes.WinDLL(...) ile ADIYLA yüklenir — bu, Nuitka/PyInstaller'ın
            # statik bağımlılık tarayıcısının GÖREMEYECEĞİ türden bir yükleme olduğundan, dosya kendiliğinden
            # çıktıya girmez ve açıkça kopyalanması gerekir (önceden hiç yapılmıyordu; dosyanın çıktıda bulunması,
            # varsa, `--include-package-data=spectra` yan etkisine bağlıydı — artık o bayrak da kaldırıldı).
            from ..drivers.win32_webview2 import fetch_loader, find_loader
            loader = find_loader()
            if not loader:
                ctx.log("WebView2Loader.dll yerelde yok, NuGet'ten indiriliyor…")
                try: loader = fetch_loader()
                except Exception as e: ctx.log(f"⚠ WebView2Loader.dll indirilemedi ({e}); `spectra fetch-loader` ile elle indirip derlemeyi tekrarlayın."); loader = None
            if loader:
                shutil.copy2(loader, exe.parent / "WebView2Loader.dll")
                ctx.log(f"WebView2Loader.dll → {exe.parent / 'WebView2Loader.dll'}")
        _sign_binary(cfg, root, exe, ctx)
        total = sum(p.stat().st_size for p in exe.parent.rglob("*") if p.is_file())
        size_note = "" if cfg.get("build.upx") else " (küçültmek için: \"build\": {\"upx\": true} — bkz. docs/building.md için antivirüs uyarısı)"
        ctx.log(f"çıktı boyutu: {total / 2**20:.1f} MiB{size_note}")
    if hooks and hasattr(hooks, "after_build"): ctx.log("after_build"); hooks.after_build(ctx)      # özel imzalama/ek paketleme vb. arşivden ÖNCE
    if archive and ctx.app_dir:
        src = ctx.exe if (cfg.get("build.mode") == "onefile" and ctx.exe) else ctx.app_dir
        ctx.archive = make_archive(src, out, name, cfg.get("app.version")); ctx.log(f"arşiv: {ctx.archive.name} ({ctx.archive.stat().st_size / 2**20:.1f} MiB)")
    ctx.log(f"tamam → {ctx.app_dir or out}")
    return out
