import asyncio, dataclasses, json, os, shutil, subprocess, sys, tempfile, textwrap, threading, time, unittest
from pathlib import Path
from typing import Literal, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FW_DRIVER"] = "headless"

from spectra.core.router import Router, CallContext, RpcError
from spectra.core.vfs import VFS, pack, normalize
from spectra.core.typegen import generate_api_dts
from spectra.core.resource_watcher import scan


def rpc(r, method, params=None, id=1):
    msg = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None: msg["params"] = params
    return json.loads(asyncio.run(r.handle(json.dumps(msg))))


@dataclasses.dataclass
class Pt: x: int; y: Optional[str] = None


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.r = Router(dev=True)
        @self.r.bind
        def add(a: int, b: int = 2) -> int: return a + b
        @self.r.bind
        async def pt(p: Pt, mode: Literal["a", "b"] = "a", ctx: CallContext = None): return {"p": p, "m": mode, "c": ctx.method}
        @self.r.bind
        def boom(): raise RpcError("nope", code=1001, data={"k": 1})

    def test_ok_and_positional(self):
        self.assertEqual(rpc(self.r, "add", {"a": 1})["result"], 3)
        self.assertEqual(rpc(self.r, "add", [1, 5])["result"], 6)

    def test_validation_blocks_call(self):
        called = []
        self.r.add("spy", lambda n: called.append(n) or n)
        for bad in ({"n": 1, "zz": 2}, {}):
            self.assertEqual(rpc(self.r, "add" if False else "spy", {"a": "x"})["error"]["code"], -32602)
        self.assertEqual(called, [])                       # fonksiyon HİÇ çağrılmadı
        self.assertEqual(rpc(self.r, "add", {"a": "1"})["error"]["code"], -32602)
        self.assertEqual(rpc(self.r, "add", {"a": True})["error"]["code"], -32602)  # bool int değildir
        self.assertEqual(rpc(self.r, "pt", {"p": {"x": 1, "z": 1}})["error"]["code"], -32602)
        self.assertEqual(rpc(self.r, "pt", {"p": {"x": 1}, "mode": "c"})["error"]["code"], -32602)

    def test_dataclass_literal_ctx_async(self):
        res = rpc(self.r, "pt", {"p": {"x": 1, "y": "s"}, "mode": "b"})["result"]
        self.assertEqual(res, {"p": {"x": 1, "y": "s"}, "m": "b", "c": "pt"})

    def test_errors(self):
        self.assertEqual(rpc(self.r, "nope")["error"]["code"], -32601)
        e = rpc(self.r, "boom")["error"]; self.assertEqual((e["code"], e["data"]), (1001, {"k": 1}))
        self.assertEqual(json.loads(asyncio.run(self.r.handle("{bad")))["error"]["code"], -32700)
        self.assertIsNone(asyncio.run(self.r.handle(json.dumps({"jsonrpc": "2.0", "method": "add", "params": {"a": 1}}))))  # bildirim

    def test_duplicate_bind(self):
        with self.assertRaises(ValueError): self.r.add("add", lambda: 1)

    def test_typegen(self):
        d = generate_api_dts(self.r)
        self.assertIn('"add": { params: { a: number; b?: number }; result: number }', d)
        self.assertIn('mode?: "a" | "b"', d)


class VfsTests(unittest.TestCase):
    def setUp(self):
        self.v = VFS(); self.v.mount_blob(pack({"app/index.html": b"<h1>x</h1>", "app/a.js": b"1", "res/i/l.png": bytes(range(200))}))

    def test_serve_and_spa(self):
        self.assertEqual(self.v.handle("app://localhost/").status, 200)
        self.assertEqual(self.v.handle("https://app.localhost/deep/route").body, b"<h1>x</h1>")
        self.assertEqual(self.v.handle("app://localhost/a.js").headers["Content-Type"], "text/javascript")
        self.assertEqual(self.v.handle("res://nope.png").status, 404)

    def test_traversal_and_range(self):
        for u in ("app://localhost/../x", "app://localhost/%2e%2e/x", "res://..%2f..%2fetc/passwd"):
            self.assertIn(self.v.handle(u).status, (403, 404))
        r = self.v.handle("res://i/l.png", headers={"Range": "bytes=10-19"})
        self.assertEqual((r.status, r.body, r.headers["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/200"))
        self.assertEqual(self.v.handle("res://i/l.png", headers={"Range": "bytes=-5"}).body, bytes(range(195, 200)))
        self.assertIsNone(normalize("a/../b"))

    def test_virtual_overrides(self):
        self.v.add_virtual("app", "a.js", "2"); self.assertEqual(self.v.read("app", "a.js"), b"2")


class ResourceTests(unittest.TestCase):
    def test_names(self):
        d = Path(tempfile.mkdtemp())
        for f in ("icons/logo.png", "db/logo.png", "db/schema.sql", "9 lives.txt"):
            (d / f).parent.mkdir(exist_ok=True, parents=True); (d / f).write_text("x")
        m = scan(d)
        self.assertEqual(m["SCHEMA_SQL"], "db/schema.sql"); self.assertIn("ICONS_LOGO_PNG", m); self.assertIn("_9_LIVES_TXT", m)


def make_project(tmp: Path) -> Path:
    (tmp / "backend").mkdir(); (tmp / "frontend").mkdir(); (tmp / "resources").mkdir(); (tmp / "plugins/p1").mkdir(parents=True)
    (tmp / "spectra.config.json").write_text('{"app":{"id":"t.p","name":"P"}}')
    (tmp / "resources/a.txt").write_text("hello-res")
    (tmp / "frontend/index.html").write_text("<html></html>")
    (tmp / "plugins/p1/plugin.json").write_text('{"id":"p1","ui":"i.js","slots":["s"]}')
    (tmp / "plugins/p1/i.js").write_text("export function mount(){}")
    (tmp / "plugins/p1/main.py").write_text("def register(api):\n    @api.bind\n    def ping() -> str: return 'pong'\n    @api.on('x')\n    def h(p): api.emit('y', p)\n")
    (tmp / "backend/main.py").write_text("from spectra import App\napp = App()\n@app.bind\ndef hi(n: str) -> str: return 'hi ' + n\n")
    return tmp


class AppTests(unittest.TestCase):
    def test_headless_roundtrip_plugins_token(self):
        tmp = make_project(Path(tempfile.mkdtemp())); os.environ["FW_PROJECT_ROOT"] = str(tmp)
        from spectra import App
        app = App()
        @app.bind
        def hi(n: str) -> str: return 'hi ' + n
        th = threading.Thread(target=app.run, daemon=True); th.start(); time.sleep(0.7)
        try:
            d = app.driver; send = lambda m, tok=None: app._on_js_message(json.dumps({**m, "_fw": tok or app.token}))
            send({"jsonrpc": "2.0", "id": 1, "method": "hi", "params": {"n": "k"}})
            send({"jsonrpc": "2.0", "id": 2, "method": "hi", "params": {"n": "k"}}, tok="BAD")     # reddedilmeli
            send({"jsonrpc": "2.0", "id": 3, "method": "plugin:p1:ping"})
            send({"jsonrpc": "2.0", "method": "spectra.emit", "params": {"name": "plugin:p1:x", "payload": 5}})
            send({"jsonrpc": "2.0", "method": "spectra.ready", "params": {}})
            time.sleep(0.5); out = [json.loads(s) for s in d.sent]
            self.assertIn({"jsonrpc": "2.0", "id": 1, "result": "hi k"}, out)
            self.assertIn({"jsonrpc": "2.0", "id": 3, "result": "pong"}, out)
            self.assertFalse(any(o.get("id") == 2 for o in out))
            self.assertTrue(any(o.get("method") == "event" and o["params"]["name"] == "plugin:p1:y" for o in out))
            self.assertEqual(app.read_resource_text("res://a.txt"), "hello-res")
            self.assertTrue((tmp / "frontend/src/generated_api.d.ts").exists()); self.assertTrue((tmp / "backend/generated_resources.py").exists())
        finally: app.driver.close()

    def test_plugin_namespace_isolation(self):
        tmp = make_project(Path(tempfile.mkdtemp())); os.environ["FW_PROJECT_ROOT"] = str(tmp)
        (tmp / "plugins/p1/main.py").write_text("def register(api):\n    api.bind(lambda: 1, name='a/b')\n")
        from spectra import App
        app = App(); app._mount(); app.plugins.load_all()
        self.assertIn("p1", app.plugins.errors); self.assertFalse([c for c in app.router.commands if c.startswith("plugin:")])


class DevResourceServerTests(unittest.TestCase):
    def test_http_bridge_security_and_cors(self):
        import urllib.request, urllib.error
        from spectra.core.devserver import DevResourceServer
        v = VFS(dev=True); v.mount_blob(pack({"app/index.html": b"<h1>x</h1>", "res/i/l.png": bytes(range(100))}))
        srv = DevResourceServer(v)
        try:
            u = srv.base + "res/i/l.png"
            r = urllib.request.urlopen(u); self.assertEqual(r.status, 200)
            self.assertEqual(r.headers["Access-Control-Allow-Origin"], "*"); self.assertEqual(r.headers["Content-Type"], "image/png")
            r = urllib.request.urlopen(urllib.request.Request(u, headers={"Range": "bytes=0-9"})); self.assertEqual((r.status, len(r.read())), (206, 10))
            for b in (f"http://127.0.0.1:{srv.port}/WRONGTOKEN/res/i/l.png", srv.base + "res/%2e%2e/x", srv.base + "other/x"):
                with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(b)
                self.assertIn(cm.exception.code, (403, 404))
        finally: srv.close()


class FrontendDepsTests(unittest.TestCase):
    def test_sdk_placeholder_is_filled_and_installed(self):
        from unittest import mock
        from spectra.cli import dev_server
        from spectra.core.config import Config
        fe = Path(tempfile.mkdtemp()); (fe / "package.json").write_text('{"dependencies":{"@spectra/api":"file:__FW_JS_SDK__"}}')
        calls = []
        with mock.patch.object(dev_server.subprocess, "run", lambda *a, **k: calls.append(a[0])), mock.patch.object(dev_server, "npm", lambda c: c):
            dev_server.ensure_frontend_deps(fe, Config(), log=lambda *a: None)
        self.assertNotIn("__FW_JS_SDK__", (fe / "package.json").read_text())
        self.assertIn("js_sdk", (fe / "package.json").read_text()); self.assertEqual(len(calls), 1)


class NotifyTrayTests(unittest.TestCase):
    def _app(self):
        tmp = make_project(Path(tempfile.mkdtemp())); os.environ["FW_PROJECT_ROOT"] = str(tmp)
        (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.nt", "name": "NT"}, "tray": {"enabled": True, "close_to_tray": True}}))
        from spectra import App
        app = App(); th = threading.Thread(target=app.run, daemon=True); th.start(); time.sleep(0.7)
        return app, th

    def test_notify_tag_replace_click_close_to_tray_quit(self):
        app, th = self._app(); d = app.driver; got = []
        app.on("notification-click")(lambda p: got.append(p)); app.on("tray")(lambda p: got.append(p))
        down = []; app.on_shutdown(lambda: down.append(1))
        try:
            self.assertTrue(app.tray.ready)
            self.assertTrue(app.notify("A", "b", tag="x", data=1)); self.assertTrue(app.notify("A2", "b2", tag="x"))
            self.assertEqual([(n["id"], n["replace_id"]) for n in d.notifications], [(1, 0), (2, 1)])       # aynı tag → yerini alır
            d.handler.on_notification_click(2); time.sleep(0.2); self.assertEqual(got[-1]["tag"], "x")
            app.window.close(); time.sleep(0.2); self.assertFalse(d.visible); self.assertTrue(th.is_alive())  # tepsiye gizlendi
            d.handler.on_tray("menu", "show"); time.sleep(0.2); self.assertTrue(d.visible)
            d.handler.on_tray("menu", "quit"); th.join(3); self.assertFalse(th.is_alive()); self.assertEqual(down, [1])   # shutdown hook tek sefer
        finally:
            if th.is_alive(): app.quit()

    def test_tray_menu_validation_and_disabled_notifications(self):
        app, th = self._app()
        try:
            self.assertTrue(app.tray.set_menu([{"id": "a", "label": "A"}, {"separator": True}]))
            with self.assertRaises(ValueError): app.tray.set_menu([{"label": "idsiz"}])
            app.config.data["notifications"]["enabled"] = False; self.assertFalse(app.notify("x"))
        finally: app.quit()

    def test_close_to_tray_off_without_tray_support(self):
        app, th = self._app()
        try:
            app.driver.tray_available = False; app.tray.ready = False
            self.assertFalse(app._hide_on_close())            # tepsi yoksa pencere gerçekten kapanmalı (kilitli kalma yok)
        finally: app.quit()


class BuildTests(unittest.TestCase):
    def test_blob_and_prod_mode(self):
        tmp = make_project(Path(tempfile.mkdtemp()))
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        r = subprocess.run([sys.executable, "-m", "spectra.cli", "build", "--blob-only", "--no-frontend", "--path", str(tmp)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        stage = tmp / "build/stage"
        code = textwrap.dedent("""
            import os, sys, json; os.environ.pop('FW_PROJECT_ROOT', None); os.environ['FW_DRIVER'] = 'headless'
            from spectra import App
            app = App(); app._mount(); app.plugins.load_all()
            assert app.mode == 'prod', app.mode
            assert app.vfs.handle('res://a.txt').body == b'hello-res'
            assert b'<html>' in app.vfs.handle('app://localhost/').body
            assert 'plugin:p1:ping' in app.router.commands
            assert 'Content-Security-Policy' in app.vfs.handle('app://localhost/').headers
            print('PROD-OK')""")
        r = subprocess.run([sys.executable, "-c", code], cwd="/", env={**os.environ, "PYTHONPATH": f"{ROOT}{os.pathsep}{stage}"}, capture_output=True, text=True)
        self.assertIn("PROD-OK", r.stdout, r.stderr)


@unittest.skipUnless(shutil.which("xvfb-run") and shutil.which("xprop") and sys.platform.startswith("linux"), "xvfb-run + xprop gerekli")
class LinuxDecorationsE2E(unittest.TestCase):
    def _hints(self, decorations):
        tmp = make_project(Path(tempfile.mkdtemp()))
        (tmp / "spectra.config.json").write_text(json.dumps({"app": {"id": "t.deco", "name": "DecoTest"}, "window": {"decorations": decorations}}))
        (tmp / "backend/main.py").write_text("from spectra import App\napp = App()\napp.run()\n")
        script = f"python3 {tmp}/backend/main.py >/dev/null 2>&1 & P=$!; " \
                 "for i in $(seq 1 40); do ID=$(xwininfo -root -tree | grep DecoTest | head -1 | awk '{print $1}'); [ -n \"$ID\" ] && break; sleep 0.5; done; sleep 1; " \
                 "xprop -id $ID _MOTIF_WM_HINTS; kill $P"
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev"}
        return subprocess.run(["xvfb-run", "-a", "sh", "-c", script], env=env, capture_output=True, text=True, timeout=60).stdout

    def test_undecorated_sets_motif_hints(self):
        self.assertIn("0x2, 0x0, 0x0, 0x0, 0x0", self._hints(False))      # MWM_HINTS_DECORATIONS, decorations=0
        self.assertNotIn("0x2, 0x0, 0x0, 0x0, 0x0", self._hints(True))


@unittest.skipUnless(shutil.which("xvfb-run") and sys.platform.startswith("linux"), "xvfb-run gerekli")
class LinuxDevOriginE2E(unittest.TestCase):
    """Sayfa http://127.0.0.1 kökenli (Vite gibi) iken res:// / app:// kaynakları; hem http hem şema modu."""
    def test_res_from_http_origin(self):
        import base64, functools, http.server
        tmp = make_project(Path(tempfile.mkdtemp()))
        (tmp / "frontend/index.html").write_text('<!doctype html><img id="i" src="res://pic.png"><script type="module" src="./t.js"></script>')
        (tmp / "frontend/t.js").write_text(textwrap.dedent("""
            const f = window.__spectra__, o = {}, i = document.getElementById("i");
            o.img = await new Promise(r => { i.complete && i.naturalWidth ? r(i.naturalWidth) : (i.onload = () => r(i.naturalWidth), i.onerror = () => r("ERR")); setTimeout(() => r("timeout"), 3000); });
            o.fetch = (await (await fetch("res://pic.png")).arrayBuffer()).byteLength;
            const pl = await f.invoke("spectra.plugins"); o.esm = typeof (await import(pl[0].ui_url)).mount;
            f.emit("report", o);"""))
        (tmp / "resources/pic.png").write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="))
        (tmp / "backend/main.py").write_text("import json\nfrom spectra import App\napp = App()\n@app.on('report')\ndef r(p):\n    print('REPORT=' + json.dumps(p), flush=True); app.window.close()\napp.run()\n")
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp / "frontend")); h.log_message = lambda *a: None
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h); threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            for mode in ("http", "scheme"):
                env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev",
                       "FW_DEV_URL": f"http://127.0.0.1:{httpd.server_address[1]}", "FW_DEV_RES": mode}
                r = subprocess.run(["xvfb-run", "-a", sys.executable, str(tmp / "backend/main.py")], env=env, capture_output=True, text=True, timeout=60)
                line = [l for l in r.stdout.splitlines() if l.startswith("REPORT=")]
                self.assertTrue(line, f"[{mode}] " + r.stdout + r.stderr)
                rep = json.loads(line[0][7:]); self.assertEqual((rep["img"], rep["esm"]), (1, "function"), (mode, rep)); self.assertGreater(rep["fetch"], 0)
        finally: httpd.shutdown()


@unittest.skipUnless(shutil.which("xvfb-run") and sys.platform.startswith("linux"), "xvfb-run gerekli")
class LinuxDriverE2E(unittest.TestCase):
    def test_page_rpc_events_res_plugin(self):
        tmp = make_project(Path(tempfile.mkdtemp()))
        (tmp / "frontend/index.html").write_text('<!doctype html><body><script type="module" src="./t.js"></script>')
        (tmp / "frontend/t.js").write_text(textwrap.dedent("""
            const f = window.__spectra__, o = {};
            try {
              o.hi = await f.invoke("hi", {n: "w"});
              try { await f.invoke("hi", {n: 1}); } catch (e) { o.bad = e.code; }
              o.res = await (await fetch("res://a.txt")).text();
              o.plug = await f.invoke("plugin:p1:ping");
              o.edges = document.querySelectorAll("[data-py-resize]").length;
            } catch (e) { o.err = String(e); }
            f.emit("report", o);"""))
        (tmp / "backend/main.py").write_text("import json\nfrom spectra import App\napp = App()\n@app.bind\ndef hi(n: str) -> str: return 'hi ' + n\n"
            "@app.on('report')\ndef r(p):\n    print('REPORT=' + json.dumps(p), flush=True); app.window.close()\napp.run()\n")
        (tmp / "spectra.config.json").write_text('{"app":{"id":"t.e2e"},"window":{"decorations":false}}')
        env = {**os.environ, "PYTHONPATH": str(ROOT), "FW_PROJECT_ROOT": str(tmp), "FW_DRIVER": "linux", "FW_MODE": "dev"}
        r = subprocess.run(["xvfb-run", "-a", sys.executable, str(tmp / "backend/main.py")], env=env, capture_output=True, text=True, timeout=60)
        line = [l for l in r.stdout.splitlines() if l.startswith("REPORT=")]
        self.assertTrue(line, r.stdout + r.stderr)
        rep = json.loads(line[0][7:])
        self.assertEqual((rep["hi"], rep["bad"], rep["res"], rep["plug"], rep["edges"]), ("hi w", -32602, "hello-res", "pong", 8), rep)


if __name__ == "__main__":
    unittest.main(verbosity=2)
