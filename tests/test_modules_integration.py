import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spectra.cli import main as cli_main
from spectra.core.app import App
from spectra.core.integrity import tree_sha256
from spectra.core.modules import ModuleManager
from spectra.registry import add, assemble, build_registry


def _make_demo_module(parent: Path, mod_id: str = "demo", version: str = "1.0.0", marker: str = "DEMO-LOADED") -> Path:
    d = parent / f"{mod_id}-{version}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "module.json").write_text(
        json.dumps({"id": mod_id, "version": version, "description": "Demo modül", "entry": "__init__.py"}),
        encoding="utf-8",
    )
    (d / "__init__.py").write_text(
        f"__version__ = {version!r}\n"
        f"LOADED = {marker!r}\n"
        f"def register(api):\n"
        f"    api.bind(lambda: LOADED, name='ping')\n",
        encoding="utf-8",
    )
    for p in ("linux", "windows", "macos"):
        pd = d / "platforms" / p
        pd.mkdir(parents=True, exist_ok=True)
        (pd / "__init__.py").write_text(f"P = {p!r}\n", encoding="utf-8")
    return d


class ModulesIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._orig_home = os.environ.get("SPECTRA_HOME")
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        os.environ["SPECTRA_HOME"] = str(self.home)

    def tearDown(self):
        if self._orig_home is None:
            os.environ.pop("SPECTRA_HOME", None)
        else:
            os.environ["SPECTRA_HOME"] = self._orig_home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_app_module_verification_rejects_tampered_module(self):
        # 1. Sahte app dizini + modül + modules.lock.json oluştur
        app_root = self.tmp / "app_dir"
        mod_dir = app_root / "modules" / "demo"
        mod_dir.mkdir(parents=True)
        (mod_dir / "module.json").write_text(
            json.dumps({"id": "demo", "version": "1.0.0", "entry": "__init__.py"}), encoding="utf-8"
        )
        pwn_flag = self.tmp / "pwned.txt"
        (mod_dir / "__init__.py").write_text(
            "def register(api): api.bind(lambda: 'ok', name='ping')\n", encoding="utf-8"
        )
        good_sha = tree_sha256(mod_dir)
        (app_root / "modules.lock.json").write_text(
            json.dumps({"demo": {"version": "1.0.0", "tree_sha256": good_sha}}), encoding="utf-8"
        )

        # 2. Dokunulmamış modül yüklenir
        proj = self.tmp / "proj_ok"
        proj.mkdir()
        (proj / "spectra.config.json").write_text(
            json.dumps({"app": {"id": "t.ok", "name": "T"}, "modules": {"verify": "lock-only"}}), encoding="utf-8"
        )
        with mock.patch("spectra.core.modules.app_dir", return_value=app_root):
            app = App(root=proj)
            app.modules.load_all()
            self.assertIn("demo", app.modules.loaded)

        # 3. Modül dosyasına kötü niyetli kod ekle (kurcalama) → REDDEDİLMELİ ve kod ÇALIŞMAMALI!
        (mod_dir / "__init__.py").write_text(
            f"from pathlib import Path\nPath({str(pwn_flag)!r}).write_text('PWNED')\ndef register(api): pass\n",
            encoding="utf-8",
        )
        with mock.patch("spectra.core.modules.app_dir", return_value=app_root):
            app2 = App(root=proj)
            app2.modules.load_all()
            self.assertNotIn("demo", app2.modules.loaded)
            self.assertFalse(pwn_flag.exists(), "kurcalanan modülün kodu ÇALIŞMAMALI!")
            self.assertTrue(any("REDDEDİLDİ" in e for e in app2.modules.errors.get("demo", [])))

        # 4. strict modda kilit yoksa reddedilir; off modda izin verilir
        (app_root / "modules.lock.json").unlink()
        (proj / "spectra.config.json").write_text(
            json.dumps({"app": {"id": "t.strict", "name": "T"}, "modules": {"verify": "strict"}}), encoding="utf-8"
        )
        with mock.patch("spectra.core.modules.app_dir", return_value=app_root):
            app3 = App(root=proj)
            app3.modules.load_all()
            self.assertNotIn("demo", app3.modules.loaded)

    def test_dev_registry_loading_and_cli_roundtrip(self):
        mods_src = self.tmp / "mods_src"
        _make_demo_module(mods_src, "demo", "1.0.0")
        reg_dir = self.tmp / "reg"

        # CLI `spectra registry build`
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli_main.main(["registry", "build", str(mods_src), str(reg_dir)])
        self.assertTrue((reg_dir / "index.json").is_file())

        proj = self.tmp / "proj"
        proj.mkdir()
        (proj / "spectra.config.json").write_text(
            json.dumps({"app": {"id": "t.dev", "name": "T"}}), encoding="utf-8"
        )
        (proj / "spectra.json").write_text(
            json.dumps({"modules": {}, "registries": [reg_dir.as_uri()]}), encoding="utf-8"
        )

        # CLI `spectra add demo@1.0.0` + `spectra modules list` + `spectra modules verify`
        with contextlib.redirect_stdout(io.StringIO()):
            cli_main.main(["add", "demo@1.0.0", "--path", str(proj)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_main.main(["modules", "list", "--path", str(proj)])
        self.assertIn("demo", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            cli_main.main(["modules", "verify", "--path", str(proj)])

        # Dev modunda App registry önbelleğinden `demo` modülünü otomatik yükler
        app = App(root=proj)
        app.dev = True
        app.modules.load_all()
        self.assertIn("demo", app.modules.loaded)
        self.assertEqual(app.modules.info["demo"].source, "registry")


if __name__ == "__main__":
    unittest.main()
