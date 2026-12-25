import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spectra.core.integrity import tree_sha256
from spectra.dist import feed
from spectra.registry import (
    ImmutabilityError,
    ManifestError,
    ModuleCache,
    MultiIndex,
    RegistryError,
    ResolveError,
    add,
    assemble,
    build_registry,
    deterministic_zip,
    load_lock,
    load_manifest,
    lock_satisfied_by,
    outdated,
    parse_spec,
    python_requirements,
    remove,
    resolve,
    restore,
    save_manifest,
    search,
    validate_module_dir,
)


def _make_module_src(
    parent: Path,
    mod_id: str,
    version: str,
    *,
    requires: dict | None = None,
    requires_spectra: str | None = None,
    python_requires: str | None = None,
    platforms: list[str] | None = None,
    python_packages: list[str] | None = None,
    yanked: bool = False,
    extra_files: dict[str, str] | None = None,
    with_platforms_dirs: bool = False,
) -> Path:
    d = parent / f"{mod_id}-{version}"
    d.mkdir(parents=True, exist_ok=True)
    mj: dict = {
        "id": mod_id,
        "version": version,
        "description": f"Test modülü {mod_id}",
        "entry": "__init__.py",
    }
    if requires:
        mj["requires"] = requires
    if requires_spectra:
        mj["requires_spectra"] = requires_spectra
    if python_requires:
        mj["python_requires"] = python_requires
    if platforms is not None:
        mj["platforms"] = platforms
    if python_packages:
        mj["python_packages"] = python_packages
    if yanked:
        mj["yanked"] = True
    (d / "module.json").write_text(json.dumps(mj, indent=2), encoding="utf-8")
    (d / "__init__.py").write_text(
        f"__version__ = {version!r}\ndef register(api):\n    api.bind(lambda: '{mod_id}:{version}', name='ping')\n",
        encoding="utf-8",
    )
    for rel, txt in (extra_files or {}).items():
        fp = d / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(txt, encoding="utf-8")
    if with_platforms_dirs:
        for p in ("linux", "windows", "macos"):
            pd = d / "platforms" / p
            pd.mkdir(parents=True, exist_ok=True)
            (pd / "__init__.py").write_text(f"PLAT = {p!r}\n", encoding="utf-8")
    return d


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.home = self.tmp / "home"
        self.proj = self.tmp / "proj"
        self.proj.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_tree_sha256_deterministic_and_ignores_pycache(self):
        d = self.tmp / "t"
        d.mkdir()
        (d / "a.py").write_text("x = 1\n", encoding="utf-8")
        h1 = tree_sha256(d)
        (d / "__pycache__").mkdir()
        (d / "__pycache__" / "a.cpython-314.pyc").write_bytes(b"\x00\x01")
        (d / ".spectra-meta.json").write_text("{}", encoding="utf-8")
        self.assertEqual(tree_sha256(d), h1)
        (d / "a.py").write_text("x = 2\n", encoding="utf-8")
        self.assertNotEqual(tree_sha256(d), h1)

    def test_02_manifest_parse_spec_and_validation(self):
        self.assertEqual(parse_spec("system@^1.1.0"), ("system", "^1.1.0"))
        self.assertEqual(parse_spec("demo"), ("demo", "*"))
        with self.assertRaises(ManifestError):
            parse_spec("Bad_ID")
        with self.assertRaises(ManifestError):
            parse_spec("demo@not-a-range")

    def test_03_deterministic_zip_and_build_registry_immutability(self):
        src_root = self.tmp / "mods_src"
        m1 = _make_module_src(src_root, "alpha", "1.0.0")
        z1 = self.tmp / "a1.zip"
        z2 = self.tmp / "a2.zip"
        sha1, t1 = deterministic_zip(m1, z1)
        sha2, t2 = deterministic_zip(m1, z2)
        self.assertEqual((sha1, t1), (sha2, t2))

        reg_out = self.tmp / "reg"
        idx = build_registry(src_root, reg_out)
        self.assertIn("alpha", idx["modules"])

        # Aynı sürüm AYNI içerikle tekrar üretilebilir
        build_registry(src_root, self.tmp / "reg2", previous=reg_out)

        # Aynı sürüm FARKLI içerikle → ImmutabilityError (D-007)
        (m1 / "__init__.py").write_text("TAMPERED = True\n", encoding="utf-8")
        with self.assertRaises(ImmutabilityError):
            build_registry(src_root, self.tmp / "reg3", previous=reg_out)

    def test_04_first_source_wins_dependency_confusion_protection(self):
        s1_src = self.tmp / "s1_src"
        s2_src = self.tmp / "s2_src"
        _make_module_src(s1_src, "shared", "1.0.0")
        _make_module_src(s2_src, "shared", "9.9.9")  # saldırgan daha yüksek sürüm koyuyor!
        _make_module_src(s2_src, "only_s2", "1.0.0")

        r1 = self.tmp / "r1"
        r2 = self.tmp / "r2"
        build_registry(s1_src, r1)
        build_registry(s2_src, r2)

        idx = MultiIndex([r1.as_uri(), r2.as_uri()], home=self.home)
        self.assertEqual(idx.source_of("shared"), r1.as_uri())
        self.assertEqual(list(idx.get_module("shared")["versions"].keys()), ["1.0.0"])
        self.assertEqual(idx.source_of("only_s2"), r2.as_uri())

    def test_05_index_rejects_future_schema_and_uses_offline_cache(self):
        bad_reg = self.tmp / "bad_reg"
        bad_reg.mkdir()
        (bad_reg / "index.json").write_text(json.dumps({"schema_version": 99, "modules": {}}), encoding="utf-8")
        with self.assertRaises(RegistryError):
            MultiIndex([bad_reg.as_uri()], home=self.home).load()

        # Önbellek yedeği: ilk yükleme sonrası kaynak silinse de son iyi indeks döner
        src = self.tmp / "ok_src"
        _make_module_src(src, "demo", "1.0.0")
        reg = self.tmp / "ok_reg"
        build_registry(src, reg)
        idx1 = MultiIndex([reg.as_uri()], home=self.home).load()
        self.assertIsNotNone(idx1.get_module("demo"))
        shutil.rmtree(reg)
        idx2 = MultiIndex([reg.as_uri()], home=self.home).load()
        self.assertIsNotNone(idx2.get_module("demo"))

    def test_06_resolver_backtracking_transitive_and_locked_preference(self):
        src = self.tmp / "res_src"
        _make_module_src(src, "base", "1.0.0")
        _make_module_src(src, "base", "2.0.0")
        _make_module_src(src, "top", "1.0.0", requires={"base": "^1.0.0"})
        _make_module_src(src, "top", "2.0.0", requires={"base": "^2.0.0"})
        reg = self.tmp / "res_reg"
        build_registry(src, reg)
        idx = MultiIndex([reg.as_uri()], home=self.home)

        # top@2.0.0 base@^2.0.0 ister ama proje base@^1.0.0 istiyor → geri izleyip top@1.0.0 seçmeli
        solved = resolve({"top": "*", "base": "^1.0.0"}, idx)
        self.assertEqual((solved["top"].version, solved["base"].version), ("1.0.0", "1.0.0"))

        # Kilit tercihi: base@1.0.0 kilitteyse base:* için 1.0.0 korunur
        solved2 = resolve({"base": "*"}, idx, locked={"base": "1.0.0"})
        self.assertEqual(solved2["base"].version, "1.0.0")

    def test_07_resolver_yanked_and_platform_and_spectra_filtering(self):
        src = self.tmp / "filt_src"
        _make_module_src(src, "m", "1.0.0")
        _make_module_src(src, "m", "1.1.0", yanked=True)
        _make_module_src(src, "m", "2.0.0", requires_spectra=">=9.0.0")
        _make_module_src(src, "winonly", "1.0.0", platforms=["windows"])
        reg = self.tmp / "filt_reg"
        build_registry(src, reg)
        idx = MultiIndex([reg.as_uri()], home=self.home)

        # Yeni çözümlemede yanked 1.1.0 ve uyumsuz 2.0.0 atlanır → 1.0.0
        solved = resolve({"m": "*"}, idx, spectra_version="0.5.0", platform="linux")
        self.assertEqual(solved["m"].version, "1.0.0")

        # Kilitte olan yanked sürüm korunur
        solved_locked = resolve({"m": "*"}, idx, locked={"m": "1.1.0"}, spectra_version="0.5.0", platform="linux")
        self.assertEqual(solved_locked["m"].version, "1.1.0")

        # Platform uyumsuzluğu açıklayıcı hata verir
        with self.assertRaises(ResolveError) as cm:
            resolve({"winonly": "*"}, idx, platform="linux")
        self.assertIn("platform", str(cm.exception))

    def test_08_cache_self_heals_corruption_and_rejects_bad_archive(self):
        src = self.tmp / "c_src"
        _make_module_src(src, "demo", "1.0.0")
        reg = self.tmp / "c_reg"
        idx_obj = build_registry(src, reg)
        vinfo = idx_obj["modules"]["demo"]["versions"]["1.0.0"]
        url = (reg / vinfo["url"]).as_uri()

        cache = ModuleCache(home=self.home)
        p = cache.ensure("demo", "1.0.0", url=url, sha256=vinfo["sha256"], expected_tree_sha256=vinfo["tree_sha256"])
        self.assertTrue((p / "module.json").is_file())

        # Önbellekteki dosyayı kurcala → ensure() bozukluğu tespit edip yeniden kurmalı
        (p / "__init__.py").write_text("CORRUPTED = True\n", encoding="utf-8")
        self.assertFalse(cache.is_valid("demo", "1.0.0", vinfo["tree_sha256"]))
        p2 = cache.ensure("demo", "1.0.0", url=url, sha256=vinfo["sha256"], expected_tree_sha256=vinfo["tree_sha256"])
        self.assertTrue(cache.is_valid("demo", "1.0.0", vinfo["tree_sha256"]))
        self.assertNotIn("CORRUPTED", (p2 / "__init__.py").read_text(encoding="utf-8"))

        # Yanlış hash → reddedilir
        with self.assertRaises(feed.FeedError):
            cache.ensure("demo", "2.0.0", url=url, sha256="0" * 64)

        # Zip-slip arşivi → reddedilir
        slip = self.tmp / "slip.zip"
        with zipfile.ZipFile(slip, "w") as zf:
            zf.writestr("../escape.py", "evil")
        slip_sha = feed.parse_sums(f"{__import__('hashlib').sha256(slip.read_bytes()).hexdigest()}  slip.zip")["slip.zip"]
        with self.assertRaises(feed.FeedError):
            cache.ensure("evil", "1.0.0", url=slip.as_uri(), sha256=slip_sha)

    def test_09_add_remove_restore_offline_locked_outdated_search_and_assemble(self):
        src = self.tmp / "e2e_src"
        _make_module_src(src, "demo", "1.0.0", python_packages=["httpx>=0.27"], with_platforms_dirs=True)
        _make_module_src(src, "demo", "1.2.0", with_platforms_dirs=True)
        reg = self.tmp / "e2e_reg"
        build_registry(src, reg)
        regs = [reg.as_uri()]

        # Başarısız add manifest'i değiştirmez
        with self.assertRaises(ResolveError):
            add(self.proj, "nonexistent@^1.0.0", registries=regs, home=self.home)
        self.assertFalse((self.proj / "spectra.json").exists())

        # Başarılı add (1.0.0 sabitle)
        res = add(self.proj, "demo@1.0.0", registries=regs, home=self.home)
        self.assertEqual(res["version"], "1.0.0")
        self.assertEqual(python_requirements(self.proj), ["httpx>=0.27"])

        # Outdated 1.2.0'ı bildirir; search bulur
        self.assertEqual(outdated(self.proj, registries=regs, home=self.home), [{"id": "demo", "current": "1.0.0", "latest": "1.2.0"}])
        found = search("demo", registries=regs, home=self.home)
        self.assertEqual(found[0]["id"], "demo")

        # Kilit tutarlı → kaynak silinse bile ağsız restore(--locked) çalışır!
        self.assertTrue(lock_satisfied_by(load_lock(self.proj), load_manifest(self.proj)))
        shutil.rmtree(reg)
        restored = restore(self.proj, locked=True, registries=regs, home=self.home)
        self.assertIn("demo", restored)

        # Assemble: hedef-dışı platforms/windows ve platforms/macos atılır, linux kalır
        stage_mods = self.tmp / "stage_mods"
        deployed_lock = assemble(self.proj, stage_mods, target_platform="linux", locked=True, registries=regs, home=self.home)
        self.assertTrue((stage_mods / "demo" / "platforms" / "linux").is_dir())
        self.assertFalse((stage_mods / "demo" / "platforms" / "windows").exists())
        self.assertFalse((stage_mods / "demo" / "platforms" / "macos").exists())
        self.assertEqual(deployed_lock["demo"]["tree_sha256"], tree_sha256(stage_mods / "demo"))

        # Manifest değişirse --locked hata verir
        m = load_manifest(self.proj)
        m["modules"]["demo"] = "^2.0.0"
        save_manifest(self.proj, m)
        with self.assertRaises(RegistryError):
            restore(self.proj, locked=True, registries=regs, home=self.home)

        # Remove
        self.assertTrue(remove(self.proj, "demo", registries=regs, home=self.home))
        self.assertEqual(load_manifest(self.proj)["modules"], {})


if __name__ == "__main__":
    unittest.main()
