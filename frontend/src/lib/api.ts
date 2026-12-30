import { checkedTrapExport } from './exportJson';
import type {
  AppMeta,
  AppSettings,
  AuthCheckResponse,
  BundleDiffResponse,
  BundleRecord,
  DecodeTrapResponse,
  DeleteMibBatchResponse,
  LoginResponse,
  MibBundleSummaryResponse,
  MibModuleTreeGroup,
  MibNodeRecord,
  MibObjectSearchItem,
  MibStatusResponse,
  ReceivedTrapEvent,
  ReloadMibsResponse,
  SaveSimulatorDataResponse,
  SendNotificationResponse,
  SimulatorActionResponse,
  SimulatorLogEntry,
  SimulatorStatus,
  StatsSnapshot,
  TrapActionResponse,
  TrapCatalogItem,
  TrapReceiverStatus,
  UploadMibsResponse,
  ValidateBatchResponse,
  WalkExecuteRequest,
  WalkExecuteResponse,
} from '../types/api';

export const TOKEN_KEY = 'trishul_token';
const USER_KEY = 'trishul_user';
const LEGACY_TOKEN_KEY = 'snmp_token';
const LEGACY_USER_KEY = 'snmp_username';

const DEFAULT_API_BASE = '/api';

export interface ApiBases {
  core: string;
  mib: string;
  snmp: string;
}

export function normalizeApiBase(base: string | undefined, fallback = DEFAULT_API_BASE): string {
  const trimmed = (base ?? '').trim();
  if (!trimmed) {
    return fallback.replace(/\/+$/, '');
  }
  return trimmed.replace(/\/+$/, '');
}

function joinApiUrl(base: string, path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return `${base}${normalizedPath}`;
}

export const CORE_API_BASE = normalizeApiBase(
  import.meta.env.VITE_CORE_API_BASE || DEFAULT_API_BASE
);
export const MIB_API_BASE = normalizeApiBase(
  import.meta.env.VITE_MIB_API_BASE || DEFAULT_API_BASE
);
export const SNMP_API_BASE = normalizeApiBase(
  import.meta.env.VITE_SNMP_API_BASE || DEFAULT_API_BASE
);

const runtimeApiBases: ApiBases = {
  core: CORE_API_BASE,
  mib: MIB_API_BASE,
  snmp: SNMP_API_BASE,
};

export function getApiBases(): ApiBases {
  return { ...runtimeApiBases };
}

export function configureApiBases(overrides: Partial<ApiBases>): ApiBases {
  if (overrides.core !== undefined) {
    runtimeApiBases.core = normalizeApiBase(overrides.core, CORE_API_BASE);
  }
  if (overrides.mib !== undefined) {
    runtimeApiBases.mib = normalizeApiBase(overrides.mib, MIB_API_BASE);
  }
  if (overrides.snmp !== undefined) {
    runtimeApiBases.snmp = normalizeApiBase(overrides.snmp, SNMP_API_BASE);
  }
  return getApiBases();
}

export function resetApiBases(): ApiBases {
  runtimeApiBases.core = CORE_API_BASE;
  runtimeApiBases.mib = MIB_API_BASE;
  runtimeApiBases.snmp = SNMP_API_BASE;
  return getApiBases();
}

export function coreUrl(path: string): string {
  return joinApiUrl(runtimeApiBases.core, path);
}

export function mibUrl(path: string): string {
  return joinApiUrl(runtimeApiBases.mib, path);
}

export function snmpUrl(path: string): string {
  return joinApiUrl(runtimeApiBases.snmp, path);
}

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn;
}

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(LEGACY_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredSession(token: string, username: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, username);
    // Migrate legacy-only logins. Keeping a second token here would revive
    // the signed-out identity when a different tab removes localStorage.
    sessionStorage.removeItem(LEGACY_TOKEN_KEY);
    sessionStorage.removeItem(LEGACY_USER_KEY);
  } catch {
    // ignore storage quota errors
  }
}

export function clearStoredSession(): void {
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    sessionStorage.removeItem(LEGACY_TOKEN_KEY);
    sessionStorage.removeItem(LEGACY_USER_KEY);
  } catch {
    // ignore
  }
}

export function getStoredUsername(): string {
  try {
    return (
      localStorage.getItem(USER_KEY) ||
      sessionStorage.getItem(LEGACY_USER_KEY) ||
      'admin'
    );
  } catch {
    return 'admin';
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function buildAuthHeaders(extra?: Record<string, string>, token = getStoredToken()): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) };
  if (token) {
    headers['X-Auth-Token'] = token;
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

/** Format FastAPI/Pydantic JSON error payloads including 422 validation error arrays. */
export function formatApiErrorDetail(data: unknown, status: number): string {
  if (data && typeof data === 'object') {
    const rec = data as { detail?: unknown; message?: unknown; error?: unknown };
    if (Array.isArray(rec.detail)) {
      const items = rec.detail
        .map((entry) => {
          if (typeof entry === 'string') return entry;
          if (entry && typeof entry === 'object') {
            const err = entry as { loc?: Array<string | number>; msg?: string; type?: string };
            const loc = Array.isArray(err.loc)
              ? err.loc.filter((part) => part !== 'body').join('.')
              : '';
            const msg = err.msg || err.type || 'Validation error';
            return loc ? `${loc}: ${msg}` : msg;
          }
          return '';
        })
        .filter(Boolean);
      if (items.length > 0) return items.join('; ');
    }
    if (typeof rec.detail === 'string' && rec.detail.trim()) return rec.detail;
    if (typeof rec.message === 'string' && rec.message.trim()) return rec.message;
    if (typeof rec.error === 'string' && rec.error.trim()) return rec.error;
  }
  return `HTTP ${status}`;
}

export async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const data: unknown = await res.json();
    return formatApiErrorDetail(data, res.status);
  } catch {
    return `HTTP ${res.status}`;
  }
}

async function requestJson<T>(
  url: string,
  options: RequestInit = {},
  opts: { auth?: boolean; token?: string } = {}
): Promise<T> {
  const useAuth = opts.auth !== false;
  const headers: Record<string, string> = useAuth ? buildAuthHeaders(undefined, opts.token) : {};
  const isFormData = options.body instanceof FormData;
  if (!isFormData && options.body != null && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  const mergedHeaders = {
    ...headers,
    ...(options.headers ? Object.fromEntries(new Headers(options.headers).entries()) : {}),
  };

  const res = await fetch(url, {
    ...options,
    headers: mergedHeaders,
    cache: 'no-store',
  });

  const isAuthEndpoint = /\/settings\/(login|check)(?:[?#]|$)/.test(url);
  if (res.status === 401 && useAuth && !isAuthEndpoint && (headers['X-Auth-Token'] || null) === getStoredToken()) {
    unauthorizedHandler?.();
  }

  if (!res.ok) {
    const msg = await parseErrorMessage(res);
    throw new ApiError(msg, res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

async function requestBlob(url: string, body?: unknown, signal?: AbortSignal, expectedJsonArray = false): Promise<{ blob: Blob; filename: string }> {
  const token = getStoredToken();
  const res = await fetch(url, {
    method: body === undefined ? 'GET' : 'POST',
    signal,
    cache: 'no-store',
    headers: buildAuthHeaders(body === undefined ? {} : { 'Content-Type': 'application/json' }, token),
    body: JSON.stringify(body),
  });
  if (res.status === 401 && token === getStoredToken()) {
    unauthorizedHandler?.();
  }
  if (!res.ok) {
    throw new ApiError(await parseErrorMessage(res), res.status);
  }
  if (expectedJsonArray && res.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json') {
    throw new ApiError('Expected a JSON trap export; check the API/server version and retry.', res.status);
  }
  const disp = res.headers.get('content-disposition') || '';
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : 'trishul-export.bin';
  if (expectedJsonArray) {
    try {
      if (!res.body) throw new Error();
      const validated = new Response(checkedTrapExport(res.body), { headers: { 'Content-Type': 'application/json' } });
      return { blob: await validated.blob(), filename };
    } catch {
      throw new ApiError('Invalid JSON trap export; no file was downloaded.', res.status);
    }
  }
  return { blob: await res.blob(), filename };
}

export const api = {
  // System & Auth
  getMeta: (signal?: AbortSignal) => requestJson<AppMeta>(coreUrl('/meta'), { signal }, { auth: false }),
  checkAuth: (signal?: AbortSignal) => requestJson<AuthCheckResponse>(coreUrl('/settings/check'), { signal }),
  login: (username: string, password: string) =>
    requestJson<LoginResponse>(
      coreUrl('/settings/login'),
      { method: 'POST', body: JSON.stringify({ username, password }) },
      { auth: false }
    ),
  logout: () => requestJson<{ status: string }>(coreUrl('/settings/logout'), { method: 'POST' }),
  updateCredentials: (payload: { current_password: string; username: string; password: string }) =>
    requestJson<{ status: string; message?: string; reauth_required?: boolean }>(coreUrl('/settings/auth'), {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getAppSettings: (signal?: AbortSignal) => requestJson<AppSettings>(coreUrl('/settings/app'), { signal }),
  updateAppSettings: (payload: Partial<AppSettings>) =>
    requestJson<AppSettings>(coreUrl('/settings/app'), {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Stats
  getStats: (signal?: AbortSignal) => requestJson<StatsSnapshot>(coreUrl('/stats'), { signal }),
  resetStats: () => requestJson<{ status: string }>(coreUrl('/stats'), { method: 'DELETE' }),

  // Simulator
  getSimulatorStatus: (signal?: AbortSignal) =>
    requestJson<SimulatorStatus>(snmpUrl('/simulator/status'), { signal }),
  startSimulator: (port: number, community: string) =>
    requestJson<SimulatorActionResponse>(snmpUrl('/simulator/start'), {
      method: 'POST',
      body: JSON.stringify({ port, community }),
    }),
  stopSimulator: () => requestJson<SimulatorActionResponse>(snmpUrl('/simulator/stop'), { method: 'POST' }),
  restartSimulator: () => requestJson<SimulatorActionResponse>(snmpUrl('/simulator/restart'), { method: 'POST' }),
  getSimulatorData: (signal?: AbortSignal) =>
    requestJson<Record<string, unknown>>(snmpUrl('/simulator/data'), { signal }),
  saveSimulatorData: (data: Record<string, unknown>) =>
    requestJson<SaveSimulatorDataResponse>(snmpUrl('/simulator/data'), {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  getSimulatorLogs: (limit = 200, signal?: AbortSignal) =>
    requestJson<{ items?: SimulatorLogEntry[]; logs?: SimulatorLogEntry[]; count?: number }>(
      snmpUrl(`/simulator/logs?limit=${limit}`),
      { signal }
    ),
  clearSimulatorLogs: () => requestJson<{ status: string }>(snmpUrl('/simulator/logs'), { method: 'DELETE' }),

  // Walker
  executeWalk: (payload: WalkExecuteRequest, signal?: AbortSignal) =>
    requestJson<WalkExecuteResponse>(snmpUrl('/walk/execute'), {
      method: 'POST',
      body: JSON.stringify(payload),
      signal,
    }),

  // Traps
  getTrapStatus: (signal?: AbortSignal) => requestJson<TrapReceiverStatus>(snmpUrl('/traps/status'), { signal }),
  startTrapReceiver: (port: number, community: string, resolveMibs: boolean) =>
    requestJson<TrapActionResponse>(snmpUrl('/traps/start'), {
      method: 'POST',
      body: JSON.stringify({ port, community, resolve_mibs: resolveMibs }),
    }),
  stopTrapReceiver: () => requestJson<TrapActionResponse>(snmpUrl('/traps/stop'), { method: 'POST' }),
  setTrapResolveMibs: (resolveMibs: boolean) =>
    requestJson<TrapActionResponse>(snmpUrl('/traps/resolve-mibs'), {
      method: 'POST',
      body: JSON.stringify({ resolve_mibs: resolveMibs }),
    }),
  listReceivedTraps: (limit = 100, offset = 0, signal?: AbortSignal) =>
    requestJson<{ data?: ReceivedTrapEvent[]; traps?: ReceivedTrapEvent[]; total: number; limit?: number; offset?: number }>(
      snmpUrl(`/traps?limit=${limit}&offset=${offset}`),
      { signal }
    ),
  exportReceivedTraps: (signal?: AbortSignal) => requestBlob(snmpUrl('/traps/export'), undefined, signal, true),
  clearReceivedTraps: (token?: string) => requestJson<{ status: string }>(snmpUrl('/traps'), { method: 'DELETE' }, { token }),
  deleteReceivedTrap: (eventId: number, token?: string, timestamp?: string) =>
    requestJson<{ status: string }>(snmpUrl(`/traps/${eventId}${timestamp ? '?expected_at=' + encodeURIComponent(timestamp) : ''}`), { method: 'DELETE' }, { token }),
  sendTrap: (
    payload: {
      target: string;
      port: number;
      community: string;
      oid: string;
      varbinds: Array<{ oid: string; type: string; value: string }>;
    },
    asInform = false
  ) =>
    requestJson<SendNotificationResponse>(
      snmpUrl(asInform ? '/traps/send-inform' : '/traps/send'),
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  replayTrap: (
    eventId: number,
    override?: {
      host?: string | null;
      port?: number | null;
      community?: string | null;
      timeout?: number | null;
      retries?: number | null;
    }
  ) =>
    requestJson<{ status: string; message?: string }>(snmpUrl(`/traps/replay/${eventId}`), {
      method: 'POST',
      body: JSON.stringify(override || {}),
    }),
  decodeTrapPayload: (payload: {
    payload: string;
    encoding: 'hex' | 'base64';
    source_host?: string | null;
    source_port?: number | null;
  }) =>
    requestJson<DecodeTrapResponse>(snmpUrl('/traps/decode'), {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // MIB Browser
  getBrowseModules: (signal?: AbortSignal) =>
    requestJson<{
      modules: Array<{ name: string; objects: number; notifications: number }>;
      active_bundle_id?: number | null;
    }>(mibUrl('/mibs/browse/modules'), { signal }),
  getModuleTree: (moduleName?: string, typeFilter?: string, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    if (moduleName) params.set('module', moduleName);
    if (typeFilter) params.set('type_filter', typeFilter);
    const qs = params.toString();
    return requestJson<{ modules: MibModuleTreeGroup[]; count: number }>(
      mibUrl(`/mibs/browse/tree/module${qs ? `?${qs}` : ''}`),
      { signal }
    );
  },
  getOidTree: (rootOid: string, moduleName?: string, typeFilter?: string, depth = 1, signal?: AbortSignal) => {
    const params = new URLSearchParams({ root_oid: rootOid, depth: String(depth) });
    if (moduleName) params.set('module', moduleName);
    if (typeFilter) params.set('type_filter', typeFilter);
    return requestJson<{ root: MibNodeRecord | null; children: MibNodeRecord[]; total_descendants: number }>(
      mibUrl(`/mibs/browse/tree/oid?${params.toString()}`),
      { signal }
    );
  },
  searchBrowse: (query: string, moduleName?: string, typeFilter?: string, limit = 60, signal?: AbortSignal) => {
    const params = new URLSearchParams({ query, limit: String(limit) });
    if (moduleName) params.set('module', moduleName);
    if (typeFilter) params.set('type_filter', typeFilter);
    return requestJson<{ results: MibNodeRecord[]; count: number }>(
      mibUrl(`/mibs/browse/search?${params.toString()}`),
      { signal }
    );
  },
  getBrowseNode: (oid: string, moduleName?: string, signal?: AbortSignal) => {
    const qs = moduleName ? `?module=${encodeURIComponent(moduleName)}` : '';
    return requestJson<{
      node: MibNodeRecord | null;
      breadcrumb: Array<{ oid: string; name: string; full_name: string; module: string }>;
      trap_objects: Array<{
        name: string;
        full_name: string;
        module: string;
        oid: string;
        syntax: string;
        input_type: string;
      }>;
    }>(mibUrl(`/mibs/browse/node/${encodeURIComponent(oid)}${qs}`), { signal });
  },

  // MIB Manager & Bundles
  getBundleSummary: (signal?: AbortSignal) =>
    requestJson<MibBundleSummaryResponse>(mibUrl('/mibs/bundle-summary'), { signal }),
  getMibStatus: (signal?: AbortSignal) => requestJson<MibStatusResponse>(mibUrl('/mibs/status'), { signal }),
  getTrapCatalog: (signal?: AbortSignal) => requestJson<{ traps: TrapCatalogItem[] }>(mibUrl('/mibs/traps'), { signal }),
  searchObjects: (search = '', limit = 50, signal?: AbortSignal) =>
    requestJson<{ objects: MibObjectSearchItem[] }>(
      mibUrl(`/mibs/objects?search=${encodeURIComponent(search)}&limit=${limit}`),
      { signal }
    ),
  resolveOid: (oid: string, mode: 'numeric' | 'symbolic' = 'numeric', signal?: AbortSignal) =>
    requestJson<{ resolved: boolean; output: string; input: string }>(
      mibUrl(`/mibs/resolve?oid=${encodeURIComponent(oid)}&mode=${mode}`),
      { signal }
    ),
  validateMibBatch: (files: File[], sourceGroup: string, signal?: AbortSignal) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f));
    fd.append('source_group', sourceGroup || 'common');
    return requestJson<ValidateBatchResponse>(mibUrl('/mibs/validate-batch'), {
      method: 'POST',
      body: fd,
      signal,
    });
  },
  uploadMibs: (
    files: File[],
    opts: { sourceGroup: string; compileMode?: 'full' | 'partial'; compileTargets?: string[] }
  ) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f));
    fd.append('source_group', opts.sourceGroup || 'common');
    fd.append('compile_mode', opts.compileMode || 'full');
    if (opts.compileTargets) {
      fd.append('compile_targets', JSON.stringify(opts.compileTargets));
    }
    return requestJson<UploadMibsResponse>(mibUrl('/mibs/upload'), {
      method: 'POST',
      body: fd,
    });
  },
  reloadMibs: () => requestJson<ReloadMibsResponse>(mibUrl('/mibs/reload'), { method: 'POST' }),
  deleteMibBatch: (paths: string[]) =>
    requestJson<DeleteMibBatchResponse>(mibUrl('/mibs/delete-batch'), {
      method: 'POST',
      body: JSON.stringify({ paths }),
    }),
  downloadMibSources: (paths: string[]) => requestBlob(mibUrl('/mibs/download'), { paths }),
  exportMibCatalog: (payload: {
    format: 'json' | 'csv';
    export_type?: string;
    modules?: string[];
    notifications?: string[];
    source_groups?: string[];
  }) => requestBlob(mibUrl('/mibs/export'), payload),

  listBundles: (signal?: AbortSignal) =>
    requestJson<{
      bundles: BundleRecord[];
      active_bundle_id: number | null;
      previous_active_bundle_id: number | null;
      recompile_recommended?: boolean;
    }>(mibUrl('/bundles'), { signal }),
  diffBundle: (bundleId: number, against?: number | null, signal?: AbortSignal) => {
    const qs = against != null ? `?against=${against}` : '';
    return requestJson<BundleDiffResponse>(mibUrl(`/bundles/${bundleId}/diff${qs}`), { signal });
  },
  activateBundle: (bundleId: number) =>
    requestJson<{ status?: string; active_bundle_id?: number }>(mibUrl(`/bundles/${bundleId}/activate`), {
      method: 'POST',
    }),
};
