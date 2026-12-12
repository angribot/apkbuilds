#!/usr/bin/env python3
from update import PACKAGES, update_source_archive

APKBUILD = PACKAGES / "orbien/APKBUILD"
NUMBER = r"(?:0|[1-9][0-9]*)"


def main(argv=None):
    update_source_archive(
        "orbien-org/orbien", APKBUILD, argv, origin="orbien",
        tag_pattern=rf"v({NUMBER}\.{NUMBER}\.{NUMBER})",
        skip_non_string_tags=True, allow_no_eligible_release=True,
    )


if __name__ == "__main__":
    main()
