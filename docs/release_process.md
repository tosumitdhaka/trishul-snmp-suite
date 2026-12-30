# Release Process

This checklist is the repo source of truth for cutting a release.

## 1. Lock Scope

Before bumping versions:

1. update [issue_tracker.md](issue_tracker.md) so included items are `Done`
2. confirm shipped scope still matches [roadmap.md](roadmap.md)
3. verify any deferred work is called out explicitly in docs and release notes

Do not cut a release while release-blocking issues remain open.

## 2. Bump Version Markers

Version markers that must stay aligned:

- tracked `.env.example` (never release from a private/local `.env`)
- `backend/app/core/config.py`
- `backend/app/__init__.py`
- `frontend/package.json` and both root version markers in `frontend/package-lock.json`
- `docker-compose.yml`
- standalone fallback in `install-trishul-snmp-suite.sh`
- `docs/changelog.md`

If the release changes packaging or startup behavior, also review:

- `Dockerfile`
- `docs/installation_guide.md`
- `docs/development_setup.md`
- the [installer migration instructions](installation_guide.md#upgrade-from-1x)

## 3. Update Release Notes

Add a new section to [changelog.md](changelog.md) with:

- release date
- major architecture or behavior changes
- new API or UI changes
- migration notes
- fixes

## 4. Verify The Tree

Run the full test suite from the repo root:

```bash
.venv/bin/python -m pytest backend/ -q
```

Expected result: the full backend suite passes. Do not pin release docs to a
fixed pass count because the suite grows over time.

Run the backend coverage gate:

```bash
.venv/bin/python scripts/check_backend_coverage.py
```

Build the frontend and verify it compiles cleanly:

```bash
npm --prefix frontend run build
```

For packaging or deployment changes, also build and verify the container:

```bash
docker build -t trishul-snmp-suite-local:rc .
```

## 5. Manual Smoke

Before pushing a tag, record pass/fail for **all nine** flows in a local runtime
built from the exact candidate commit. A green unit-test run does not replace this:

1. login, logout, and credential rotation
2. `Dashboard` loads status and counters; live connection indicator stays online
3. `Simulator` starts, serves a local walk target, appends live activity updates
4. `Walk & Parse` returns expected data from the local responder
5. `Traps` starts a listener and records one received event live in the table
6. `MIB Manager` uploads a MIB file and reloads; status reflects the new module
7. `Settings` save and metadata panels load correctly
8. `/api/meta`, `/api/health`, and `/docs` respond correctly
9. `/api/ws` accepts an authenticated connection

## 6. Installer and migration gate (before tagging)

On disposable Docker hosts/volumes, with a backup of any data under test:

1. Test the clean installer `up` pull/install path against the candidate using
   a **private test registry** and an explicit `--image` override; the new
   public version does not exist yet. Do not use the production GHCR package.
2. Verify `up-local` builds and starts that same candidate checkout.
3. Seed a disposable legacy volume, migrate, and check the data both in the
   new volume and in the unchanged legacy volume; repeat with a nonempty new
   volume and verify existing data is not replaced.
4. Check the [migration guide](installation_guide.md#upgrade-from-1x) and the
   version-specific changelog against what is and is not converted.

Do not tag if any smoke, installer or volume check is failing or unverified.
Keep evidence with the candidate SHA. For PR #89 only, the read-only
[installed candidate preflight](../.github/workflows/pr89-preflight.yml)
exercises the nine rows using a real browser, loopback UDP, SQLite, both
installer paths, and disposable volumes. Its job log records the exact SHA and
tree. This is automated evidence, not human operator sign-off. It does not
run on ordinary main pushes or create a published artifact. A future tag
requires a separate decision and verification of its exact candidate.

## 7. Intentionally push one new version tag

Merging a PR or pushing to `main` runs ordinary backend/frontend CI, **not**
a release build. GitHub Pages remains independent and can publish documentation
from `main`. A source version bump alone does not publish software.

Once verification and release notes are complete, tag the exact approved commit
from the release line. Replace both placeholders (no leading zeros or prerelease
suffix). Push one new version in increasing numeric order, then wait for it to
finish before pushing another:

```bash
git tag -a "v${VERSION}" "${VERIFIED_COMMIT}" -m "Trishul SNMP Suite v${VERSION}"
git push origin "refs/tags/v${VERSION}"
```

Protect the `v*` tag namespace: allow only authorized release maintainers to
create tags, and prohibit updates/deletions. Workflow checks detect changed
refs; they are not a substitute for server-side tag protection. Never move,
delete/recreate, or retag a version to retry.

## 8. What publishes

[`release.yml`](../.github/workflows/release.yml) accepts only the original
push that creates a stable `vX.Y.Z`. No manual dispatch or downstream
workflow completion can publish. Before building, it checks the live tag's
commit, event SHA and tracked version markers, then requires the reusable
read-only backend and frontend CI for that same commit to pass.

It builds a local OCI archive for `linux/amd64` and `linux/arm64`, rechecks the
tag, and refuses an existing/newer stable GHCR version. It publishes the
immutable `:X.Y.Z` alias, promotes its exact multi-platform digest to `:latest`,
and verifies both before creating the GitHub Release. A newer stable tag or
equal/newer GitHub Release also blocks publication. Push and CI alone do not
create any release or image.

The registry and GitHub are separate services, so publication isn't atomic.
A failure after the first registry write may leave a version image, or both
aliases, without a GitHub Release. Stop, inspect the run, tag and both registry
digests, then have a maintainer explicitly decide on recovery. The workflow
will not replay writes on a rerun; prefer a reviewed, higher patch version for
a corrected release. Until the final job succeeds, do not announce completion.

## 9. Post-Release Checks

After the publish completes:

1. pull or build the final image
2. confirm `/api/meta` returns the release version
3. confirm the shell header and `Settings` metadata show the same version
4. confirm the changelog entry and compare links are correct
5. confirm the installer still starts the expected image tag
