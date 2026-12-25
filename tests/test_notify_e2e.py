"""Gerçek D-Bus bildirimi (dunst) + tıklama sinyali. dunst/dbus-run-session/gdbus/xvfb-run yoksa atlanır."""
import json, os, shutil, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NEED = ("xvfb-run", "dunst", "dbus-run-session", "gdbus")

APP = '''
import json, subprocess, threading, time
from spectra import App
app = App()

@app.on("notification-click")
def click(p):
    print("CLICK=" + json.dumps(p), flush=True)
    app.quit()

@app.on("ready")
def ready(_):
    def go():
        time.sleep(0.5)
        app.notify("Başlık ' \\" \\\\ ü", "satır1\\nsatır2", tag="t", data={"k": 1})
        time.sleep(0.6)
        subprocess.run(["gdbus", "emit", "--session", "--object-path", "/org/freedesktop/Notifications",
                        "--signal", "org.freedesktop.Notifications.ActionInvoked", f"uint32 {app._tag_ids['t']}", "default"])
    threading.Thread(target=go, daemon=True).start()

app.run()
'''

RUN = '''dunst >/dev/null 2>&1 &
sleep 1.5
timeout 30 python3 backend/main.py 2>&1
dunstctl close-all
dunstctl history | python3 -c "import sys,json; [print('HIST=' + x['summary']['data'] + '|' + x['body']['data'] + '|' + x['appname']['data']) for x in json.load(sys.stdin)['data'][0]]"
'''


@unittest.skipUnless(all(shutil.which(x) for x in NEED) and sys.platform.startswith("linux"), "dunst/dbus/gdbus/xvfb gerekli")
class LinuxNotificationE2E(unittest.TestCase):
    def test_real_dbus_notification_and_click(self):
        tmp = Path(tempfile.mkdtemp())
        for d in ("backend", "frontend", "resources"): (tmp / d).mkdir()
        (tmp / "frontend/index.html").write_text("<html></html>")
        (tmp / "spectra.config.json").write_text('{"app":{"id":"t.dbus","name":"DbusApp"},"tray":{"enabled":true,"close_to_tray":true}}')
        (tmp / "backend/main.py").write_text(APP); (tmp / "run.sh").write_text(RUN)
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev", "FW_TRAY_FORCE": "1"}
        r = subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", "sh", str(tmp / "run.sh")], cwd=tmp, env=env,
                           capture_output=True, text=True, timeout=90)
        line = [l for l in r.stdout.splitlines() if l.startswith("CLICK=")]
        self.assertTrue(line, r.stdout + r.stderr)
        click = json.loads(line[0][6:]); self.assertEqual((click["tag"], click["data"]), ("t", {"k": 1}))
        hist = [l for l in r.stdout.splitlines() if l.startswith("HIST=")]
        joined = "\n".join(r.stdout.splitlines())
        self.assertIn("HIST=Başlık ' \" \\ ü|satır1", joined)          # tırnak/ters bölü/unicode bozulmadı
        self.assertIn("|DbusApp", joined)


if __name__ == "__main__":
    unittest.main()
