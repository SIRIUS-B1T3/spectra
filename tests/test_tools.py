import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spectra.core import tools


def _make_fake_tool(
    root: Path,
    pkg: str = "spectra_prism",
    manifest: dict | None | str = "DEFAULT",
    init_code: str = "TAG = 'ok'\n",
    submodules: dict[str, str] | None = None,
) -> Path:
    pkg_dir = root / pkg
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "__init__.py").write_text(init_code, encoding="utf-8")
    for sub_name, code in (submodules or {}).items():
        (pkg_dir / f"{sub_name}.py").write_text(code, encoding="utf-8")
    if manifest == "DEFAULT":
        manifest = {
            "name": "prism",
            "version": "0.1.0",
            "package": pkg,
            "requires_spectra": ">=0.5.0,<0.7.0",
            "probe_protocol": {"min": 1, "max": 1},
        }
    if isinstance(manifest, dict):
        (pkg_dir / "tool.json").write_text(json.dumps(manifest), encoding="utf-8")
    elif isinstance(manifest, str):
        (pkg_dir / "tool.json").write_text(manifest, encoding="utf-8")
    return root


class ToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_env = {k: os.environ.get(k) for k in ("SPECTRA_HOME", "SPECTRA_TOOL_PRISM")}
        self._orig_path = list(sys.path)
        self._orig_mods = set(sys.modules.keys())
        for k in ("SPECTRA_HOME", "SPECTRA_TOOL_PRISM"):
            os.environ.pop(k, None)
        for k in list(sys.modules.keys()):
            if k == "spectra_prism" or k.startswith("spectra_prism."):
                sys.modules.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for k in list(sys.modules.keys()):
            if k not in self._orig_mods:
                sys.modules.pop(k, None)
        sys.path[:] = self._orig_path

    def test_missing_tool_gives_clear_error(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            with self.assertRaises(tools.ToolMissing) as ctx:
                tools.load("prism", home=home)
            self.assertIn("spectra devkit install", str(ctx.exception))

    def test_resolution_order_env_over_link_and_current(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            home = base / "home"
            cur = _make_fake_tool(home / "tools" / "prism" / "current", init_code="SRC = 'current'\n")
            lnk_target = _make_fake_tool(base / "dev_checkout", init_code="SRC = 'link'\n")
            (home / "tools" / "prism" / "link").write_text(str(lnk_target), encoding="utf-8")
            env_dir = _make_fake_tool(base / "env_tool", init_code="SRC = 'env'\n")

            self.assertEqual(tools.resolve_tool_root("prism", home=home), lnk_target)
            os.environ["SPECTRA_TOOL_PRISM"] = str(env_dir)
            self.assertEqual(tools.resolve_tool_root("prism", home=home), env_dir)

            mod = tools.load("prism", home=home, spectra_version="0.5.0", protocol=1)
            self.assertEqual(mod.SRC, "env")
            self.assertTrue(cur.is_dir())

    def test_link_priority_over_current(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            home = base / "home"
            _make_fake_tool(home / "tools" / "prism" / "current", init_code="SRC = 'current'\n")
            lnk_target = _make_fake_tool(base / "local_dev", init_code="SRC = 'link'\n")
            (home / "tools" / "prism" / "link").write_text(str(lnk_target), encoding="utf-8")

            mod = tools.load("prism", home=home, spectra_version="0.5.0", protocol=1)
            self.assertEqual(mod.SRC, "link")

    def test_four_incompatibilities_and_no_leak(self):
        cases = [
            ("missing_manifest", None),
            ("corrupt_manifest", "{not valid json"),
            (
                "spectra_version_mismatch",
                {
                    "name": "prism",
                    "version": "0.1.0",
                    "package": "spectra_prism",
                    "requires_spectra": ">=0.9.0",
                    "probe_protocol": {"min": 1, "max": 1},
                },
            ),
            (
                "protocol_mismatch",
                {
                    "name": "prism",
                    "version": "0.1.0",
                    "package": "spectra_prism",
                    "requires_spectra": ">=0.5.0,<0.7.0",
                    "probe_protocol": {"min": 2, "max": 3},
                },
            ),
        ]
        for label, manifest in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as td:
                    home = Path(td) / "home"
                    root = _make_fake_tool(
                        home / "tools" / "prism" / "current",
                        manifest=manifest,
                        init_code="LEAKED = True\n",
                    )
                    before_path = list(sys.path)
                    with self.assertRaises(tools.ToolIncompatible):
                        tools.load("prism", home=home, spectra_version="0.5.0", protocol=1)
                    # Sızıntı kontrolü: ne sys.modules'ta ne sys.path'te kalmalı
                    self.assertNotIn("spectra_prism", sys.modules)
                    self.assertNotIn(str(root), sys.path)
                    self.assertEqual(sys.path, before_path)

    def test_check_compat_function(self):
        good = {
            "name": "prism",
            "version": "0.1.0",
            "requires_spectra": ">=0.5.0,<0.7.0",
            "probe_protocol": {"min": 1, "max": 2},
        }
        self.assertEqual(tools.check_compat(good, "0.5.0", 1), (True, ""))
        self.assertEqual(tools.check_compat(good, "0.6.3", 2), (True, ""))

        ok, msg = tools.check_compat(good, "0.7.0", 1)
        self.assertFalse(ok)
        self.assertIn("requires_spectra", msg)

        ok, msg = tools.check_compat(good, "0.5.0", 3)
        self.assertFalse(ok)
        self.assertIn("probe_protocol", msg)

        ok, msg = tools.check_compat({"name": "prism"}, "0.5.0", 1)
        self.assertFalse(ok)
        self.assertIn("eksik", msg)

    def test_load_submodule_without_init_import(self):
        # __init__.py içinde `cli` import edilmese bile load_submodule("prism", "cli") çalışmalı
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            _make_fake_tool(
                home / "tools" / "prism" / "current",
                init_code="ONLY_INIT = 1\n",
                submodules={"cli": "def run(args, root):\n    return 42\n"},
            )
            cli_mod = tools.load_submodule("prism", "cli", home=home, spectra_version="0.5.0", protocol=1)
            self.assertEqual(cli_mod.run(None, None), 42)
            self.assertFalse(hasattr(sys.modules["spectra_prism"], "nonexistent"))

    def test_pip_installed_fallback_and_manifest_beside(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            empty_home = base / "empty_home"
            site_dir = _make_fake_tool(base / "site_pkgs", init_code="SRC = 'pip'\n")
            sys.path.insert(0, str(site_dir))

            mod = tools.load("prism", home=empty_home, spectra_version="0.5.0", protocol=1)
            self.assertEqual(mod.SRC, "pip")
            manifest = tools.read_manifest_beside(mod)
            self.assertEqual(manifest["name"], "prism")

    def test_current_text_pointer_file(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            home = base / "home"
            ver_dir = _make_fake_tool(home / "tools" / "prism" / "0.1.0", init_code="SRC = 'ptr'\n")
            (home / "tools" / "prism" / "current").write_text(str(ver_dir) + "\n", encoding="utf-8")

            self.assertEqual(tools.resolve_tool_root("prism", home=home), ver_dir)
            mod = tools.load("prism", home=home, spectra_version="0.5.0", protocol=1)
            self.assertEqual(mod.SRC, "ptr")


if __name__ == "__main__":
    unittest.main()
