# Installation Guide

This guide covers the published stable [`2.5.3`](https://github.com/tosumitdhaka/trishul-snmp-suite/releases/tag/v2.5.3)
(released 2026-12-31 UTC) and local source builds. A merge alone does not publish
a new image; use a published version or build locally until the matching version
tag has completed its release workflow.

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
- defaults to the published `:latest` image alias, not the latest commit on `main`; use `up-local` to run an unreleased checkout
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
./install-trishul-snmp-suite.sh up --image ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.3
./install-trishul-snmp-suite.sh up-local --platform linux/amd64 --image trishul-snmp-suite-local:test
```

Notes:

- `--platform` tells Docker which manifest to pull, build, or run for the selected image
- `--image` overrides the published image reference or the local build tag.
  With the installer, the image supplies its own app version unless a local
  `.env` overrides `APP_VERSION`. Omit that variable from `.env`, or set it
  to the exact version in the image you intend to run.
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

Compose's default tag in this checkout follows the **source version**, not the
last published image. Pin the published `2.5.3` version explicitly:

```bash
APP_VERSION=2.5.3 docker compose up -d
docker compose logs -f app
docker compose down
```

This assumes no `TRISHUL_IMAGE` override in your environment or `.env`.
If overriding the image, pin **both** values together:

```bash
APP_VERSION=2.5.3 TRISHUL_IMAGE=ghcr.io/tosumitdhaka/trishul-snmp-suite:2.5.3 docker compose up -d
```

`TRISHUL_IMAGE` alone changes only the image; Compose separately passes
`APP_VERSION` into the container, so mismatched values would mislabel the app.
Use `./install-trishul-snmp-suite.sh up-local` to build and run the source
checkout. Alternatively build the local image and select both matching values
(on a disposable validation host; use the source version of that checkout):

```bash
docker build -t trishul-snmp-suite-local:2.5.3 .
APP_VERSION=2.5.3 TRISHUL_IMAGE=trishul-snmp-suite-local:2.5.3 docker compose up -d
```

If a future source version is not yet published, keep the explicit stable pin
for published deployments and use a local build for validating that checkout.
Check the image's published tag before changing the pin. For candidate release
validation, prefer the installer over Compose.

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
   starting the new version.
2. Record the running image, ports, and settings before upgrading. The installer
   stops and removes the named legacy containers; it preserves the legacy
   volume. For rollback, recreate the old runtime with its saved configuration
   and original volume or verified backup. The pinned `1.4.1` installer remains
   available from the `v1.4.1` git tag.
3. Install and start the published version with `./install-trishul-snmp-suite.sh up`, which
   uses the dedicated `trishul-snmp-suite-data` volume.
4. Re-upload any custom vendor MIB files through `MIB Manager` so they are
   compiled into versioned `trishul-smi` bundles and recorded in SQLite, and
   re-apply any custom simulator OID overrides in `Simulator`.

When `trishul-snmp-suite-data` is empty, the installer copies the contents of
`trishul-snmp-data` into it, then assigns the target files to UID/GID 10001.
The old volume is mounted read-only for the copy. If the target already
contains anything (including a hidden file), migration skips the copy entirely;
it neither replaces nor merges files. Use `--no-migrate` to skip the copy.

The installer preserves files rather than converting their formats. The current
runtime keeps the SQLite-plus-bundles model introduced in `2.0.0` and does not
automatically convert every old file-based workflow into current SQLite state
and compiled bundle artifacts. See [Changelog](changelog.md) for version-by-version
release history.
