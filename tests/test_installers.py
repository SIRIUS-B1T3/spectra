import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL_DIR = ROOT / "install"


class InstallerTests(unittest.TestCase):
    def test_shell_script_syntax_and_split_placeholder(self):
        sh_path = INSTALL_DIR / "install.sh"
        ps_path = INSTALL_DIR / "install.ps1"
        py_path = INSTALL_DIR / "bootstrap.py"

        # POSIX sh sözdizimi geçerli
        r = subprocess.run(["sh", "-n", str(sh_path)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

        # sed s/__OWNER__/SIRIUS-B1T3/g uygulandığında yer tutucu karşılaştırması bozulmamalı (D-006)
        for p in (sh_path, ps_path, py_path):
            txt = p.read_text(encoding="utf-8")
            replaced = txt.replace("__OWNER__", "SIRIUS-B1T3")
            self.assertIn("SIRIUS-B1T3", replaced)
            self.assertNotEqual(txt, replaced)
            self.assertIn("__OWN", replaced)

    def test_bootstrap_rejects_tampered_and_missing_sha256sums_without_creating_venv(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            home = base / "home"
            whl = base / "spectra-0.5.0-py3-none-any.whl"
            whl.write_bytes(b"fake-wheel-bytes")

            # 1. SHA256SUMS yok → reddedilir, venv OLUŞMAZ
            r1 = subprocess.run(
                [sys.executable, str(INSTALL_DIR / "bootstrap.py"), "--home", str(home), "--from-file", str(whl)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r1.returncode, 0)
            self.assertFalse((home / "venv").exists())

            # 2. Kurcalı SHA256SUMS → reddedilir, venv OLUŞMAZ
            (base / "SHA256SUMS").write_text(("0" * 64) + f"  {whl.name}\n", encoding="utf-8")
            r2 = subprocess.run(
                [sys.executable, str(INSTALL_DIR / "bootstrap.py"), "--home", str(home), "--from-file", str(whl)],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("SHA-256", r2.stderr)
            self.assertFalse((home / "venv").exists())

    def test_modify_unix_path_respects_active_shell(self):
        if sys.platform == "win32":
            self.skipTest("Unix testi")
        import importlib.util
        spec = importlib.util.spec_from_file_location("spectra_bootstrap", INSTALL_DIR / "bootstrap.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".bashrc").write_text("# bash\n", encoding="utf-8")
            (home / ".zshrc").write_text("# zsh\n", encoding="utf-8")
            bin_dir = home / ".spectra" / "bin"

            # SHELL=zsh iken .bashrc mevcut olsa bile .zshrc güncellenmeli
            rc = mod._modify_unix_path(bin_dir, home_dir=home, shell="/usr/bin/zsh")
            self.assertEqual(rc, home / ".zshrc")
            self.assertIn(str(bin_dir), (home / ".zshrc").read_text(encoding="utf-8"))
            self.assertNotIn(str(bin_dir), (home / ".bashrc").read_text(encoding="utf-8"))

            # SHELL=fish iken config.fish güncellenmeli
            rc_fish = mod._modify_unix_path(bin_dir, home_dir=home, shell="/usr/bin/fish")
            self.assertEqual(rc_fish, home / ".config" / "fish" / "config.fish")
            self.assertIn(f'fish_add_path "{bin_dir}"', rc_fish.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
