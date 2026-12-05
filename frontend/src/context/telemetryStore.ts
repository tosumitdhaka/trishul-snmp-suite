import { useSyncExternalStore } from 'react';
import type {
  ReceivedTrapEvent,
  SimulatorLogEntry,
  SimulatorStatus,
  StatsSnapshot,
  TrapReceiverStatus,
} from '../types/api';

export type WsStatus = 'connecting' | 'online' | 'offline';

export interface TelemetryState {
  wsStatus: WsStatus;
  simulatorStatus: SimulatorStatus | null;
  trapStatus: TrapReceiverStatus | null;
  stats: StatsSnapshot | null;
  simulatorLogs: SimulatorLogEntry[];
  recentTraps: ReceivedTrapEvent[];
}

function createInitialState(): TelemetryState {
  return {
    wsStatus: 'connecting',
    simulatorStatus: null,
    trapStatus: null,
    stats: null,
    simulatorLogs: [],
    recentTraps: [],
  };
}

let state: TelemetryState = createInitialState();
const listeners = new Set<() => void>();

function emitChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

export const telemetryStore = {
  getSnapshot(): TelemetryState {
    return state;
  },

  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },

  setWsStatus(next: WsStatus): void {
    if (Object.is(state.wsStatus, next)) return;
    state = { ...state, wsStatus: next };
    emitChange();
  },

  setSimulatorStatus(next: SimulatorStatus | null): void {
    if (Object.is(state.simulatorStatus, next)) return;
    state = { ...state, simulatorStatus: next };
    emitChange();
  },

  setTrapStatus(next: TrapReceiverStatus | null): void {
    if (Object.is(state.trapStatus, next)) return;
    state = { ...state, trapStatus: next };
    emitChange();
  },

  setStats(next: StatsSnapshot | null): void {
    if (Object.is(state.stats, next)) return;
    state = { ...state, stats: next };
    emitChange();
  },

  setSimulatorLogs(
    next: SimulatorLogEntry[] | ((prev: SimulatorLogEntry[]) => SimulatorLogEntry[])
  ): void {
    const resolved = typeof next === 'function' ? next(state.simulatorLogs) : next;
    if (Object.is(state.simulatorLogs, resolved)) return;
    state = { ...state, simulatorLogs: resolved };
    emitChange();
  },

  setRecentTraps(
    next: ReceivedTrapEvent[] | ((prev: ReceivedTrapEvent[]) => ReceivedTrapEvent[])
  ): void {
    const resolved = typeof next === 'function' ? next(state.recentTraps) : next;
    if (Object.is(state.recentTraps, resolved)) return;
    state = { ...state, recentTraps: resolved };
    emitChange();
  },

  clearTelemetry(): void {
    state = {
      wsStatus: 'offline',
      simulatorStatus: null,
      trapStatus: null,
      stats: null,
      simulatorLogs: [],
      recentTraps: [],
    };
    emitChange();
  },

  reset(): void {
    state = createInitialState();
    emitChange();
  },
};

export function useTelemetrySelector<T>(selector: (snapshot: TelemetryState) => T): T {
  return useSyncExternalStore(
    telemetryStore.subscribe,
    () => selector(telemetryStore.getSnapshot()),
    () => selector(telemetryStore.getSnapshot())
  );
}

export function useWsStatus(): WsStatus {
  return useTelemetrySelector((s) => s.wsStatus);
}

export function useSimulatorStatus(): SimulatorStatus | null {
  return useTelemetrySelector((s) => s.simulatorStatus);
}

export function useTrapStatus(): TrapReceiverStatus | null {
  return useTelemetrySelector((s) => s.trapStatus);
}

export function useStats(): StatsSnapshot | null {
  return useTelemetrySelector((s) => s.stats);
}

export function useSimulatorLogs(): SimulatorLogEntry[] {
  return useTelemetrySelector((s) => s.simulatorLogs);
}

export function useRecentTraps(): ReceivedTrapEvent[] {
  return useTelemetrySelector((s) => s.recentTraps);
}
