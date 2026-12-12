#!/usr/bin/env python3
from update import PACKAGES, update_source_archive

APKBUILD = PACKAGES / "cloudflared/APKBUILD"
CALVER = r"([0-9]{4}\.(?:[1-9]|1[0-2])\.(?:0|[1-9][0-9]*))"


def main(argv=None):
    update_source_archive(
        "cloudflare/cloudflared", APKBUILD, argv, origin="cloudflared",
        tag_pattern=CALVER, pagination="implicit-first",
        skip_non_string_tags=True, allow_no_eligible_release=True,
    )


if __name__ == "__main__":
    main()
