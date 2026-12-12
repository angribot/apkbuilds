"""Shared mechanisms and source archive workflow for Alpine package updaters."""

import argparse
import hashlib
import json
import os
import re
import urllib.request
from itertools import count
from pathlib import Path
from typing import Literal, NamedTuple, Optional

PACKAGES = Path(__file__).resolve().parents[1] / "packages"
Pagination = Literal["numbered", "implicit-first"]


class ArchAsset(NamedTuple):
    """An architecture-specific upstream release asset."""

    arch: str
    name: str


class CandidateRelease(NamedTuple):
    """A candidate upstream release with its version and architecture assets."""

    version_key: tuple[int, ...]
    version: str
    assets: dict[str, dict]


def download(url):
    """Download *url* once, returning the response body."""
    headers = {"User-Agent": "apkbuilds-updater"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def bump_apkbuild_version(text, version):
    """Update pkgver and reset pkgrel in APKBUILD *text*."""
    text = re.sub(r"^pkgver=.*$", f"pkgver={version}", text, count=1, flags=re.MULTILINE)
    text = re.sub(r"^pkgrel=.*$", "pkgrel=0", text, count=1, flags=re.MULTILINE)
    return text


def version_key(version):
    """Parse *version* into a comparable tuple of integers."""
    return tuple(map(int, version.split(".")))


def declared_version(text):
    """Extract the declared pkgver from APKBUILD *text*."""
    match = re.search(r"^pkgver=(\d+\.\d+\.\d+)$", text, re.MULTILINE)
    if not match:
        raise ValueError("pkgver not found")
    return match.group(1)


def github_releases(repository, pagination: Optional[Pagination]):
    url = f"https://api.github.com/repos/{repository}/releases?per_page=100"
    numbered = pagination == "numbered"

    def iter_releases():
        for page in count(1):
            suffix = f"&page={page}" if numbered or page > 1 else ""
            batch = json.loads(download(url + suffix))
            if pagination and not isinstance(batch, list):
                if numbered:
                    raise ValueError("invalid upstream releases response")
                raise ValueError("unexpected GitHub releases response")
            yield from batch
            if not pagination or len(batch) < 100:
                return

    return list(iter_releases()) if numbered else iter_releases()


def newest_eligible_release(releases, pattern, *, skip_non_string_tags=False):
    best = None
    best_key = ()
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name", "")
        if skip_non_string_tags and not isinstance(tag, str):
            continue
        if match := re.fullmatch(pattern, tag):
            key = version_key(match.group(1))
            if key > best_key:
                best_key = key
                best = match.group(1), tag
    return best


def update_source_archive(
    repository, apkbuild, argv=None, *, origin=None, tag_prefix="v", tag_pattern=None,
    pagination: Optional[Pagination] = None, skip_non_string_tags=False,
    allow_no_eligible_release=False, validate_local_first=False,
):
    """Pin an eligible upstream release. Custom tag patterns capture the version in group 1."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = apkbuild.read_text()
    declared = declared_version(text) if validate_local_first else None
    releases = github_releases(repository, pagination)
    pattern = tag_pattern or rf"{re.escape(tag_prefix)}(\d+\.\d+\.\d+)"
    best = newest_eligible_release(releases, pattern, skip_non_string_tags=skip_non_string_tags)
    if not best and not allow_no_eligible_release:
        raise ValueError("no eligible upstream releases found")
    if declared is None:
        declared = declared_version(text)
    if not best or version_key(best[0]) <= version_key(declared):
        print(declared)
        return

    version, tag = best
    tags = f"https://github.com/{repository}/archive/refs/tags"
    source = download(f"{tags}/{tag}.tar.gz")
    digest = hashlib.sha512(source).hexdigest()
    if args.check:
        raise SystemExit(f"update available: {version}")

    origin = origin or apkbuild.parent.name
    text = bump_apkbuild_version(text, version)
    text = text.replace(
        f"{tags}/v$pkgver.tar.gz", f"{tags}/{tag_prefix}$pkgver.tar.gz",
    )
    pattern = rf"^[0-9a-f]{{128}}  {re.escape(origin)}-{re.escape(declared)}\.tar\.gz$"
    text, count = re.subn(
        pattern, f"{digest}  {origin}-{version}.tar.gz", text,
        count=1, flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError("source checksum not found")
    apkbuild.write_text(text)
    print(version)


def verified_sha512(data, github_digest):
    """Verify *data* against *github_digest* and return its sha512 hex string."""
    match = re.fullmatch(r"sha256:([0-9a-f]{64})", github_digest or "")
    if not match:
        raise ValueError("invalid GitHub asset digest")
    if hashlib.sha256(data).hexdigest() != match.group(1):
        raise ValueError("GitHub asset digest mismatch")
    return hashlib.sha512(data).hexdigest()
