import React from 'react';
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WorkbenchProvider, useWorkbench } from './WorkbenchContext';
import { telemetryStore } from './telemetryStore';

describe('WorkbenchContext confirm() & telemetry isolation', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    telemetryStore.reset();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          name: 'Trishul SNMP Suite',
          version: '2.3.0',
          author: 'Test',
          description: 'Test suite',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('resolves an existing pending confirm() with false when a second confirm() overwrites it', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    expect(ctxRef).not.toBeNull();

    let firstPromise!: Promise<boolean>;
    let secondPromise!: Promise<boolean>;

    act(() => {
      firstPromise = ctxRef!.confirm({
        title: 'First confirmation',
        message: 'First message',
      });
    });

    act(() => {
      secondPromise = ctxRef!.confirm({
        title: 'Second confirmation',
        message: 'Second message',
      });
    });

    await expect(firstPromise).resolves.toBe(false);
    expect(ctxRef!.confirmState?.title).toBe('Second confirmation');

    act(() => {
      ctxRef!.resolveConfirm(true);
    });

    await expect(secondPromise).resolves.toBe(true);
    expect(ctxRef!.confirmState).toBeNull();
  });

  it('resolves a pending confirm() with false on provider unmount', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    const { unmount } = render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    let pendingPromise!: Promise<boolean>;
    act(() => {
      pendingPromise = ctxRef!.confirm({
        title: 'Pending on unmount',
        message: 'Will unmount',
      });
    });

    unmount();

    await expect(pendingPromise).resolves.toBe(false);
  });

  it('does not re-render useWorkbench() consumers when telemetryStore updates', async () => {
    let renderCount = 0;
    const NonTelemetryConsumer: React.FC = () => {
      useWorkbench();
      renderCount += 1;
      return <div>Consumer</div>;
    };

    render(
      <WorkbenchProvider>
        <NonTelemetryConsumer />
      </WorkbenchProvider>
    );

    // Flush initial boot effect (getMeta)
    await act(async () => {
      await Promise.resolve();
    });

    const baselineRenders = renderCount;

    act(() => {
      telemetryStore.setWsStatus('online');
      telemetryStore.setSimulatorLogs([
        { id: 1, time: '12:00:00', level: 'info', message: 'GET 1.3.6.1.2.1.1.1.0' },
      ]);
      telemetryStore.setStats({
        simulator: { snmp_requests_served: 99, oids_loaded: 5 },
        traps: { traps_received_total: 1, traps_sent_total: 2 },
        walker: { walks_executed: 3, oids_returned: 40 },
        mibs: { upload_count: 1, reload_count: 1 },
      });
      telemetryStore.setRecentTraps([
        { id: 1, timestamp: '2026-12-05T00:00:00Z', varbinds: [] },
      ]);
    });

    expect(renderCount).toBe(baselineRenders);
  });
});
