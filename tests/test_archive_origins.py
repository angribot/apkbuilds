import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib import import_module
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import update


class ArchiveOriginsTest(unittest.TestCase):
    def run_origin(self, repository, current, pages, expected=None, *, check=False):
        origin = repository.split("/")[1]
        updater = import_module(f"update-{origin}")
        self.assertEqual(updater.APKBUILD, SCRIPTS.parent / "packages" / origin / "APKBUILD")
        api = f"https://api.github.com/repos/{repository}/releases?per_page=100"
        tags = f"https://github.com/{repository}/archive/refs/tags"
        responses = {}
        for suffix, releases in pages.items():
            responses[api + suffix] = json.dumps([
                tag if isinstance(tag, dict) else {"tag_name": tag} for tag in releases
            ]).encode()
        source = b"source archive"
        if expected:
            responses[f"{tags}/{expected}.tar.gz"] = source

        def build(version, revision, prefix, digest):
            return (
                f"pkgver={version}\npkgrel={revision}\n"
                f'source="{origin}-$pkgver.tar.gz::{tags}/{prefix}$pkgver.tar.gz\n\t{origin}.initd\n\t"\n'
                f'sha512sums="\n{digest}  {origin}-{version}.tar.gz\n'
                + "b" * 128 + f'  {origin}.initd\n"\n'
            )

        prefix = "" if origin == "cloudflared" else "v"
        original = build(current, 4, prefix, "a" * 128)
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            apkbuild = Path(directory) / "APKBUILD"
            if origin in ("ports-box", "zerostack"):
                apkbuild = Path(directory) / origin / "APKBUILD"
                apkbuild.parent.mkdir()
            apkbuild.write_text(original)
            download = mock.Mock(side_effect=responses.__getitem__)
            with mock.patch.object(updater, "APKBUILD", apkbuild), \
                    mock.patch.object(update, "download", download), \
                    redirect_stdout(stdout):
                try:
                    updater.main(["--check"] if check else [])
                finally:
                    self.assertEqual(download.call_args_list, [mock.call(url) for url in responses])
            version = expected.removeprefix("v") if expected else current
            self.assertEqual(stdout.getvalue(), version + "\n")
            expected_text = original
            if expected:
                prefix = expected.removesuffix(version)
                expected_text = build(version, 0, prefix, hashlib.sha512(source).hexdigest())
            self.assertEqual(apkbuild.read_text(), expected_text)

    def test_updates_each_origin_from_its_upstream_archive(self):
        cases = [
            ("Yuu518/ports-box", "0.1.3", ["0.3.0", "0.2.0", "v0.4.0"], "0.3.0"),
            ("gi-dellav/zerostack", "1.7.2", ["v1.7.3", "1.8.0"], "v1.7.3"),
            ("orbien-org/orbien", "3.1.0", [
                "v3.9.0", "v3.10.0", "v3.2.10", "v4.0.0-rc1", "v04.1.0", "v1٢.2.3", None, "4.0.0",
            ], "v3.10.0"),
            ("cloudflare/cloudflared", "2026.7.3", [
                "2026.10.0", "2026.9.2", "2026.011.3", "v2026.11.0", "2026.12.0-rc1", "2026.13.0", None,
            ], "2026.10.0"),
        ]
        for repository, current, tags, expected in cases:
            with self.subTest(repository=repository):
                self.run_origin(repository, current, {"": tags}, expected)

    def test_tirith_validates_pkgver_before_requesting_releases(self):
        tirith = import_module("update-tirith")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "APKBUILD"
            original = "pkgrel=1\n"
            path.write_text(original)
            with mock.patch.object(tirith, "APKBUILD", path), \
                    mock.patch.object(update, "download", return_value=b"[]") as download:
                with self.assertRaisesRegex(ValueError, "pkgver not found"):
                    tirith.main([])
                download.assert_not_called()
            self.assertEqual(path.read_text(), original)

    def test_tirith_paginates_past_threat_database_releases(self):
        first = [f"threatdb-{number}-1" for number in range(100)]
        self.run_origin("sheeki03/tirith", "0.3.3", {
            "&page=1": first,
            "&page=2": ["v0.3.4", "v1.0.0-rc1", "threatdb-latest"],
        }, "v0.3.4")

    def test_tirith_fetches_all_pages_before_validating_tags(self):
        pages = {"&page=1": [None] * 100, "&page=2": []}
        with self.assertRaises(TypeError):
            self.run_origin("sheeki03/tirith", "0.3.3", pages)

    def test_cloudflared_searches_all_pages_for_the_newest_eligible_upstream_release(self):
        first = [f"2025.1.{patch}" for patch in range(100)]
        self.run_origin("cloudflare/cloudflared", "2025.1.0", {
            "": first, "&page=2": ["2026.2.0"],
        }, "2026.2.0")

    def test_no_upgrade_skips_download_and_preserves_apkbuild(self):
        self.run_origin("sheeki03/tirith", "0.3.3", {"&page=1": ["v0.3.3"]})
        self.run_origin("orbien-org/orbien", "3.1.0", {"": ["v3.1.0", "v3.0.0"]}, check=True)
        self.run_origin("cloudflare/cloudflared", "2026.8.2", {"": ["2026.8.2", "2026.7.3"]}, check=True)

    def test_optional_updates_tolerate_no_eligible_release(self):
        for repo, current, tag in [
            ("orbien-org/orbien", "3.1.0", "v3.2.0"),
            ("cloudflare/cloudflared", "2026.8.2", "2026.10.0"),
        ]:
            with self.subTest(repository=repo):
                releases = ["nightly", tag + "-rc1", {"tag_name": tag, "prerelease": True},
                            {"tag_name": tag, "draft": True}]
                self.run_origin(repo, current, {"": releases}, check=True)
