# Trishul SNMP Suite — Performance Benchmarks (`v2.4.0`)

This document records the verified end-to-end performance benchmarks for **Trishul SNMP Suite `v2.4.0`** (`release/v2.4.0-hardening`), comparing three configurations on the same host:

1. **Before (`v2.3.0`)**: baseline `v2.3.0` suite with `trishul-smi 0.5.3` and `trishul-snmp 0.6.2`.
2. **Upgrade-Only (`v2.3.0` + upstream)**: unmodified `v2.3.0` suite code running on upgraded `trishul-smi 0.5.5` and `trishul-snmp 0.7.2`.
3. **After (`v2.4.0`)**: `v2.4.0` hardening release with `trishul-smi 0.5.5` and `trishul-snmp 0.7.2`.

## Executive v2.4.0 Performance Highlights

| Benchmark | Before (`v2.3.0`) | Upgrade-Only (`0.5.5`/`0.7.2`) | After (`v2.4.0`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|
| `import trishul_snmp` (cold) | `57.066 ms` | `2.579 ms` | **`2.643 ms`** | **21.59×** |
| `import trishul_smi` (cold) | `64.243 ms` | `2.900 ms` | **`2.908 ms`** | **22.09×** |
| `import app.main` (FastAPI startup) | `678.525 ms` (`84.27 MB` RSS) | `639.286 ms` (`84.82 MB` RSS) | **`543.679 ms`** (`77.11 MB` RSS) | **1.25×** (`-7.16 MB` RSS) |
| Cold MIB compile (warm Lark, cold `.tsmi`) | `235.191 ms` | `139.085 ms` | **`88.743 ms`** | **2.65×** |
| Bundle load (`eager` → `lazy`) | `2.937 ms` (eager) | `1.036 ms` (lazy) | **`1.052 ms`** (lazy) | **2.79×** |
| `RuntimeService.manager_get` (3 varbinds) | `6.926 ms` (`144.4 req/s`) | `7.866 ms` (`127.1 req/s`) | **`0.699 ms`** (`1,430.6 req/s`) | **9.91×** |
| `RuntimeService.manager_get_bulk` (`r=20`) | `7.498 ms` (`133.4 req/s`) | `8.170 ms` (`122.4 req/s`) | **`0.964 ms`** (`1,037.3 req/s`) | **7.78×** |
| `RuntimeService.manager_walk` (60 OIDs) | `17.257 ms` (`3,476.8 oids/s`) | `18.758 ms` (`3,198.6 oids/s`) | **`2.160 ms`** (`27,777.8 oids/s`) | **7.99×** |
| Direct reused `V2cManager` GET (3 varbinds) | `2.714 ms` (`368.5 req/s`) | `3.108 ms` (`321.8 req/s`) | **`0.186 ms`** (`5,376.3 req/s`) | **14.59×** |
| 20× concurrent GET (`per-call` → `SnmpClientPool`) | `61.509 ms` (`325.2 req/s`) | `62.736 ms` (`318.8 req/s`, 1 sock) | **`4.031 ms`** (`4,961.5 req/s`, 1 sock) | **15.26×** |

All latency values in the tables below are medians unless labeled otherwise (`p95`, `min`, `mean`).

## Environment & Methodology

- **OS / Kernel**: `Linux 6.12.105+ x86_64 GNU/Linux`
- **CPU**: `2` vCPUs
- **Python**: `3.11.2`
- **Core Packages**:
  - Baseline: `trishul-smi 0.5.3`, `trishul-snmp 0.6.2`
  - Upgrade-Only & `v2.4.0`: `trishul-smi 0.5.5`, `trishul-snmp 0.7.2`
- **MIB Corpus**: 7 bundled starter MIBs in `backend/mibs_bundled/` (`IANAifType-MIB.txt`, `IF-MIB.mib`, `SNMP-FRAMEWORK-MIB.txt`, `SNMPv2-CONF.txt`, `SNMPv2-MIB.mib`, `SNMPv2-SMI.txt`, `SNMPv2-TC.txt`).
- **Live SNMP Target**: localhost UDP simulator responder serving `67` active MIB objects on loopback (`127.0.0.1`).
- **Warmup & Measured Iterations**:
  - Cold imports (`import trishul_snmp`, `import trishul_smi`, `import app.main`): `2` warmup + `9` measured isolated subprocesses (`n = 9`).
  - Cold MIB compilation (`compile_cold_all`, `compile_warm_lark_cold_tsmi`): `1` warmup + `5` measured isolated subprocesses (`n = 5`).
  - Warm-cache MIB compilation (`compile_warm_cache`): `2` warmup + `8` measured runs (`n = 8`).
  - Bundle loading (`load_bundle_eager`, `load_bundle_lazy`, `load_bundle_lazy_plus_1_lookup`) and `browser_service` lookups: `3` warmup + `25` measured runs (`n = 25`).
  - Live loopback SNMP:
    - `RuntimeService.manager_get` (3 varbinds) & `manager_get_bulk` (`max_repetitions=20`): `3` warmup + `25` measured runs (`n = 25`).
    - `RuntimeService.manager_walk` (60 OIDs): `3` warmup + `20` measured runs (`n = 20`).
    - Direct reused `V2cManager` GET (3 varbinds) & `SnmpClientPool` sequential GET: `10` warmup + `100` measured runs (`n = 100`).
    - Direct reused `V2cManager` bulkwalk (60 OIDs): `5` warmup + `30` measured runs (`n = 30`).
    - Per-call `V2cManager` cached-bundle GET: `5` warmup + `50` measured runs (`n = 50`).
    - 20× concurrent GET (`per-call` and `SnmpClientPool`): `3` warmup + `15` measured batches (`n = 15`).

## Detailed Benchmark Results

### 1. Cold Import & FastAPI Startup

| Metric (`n = 9`) | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0`) | Delta (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|
| `import trishul_snmp` (median / p95) | `57.066 ms` / `57.883 ms` | `2.579 ms` / `2.640 ms` | **`2.643 ms`** / `2.698 ms` | **21.59× faster** |
| `import trishul_snmp` (Peak RSS) | `21.95 MB` | `22.45 MB` | **`21.91 MB`** | `-0.04 MB` |
| `import trishul_smi` (median / p95) | `64.243 ms` / `65.018 ms` | `2.900 ms` / `2.964 ms` | **`2.908 ms`** / `3.055 ms` | **22.09× faster** |
| `import trishul_smi` (Peak RSS) | `24.07 MB` | `22.45 MB` | **`22.04 MB`** | `-2.03 MB` |
| `import app.main` (median / p95) | `678.525 ms` / `689.102 ms` | `639.286 ms` / `643.698 ms` | **`543.679 ms`** / `586.586 ms` | **1.25× faster** (`-134.8 ms`) |
| `import app.main` (Peak RSS) | `84.27 MB` (p95 `84.31 MB`) | `84.82 MB` (p95 `84.87 MB`) | **`77.11 MB`** (p95 `77.27 MB`) | **`-7.16 MB`** (`-8.5%`) |

### 2. MIB Compilation, Bundle Loading & Browser Service

| Metric | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| `compile_cold_all` (cold Lark + cold `.tsmi`) | 5 | `219.474 ms` (p95 `230.843 ms`) | `263.722 ms` (p95 `275.305 ms`) | **`231.060 ms`** (p95 `236.542 ms`) | `0.95×` |
| `compile_warm_lark_cold_tsmi` | 5 | `235.191 ms` (p95 `246.198 ms`) | `139.085 ms` (p95 `142.172 ms`) | **`88.743 ms`** (p95 `90.156 ms`) | **2.65×** |
| `compile_warm_cache` | 8 | `13.796 ms` (p95 `14.431 ms`) | `16.876 ms` (p95 `17.781 ms`) | **`12.816 ms`** (p95 `14.258 ms`) | **1.08×** |
| `load_bundle_eager` | 25 | `2.937 ms` (p95 `3.202 ms`) | `3.312 ms` (p95 `3.671 ms`) | **`3.235 ms`** (p95 `3.411 ms`) | `0.91×` |
| `load_bundle_lazy` | 25 | — *(not available in 0.5.3)* | `1.036 ms` (p95 `1.125 ms`) | **`1.052 ms`** (p95 `1.552 ms`) | **2.79×** *(vs eager baseline)* |
| `load_bundle_lazy_plus_1_lookup` | 25 | — *(not available in 0.5.3)* | `2.069 ms` (p95 `2.215 ms`) | **`2.088 ms`** (p95 `3.091 ms`) | **1.41×** *(vs eager baseline)* |
| `browser_service.get_module_tree()` (178 nodes) | 25 | `0.139 ms` (p95 `0.179 ms`) | `0.116 ms` (p95 `0.131 ms`) | **`0.120 ms`** (p95 `0.137 ms`) | **1.16×** |
| `browser_service.get_oid_tree()` (22 descendants) | 25 | `0.079 ms` (p95 `0.095 ms`) | `0.078 ms` (p95 `0.089 ms`) | **`0.062 ms`** (p95 `0.071 ms`) | **1.27×** |
| `browser_service.resolve()` (100× lookups) | 25 | `0.257 ms` (`389,105.1 ops/s`) | `0.278 ms` (`359,712.2 ops/s`) | **`0.272 ms`** (`367,647.1 ops/s`) | `0.94×` |

### 3. Live Loopback SNMP Runtime (67-Object Responder)

#### Suite `RuntimeService` End-to-End Operations

| Operation | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| `RuntimeService.manager_get` (3 varbinds) | 25 | `6.926 ms` (p95 `8.058 ms`, `144.4 req/s`) | `7.866 ms` (p95 `8.651 ms`, `127.1 req/s`) | **`0.699 ms`** (p95 `0.928 ms`, **`1,430.6 req/s`**) | **9.91×** |
| `RuntimeService.manager_get_bulk` (`r=20`) | 25 | `7.498 ms` (p95 `9.179 ms`, `133.4 req/s`) | `8.170 ms` (p95 `9.261 ms`, `122.4 req/s`) | **`0.964 ms`** (p95 `1.079 ms`, **`1,037.3 req/s`**) | **7.78×** |
| `RuntimeService.manager_walk` (60 OIDs) | 20 | `17.257 ms` (p95 `27.860 ms`, `57.9 walks/s`, `3,476.8 oids/s`) | `18.758 ms` (p95 `20.380 ms`, `53.3 walks/s`, `3,198.6 oids/s`) | **`2.160 ms`** (p95 `2.367 ms`, **`463.0 walks/s`**, **`27,777.8 oids/s`**) | **7.99×** |

#### Direct `V2cManager` & `SnmpClientPool` Throughput Against Suite Responder

| Benchmark | `n` | Before (`v2.3.0`) | Upgrade-Only | After (`v2.4.0`) | Speedup (`v2.3.0 → v2.4.0`) |
|---|---:|---:|---:|---:|---:|
| Direct reused `V2cManager` GET (3 varbinds) | 100 | `2.714 ms` (p95 `2.964 ms`, `368.5 req/s`) | `3.108 ms` (p95 `3.459 ms`, `321.8 req/s`) | **`0.186 ms`** (p95 `0.222 ms`, **`5,376.3 req/s`**) | **14.59×** |
| Direct reused `V2cManager` bulkwalk (60 OIDs) | 30 | `12.801 ms` (p95 `13.463 ms`, `78.1 walks/s`, `4,687.1 oids/s`) | `13.500 ms` (p95 `14.530 ms`, `74.1 walks/s`, `4,444.4 oids/s`) | **`1.319 ms`** (p95 `1.494 ms`, **`758.2 walks/s`**, **`45,489.0 oids/s`**) | **9.71×** |
| Per-call `V2cManager` (cached bundle) GET (3 vb) | 50 | `3.087 ms` (p95 `3.378 ms`, `323.9 req/s`) | `3.627 ms` (p95 `4.139 ms`, `275.7 req/s`) | **`0.456 ms`** (p95 `0.784 ms`, **`2,193.0 req/s`**) | **6.77×** |
| Per-call `V2cManager` 20× concurrent GET | 15 | `61.509 ms` (p95 `75.387 ms`, `325.2 req/s`) | `68.397 ms` (p95 `73.772 ms`, `292.4 req/s`) | **`6.084 ms`** (p95 `7.204 ms`, **`3,287.3 req/s`**) | **10.11×** |
| `SnmpClientPool` sequential GET (3 vb, `1` socket) | 100 | — *(new in 0.7.x)* | `3.091 ms` (p95 `3.628 ms`, `323.5 req/s`) | **`0.198 ms`** (p95 `0.316 ms`, **`5,050.5 req/s`**) | **15.61×** *(vs upgrade-only)* |
| `SnmpClientPool` 20× concurrent GET (`1` socket) | 15 | — *(new in 0.7.x)* | `62.736 ms` (p95 `65.471 ms`, `318.8 req/s`) | **`4.031 ms`** (p95 `5.266 ms`, **`4,961.5 req/s`**) | **15.56×** *(vs upgrade-only)* / **15.26×** *(vs baseline per-call)* |

## Why `v2.4.0` Unlocked the 8–10× Runtime Speedup

The **Upgrade-Only** column demonstrates an important engineering lesson: upgrading `trishul-smi` (`0.5.3 → 0.5.5`) and `trishul-snmp` (`0.6.2 → 0.7.2`) immediately dropped cold library imports by **>21×** (`57–64 ms → 2.6–2.9 ms`) and warm-Lark compilation by **1.69×**, yet **did not improve live `RuntimeService` latency on its own** (`6.926 ms → 7.866 ms` on `manager_get`, `17.257 ms → 18.758 ms` on `manager_walk`).

Suite-side overhead completely masked upstream `trishul-snmp 0.7.2` wire speed until `v2.4.0` eliminated five bottlenecks across the backend:

1. **Eliminated per-call disk `load_bundle()` (`RT-01`)**: Previously, `RuntimeService._load_active_bundle()` deserialized the active `.tsmi` bundle from disk on every SNMP request (~`3 ms` of pure I/O and deserialization per call). `v2.4.0` reuses the in-memory `MibBundle` singleton from `backend/app/services/bundle_state.py`, invalidating only when `active_bundle_id` changes.
2. **Adopted `SnmpClientPool` (`RT-02`)**: Replaced per-request `async with V2cManager(...)` socket creation and teardown with a managed `SnmpClientPool` that multiplexes concurrent requests over a single shared UDP socket (`socket_count = 1`), cutting 20× concurrent GET batch latency from `61.509 ms` to `4.031 ms` (**15.26× faster**).
3. **Debounced stats broadcasts on the responder and WebSocket path (`API-01`)**: Previously, every incoming SNMP packet on the simulator responder triggered immediate stats/telemetry fan-out on the event loop, throttling even direct reused `V2cManager` requests against the local responder to ~`2.7–3.1 ms` per packet. Debouncing broadcasts and running concurrent bounded WS fan-out unlocked the responder to `0.186 ms` median (`5,376.3 req/s`).
4. **SQLite WAL mode & throttled session touches (`DB-01`)**: Enabled `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, `PRAGMA synchronous=NORMAL`, and `PRAGMA foreign_keys=ON`, combined with throttled session activity writes so high-rate SNMP and trap workloads no longer stall on SQLite write locks.
5. **Lazy imports & lazy bundle loading (`RT-04`)**: Combined `trishul-smi 0.5.5` / `trishul-snmp 0.7.2` lazy top-level imports with `load_bundle(path, lazy=True)` at lifespan startup and bundle activation, reducing FastAPI startup (`import app.main`) by `134.8 ms` (`678.525 ms → 543.679 ms`), peak RSS by `7.16 MB` (`84.27 MB → 77.11 MB`), and bundle load time by **2.79×** (`2.937 ms → 1.052 ms`).

## Future Optimization Reference / Backlog

The following optimizations are tracked for post-`v2.4.0` releases:

- **Virtualized large MIB trees & walk tables**: Adopt row virtualization in `BrowserWorkspace` and `WalkerWorkspace` for multi-hundred-MIB corpora and 50,000+ varbind walks beyond current pagination/windowing.
- **Streaming walks via `iter_bulkwalk`**: Stream walk results incrementally from `trishul-snmp`'s async `iter_bulkwalk` iterator over WebSockets/SSE so operators see rows immediately on large device tables and can cancel mid-walk with zero wasted buffer allocation.
- **`trishul-smi 0.6.0` adoption**: Adopt upstream `trishul-smi 0.6.0` permissive-mode grammar enhancements (including uppercase-initial enum labels tracked in Issue #44) and further cold-compile/schema indexing improvements.

## Related Documentation

- [Documentation Home](index.md)
- [Architecture Overview](architecture_overview.md)
- [v2.4.0 Hardening & Remediation Plan](reviews/v2.4.0-remediation-plan.md)
- [v2.3.0 Comprehensive Audit](reviews/v2.3.0-comprehensive-audit.md)
