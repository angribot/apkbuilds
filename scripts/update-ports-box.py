#!/usr/bin/env python3
from update import PACKAGES, update_source_archive

APKBUILD = PACKAGES / "ports-box/APKBUILD"


def main(argv=None):
    update_source_archive("Yuu518/ports-box", APKBUILD, argv, tag_prefix="")


if __name__ == "__main__":
    main()
