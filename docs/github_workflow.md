# GitHub Workflow

This repo uses stable delivery IDs from [issue_tracker.md](issue_tracker.md) to
keep GitHub issues, milestones, pull requests, and the publish path tied to the
shipped release line.

## CI And Image Publish

- `ci.yml` runs backend coverage, frontend checks and a frontend build on pull
  requests and pushes to `main` or `release/**`. None creates a release image.
- `release.yml` runs only for version tag pushes. A new, matching stable
  `vX.Y.Z` must pass validation and the same CI on the tagged commit. Then the
  workflow publishes one amd64/arm64 image as `:X.Y.Z` and `:latest` and
  creates the GitHub Release. Pushing to `main` does not publish either.
- GitHub Pages deployment is separate from software releases; its main-branch
  behavior is unchanged.

Follow the [release checklist](release_process.md) before pushing any release tag.

## ID Rules

Two ID families:

- release-bound implementation slices: `S0` through `S13`
- deferred follow-up items: `POST-200-*` and `POST-210-*`

Every scoped issue or PR should reference at least one primary ID.

Recommended title format:

- Issue: `[S13] Final shell consolidation and test cleanup`
- PR: `[POST-210-003] Add notification history replay to Traps page`

## Branch Naming

- `release/s13-shell-consolidation`
- `post-200/post-200-003-bundle-import-export`
- `post-210/post-210-003-history-replay`

## Labels

Recommended groups:

- type: `type:feature`, `type:fix`, `type:docs`, `type:release`
- area: `area:backend`, `area:frontend`, `area:docs`, `area:runtime`, `area:packaging`
- release: `release:2.0.x` or `release:post-2.0`

## Milestones

- `v2.0.x`
- `post-v2.0.x`

Each issue belongs to one milestone only.

## Pull Requests

Pull requests should:

1. reference the primary ID in the title and body
2. list the verification steps that were actually run
3. call out docs or changelog updates when behavior changed
4. use `.github/pull_request_template.md`

Do not mark a tracker item `Done` until code, docs, and verification have all
landed together.
