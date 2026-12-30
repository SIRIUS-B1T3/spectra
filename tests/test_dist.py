import contextlib
import hashlib
import http.server
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spectra.cli import main as cli_main
from spectra.core import tools
from spectra.dist import devkit, feed, selfupdate


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_devkit_wheel(
    dest: Path,
    version: str,
    *,
    tool_name: str = "prism",
    tool_version: str | None = None,
    requires_spectra: str = ">=0.5.0,<0.7.0",
    proto_min: int = 1,
    proto_max: int = 1,
    extra_entries: dict[str, bytes] | None = None,
) -> bytes:
    manifest = {
        "name": tool_name,
        "version": tool_version or version,
        "package": "spectra_prism",
        "requires_spectra": requires_spectra,
        "probe_protocol": {"min": proto_min, "max": proto_max},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("spectra_prism/__init__.py", f"VERSION = {version!r}\ndef attach(app, profile=None): return 'attached'\n")
        zf.writestr("spectra_prism/tool.json", json.dumps(manifest))
        zf.writestr(f"spectra_devkit-{version}.dist-info/METADATA", f"Metadata-Version: 2.1\nName: spectra-devkit\nVersion: {version}\n")
        for k, v in (extra_entries or {}).items():
            zf.writestr(k, v)
    raw = buf.getvalue()
    dest.write_bytes(raw)
    return raw


def _make_core_wheel(dest: Path, version: str, *, meta_version: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("spectra/__init__.py", f"__version__ = {version!r}\n")
        zf.writestr(
            f"spectra-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: spectra\nVersion: {meta_version or version}\n",
        )
    raw = buf.getvalue()
    dest.write_bytes(raw)
    return raw


class _FakeGitHubServer:
    def __init__(self):
        self.routes: dict[str, bytes] = {}
        self.devkit_releases: list[dict] = []
        self.core_releases: list[dict] = []
        server_ref = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/repos/o/spectra-devkit/releases":
                    body = json.dumps(server_ref.devkit_releases).encode("utf-8")
                elif self.path == "/repos/o/spectra/releases":
                    body = json.dumps(server_ref.core_releases).encode("utf-8")
                elif self.path in server_ref.routes:
                    body = server_ref.routes[self.path]
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def add_asset(self, path: str, data: bytes) -> str:
        self.routes[path] = data
        return f"{self.url}{path}"

    def add_devkit_release(
        self,
        version: str,
        wheel_bytes: bytes,
        *,
        requires_spectra: str = ">=0.5.0,<0.7.0",
        proto_min: int = 1,
        proto_max: int = 1,
        prerelease: bool = False,
        include_sums: bool = True,
        corrupt_sum: bool = False,
        include_release_json: bool = True,
        vsix_bytes: bytes | None = None,
        tool_name: str = "prism",
    ) -> None:
        whl_name = f"spectra_devkit-{version}-py3-none-any.whl"
        assets = [
            {"name": whl_name, "browser_download_url": self.add_asset(f"/dl/{version}/{whl_name}", wheel_bytes)},
        ]
        sums_lines = [f"{('0' * 64) if corrupt_sum else _sha256(wheel_bytes)}  {whl_name}"]

        if include_release_json:
            rj = {
                "schema_version": 1,
                "name": "spectra-devkit",
                "version": version,
                "tools": [
                    {
                        "name": tool_name,
                        "version": version,
                        "package": "spectra_prism",
                        "requires_spectra": requires_spectra,
                        "probe_protocol": {"min": proto_min, "max": proto_max},
                    }
                ],
            }
            assets.append(
                {
                    "name": "release.json",
                    "browser_download_url": self.add_asset(f"/dl/{version}/release.json", json.dumps(rj).encode("utf-8")),
                }
            )

        if vsix_bytes is not None:
            vname = f"spectra-devkit-{version}.vsix"
            assets.append({"name": vname, "browser_download_url": self.add_asset(f"/dl/{version}/{vname}", vsix_bytes)})
            sums_lines.append(f"{_sha256(vsix_bytes)}  {vname}")

        if include_sums:
            assets.append(
                {
                    "name": "SHA256SUMS",
                    "browser_download_url": self.add_asset(
                        f"/dl/{version}/SHA256SUMS", ("\n".join(sums_lines) + "\n").encode("utf-8")
                    ),
                }
            )

        self.devkit_releases.append(
            {"tag_name": f"v{version}", "draft": False, "prerelease": prerelease, "assets": assets}
        )

    def add_core_release(self, version: str, wheel_bytes: bytes, *, include_sums: bool = True) -> None:
        whl_name = f"spectra-{version}-py3-none-any.whl"
        assets = [
            {"name": whl_name, "browser_download_url": self.add_asset(f"/core/{version}/{whl_name}", wheel_bytes)},
        ]
        if include_sums:
            sums = f"{_sha256(wheel_bytes)}  {whl_name}\n".encode("utf-8")
            assets.append({"name": "SHA256SUMS", "browser_download_url": self.add_asset(f"/core/{version}/SHA256SUMS", sums)})
        self.core_releases.append(
            {"tag_name": f"v{version}", "draft": False, "prerelease": False, "assets": assets}
        )

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class DistInstallerTests(unittest.TestCase):
    def setUp(self):
        self._orig_env = {
            k: os.environ.get(k)
            for k in ("SPECTRA_HOME", "SPECTRA_FEED_DEVKIT", "SPECTRA_FEED_CORE", "SPECTRA_TOOL_PRISM")
        }
        self._orig_path = list(sys.path)
        self._orig_mods = set(sys.modules.keys())
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.srv = _FakeGitHubServer()
        self.addCleanup(self.srv.close)
        os.environ["SPECTRA_HOME"] = str(self.home)
        os.environ["SPECTRA_FEED_DEVKIT"] = f"{self.srv.url}/repos/o/spectra-devkit/releases"
        os.environ["SPECTRA_FEED_CORE"] = f"{self.srv.url}/repos/o/spectra/releases"
        os.environ.pop("SPECTRA_TOOL_PRISM", None)
        for k in list(sys.modules.keys()):
            if k == "spectra_prism" or k.startswith("spectra_prism."):
                sys.modules.pop(k, None)

    def tearDown(self):
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for k in list(sys.modules.keys()):
            if k not in self._orig_mods:
                sys.modules.pop(k, None)
        sys.path[:] = self._orig_path
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_choose_picks_newest_compatible_not_newest_incompatible(self):
        w2 = _make_devkit_wheel(self.tmp / "w2.whl", "0.2.0", requires_spectra=">=0.9.0")
        w1 = _make_devkit_wheel(self.tmp / "w1.whl", "0.1.0", requires_spectra=">=0.5.0,<0.7.0")
        self.srv.add_devkit_release("0.2.0", w2, requires_spectra=">=0.9.0")
        self.srv.add_devkit_release("0.1.0", w1, requires_spectra=">=0.5.0,<0.7.0")

        res = devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(res["version"], "0.1.0")

    def test_02_all_incompatible_gives_clear_error_and_nothing_installed(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.2.0", requires_spectra=">=0.9.0")
        self.srv.add_devkit_release("0.2.0", w, requires_spectra=">=0.9.0")
        with self.assertRaises(devkit.DevkitError) as cm:
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertIn("0.2.0", str(cm.exception))
        self.assertFalse((self.home / "tools").exists())

    def test_03_missing_sha256sums_refuses_install(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0")
        self.srv.add_devkit_release("0.1.0", w, include_sums=False)
        with self.assertRaises(devkit.DevkitError):
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse((self.home / "tools").exists())

    def test_04_hash_mismatch_refuses_install(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0")
        self.srv.add_devkit_release("0.1.0", w, corrupt_sum=True)
        with self.assertRaises(feed.FeedError):
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse((self.home / "tools").exists())

    def test_05_wrong_tool_json_version_refuses_install(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0", tool_version="9.9.9")
        self.srv.add_devkit_release("0.1.0", w)
        with self.assertRaises(devkit.DevkitError):
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse((self.home / "tools").exists())

    def test_06_zip_slip_wheel_refuses_install(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0", extra_entries={"../evil.txt": b"boom"})
        self.srv.add_devkit_release("0.1.0", w)
        with self.assertRaises(feed.FeedError):
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse((self.home / "tools" / "prism" / "current").exists())

    def test_07_wrong_tool_name_refuses_install(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0", tool_name="eviltool")
        self.srv.add_devkit_release("0.1.0", w, tool_name="prism")
        with self.assertRaises(devkit.DevkitError):
            devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse((self.home / "tools").exists())

    def test_08_beta_channel_selects_prerelease(self):
        w1 = _make_devkit_wheel(self.tmp / "w1.whl", "0.1.0")
        wb = _make_devkit_wheel(self.tmp / "wb.whl", "0.2.0-beta.1")
        self.srv.add_devkit_release("0.1.0", w1)
        self.srv.add_devkit_release("0.2.0-beta.1", wb, prerelease=True)

        r_stable = devkit.install(channel="stable", home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(r_stable["version"], "0.1.0")
        r_beta = devkit.install(channel="beta", home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(r_beta["version"], "0.2.0-beta.1")

    def test_09_from_file_requires_sums_and_installs(self):
        local_dir = self.tmp / "local_whl"
        local_dir.mkdir()
        whl = local_dir / "spectra_devkit-0.1.0-py3-none-any.whl"
        raw = _make_devkit_wheel(whl, "0.1.0")
        with self.assertRaises(devkit.DevkitError):
            devkit.install(from_file=whl, home=self.home, spectra_version="0.5.0", protocol=1)

        (local_dir / "SHA256SUMS").write_text(f"{_sha256(raw)}  {whl.name}\n", encoding="utf-8")
        res = devkit.install(from_file=whl, home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(res["version"], "0.1.0")

    def test_10_installed_devkit_loads_via_tools_locator(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0")
        self.srv.add_devkit_release("0.1.0", w)
        res = devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)

        root = tools.resolve_tool_root("prism", home=self.home)
        self.assertEqual(root, Path(res["path"]).resolve())
        mod = tools.load("prism", home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(mod.VERSION, "0.1.0")
        self.assertEqual(mod.attach(None), "attached")

    def test_11_update_flow_and_pruning_keeps_two_versions(self):
        for v in ("0.1.0", "0.1.1", "0.1.2"):
            w = _make_devkit_wheel(self.tmp / f"w_{v}.whl", v)
            self.srv.add_devkit_release(v, w)

        devkit.install(version="0.1.0", home=self.home, spectra_version="0.5.0", protocol=1)
        devkit.install(version="0.1.1", home=self.home, spectra_version="0.5.0", protocol=1)
        upd = devkit.update(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertTrue(upd["updated"])
        self.assertEqual(upd["version"], "0.1.2")

        st = devkit.status(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(st["installed"], ["0.1.2", "0.1.1"])

        # Zaten güncelse tekrar kurmaz
        upd2 = devkit.update(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertFalse(upd2["updated"])

    def test_12_link_unlink_remove_and_status(self):
        dev_src = self.tmp / "dev_src"
        (dev_src / "spectra_prism").mkdir(parents=True)
        (dev_src / "spectra_prism" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
        (dev_src / "spectra_prism" / "tool.json").write_text(
            json.dumps(
                {
                    "name": "prism",
                    "version": "0.1.0",
                    "package": "spectra_prism",
                    "requires_spectra": ">=0.5.0,<0.7.0",
                    "probe_protocol": {"min": 1, "max": 1},
                }
            ),
            encoding="utf-8",
        )
        devkit.link(dev_src, home=self.home)
        st = devkit.status(home=self.home, spectra_version="0.5.0", protocol=1)
        self.assertEqual(st["link"], str(dev_src.resolve()))
        self.assertTrue(st["compat"]["ok"])

        self.assertTrue(devkit.unlink(home=self.home))
        self.assertIsNone(devkit.status(home=self.home)["link"])
        self.assertTrue(devkit.remove(home=self.home))

    def test_13_vsix_install_calls_runner_and_skips_when_code_absent(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0")
        self.srv.add_devkit_release("0.1.0", w, vsix_bytes=b"PK\x03\x04fakevsix")
        calls: list = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))

        with mock.patch("shutil.which", return_value="/usr/bin/code"):
            res = devkit.install(home=self.home, vsix=True, run=fake_run, spectra_version="0.5.0", protocol=1)
        self.assertTrue(res["vsix_installed"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][0], "/usr/bin/code")
        self.assertIn("--install-extension", calls[0][0])

        with mock.patch("shutil.which", return_value=None):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res2 = devkit.install(home=self.home, vsix=True, run=fake_run, spectra_version="0.5.0", protocol=1)
        self.assertFalse(res2["vsix_installed"])
        self.assertIn("atlandı", buf.getvalue())

    def test_14_selfupdate_check(self):
        cw = _make_core_wheel(self.tmp / "c.whl", "0.6.0")
        self.srv.add_core_release("0.6.0", cw)
        res = selfupdate.check(home=self.home, current_version="0.5.0")
        self.assertEqual(res, {"current": "0.5.0", "latest": "0.6.0", "update_available": True, "notes": "", "release_url": ""})

    def test_15_selfupdate_refuses_source_checkout_without_force(self):
        self.assertTrue(selfupdate.is_source_checkout())
        with self.assertRaises(selfupdate.SelfUpdateError):
            selfupdate.update(home=self.home, force=False)

    def test_16_selfupdate_rejects_metadata_version_mismatch(self):
        cw = _make_core_wheel(self.tmp / "c.whl", "0.6.0", meta_version="0.5.9")
        self.srv.add_core_release("0.6.0", cw)
        with self.assertRaises(selfupdate.SelfUpdateError):
            selfupdate.update(home=self.home, force=True, current_version="0.5.0", run=lambda *a, **kw: None)

    def test_17_selfupdate_success_calls_pip_and_warns_if_devkit_incompatible(self):
        # Önce 0.5.0 ile uyumlu ama 0.9.0 ile uyumsuz DevKit kur
        dw = _make_devkit_wheel(self.tmp / "dw.whl", "0.1.0", requires_spectra=">=0.5.0,<0.7.0")
        self.srv.add_devkit_release("0.1.0", dw, requires_spectra=">=0.5.0,<0.7.0")
        devkit.install(home=self.home, spectra_version="0.5.0", protocol=1)

        cw = _make_core_wheel(self.tmp / "c9.whl", "0.9.0")
        self.srv.add_core_release("0.9.0", cw)
        calls: list = []

        def fake_run(argv, **kw):
            calls.append((argv, kw))

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = selfupdate.update(home=self.home, force=True, current_version="0.5.0", run=fake_run, platform="linux")
        self.assertTrue(res["updated"])
        self.assertEqual(res["version"], "0.9.0")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][:6], [sys.executable, "-m", "pip", "install", "--upgrade", "--no-deps"])
        self.assertIsNotNone(res["devkit_warning"])
        self.assertIn("spectra devkit update", res["devkit_warning"])

    def test_18_cli_devkit_install_and_status_clean_output(self):
        w = _make_devkit_wheel(self.tmp / "w.whl", "0.1.0")
        self.srv.add_devkit_release("0.1.0", w)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli_main.main(["devkit", "install"])
        self.assertIn("0.1.0", buf.getvalue())

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            cli_main.main(["devkit", "status"])
        self.assertIn("0.1.0", buf2.getvalue())
        self.assertTrue("uyumlu" in buf2.getvalue() or "compatible" in buf2.getvalue())

    def test_19_cli_errors_exit_cleanly_without_traceback(self):
        os.environ.pop("SPECTRA_FEED_DEVKIT", None)
        os.environ.pop("SPECTRA_OWNER", None)
        with self.assertRaises(SystemExit) as cm:
            cli_main.main(["devkit", "install"])
        self.assertIn("[devkit]", str(cm.exception))

    def test_20_win32_selfupdate_runs_synchronously_and_syncs_bin_exe(self):
        venv_dir = self.tmp / "venv" / "Scripts"
        bin_dir = self.tmp / "home" / "bin"
        venv_dir.mkdir(parents=True)
        bin_dir.mkdir(parents=True)
        venv_exe = venv_dir / "spectra.exe"
        bin_exe = bin_dir / "spectra.exe"
        venv_exe.write_bytes(b"new-spectra-0.5.2")
        bin_exe.write_bytes(b"old-spectra-0.5.0")

        synced = selfupdate._win32_sync_bin_exe(venv_exe, bin_exe)
        self.assertTrue(synced)
        self.assertEqual(bin_exe.read_bytes(), b"new-spectra-0.5.2")
        self.assertEqual((bin_dir / "spectra.exe.old").read_bytes(), b"old-spectra-0.5.0")

        # platform="win32" çağrısı Popen değil senkron runner kullanmalı ve wheel mevcutken çalışmalı
        cw = _make_core_wheel(self.tmp / "c52.whl", "0.5.2")
        self.srv.add_core_release("0.5.2", cw)
        seen_exists: list[bool] = []

        def fake_run(argv, **kw):
            seen_exists.append(Path(argv[-1]).is_file())

        res = selfupdate.update(home=self.home, force=True, current_version="0.5.0", run=fake_run, platform="win32")
        self.assertTrue(res["updated"])
        self.assertEqual(seen_exists, [True])

    def test_21_i18n_and_cli_did_you_mean(self):
        from spectra.core import i18n
        with mock.patch.dict(os.environ, {"SPECTRA_LANG": "tr"}):
            self.assertEqual(i18n.detect_lang(), "tr")
            self.assertIn("bunu mu demek istediniz?", i18n.suggest("updte", ["check", "update"], prefix="spectra self "))
        with mock.patch.dict(os.environ, {"SPECTRA_LANG": "en"}):
            self.assertEqual(i18n.detect_lang(), "en")
            self.assertIn("did you mean 'spectra self update'?", i18n.suggest("updte", ["check", "update"], prefix="spectra self "))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    cli_main.main(["self", "updte"])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("did you mean 'spectra self update'?", err.getvalue())

    def test_22_cli_grouped_help_in_tr_and_en(self):
        with mock.patch.dict(os.environ, {"SPECTRA_LANG": "tr"}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main.main([])
            txt = out.getvalue()
            self.assertIn("Proje:", txt)
            self.assertIn("Modüller:", txt)
            self.assertIn("Araçlar:", txt)
            self.assertIn("Güncelleme:", txt)
            self.assertNotIn("{new,dev,prism", txt)
        with mock.patch.dict(os.environ, {"SPECTRA_LANG": "en"}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main.main([])
            txt = out.getvalue()
            self.assertIn("Project:", txt)
            self.assertIn("Modules:", txt)
            self.assertIn("Tools:", txt)
            self.assertIn("Update:", txt)

    def test_23_unified_update_check_prints_notes_and_link(self):
        fake_res = {
            "current": "0.6.6",
            "latest": "0.6.7",
            "update_available": True,
            "notes": "- Birlesik spectra update komutu",
            "release_url": "https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.7",
        }
        with mock.patch.dict(os.environ, {"SPECTRA_LANG": "tr"}), \
             mock.patch("spectra.dist.selfupdate.check", return_value=fake_res), \
             mock.patch("spectra.dist.devkit.status", return_value={"current": None, "link": None, "current_version": None, "compat": {"ok": True}}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main.main(["update", "--check"])
            txt = out.getvalue()
            self.assertIn("0.6.6 -> 0.6.7", txt)
            self.assertIn("Birlesik spectra update komutu", txt)
            self.assertIn("https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.7", txt)

    def test_24_release_notes_and_html_url_parsed(self):
        rels = feed.parse_releases([{
            "tag_name": "v0.6.8",
            "draft": False,
            "prerelease": False,
            "body": "- Masaustu odagina donuldu",
            "html_url": "https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.8",
            "assets": [],
        }])
        self.assertEqual(len(rels), 1)
        self.assertIn("Masaustu odagina donuldu", rels[0].notes)
        self.assertEqual(rels[0].html_url, "https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.8")


if __name__ == "__main__":
    unittest.main()
