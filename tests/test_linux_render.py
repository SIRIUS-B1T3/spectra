"""Linux render düzeltmeleri: GPU politikası kararları + sabit (değişmeyen) bölgelerin gerçekten çizildiği (piksel kontrolü).
Not: Xvfb yazılım render yoludur; gerçek NVIDIA/Wayland arızası burada yeniden üretilemez — bu test regresyon bekçisidir."""
import json, os, shutil, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux")
class GpuPolicyTests(unittest.TestCase):
    def _run(self, mode, nvidia, preset=None, version=None):
        from spectra.drivers.linux_webkit import LinuxWebKitDriver
        from spectra.drivers.base import WindowConfig
        d = LinuxWebKitDriver.__new__(LinuxWebKitDriver); d.cfg = WindowConfig(linux_gpu=mode)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WEBKIT_DISABLE", "FW_LINUX_GPU"))}; env.update(preset or {})
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("os.path.exists", lambda p: nvidia if p == "/proc/driver/nvidia/version" else os.path.lexists(p)):
            m = d._apply_gpu_policy(version)
            return m, os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER"), os.environ.get("WEBKIT_DISABLE_COMPOSITING_MODE")

    def test_decision_table(self):
        self.assertEqual(self._run("auto", False), ("native", None, None))
        self.assertEqual(self._run("auto", True), ("software", "1", "1"))          # NVIDIA: DMABuf + kompozisyon kapalı → kısmi çizim yok
        self.assertEqual(self._run("compat", True), ("compat", "1", None))
        self.assertEqual(self._run("native", True), ("native", None, None))
        self.assertEqual(self._run("software", False), ("software", "1", "1"))

    def test_auto_is_version_aware_on_nvidia(self):
        self.assertEqual(self._run("auto", True, version=(2, 52))[0], "software")          # eski WebKitGTK: kısmi çizim/GBM riski
        self.assertEqual(self._run("auto", True, version=(2, 54)), ("native", None, None)) # 2.54+: KDE'de native sorunsuz raporlandı
        self.assertEqual(self._run("auto", True, version=(3, 0))[0], "native")
        self.assertEqual(self._run("compat", True, version=(2, 54))[0], "compat")          # açık seçim her zaman önceliklidir

    def test_user_env_wins_and_override_var(self):
        self.assertEqual(self._run("compat", False, {"WEBKIT_DISABLE_DMABUF_RENDERER": "0"})[1], "0")
        self.assertEqual(self._run("auto", True, {"FW_LINUX_GPU": "native"}), ("native", None, None))


CASE = '''
import os, subprocess, sys, threading, time
sys.path.insert(0, {root!r})
from spectra import App
app = App()
def shot():
    time.sleep(5); subprocess.run(["scrot", "-o", sys.argv[1]]); app.quit()
threading.Thread(target=shot, daemon=True).start()
app.run()
'''
PAGE = '''<!doctype html><html><head><style>
html,body{margin:0;height:100%;background:transparent}
.shell{position:relative;height:100%;background:#1b1d27;border-radius:16px;overflow:hidden}
.b{position:absolute;width:100px;height:100px} #a{left:20px;top:20px;background:#f00} #c{right:20px;bottom:20px;background:#0f0}
#d{left:250px;top:150px;width:60px;height:60px;background:#00f}
</style></head><body><div class="shell"><div id="a" class="b"></div><div id="c" class="b"></div><div id="d" class="b"></div></div>
<script>let i=0;setInterval(()=>{document.getElementById('d').style.background=(i++%2)?'#00f':'#ff0'},250)</script></body></html>'''


def _have_tools():
    try: import PIL  # noqa
    except ImportError: return False
    return all(shutil.which(x) for x in ("xvfb-run", "xcompmgr", "scrot", "xsetroot"))


@unittest.skipUnless(sys.platform.startswith("linux") and _have_tools(), "xvfb-run/xcompmgr/scrot/xsetroot/Pillow gerekli")
class StaticRegionsRenderTests(unittest.TestCase):
    CASES = [("native", "0"), ("compat", "0"), ("software", "0"), ("software", "1")]     # (gpu modu, zemin temizleme)

    def test_static_blocks_visible_in_every_gpu_mode(self):
        from PIL import Image
        tmp = Path(tempfile.mkdtemp())
        for d in ("backend", "frontend", "resources"): (tmp / d).mkdir()
        (tmp / "frontend/index.html").write_text(PAGE)
        (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.render", "name": "R"},
                                                                "window": {"decorations": False, "transparent": True, "width": 600, "height": 400}}))
        (tmp / "backend/main.py").write_text(CASE.format(root=str(ROOT)))
        lines = ["xsetroot -solid '#808080'", "xcompmgr >/dev/null 2>&1 &", "sleep 1"]
        for i, (gpu, clr) in enumerate(self.CASES):
            lines.append(f"FW_LINUX_GPU={gpu} FW_LINUX_DRAW_CLEAR={clr} python3 {tmp}/backend/main.py {tmp}/case{i}.png >/dev/null 2>&1")
        (tmp / "run.sh").write_text("\n".join(lines) + "\n")
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev"}
        subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 900x600x24", "sh", str(tmp / "run.sh")], env=env, capture_output=True, timeout=240)
        want = {"kırmızı": ((150 + 70, 100 + 70), (255, 0, 0)), "yeşil": ((150 + 530, 100 + 330), (0, 255, 0)), "zemin": ((150 + 300, 100 + 330), (27, 29, 39))}
        for i, (gpu, clr) in enumerate(self.CASES):
            png = tmp / f"case{i}.png"; self.assertTrue(png.exists(), f"ekran görüntüsü yok: {gpu}/{clr}")
            im = Image.open(png).convert("RGB")
            for name, (xy, rgb) in want.items():
                got = im.getpixel(xy)
                self.assertTrue(all(abs(a - b) < 12 for a, b in zip(got, rgb)), f"gpu={gpu} clear={clr}: sabit '{name}' alanı boş/yanlış {got}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
