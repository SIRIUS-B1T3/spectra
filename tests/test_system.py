import json, os, shutil, stat, sys, tempfile, textwrap, threading, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FW_DRIVER"] = "headless"

from spectra.modules.system import clipboard, dialogs, paths, shell


class DialogCommandTests(unittest.TestCase):
    """Komut kurulumu (Windows/macOS burada ÇALIŞTIRILAMAZ; üretilen komutlar ve kaçışlar doğrulanır)."""
    def _capture(self, system, kind="open", **kw):
        calls = []
        with mock.patch.object(dialogs, "_sys", lambda: system), mock.patch.object(dialogs, "_run", lambda cmd: calls.append(cmd) or "/tmp/a.mp4"):
            r = dialogs.pick(kind, **kw)
        return calls[0], r

    def test_windows_powershell_escapes_and_multiselect(self):
        cmd, r = self._capture("Windows", title="Bu 'ağır' dosya", filters=[{"name": "Video", "exts": [".MP4", "*.mkv"]}], default="/tmp/a.mp4", multiple=True)
        ps = cmd[-1]; self.assertEqual(cmd[0], "powershell")
        self.assertIn("$d.Title='Bu ''ağır'' dosya'", ps); self.assertIn("Video (*.mp4;*.mkv)|*.mp4;*.mkv|Tüm dosyalar", ps)
        self.assertIn("$d.Multiselect=$true", ps); self.assertIn("TopMost=$true", ps); self.assertIn("InitialDirectory='/tmp'", ps); self.assertIn("FileName='a.mp4'", ps)
        self.assertEqual(r, ["/tmp/a.mp4"])

    def test_windows_folder_and_save(self):
        self.assertIn("FolderBrowserDialog", self._capture("Windows", "folder", title="t")[0][-1])
        self.assertIn("SaveFileDialog", self._capture("Windows", "save", title="t", default="x.txt")[0][-1])

    def test_macos_applescript_quotes_filters_multiple(self):
        cmd, _ = self._capture("Darwin", title='Seç "dosya" \\ ', filters=[{"name": "V", "exts": ["mp4", "mkv"]}], multiple=True)
        sc = cmd[-1]
        self.assertIn('with prompt "Seç \\"dosya\\" \\\\ "', sc)                      # enjeksiyon: tırnak ve ters bölü kaçırıldı
        self.assertIn('of type {"mp4", "mkv"}', sc); self.assertIn("with multiple selections allowed", sc); self.assertIn("repeat with i in f", sc)
        sv = self._capture("Darwin", "save", title="t", default="/tmp/out.txt")[0][-1]; self.assertIn('default name "out.txt"', sv)
        self.assertIn("choose folder", self._capture("Darwin", "folder", title="t")[0][-1])

    def test_invalid_kind(self):
        with self.assertRaises(ValueError): dialogs.pick("zip")


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class LinuxDialogToolTests(unittest.TestCase):
    def _fake(self, name, script):
        d = Path(tempfile.mkdtemp()); f = d / name; f.write_text("#!/bin/sh\n" + script); f.chmod(0o755); return d

    def test_zenity_args_and_result_parsing(self):
        log = Path(tempfile.mkdtemp()) / "args.txt"
        d = self._fake("zenity", f'printf "%s\\n" "$@" > {log}\nprintf "/home/u/a.mp4\\n/home/u/b b.mp4\\n"')
        with mock.patch.dict(os.environ, {"PATH": f"{d}:/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "GNOME"}):
            r = dialogs.pick_files("Seç", [{"name": "Video", "exts": ["mp4"]}], "/tmp")
        self.assertEqual(r, ["/home/u/a.mp4", "/home/u/b b.mp4"])
        a = log.read_text(); self.assertIn("--multiple", a); self.assertIn("--file-filter=Video | *.mp4 *.MP4", a); self.assertIn("--title=Seç", a)

    def test_kde_prefers_kdialog_and_cancel_is_none(self):
        d = self._fake("kdialog", "exit 1")                    # iptal: sıfırdan farklı çıkış
        self._fake_z = self._fake("zenity", "echo SHOULD-NOT-RUN")
        with mock.patch.dict(os.environ, {"PATH": f"{d}:{self._fake_z}:/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "KDE"}):
            self.assertIsNone(dialogs.pick_file("t")); self.assertEqual(dialogs.pick_files("t"), [])

    def test_folder_trailing_slash_and_save(self):
        d = self._fake("zenity", 'echo "/home/u/Videos/"')
        with mock.patch.dict(os.environ, {"PATH": f"{d}:/usr/bin:/bin", "XDG_CURRENT_DESKTOP": ""}):
            self.assertEqual(dialogs.pick_folder("t"), "/home/u/Videos/")      # Linux'ta zenity yolu olduğu gibi döner
            self.assertEqual(dialogs.save_file("t", default="/tmp/x.txt"), "/home/u/Videos/")


class ShellPolicyTests(unittest.TestCase):
    def test_open_url_allows_only_safe_schemes(self):
        with mock.patch.object(shell.webbrowser, "open", return_value=True) as o:
            self.assertTrue(shell.open_url("https://example.com")); self.assertTrue(shell.open_url("mailto:a@b.c")); o.assert_called()
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "ssh://x", "app://localhost/"):
            with self.assertRaises(ValueError): shell.open_url(bad)

    def test_open_path_blocks_executables_unless_allowed(self):
        d = Path(tempfile.mkdtemp()); (d / "run.sh").write_text("x"); (d / "doc.txt").write_text("x")
        with mock.patch.object(shell, "_detached") as det, mock.patch.object(sys, "platform", "linux"):
            shell.policy["allow_open_executables"] = False
            with self.assertRaises(PermissionError): shell.open_path(str(d / "run.sh"))
            self.assertTrue(shell.open_path(str(d / "doc.txt"))); self.assertEqual(det.call_args[0][0][0], "xdg-open")
            with self.assertRaises(FileNotFoundError): shell.open_path(str(d / "yok"))
            shell.policy["allow_open_executables"] = True; self.assertTrue(shell.open_path(str(d / "run.sh")))
        shell.policy["allow_open_executables"] = False


class PathsClipboardTests(unittest.TestCase):
    def test_xdg_user_dirs(self):
        home = Path(tempfile.mkdtemp()); cfg = home / ".config"; cfg.mkdir()
        (cfg / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/İndirilenler"\nXDG_VIDEOS_DIR="/mnt/v"\n# yorum\n')
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg)}):
            d = paths._xdg(home)
        self.assertEqual(d["downloads"], f"{home}/İndirilenler"); self.assertEqual(d["videos"], "/mnt/v"); self.assertEqual(d["music"], str(home / "Music"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
    def test_clipboard_roundtrip_with_fake_tools_and_missing_tool_hint(self):
        d = Path(tempfile.mkdtemp()); store = d / "clip.txt"
        for n, body in (("xclip", f'if [ "$3" = "-in" ]; then cat > {store}; else cat {store}; fi'),):
            f = d / n; f.write_text("#!/bin/sh\n" + body + "\n"); f.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{d}:/usr/bin:/bin"}), mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": ""}):
            self.assertTrue(clipboard.clipboard_write("Merhaba ğüşiöç ✓")); self.assertEqual(clipboard.clipboard_read(), "Merhaba ğüşiöç ✓")
        empty = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"PATH": empty}), mock.patch.object(clipboard.shutil, "which", lambda n: None):
            with self.assertRaises(RuntimeError) as cm: clipboard.clipboard_read()
        self.assertIn("xclip", str(cm.exception))


def make_app(tmp: Path, extra_cfg=None):
    for d in ("backend", "frontend", "resources"): (tmp / d).mkdir(exist_ok=True)
    (tmp / "frontend/index.html").write_text("<html></html>")
    (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.sys", "name": "S"}, **(extra_cfg or {})}))
    os.environ["FW_PROJECT_ROOT"] = str(tmp)
    from spectra import App
    return App()


class ModuleManagerTests(unittest.TestCase):
    def setUp(self):
        self.xdg = tempfile.mkdtemp(); self._p = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.xdg}); self._p.start()

    def tearDown(self): self._p.stop()

    def _module(self, base: Path, id_: str, version: str, body: str, extra=None):
        d = base / id_; d.mkdir(parents=True, exist_ok=True)
        (d / "module.json").write_text(json.dumps({"id": id_, "version": version, **(extra or {})}))
        (d / "__init__.py").write_text(body); return d

    def test_builtin_system_registers_rpc_and_app_system(self):
        app = make_app(Path(tempfile.mkdtemp())); app.modules.load_all()
        self.assertEqual(app.modules.info["system"].source, "builtin")
        for n in ("pick_file", "pick_files", "pick_folder", "save_file", "open_url", "open_path", "reveal", "paths", "clipboard_read", "clipboard_write", "info"):
            self.assertIn(f"system.{n}", app.router.commands)
        self.assertTrue(callable(app.system.pick_file)); self.assertIn("downloads", app.system.dirs())

    def test_newer_external_overrides_builtin_without_rebuild(self):
        app = make_app(Path(tempfile.mkdtemp())); user = Path(self.xdg) / "t.sys" / "modules"
        self._module(user, "system", "9.0.0", "from spectra.modules.system import *\nfrom spectra.modules.system import register as _r\n__version__='9.0.0'\n"
                     "def register(api):\n    _r(api)\n    api.bind(lambda: 'GÜNCEL', name='marker')\n")
        app.modules.load_all()
        self.assertEqual((app.modules.info["system"].source, app.modules.info["system"].version), ("user", "9.0.0"))
        self.assertIn("system.marker", app.router.commands)

    def test_older_or_equal_external_does_not_override(self):
        app = make_app(Path(tempfile.mkdtemp())); user = Path(self.xdg) / "t.sys" / "modules"
        self._module(user, "system", "0.0.1", "def register(api): raise SystemExit('çalışmamalı')\n__version__='0.0.1'\n")
        app.modules.load_all(); self.assertEqual(app.modules.info["system"].source, "builtin")

    def test_broken_external_falls_back_to_builtin(self):
        app = make_app(Path(tempfile.mkdtemp())); user = Path(self.xdg) / "t.sys" / "modules"
        self._module(user, "system", "5.0.0", "raise RuntimeError('bozuk güncelleme')\n")
        app.modules.load_all()
        self.assertEqual(app.modules.info["system"].source, "builtin"); self.assertIn("bozuk güncelleme", "".join(app.modules.errors["system"]))
        self.assertIn("system.pick_file", app.router.commands)                  # uygulama ayakta kaldı

    def test_external_module_with_relative_imports_and_custom_id(self):
        app = make_app(Path(tempfile.mkdtemp())); user = Path(self.xdg) / "t.sys" / "modules"
        d = self._module(user, "greeter", "1.0.0", "from . import helper\ndef register(api):\n    api.bind(helper.hello)\n")
        (d / "helper.py").write_text("def hello(name: str) -> str:\n    return f'Merhaba {name}'\n")
        app.modules.load_all(); self.assertIn("greeter.hello", app.router.commands)

    def test_disabled_and_allow_external_false_and_spectra_min(self):
        app = make_app(Path(tempfile.mkdtemp()), {"modules": {"disabled": ["system"]}}); app.modules.load_all(); self.assertIsNone(app.system)
        user = Path(self.xdg) / "t.sys" / "modules"
        self._module(user, "system", "7.0.0", "def register(api): pass\n__version__='7.0.0'\n", {"spectra_min": "99.0"})
        app2 = make_app(Path(tempfile.mkdtemp())); app2.modules.load_all(); self.assertEqual(app2.modules.info["system"].source, "builtin")
        self.assertIn("spectra >= 99.0", "".join(app2.modules.errors["system"]))
        app3 = make_app(Path(tempfile.mkdtemp()), {"modules": {"allow_external": False}}); self._module(user, "system", "8.0.0", "raise SystemExit(1)\n")
        app3.modules.load_all(); self.assertEqual(app3.modules.info["system"].source, "builtin")


class SystemRpcTests(unittest.TestCase):
    def test_rpc_roundtrip_and_typegen(self):
        import asyncio
        from spectra.core.typegen import generate_api_dts
        app = make_app(Path(tempfile.mkdtemp())); app.modules.load_all()
        r = json.loads(asyncio.run(app.router.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "system.paths"}))))
        self.assertIn("downloads", r["result"]); self.assertIn("app_data", r["result"])
        bad = json.loads(asyncio.run(app.router.handle(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "system.pick_file", "params": {"filters": [{"name": 1}]}}))))
        self.assertEqual(bad["error"]["code"], -32602)                                    # filtre tipi JIT doğrulandı (dialog açılmadı)
        bad = json.loads(asyncio.run(app.router.handle(json.dumps({"jsonrpc": "2.0", "id": 3, "method": "system.open_url", "params": {"url": "file:///etc/passwd"}}))))
        self.assertEqual(bad["error"]["code"], -32000); self.assertIn("http", bad["error"]["message"])
        dts = generate_api_dts(app.router)
        self.assertIn('"system.pick_file": { params: { title?: string; filters?: Array<{ name: string; exts: Array<string> }> | null; default?: string }', dts)


class PlatformOptionalTests(unittest.TestCase):
    def test_missing_platform_returns_stub_and_clear_runtime_error(self):
        from spectra.modules.system import _loader
        stub = _loader.load("nonexistent_os", "dialogs", "spectra.modules.system")
        self.assertIsInstance(stub, _loader._Missing)
        with self.assertRaises(RuntimeError) as cm:
            stub.build()
        self.assertIn("nonexistent_os", str(cm.exception))

    def test_real_import_errors_are_not_swallowed(self):
        import importlib
        from spectra.modules.system import _loader
        orig = importlib.import_module
        def fake_import(name, package=None):
            raise ModuleNotFoundError("No module named 'broken_inner_dep'", name="broken_inner_dep")
        importlib.import_module = fake_import
        try:
            with self.assertRaises(ModuleNotFoundError) as cm:
                _loader.load("linux", "dialogs", "spectra.modules.system")
            self.assertEqual(cm.exception.name, "broken_inner_dep")
        finally:
            importlib.import_module = orig

    def test_stripped_system_module_imports_without_foreign_platforms(self):
        import importlib, shutil
        src_sys = ROOT / "spectra" / "modules" / "system"
        with tempfile.TemporaryDirectory() as td:
            pkg_root = Path(td)
            dst_sys = pkg_root / "stripped_system"
            shutil.copytree(src_sys, dst_sys, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.rmtree(dst_sys / "platforms" / "windows")
            shutil.rmtree(dst_sys / "platforms" / "macos")
            sys.path.insert(0, str(pkg_root))
            try:
                mod = importlib.import_module("stripped_system")
                self.assertEqual(mod.__version__, "1.1.0")
                self.assertTrue(issubclass(mod.DialogUnavailable, RuntimeError))
                self.assertIn("Windows", mod.dialogs._MODULES)
                self.assertIsInstance(mod.dialogs._MODULES["Windows"], mod._loader._Missing)
                with self.assertRaises(RuntimeError):
                    mod.dialogs._MODULES["Windows"].build()
            finally:
                sys.path.remove(str(pkg_root))
                for k in list(sys.modules.keys()):
                    if k == "stripped_system" or k.startswith("stripped_system."):
                        sys.modules.pop(k, None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
