"""0 MB WebView yerel alert/confirm diyalogları ve paylaşılan WebView çoklu pencere testleri."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spectra.core.app import App
from spectra.modules.system import dialogs


class NativeMessageBoxTests(unittest.TestCase):
    def test_invalid_kind_rejected(self):
        with self.assertRaises(ValueError):
            dialogs.alert("Başlık", "Mesaj", kind="invalid")

    def test_linux_kdialog_alert_and_confirm(self):
        calls: list[list[str]] = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0 if cmd[0] == "kdialog" else 1)

        with mock.patch.object(dialogs, "_sys", return_value="Linux"), \
             mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"}), \
             mock.patch("shutil.which", side_effect=lambda x: "/usr/bin/kdialog" if x == "kdialog" else None), \
             mock.patch("subprocess.run", side_effect=fake_run):
            self.assertTrue(dialogs.alert("Bilgi", "Kaydedildi", kind="info"))
            self.assertTrue(dialogs.confirm("Onay", "Silinsin mi?", kind="warn"))

        self.assertEqual(calls[0], ["kdialog", "--title", "Bilgi", "--msgbox", "Kaydedildi"])
        self.assertEqual(calls[1], ["kdialog", "--title", "Onay", "--yesno", "Silinsin mi?"])

    def test_linux_zenity_confirm_cancel_returns_false(self):
        with mock.patch.object(dialogs, "_sys", return_value="Linux"), \
             mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}), \
             mock.patch("shutil.which", side_effect=lambda x: "/usr/bin/zenity" if x == "zenity" else None), \
             mock.patch("subprocess.run", return_value=mock.Mock(returncode=1)) as mrun:
            self.assertFalse(dialogs.confirm("Onay", "Emin misiniz?"))
            self.assertIn("--question", mrun.call_args[0][0])


class MultiWindowTests(unittest.TestCase):
    def test_open_list_emit_targeted_broadcast_and_close(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "frontend").mkdir()
            (root / "frontend" / "index.html").write_text("<h1>main</h1>", encoding="utf-8")
            (root / "spectra.config.json").write_text(json.dumps({"app": {"id": "com.test.mw", "name": "MW"}}), encoding="utf-8")

            app = App(root=root)
            started = threading.Event()
            t = threading.Thread(target=lambda: app.run(driver="headless"), daemon=True)
            t.start()
            deadline = time.time() + 5.0
            while time.time() < deadline and app.driver is None:
                time.sleep(0.01)
            self.assertIsNotNone(app.driver)
            app._cmd_ready("app://localhost/index.html")
            started.set()

            try:
                self.assertEqual(app.list_windows(), ["main"])
                self.assertTrue(app.open_window("preview", "preview.html", title="Önizleme", width=640, height=480))
                self.assertEqual(app.list_windows(), ["main", "preview"])
                self.assertTrue(app.focus_window("preview"))

                # Broadcast emit -> hem main hem preview almalı
                app.emit("tick", {"n": 1})
                self.assertTrue(any('"tick"' in m for m in app.driver.sent))
                self.assertTrue(any('"tick"' in m for m in app.driver._extra["preview"]["sent"]))

                # Hedefli emit -> yalnızca preview almalı
                before_main = len(app.driver.sent)
                app.emit("only-preview", {"ok": True}, window="preview")
                self.assertEqual(len(app.driver.sent), before_main)
                self.assertTrue(any('"only-preview"' in m for m in app.driver._extra["preview"]["sent"]))

                # Kapatma
                self.assertTrue(app.close_window("preview"))
                self.assertEqual(app.list_windows(), ["main"])
            finally:
                app.quit()
                t.join(timeout=3.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
