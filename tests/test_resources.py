import json, os, shutil, subprocess, sys, tempfile, textwrap, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FW_DRIVER", "headless")

from spectra.core.config import Config, resource_entries
from spectra.core.resource_watcher import generate, scan_paths
from spectra.core.vfs import VFS, build_pak, open_appended, pack

BIG = os.urandom(3 * 1024 * 1024)


def make_project(tmp: Path) -> Path:
    for d in ("backend", "frontend", "resources/core", "resources/app_data", "resources/media", "resources/user_cfg"): (tmp / d).mkdir(parents=True)
    (tmp / "frontend/index.html").write_text("<html>ui</html>")
    (tmp / "resources/core/ui.txt").write_text("embedded-ok")
    (tmp / "resources/app_data/theme.json").write_text('{"t":1}')
    (tmp / "resources/media/big.bin").write_bytes(BIG)
    (tmp / "resources/media/sub").mkdir(); (tmp / "resources/media/sub/a.txt").write_text("nested")
    (tmp / "resources/user_cfg/settings.json").write_text('{"default":true}')
    (tmp / "backend/main.py").write_text("from spectra import App\napp = App()\n")
    (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.res", "name": "R"}, "resources": [
        {"dir": "resources/core", "mode": "embedded", "alias": "res"},
        {"dir": "resources/app_data", "mode": "copy", "alias": "data"},
        {"dir": "resources/media", "mode": "package", "alias": "bundle", "codegen": False},
        {"dir": "resources/user_cfg", "mode": "copy", "alias": "usercfg", "target": "user"}]}))
    return tmp


class ConfigTests(unittest.TestCase):
    def test_entries(self):
        e = resource_entries(Config())                                  # eski biçim: tek gömülü dizin
        self.assertEqual([(x["alias"], x["prefix"], x["mode"]) for x in e], [("res", "", "embedded")])
        e = resource_entries(Config({"resources": [{"dir": "a/b", "mode": "package"}, {"dir": "c"}]}))
        self.assertEqual([(x["alias"], x["prefix"]) for x in e], [("b", "b"), ("res", "")])
        for bad in ({"mode": "zip"}, {"alias": "a b"}, {"target": "x"}):
            with self.assertRaises(ValueError): resource_entries(Config({"resources": [bad]}))
        with self.assertRaises(ValueError): resource_entries(Config({"resources": [{"alias": "x"}, {"alias": "x"}]}))


class CodegenTests(unittest.TestCase):
    def test_alias_prefix_and_optout(self):
        d = Path(tempfile.mkdtemp()); (d / "core").mkdir(); (d / "media").mkdir()
        (d / "core/logo.png").write_text("x"); (d / "media/intro.mp4").write_text("y")
        py = d / "gen.py"; generate([(d / "core", ""), (d / "media", "bundle")], py, None)
        s = py.read_text(); self.assertIn('LOGO_PNG = "res://logo.png"', s); self.assertIn('INTRO_MP4 = "res://bundle/intro.mp4"', s)


class LazyVfsTests(unittest.TestCase):
    def test_pak_lazy_range_cap_and_open(self):
        d = Path(tempfile.mkdtemp()); (d / "m").mkdir(); (d / "m/big.bin").write_bytes(BIG); (d / "m/s.txt").write_text("hello")
        build_pak(d / "p.pak", {"big.bin": d / "m/big.bin", "s.txt": d / "m/s.txt"})
        v = VFS(); v.mount_pak(d / "p.pak", "res", "bundle"); v.max_range_chunk = 1000
        r = v.handle("res://bundle/big.bin", headers={"Range": "bytes=10-19"}); self.assertEqual((r.status, r.body), (206, BIG[10:20]))
        r = v.handle("res://bundle/big.bin", headers={"Range": "bytes=5-"})                # açık uçlu → sınırlanır
        self.assertEqual((r.status, len(r.body), r.headers["Content-Range"]), (206, 1000, f"bytes 5-1004/{len(BIG)}"))
        r = v.handle("res://bundle/big.bin", method="HEAD"); self.assertEqual((r.body, r.headers["Content-Length"]), (b"", str(len(BIG))))
        self.assertEqual(v.handle("res://bundle/big.bin", headers={"Range": f"bytes={len(BIG)}-"}).status, 416)
        f = v.open("res", "bundle/big.bin"); f.seek(777); self.assertEqual(f.read(5), BIG[777:782])
        self.assertEqual(v.read("res", "bundle/s.txt"), b"hello"); self.assertIsNone(v.real_path("res", "bundle/s.txt"))
        self.assertIn("bundle/s.txt", v.listing("res")); self.assertEqual(v.handle("res://s.txt").status, 404)   # önek zorunlu

    def test_deflated_member_in_blob_and_appended_zip(self):
        blob = pack({"app/index.html": b"<h1>x</h1>" * 100, "app/__manifest__.json": b"{}", "res/a.txt": b"A" * 5000})
        exe = Path(tempfile.mkdtemp()) / "fake_exe"; exe.write_bytes(os.urandom(100_000) + blob)     # ikili + eklenmiş ham zip
        opened = open_appended(exe); self.assertIsNotNone(opened)
        v = VFS(); v.mount_zipfile(opened)
        self.assertEqual(v.read("app", "index.html"), b"<h1>x</h1>" * 100); self.assertEqual(v.handle("res://a.txt", headers={"Range": "bytes=10-14"}).body, b"AAAAA")
        self.assertIsNone(open_appended(Path(__file__)))                                              # zip eklenmemiş dosya → None


class AppRuntimeTests(unittest.TestCase):
    def test_appended_exe_boots_in_prod_mode(self):
        cfg = json.dumps({"app": {"id": "t.app", "name": "Appended"}})
        blob = pack({"app/index.html": b"<html>appended</html>", "app/spectra.config.json": cfg.encode(), "app/__manifest__.json": b"{}"})
        exe = Path(tempfile.mkdtemp()) / "fake_exe"; exe.write_bytes(b"\x7fELF" + os.urandom(50_000) + blob)
        code = ("import os; os.environ['FW_DRIVER']='headless'\nfrom spectra import App\napp = App()\n"
                "assert app.embedded and app.mode == 'prod' and app.name == 'Appended', (app.embedded, app.mode)\n"
                "assert b'appended' in app.vfs.handle('app://localhost/').body\nprint('APPENDED-OK')")
        env = {k: v for k, v in os.environ.items() if k not in ("FW_PROJECT_ROOT", "FW_MODE")}
        r = subprocess.run([sys.executable, "-c", code], cwd="/", env={**env, "PYTHONPATH": str(ROOT), "FW_EXE_PATH": str(exe)}, capture_output=True, text=True)
        self.assertIn("APPENDED-OK", r.stdout, r.stderr)

    def test_three_modes_end_to_end(self):
        tmp = make_project(Path(tempfile.mkdtemp())); xdg = Path(tempfile.mkdtemp())
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        r = subprocess.run([sys.executable, "-m", "spectra.cli", "build", "--blob-only", "--no-frontend", "--path", str(tmp)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        stage, ext = tmp / "build/stage", tmp / "build/stage/external"
        self.assertTrue((ext / "bundle.pak").is_file()); self.assertTrue((ext / "resources/app_data/theme.json").is_file())
        self.assertFalse(list(stage.glob("*big*")))                                                   # medya blob'a/modüle girmedi
        self.assertLess((stage / "_fw_embedded.py").stat().st_size, 200_000)                          # Base64 modülü küçük kaldı
        code = textwrap.dedent(f"""
            import os, json, sys
            os.environ.pop('FW_PROJECT_ROOT', None); os.environ['FW_DRIVER'] = 'headless'
            from spectra import App
            app = App(); app._mount(); BIG = open({str(tmp / 'resources/media/big.bin')!r}, 'rb').read()
            assert app.embedded and app.mode == 'prod'
            assert app.vfs.handle('res://ui.txt').body == b'embedded-ok'                               # embedded (alias res = kök)
            assert app.vfs.handle('res://data/theme.json').body == b'{{"t":1}}'                         # copy (diskten, canlı)
            assert app.resource_path('res://data/theme.json').is_file()
            r = app.vfs.handle('res://bundle/big.bin', headers={{'Range': 'bytes=100-199'}})            # package (tembel)
            assert (r.status, r.body) == (206, BIG[100:200]), r.status
            assert app.resource_path('res://bundle/big.bin') is None
            assert app.read_resource_text('res://bundle/sub/a.txt') == 'nested'
            with app.open_resource('res://bundle/big.bin') as f: f.seek(5000); assert f.read(4) == BIG[5000:5004]
            seeded = app.resource_path('res://usercfg/settings.json'); assert seeded and str(seeded).startswith({str(xdg)!r}), seeded
            seeded.write_text('{{"edited":true}}')                                                      # kullanıcı düzenledi
            app2 = App(); app2._mount()                                                                 # yeniden açılış: ezilmemeli
            assert json.loads(app2.resource_path('res://usercfg/settings.json').read_text()) == {{'edited': True}}
            assert app.vfs.manifest()['packs']['bundle']['size'] > len(BIG)
            print('MODES-OK')""")
        base = {k: v for k, v in os.environ.items() if k not in ("FW_PROJECT_ROOT", "FW_MODE")}
        run = lambda: subprocess.run([sys.executable, "-c", code], cwd="/", capture_output=True, text=True,
                                     env={**base, "PYTHONPATH": f"{ROOT}{os.pathsep}{stage}", "FW_APP_DIR": str(ext), "XDG_DATA_HOME": str(xdg)})
        r = run(); self.assertIn("MODES-OK", r.stdout, r.stderr)
        # bütünlük: kesik/bozuk .pak → bağlanmaz, uygulama çökmez
        pak = ext / "bundle.pak"; pak.write_bytes(pak.read_bytes()[:-1000])
        bad = textwrap.dedent("""
            import os; os.environ.pop('FW_PROJECT_ROOT', None); os.environ['FW_DRIVER'] = 'headless'
            from spectra import App
            app = App(); app._mount(); assert app.vfs.handle('res://bundle/sub/a.txt').status == 404; print('PAK-REJECTED')""")
        r = subprocess.run([sys.executable, "-c", bad], cwd="/", capture_output=True, text=True,
                           env={**base, "PYTHONPATH": f"{ROOT}{os.pathsep}{stage}", "FW_APP_DIR": str(ext), "XDG_DATA_HOME": str(xdg)})
        self.assertIn("PAK-REJECTED", r.stdout, r.stderr); self.assertIn("boyut uyuşmazlığı", r.stderr)


@unittest.skipUnless(shutil.which("xvfb-run") and sys.platform.startswith("linux"), "xvfb-run gerekli")
class RangeThroughRealWebKit(unittest.TestCase):
    def test_range_fetch_on_package_resource(self):
        tmp = make_project(Path(tempfile.mkdtemp()))
        (tmp / "frontend/index.html").write_text('<!doctype html><script type="module" src="./t.js"></script>')
        (tmp / "frontend/t.js").write_text(textwrap.dedent("""
            const f = window.__spectra__, o = {};
            const r = await fetch("res://bundle/big.bin", { headers: { Range: "bytes=100-199" } });
            o.status = r.status; o.cr = r.headers.get("content-range"); o.len = (await r.arrayBuffer()).byteLength;
            o.txt = await (await fetch("res://bundle/sub/a.txt")).text();
            o.emb = await (await fetch("res://ui.txt")).text();
            f.emit("report", o);"""))
        (tmp / "backend/main.py").write_text("import json\nfrom spectra import App\napp = App()\n@app.on('report')\ndef r(p):\n    print('REPORT=' + json.dumps(p), flush=True); app.window.close()\napp.run()\n")
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev", "XDG_DATA_HOME": tempfile.mkdtemp()}
        r = subprocess.run(["xvfb-run", "-a", sys.executable, str(tmp / "backend/main.py")], env=env, capture_output=True, text=True, timeout=60)
        line = [l for l in r.stdout.splitlines() if l.startswith("REPORT=")]
        self.assertTrue(line, r.stdout + r.stderr)
        rep = json.loads(line[0][7:])
        self.assertEqual((rep["status"], rep["cr"], rep["len"], rep["txt"], rep["emb"]), (206, f"bytes 100-199/{len(BIG)}", 100, "nested", "embedded-ok"), rep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
