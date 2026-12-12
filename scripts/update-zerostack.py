#!/usr/bin/env python3
from update import PACKAGES, update_source_archive

APKBUILD = PACKAGES / "zerostack/APKBUILD"


def main(argv=None):
    update_source_archive("gi-dellav/zerostack", APKBUILD, argv)


if __name__ == "__main__":
    main()
