## Agent skills

### Issue tracker

Issues live as GitHub issues in `angribot/apkbuilds`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Commits and pull requests

Use Conventional Commits for commit subjects and PR titles: `type: description`
or `type(scope): description`, for example `fix(updater): preserve tag validation order`.
Write the PR title as the final commit subject; GitHub uses it for squash merges.

## Package documentation

When adding a package origin under `packages/`, add its installable packages to the README's Available packages table in the same change.
