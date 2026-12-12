#!/bin/sh
# shellcheck disable=SC1091

set -eu
. scripts/lib.sh

restores_published_origin() {
  subject=$(git log -1 --format=%s refs/remotes/origin/gh-pages) || return 1
  printf '%s\n' "$subject" | grep -Eq '^Publish [0-9a-f]{40}$' || return 1
  revision=${subject#Publish }
  git merge-base --is-ancestor "$revision" "$BASE_SHA" || return 1
  git diff --quiet "$revision" -- "packages/$1/"
}

git diff --no-renames --name-only "$BASE_SHA" -- packages/ > "$RUNNER_TEMP/changed-files"
status=0
for origin in $(changed_origins "$RUNNER_TEMP/changed-files"); do
  apkbuild="packages/$origin/APKBUILD"
  previous="$RUNNER_TEMP/$origin-APKBUILD"
  if ! git show "$BASE_SHA:$apkbuild" > "$previous" 2>/dev/null; then
    continue
  fi
  old=$(apkbuild_field pkgver "$previous")-r$(apkbuild_field pkgrel "$previous")
  new=$(apkbuild_field pkgver "$apkbuild")-r$(apkbuild_field pkgrel "$apkbuild")
  case $(apk version -t "$new" "$old") in
    '>') continue ;;
    '<') restores_published_origin "$origin" && continue ;;
  esac
  echo "$origin must increase pkgver or pkgrel: $old -> $new" >&2
  status=1
done
exit "$status"
