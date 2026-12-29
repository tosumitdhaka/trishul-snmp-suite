import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WorkbenchProvider, useWorkbench } from './WorkbenchContext';
import { telemetryStore } from './telemetryStore';
import { WorkbenchShell } from '../components/WorkbenchShell';
import { api, configureApiBases, resetApiBases, setStoredSession } from '../lib/api';

describe('WorkbenchContext confirm() & telemetry isolation', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    telemetryStore.reset();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          name: 'Trishul SNMP Suite',
          version: '2.5.3',
          author: 'Test',
          description: 'Test suite',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );
  });

  afterEach(() => {
    cleanup();
    resetApiBases();
    vi.restoreAllMocks();
  });

  it('focuses main without replacing a legacy workspace hash', async () => {
    window.history.replaceState(null, '', '/#traps');
    try {
      render(<WorkbenchProvider><WorkbenchShell>Received traps</WorkbenchShell></WorkbenchProvider>);
      fireEvent.click(screen.getByRole('link', { name: 'Skip to main content' }));
      await act(async () => {});
      expect(document.activeElement).toBe(screen.getByRole('main'));
      expect(window.location.hash).toBe('#traps');
    } finally {
      window.history.replaceState(null, '', '/');
    }
  });

  it('reconciles REST with paused live arrivals and invalidates stale snapshots after clear or logout', async () => {
    setStoredSession('fixture-only', 'admin');
    vi.spyOn(api, 'checkAuth').mockResolvedValue({ status: 'authenticated', user: 'admin' });
    vi.spyOn(api, 'listReceivedTraps').mockResolvedValue({ data: [], total: 0 });
    class Socket {
      static instance: Socket;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: ((ev: { code: number }) => void) | null = null;
      close = vi.fn();
      constructor() { Socket.instance = this; }
    }
    vi.stubGlobal('WebSocket', Socket);
    let ctx!: ReturnType<typeof useWorkbench>;
    const Harness = () => { ctx = useWorkbench(); return null; };
    const row = (id: number) => ({ id, timestamp: '2026-12-01T00:00:00Z', varbinds: [] });
    const receive = (id: number) => Socket.instance.onmessage?.({ data: JSON.stringify({ type: 'trap', trap: row(id) }) });
    const ids = () => telemetryStore.getSnapshot().recentTraps.map(t => t.id);
    try {
      render(<WorkbenchProvider><Harness /></WorkbenchProvider>);
      await waitFor(() => expect(Socket.instance).toBeDefined());
      act(() => { ctx.beginTrapSnapshot()([row(2)]); });
      act(() => ctx.setTrapsPaused(true));
      const snap = ctx.beginTrapSnapshot();
      act(() => { receive(5); receive(4); receive(5); snap([row(4), row(3), row(2)]); });
      expect(ids()).toEqual([2]);
      expect(ctx.bufferedTrapCount).toBe(3);
      act(() => ctx.setTrapsPaused(false));
      expect(ids()).toEqual([5, 4, 3, 2]);

      const slowPage = ctx.beginTrapSnapshot();
      act(() => {
        // The most recent timestamp/ID arrives first. Older late messages must
        // not evict it from the reconciliation window while REST is in flight.
        Socket.instance.onmessage?.({ data: JSON.stringify({
          type: 'trap', trap: { ...row(42), timestamp: '2026-12-02T00:00:00Z' },
        }) });
        for (let id = 500; id >= 240; id--) receive(id);
        slowPage([row(2)]);
      });
      expect(ids()).toEqual([42, ...Array.from({ length: 249 }, (_, i) => 500 - i)]);
      // A mutation is a persistence boundary, not a WebSocket receipt-time
      // boundary. The same numeric id may now name a different stored event.
      for (const [index, paused] of [true, false].entries()) {
        const afterCommit = { ...row(2), source: 'post-commit' };
        act(() => { ctx.beginTrapSnapshot()([row(2)]); ctx.setTrapsPaused(paused); });
        const begin = ctx.beginTrapRemoval(index ? 2 : undefined);
        act(() => Socket.instance.onmessage?.({ data: JSON.stringify({ type: 'trap', trap: afterCommit }) }));
        let resolvePage!: (res: { data: typeof afterCommit[]; total: number }) => void;
        vi.mocked(api.listReceivedTraps).mockImplementationOnce(() => new Promise(resolve => { resolvePage = resolve; }));
        let reconciliation!: Promise<number | null>;
        act(() => { reconciliation = begin.commit(); });
        act(() => { receive(9); receive(2); }); // stale frames crossing a fresh read
        await act(async () => {
          resolvePage({ data: [afterCommit], total: 1 });
          await reconciliation;
        });
        if (paused) {
          expect(ids()).toEqual([]);
          expect(ctx.bufferedTrapCount).toBe(1);
          act(() => ctx.setTrapsPaused(false));
        }
        expect(ids()).toEqual([2]);
        expect(telemetryStore.getSnapshot().recentTraps[0].source).toBe('post-commit');
      }
      // Bursts trigger at most one read plus one trailing read. No old
      // payload may be visible, even transiently, while either read waits.
      try {
        // Let the previous tests' scheduled reconciliation settle.
        vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [row(2)], total: 1 });
        await act(async () => { await new Promise(resolve => setTimeout(resolve, 600)); });
        vi.useFakeTimers();
        vi.mocked(api.listReceivedTraps).mockClear();
        let complete!: (res: { data: ReturnType<typeof row>[]; total: number }) => void;
        vi.mocked(api.listReceivedTraps).mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }));
        act(() => { for (let i = 0; i < 80; i++) receive(9); });
        await act(async () => vi.advanceTimersByTimeAsync(500));
        expect(api.listReceivedTraps).toHaveBeenCalledTimes(1);
        act(() => { receive(9); receive(10); }); // only 10 is persisted
        await act(async () => vi.advanceTimersByTimeAsync(1000));
        expect(api.listReceivedTraps).toHaveBeenCalledTimes(1);
        expect(ids()).toEqual([2]);
        vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [row(10), row(2)], total: 2 });
        await act(async () => { complete({ data: [row(2)], total: 1 }); });
        await act(async () => vi.advanceTimersByTimeAsync(500));
        expect(api.listReceivedTraps).toHaveBeenCalledTimes(2);
        expect(ids()).toEqual([10, 2]);
        vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [], total: 0 });
      } finally { vi.useRealTimers(); }
      act(() => {
        Socket.instance.onmessage?.({ data: JSON.stringify({ type: 'trap', trap: { ...row(1), id: null } }) });
        ctx.beginTrapSnapshot()([]);
      });
      expect(ids()).toEqual([null]); // live only, not erased by persisted reads
      act(() => ctx.setTrapsPaused(true));
      const stale = ctx.beginTrapSnapshot();
      act(() => { receive(6); void ctx.beginTrapRemoval().commit(); stale([row(2)]); });
      expect(ctx.bufferedTrapCount).toBe(0);
      act(() => ctx.setTrapsPaused(false));
      expect(ids()).toEqual([]);
      act(() => ctx.setTrapsPaused(true));
      act(() => receive(7));
      const previousSession = ctx.beginTrapSnapshot();
      const previousRemoval = ctx.beginTrapRemoval();
      let confirmation!: Promise<boolean>;
      act(() => { confirmation = ctx.confirm({ title: 'Clear traps?', message: 'Delete old history?' }); });
      // Another tab may replace the shared credential before this tab even
      // receives its storage event. A stale confirmation must not adopt it.
      setStoredSession('replacement-fixture', 'replacement');
      const clear = vi.spyOn(api, 'clearReceivedTraps');
      expect(previousRemoval.isCurrent()).toBe(false);
      await expect(previousRemoval.remove()).rejects.toThrow('Session changed');
      act(() => ctx.resolveConfirm(true));
      await expect(confirmation).resolves.toBe(false);
      expect(clear).not.toHaveBeenCalled();
      setStoredSession('fixture-only', 'admin');
      act(() => { confirmation = ctx.confirm({ title: 'Clear traps?', message: 'Delete old history?' }); });
      act(() => Socket.instance.onclose?.({ code: 4001 }));
      expect(ctx.authenticated).toBe(false);
      await expect(confirmation).resolves.toBe(false);
      expect(ctx.confirmState).toBeNull();
      vi.spyOn(api, 'login').mockResolvedValue({ status: 'ok', token: 'new-fixture', username: 'second' });
      await act(async () => { await ctx.login('second', 'fixture'); });
      expect(ctx.authenticated).toBe(true);
      expect(previousRemoval.isCurrent()).toBe(false);
      expect(ctx.trapsPaused).toBe(false);
      expect(ctx.bufferedTrapCount).toBe(0);
      act(() => { ctx.beginTrapSnapshot()([row(8)]); previousSession([row(7)]); void previousRemoval.commit(); });
      expect(ids()).toEqual([8]);
    } finally { vi.unstubAllGlobals(); }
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

  it('ignores stale CLOSING WebSocket events after a newer socket is opened on reconnect', async () => {
    setStoredSession('test-token', 'admin');

    class MockWebSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      static instances: MockWebSocket[] = [];
      readyState = MockWebSocket.CONNECTING;
      onopen: (() => void) | null = null;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: ((ev: { code: number }) => void) | null = null;
      onerror: (() => void) | null = null;
      url: string;
      constructor(url: string) {
        this.url = url;
        MockWebSocket.instances.push(this);
      }
      send = vi.fn();
      close = vi.fn(() => {
        this.readyState = MockWebSocket.CLOSING;
      });
    }

    const origWs = globalThis.WebSocket;
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/settings/check')) {
        return new Response(JSON.stringify({ status: 'authenticated', user: 'admin' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    try {
      render(
        <WorkbenchProvider>
          <div>WS Harness</div>
        </WorkbenchProvider>
      );

      await waitFor(() => {
        expect(MockWebSocket.instances.length).toBe(1);
      });
      const staleSocket = MockWebSocket.instances[0];
      staleSocket.readyState = MockWebSocket.CLOSING;

      // Trigger online event while first socket is CLOSING -> creates newer socket
      act(() => {
        window.dispatchEvent(new Event('online'));
      });

      expect(MockWebSocket.instances.length).toBe(2);
      const liveSocket = MockWebSocket.instances[1];

      act(() => {
        liveSocket.readyState = MockWebSocket.OPEN;
        liveSocket.onopen?.();
      });
      expect(telemetryStore.getSnapshot().wsStatus).toBe('online');

      // Stale socket emits onerror and onclose after liveSocket is already online
      act(() => {
        staleSocket.onerror?.();
        staleSocket.onclose?.({ code: 1006 });
      });

      // Live socket status must remain online and no third socket should be spawned
      expect(telemetryStore.getSnapshot().wsStatus).toBe('online');
      expect(MockWebSocket.instances.length).toBe(2);
    } finally {
      vi.stubGlobal('WebSocket', origWs);
    }
  });

  it('prevents an in-flight refreshLiveState() poll from repopulating telemetry after logout', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    let resolveSimStatus!: (res: Response) => void;
    const simStatusPromise = new Promise<Response>((resolve) => {
      resolveSimStatus = resolve;
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/simulator/status')) {
        return simStatusPromise;
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    await act(async () => {
      await Promise.resolve();
    });

    // Start in-flight refreshLiveState()
    let refreshPromise!: Promise<void>;
    act(() => {
      refreshPromise = ctxRef!.refreshLiveState();
    });

    // Logout clears telemetry state while refreshLiveState is still in flight
    await act(async () => {
      await ctxRef!.logout();
    });

    // Now resolve the stale in-flight simulator status response
    await act(async () => {
      resolveSimStatus(
        new Response(JSON.stringify({ running: true, port: 1161, community: 'public' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );
      await refreshPromise;
    });

    expect(telemetryStore.getSnapshot().simulatorStatus).toBeNull();
  });

  it('derives the WebSocket URL from configureApiBases({ core })', async () => {
    configureApiBases({ core: '/api/apps/core' });
    setStoredSession('custom-core-token', 'admin');

    class MockWebSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      static instances: MockWebSocket[] = [];
      readyState = MockWebSocket.CONNECTING;
      onopen: (() => void) | null = null;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: ((ev: { code: number }) => void) | null = null;
      onerror: (() => void) | null = null;
      url: string;
      protocols?: string | string[];
      constructor(url: string, protocols?: string | string[]) {
        this.url = url;
        this.protocols = protocols;
        MockWebSocket.instances.push(this);
      }
      send = vi.fn();
      close = vi.fn();
    }

    const origWs = globalThis.WebSocket;
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/settings/check')) {
        return new Response(JSON.stringify({ status: 'authenticated', user: 'admin' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    try {
      render(
        <WorkbenchProvider>
          <div>Custom Core Base WS Harness</div>
        </WorkbenchProvider>
      );

      await waitFor(() => {
        expect(MockWebSocket.instances.length).toBe(1);
      });

      const expectedProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      expect(MockWebSocket.instances[0].url).toBe(
        `${expectedProto}//${window.location.host}/api/apps/core/ws`
      );
      expect(MockWebSocket.instances[0].protocols).toEqual(['trishul-auth', 'custom-core-token']);
    } finally {
      vi.stubGlobal('WebSocket', origWs);
    }
  });
});
