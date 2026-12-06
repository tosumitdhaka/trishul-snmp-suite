# Installation Guide

This guide covers the supported `2.4.0` installation paths for Trishul SNMP
Suite.

## What Gets Installed

The runtime is one container that serves:

- the shell UI
- the unified API under `/api/...`
- the live shell socket at `/api/ws`
- metadata and health under `/api/meta` and `/api/health`
- OpenAPI docs under `/docs`

Persistent state is stored in the Docker volume `trishul-snmp-suite-data`.
Container logs are emitted to `stdout`/`stderr` and should be read with
`./install-trishul-snmp-suite.sh logs` or `docker logs trishul-snmp-suite`.

## Prerequisites

- Docker
- Docker Compose v2 if you want to use `docker compose`
- free ports for:
  - `8980/tcp` app access by default
  - `1061/udp` local responder testing by convention
  - `1162/udp` local notification-listener testing by convention

## Recommended: One-Shot Installer

From a local checkout:

```bash
./install-trishul-snmp-suite.sh up
```

What it does:

- pulls the published image
- uses the image produced automatically by GitHub Actions on each push to `main`
- creates the data volume if needed
- preserves legacy data volumes for rollback
- starts the merged application container

After startup:

- app UI: `http://localhost:8980`
- API docs: `http://localhost:8980/docs`
- default login: `admin` / `admin123`

The current installer also accepts explicit platform and image overrides:

```bash
./install-trishul-snmp-suite.sh up --platform linux/arm64
./install-trishul-snmp-suite.sh up --image ghcr.io/tosumitdhaka/trishul-snmp-suite:latest
./install-trishul-snmp-suite.sh up-local --platform linux/amd64 --image trishul-snmp-suite-local:test
```

Notes:

- `--platform` tells Docker which manifest to pull, build, or run for the selected image
- `--image` overrides the published image reference or the local build tag
- if `APP_PORT` or `BACKEND_PORT` are omitted on restart, the installer reuses the currently deployed host ports before falling back to `.env`

Environment variable equivalents are also supported:

- `TRISHUL_IMAGE`
- `DOCKER_PLATFORM`
- `TRISHUL_DOCKER_PLATFORM`

If you rerun the installer without explicit `APP_PORT` or `BACKEND_PORT`
overrides, it keeps the currently deployed host mapping. Set
`BACKEND_PORT=none` on the next restart if you want to remove the compatibility
alias.

## Build And Run From This Checkout

Use this when you want the image built from local source:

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

## Docker Compose Path

The repo still ships a Compose file for convenience:

```bash
docker compose up -d
docker compose logs -f app
docker compose down
```

For `2.4.0` release validation, prefer the installer over Compose.

## Logs

Container deployments default to `stdout`/`stderr` logging with Docker-managed
rotation.

Useful commands:

```bash
./install-trishul-snmp-suite.sh logs
docker logs -f trishul-snmp-suite
```

If you explicitly set `LOG_DESTINATION=stdout+file`, the backend also writes
`/app/backend/data/logs/backend.log`.

## Custom Ports

Primary app port:

```bash
APP_PORT=9080 ./install-trishul-snmp-suite.sh up
```

Custom SNMP test ports:

```bash
APP_PORT=9080 SNMP_PORT=2161 TRAP_PORT=2162 ./install-trishul-snmp-suite.sh up
```

Compatibility access:

```bash
APP_PORT=9080 BACKEND_PORT=9000 ./install-trishul-snmp-suite.sh up-local
```

In that mode:

- `APP_PORT` acts as the main app URL
- `BACKEND_PORT` exposes the same merged app on a second host port

## Production Security & TLS Reverse Proxy

The container serves plain HTTP (`8000/tcp` inside the container, `8980/tcp` on
the host by default). Before exposing Trishul SNMP Suite beyond localhost:

- **Rotate default credentials (`ADMIN_PASS`) immediately:** Never leave the
  built-in `admin` / `admin123` credentials active on a shared network. Set a
  strong `ADMIN_PASS` before first boot (for initial bootstrap) and/or rotate
  credentials in `Settings` immediately after first login. Rotating credentials
  invalidates all active sessions and disconnects existing WebSocket clients.
- **Terminate TLS (HTTPS & WSS) at a reverse proxy:** Place Nginx, Caddy, or
  Traefik in front of the container, bind the container's HTTP port to
  `127.0.0.1` (`127.0.0.1:8980:8000`), and proxy both standard HTTP routes and
  WebSocket upgrades on `/api/ws` over `https://` and `wss://`.
- **Forward `X-Forwarded-*` headers:** Configure your reverse proxy to set
  `X-Forwarded-For`, `X-Forwarded-Proto`, and `X-Forwarded-Host` (plus
  `Upgrade` / `Connection: upgrade` for `/api/ws`), and set `ALLOWED_ORIGINS`
  to your public HTTPS origin (for example, `https://snmp.example.internal`).
- **Container least privilege (non-root):** Avoid granting unnecessary Linux
  capabilities and prefer running the container as a non-root user with write
  access scoped to `/app/backend/data` (and high unprivileged UDP ports such as
  `1061/udp` and `1162/udp`, which do not require `root`).

Minimal Nginx reverse-proxy snippet:

```nginx
server {
    listen 443 ssl http2;
    server_name snmp.example.internal;

    ssl_certificate     /etc/ssl/certs/snmp.crt;
    ssl_certificate_key /etc/ssl/private/snmp.key;

    location /api/ws {
        proxy_pass http://127.0.0.1:8980;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_read_timeout 3600s;
    }

    location / {
        proxy_pass http://127.0.0.1:8980;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
    }
}
```

## Legacy `1.4.1` Runtime

If you need the pinned merged runtime from the `1.4.1` line, use the legacy
installer:

This section is intentional compatibility guidance. It is not the recommended
`2.4.0` runtime path.

```bash
./install-trishul-snmp-suite-v1.4.1.sh up
```

That installer intentionally keeps the old runtime names:

- container: `trishul-snmp`
- volume: `trishul-snmp-data`

Its default ports are shifted so it can run alongside the `2.4.0` installer on
the same host:

- app UI: `http://localhost:8081`
- SNMP: `2161/udp`
- traps: `2162/udp`

Useful legacy examples:

```bash
./install-trishul-snmp-suite-v1.4.1.sh up-cached
./install-trishul-snmp-suite-v1.4.1.sh up --platform linux/arm64
./install-trishul-snmp-suite-v1.4.1.sh up-cached --image ghcr.io/tosumitdhaka/trishul-snmp-suite:1.4.1
APP_PORT=9081 ./install-trishul-snmp-suite-v1.4.1.sh up-cached
```

Notes:

- `up-cached` uses an already-pulled local image instead of pulling again
- `--platform` tells Docker which manifest to pull or run for the pinned `1.4.1` image
- the same `TRISHUL_IMAGE`, `DOCKER_PLATFORM`, and `TRISHUL_DOCKER_PLATFORM` environment variables work here as well

## First Login

After installation:

1. open the app
2. log in as `admin` / `admin123`
3. go to `Settings`
4. rotate the operator credentials
5. go to `Overview`, `Simulator`, or `MIB Manager` to begin validation

## Data Layout

The runtime stores state under `/app/backend/data/`.

Important paths include:

- `trishul_v2.sqlite3`
- `bundles/sets/`
- `bundles/cache/tsmi/`
- `mibs/`
- `configs/custom_data.json`

`logs/backend.log` exists only when file logging is explicitly enabled, such as
non-container runs or `LOG_DESTINATION=stdout+file`.

## Backup And Restore

Create a backup:

```bash
./install-trishul-snmp-suite.sh backup
```

Restore a backup:

```bash
./install-trishul-snmp-suite.sh restore trishul-snmp-suite-backup-YYYYMMDD-HHMMSS.tar.gz
```

Restore stops the running container first.

## Upgrade From 1.x

If you are upgrading from an older `1.x` split or early merged runtime:

1. Take a full backup of your existing Docker volume (`trishul-snmp-data`) before
   starting `2.4.0`.
2. Keep the legacy container and volume intact if you need side-by-side rollback
   via `./install-trishul-snmp-suite-v1.4.1.sh up-cached`.
3. Install and start `2.4.0` with `./install-trishul-snmp-suite.sh up`, which
   uses the dedicated `trishul-snmp-suite-data` volume.
4. Re-upload any custom vendor MIB files through `MIB Manager` so they are
   compiled into versioned `trishul-smi` bundles and recorded in SQLite, and
   re-apply any custom simulator OID overrides in `Simulator`.

The installer can preserve or copy old Docker volumes forward, but the `2.4.0`
runtime keeps the SQLite-plus-bundles model introduced in `2.0.0` and does not
automatically convert every old file-based workflow into current SQLite state
and compiled bundle artifacts. See [Changelog](changelog.md) for version-by-version
release history.
