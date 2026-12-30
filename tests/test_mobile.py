"""Mobil sürücü (Android/iOS loopback HTTP + SSE) ve Android proje iskeleti testleri."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spectra.cli.mobile import init_android, mobile_doctor, sync_android
from spectra.core.app import App


class MobileDriverAndScaffoldTests(unittest.TestCase):
    def test_01_mobile_driver_serves_app_res_and_token_protected_rpc(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "frontend").mkdir()
            (root / "frontend" / "index.html").write_text("<html><head><title>Mob</title></head><body>Hi</body></html>", encoding="utf-8")
            (root / "resources").mkdir()
            (root / "resources" / "hello.txt").write_text("merhaba mobil", encoding="utf-8")
            (root / "spectra.config.json").write_text(json.dumps({"app": {"id": "com.test.mob", "name": "MobApp"}}), encoding="utf-8")

            app = App(root=root)

            @app.bind
            def ping(x: int) -> int:
                return x + 1

            t = threading.Thread(target=lambda: app.run(driver="android"), daemon=True)
            t.start()
            deadline = time.time() + 5.0
            while time.time() < deadline and (app.driver is None or not getattr(app.driver, "entry_url", "")):
                time.sleep(0.02)
            self.assertIsNotNone(app.driver)
            base = f"http://127.0.0.1:{app.driver._port}"

            try:
                # 1. HTML + __SPECTRA_MOBILE__ enjeksiyonu
                html = urllib.request.urlopen(f"{base}/app/index.html", timeout=5).read().decode("utf-8")
                self.assertIn("window.__SPECTRA_MOBILE__", html)
                self.assertIn("window.__FW_CONFIG__", html)

                # 2. res:// servisi
                res_txt = urllib.request.urlopen(f"{base}/res/hello.txt", timeout=5).read().decode("utf-8")
                self.assertEqual(res_txt, "merhaba mobil")

                # 3. Token'sız RPC reddedilmeli (403)
                req_bad = urllib.request.Request(f"{base}/_fw/rpc", data=b"{}", method="POST")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req_bad, timeout=5)
                self.assertEqual(cm.exception.code, 403)

                # 4. Geçerli token ile RPC kabul edilmeli (202)
                payload = json.dumps({"_fw": app.token, "jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": 41}}).encode()
                req_ok = urllib.request.Request(
                    f"{base}/_fw/rpc",
                    data=payload,
                    headers={"Content-Type": "application/json", "X-FW-Token": app.driver._bridge_token},
                    method="POST",
                )
                with urllib.request.urlopen(req_ok, timeout=5) as resp:
                    self.assertEqual(resp.status, 202)

                # 5. Health endpoint
                h = json.loads(urllib.request.urlopen(f"{base}/_fw/health", timeout=5).read().decode("utf-8"))
                self.assertTrue(h["ok"])
                self.assertEqual(h["platform"], "android")
            finally:
                app.quit()
                t.join(timeout=3.0)

    def test_02_android_init_and_sync_generates_valid_gradle_project(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "backend").mkdir()
            (root / "backend" / "main.py").write_text("from spectra import App\napp = App()\n", encoding="utf-8")
            (root / "frontend").mkdir()
            (root / "frontend" / "index.html").write_text("<h1>Hello Android</h1>", encoding="utf-8")
            (root / "spectra.config.json").write_text(json.dumps({"app": {"id": "com.sirius.demo", "name": "DemoApp", "version": "1.0.0"}}), encoding="utf-8")

            out = init_android(root)
            self.assertTrue((out / "settings.gradle.kts").is_file())
            self.assertTrue((out / "app" / "build.gradle.kts").is_file())
            self.assertTrue((out / "app" / "src" / "main" / "AndroidManifest.xml").is_file())
            self.assertTrue((out / "app" / "src" / "main" / "res" / "xml" / "network_security_config.xml").is_file())
            self.assertTrue((out / "app" / "src" / "main" / "java" / "com" / "sirius" / "demo" / "MainActivity.kt").is_file())

            info = sync_android(root)
            self.assertGreater(info["bundle_bytes"], 100)
            self.assertTrue((out / "app" / "src" / "main" / "python" / "app_bundle.zip").is_file())
            self.assertTrue((out / "app" / "src" / "main" / "python" / "backend" / "main.py").is_file())
            self.assertTrue((out / "app" / "src" / "main" / "python" / "spectra" / "__init__.py").is_file())
            self.assertIn("java", mobile_doctor())

            # dev_url ile hot-reload yapılandırması yazılıp normal sync ile temizlenmeli
            sync_android(root, dev_url="http://127.0.0.1:5173")
            dev_cfg = out / "app" / "src" / "main" / "python" / "spectra_android_dev.json"
            self.assertTrue(dev_cfg.is_file())
            self.assertEqual(json.loads(dev_cfg.read_text(encoding="utf-8"))["dev_url"], "http://127.0.0.1:5173")
            sync_android(root)
            self.assertFalse(dev_cfg.exists())

    def test_03_run_android_sets_adb_reverse_installs_and_launches(self):
        from unittest import mock
        from spectra.cli import mobile as mob
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "spectra.config.json").write_text(json.dumps({"app": {"id": "com.sirius.demo", "name": "DemoApp"}}), encoding="utf-8")
            apk = root / "mobile" / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
            apk.parent.mkdir(parents=True, exist_ok=True)
            apk.write_bytes(b"PK")

            cmds = []
            def fake_run(cmd, **kw):
                cmds.append(cmd)
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(mob, "mobile_doctor", return_value={"adb": "/usr/bin/adb"}), \
                 mock.patch.object(mob, "_adb_devices", return_value=["emulator-5554"]), \
                 mock.patch.object(mob, "build_android", return_value=0), \
                 mock.patch.object(mob.subprocess, "run", side_effect=fake_run):
                rc = mob.run_android(root, dev_url="http://127.0.0.1:5173")

            self.assertEqual(rc, 0)
            self.assertEqual(cmds[0], ["/usr/bin/adb", "-s", "emulator-5554", "reverse", "tcp:5173", "tcp:5173"])
            self.assertEqual(cmds[1], ["/usr/bin/adb", "-s", "emulator-5554", "install", "-r", str(apk)])
            self.assertEqual(cmds[2], ["/usr/bin/adb", "-s", "emulator-5554", "shell", "am", "start", "-n", "com.sirius.demo/.MainActivity"])

    def test_04_release_notes_and_html_url_parsed(self):
        from spectra.dist import feed
        rels = feed.parse_releases([{
            "tag_name": "v0.6.6",
            "draft": False,
            "prerelease": False,
            "body": "- Yeni ozellik\n- Hata duzeltmesi",
            "html_url": "https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.6",
            "assets": [],
        }])
        self.assertEqual(len(rels), 1)
        self.assertIn("Yeni ozellik", rels[0].notes)
        self.assertEqual(rels[0].html_url, "https://github.com/SIRIUS-B1T3/spectra/releases/tag/v0.6.6")


if __name__ == "__main__":
    unittest.main(verbosity=2)
