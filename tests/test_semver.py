import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from spectra.core.semver import (
    Range,
    SemVerError,
    Version,
    max_satisfying,
    satisfies,
    sort_versions,
)
from spectra.dist import semver as dist_semver


class SemVerTests(unittest.TestCase):
    def test_semver2_precedence_and_reexport(self):
        # SemVer 2.0.0 bölüm 11 kanonik sıralama örneği
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
        ]
        shuffled = list(reversed(ordered))
        self.assertEqual([str(v) for v in sort_versions(shuffled)], ordered)

        # Derleme metadatası sıralamada ve eşitlikte yok sayılır
        a = Version.parse("1.0.0+build.1")
        b = Version.parse("1.0.0+build.2")
        self.assertEqual(a, b)
        self.assertEqual(hash(a), hash(b))
        self.assertFalse(a < b or b < a)

        # Sayısal < alfasayısal
        self.assertLess(Version.parse("1.0.0-1"), Version.parse("1.0.0-alpha"))
        self.assertLess(Version.parse("1.0.0-2"), Version.parse("1.0.0-10"))

        # dist.semver yeniden-dışa-aktarımı aynı sınıfları verir
        self.assertIs(dist_semver.Version, Version)
        self.assertIs(dist_semver.Range, Range)
        self.assertIs(dist_semver.SemVerError, SemVerError)

    def test_invalid_versions_and_ranges(self):
        bad_versions = [
            "",
            "   ",
            "1",
            "1.2",
            "1.2.3.4",
            "01.2.3",
            "1.02.3",
            "1.2.03",
            "1.2.3-01",
            "1.2.3-",
            "1.2.3+",
            "1.2.3-alpha..1",
            "v1.2.3",
            "not-a-version",
        ]
        for s in bad_versions:
            with self.subTest(version=s):
                with self.assertRaises(SemVerError):
                    Version.parse(s)

        # allow_v=True yalnız açıkça istendiğinde v önekini kabul eder
        self.assertEqual(Version.parse("v1.2.3", allow_v=True), Version(1, 2, 3))

        bad_ranges = [
            "",
            "   ",
            "1.0.0 || ",
            "|| 1.0.0",
            ">=abc",
            "*.1.0",
            "1.*.0",
            "!=1.x",
            "^1.x-alpha",
            "===",
            "1.2.3.4",
        ]
        for r in bad_ranges:
            with self.subTest(range=r):
                with self.assertRaises(SemVerError):
                    Range(r)

    def test_range_matching_28_cases(self):
        cases = [
            # Tam sürüm
            ("1.2.3", "1.2.3", True),
            ("1.2.4", "1.2.3", False),
            ("1.2.3", "=1.2.3", True),
            # VE (virgül ve boşluk) + kısmi sürümler
            ("1.2.0", ">=1.2,<2", True),
            ("1.9.9", ">=1.2,<2", True),
            ("2.0.0", ">=1.2,<2", False),
            ("1.1.9", ">=1.2,<2", False),
            ("1.5.0", ">= 1.2.0 < 2.0.0", True),
            # > ve <= kısmi sürüm semantiği
            ("1.2.9", ">1.2", False),
            ("1.3.0", ">1.2", True),
            ("1.2.9", "<=1.2", True),
            ("1.3.0", "<=1.2", False),
            # != operatörü
            ("1.2.3", ">=1.0.0 !=1.2.3", False),
            ("1.2.4", ">=1.0.0 !=1.2.3", True),
            # Caret (^) kuralları: >=1.0.0, ^0.x, ^0.0.x, ^0.0.0
            ("1.9.9", "^1.2.3", True),
            ("2.0.0", "^1.2.3", False),
            ("0.2.9", "^0.2.3", True),
            ("0.3.0", "^0.2.3", False),
            ("0.0.3", "^0.0.3", True),
            ("0.0.4", "^0.0.3", False),
            ("0.0.0", "^0.0.0", True),
            ("0.0.1", "^0.0.0", False),
            # Tilde (~) kuralları
            ("1.2.9", "~1.2.3", True),
            ("1.3.0", "~1.2.3", False),
            ("1.9.9", "~1", True),
            # Jokerler (*, x) ve VEYA (||)
            ("1.9.0", "1.x", True),
            ("1.2.7", "1.2.*", True),
            ("3.0.0", "*", True),
            ("2.1.0", "^1.0.0 || ^2.0.0", True),
            ("3.0.0", "^1.0.0 || ^2.0.0", False),
        ]
        self.assertGreaterEqual(len(cases), 28)
        for ver, spec, expected in cases:
            with self.subTest(ver=ver, spec=spec):
                self.assertEqual(satisfies(ver, spec), expected)

    def test_prerelease_rules(self):
        # Ön-sürüm varsayılan olarak normal aralıkla eşleşmez
        self.assertFalse(satisfies("1.2.3-alpha.1", ">=1.0.0,<2.0.0"))
        self.assertFalse(satisfies("1.2.3-alpha.1", "*"))
        self.assertFalse(satisfies("1.2.3-alpha.1", "^1.0.0"))

        # pre=True verildiğinde eşleşir
        self.assertTrue(satisfies("1.2.3-alpha.1", ">=1.0.0,<2.0.0", pre=True))
        # Ancak üst sınır (<2.0.0), 2.0.0'ın ön-sürümlerini pre=True olsa bile dışarıda bırakır
        self.assertFalse(satisfies("2.0.0-alpha.1", ">=1.0.0,<2.0.0", pre=True))

        # Aralık açıkça aynı (major, minor, patch) üzerinde ön-sürüm içeriyorsa eşleşir
        self.assertTrue(satisfies("1.2.3-beta.1", ">=1.2.3-alpha.1,<2.0.0"))
        self.assertTrue(satisfies("1.2.3", ">=1.2.3-alpha.1,<2.0.0"))
        # Farklı (major, minor, patch) üzerindeki ön-sürüm pre=False iken eşleşmez
        self.assertFalse(satisfies("1.2.4-alpha.1", ">=1.2.3-alpha.1,<2.0.0"))

    def test_max_satisfying(self):
        pool = ["0.5.0", "0.6.0-alpha.1", "0.6.0", "0.6.2", "0.7.0-rc.1", "0.7.0", "1.0.0"]
        self.assertEqual(max_satisfying(pool, ">=0.6.0,<0.7.0"), Version(0, 6, 2))
        self.assertEqual(max_satisfying(pool, "^0.6.0"), Version(0, 6, 2))
        self.assertIsNone(max_satisfying(pool, ">=2.0.0"))
        # Ön-sürüm yalnız pre=True veya açık ön-sürüm aralığında seçilir
        self.assertEqual(max_satisfying(["0.6.0-alpha.1", "0.6.0-beta.2"], ">=0.6.0-alpha.1"), Version.parse("0.6.0-beta.2"))
        self.assertIsNone(max_satisfying(["0.6.0-alpha.1", "0.6.0-beta.2"], ">=0.5.0"))
        self.assertEqual(max_satisfying(["0.6.0-alpha.1", "0.6.0-beta.2"], ">=0.5.0", pre=True), Version.parse("0.6.0-beta.2"))


if __name__ == "__main__":
    unittest.main()
