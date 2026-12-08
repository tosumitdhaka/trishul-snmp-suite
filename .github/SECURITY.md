# Security Policy

## Supported Versions

Only the latest `v2.5.x` release line receives security updates and patches.

| Version | Supported |
|---|---|
| `v2.5.x` | :white_check_mark: Supported |
| `< 2.5` | :x: Unsupported |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues or discussions.

1. **Preferred**: Use [GitHub Private Vulnerability Reporting](https://github.com/tosumitdhaka/trishul-snmp-suite/security/advisories/new) on this repository.
2. **Fallback**: Email [sumit.dhaka@trishul-dev.com](mailto:sumit.dhaka@trishul-dev.com) with `[SECURITY]` in the subject line.

Please include enough detail to reproduce the issue (affected version/tag, deployment mode, proof of concept or relevant logs, and potential impact).

### Response Targets

- **Initial acknowledgment**: within **48 hours**
- **Triage & remediation plan**: within **7 days**
- **Disclosure**: Coordinated public disclosure once a fix or mitigation is published

## Security Scope

Reports covering the following components are in scope:

- **FastAPI API & Authentication**: REST endpoints, session/token handling, and `UserPrincipal` integration seams
- **WebSocket Stream**: `/api/ws` real-time telemetry and event broadcasting
- **UDP Network Listeners**: SNMP simulator (`1061/udp`) and Trap/Inform receiver (`1162/udp`) packet handling
- **MIB Upload & Compilation Pipeline**: File upload limits, pre-flight validation, remote dependency fetching, and SMI compilation
- **Container & Deployment Defaults**: `Dockerfile`, `docker-compose.yml`, and default credential handling (rotate default `admin` / `admin123` credentials immediately after first startup)
