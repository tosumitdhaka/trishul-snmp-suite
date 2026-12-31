# Development Setup

This repo targets the `2.3.0` runtime built from:

- `backend/app` — FastAPI application with flat service architecture
- `frontend/` — React 19, TypeScript, Vite, and Tailwind CSS v4 operator workbench built into `frontend/dist`
- SQLite-backed product state via Alembic
- compiled bundle artifacts via `trishul-smi`
- in-process SNMP runtime via `trishul-snmp`

## Prerequisites

- Docker for containerized verification
- Python `3.12` or newer for native backend work
- Node `22.12` or newer for frontend builds and Vitest/ESLint checks

Net-SNMP CLI tools are not required. The `2.3.0` runtime uses an in-process
SNMP stack.

## Recommended Daily Workflow

1. Use the repo-root virtual environment for backend work.
2. Use the Vite dev server (`npm run dev`) for fast frontend HMR iteration, and rebuild `frontend/dist` (`npm run build`) before testing the FastAPI-served bundle or cutting a commit.
3. Run both backend (`pytest`) and frontend (`typecheck`, `lint`, `test`) suites before merging runtime, API, UI, or packaging changes.

## Local Full Stack With The Installer

Closest path to the shipped runtime:

```bash
./install-trishul-snmp-suite.sh up-local
```

Useful companion commands:

```bash
./install-trishul-snmp-suite.sh build-local
./install-trishul-snmp-suite.sh restart-local
./install-trishul-snmp-suite.sh logs
./install-trishul-snmp-suite.sh status
./install-trishul-snmp-suite.sh down
```

Use this path for:

- Dockerfile or packaging changes
- end-to-end page-flow verification
- release-candidate validation

## Native Backend Loop

From the repo root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cd frontend && npm ci && npm run build && cd ..
uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
```

Then open:

- app UI: `http://localhost:8000`
- OpenAPI docs: `http://localhost:8000/docs`

Notes:

- runtime data stays under `backend/data/` unless you set `TRISHUL_DATA_DIR`
- the backend serves `frontend/dist`, not raw frontend source files
- if `frontend/dist` is missing, the backend shows a placeholder page

## Frontend Iteration (Vite Dev Server & Production Build)

`frontend/` runs a Vite dev server (`frontend/vite.config.ts`) with hot module
replacement (HMR) and an integrated `/api` proxy (both HTTP and WebSocket):

```bash
cd frontend
npm ci
npm run dev
```

Port alignment:

- **Vite dev server:** `http://127.0.0.1:3000` (configured in `vite.config.ts` on port `3000`).
- **API & WebSocket proxy target:** defaults to `http://127.0.0.1:8000`, which
  matches the native `uvicorn ... --port 8000` loop above.
- **Proxying to a containerized backend (e.g., port `8980`):** set
  `TRISHUL_API_ORIGIN`:

```bash
TRISHUL_API_ORIGIN=http://127.0.0.1:8980 npm run dev
```

Because Vite proxies `/api` from `127.0.0.1:3000` to the backend, browser
requests stay same-origin and avoid CORS issues. If you call the backend
directly cross-origin from port `3000`, add `http://localhost:3000` (or
`http://127.0.0.1:3000`) to `ALLOWED_ORIGINS`.

Frontend verification and production build commands:

```bash
cd frontend
npm run typecheck   # tsc --noEmit
npm run lint        # eslint .
npm test            # vitest run
npm run build       # tsc --noEmit && vite build -> frontend/dist
```

## Running Tests

From the repo root:

```bash
.venv/bin/python -m pytest backend/ -q
```

Current test layout:

- `backend/tests/unit/` — unit tests for app modules, scripts, and services
- `backend/tests/contract/` — API and WebSocket contract coverage
- `backend/tests/integration/` — lifespan, schema, and migration workflows
- `backend/tests/live/` — live UDP runtime tests gated by `TRISHUL_ENABLE_LIVE_SNMP_RUNTIME=1`

Expected result: backend tests pass; the live UDP tests are skipped unless
`TRISHUL_ENABLE_LIVE_SNMP_RUNTIME=1` is set.

To run live tests:

```bash
TRISHUL_ENABLE_LIVE_SNMP_RUNTIME=1 .venv/bin/python -m pytest backend/tests/live -v
```

For release-facing backend changes, also run:

```bash
.venv/bin/python scripts/check_backend_coverage.py
```

## Compose Path

The [Installation Guide](installation_guide.md#docker-compose-path) explains
how to pair Compose's published image tag with its runtime version. The defaults
follow the source version, which may not be published yet. For the published
`2.5.3` image, keep the image tag and runtime version aligned:

```bash
APP_VERSION=2.5.3 TRISHUL_IMAGE=ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.3 docker compose up -d
```

Use `./install-trishul-snmp-suite.sh up-local` to build and run the current
checkout; the installer is the canonical operator and release-validation path.

## Related Docs

- [Installation Guide](installation_guide.md)
- [Release Process](release_process.md)
- [Architecture Overview](architecture_overview.md)
