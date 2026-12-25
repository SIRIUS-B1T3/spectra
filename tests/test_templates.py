"""Şablonlar: her biri üretilebilir, şemaya uyar, temiz (üretilmiş/örnek artığı yok) ve çalışır."""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FW_DRIVER", "headless")

from spectra.cli.main import DEFAULT_TEMPLATE, list_templates, scaffold          # noqa: E402
from spectra.core.config import Config                                         # noqa: E402
from spectra.core.schema import SCHEMA, validate                                        # noqa: E402


def files(d: Path) -> set[str]:
    return {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file() and ".venv" not in p.parts}


class TemplateTests(unittest.TestCase):
    def scaffold(self, name: str) -> Path:
        d = Path(tempfile.mkdtemp()) / "proj"
        scaffold(d, name, "proj")
        return d

    def test_listing_and_default(self):
        names = set(list_templates())
        self.assertEqual(names, {"example", "hello", "vanilla", "react", "vue"})
        self.assertIn(DEFAULT_TEMPLATE, names)                       # varsayılan "örnekli/kirli" olan DEĞİL
        self.assertNotEqual(DEFAULT_TEMPLATE, "example")

    def test_every_template_config_is_schema_valid(self):
        for n in list_templates():
            d = self.scaffold(n)
            cfg = json.loads((d / "spectra.config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["app"]["name"], "proj"); self.assertEqual(cfg["app"]["id"], "com.example.proj")
            self.assertEqual(validate({k: v for k, v in cfg.items() if k != "$schema"}, SCHEMA), [], n)
            self.assertTrue((d / "spectra.schema.json").exists())
            self.assertIn('name = "proj"', (d / "pyproject.toml").read_text(encoding="utf-8"))
            self.assertNotIn("template.json", files(d)); self.assertNotIn("__APP_SLUG__", (d / "pyproject.toml").read_text())

    def test_clean_templates_have_no_example_or_generated_litter(self):
        for n in ("hello", "vanilla", "react", "vue"):
            fs = files(self.scaffold(n))
            for bad in fs:
                self.assertFalse(bad.startswith(("plugins/", "resources/")), (n, bad))
                self.assertNotIn("generated_", bad, (n, bad))
            self.assertNotIn("build.py", fs, n)

    def test_vanilla_and_hello_need_no_node(self):
        for n in ("hello", "vanilla"):
            fs = files(self.scaffold(n))
            self.assertFalse(any(f.endswith("package.json") for f in fs), n)
            self.assertEqual({f for f in fs if f.startswith("frontend/")} >= {"frontend/index.html", "frontend/main.js", "frontend/style.css"}, True)
        self.assertEqual(files(self.scaffold("vanilla")), {".gitignore", "pyproject.toml", "spectra.config.json", "spectra.schema.json",
                                                            "backend/main.py", "frontend/index.html", "frontend/main.js", "frontend/style.css"})

    def test_vite_templates_have_package_json_with_sdk_filled(self):
        for n, entry in (("react", "frontend/src/main.jsx"), ("vue", "frontend/src/main.js")):
            d = self.scaffold(n); self.assertIn(entry, files(d))
            pj = json.loads((d / "frontend/package.json").read_text())
            self.assertNotIn("__FW_JS_SDK__", json.dumps(pj)); self.assertIn("@spectra/api", pj["dependencies"])

    def test_example_keeps_examples(self):
        fs = files(self.scaffold("example"))
        self.assertTrue({"plugins/hello-plugin/main.py", "resources/db/schema.sql", "build.py"} <= fs)

    def test_hello_backend_answers_rpc(self):
        d = self.scaffold("hello")
        os.environ["FW_PROJECT_ROOT"] = str(d)
        spec = importlib.util.spec_from_file_location("tpl_hello_main", d / "backend" / "main.py")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        r = json.loads(asyncio.run(m.app.router.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "hello", "params": {"name": "Ada"}}))))
        self.assertEqual(r["result"], "Merhaba, Ada!")


if __name__ == "__main__":
    unittest.main()
