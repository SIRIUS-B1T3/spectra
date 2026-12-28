import json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spectra.core.config import Config, DEFAULTS
from spectra.core.schema import SCHEMA, config_markdown, schema_json


def resolve(dotted: str):
    node = SCHEMA
    for part in dotted.split("."):
        props = node.get("properties") or {}
        if part not in props: return None
        node = props[part]
    return node


class SchemaTests(unittest.TestCase):
    def test_is_valid_json_schema_and_template_conforms(self):
        try: import jsonschema
        except ImportError: self.skipTest("jsonschema yok")
        jsonschema.Draft7Validator.check_schema(json.loads(schema_json()))
        v = jsonschema.Draft7Validator(SCHEMA)
        tpl = json.loads((ROOT / "template/spectra.config.json").read_text(encoding="utf-8"))
        self.assertEqual([e.message for e in v.iter_errors(tpl)], [])
        self.assertEqual([e.message for e in v.iter_errors(DEFAULTS)], [])                  # varsayılanlar da şemaya uyar
        bad = list(v.iter_errors({"build": {"nuitka_flgs": []}, "window": {"width": "x"}}))
        self.assertGreaterEqual(len(bad), 2)

    def test_every_config_key_used_in_code_exists_in_schema(self):
        """Koddaki cfg.get("a.b") anahtarları şemada olmalı; yoksa kullanıcı ayarı sessizce yok sayılır (nuitka_flags olayı)."""
        pat = re.compile(r'(?:config|cfg)\.get\("([a-z_]+(?:\.[a-z_]+)+)"')
        missing = []
        for f in (ROOT / "spectra").rglob("*.py"):
            for m in pat.finditer(f.read_text(encoding="utf-8")):
                if resolve(m.group(1)) is None: missing.append((f.relative_to(ROOT).as_posix(), m.group(1)))
        self.assertEqual(missing, [])

    def test_window_config_fields_are_documented(self):
        from spectra.drivers.base import WindowConfig
        import dataclasses
        internal = {"init_script", "allowed_origins", "app_id", "data_dir"}
        undocumented = [f.name for f in dataclasses.fields(WindowConfig) if f.name not in internal and f.name not in SCHEMA["properties"]["window"]["properties"] and f.name not in SCHEMA["properties"]]
        self.assertEqual(undocumented, [])

    def test_descriptions_everywhere(self):
        def walk(n, path):
            if "properties" in n:
                for k, v in n["properties"].items():
                    if k != "$schema":
                        self.assertTrue(v.get("description"), f"açıklama yok: {path}.{k}"); walk(v, f"{path}.{k}")
        walk(SCHEMA, "")

    def test_unknown_typo_hints_and_free_app_section(self):
        c = Config({"build": {"nuitka_flgs": ["x"], "exclude_module": []}, "app": {"author": "ben"}, "window": {"linux_gpu": "nativ"}})
        self.assertEqual(dict(c.unknown_keys()), {"build.nuitka_flgs": "build.nuitka_flags", "build.exclude_module": "build.exclude_modules"})
        self.assertTrue(any(i.kind == "enum" and i.hint == "native" for i in c.issues()))

    def test_markdown_reference_covers_all_sections(self):
        md = config_markdown()
        for sec in SCHEMA["properties"]:
            if sec != "$schema": self.assertIn(f"## `{sec}`", md)
        self.assertIn("`build.exclude_modules`".replace("build.", ""), md); self.assertIn("nuitka_flags", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
