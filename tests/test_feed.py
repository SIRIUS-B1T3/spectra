import hashlib
import http.server
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spectra.core.semver import Version
from spectra.dist import feed, home, official


class _ServerBox:
    def __init__(self, handler_cls):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self.httpd.server_address[1]
        self.netloc = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.netloc}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FeedAndHomeTests(unittest.TestCase):
    def setUp(self):
        self._orig_env = {
            k: os.environ.get(k)
            for k in (
                "SPECTRA_HOME",
                "SPECTRA_OWNER",
                "SPECTRA_FEED_CORE",
                "SPECTRA_FEED_DEVKIT",
                "SPECTRA_GITHUB_TOKEN",
                "GITHUB_TOKEN",
            )
        }
        self._orig_token_hosts = set(feed.TOKEN_HOSTS)
        self._orig_owner = official.GITHUB_OWNER
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["SPECTRA_HOME"] = str(self.tmp / "home")
        for k in (
            "SPECTRA_OWNER",
            "SPECTRA_FEED_CORE",
            "SPECTRA_FEED_DEVKIT",
            "SPECTRA_GITHUB_TOKEN",
            "GITHUB_TOKEN",
        ):
            os.environ.pop(k, None)

    def tearDown(self):
        feed.TOKEN_HOSTS = self._orig_token_hosts
        official.GITHUB_OWNER = self._orig_owner
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _start_server(self, routes: dict[str, tuple[int, dict[str, str], bytes]], seen: list | None = None):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if seen is not None:
                    seen.append((self.path, dict(self.headers)))
                if self.path not in routes:
                    self.send_response(404)
                    self.end_headers()
                    return
                code, hdrs, body = routes[self.path]
                self.send_response(code)
                for hk, hv in hdrs.items():
                    self.send_header(hk, hv)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = _ServerBox(H)
        self.addCleanup(srv.close)
        return srv

    def test_01_download_hash_ok_atomic_no_temp_left(self):
        payload = b"spectra-release-binary-content"
        digest = hashlib.sha256(payload).hexdigest()
        srv = self._start_server({"/pkg.bin": (200, {}, payload)})
        out_dir = self.tmp / "dl_ok"
        dest = out_dir / "pkg.bin"
        got = feed.download(f"{srv.url}/pkg.bin", dest, sha256=digest)
        self.assertEqual(got, dest)
        self.assertEqual(dest.read_bytes(), payload)
        self.assertEqual([p.name for p in out_dir.iterdir()], ["pkg.bin"])

    def test_02_download_hash_mismatch_leaves_no_file(self):
        payload = b"tampered-content"
        wrong = "0" * 64
        srv = self._start_server({"/bad.bin": (200, {}, payload)})
        out_dir = self.tmp / "dl_bad"
        dest = out_dir / "bad.bin"
        with self.assertRaises(feed.FeedError):
            feed.download(f"{srv.url}/bad.bin", dest, sha256=wrong)
        self.assertFalse(dest.exists())
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_03_download_and_http_get_size_limit(self):
        payload = b"A" * 4096
        digest = hashlib.sha256(payload).hexdigest()
        srv = self._start_server({"/big.bin": (200, {}, payload)})
        with self.assertRaises(feed.FeedError):
            feed.http_get(f"{srv.url}/big.bin", max_bytes=1024)
        out_dir = self.tmp / "dl_big"
        with self.assertRaises(feed.FeedError):
            feed.download(f"{srv.url}/big.bin", out_dir / "big.bin", sha256=digest, max_bytes=1024)
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_04_file_scheme_works_and_disallowed_schemes_rejected(self):
        f = self.tmp / "local.json"
        f.write_text('{"ok": true}', encoding="utf-8")
        self.assertEqual(feed.get_json(f.as_uri()), {"ok": True})
        for bad_url in ("ftp://example.com/a", "gopher://example.com/1", "javascript:alert(1)"):
            with self.subTest(url=bad_url):
                with self.assertRaises(feed.FeedError):
                    feed.http_get(bad_url)

    def test_05_redirect_to_different_host_drops_authorization(self):
        seen_a: list = []
        seen_b: list = []
        srv_b = self._start_server({"/asset": (200, {}, b"secret-free-asset")}, seen=seen_b)
        srv_a = self._start_server(
            {"/release": (302, {"Location": f"{srv_b.url}/asset"}, b"")},
            seen=seen_a,
        )
        feed.TOKEN_HOSTS = {srv_a.netloc}
        os.environ["SPECTRA_GITHUB_TOKEN"] = "top-secret-token"

        data = feed.http_get(f"{srv_a.url}/release")
        self.assertEqual(data, b"secret-free-asset")
        self.assertEqual(len(seen_a), 1)
        self.assertEqual(len(seen_b), 1)
        # Sunucu A Authorization almalı, yönlendirilen Sunucu B ASLA almamalı
        hdrs_a = {k.lower(): v for k, v in seen_a[0][1].items()}
        hdrs_b = {k.lower(): v for k, v in seen_b[0][1].items()}
        self.assertEqual(hdrs_a.get("authorization"), "Bearer top-secret-token")
        self.assertNotIn("authorization", hdrs_b)

    def test_06_token_not_sent_to_non_token_host(self):
        seen: list = []
        srv = self._start_server({"/pub": (200, {}, b"hello")}, seen=seen)
        os.environ["SPECTRA_GITHUB_TOKEN"] = "do-not-leak"
        self.assertEqual(feed.http_get(f"{srv.url}/pub"), b"hello")
        hdrs = {k.lower(): v for k, v in seen[0][1].items()}
        self.assertNotIn("authorization", hdrs)

    def test_07_parse_sums_formats_and_invalid_lines(self):
        h1 = "A" * 64
        h2 = "0123456789abcdef" * 4
        txt = f"# yorum\n\n{h1}  spectra-0.6.0.whl\n{h2} *spectra_devkit-0.1.0.whl\n"
        parsed = feed.parse_sums(txt)
        self.assertEqual(
            parsed,
            {
                "spectra-0.6.0.whl": h1.lower(),
                "spectra_devkit-0.1.0.whl": h2,
            },
        )
        for bad in ("not-a-hash  file.whl", "abc  file.whl", "g" * 64 + "  file.whl"):
            with self.subTest(bad=bad):
                with self.assertRaises(feed.FeedError):
                    feed.parse_sums(bad)

    def test_08_zip_slip_five_bad_paths_leave_dest_empty(self):
        bad_names = ["../x", "/abs", "C:/x", "a\\..\\b", "a/../../x"]
        for idx, bad_name in enumerate(bad_names):
            with self.subTest(bad_name=bad_name):
                zp = self.tmp / f"slip_{idx}.zip"
                dest = self.tmp / f"slip_dest_{idx}"
                with zipfile.ZipFile(zp, "w") as zf:
                    zf.writestr("good.txt", b"should-not-be-written")
                    zf.writestr(bad_name, b"evil")
                with self.assertRaises(feed.FeedError):
                    feed.safe_extract_zip(zp, dest)
                self.assertFalse(dest.exists())

    def test_09_zip_symlink_and_count_and_size_limits(self):
        # Sembolik bağ reddedilir
        z_sym = self.tmp / "sym.zip"
        with zipfile.ZipFile(z_sym, "w") as zf:
            zi = zipfile.ZipInfo("link")
            zi.create_system = 3
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, "/etc/passwd")
        with self.assertRaises(feed.FeedError):
            feed.safe_extract_zip(z_sym, self.tmp / "sym_out")
        self.assertFalse((self.tmp / "sym_out").exists())

        # Dosya sayısı ve toplam boyut sınırı
        z_lim = self.tmp / "lim.zip"
        with zipfile.ZipFile(z_lim, "w") as zf:
            for i in range(5):
                zf.writestr(f"f{i}.txt", b"x" * 100)
        with self.assertRaises(feed.FeedError):
            feed.safe_extract_zip(z_lim, self.tmp / "lim_cnt", max_files=3)
        with self.assertRaises(feed.FeedError):
            feed.safe_extract_zip(z_lim, self.tmp / "lim_sz", max_total=250)
        # Geçerli sınırla açılır
        ok_dest = self.tmp / "lim_ok"
        feed.safe_extract_zip(z_lim, ok_dest, max_files=10, max_total=1000)
        self.assertEqual((ok_dest / "f0.txt").read_bytes(), b"x" * 100)

    def test_10_parse_releases_channels_and_order(self):
        raw = [
            {"tag_name": "v0.5.0", "draft": False, "prerelease": False, "assets": [{"name": "a.whl", "browser_download_url": "https://x/a"}]},
            {"tag_name": "v0.7.0-rc.1", "draft": False, "prerelease": True, "assets": []},
            {"tag_name": "v0.6.0", "draft": True, "prerelease": False, "assets": []},
            {"tag_name": "not-semver", "draft": False, "prerelease": False, "assets": []},
            {"tag_name": "v0.6.1", "draft": False, "prerelease": False, "assets": []},
        ]
        stable = feed.parse_releases(raw, channel="stable")
        self.assertEqual([r.version for r in stable], [Version(0, 6, 1), Version(0, 5, 0)])
        self.assertEqual(stable[1].assets, {"a.whl": "https://x/a"})

        beta = feed.parse_releases(raw, channel="beta")
        self.assertEqual(
            [r.version for r in beta],
            [Version.parse("0.7.0-rc.1"), Version(0, 6, 1), Version(0, 5, 0)],
        )

    def test_11_owner_priority_and_corrupt_config(self):
        # Hiçbiri yoksa NotConfigured
        with self.assertRaises(home.NotConfigured):
            home.owner()

        # Bozuk config.json → {}
        cfg_p = home.user_config_path()
        cfg_p.parent.mkdir(parents=True, exist_ok=True)
        cfg_p.write_text("{bozuk json", encoding="utf-8")
        self.assertEqual(home.load_user_config(), {})

        # official < config < env
        official.GITHUB_OWNER = "official-org"
        self.assertEqual(home.owner(), "official-org")

        home.save_user_config({"owner": "cfg-org"})
        self.assertEqual(home.owner(), "cfg-org")

        os.environ["SPECTRA_OWNER"] = "env-org"
        self.assertEqual(home.owner(), "env-org")

    def test_12_feed_url_override_and_default(self):
        os.environ["SPECTRA_OWNER"] = "SIRIUS-B1T3"
        self.assertEqual(
            home.feed_url("devkit"),
            "https://api.github.com/repos/SIRIUS-B1T3/spectra-devkit/releases",
        )
        self.assertEqual(
            home.default_registries(),
            ["https://sirius-b1t3.github.io/spectra-modules/"],
        )
        os.environ["SPECTRA_FEED_DEVKIT"] = "http://127.0.0.1:9999/releases"
        self.assertEqual(home.feed_url("devkit"), "http://127.0.0.1:9999/releases")
        with self.assertRaises(ValueError):
            home.feed_url("unknown")


if __name__ == "__main__":
    unittest.main()
