#!/usr/bin/env python3
import argparse
import hashlib
import io
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from update import bump_apkbuild_version, declared_version, download, version_key

BASE = "https://gnupg.org/ftp/gcrypt/gnupg"
KSBA_VERSION = r"\d+\.\d+\.\d+"
FINGERPRINTS = {
    "6DAA6E64A76D2840571B4902528897B826403ADA",
    "AC8E115BF73E2D8D47FA9908E98E9B2D19C6C8BD",
    "3B761AE4E63BF3519CE7D63BECB664CBE1332EEF",
    "02F38DFF731FF97CB039A1DA549E695E905BA208",
    "1493269DE61F124AA69A316E3ADF34EBDBB200A4",
}
ROOT = Path(__file__).resolve().parents[1]
APKBUILD = ROOT / "packages/gnupg/APKBUILD"
KEYRING = ROOT / "keys/gnupg-release.asc"


def newest_eligible_version(index):
    versions = set(re.findall(r'href="gnupg-(\d+\.\d+\.\d+)\.tar\.bz2"', index))
    if not versions:
        raise ValueError("no eligible upstream releases found")
    return max(versions, key=version_key)


def archive_text(data, name):
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        member = archive.getmember(name)
        if not member.isfile():
            raise ValueError(f"expected regular file: {name}")
        stream = archive.extractfile(member)
        if stream is None:
            raise ValueError(f"cannot read {name}")
        return stream.read().decode()


def required_ksba(source, version):
    configure = archive_text(source, f"gnupg-{version}/configure.ac")
    values = re.findall(r"^NEED_KSBA_VERSION=(.*)$", configure, re.MULTILINE)
    if len(values) != 1 or not re.fullmatch(KSBA_VERSION, values[0]):
        raise ValueError("invalid NEED_KSBA_VERSION in configure.ac")
    return values[0]


def edge_ksba(arch):
    url = f"https://dl-cdn.alpinelinux.org/alpine/edge/main/{arch}/APKINDEX.tar.gz"
    index = archive_text(download(url), "APKINDEX")
    records = [r for r in index.split("\n\n") if "P:libksba-dev" in r.splitlines()]
    if len(records) != 1:
        raise ValueError(f"expected one libksba-dev entry for {arch}")
    lines = records[0].splitlines()
    fields = dict(line.split(":", 1) for line in lines)
    match = re.fullmatch(rf"({KSBA_VERSION})-r\d+", fields.get("V", ""))
    if len(fields) != len(lines) or not match or fields.get("A") != arch:
        raise ValueError(f"invalid libksba-dev entry for {arch}")
    return match[1]


def updated_apkbuild(text, version, digest, minimum):
    old = declared_version(text)
    text = bump_apkbuild_version(text, version)
    pattern = rf"^[0-9a-f]{{128}}  gnupg-{re.escape(old)}\.tar\.bz2$"
    replacement = f"{digest}  gnupg-{version}.tar.bz2"
    text, count = re.subn(pattern, replacement, text, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("source checksum not found")
    text, count = re.subn(
        r"^\tlibksba-dev(?:>=[\d.]+)?$", f"\tlibksba-dev>={minimum}", text, flags=re.MULTILINE
    )
    if count != 1:
        raise ValueError("expected one libksba-dev build dependency")
    return text


def verify(source, signature):
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory) / "home"
        home.mkdir(mode=0o700)
        source_path = Path(directory) / "source.tar.bz2"
        signature_path = Path(directory) / "source.sig"
        source_path.write_bytes(source)
        signature_path.write_bytes(signature)
        subprocess.run(
            ["gpg", "--batch", "--homedir", str(home), "--import", str(KEYRING)],
            check=True,
            capture_output=True,
        )
        result = subprocess.run(
            [
                "gpg",
                "--batch",
                "--homedir",
                str(home),
                "--status-fd",
                "1",
                "--verify",
                str(signature_path),
                str(source_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    signers = {
        line.split()[2]
        for line in result.stdout.splitlines()
        if line.startswith("[GNUPG:] VALIDSIG ")
    }
    if not signers or not signers <= FINGERPRINTS:
        raise ValueError(f"untrusted release signer: {signers}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = APKBUILD.read_text()
    version = newest_eligible_version(download(f"{BASE}/").decode())
    if version == declared_version(text):
        print(version)
        return
    source = download(f"{BASE}/gnupg-{version}.tar.bz2")
    signature = download(f"{BASE}/gnupg-{version}.tar.bz2.sig")
    verify(source, signature)
    minimum = required_ksba(source, version)
    available = {arch: edge_ksba(arch) for arch in ("x86_64", "aarch64")}
    if any(version_key(v) < version_key(minimum) for v in available.values()):
        print(f"gnupg: deferred {version}: requires libksba-dev>={minimum}", file=sys.stderr)
        for arch, found in available.items():
            print(f"  {arch}: {found}", file=sys.stderr)
        print(declared_version(text))
        return
    if args.check:
        raise SystemExit(f"update available: {version}")
    digest = hashlib.sha512(source).hexdigest()
    APKBUILD.write_text(updated_apkbuild(text, version, digest, minimum))
    print(version)


if __name__ == "__main__":
    main()
