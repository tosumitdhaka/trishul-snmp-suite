# Roadmap

This file tracks the shipped `2.0.x`, `2.1.0`, `2.2.x`, `2.3.0`, `2.4.0`, and `2.5.0` release lines and
the follow-up queue.

The temporary `2.0.0` and `2.1.0` planning workspaces were removed from the
active repo tree during the release cleanup. Use this file for release-level
status and [issue_tracker.md](issue_tracker.md) for slice and backlog tracking.

## Current Delivery State

The published stable release as of 2026-12-30 is
[`2.5.2`](https://github.com/tosumitdhaka/trishul-snmp-suite/releases/tag/v2.5.2).
This checkout targets `2.5.3`, which remains unpublished until its matching tag
completes the release workflow. See the
[latest published release](https://github.com/tosumitdhaka/trishul-snmp-suite/releases/latest)
for the current shipped version. The initial `2.0.0` implementation slices
`S0` through `S13` remain `Done`.

## Delivered In The 2.0.x Line

### Platform And Runtime

- one FastAPI application serving the built release UI
- SQLite-backed product state with Alembic migrations
- bundle-first MIB compilation and activation via `trishul-smi`
- in-process SNMP responder, manager, and notification runtime via `trishul-snmp`
- flat service architecture: routes call services directly, no bridge or adapter layer
- simulation rules: counter, random, timestamp, uptime
- source group management for uploaded MIBs with shadowing detection and partial compile

### Release UI

- page-based shell: `Dashboard`, `Simulator`, `Walk & Parse`, `Traps`, `MIB Browser`, `MIB Manager`, `Settings`
- single unified API surface under `/api/...`
- durable notification history stored in the backend runtime/state layer

### Packaging And Migration

- one suite image and installer
- local build path from the repo checkout
- legacy-volume copy-forward for operators coming from older runtimes
- legacy `1.4.1` installer retained as a pinned compatibility path

## Delivered In 2.1.0

- MIB schema integration per the [MIB Schema Integration Plan](mib_schema_integration_plan.md): enum labels, units, and constraints surfaced end-to-end (walks, trap history, MIB browser), reproducible content-addressed bundles with producer-aware recompile prompts, constraint validation before PDU encode, index-aware walk grouping, client-side OID search, and module revision-history cards
- `trishul-smi==0.5.3` / `trishul-snmp==0.6.2` pinned, with the constraints-as-enum fallback consolidated into one shared helper

## Delivered In 2.2.0

- The full 151-finding end-to-end review closed — registry, dispositions, and phase verdicts in the [E2E Review Findings](e2e_review_findings.md) doc
- Bundle lifecycle management: list/inspect/diff (content-hash fast path)/rollback with live-session broadcasts
- Trap inform sending, trap replay, offline payload decoding, Counter64 varbinds, CSV export, per-trap delete, and paginated receiver history
- Walker timeout/retry controls, cancellation, sortable columns, Enter-to-run, and copy-as-table export
- MIB browser constraint badges (range/size/enum/bits), inline recompile notices, ETag-cached OID index, and sticky detail actions
- Community-string redaction across list payloads, the live WS push, and exports
- Performance: single-scan MIB status inventory, compile lock without held DB sessions, change-only table re-rendering, WS-aware polling

## Delivered In 2.5.0

- **Backend Modularization & Embeddability**: Extracted two cleanly bounded internal packages — `trishul-mib-manager` (`backend/packages/trishul_mib_manager/`) and `trishul-snmp-lab` (`backend/packages/trishul_snmp_lab/`) — with `mount_mib_manager(...)` / `mount_snmp_lab(...)` FastAPI factories, formal `MibProvider` protocol + zero-overhead `InProcessMibProvider`, and cross-module `EventBus` (`mib.bundle.activated`).
- **Injectable Auth & DI Container**: Replaced duplicated route auth helpers with `UserPrincipal` + overrideable `get_current_user` and moved runtime dependencies into `app.state.container` (`AppContainer`) so external host apps (such as `trishul-fcaps-core`) can mount both modules with SSO without `create_app()`.
- **PostgreSQL Parity & Dialect-Aware Search**: Added `NotificationSearchAdapter` (`SqliteFts5SearchAdapter` + `PostgresTsvectorSearchAdapter`), configurable schema prefix (`TRISHUL_DB_SCHEMA`), and dialect-safe Alembic migrations while keeping existing SQLite volumes 100% compatible.
- **Configurable Frontend API Base Paths**: Added `CORE_API_BASE`, `MIB_API_BASE`, and `SNMP_API_BASE` (defaulting to `/api`) in `frontend/src/lib/api.ts` so the same React 19 UI works standalone or mounted under host prefixes. See [v2.5.0 Modularization Plan](plans/v2.5.0-modularization-plan.md).

## Delivered In 2.4.0

- **Upstream Library Upgrades & 7–9× Live SNMP Runtime Speedup**: Upgraded to `trishul-smi==0.6.0` and `trishul-snmp==0.7.2`, adopted `SnmpClientPool` (single shared UDP socket), in-memory lazy `MibBundle` caching, non-blocking MIB compiles (`asyncio.to_thread`), debounced responder stats/WS broadcasts, and SQLite WAL mode with throttled session writes. See [Benchmarks](benchmarks.md) and [v2.4.0 Hardening & Remediation Plan](reviews/v2.4.0-remediation-plan.md).
- **Opt-In Permissive MIB Validation (#44)**: Added persisted `mib_permissive_mode` setting (default `False`, exposed in `Settings`) with contextual `trishul-smi 0.6.0` parse diagnostics and compiler warnings.
- **Frontend Performance & Stability (#39)**: Added workspace `ErrorBoundary`, `React.lazy` workspace code-splitting, external `useSyncExternalStore` telemetry store isolating high-frequency WS events, and Issue #39 fixes.
- **Security & DevOps Hardening**: `scrypt` password hashing with transparent legacy migration, login rate limiting, `@mib@` SSRF guard, WebSocket `Origin` enforcement and logout teardown, non-root `USER trishul` container with `cap_drop: ALL`, installer `restore_data()` injection fix, and unified backend/frontend CI.

## Delivered In 2.3.0

- Complete React 19 + TypeScript + Tailwind CSS v4 UI overhaul and migration replacing the legacy vanilla HTML/JS pages in `frontend/` and retiring the staging `frontend-next/` directory.
- Alignment with the `@trishul-developers/tokens` warm-paper light / ink-navy dark theme, accessible focus-trapped Radix dialogs/drawers, `⌘K` Command Palette, and full backend contract & classic UI parity across all 7 workspaces (`Overview`, `Simulator`, `Walk & Parse`, `Traps`, `MIB Browser`, `MIB Manager`, `Settings`).

## Delivered In 2.2.4

- `PATCH-224-001`: constrained index defaults and textual-convention wire types, verified against the local vendor corpus and live UDP simulator startup, updates, and restart.

## Delivered In 2.2.3

- `PATCH-223-001`: simulator startup and custom updates accept valid empty encoded byte values, retain MIB size validation, and include target OIDs in parse errors; empty notification values survive replay. See [Changelog](changelog.md) for the intervening patch releases.

## Planned Beyond 2.2.0

`2.2.0` follow-ups should keep the current operator shell and add schema depth
and protocol reach.

The follow-up queue is summarized in this file and mirrored in
[issue_tracker.md](issue_tracker.md).

No secondary API surface is planned. Follow-up work should extend the current
`/api/...` routes where needed.

Initial targets:

- saved connection and simulator profiles in the current pages
- direct manager operations (GET/GETNEXT/GETBULK) on the existing unified API
- richer dashboard and settings diagnostics through the current stats, runtime, and settings services
- schema depth and protocol reach: display hints, SMIv1 generic-trap decoding, a compile-time lint gate, v1 walker support, and SNMPv3 exposure
- API and page refinements on the existing unified `/api/...` surface where they simplify the current UI

## Modern Operator UI Initiative (Delivered in 2.3.0)

The React 19 + TypeScript frontend specified in [Modern UI Architecture](ui-modernization/architecture.md),
[Migration Plan](ui-modernization/migration-plan.md), and
[Design System](ui-modernization/design-system.md) shipped in `2.3.0` as the
default UI in `frontend/`, replacing the legacy vanilla HTML/JS shell.

## Deferred Beyond 2.0.x

These items are intentionally out of the current release cut:

- SNMPv3 runtime and UI parity
- writable `SET` responder behavior
- bundle import and export as first-class operator actions
- one-click ecosystem demo flows
- distributed polling or orchestration features

## Planning Rules

- update [issue_tracker.md](issue_tracker.md) when release state changes materially
- keep detailed sequencing inline in this roadmap and the issue tracker
- keep this file focused on release-level status, not implementation minutiae
