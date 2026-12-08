<p align="center">
  <img src="./assets/cover.svg" alt="Trishul SNMP Suite v2.5.1" width="100%" />
</p>

<h1 align="center">🔱 Trishul SNMP Suite</h1>

<p align="center">
  <strong>Self-hosted SNMP lab, MIB manager, and telemetry workbench.</strong><br />
  Replace Net-SNMP CLI, <code>snmpsim</code>, <code>snmptrapd</code>, and iReasoning MIB Browser with one fast, container-ready web shell built on FastAPI, React 19, and pure-Python <a href="https://github.com/tosumitdhaka/trishul-smi"><code>trishul-smi</code></a> / <a href="https://github.com/tosumitdhaka/trishul-snmp"><code>trishul-snmp</code></a>.
</p>

<p align="center">
  <a href="https://github.com/tosumitdhaka/trishul-snmp-suite/releases/latest"><img src="https://img.shields.io/github/v/release/tosumitdhaka/trishul-snmp-suite?style=for-the-badge&color=f59e0b" alt="Latest Release" /></a>
  <a href="https://github.com/tosumitdhaka/trishul-snmp-suite/stargazers"><img src="https://img.shields.io/github/stars/tosumitdhaka/trishul-snmp-suite?style=for-the-badge" alt="GitHub Stars" /></a>
  <a href="https://github.com/tosumitdhaka/trishul-snmp-suite/network"><img src="https://img.shields.io/github/forks/tosumitdhaka/trishul-snmp-suite?style=for-the-badge" alt="GitHub Forks" /></a>
  <a href="https://github.com/tosumitdhaka/trishul-snmp-suite/issues"><img src="https://img.shields.io/github/issues/tosumitdhaka/trishul-snmp-suite?style=for-the-badge" alt="GitHub Issues" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/tosumitdhaka/trishul-snmp-suite?style=for-the-badge" alt="License" /></a>
  <a href="https://github.com/tosumitdhaka?tab=packages&repo_name=trishul-snmp-suite"><img src="https://img.shields.io/badge/GHCR-Packages-blue?style=for-the-badge&logo=github" alt="GHCR" /></a>
</p>

<p align="center">
  <a href="https://pypi.org/project/trishul-smi/"><img src="https://img.shields.io/pypi/dm/trishul-smi?style=for-the-badge&label=trishul-smi%20PyPI" alt="trishul-smi PyPI Monthly Downloads" /></a>
  <a href="https://pypi.org/project/trishul-snmp/"><img src="https://img.shields.io/pypi/dm/trishul-snmp?style=for-the-badge&label=trishul-snmp%20PyPI" alt="trishul-snmp PyPI Monthly Downloads" /></a>
</p>

<p align="center">
  <a href="#trishul-snmp-stack">Stack</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#workspaces">Workspaces</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#architecture--embedding">Architecture</a> ·
  <a href="#documentation">Documentation</a> ·
  <a href="#commercial-support--custom-work">Commercial Support</a>
</p>

> **Need custom integration, MIB/telemetry workflows, or production deployment support?** I offer fixed-scope engineering sprints and 48-hour fixes: [trishul-dev.com/hire](https://www.trishul-dev.com/hire)

## Trishul SNMP Stack

Trishul SNMP Suite builds on two standalone pure-Python libraries that together provide a modern, actively maintained replacement for legacy `pysnmp`, `pysmi`, and `snmpsim`:

| Project | Role | Replaces |
|---|---|---|
| **[trishul-snmp-suite](https://github.com/tosumitdhaka/trishul-snmp-suite)** *(this repo)* | Self-hosted web workbench (FastAPI + React 19) for MIB management, browsing, walking, simulation, and trap workflows | iReasoning MIB Browser, `snmptrapd`, ad-hoc CLI scripts |
| **[trishul-snmp](https://github.com/tosumitdhaka/trishul-snmp)** ([PyPI](https://pypi.org/project/trishul-snmp/)) | Async pure-Python SNMPv1/v2c/v3 runtime, client pool, trap engine, and UDP agent simulator | `pysnmp`, `snmpsim`, Net-SNMP CLI |
| **[trishul-smi](https://github.com/tosumitdhaka/trishul-smi)** ([PyPI](https://pypi.org/project/trishul-smi/)) | Pure-Python SMIv1/SMIv2 MIB compiler, dependency resolver, `.tsmi` cache builder, and SARIF linter | `pysmi`, `smilint` |

## Quick Start

Start the published container in one command:

```bash
curl -LfsS -o install-trishul-snmp-suite.sh \
  https://raw.githubusercontent.com/tosumitdhaka/trishul-snmp-suite/main/install-trishul-snmp-suite.sh \
  && bash install-trishul-snmp-suite.sh up
```

Default endpoints:

- **Web UI**: `http://localhost:8980`
- **API Docs**: `http://localhost:8980/docs`
- **Default Login**: `admin` / `admin123` *(rotate immediately in `Settings`)*

<details>
<summary>Local checkout, pinned releases, and platform/image overrides</summary>

Pin the installer to a specific release by replacing `main` with a tag such as `v2.5.1`.

From a local checkout:

```bash
./install-trishul-snmp-suite.sh up        # run published image
./install-trishul-snmp-suite.sh up-local  # build and run current checkout
```

Supported overrides (`--platform linux/amd64|linux/arm64`, `--image <ref>`, `TRISHUL_IMAGE`, `DOCKER_PLATFORM`, `TRISHUL_DOCKER_PLATFORM`):

```bash
./install-trishul-snmp-suite.sh up --platform linux/arm64
./install-trishul-snmp-suite.sh up --image ghcr.io/tosumitdhaka/trishul-snmp-suite:latest
./install-trishul-snmp-suite.sh up-local --image trishul-snmp-suite-local:test --platform linux/amd64
```

</details>

## Workspaces

Seven focused workspaces in a light/dark React 19 interface (`⌘K` / `Ctrl+K` Command Palette, real-time `/api/ws` updates, WCAG-compliant controls):

| Workspace | Capabilities |
|---|---|
| **Overview** | Live runtime status pills, start/stop controls, 8-counter activity telemetry, recent live stream, and quick workspace links |
| **Simulator** | UDP responder (`1061/udp`), JSON custom OID override editor with MIB OID picker, startup warnings, and exportable live traffic log |
| **Walk & Parse** | Root OID / symbol typeahead, flat/grouped/raw tables, column sorting, inline search, walk cancellation, history, and JSON/CSV/TSV export |
| **Traps** | Listener (`1162/udp`), live-filtered trap catalog templates, varbind builder, Trap/Inform sending with ACK checks, paginated stream, replay overrides, and offline BER decoder |
| **MIB Browser** | Dual By-Module / By-OID trees (depth `1..5`), search/resolve, formatted SMI constraint badges (`range`, `size`, `enums`, `bits`), and detail inspector |
| **MIB Manager** | Drag-and-drop MIB upload, strict or permissive SMIv2 compilation (`mib_permissive_mode`), dependency fetch, shadowing checks, content-hash bundle diffs, and one-click rollback |
| **Settings** | Credential rotation with password strength meter, persisted app defaults, stats reset/export, and `@mib@` remote source validation |

![Trishul SNMP Suite Demo](./assets/trishul_snmp_demo.gif)

<details>
<summary>UI Screenshots</summary>

| Overview | Walk & Parse |
|---|---|
| ![Overview](./assets/snips/dashboard.png) | ![Walk & Parse](./assets/snips/walk-n-parse.png) |

| Traps | MIB Browser |
|---|---|
| ![Traps](./assets/snips/traps.png) | ![MIB Browser](./assets/snips/browser.png) |

| MIB Manager | Simulator |
|---|---|
| ![MIB Manager](./assets/snips/manager.png) | ![Simulator](./assets/snips/simulator.png) |

</details>

## Performance

Powered by `trishul-smi 0.6.0` and `trishul-snmp 0.7.2` with cached lazy `MibBundle`, `SnmpClientPool`, debounced WebSocket stats, and SQLite WAL. Full methodology and hardware specs are in [docs/benchmarks.md](docs/benchmarks.md).

| Benchmark | Result | Throughput / Notes |
|---|---:|---|
| `RuntimeService.manager_get` (3 varbinds) | **`0.772 ms`** | `1,295.3 req/s` (`8.97×` vs `v2.3.0`) |
| `RuntimeService.manager_walk` (60 OIDs) | **`2.284 ms`** | `26,269.7 oids/s` (`7.56×` vs `v2.3.0`) |
| 20× concurrent GET (`SnmpClientPool`, 1 socket) | **`3.542 ms`** | `5,646.5 req/s` (`17.37×` vs `v2.3.0`) |
| Cold MIB compile (warm Lark, cold `.tsmi`) | **`95.310 ms`** | `2.47×` faster vs `v2.3.0` |
| `import app.main` (FastAPI startup) | **`587.799 ms`** | `77.16 MB` RSS |

## Architecture & Embedding

Trishul SNMP Suite runs standalone in a single container and also exposes two modular backend packages for embedding into larger FCAPS / network-operations portals:

- **Backend (`backend/app`)**: FastAPI + `/api/ws` real-time event stream, split into `trishul-mib-manager` and `trishul-snmp-lab` with injectable `UserPrincipal` auth, `MibProvider`, and `EventBus` dependency injection.
- **Storage**: SQLite (`backend/data/trishul_v2.sqlite3`) out of the box with full PostgreSQL parity (`NotificationSearchAdapter` / `tsvector` search and Alembic migrations).
- **Frontend (`frontend/`)**: React 19, Vite, TypeScript, and Tailwind CSS v4 compiled into `frontend/dist` with configurable API base paths (`MIB_API_BASE` / `SNMP_API_BASE`).
- **Artifacts**: Versioned MIB bundles (`backend/data/bundles/sets/`), `.tsmi` cache (`backend/data/bundles/cache/tsmi/`), and simulator overrides (`backend/data/configs/custom_data.json`).

## Documentation

Start with:

- [Docs Home](docs/index.md)
- [Installation Guide](docs/installation_guide.md)
- [First Steps](docs/first_steps.md)
- [Workspaces](docs/workspaces.md)
- [Architecture Overview](docs/architecture_overview.md)
- [API Reference](docs/api_reference.md)
- [Benchmarks](docs/benchmarks.md)

Operator guides:

- [MIB Manager Guide](docs/mib_manager_guide.md)
- [MIB Browser Guide](docs/mib_browser_guide.md)
- [Simulator Guide](docs/snmp_simulator_guide.md)
- [Walk & Parse Guide](docs/walker_guide.md)
- [Traps Guide](docs/trap_manager_guide.md)

Development and release:

- [Development Setup](docs/development_setup.md)
- [Release Process](docs/release_process.md)
- [Roadmap](docs/roadmap.md)
- [Issue Tracker](docs/issue_tracker.md)
- [GitHub Workflow](docs/github_workflow.md)

## Development

Verification commands from the repository root:

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
.venv/bin/python -m pytest backend/ -q
.venv/bin/python scripts/check_backend_coverage.py
docker build -t trishul-snmp-suite-local:rc .
```

Local Docker validation:

```bash
./install-trishul-snmp-suite.sh up-local
./install-trishul-snmp-suite.sh logs
./install-trishul-snmp-suite.sh status
```

## Roadmap

Upcoming milestones focus on protocol depth and operator ergonomics:

- Display hints, SMIv1 generic-trap decoding, and a compile-time MIB lint gate
- SNMPv1 walker support, SNMPv3 runtime/UI parity, and writable `SET` responder behavior
- Saved target profiles, system diagnostics, and portable bundle import/export

See [docs/roadmap.md](docs/roadmap.md), [docs/issue_tracker.md](docs/issue_tracker.md), and [docs/changelog.md](docs/changelog.md) for the maintained release record.

## Contributing

Contributions are welcome.

Useful starting points:

- [docs/development_setup.md](docs/development_setup.md)
- [docs/github_workflow.md](docs/github_workflow.md)
- [docs/issue_tracker.md](docs/issue_tracker.md)
- [.github/CONTRIBUTING.md](.github/CONTRIBUTING.md)

## Commercial Support & Custom Work

Available for fixed-scope engineering sprints, architecture reviews, and 48-hour fixes built on Trishul SNMP Suite:

- **Vendor MIB onboarding & schema workflows**: strict or permissive SMIv2 compilation, custom bundle versioning/diffing, and MIB Browser integration via `trishul-mib-manager`.
- **SNMP simulation, walking & trap pipelines**: bespoke UDP agent responders, high-throughput walk/parse tooling, and trap/inform reception, replay, or BER decoding workflows via `trishul-snmp-lab`.
- **Production deployment & portal embedding**: PostgreSQL + SSO/RBAC integration (`UserPrincipal`, `MibProvider`, `EventBus`), hardened Docker rollouts, and custom FCAPS UI embedding.

Book a sprint or request support at [trishul-dev.com/hire](https://www.trishul-dev.com/hire) or email [sumit.dhaka@trishul-dev.com](mailto:sumit.dhaka@trishul-dev.com).

## License

MIT. See [LICENSE](LICENSE).
