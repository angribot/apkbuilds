#!/usr/bin/env python3
from update import PACKAGES, update_source_archive

APKBUILD = PACKAGES / "tirith/APKBUILD"


def main(argv=None):
    update_source_archive(
        "sheeki03/tirith", APKBUILD, argv, origin="tirith",
        pagination="numbered", validate_local_first=True,
    )


if __name__ == "__main__":
    main()
