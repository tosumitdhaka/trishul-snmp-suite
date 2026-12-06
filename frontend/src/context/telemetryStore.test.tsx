import React from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import {
  telemetryStore,
  useRecentTraps,
  useSimulatorLogs,
  useSimulatorStatus,
  useStats,
  useTrapStatus,
  useWsStatus,
} from './telemetryStore';

afterEach(() => {
  cleanup();
  telemetryStore.reset();
});

describe('telemetryStore', () => {
  it('updates subscribed slices and does not re-render unrelated slice subscribers', () => {
    let wsRenders = 0;
    let logsRenders = 0;
    let trapsRenders = 0;
    let statsRenders = 0;
    let simStatusRenders = 0;
    let trapStatusRenders = 0;

    const WsView: React.FC = () => {
      wsRenders += 1;
      const ws = useWsStatus();
      return <div data-testid="ws">{ws}</div>;
    };

    const LogsView: React.FC = () => {
      logsRenders += 1;
      const logs = useSimulatorLogs();
      return <div data-testid="logs">{logs.length}</div>;
    };

    const TrapsView: React.FC = () => {
      trapsRenders += 1;
      const traps = useRecentTraps();
      return <div data-testid="traps">{traps.length}</div>;
    };

    const StatsView: React.FC = () => {
      statsRenders += 1;
      const stats = useStats();
      return <div data-testid="stats">{stats?.simulator.snmp_requests_served ?? 0}</div>;
    };

    const SimStatusView: React.FC = () => {
      simStatusRenders += 1;
      const sim = useSimulatorStatus();
      return <div data-testid="sim-port">{sim?.port ?? 'none'}</div>;
    };

    const TrapStatusView: React.FC = () => {
      trapStatusRenders += 1;
      const trp = useTrapStatus();
      return <div data-testid="trap-port">{trp?.port ?? 'none'}</div>;
    };

    render(
      <>
        <WsView />
        <LogsView />
        <TrapsView />
        <StatsView />
        <SimStatusView />
        <TrapStatusView />
      </>
    );

    expect(wsRenders).toBe(1);
    expect(logsRenders).toBe(1);
    expect(trapsRenders).toBe(1);
    expect(statsRenders).toBe(1);
    expect(simStatusRenders).toBe(1);
    expect(trapStatusRenders).toBe(1);

    // Updating simulatorLogs should ONLY re-render LogsView
    act(() => {
      telemetryStore.setSimulatorLogs([
        { id: 1, time: '12:00:00', level: 'info', message: 'GET 1.3.6.1.2.1.1.1.0' },
      ]);
    });

    expect(screen.getByTestId('logs').textContent).toBe('1');
    expect(logsRenders).toBe(2);
    expect(wsRenders).toBe(1);
    expect(trapsRenders).toBe(1);
    expect(statsRenders).toBe(1);
    expect(simStatusRenders).toBe(1);
    expect(trapStatusRenders).toBe(1);

    // Updating stats should ONLY re-render StatsView
    act(() => {
      telemetryStore.setStats({
        simulator: { snmp_requests_served: 42, oids_loaded: 10 },
        traps: { traps_received_total: 0, traps_sent_total: 0 },
        walker: { walks_executed: 0, oids_returned: 0 },
        mibs: { upload_count: 0, reload_count: 0 },
      });
    });

    expect(screen.getByTestId('stats').textContent).toBe('42');
    expect(statsRenders).toBe(2);
    expect(logsRenders).toBe(2);
    expect(wsRenders).toBe(1);
    expect(trapsRenders).toBe(1);
    expect(simStatusRenders).toBe(1);
    expect(trapStatusRenders).toBe(1);

    // Updating simulatorStatus and trapStatus independently
    act(() => {
      telemetryStore.setSimulatorStatus({
        running: true,
        port: 1061,
        community: 'public',
        pid: 100,
        uptime_seconds: 5,
        requests: 42,
        last_activity: null,
        restart_required: false,
      });
    });
    expect(screen.getByTestId('sim-port').textContent).toBe('1061');
    expect(simStatusRenders).toBe(2);
    expect(trapStatusRenders).toBe(1);

    act(() => {
      telemetryStore.setTrapStatus({
        running: true,
        port: 1162,
        community: 'public',
        resolve_mibs: true,
        uptime_seconds: 10,
      });
    });
    expect(screen.getByTestId('trap-port').textContent).toBe('1162');
    expect(trapStatusRenders).toBe(2);
    expect(simStatusRenders).toBe(2);
  });

  it('clearTelemetry resets all telemetry slices and sets wsStatus offline', () => {
    telemetryStore.setWsStatus('online');
    telemetryStore.setSimulatorLogs([
      { id: 1, time: '12:00:00', level: 'info', message: 'test' },
    ]);
    telemetryStore.setRecentTraps([
      { id: 10, timestamp: '2026-12-05T00:00:00Z', varbinds: [] },
    ]);

    telemetryStore.clearTelemetry();
    const snap = telemetryStore.getSnapshot();
    expect(snap.wsStatus).toBe('offline');
    expect(snap.simulatorStatus).toBeNull();
    expect(snap.trapStatus).toBeNull();
    expect(snap.stats).toBeNull();
    expect(snap.simulatorLogs).toEqual([]);
    expect(snap.recentTraps).toEqual([]);
  });
});
