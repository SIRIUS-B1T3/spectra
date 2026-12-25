"""Derleme yaşam döngüsü kancaları (spectra build)."""
import json, subprocess, time


def before_build(ctx):
    # Diske yazmadan, doğrudan sanal VFS'e gömülen build-time dosyası: app://localhost/build-info.json
    try: rev = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ctx.root, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception: rev = "nogit"
    ctx.add_virtual_asset("build-info.json", json.dumps({"rev": rev, "time": int(time.time())}))
    ctx.log("before_build ok, rev =", rev)
    # Derleyiciye özel bayraklar yalnız ilgili derleyiciye gider (örnek):
    # if ctx.compiler == "nuitka": ctx.nuitka_flags.append("--low-memory")
    # if ctx.compiler == "pyinstaller": ctx.pyinstaller_flags.append("--noupx")


def after_build(ctx):
    ctx.log("paket hazır:", ctx.output)   # örn. imzalama, zip'leme, yükleme burada yapılabilir
