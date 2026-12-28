import json, os, stat, subprocess, sys, tarfile, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spectra.cli import buildenv
from spectra.cli.buildenv import auto_exclusions, backend_imports, check_build_path, check_target, github_workflow, install_hint, make_archive, preflight


def which_without(*missing):
    return lambda n: None if n in missing else f"/usr/bin/{n}"


class PreflightTests(unittest.TestCase):
    def test_missing_patchelf_reported_with_install_command(self):
        errs, warns = preflight("nuitka", "standalone", host="linux", which=which_without("patchelf"), distro_ids=["ubuntu", "debian"])
        self.assertEqual(len(errs), 1); self.assertIn("patchelf", errs[0]); self.assertIn("sudo apt install patchelf", errs[0]); self.assertEqual(warns, [])

    def test_all_missing_listed_together_and_distro_specific(self):
        errs, warns = preflight("nuitka", "onefile", host="linux", which=which_without("patchelf", "gcc", "cc", "clang", "ccache"), distro_ids=["fedora"])
        self.assertEqual(len(errs), 2); self.assertTrue(all("dnf install" in e for e in errs)); self.assertIn("ccache", warns[0])

    def test_ccache_only_warns(self):
        errs, warns = preflight("nuitka", "standalone", host="linux", which=which_without("ccache"), distro_ids=["arch"])
        self.assertEqual(errs, []); self.assertIn("pacman -S ccache", warns[0])

    def test_windows_needs_nothing_and_pyinstaller_needs_objdump(self):
        self.assertEqual(preflight("nuitka", "standalone", host="windows", which=which_without("patchelf", "gcc", "ccache")), ([], []))
        errs, _ = preflight("pyinstaller", "standalone", host="linux", which=which_without("objdump"), distro_ids=["debian"])
        self.assertIn("objdump", errs[0])

    def test_non_ascii_path_rejected_for_nuitka_only(self):
        self.assertIsNone(check_build_path(Path("/home/user/app")))
        msg = check_build_path(Path("/home/kullanıcı/uygulama"))
        self.assertIsNotNone(msg); self.assertIn("ASCII", msg)
        errs, _ = preflight("nuitka", "standalone", host="windows", which=which_without(), root=Path("/home/kullanıcı/proje"))
        self.assertEqual(len(errs), 1); self.assertIn("ASCII", errs[0])
        # PyInstaller'da bu kontrol yok: C araç zinciri yok, Nuitka'ya özgü bir risk.
        errs2, _ = preflight("pyinstaller", "standalone", host="linux", which=which_without(), root=Path("/home/kullanıcı/proje"))
        self.assertEqual(errs2, [])
        # root/out verilmezse (eski çağrı biçimi) kontrol sessizce atlanır — geriye dönük uyumlu.
        self.assertEqual(preflight("nuitka", "standalone", host="windows", which=which_without()), ([], []))

    def test_auto_exclusions_tkinter_only_where_unreachable(self):
        self.assertEqual(auto_exclusions("win32", {"numpy"}), (["tkinter"], []))
        self.assertEqual(auto_exclusions("darwin", set()), (["tkinter"], []))
        self.assertEqual(auto_exclusions("linux", set()), ([], []))            # Linux'ta yedek gerçek işlev
        ex, hints = auto_exclusions("win32", {"tkinter"})                       # uygulama kendisi kullanıyor → dokunma, ipucu ver
        self.assertEqual(ex, []); self.assertEqual(len(hints), 1); self.assertIn("exclude_modules", hints[0])

    def test_backend_imports_sees_function_level_and_try_imports(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "m.py").write_text("import os\ndef f():\n    try:\n        import tkinter as tk\n    except Exception: pass\nfrom PIL import Image\nfrom . import x\n")
            self.assertEqual(backend_imports(Path(d)), {"os", "tkinter", "PIL"})

    def test_hints(self):
        self.assertEqual(install_hint(["x"], "macos"), "brew install x"); self.assertIn("zypper", install_hint(["x"], "linux", ["opensuse-tumbleweed", "suse"]))

    def test_run_preflight_exits_before_any_work(self):
        with mock.patch.object(buildenv, "preflight", lambda c, m, **kw: (["'patchelf' yok → sudo apt install patchelf"], ["w"])):
            with self.assertRaises(SystemExit) as cm: buildenv.run_preflight("nuitka", "standalone", log=lambda *a: None)
        self.assertIn("patchelf", str(cm.exception)); self.assertIn("--skip-preflight", str(cm.exception))


class TargetTests(unittest.TestCase):
    def test_cross_target_rejected_with_ci_pointer(self):
        check_target("native"); check_target(buildenv.host_name())
        other = "windows" if buildenv.host_name() != "windows" else "linux"
        with self.assertRaises(SystemExit) as cm: check_target(other)
        self.assertIn("spectra ci github", str(cm.exception))


class OutputTests(unittest.TestCase):
    def _ctx(self):
        return mock.Mock(app_dir=None, log=lambda *a: None)

    def test_nuitka_dist_folder_renamed_to_app_name(self):
        from spectra.cli.compiler import _finalize_output
        out = Path(tempfile.mkdtemp()); raw = out / "__fw_entry__.dist"; raw.mkdir(); (raw / "ASCIIStudio").write_text("bin"); (raw / "lib.so").write_text("x")
        (out / "ASCIIStudio").mkdir(); (out / "ASCIIStudio/stale.txt").write_text("eski derleme")           # önceki derleme kalıntısı
        ctx = self._ctx(); exe = _finalize_output(out, "ASCIIStudio", "nuitka", "standalone", ctx)
        self.assertEqual(exe, out / "ASCIIStudio/ASCIIStudio"); self.assertFalse(raw.exists()); self.assertFalse((out / "ASCIIStudio/stale.txt").exists())
        self.assertEqual(ctx.app_dir, out / "ASCIIStudio")

    def test_onefile_and_pyinstaller_layouts(self):
        from spectra.cli.compiler import _finalize_output
        out = Path(tempfile.mkdtemp()); (out / "App").write_text("bin"); self.assertEqual(_finalize_output(out, "App", "nuitka", "onefile", self._ctx()), out / "App")
        out2 = Path(tempfile.mkdtemp()); (out2 / "App").mkdir(); (out2 / "App/App").write_text("b"); self.assertEqual(_finalize_output(out2, "App", "pyinstaller", "standalone", self._ctx()), out2 / "App/App")

    def test_tar_archive_keeps_exec_bit_and_folder_root(self):
        d = Path(tempfile.mkdtemp()); app = d / "My"; (app / "lib").mkdir(parents=True); exe = app / "My"; exe.write_text("#!bin"); exe.chmod(0o755); (app / "lib/a.so").write_text("x")
        with mock.patch.object(buildenv, "host_name", lambda: "linux"):
            arc = make_archive(app, d, "My", "1.2.3")
        self.assertRegex(arc.name, r"^My-1\.2\.3-linux-\w+\.tar\.gz$")
        with tarfile.open(arc) as t:
            self.assertEqual(sorted(t.getnames()), ["My/My", "My/lib", "My/lib/a.so"]); self.assertTrue(t.getmember("My/My").mode & stat.S_IXUSR)

    def test_windows_zip(self):
        d = Path(tempfile.mkdtemp()); app = d / "My"; app.mkdir(); (app / "My.exe").write_text("x")
        with mock.patch.object(buildenv, "host_name", lambda: "windows"):
            arc = make_archive(app, d, "My", "0.1.0")
        self.assertTrue(arc.name.endswith(".zip")); self.assertEqual(zipfile.ZipFile(arc).namelist(), ["My/My.exe"])


class CiTests(unittest.TestCase):
    def test_workflow_is_valid_yaml_with_platform_matrix(self):
        try: import yaml
        except ImportError: self.skipTest("pyyaml yok")
        wf = yaml.safe_load(github_workflow("git+https://x/y.git", "3.12", "dist-app"))
        self.assertEqual(wf["env"]["PYTHONUTF8"], "1")
        self.assertEqual(wf["env"]["PYTHONIOENCODING"], "utf-8")
        job = wf["jobs"]["build"]
        self.assertEqual(job["strategy"]["matrix"]["os"], ["ubuntu-22.04", "windows-latest", "macos-latest"])
        self.assertEqual(job["runs-on"], "${{ matrix.os }}")
        runs = [s.get("run", "") for s in job["steps"]]
        self.assertTrue(any("patchelf" in r for r in runs)); self.assertIn("spectra build --archive", runs); self.assertIn('pip install "git+https://x/y.git"', runs)
        uses = [s.get("uses", "") for s in job["steps"]]
        self.assertIn("actions/setup-node@v4", uses)

        wf_no_node = yaml.safe_load(github_workflow("git+https://x/y.git", "3.12", "dist-app", needs_node=False))
        uses_no_node = [s.get("uses", "") for s in wf_no_node["jobs"]["build"]["steps"]]
        self.assertNotIn("actions/setup-node@v4", uses_no_node)

    def test_cli_ci_and_target_errors(self):
        tmp = Path(tempfile.mkdtemp()); (tmp / "spectra.config.json").write_text(json.dumps({"build": {"output": "out-x"}}))
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        r = subprocess.run([sys.executable, "-m", "spectra.cli", "ci", "github", "--path", str(tmp)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        yml = (tmp / ".github/workflows/build.yml").read_text(encoding="utf-8")
        self.assertIn("out-x/*.zip", yml)
        self.assertIn("SIRIUS-B1T3/spectra/releases/download/", yml)
        self.assertNotIn("actions/setup-node@v4", yml)
        other = "windows" if buildenv.host_name() != "windows" else "linux"
        r = subprocess.run([sys.executable, "-m", "spectra.cli", "build", "--target", other, "--path", str(tmp)], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0); self.assertTrue("çapraz derleme desteklemez" in r.stderr or "cross-compilation" in r.stderr, r.stderr)


class LinuxCompatTests(unittest.TestCase):
    def test_prune_linux_host_libs_removes_conflicting_and_keeps_mangled(self):
        from spectra.cli.compiler import _prune_linux_host_libs
        with tempfile.TemporaryDirectory() as td:
            app = Path(td)
            (app / "PIL").mkdir()
            (app / "numpy/_core").mkdir(parents=True)
            conflict = [
                "libfontconfig.so.1", "libbrotlidec.so.1", "libbrotlicommon.so.1",
                "libfreetype.so.6", "libX11.so.6", "libffi.so.8", "libstdc++.so.6",
                "PIL/libbrotlidec.so.1",
            ]
            keep = [
                "libpython3.12.so.1.0", "libssl.so.3", "libcrypto.so.3",
                "PIL/libfreetype-abc12345.so", "PIL/libxcb-9065bb12.so.1.1.0",
                "numpy/_core/_multiarray_umath.cpython-312-x86_64-linux-gnu.so",
            ]
            for rel in conflict + keep:
                (app / rel).write_bytes(b"elf")
            removed = _prune_linux_host_libs(app)
            self.assertEqual(sorted(removed), sorted(conflict))
            for rel in conflict:
                self.assertFalse((app / rel).exists(), f"silinmeliydi: {rel}")
            for rel in keep:
                self.assertTrue((app / rel).exists(), f"korunmalıydı: {rel}")

    def test_linux_webkit_driver_reports_dlopen_error_details(self):
        from spectra.drivers import linux_webkit
        from spectra.drivers.base import WindowConfig
        with mock.patch.object(linux_webkit.C, "CDLL", side_effect=OSError("undefined symbol: FcConfigSetDefaultSubstitute")):
            with self.assertRaises(RuntimeError) as cm:
                linux_webkit.LinuxWebKitDriver(WindowConfig(), None)
        self.assertIn("dlopen ayrıntısı", str(cm.exception))
        self.assertIn("FcConfigSetDefaultSubstitute", str(cm.exception))

    def test_linux_webkit_on_scheme_unrefs_gbytes_stream_and_response(self):
        from spectra.drivers.linux_webkit import LinuxWebKitDriver
        from spectra.core.vfs import Response

        drv = LinuxWebKitDriver.__new__(LinuxWebKitDriver)
        calls: list[tuple[str, object]] = []
        drv.wk_req_uri = lambda _req: b"res://preview/frame_001.jpg"
        drv.wk_req_method = lambda _req: b"GET"
        drv.wk_req_headers = None
        drv.soup_hdr_get = None
        drv.handler = mock.Mock(on_resource=lambda u, m, h: Response(200, {"Content-Type": "image/jpeg"}, b"\xff\xd8\xff\xd9"))
        drv.g_bytes_new = lambda b, n: "GBYTES"
        drv.g_bytes_unref = lambda p: calls.append(("g_bytes_unref", p))
        drv.g_mis_from_bytes = lambda gb: "STREAM"
        drv.g_object_unref = lambda p: calls.append(("g_object_unref", p))
        drv.wk_resp_new = lambda s, n: "RESP"
        drv.wk_resp_status = lambda r, st, reason: None
        drv.wk_resp_ctype = lambda r, ct: None
        drv.soup_hdr_new = lambda kind: "SH"
        drv.soup_hdr_append = lambda sh, k, v: None
        drv.wk_resp_headers = lambda r, sh: None
        drv.wk_req_finish_resp = lambda req, r: calls.append(("finish_resp", r))
        drv.wk_req_finish = lambda req, s, n, ct: calls.append(("finish", s))

        # 1. Tam yanıt yolu (WebKitURISchemeResponse)
        drv._on_scheme("REQ", None)
        self.assertEqual(calls, [
            ("g_bytes_unref", "GBYTES"),
            ("g_object_unref", "STREAM"),
            ("finish_resp", "RESP"),
            ("g_object_unref", "RESP"),
        ])

        # 2. Yedek yol (wk_resp_new yok)
        calls.clear()
        drv.wk_resp_new = None
        drv._on_scheme("REQ", None)
        self.assertEqual(calls, [
            ("g_bytes_unref", "GBYTES"),
            ("finish", "STREAM"),
            ("g_object_unref", "STREAM"),
        ])

    def test_linux_ssl_env_ensure_ca_bundle(self):
        from spectra.core.ssl_env import ensure_ca_bundle
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ca = base / "ca-certificates.crt"
            ca.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
            custom = base / "custom.pem"
            custom.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")

            # 1. Linux'ta SSL_CERT_FILE yoksa ilk geçerli adayı bağlar
            with mock.patch.dict(os.environ, {}, clear=True):
                chosen = ensure_ca_bundle(platform="linux", candidates=[str(base / "missing.crt"), str(ca)], ca_dir=str(base))
                self.assertEqual(chosen, str(ca))
                self.assertEqual(os.environ.get("SSL_CERT_FILE"), str(ca))
                self.assertEqual(os.environ.get("REQUESTS_CA_BUNDLE"), str(ca))
                self.assertEqual(os.environ.get("SSL_CERT_DIR"), str(base))

            # 2. Kullanıcı geçerli SSL_CERT_FILE tanımladıysa dokunmaz
            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(custom)}, clear=True):
                chosen = ensure_ca_bundle(platform="linux", candidates=[str(ca)], ca_dir=str(base))
                self.assertEqual(chosen, str(custom))
                self.assertEqual(os.environ.get("SSL_CERT_FILE"), str(custom))

            # 3. Geçersiz SSL_CERT_FILE varsa üzerine geçerli sistem CA'sını yazar
            with mock.patch.dict(os.environ, {"SSL_CERT_FILE": str(base / "nonexistent.pem")}, clear=True):
                chosen = ensure_ca_bundle(platform="linux", candidates=[str(ca)], ca_dir=str(base))
                self.assertEqual(chosen, str(ca))
                self.assertEqual(os.environ.get("SSL_CERT_FILE"), str(ca))

            # 4. Windows/macOS'ta dokunmaz
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(ensure_ca_bundle(platform="win32", candidates=[str(ca)], ca_dir=str(base)))
                self.assertNotIn("SSL_CERT_FILE", os.environ)

    def test_real_executable_and_appended_candidate(self):
        from spectra.core import vfs
        with tempfile.TemporaryDirectory() as td:
            fake_bin = Path(td) / "ASCIIStudio"
            fake_bin.write_bytes(b"elf")
            with mock.patch.dict(os.environ, {"FW_EXE_PATH": str(fake_bin)}, clear=False):
                self.assertEqual(vfs.real_executable(), fake_bin.resolve())
                self.assertEqual(vfs.appended_candidate(), str(fake_bin))
            with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(vfs, "_is_compiled", return_value=True):
                cand = vfs.appended_candidate()
                self.assertIsNotNone(cand)
                self.assertTrue(Path(cand).is_file())

    def test_linux_webkit_enables_webrtc_media_stream_and_allows_permissions(self):
        from spectra.drivers.base import WindowConfig
        from spectra.drivers.linux_webkit import LinuxWebKitDriver
        drv = LinuxWebKitDriver.__new__(LinuxWebKitDriver)
        calls = []

        class _FakeWk:
            webkit_settings_set_enable_smooth_scrolling = staticmethod(lambda st, val: calls.append(("smooth_scrolling", st, val)))
            webkit_settings_set_default_font_size = staticmethod(lambda st, val: calls.append(("font_size", st, val)))

        drv.wk = _FakeWk()
        drv.cfg = WindowConfig(webview={
            "webrtc": True,
            "media_stream": True,
            "mediasource": True,
            "webaudio": True,
            "webgl": True,
            "autoplay": True,
            "clipboard": True,
            "permissions": "auto",
            "user_agent": "HyperArea/1.0",
            "webkit_settings": {
                "enable-smooth-scrolling": True,
                "default_font_size": 16,
            },
        })
        drv.wk_settings = lambda v: f"settings({v})"
        drv.wk_set_media_stream = lambda st, val: calls.append(("media_stream", st, val))
        drv.wk_set_webrtc = lambda st, val: calls.append(("webrtc", st, val))
        drv.wk_set_mediasource = lambda st, val: calls.append(("mediasource", st, val))
        drv.wk_set_webaudio = lambda st, val: calls.append(("webaudio", st, val))
        drv.wk_set_webgl = lambda st, val: calls.append(("webgl", st, val))
        drv.wk_set_autoplay_gesture = lambda st, val: calls.append(("gesture", st, val))
        drv.wk_set_clipboard = lambda st, val: calls.append(("clipboard", st, val))
        drv.wk_set_user_agent = lambda st, val: calls.append(("ua", st, val))
        drv.wk_set_dev = lambda st, val: calls.append(("dev", st, val))
        drv.wk_set_console = lambda st, val: calls.append(("console", st, val))
        drv.wk_perm_allow = lambda req: calls.append(("perm_allow", req))
        drv.wk_perm_deny = lambda req: calls.append(("perm_deny", req))

        drv._configure_view_settings("v1", devtools=False)
        self.assertIn(("media_stream", "settings(v1)", 1), calls)
        self.assertIn(("webrtc", "settings(v1)", 1), calls)
        self.assertIn(("mediasource", "settings(v1)", 1), calls)
        self.assertIn(("webaudio", "settings(v1)", 1), calls)
        self.assertIn(("webgl", "settings(v1)", 1), calls)
        self.assertIn(("gesture", "settings(v1)", 0), calls)
        self.assertIn(("clipboard", "settings(v1)", 1), calls)
        self.assertIn(("ua", "settings(v1)", b"HyperArea/1.0"), calls)
        self.assertIn(("smooth_scrolling", "settings(v1)", 1), calls)
        self.assertIn(("font_size", "settings(v1)", 16), calls)
        self.assertIn(("dev", "settings(v1)", 0), calls)

        # permissions: auto + webrtc=True → allow
        self.assertEqual(drv._on_permission("v1", "req42", None), 1)
        self.assertIn(("perm_allow", "req42"), calls)
        # permissions: deny → deny
        drv.cfg.webview["permissions"] = "deny"
        self.assertEqual(drv._on_permission("v1", "req43", None), 1)
        self.assertIn(("perm_deny", "req43"), calls)
        # permissions: auto + webrtc=False & media_stream=False → default (0)
        drv.cfg.webview.update({"permissions": "auto", "webrtc": False, "media_stream": False})
        self.assertEqual(drv._on_permission("v1", "req44", None), 0)
        self.assertEqual(drv._on_permission("v1", None, None), 0)

    def test_fw_entry_adds_backend_dir_for_sibling_imports(self):
        from spectra.cli import compiler
        src = Path(compiler.__file__).read_text(encoding="utf-8")
        self.assertIn("os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backend')", src)
        self.assertIn('build_env["PYTHONPATH"] = str(stage / "backend")', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class ExcludeAndConfigTests(unittest.TestCase):
    def test_unknown_key_reported_with_suggestion(self):
        from spectra.core.config import Config
        c = Config({"build": {"nuitka_flgs": ["x"], "extra_args": []}, "app": {"anything": 1}})
        self.assertEqual(c.unknown_keys(), [("build.nuitka_flgs", "build.nuitka_flags")])

    def test_nuitka_flags_key_is_accepted_and_nofollow_flags_are_collected(self):
        from spectra.cli.compiler import BuildContext, _excluded
        from spectra.core.config import Config
        c = Config({"build": {"nuitka_flags": ["--nofollow-import-to=yt_dlp"], "exclude_modules": ["foo"]}})
        ctx = BuildContext(Path("."), c, Path(".")); ctx.exclude_modules.append("bar")
        self.assertEqual(c.unknown_keys(), []); self.assertEqual(_excluded(c, ctx), ["foo", "bar", "yt_dlp"])
