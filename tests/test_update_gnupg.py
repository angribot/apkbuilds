import hashlib
import importlib.util
import io
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

SPEC = importlib.util.spec_from_file_location(
    "update_gnupg", SCRIPTS / "update-gnupg.py"
)
assert SPEC is not None and SPEC.loader is not None
update = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update)

FAKE_GPG = """\
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

log = os.environ.get("FAKE_GPG_LOG")
if log:
    with open(log, "a") as handle:
        handle.write(" ".join(sys.argv[1:]) + "\\n")
if "--import" in sys.argv[1:]:
    raise SystemExit(0)
if Path(sys.argv[-1]).read_bytes() != Path(os.environ["FAKE_SOURCE"]).read_bytes() or Path(sys.argv[-2]).read_bytes() != b"signature":
    raise SystemExit(1)
status = os.environ.get("FAKE_GPG_STATUS", "")
if status:
    sys.stdout.write(status)
raise SystemExit(int(os.environ.get("FAKE_GPG_EXIT", "0")))
"""

PINNED_FINGERPRINT = "6DAA6E64A76D2840571B4902528897B826403ADA"
UNPINNED_FINGERPRINT = "1234567890ABCDEF1234567890ABCDEF12345678"


def validsig(fingerprint):
    return (
        f"[GNUPG:] VALIDSIG {fingerprint} 2026-01-01 1767225600 0 4 0 1 10 00 "
        f"{fingerprint}\n"
    )


class UpdateGnupgTest(unittest.TestCase):
    def test_newest_eligible_version_ignores_ineligible_files(self):
        index = '<a href="gnupg-2.5.9.tar.bz2">x</a><a href="gnupg-2.5.10.tar.bz2">x</a><a href="gnupg-2.6.0-beta.tar.bz2">x</a>'
        self.assertEqual(update.newest_eligible_version(index), "2.5.10")

    def test_update_resets_revision_and_checksum(self):
        text = "pkgver=2.4.9\npkgrel=3\n" + "a" * 128 + "  gnupg-2.4.9.tar.bz2\n"
        result = update.updated_apkbuild(text + "\tlibksba-dev>=1.7.0\n", "2.5.21", "b" * 128, "1.8.0")
        self.assertIn("\tlibksba-dev>=1.8.0\n", result)
        self.assertIn("pkgver=2.5.21\npkgrel=0", result)
        self.assertIn("b" * 128 + "  gnupg-2.5.21.tar.bz2", result)

    def test_update_rejects_missing_checksum(self):
        with self.assertRaisesRegex(ValueError, "source checksum"):
            update.updated_apkbuild("pkgver=2.4.9\npkgrel=0\n", "2.5.21", "b" * 128, "1.8.0")


def archive(name, data, mode):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode) as tar:
        member = tarfile.TarInfo(name)
        member.size = len(data)
        tar.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


class GnupgAuthenticationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        fake_bin = Path(directory.name) / "bin"
        fake_bin.mkdir()
        gpg = fake_bin / "gpg"
        gpg.write_text(FAKE_GPG)
        gpg.chmod(gpg.stat().st_mode | stat.S_IXUSR)
        self.log = Path(directory.name) / "gpg.log"
        self.env = {
            "PATH": os.pathsep.join([str(fake_bin), os.environ["PATH"]]),
            "FAKE_GPG_LOG": str(self.log),
            "FAKE_GPG_STATUS": validsig(PINNED_FINGERPRINT),
            "FAKE_GPG_EXIT": "0",
        }
        self.apkbuild = Path(directory.name) / "APKBUILD"
        self.source = archive("gnupg-2.5.21/configure.ac", b"NEED_KSBA_VERSION=1.8.0\n", "w:bz2")
        self.env["FAKE_SOURCE"] = str(self.apkbuild.with_name("source"))
        Path(self.env["FAKE_SOURCE"]).write_bytes(b"source")
        self.versions = {"x86_64": "1.8.0-r0", "aarch64": "1.10.0-r1"}
        self.original = "pkgver=2.4.9\npkgrel=3\n\tlibksba-dev\n" + "a" * 128 + "  gnupg-2.4.9.tar.bz2\n"
        self.apkbuild.write_text(self.original)

    def run_update(self, argv=()):
        Path(self.env["FAKE_SOURCE"]).write_bytes(self.source)
        responses = {
            "https://gnupg.org/ftp/gcrypt/gnupg/": b'<a href="gnupg-2.5.21.tar.bz2">release</a>',
            "https://gnupg.org/ftp/gcrypt/gnupg/gnupg-2.5.21.tar.bz2": self.source,
            "https://gnupg.org/ftp/gcrypt/gnupg/gnupg-2.5.21.tar.bz2.sig": b"signature",
        }
        for arch, version in self.versions.items():
            index = f"P:libksba-dev\nV:{version}\nA:{arch}\n\n".encode()
            responses[f"https://dl-cdn.alpinelinux.org/alpine/edge/main/{arch}/APKINDEX.tar.gz"] = archive("APKINDEX", index, "w:gz")
        with mock.patch.object(update, "APKBUILD", self.apkbuild), \
                mock.patch.object(update, "download", side_effect=responses.__getitem__), \
                mock.patch.object(sys, "argv", ["update-gnupg.py", *argv]), \
                mock.patch.dict(os.environ, self.env), redirect_stdout(io.StringIO()):
            update.main()

    def test_defers_until_both_architectures_supply_libksba(self):
        for arch in self.versions:
            with self.subTest(arch=arch), mock.patch.dict(self.versions, {arch: "1.7.0-r9"}):
                with redirect_stderr(io.StringIO()) as log:
                    self.run_update()
                self.assertEqual(self.apkbuild.read_text(), self.original)
                self.assertIn("libksba-dev>=1.8.0", log.getvalue())
                self.assertIn(arch, log.getvalue())

    def test_rejects_unknown_ksba_requirement(self):
        self.source = archive("gnupg-2.5.21/configure.ac", b"NEED_KSBA_VERSION=$min\n", "w:bz2")
        with self.assertRaisesRegex(ValueError, "NEED_KSBA_VERSION"):
            self.run_update()
        self.assertEqual(self.apkbuild.read_text(), self.original)

    def test_invalid_index_is_an_error_even_when_other_arch_is_behind(self):
        self.versions = {"x86_64": "1.7.0-r0", "aarch64": "invalid"}
        with self.assertRaisesRegex(ValueError, "libksba-dev.*aarch64"):
            self.run_update(["--check"])
        self.assertEqual(self.apkbuild.read_text(), self.original)

    def test_rejects_ambiguous_libksba_versions(self):
        for version in ("1.7.0-r0\nV:1.8.0-r0", "1.8.0-r0\nA:x86_64\n\nP:libksba-dev\nV:1.7.0-r0"):
            with self.subTest(version=version):
                self.versions["x86_64"] = version
                with self.assertRaisesRegex(ValueError, "libksba-dev.*x86_64"):
                    self.run_update()
                self.assertEqual(self.apkbuild.read_text(), self.original)

    def test_main_updates_checksums_only_after_authentication(self):
        self.run_update()
        self.assertEqual(
            self.apkbuild.read_text(),
            "pkgver=2.5.21\npkgrel=0\n\tlibksba-dev>=1.8.0\n"
            + hashlib.sha512(self.source).hexdigest() + "  gnupg-2.5.21.tar.bz2\n",
        )
        self.assertIn("--verify", self.log.read_text())

    def test_main_leaves_apkbuild_unchanged_when_authentication_fails(self):
        self.env["FAKE_GPG_STATUS"] = validsig(UNPINNED_FINGERPRINT)
        with self.assertRaisesRegex(ValueError, "untrusted release signer"):
            self.run_update()
        self.assertEqual(self.apkbuild.read_text(), self.original)

    def test_check_authenticates_without_writing_an_available_update(self):
        with self.assertRaisesRegex(SystemExit, "update available: 2.5.21"):
            self.run_update(["--check"])
        self.assertEqual(self.apkbuild.read_text(), self.original)
        self.assertIn("--verify", self.log.read_text())

    def verify_with_gpg(self, status="", exit_code=0):
        self.env["FAKE_GPG_STATUS"] = status
        self.env["FAKE_GPG_EXIT"] = str(exit_code)
        with mock.patch.dict(os.environ, self.env):
            return update.verify(b"source", b"signature")

    def test_imports_the_checked_in_release_key(self):
        self.verify_with_gpg(validsig(PINNED_FINGERPRINT))

        invocations = self.log.read_text().splitlines()
        keyring = str(SCRIPTS.parent / "keys" / "gnupg-release.asc")
        self.assertTrue(any("--import" in line for line in invocations), invocations)
        self.assertTrue(any(keyring in line for line in invocations), invocations)

    def test_accepts_signature_from_pinned_fingerprint(self):
        self.assertIsNone(self.verify_with_gpg(validsig(PINNED_FINGERPRINT)))

    def test_rejects_signature_from_unpinned_fingerprint(self):
        with self.assertRaisesRegex(ValueError, "untrusted release signer") as caught:
            self.verify_with_gpg(validsig(UNPINNED_FINGERPRINT))

        self.assertIn(UNPINNED_FINGERPRINT, str(caught.exception))

    def test_rejects_any_unpinned_signer_in_a_multisigner_signature(self):
        status = validsig(PINNED_FINGERPRINT) + validsig(UNPINNED_FINGERPRINT)

        with self.assertRaisesRegex(ValueError, "untrusted release signer"):
            self.verify_with_gpg(status)

    def test_rejects_status_without_a_valid_signature(self):
        with self.assertRaisesRegex(ValueError, "untrusted release signer"):
            self.verify_with_gpg("[GNUPG:] NEWSIG\n")

    def test_propagates_gpg_failure(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify_with_gpg(validsig(PINNED_FINGERPRINT), exit_code=1)


if __name__ == "__main__":
    unittest.main()
