import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import {
  TOKEN_KEY,
  ApiError,
  api,
  clearStoredSession,
  getApiBases,
  getStoredToken,
  getStoredUsername,
  setStoredSession,
  setUnauthorizedHandler,
} from '../lib/api';
import { RECENT_TRAP_LIMIT, trapOrder } from '../lib/trapHistory';
import { toggleSimulatorService, toggleTrapReceiverService } from '../lib/serviceActions';
import { appendBatchedSimulatorLog, normalizeSimulatorLog } from '../lib/workbench';
import { telemetryStore, type WsStatus } from './telemetryStore';
import type {
  AppMeta,
  MibSummary,
  ReceivedTrapEvent,
  SimulatorActionResponse,
  SimulatorLogEntry,
  SimulatorStatus,
  StatsSnapshot,
  TrapActionResponse,
  TrapReceiverStatus,
  WorkbenchHandoff,
  WorkspaceId,
} from '../types/api';

export type ThemeMode = 'light' | 'dark';
export type { WsStatus };

export interface ToastItem {
  id: number;
  message: string;
  tone: 'success' | 'error' | 'warning' | 'info';
}

export interface ConfirmOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'danger' | 'primary';
}

interface ConfirmState extends ConfirmOptions {
  resolve: (value: boolean) => void;
}

interface WorkbenchContextValue {
  // Meta & Theme
  meta: AppMeta | null;
  theme: ThemeMode;
  toggleTheme: () => void;

  // Auth
  authChecking: boolean;
  authenticated: boolean;
  username: string;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  invalidateLocalSession: () => void;

  // Navigation & Cross-workspace handoffs
  activeWorkspace: WorkspaceId;
  navigate: (workspace: WorkspaceId, handoff?: WorkbenchHandoff) => void;
  handoff: WorkbenchHandoff | null;
  clearHandoff: () => void;
  paletteOpen: boolean;
  setPaletteOpen: React.Dispatch<React.SetStateAction<boolean>>;

  // Catalog & telemetry actions (live telemetry slices live in telemetryStore)
  mibSummary: MibSummary | null;
  mibRefreshVersion: number;
  trapsPaused: boolean;
  setTrapsPaused: React.Dispatch<React.SetStateAction<boolean>>;
  bufferedTrapCount: number;
  refreshLiveState: () => Promise<void>;
  mergeMibSummary: (partial: Partial<MibSummary>) => void;
  clearLocalSimulatorLogs: () => void;
  beginTrapSnapshot: () => (rows: ReceivedTrapEvent[]) => boolean;
  beginTrapRemoval: (id?: number, timestamp?: string) => {
    remove: () => Promise<void>;
    isCurrent: () => boolean;
    commit: () => Promise<number | null>;
  };
  toggleSimulator: (override?: { port?: number; community?: string }) => Promise<SimulatorActionResponse>;
  toggleTrapReceiver: (override?: {
    port?: number;
    community?: string;
    resolveMibs?: boolean;
  }) => Promise<TrapActionResponse>;

  // Feedback
  toasts: ToastItem[];
  notify: (message: string, tone?: ToastItem['tone']) => void;
  dismissToast: (id: number) => void;
  confirm: (options: ConfirmOptions) => Promise<boolean>;
  confirmState: ConfirmState | null;
  resolveConfirm: (result: boolean) => void;
}

const VALID_WORKSPACES: WorkspaceId[] = [
  'overview',
  'simulator',
  'walker',
  'traps',
  'browser',
  'mibs',
  'settings',
];

const WORKSPACE_TITLES: Record<WorkspaceId, string> = {
  overview: 'Overview',
  simulator: 'Simulator',
  walker: 'Walk & Parse',
  traps: 'Trap Console',
  browser: 'MIB Browser',
  mibs: 'MIB Manager',
  settings: 'Settings',
};

const WS_PING_INTERVAL_MS = 25000;
const WS_PONG_TIMEOUT_MS = 5000;
const WS_RECONNECT_BASE_MS = 1000;
const WS_RECONNECT_MAX_MS = 30000;
const REST_OFFLINE_POLL_MS = 5000;
function newestTraps(rows: ReceivedTrapEvent[]): ReceivedTrapEvent[] {
  const seen = new Set<number>();
  return rows.filter((row) => {
    if (row.id == null) return false;
    if (seen.has(row.id)) return false;
    seen.add(row.id);
    return true;
  }).sort(trapOrder).slice(0, RECENT_TRAP_LIMIT);
}

function workspaceFromLocation(): WorkspaceId {
  const path = window.location.pathname.replace(/^\/(?:next\/?)?/, '').replace(/\/+$/, '');
  const segment = path.split('/')[0] as WorkspaceId;
  if (VALID_WORKSPACES.includes(segment)) return segment;
  const hash = window.location.hash.replace(/^#/, '') as WorkspaceId;
  if (hash === ('dashboard' as unknown as WorkspaceId)) return 'overview';
  if (VALID_WORKSPACES.includes(hash)) return hash;
  return 'overview';
}

function getInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem('trishul_theme');
    if (saved === 'dark' || saved === 'light') return saved;
    if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches) {
      return 'dark';
    }
  } catch {
    // ignore storage/media errors
  }
  return 'light';
}

function buildCoreWebSocketUrl(): string {
  const coreBase = getApiBases().core.replace(/\/+$/, '');
  const wsUrl = new URL(`${coreBase}/ws`, window.location.origin);
  wsUrl.protocol = wsUrl.protocol === 'https:' || wsUrl.protocol === 'wss:' ? 'wss:' : 'ws:';
  return wsUrl.toString();
}

const WorkbenchContext = createContext<WorkbenchContextValue | null>(null);

export const WorkbenchProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [meta, setMeta] = useState<AppMeta | null>(null);
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);

  const [authChecking, setAuthChecking] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [username, setUsername] = useState<string>(() => getStoredUsername());

  const [activeWorkspace, setActiveWorkspace] = useState<WorkspaceId>(() => workspaceFromLocation());
  const [handoff, setHandoff] = useState<WorkbenchHandoff | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);

  const [mibSummary, setMibSummary] = useState<MibSummary | null>(null);
  const [mibRefreshVersion, setMibRefreshVersion] = useState(0);
  const [trapsPaused, setPaused] = useState(false);
  const [bufferedTrapCount, setBufferedTrapCount] = useState(0);
  const sessionGeneration = useRef(0);
  const checkedToken = useRef(getStoredToken());
  const [authRevision, setAuthRevision] = useState(0);
  const historyNeedsRead = useRef(false);
  const stagedTraps = useRef<ReceivedTrapEvent[] | null>(null);
  const arrivals = useRef<{ seq: number; row: ReceivedTrapEvent }[]>([]);
  const trapsPausedRef = useRef(false);
  // A notification without a database id cannot be recovered by REST.
  const unsavedTraps = useRef<ReceivedTrapEvent[]>([]);

  const presentTraps = useCallback((persisted: ReceivedTrapEvent[]) => {
    const rows = unsavedTraps.current.length
      ? [...persisted.filter(row => row.id != null), ...unsavedTraps.current].sort(trapOrder) : persisted;
    if (trapsPausedRef.current) {
      stagedTraps.current = rows;
      const visible = new Set(telemetryStore.getSnapshot().recentTraps.map((t) => t.id ?? t));
      setBufferedTrapCount(rows.filter((row) => !visible.has(row.id ?? row)).length);
    } else {
      telemetryStore.setRecentTraps(rows);
    }
  }, []);

  const setTrapsPaused = useCallback((next: React.SetStateAction<boolean>) => {
    const paused = typeof next === 'function' ? next(trapsPausedRef.current) : next;
    trapsPausedRef.current = paused;
    setPaused(paused);
    if (!paused && stagedTraps.current !== null) {
      telemetryStore.setRecentTraps(stagedTraps.current);
      stagedTraps.current = null;
      setBufferedTrapCount(0);
    }
  }, []);

  // Monotonic sequence counters prevent stale REST polls from clobbering newer WS events
  const liveSeqRef = useRef(0);
  const domainSeqRef = useRef({
    simulator: 0,
    trap: 0,
    stats: 0,
    mibs: 0,
    logs: 0,
    traps: 0,
  });

  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastSeqRef = useRef(1);
  const toastTimersRef = useRef<Map<number, number>>(new Map());

  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const pendingConfirmRef = useRef<ConfirmState | null>(null);

  const clearTelemetryState = useCallback(() => {
    sessionGeneration.current++;
    checkedToken.current = null;
    historyNeedsRead.current = false;
    unsavedTraps.current = [];
    pendingConfirmRef.current?.resolve(false);
    pendingConfirmRef.current = null;
    setConfirmState(null);
    const seq = ++liveSeqRef.current;
    domainSeqRef.current.simulator = seq;
    domainSeqRef.current.trap = seq;
    domainSeqRef.current.stats = seq;
    domainSeqRef.current.mibs = seq;
    domainSeqRef.current.logs = seq;
    domainSeqRef.current.traps = seq;
    arrivals.current = [];
    stagedTraps.current = null;
    trapsPausedRef.current = false;
    setPaused(false);
    setBufferedTrapCount(0);
    setMibSummary(null);
    telemetryStore.clearTelemetry();
  }, []);

  const notify = useCallback((message: string, tone: ToastItem['tone'] = 'info') => {
    const id = toastSeqRef.current++;
    setToasts((prev) => {
      const next = [...prev.slice(-3), { id, message, tone }];
      const keptIds = new Set(next.map((t) => t.id));
      for (const dropped of prev) {
        if (!keptIds.has(dropped.id)) {
          const oldTimer = toastTimersRef.current.get(dropped.id);
          if (oldTimer !== undefined) {
            window.clearTimeout(oldTimer);
            toastTimersRef.current.delete(dropped.id);
          }
        }
      }
      return next;
    });
    const timer = window.setTimeout(() => {
      toastTimersRef.current.delete(id);
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3600);
    toastTimersRef.current.set(id, timer);
  }, []);

  const dismissToast = useCallback((id: number) => {
    const timer = toastTimersRef.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const confirm = useCallback((options: ConfirmOptions): Promise<boolean> => {
    if (pendingConfirmRef.current) {
      pendingConfirmRef.current.resolve(false);
      pendingConfirmRef.current = null;
    }
    return new Promise<boolean>((resolve) => {
      const token = checkedToken.current;
      const generation = sessionGeneration.current;
      const next: ConfirmState = { ...options, resolve: (approved) =>
        resolve(approved && generation === sessionGeneration.current && token === getStoredToken()) };
      pendingConfirmRef.current = next;
      setConfirmState(next);
    });
  }, []);

  const resolveConfirm = useCallback((result: boolean) => {
    const current = pendingConfirmRef.current;
    if (current) {
      pendingConfirmRef.current = null;
      current.resolve(result);
    }
    setConfirmState(null);
  }, []);

  // Clean up pending toast timers and confirm promise on unmount
  useEffect(() => {
    const timers = toastTimersRef.current;
    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
      if (pendingConfirmRef.current) {
        pendingConfirmRef.current.resolve(false);
        pendingConfirmRef.current = null;
      }
    };
  }, []);

  // Sync theme across data-theme (trishul-ui), .dark (Tailwind), colorScheme, and localStorage
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute('data-theme', theme);
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    root.style.colorScheme = theme;
    try {
      localStorage.setItem('trishul_theme', theme);
    } catch {
      // ignore
    }
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((t) => (t === 'dark' ? 'light' : 'dark'));
  }, []);

  // Sync browser document title with active workspace
  useEffect(() => {
    const workspaceTitle = WORKSPACE_TITLES[activeWorkspace] || 'Workbench';
    const appName = meta?.name || 'Trishul SNMP Suite';
    document.title = `${workspaceTitle} · ${appName}`;
  }, [activeWorkspace, meta]);

  // History navigation
  const navigate = useCallback((workspace: WorkspaceId, nextHandoff?: WorkbenchHandoff) => {
    setActiveWorkspace(workspace);
    if (nextHandoff) {
      setHandoff(nextHandoff);
    }
    const targetUrl = workspace === 'overview' ? '/' : `/${workspace}`;
    if (window.location.pathname !== targetUrl) {
      window.history.pushState({ workspace }, '', targetUrl);
    }
  }, []);

  const clearHandoff = useCallback(() => setHandoff(null), []);

  useEffect(() => {
    const onPopState = () => {
      setActiveWorkspace(workspaceFromLocation());
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  // Global Cmd+K / Ctrl+K shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (authenticated) {
          setPaletteOpen((open) => !open);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [authenticated]);

  // Unauthorized guard
  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearStoredSession();
      setAuthenticated(false);
      clearTelemetryState();
    });
    return () => setUnauthorizedHandler(null);
  }, [clearTelemetryState]);

  // Storage events arrive asynchronously. Cancel the previous operator's UI
  // immediately, then verify the replacement with the normal boot path.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.storageArea !== localStorage || (event.key !== TOKEN_KEY && event.key !== null)) return;
      clearTelemetryState();
      setAuthenticated(false);
      setAuthChecking(true);
      setAuthRevision(n => n + 1);
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [clearTelemetryState]);

  // Boot meta + auth check
  useEffect(() => {
    let active = true;
    const generation = sessionGeneration.current;
    (async () => {
      try {
        const appMeta = await api.getMeta();
        if (active) setMeta(appMeta);
      } catch {
        // ignore meta fetch error
      }

      const token = getStoredToken();
      if (!token) {
        if (active) {
          setAuthenticated(false);
          setAuthChecking(false);
        }
        return;
      }

      try {
        const res = await api.checkAuth();
        if (active && token === getStoredToken() && generation === sessionGeneration.current) {
          if (res.status === 'authenticated' && Boolean(res.user)) {
            checkedToken.current = token;
            setStoredSession(token, res.user);
            setAuthenticated(true);
            setUsername(res.user);
          } else {
            clearStoredSession();
            setAuthenticated(false);
          }
        }
      } catch (err) {
        if (active && token === getStoredToken() && generation === sessionGeneration.current) {
          if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
            clearStoredSession();
            setAuthenticated(false);
          } else {
            // Preserve stored session on transient network/5xx errors so reconnect can recover
            checkedToken.current = token;
            setAuthenticated(true);
            setUsername(getStoredUsername());
          }
        }
      } finally {
        if (active && generation === sessionGeneration.current) setAuthChecking(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [authRevision]);

  const mergeMibSummary = useCallback((partial: Partial<MibSummary>) => {
    setMibSummary((prev) => ({
      loaded: partial.loaded !== undefined ? partial.loaded : prev?.loaded,
      failed: partial.failed !== undefined ? partial.failed : prev?.failed,
      traps_available:
        partial.traps_available !== undefined ? partial.traps_available : prev?.traps_available,
      total: partial.total !== undefined ? partial.total : prev?.total,
      source_files: partial.source_files !== undefined ? partial.source_files : prev?.source_files,
      active_bundle_id:
        partial.active_bundle_id !== undefined ? partial.active_bundle_id : prev?.active_bundle_id,
      active_bundle_key:
        partial.active_bundle_key !== undefined ? partial.active_bundle_key : prev?.active_bundle_key,
      total_objects:
        partial.total_objects !== undefined ? partial.total_objects : prev?.total_objects,
      producer_version:
        partial.producer_version !== undefined ? partial.producer_version : prev?.producer_version,
      missing_capabilities: partial.missing_capabilities ?? prev?.missing_capabilities,
      recompile_recommended:
        partial.recompile_recommended !== undefined
          ? partial.recompile_recommended
          : prev?.recompile_recommended,
      needs_recompile:
        partial.needs_recompile !== undefined
          ? partial.needs_recompile
          : partial.recompile_recommended !== undefined
            ? partial.recompile_recommended
            : prev?.needs_recompile,
    }));
  }, []);

  // A completed first page is authoritative, except for socket arrivals since
  // that request began. A later clear/delete, session reset, or newer completed
  // page supersedes it. Both reconnect polling and the Traps table use this path.
  const beginTrapSnapshot = useCallback(() => {
    const seq = ++liveSeqRef.current;
    return (rows: ReceivedTrapEvent[]) => {
      if (seq <= domainSeqRef.current.traps) return false;
      domainSeqRef.current.traps = seq;
      arrivals.current = arrivals.current.filter((event) => event.seq > seq);
      presentTraps(newestTraps([...arrivals.current.map((event) => event.row), ...rows]));
      return true;
    };
  }, [presentTraps]);

  const readTrapWindow = useCallback(async () => {
    const apply = beginTrapSnapshot();
    const page = await api.listReceivedTraps(RECENT_TRAP_LIMIT, 0);
    return apply(page.data || page.traps || []) ? page.total : null;
  }, [beginTrapSnapshot]);

  const beginTrapRemoval = useCallback((id?: number, timestamp?: string) => {
    const generation = sessionGeneration.current;
    const token = checkedToken.current;
    const isCurrent = () => !!token && token === getStoredToken() && generation === sessionGeneration.current;
    const remove = async () => {
      if (!token || !isCurrent()) throw new Error('Session changed; select the action again.');
      // Bind the HTTP credential to the originating action; never substitute
      // a credential subsequently written by another tab.
      if (id === undefined) await api.clearReceivedTraps(token);
      else await api.deleteReceivedTrap(id, token, timestamp);
    };
    const commit = async () => {
      if (!isCurrent()) return null;
      domainSeqRef.current.traps = ++liveSeqRef.current;
      historyNeedsRead.current = true;
      arrivals.current = [];
      if (id === undefined) unsavedTraps.current = [];
      const remaining = (rows: ReceivedTrapEvent[]) => id === undefined ? [] : rows.filter((row) => row.id !== id);
      telemetryStore.setRecentTraps(remaining);
      if (stagedTraps.current !== null) presentTraps(remaining(stagedTraps.current));

      // Frame receipt and DELETE ack are not persistence order. The server
      // may already have reused a numeric id. From this point, only bounded
      // database reads can put a frame's row back in this session's history.
      try {
        return await readTrapWindow();
      } catch {
        if (isCurrent()) notify('History changed, but could not be refreshed. Use Refresh to retry.', 'warning');
        return null;
      }
    };
    return { isCurrent, remove, commit };
  }, [readTrapWindow, notify, presentTraps]);

  const refreshLiveState = useCallback(async () => {
    const seq = ++liveSeqRef.current;
    const applyTraps = beginTrapSnapshot();
    const [simRes, trpRes, stRes, bundleRes, logsRes, trapsRes] = await Promise.allSettled([
      api.getSimulatorStatus(),
      api.getTrapStatus(),
      api.getStats(),
      api.getBundleSummary(),
      api.getSimulatorLogs(200),
      api.listReceivedTraps(RECENT_TRAP_LIMIT, 0),
    ]);

    if (simRes.status === 'fulfilled' && seq > domainSeqRef.current.simulator) {
      domainSeqRef.current.simulator = seq;
      telemetryStore.setSimulatorStatus(simRes.value);
    }
    if (trpRes.status === 'fulfilled' && seq > domainSeqRef.current.trap) {
      domainSeqRef.current.trap = seq;
      telemetryStore.setTrapStatus(trpRes.value);
    }
    if (stRes.status === 'fulfilled' && seq > domainSeqRef.current.stats) {
      domainSeqRef.current.stats = seq;
      telemetryStore.setStats(stRes.value);
    }
    if (bundleRes.status === 'fulfilled' && seq > domainSeqRef.current.mibs) {
      domainSeqRef.current.mibs = seq;
      const summary = bundleRes.value;
      mergeMibSummary({
        active_bundle_id: summary.active_bundle_id,
        producer_version: summary.producer_version,
        missing_capabilities: summary.missing_capabilities,
        recompile_recommended: summary.recompile_recommended,
        needs_recompile: summary.recompile_recommended,
      });
    }
    if (logsRes.status === 'fulfilled' && seq > domainSeqRef.current.logs) {
      domainSeqRef.current.logs = seq;
      const rawLogs = logsRes.value.items || logsRes.value.logs || [];
      telemetryStore.setSimulatorLogs(rawLogs.map((entry) => normalizeSimulatorLog(entry)));
    }
    if (trapsRes.status === 'fulfilled') {
      applyTraps(trapsRes.value.data || trapsRes.value.traps || []);
    }
  }, [beginTrapSnapshot, mergeMibSummary]);

  // Managed WebSocket connection with 5s pong watchdog, jittered exponential backoff,
  // online listener, reconnect resync, and offline REST fallback polling
  useEffect(() => {
    if (!authenticated) return;
    let disposed = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let pingTimer: number | null = null;
    let pongTimer: number | null = null;
    let offlinePollTimer: number | null = null;
    let reconnectAttempt = 0;
    let hasConnectedBefore = false;
    let historyTimer: number | null = null;
    let readingHistory = false;
    let historyDirty = false;
    let historyDelay = 500;
    const session = checkedToken.current;
    // One coalesced read at a time after mutation. If a frame crosses that
    // read, schedule a trailing read instead of merging unverified payloads.
    const invalidateHistory = () => {
      historyDirty = true;
      if (readingHistory || historyTimer !== null || disposed) return;
      historyTimer = window.setTimeout(async () => {
        historyTimer = null;
        if (disposed || session !== getStoredToken()) return;
        readingHistory = true;
        historyDirty = false;
        try {
          await readTrapWindow();
          historyDelay = 500;
        } catch {
          historyDelay = Math.min(10000, historyDelay * 2);
          historyDirty = true; // refresh transient read failures with backoff
        } finally {
          readingHistory = false;
          if (!disposed && historyDirty) invalidateHistory();
        }
      }, historyDelay);
    };

    const clearHeartbeats = () => {
      if (pingTimer !== null) {
        window.clearInterval(pingTimer);
        pingTimer = null;
      }
      if (pongTimer !== null) {
        window.clearTimeout(pongTimer);
        pongTimer = null;
      }
    };

    const stopOfflinePolling = () => {
      if (offlinePollTimer !== null) {
        window.clearInterval(offlinePollTimer);
        offlinePollTimer = null;
      }
    };

    const startOfflinePolling = () => {
      if (disposed || offlinePollTimer !== null) return;
      offlinePollTimer = window.setInterval(() => {
        if (!disposed) void refreshLiveState();
      }, REST_OFFLINE_POLL_MS);
    };

    void refreshLiveState();

    const connect = () => {
      if (disposed) return;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      const token = getStoredToken();
      if (!token) {
        telemetryStore.setWsStatus('offline');
        return;
      }
      telemetryStore.setWsStatus('connecting');
      const socket = new WebSocket(buildCoreWebSocketUrl(), ['trishul-auth', token]);
      ws = socket;

      socket.onopen = () => {
        if (disposed || ws !== socket) return;
        reconnectAttempt = 0;
        stopOfflinePolling();
        telemetryStore.setWsStatus('online');
        if (hasConnectedBefore) {
          void refreshLiveState();
        }
        hasConnectedBefore = true;

        clearHeartbeats();
        pingTimer = window.setInterval(() => {
          if (ws === socket && socket.readyState === WebSocket.OPEN) {
            try {
              socket.send('ping');
              if (pongTimer !== null) window.clearTimeout(pongTimer);
              pongTimer = window.setTimeout(() => {
                if (!disposed && ws === socket && socket.readyState === WebSocket.OPEN) {
                  socket.close(4000, 'Pong timeout');
                }
              }, WS_PONG_TIMEOUT_MS);
            } catch {
              // socket error handled by onclose
            }
          }
        }, WS_PING_INTERVAL_MS);
      };

      socket.onmessage = (event) => {
        if (disposed || ws !== socket || token !== getStoredToken() || typeof event.data !== 'string') return;
        if (event.data === 'pong') {
          if (pongTimer !== null) {
            window.clearTimeout(pongTimer);
            pongTimer = null;
          }
          return;
        }
        if (pongTimer !== null) {
          window.clearTimeout(pongTimer);
          pongTimer = null;
        }

        try {
          const msg = JSON.parse(event.data) as Record<string, unknown>;
          const type = String(msg.type || '');
          if (type === 'full_state') {
            if (msg.simulator) {
              domainSeqRef.current.simulator = ++liveSeqRef.current;
              telemetryStore.setSimulatorStatus(msg.simulator as SimulatorStatus);
            }
            if (msg.traps) {
              domainSeqRef.current.trap = ++liveSeqRef.current;
              telemetryStore.setTrapStatus(msg.traps as TrapReceiverStatus);
            }
            if (msg.stats) {
              domainSeqRef.current.stats = ++liveSeqRef.current;
              telemetryStore.setStats(msg.stats as StatsSnapshot);
            }
            if (msg.mibs) {
              domainSeqRef.current.mibs = ++liveSeqRef.current;
              mergeMibSummary(msg.mibs as Partial<MibSummary>);
              setMibRefreshVersion((v) => v + 1);
            }
          } else if (type === 'status') {
            if (msg.simulator) {
              domainSeqRef.current.simulator = ++liveSeqRef.current;
              telemetryStore.setSimulatorStatus(msg.simulator as SimulatorStatus);
            }
            if (msg.traps) {
              domainSeqRef.current.trap = ++liveSeqRef.current;
              telemetryStore.setTrapStatus(msg.traps as TrapReceiverStatus);
            }
          } else if (type === 'stats') {
            const nextStats = (msg.stats || msg.data) as StatsSnapshot | undefined;
            if (nextStats) {
              domainSeqRef.current.stats = ++liveSeqRef.current;
              telemetryStore.setStats(nextStats);
            }
          } else if (type === 'mibs') {
            if (msg.mibs) {
              domainSeqRef.current.mibs = ++liveSeqRef.current;
              mergeMibSummary(msg.mibs as Partial<MibSummary>);
              setMibRefreshVersion((v) => v + 1);
            }
          } else if (type === 'simulator_log' && msg.entry) {
            domainSeqRef.current.logs = ++liveSeqRef.current;
            telemetryStore.setSimulatorLogs((prev) =>
              appendBatchedSimulatorLog(prev, msg.entry as Partial<SimulatorLogEntry>)
            );
          } else if (type === 'trap' && msg.trap) {
            const incoming = msg.trap as ReceivedTrapEvent;
            if (incoming.id == null) {
              unsavedTraps.current = [incoming, ...unsavedTraps.current].slice(0, 10);
              presentTraps(stagedTraps.current ?? telemetryStore.getSnapshot().recentTraps);
              return;
            }
            if (historyNeedsRead.current) {
              invalidateHistory();
              return;
            }
            arrivals.current = [{ seq: ++liveSeqRef.current, row: incoming },
              ...arrivals.current.filter((e) => incoming.id == null || incoming.id !== e.row.id),
            ].sort((a, b) => trapOrder(a.row, b.row)).slice(0, RECENT_TRAP_LIMIT);
            presentTraps(newestTraps([
              incoming, ...(stagedTraps.current ?? telemetryStore.getSnapshot().recentTraps),
            ]));
          } else if (type === 'reauth_required') {
            clearStoredSession();
            setAuthenticated(false);
            clearTelemetryState();
            notify('Credentials updated. Please sign in again.', 'warning');
          }
        } catch {
          // ignore malformed frames
        }
      };

      socket.onclose = (ev) => {
        if (disposed || ws !== socket) return;
        clearHeartbeats();
        telemetryStore.setWsStatus('offline');
        if (token !== getStoredToken()) return;
        if (ev.code === 4001) {
          stopOfflinePolling();
          clearStoredSession();
          setAuthenticated(false);
          clearTelemetryState();
          return;
        }
        startOfflinePolling();
        const expDelay = Math.min(
          WS_RECONNECT_MAX_MS,
          WS_RECONNECT_BASE_MS * Math.pow(2, reconnectAttempt)
        );
        const jitteredDelay = Math.min(
          WS_RECONNECT_MAX_MS,
          Math.round(expDelay * (0.75 + Math.random() * 0.5))
        );
        reconnectAttempt += 1;
        reconnectTimer = window.setTimeout(connect, jitteredDelay);
      };

      socket.onerror = () => {
        if (disposed || ws !== socket) return;
        telemetryStore.setWsStatus('offline');
        startOfflinePolling();
      };
    };

    const onOnline = () => {
      if (disposed) return;
      if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        if (reconnectTimer !== null) {
          window.clearTimeout(reconnectTimer);
          reconnectTimer = null;
        }
        reconnectAttempt = 0;
        connect();
      }
    };

    window.addEventListener('online', onOnline);
    connect();

    return () => {
      disposed = true;
      if (historyTimer !== null) window.clearTimeout(historyTimer);
      window.removeEventListener('online', onOnline);
      clearHeartbeats();
      stopOfflinePolling();
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (ws) {
        try {
          ws.close();
        } catch {
          // ignore
        }
      }
    };
  }, [authenticated, clearTelemetryState, mergeMibSummary, notify, presentTraps, readTrapWindow, refreshLiveState]);

  const toggleSimulator = useCallback(
    (override?: { port?: number; community?: string }) =>
      toggleSimulatorService({
        simulatorStatus: telemetryStore.getSnapshot().simulatorStatus,
        port: override?.port,
        community: override?.community,
        notify,
        refreshLiveState,
      }),
    [notify, refreshLiveState]
  );

  const toggleTrapReceiver = useCallback(
    (override?: { port?: number; community?: string; resolveMibs?: boolean }) =>
      toggleTrapReceiverService({
        trapStatus: telemetryStore.getSnapshot().trapStatus,
        port: override?.port,
        community: override?.community,
        resolveMibs: override?.resolveMibs,
        notify,
        refreshLiveState,
      }),
    [notify, refreshLiveState]
  );

  const login = useCallback(async (user: string, pass: string) => {
    const res = await api.login(user, pass);
    checkedToken.current = res.token;
    setStoredSession(res.token, res.username || user);
    setUsername(res.username || user);
    setAuthenticated(true);
  }, []);

  const logout = useCallback(async () => {
    const token = checkedToken.current;
    try {
      await api.logout();
    } catch {
      // Clear the originating session even when its request failed.
    }
    if (token !== getStoredToken()) return;
    clearStoredSession();
    setAuthenticated(false);
    clearTelemetryState();
  }, [clearTelemetryState]);

  const invalidateLocalSession = useCallback(() => {
    clearStoredSession();
    setAuthenticated(false);
    clearTelemetryState();
  }, [clearTelemetryState]);

  const clearLocalSimulatorLogs = useCallback(() => {
    domainSeqRef.current.logs = ++liveSeqRef.current;
    telemetryStore.setSimulatorLogs([]);
  }, []);

  const value = useMemo<WorkbenchContextValue>(
    () => ({
      meta,
      theme,
      toggleTheme,
      authChecking,
      authenticated,
      username,
      login,
      logout,
      invalidateLocalSession,
      activeWorkspace,
      navigate,
      handoff,
      clearHandoff,
      paletteOpen,
      setPaletteOpen,
      mibSummary,
      mibRefreshVersion,
      trapsPaused,
      setTrapsPaused,
      bufferedTrapCount,
      refreshLiveState,
      mergeMibSummary,
      clearLocalSimulatorLogs,
      beginTrapSnapshot,
      beginTrapRemoval,
      toggleSimulator,
      toggleTrapReceiver,
      toasts,
      notify,
      dismissToast,
      confirm,
      confirmState,
      resolveConfirm,
    }),
    [
      meta,
      theme,
      toggleTheme,
      authChecking,
      authenticated,
      username,
      login,
      logout,
      invalidateLocalSession,
      activeWorkspace,
      navigate,
      handoff,
      clearHandoff,
      paletteOpen,
      mibSummary,
      mibRefreshVersion,
      trapsPaused,
      setTrapsPaused,
      bufferedTrapCount,
      refreshLiveState,
      mergeMibSummary,
      clearLocalSimulatorLogs,
      beginTrapSnapshot,
      beginTrapRemoval,
      toggleSimulator,
      toggleTrapReceiver,
      toasts,
      notify,
      dismissToast,
      confirm,
      confirmState,
      resolveConfirm,
    ]
  );

  return <WorkbenchContext.Provider value={value}>{children}</WorkbenchContext.Provider>;
};

export function useWorkbench(): WorkbenchContextValue {
  const ctx = useContext(WorkbenchContext);
  if (!ctx) throw new Error('useWorkbench must be used within WorkbenchProvider');
  return ctx;
}
