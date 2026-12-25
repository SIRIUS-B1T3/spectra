"""Derleme ortamı: ön kontrol (preflight), dağıtım ipuçları, arşivleme ve CI iş akışı üretimi."""
from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Callable, Optional

HOST_NAMES = {"linux": "linux", "win32": "windows", "darwin": "macos"}


def host_name() -> str:
    return HOST_NAMES.get(sys.platform, sys.platform)


def arch_tag() -> str:
    m = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64", "i386": "x86", "i686": "x86"}.get(m, m)


def check_target(target: str) -> None:
    """Nuitka ve PyInstaller ÇAPRAZ DERLEME YAPMAZ: çıktı her zaman çalıştığınız platform içindir.
    Başka platform için derleme = o platformda çalışan bir CI işi (bkz. `spectra ci github`)."""
    if target in ("native", host_name()): return
    raise SystemExit(f"[build] --target {target}: bu makine {host_name()}; Nuitka/PyInstaller çapraz derleme desteklemez.\n"
                     f"        {target} paketi için o platformda derleyin; otomasyon için: `spectra ci github` (platform matrisli iş akışı üretir).")


def _distro_ids() -> list[str]:
    try:
        kv = dict(l.split("=", 1) for l in Path("/etc/os-release").read_text().splitlines() if "=" in l)
        return [kv.get("ID", "").strip('"')] + kv.get("ID_LIKE", "").strip('"').split()
    except OSError:
        return []


def install_hint(pkgs: list[str], host: Optional[str] = None, distro_ids: Optional[list[str]] = None) -> str:
    host = host or host_name(); p = " ".join(pkgs)
    if host == "macos": return f"brew install {p}"
    if host == "windows": return f"choco install {p}   (veya: scoop install {p})"
    ids = distro_ids if distro_ids is not None else _distro_ids()
    if {"debian", "ubuntu", "linuxmint", "pop"} & set(ids): return f"sudo apt install {p}"
    if {"fedora", "rhel", "centos", "rocky", "almalinux"} & set(ids): return f"sudo dnf install {p}"
    if {"arch", "manjaro", "endeavouros"} & set(ids): return f"sudo pacman -S {p}"
    if {"suse", "opensuse", "sles"} & set(ids): return f"sudo zypper install {p}"
    if "alpine" in ids: return f"sudo apk add {p}"
    return f"paket yöneticinizle kurun: {p}"


def check_build_path(path: Path) -> Optional[str]:
    """Proje/çıktı yolunda ASCII-dışı karakter (ör. Türkçe ı/ş/ğ/ü/ö/ç/İ) varsa bir uyarı METNİ döner, yoksa None.
    Nuitka'nın kendi C derleme zinciri (MinGW/gcc, MSVC Scons katmanı) böyle yollarda UTF-8 kod çözme hatasıyla
    çökebiliyor — bu, framework'ün kendi alt süreç çağrılarından (hepsi liste-argümanlı, shell=True DEĞİL, bu
    yüzden BOŞLUK zaten güvenli) kaynaklanmıyor; derleyicinin kendi araç zincirinin bilinen bir sınırlaması.
    Burada erken ve açık uyarmak, inşaatın ortasında anlaşılması güç bir kod-çözme hatasından iyidir."""
    try: s = str(path.resolve())
    except OSError: s = str(path)
    if not s.isascii():
        return (f"yol ASCII-dışı karakter içeriyor: {s!r} — Nuitka'nın C derleme zinciri (MinGW/gcc, MSVC) böyle "
                "yollarda UTF-8 hatasıyla çökebilir. Projeyi yalnız ASCII harf/rakam içeren bir yola taşımanız "
                "önerilir (ör. C:\\dev\\app, /home/kullanici/app yerine /home/kullanıcı/uygulama DEĞİL).")
    return None


def preflight(comp: str, mode: str, host: Optional[str] = None, which: Callable[[str], Optional[str]] = shutil.which,
              distro_ids: Optional[list[str]] = None, root: Optional[Path] = None, out: Optional[Path] = None) -> tuple[list[str], list[str]]:
    """(hatalar, uyarılar). Hatalar derleme başlamadan ÖNCE, tek seferde ve kurulum komutuyla bildirilir."""
    host = host or host_name(); errors: list[str] = []; warnings: list[str] = []
    hint = lambda pk: install_hint(pk, host, distro_ids)
    if comp == "nuitka":
        for p in (root, out):
            if p is not None:
                msg = check_build_path(p)
                if msg: errors.append(msg)
        if host == "linux":
            if not which("patchelf"): errors.append(f"'patchelf' yok (Nuitka {mode} Linux'ta RPATH düzeltmek için ister) → {hint(['patchelf'])}")
            if not (which("gcc") or which("cc") or which("clang")): errors.append(f"C derleyicisi yok (gcc/clang) → {hint(['gcc'])}")
        elif host == "macos":
            try: ok = subprocess.run(["xcode-select", "-p"], capture_output=True).returncode == 0
            except OSError: ok = False
            if not ok: errors.append("Xcode Command Line Tools yok → xcode-select --install")
        if host != "windows" and not which("ccache"):      # Windows'ta Nuitka ccache'i kendi indirir
            warnings.append(f"'ccache' yok: aynı kodun yeniden derlenmesi gereğinden yavaş olur → {hint(['ccache'])}")
    elif comp == "pyinstaller" and host == "linux":
        for tool, pk in (("objdump", "binutils"), ("ldd", "libc-bin" if "debian" in (distro_ids or _distro_ids()) else "glibc")):
            if not which(tool): errors.append(f"'{tool}' yok (PyInstaller Linux'ta ister) → {hint([pk])}")
    return errors, warnings


def available_memory() -> Optional[int]:
    """Kullanılabilir fiziksel bellek (bayt); bilinmiyorsa None."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"): return int(line.split()[1]) * 1024
        elif sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip())
        elif sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tot", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("x", ctypes.c_ulonglong)]
            m = MS(); m.l = ctypes.sizeof(MS); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return int(m.avail)
    except Exception:
        pass
    return None


def tune_nuitka(cfg, user_flags: list[str], mem: Optional[int] = None, cpus: Optional[int] = None) -> tuple[list[str], str]:
    """Nuitka C derlemesinin bellek patlamasını (OOM) azaltan bayraklar. Kullanıcının kendi bayrağı (--jobs/-j, --lto, --low-memory) HER ZAMAN öncelikli.
    iş sayısı: boş bellek / 3 GiB (en az 1) · LTO: bellek < 16 GiB ise kapalı · --low-memory: bellek < 8 GiB ise açık."""
    import os
    mem = mem if mem is not None else available_memory(); cpus = cpus or os.cpu_count() or 1
    has = lambda *pre: any(f == p or f.startswith(p + "=") or (p.startswith("-j") and f.startswith("-j")) for f in user_flags for p in pre)
    out: list[str] = []; why: list[str] = []
    gib = (mem / 2**30) if mem else None
    jobs = cfg.get("build.jobs", "auto")
    if not has("--jobs", "-j"):
        if isinstance(jobs, int): out.append(f"--jobs={jobs}")
        elif gib is not None: n = max(1, min(cpus, int(gib // 3))); out.append(f"--jobs={n}"); why.append(f"jobs={n}")
    lto = cfg.get("build.lto", "auto")
    if not has("--lto"):
        if lto in ("yes", "no"): out.append(f"--lto={lto}")
        elif gib is not None and gib < 16: out.append("--lto=no"); why.append("lto=no")
    lm = cfg.get("build.low_memory", "auto")
    if not has("--low-memory"):
        if lm is True or (lm == "auto" and gib is not None and gib < 8): out.append("--low-memory"); why.append("low-memory")
    note = f"boş bellek {gib:.1f} GiB, {cpus} CPU → {' '.join(out)}  (build.jobs / build.lto / build.low_memory ile değiştirin)" if out and gib is not None else ""
    return out, note


def backend_imports(backend: Path) -> set[str]:
    """backend kodunun import ettiği TÜM üst düzey paket adları (stdlib dahil; fonksiyon içi/try içi importlar da sayılır)."""
    import ast
    names: set[str] = set()
    for f in backend.rglob("*.py"):
        if "__pycache__" in f.parts: continue
        try: tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError): continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Import): names |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0: names.add(n.module.split(".")[0])
    return names


def auto_exclusions(platform: str, imported: set[str]) -> tuple[list[str], list[str]]:
    """(dışlanacak modüller, ipuçları). HEDEF platformda framework'ün kendi koduna göre ULAŞILAMAZ olan ve uygulamanın
    da kullanmadığı ağır stdlib parçalarını otomatik dışlar.

    tkinter: framework yalnız Linux diyalog yedeğinde (kdialog/zenity yoksa) kullanır; Windows'ta PowerShell, macOS'ta
    osascript kullanılır — bu platformlarda ulaşılamaz. Yine de tcl/tk DLL'leriyle birlikte derlemeye girerdi (statik
    analiz `import tkinter`'ı fonksiyon içinde de görür). Uygulamanın KENDİ kodu tkinter import ediyorsa körlemesine
    dışlanmaz (çalışma anında kırılabilir); yalnız ipucu verilir. Linux'ta yedek gerçek bir işlev olduğundan dokunulmaz."""
    excl: list[str] = []; hints: list[str] = []
    if platform in ("win32", "darwin"):
        if "tkinter" not in imported: excl.append("tkinter")
        else:
            hints.append("backend `tkinter` import ediyor → tcl/tk de pakete giriyor. Yalnız bir Linux diyalog yedeğiyse "
                         "`\"build\": {\"exclude_modules\": [\"tkinter\"]}` ile dışlayın (fonksiyon içi import güvenle ImportError verir).")
    return excl, hints


def scan_heavy_imports(backend: Path, venv_python: Path, threshold_mb: float = 20.0) -> list[tuple[str, float]]:
    """backend kodunun import ettiği üçüncü parti paketlerin venv'deki boyutları (büyükler Nuitka'yı yorar → harici paket/dışlama adayı)."""
    names = backend_imports(backend)
    names -= set(getattr(sys, "stdlib_module_names", ())) | {"backend", "spectra", "generated_resources"}
    try:
        sp = Path(subprocess.run([str(venv_python), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"], capture_output=True, text=True).stdout.strip())
    except OSError:
        return []
    out = []
    for n in sorted(names):
        p = sp / n
        files = [x for x in p.rglob("*") if x.is_file()] if p.is_dir() else ([sp / f"{n}.py"] if (sp / f"{n}.py").is_file() else [])
        mb = sum(x.stat().st_size for x in files) / 2**20
        if mb >= threshold_mb: out.append((n, mb))
    return sorted(out, key=lambda t: -t[1])


_NUITKA_ONLY = ("--low-memory", "--jobs", "-j", "--lto", "--follow-imports", "--nofollow-import-to", "--follow-stdlib", "--include-package", "--include-package-data",
                "--include-module", "--include-plugin-directory", "--include-data-files", "--include-data-dir", "--output-dir", "--output-filename", "--remove-output",
                "--no-deployment-flag", "--deployment", "--enable-plugin", "--disable-plugin", "--standalone", "--assume-yes-for-downloads", "--company-name",
                "--product-name", "--file-version", "--product-version", "--show-progress", "--show-scons", "--clang", "--mingw64", "--msvc", "--disable-ccache",
                "--unstripped", "--windows-", "--linux-", "--macos-")
_PYI_ONLY = ("--windowed", "--noconsole", "--console", "--hidden-import", "--exclude-module", "--collect-data", "--collect-all", "--collect-submodules", "--collect-binaries",
             "--add-data", "--add-binary", "--specpath", "--workpath", "--distpath", "--manifest", "--runtime-hook", "--upx-dir", "--noupx", "--icon", "--name", "--clean",
             "--splash", "--contents-directory", "--onedir", "--paths", "--noconfirm", "--log-level", "--osx-", "--target-arch", "--codesign-identity", "--argv-emulation")
_BOOL_FLAGS = {"--low-memory", "--standalone", "--remove-output", "--follow-imports", "--follow-stdlib", "--disable-ccache", "--unstripped", "--assume-yes-for-downloads",
               "--windowed", "--noconsole", "--console", "--noupx", "--clean", "--noconfirm", "--onedir", "--argv-emulation"}


def split_foreign(compiler: str, flags: list[str]) -> tuple[list[str], list[str]]:
    """(geçerli, atlanan): bayrak diğer derleyiciye aitse atlanır (PyInstaller 'unrecognized arguments' ile çöküyordu; Nuitka'da da aynı).
    Değerli bayrak `--bayrak değer` biçiminde yazıldıysa değeri de atlanır; en güvenlisi `--bayrak=değer`."""
    import re
    other = _PYI_ONLY if compiler == "nuitka" else _NUITKA_ONLY
    def foreign(key: str) -> bool:
        return any(key == p or (p.endswith("-") and key.startswith(p)) or (p == "-j" and re.fullmatch(r"-j\d*", key)) for p in other)
    kept: list[str] = []; dropped: list[str] = []; i = 0
    while i < len(flags):
        f = flags[i]; key = f.split("=", 1)[0]
        if f.startswith("-") and foreign(key):
            dropped.append(f)
            if "=" not in f and key not in _BOOL_FLAGS and i + 1 < len(flags) and not flags[i + 1].startswith("-"): i += 1; dropped.append(flags[i])
        else: kept.append(f)
        i += 1
    return kept, dropped


def run_preflight(comp: str, mode: str, log: Callable[..., None] = print, root: Optional[Path] = None) -> None:
    errors, warnings = preflight(comp, mode, root=root)
    for w in warnings: log("[build] ⚠", w)
    if errors:
        raise SystemExit("[build] derleme başlatılamadı — eksik sistem bağımlılıkları:\n  • " + "\n  • ".join(errors) +
                         "\n  (kontrolü atlamak için: --skip-preflight)")


def make_archive(src: Path, out: Path, name: str, version: str) -> Path:
    """Dağıtım arşivi: `<ad>-<sürüm>-<platform>-<mimari>.tar.gz` (Windows: .zip). Klasörse içeride `<ad>/…` olarak açılır; izinler korunur."""
    base = f"{name}-{version}-{host_name()}-{arch_tag()}"
    items = [(p, f"{src.name}/{p.relative_to(src).as_posix()}") for p in sorted(src.rglob("*"))] if src.is_dir() else [(src, src.name)]
    if host_name() == "windows":
        dst = out / f"{base}.zip"
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            for p, arc in items:
                if p.is_file(): z.write(p, arc)
    else:
        dst = out / f"{base}.tar.gz"
        with tarfile.open(dst, "w:gz") as t:
            for p, arc in items: t.add(p, arc, recursive=False)
    return dst


WORKFLOW = """\
# spectra ci github tarafından üretildi. Her platform KENDİ runner'ında derlenir (Nuitka/PyInstaller çapraz derleme yapmaz).
# Linux paketi, runner'ın glibc'sine bağlanır: geniş uyumluluk için en ESKİ makul sürümde (ubuntu-22.04) derleyin.
name: build
on:
  push: {{ tags: ["v*"] }}
  workflow_dispatch:
env:
  PYTHONUTF8: "1"
  PYTHONIOENCODING: "utf-8"
jobs:
  build:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-22.04, windows-latest, macos-latest]
    runs-on: ${{{{ matrix.os }}}}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {{ python-version: "{python}" }}
{node_step}      - name: Sistem bağımlılıkları (Linux)
        if: runner.os == 'Linux'
        run: sudo apt-get update && sudo apt-get install -y patchelf ccache gcc
      - name: Sistem bağımlılıkları (macOS)
        if: runner.os == 'macOS'
        run: brew install ccache
      - name: ccache önbelleği
        uses: actions/cache@v4
        with:
          path: |
            ~/.ccache
            ~/.cache/ccache
            ~/Library/Caches/ccache
          key: ccache-${{{{ runner.os }}}}-${{{{ hashFiles('**/spectra.config.json', '**/*.py') }}}}
          restore-keys: ccache-${{{{ runner.os }}}}-
      - run: pip install "{framework}"
      - run: spectra build --archive
      - uses: actions/upload-artifact@v4
        with:
          name: ${{{{ matrix.os }}}}
          path: |
            {output}/*.tar.gz
            {output}/*.zip
"""

_NODE_STEP = """\
      - uses: actions/setup-node@v4
        with: { node-version: "20" }
"""


def github_workflow(framework: str = "git+https://github.com/SIRIUS-B1T3/spectra.git", python: str = "3.12",
                    output: str = "dist-app", needs_node: bool = True) -> str:
    return WORKFLOW.format(framework=framework, python=python, output=output, node_step=_NODE_STEP if needs_node else "")
