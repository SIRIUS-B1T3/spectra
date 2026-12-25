import hashlib, http.server, io, json, os, subprocess, sys, tempfile, threading, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FW_DRIVER"] = "headless"

from spectra.core import pylibs
from spectra.core.pylibs import PackageError, module_name, ver_key


def make_wheel(name: str, version: str, init: str = "VALUE = 1\n", extra: dict | None = None, tag: str = "py3-none-any") -> bytes:
    mod = module_name(name); di = f"{mod}-{version}.dist-info"
    files = {f"{mod}/__init__.py": init, f"{di}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
             f"{di}/WHEEL": f"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: {tag}\n", f"{di}/RECORD": "", **(extra or {})}
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items(): z.writestr(k, v)
    return b.getvalue()


class FakePyPI:
    """/pypi/<ad>/json, /pypi/<ad>/<sürüm>/json ve /files/<dosya>"""
    def __init__(self):
        self.releases: dict[str, dict[str, dict]] = {}       # ad -> sürüm -> {"wheel": bytes, "tag": str, "sha": override, "host": override}
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                parts = [p for p in self.path.split("/") if p]
                if parts[0] == "files":
                    for rel in outer.releases.values():
                        for v, r in rel.items():
                            if r["fname"] == parts[1]: return self._send(r["wheel"], "application/octet-stream")
                    return self.send_error(404)
                name = parts[1]; rel = outer.releases.get(name)
                if not rel: return self.send_error(404)
                ver = parts[2] if len(parts) == 4 else max(rel, key=ver_key)
                if ver not in rel: return self.send_error(404)
                r = rel[ver]; host = r.get("host") or f"http://127.0.0.1:{outer.port}"
                body = {"info": {"version": ver}, "urls": [{"packagetype": "bdist_wheel", "filename": r["fname"], "url": f"{host}/files/{r['fname']}",
                                                           "digests": {"sha256": r.get("sha") or hashlib.sha256(r["wheel"]).hexdigest()}, "size": len(r["wheel"])}]}
                self._send(json.dumps(body).encode(), "application/json")

            def _send(self, data, ctype):
                self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def add(self, name, version, init="VALUE = 1\n", tag="py3-none-any", **kw):
        w = make_wheel(name, version, init, tag=tag)
        self.releases.setdefault(name, {})[version] = {"wheel": w, "fname": f"{module_name(name)}-{version}-{tag}.whl", **kw}

    @property
    def url(self): return f"http://127.0.0.1:{self.port}/pypi"

    def close(self): self.httpd.shutdown()


def make_app(declared, tmp: Path):
    for d in ("backend", "frontend", "resources"): (tmp / d).mkdir(exist_ok=True)
    (tmp / "frontend/index.html").write_text("<html></html>")
    (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.pk", "name": "P"}, "packages": {"external": declared}}))
    os.environ["FW_PROJECT_ROOT"] = str(tmp)
    from spectra import App
    return App()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.pypi = FakePyPI(); self.xdg = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"FW_PYPI_URL": self.pypi.url, "XDG_DATA_HOME": self.xdg, "FW_APP_DIR": tempfile.mkdtemp()}); self._env.start()
        self._sys = (list(sys.path), dict(sys.modules))

    def tearDown(self):
        self._env.stop(); self.pypi.close(); sys.path[:] = self._sys[0]
        for k in set(sys.modules) - set(self._sys[1]): del sys.modules[k]

    def test_check_update_import_and_cleanup_of_old_versions(self):
        self.pypi.add("fwdemo-lib", "1.0.0", "VERSION='1.0.0'\n"); app = make_app(["fwdemo-lib"], Path(tempfile.mkdtemp()))
        c = app.packages.check("fwdemo-lib"); self.assertEqual((c["latest"], c["installed"], c["update_available"]), ("1.0.0", None, True))
        r = app.packages.update("fwdemo-lib"); self.assertEqual((r["version"], r["previous"], r["restart_required"]), ("1.0.0", None, False))
        import fwdemo_lib; self.assertEqual(fwdemo_lib.VERSION, "1.0.0")                  # zipimport (.whl) ile yüklendi
        self.pypi.add("fwdemo-lib", "1.2.0", "VERSION='1.2.0'\n")
        r = app.packages.update("fwdemo-lib"); self.assertEqual((r["version"], r["previous"], r["restart_required"]), ("1.2.0", "1.0.0", True))   # zaten import edilmişti
        udir = Path(self.xdg) / "t.pk" / "pylibs"; self.assertEqual(sorted(p.name for p in udir.iterdir()), ["fwdemo_lib-1.2.0.whl", "fwdemo_lib.json"])
        self.assertFalse(app.packages.check("fwdemo-lib")["update_available"])
        self.assertEqual(app.packages.list()[0]["version"], "1.2.0")

    def test_security_checks(self):
        app = make_app(["fwdemo-lib"], Path(tempfile.mkdtemp()))
        with self.assertRaises(PackageError) as cm: app.packages.update("requests"); self.assertIn("bildirilmemiş", str(cm.exception))
        self.pypi.add("fwdemo-lib", "1.0.0", sha="0" * 64)                                    # sha256 uyuşmuyor
        with self.assertRaises(PackageError) as cm: app.packages.update("fwdemo-lib")
        self.assertIn("sha256", str(cm.exception)); self.assertFalse(list((Path(self.xdg) / "t.pk" / "pylibs").glob("*")))   # yarım dosya kalmadı
        self.pypi.add("fwdemo-lib", "1.1.0", host="http://evil.example")                      # izinsiz indirme sunucusu
        with self.assertRaises(PackageError) as cm: app.packages.update("fwdemo-lib", "1.1.0")
        self.assertIn("izin verilmeyen", str(cm.exception))
        self.pypi.add("fwdemo-lib", "2.0.0", tag="cp312-cp312-manylinux_2_17_x86_64")          # derlenmiş (saf olmayan) wheel
        with self.assertRaises(PackageError) as cm: app.packages.update("fwdemo-lib", "2.0.0")
        self.assertIn("saf-Python", str(cm.exception))

    def test_rpc_errors_and_unreachable_index(self):
        import asyncio
        app = make_app(["fwdemo-lib"], Path(tempfile.mkdtemp())); app.modules.load_all()
        r = json.loads(asyncio.run(app.router.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "packages.update", "params": {"name": "nope"}}))))
        self.assertEqual(r["error"]["code"], 2001)
        with mock.patch.dict(os.environ, {"FW_PYPI_URL": "http://127.0.0.1:9/pypi"}):
            with self.assertRaises(PackageError) as cm: app.packages.check("fwdemo-lib")
        self.assertIn("ulaşılamadı", str(cm.exception))

    def test_activate_prefers_higher_version_and_user_on_tie(self):
        def put(d: Path, ver: str):
            d.mkdir(parents=True, exist_ok=True); (d / f"fwx-{ver}.whl").write_bytes(make_wheel("fwx", ver, f"V='{ver}'\n"))
            (d / "fwx.json").write_text(json.dumps({"name": "fwx", "module": "fwx", "version": ver, "file": f"fwx-{ver}.whl"}))
        put(Path(os.environ["FW_APP_DIR"]) / "pylibs", "1.5.0"); put(Path(self.xdg) / "t.pk" / "pylibs", "1.9.0")
        ch = pylibs.activate("t.pk", True); self.assertEqual((ch["fwx"]["version"], ch["fwx"]["origin"]), ("1.9.0", "user"))
        import fwx; self.assertEqual(fwx.V, "1.9.0")
        ch = pylibs.choose("t.pk", user=False); self.assertEqual(ch["fwx"]["origin"], "bundled")          # user_dir kapalıysa paketlenen
        self.assertGreater(ver_key("2026.10.21"), ver_key("2026.9.30")); self.assertEqual(module_name("Yt-DLP"), "yt_dlp")


class BundleTests(unittest.TestCase):
    """Derleme tarafı: harici paketi pip ile (yerel wheel) kurup zip'ler; stdlib bağımlılıklarını bulur; derlenmiş eklentiyi reddeder."""
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        subprocess.run([sys.executable, "-m", "venv", str(cls.root / ".venv")], check=True, capture_output=True)

    def _cfg(self, spec, **kw):
        from spectra.core.config import Config
        return Config({"packages": {"external": [{"name": "fwpkg", "spec": str(spec), **kw}]}})

    def test_bundle_zip_sidecar_and_stdlib_detection(self):
        from spectra.cli.compiler import BuildContext, bundle_external_packages
        wheel = self.root / "fwpkg-3.1.4-py3-none-any.whl"
        wheel.write_bytes(make_wheel("fwpkg", "3.1.4", "import optparse, http.cookiejar\nfrom xml.etree import ElementTree\ntry:\n    import requests\nexcept ImportError:\n    pass\n"))
        ext = self.root / "stage" / "external"; ctx = BuildContext(self.root, self._cfg(wheel), self.root / "stage")
        info = bundle_external_packages(self.root, self._cfg(wheel), ext, ctx)
        self.assertEqual(info["fwpkg"]["version"], "3.1.4")
        side = json.loads((ext / "pylibs/fwpkg.json").read_text()); self.assertEqual((side["module"], side["version"], side["file"]), ("fwpkg", "3.1.4", "fwpkg.zip"))
        names = zipfile.ZipFile(ext / "pylibs/fwpkg.zip").namelist(); self.assertIn("fwpkg/__init__.py", names); self.assertTrue(any(n.endswith("METADATA") for n in names))
        for m in ("optparse", "http.cookiejar", "xml.etree.ElementTree"): self.assertIn(m, ctx.hidden_imports)     # derleyici bunları kendi göremez
        self.assertNotIn("requests", ctx.hidden_imports)                                                           # üçüncü parti stdlib değil

    def test_native_extension_is_rejected_with_guidance(self):
        from spectra.cli.compiler import bundle_external_packages
        wheel = self.root / "fwnat-1.0.0-py3-none-any.whl"
        wheel.write_bytes(make_wheel("fwnat", "1.0.0", extra={"fwnat/_speedups.cpython-312-x86_64-linux-gnu.so": "ELF"}))
        cfg = self._cfg(wheel, name="fwnat") ; cfg.data["packages"]["external"][0]["name"] = "fwnat"
        with self.assertRaises(SystemExit) as cm: bundle_external_packages(self.root, cfg, self.root / "stage2" / "external")
        self.assertIn("derlenmiş eklenti", str(cm.exception)); self.assertIn("mode=copy", str(cm.exception))


class CompileCommandTests(unittest.TestCase):
    """Gerçek run_build: yalnız derleyici çağrısı taklit edilir (kaydedilir); venv, pip, yerel wheel, tarama GERÇEK çalışır."""
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp())
        for d in ("backend", "frontend", "resources"): (cls.root / d).mkdir()
        (cls.root / "frontend/index.html").write_text("<html></html>")
        (cls.root / "backend/main.py").write_text("from spectra import App\napp = App()\n")
        subprocess.run([sys.executable, "-m", "venv", str(cls.root / ".venv")], check=True, capture_output=True)
        cls.wheel = cls.root / "fwext-1.0.0-py3-none-any.whl"; cls.wheel.write_bytes(make_wheel("fwext", "1.0.0", "import optparse\n"))

    def _build(self, build_cfg, packages=None):
        from spectra.cli import compiler
        (self.root / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.cc", "name": "CC"}, "build": build_cfg, "packages": packages or {}}))
        real, rec = subprocess.run, []

        def fake(cmd, *a, **k):
            if isinstance(cmd, list) and any(x in ("nuitka", "PyInstaller") for x in cmd): rec.append(cmd); return subprocess.CompletedProcess(cmd, 0)
            return real(cmd, *a, **k)
        with mock.patch.object(compiler.subprocess, "run", fake), mock.patch.object(compiler.em, "ensure_env", lambda root, extra=None, log=print: compiler.em.venv_python(root)), \
                mock.patch.object(compiler, "tune_nuitka", lambda cfg, flags: (["--jobs=1", "--lto=no"], "test")):
            compiler.run_build(self.root, no_frontend=True, skip_preflight=True)
        self.assertEqual(len(rec), 1); return rec[0]

    def test_nuitka_command_with_external_package(self):
        cmd = self._build({"compiler": "nuitka", "exclude_modules": ["bigdep"], "nuitka_flags": ["--user-flag"]}, {"external": [{"name": "fwext", "spec": str(self.wheel)}]})
        for f in ("--nofollow-import-to=bigdep", "--nofollow-import-to=fwext", "--user-flag", "--remove-output", "--jobs=1", "--lto=no",
                  "--no-deployment-flag=excluded-module-usage"):                  # ← gerçek Nuitka'da yakalanan: bu olmadan harici paket import edilemez
            self.assertIn(f, cmd)
        self.assertFalse([a for a in cmd if a.startswith("--include-module")])   # Python 3.14'te `--include-module=collections.abc` FATAL → bayrak YOK
        stage = self.root / "build" / "stage"
        self.assertIn("import optparse", (stage / "_fw_hidden.py").read_text())    # derleyici bunu normal import gibi izler
        self.assertIn("import _fw_hidden", (stage / "__fw_entry__.py").read_text())
        self.assertEqual(cmd[-1], "__fw_entry__.py")

    def test_nuitka_without_external_keeps_exclusion_strict(self):
        cmd = self._build({"compiler": "nuitka", "exclude_modules": ["bigdep"]})
        self.assertIn("--nofollow-import-to=bigdep", cmd); self.assertNotIn("--no-deployment-flag=excluded-module-usage", cmd)   # saf dışlamada temiz ImportError kalsın

    def test_pyinstaller_command(self):
        cmd = self._build({"compiler": "pyinstaller", "exclude_modules": ["bigdep"], "include_modules": ["sqlite3"]}, {"external": [{"name": "fwext", "spec": str(self.wheel)}]})
        pairs = [(cmd[i], cmd[i + 1]) for i in range(len(cmd) - 1)]
        for pr in (("--exclude-module", "bigdep"), ("--exclude-module", "fwext")): self.assertIn(pr, pairs)
        self.assertNotIn(("--hidden-import", "optparse"), pairs)
        hid = (self.root / "build" / "stage" / "_fw_hidden.py").read_text(); self.assertIn("import optparse", hid); self.assertIn("import sqlite3", hid)   # include_modules da ima modülünden


class CompilerSpecificFlagTests(unittest.TestCase):
    """Rapor Hata B: PyInstaller'a Nuitka'nın --low-memory bayrağı gidince 'unrecognized arguments' ile çöküyordu."""
    @classmethod
    def setUpClass(cls): CompileCommandTests.setUpClass.__func__(cls)

    _build = CompileCommandTests._build

    def test_nuitka_flag_in_extra_args_is_dropped_for_pyinstaller_with_warning(self):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd = self._build({"compiler": "pyinstaller", "extra_args": ["--low-memory", "--jobs=2", "--collect-all=foo"], "nuitka_flags": ["--lto=no"], "pyinstaller_flags": ["--noupx"]})
        for bad in ("--low-memory", "--jobs=2", "--lto=no"): self.assertNotIn(bad, cmd)
        self.assertIn("--collect-all=foo", cmd); self.assertIn("--noupx", cmd)
        self.assertIn("PyInstaller derleyicisine ait OLMAYAN", out.getvalue()); self.assertIn("--low-memory", out.getvalue())

    def test_pyinstaller_flag_dropped_for_nuitka_and_nuitka_flags_kept(self):
        cmd = self._build({"compiler": "nuitka", "extra_args": ["--windowed", "--hidden-import", "foo"], "nuitka_flags": ["--low-memory"]})
        self.assertNotIn("--windowed", cmd); self.assertNotIn("--hidden-import", cmd); self.assertNotIn("foo", cmd); self.assertIn("--low-memory", cmd)

    def test_hook_attributes_target_the_right_compiler(self):
        """Kanca `ctx.nuitka_flags.append('--low-memory')` yalnız Nuitka'ya gider; PyInstaller derlemesinde komuta hiç girmez."""
        from spectra.cli import compiler
        (self.root / "build.py").write_text("def before_build(ctx):\n    ctx.nuitka_flags.append('--low-memory')\n    ctx.pyinstaller_flags.append('--noupx')\n"
                                            "    ctx.extra_flags.append('--collect-all=hookpkg')\n    assert ctx.compiler in ('nuitka', 'pyinstaller') or True\n")
        try:
            pyi = self._build({"compiler": "pyinstaller", "hooks": "build.py"}); nk = self._build({"compiler": "nuitka", "hooks": "build.py"})
        finally: (self.root / "build.py").unlink()
        self.assertNotIn("--low-memory", pyi); self.assertIn("--noupx", pyi); self.assertIn("--collect-all=hookpkg", pyi)
        self.assertIn("--low-memory", nk); self.assertNotIn("--noupx", nk)


class HiddenShimTests(unittest.TestCase):
    def test_builtin_modules_filtered_and_submodules_kept(self):
        from spectra.cli.compiler import stdlib_imports
        d = Path(tempfile.mkdtemp()); (d / "m.py").write_text("import atexit, sys, time, itertools\nimport collections.abc\nfrom collections import abc\nimport xml.etree.ElementTree\nfrom concurrent import futures\n")
        names = stdlib_imports(Path(sys.executable), d)
        for n in ("collections.abc", "xml.etree.ElementTree", "concurrent.futures"): self.assertIn(n, names)    # alt modüller korunur (yalnız kök alınmaz)
        for n in ("atexit", "sys", "time", "itertools"): self.assertNotIn(n, names)                           # C-builtin'ler hiç gösterilmez

    def test_invalid_names_are_skipped(self):
        from spectra.cli.compiler import BuildContext, write_hidden_shim
        from spectra.core.config import Config
        stage = Path(tempfile.mkdtemp()); ctx = BuildContext(stage, Config(), stage)
        ok = write_hidden_shim(stage, ["json.decoder", "yt-dlp", "os; import evil", "good_mod"], ctx)
        self.assertEqual(ok, ["json.decoder", "good_mod"]); txt = (stage / "_fw_hidden.py").read_text()
        compile(txt, "_fw_hidden.py", "exec"); self.assertNotIn("evil", txt)                                  # geçerli Python, enjeksiyon yok
        self.assertEqual(write_hidden_shim(Path(tempfile.mkdtemp()), [], ctx), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
