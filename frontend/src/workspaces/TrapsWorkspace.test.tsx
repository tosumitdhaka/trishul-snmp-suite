import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TrapsWorkspace } from './TrapsWorkspace';
import { api } from '../lib/api';
import { telemetryStore } from '../context/telemetryStore';

const mockNotify = vi.fn();
const mockRefreshLiveState = vi.fn().mockResolvedValue(undefined);
const mockSetRecentTraps = vi.fn();
const mockSetTrapsPaused = vi.fn();
const mockClearHandoff = vi.fn();
const mockConfirm = vi.fn().mockResolvedValue(true);

vi.mock('../context/WorkbenchContext', () => ({
  useWorkbench: () => ({
    setRecentTraps: mockSetRecentTraps,
    trapsPaused: false,
    setTrapsPaused: mockSetTrapsPaused,
    bufferedTrapCount: 0,
    handoff: null,
    clearHandoff: mockClearHandoff,
    refreshLiveState: mockRefreshLiveState,
    notify: mockNotify,
    confirm: mockConfirm,
  }),
}));

describe('TrapsWorkspace', () => {
  beforeEach(() => {
    telemetryStore.reset();
    telemetryStore.setTrapStatus({
      running: true,
      port: 1162,
      community: 'public',
      resolve_mibs: true,
      uptime_seconds: 10,
    });
    mockNotify.mockReset();
    mockRefreshLiveState.mockClear();
    mockSetRecentTraps.mockReset();

    vi.spyOn(api, 'getTrapCatalog').mockResolvedValue({ traps: [] });
    vi.spyOn(api, 'listReceivedTraps').mockResolvedValue({ data: [], total: 0 });
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
    vi.restoreAllMocks();
  });

  it('reverts Resolve OIDs checkbox state if setTrapResolveMibs rejects', async () => {
    vi.spyOn(api, 'setTrapResolveMibs').mockRejectedValue(new Error('Backend rejected'));

    render(<TrapsWorkspace />);

    const checkbox = screen.getByLabelText('Resolve OIDs') as HTMLInputElement;
    expect(checkbox.checked).toBe(true);

    fireEvent.click(checkbox);

    await waitFor(() => {
      expect(api.setTrapResolveMibs).toHaveBeenCalledWith(false);
    });
    await waitFor(() => {
      expect(checkbox.checked).toBe(true);
    });
    expect(mockNotify).toHaveBeenCalledWith('Backend rejected', 'error');
  });

  it('syncs Target IP, Port, and Community when clicking Local Receiver', () => {
    telemetryStore.setTrapStatus({
      running: true,
      port: 2162,
      community: 'trishul-secret',
      resolve_mibs: true,
      uptime_seconds: 42,
    });

    render(<TrapsWorkspace />);

    const ipInput = screen.getByLabelText('Target IP') as HTMLInputElement;
    const portInput = screen.getByLabelText('Port', { selector: '#next-trap-port' }) as HTMLInputElement;
    const commInput = screen.getByLabelText('Community', { selector: '#next-trap-comm' }) as HTMLInputElement;

    fireEvent.change(ipInput, { target: { value: '10.20.30.40' } });
    fireEvent.change(portInput, { target: { value: '9162' } });
    fireEvent.change(commInput, { target: { value: 'other' } });

    expect(ipInput.value).toBe('10.20.30.40');
    expect(portInput.value).toBe('9162');
    expect(commInput.value).toBe('other');

    fireEvent.click(screen.getByRole('button', { name: /Local Receiver/i }));

    expect(ipInput.value).toBe('127.0.0.1');
    expect(portInput.value).toBe('2162');
    expect(commInput.value).toBe('trishul-secret');
    expect(mockNotify).toHaveBeenCalledWith('Targeted local receiver (127.0.0.1:2162).', 'info');
  });

  it('ticks receiver uptime live every second while running', () => {
    vi.useFakeTimers();
    telemetryStore.setTrapStatus({
      running: true,
      port: 1162,
      community: 'public',
      resolve_mibs: true,
      uptime_seconds: 5,
    });

    render(<TrapsWorkspace />);

    expect(screen.getByText('5s')).toBeTruthy();

    act(() => {
      vi.advanceTimersByTime(3000);
    });

    expect(screen.getByText('8s')).toBeTruthy();
  });

  it('renders received traps in a table-fixed layout with active sort toggling', () => {
    telemetryStore.setRecentTraps([
      {
        id: 1,
        timestamp: '2026-12-06T12:00:00Z',
        source: '10.0.0.1:50001',
        trap_name: 'IF-MIB::linkDown',
        trap_oid: '1.3.6.1.6.3.1.1.5.3',
        varbinds: [{ oid: '1.3.6.1.2.1.2.2.1.1.1', name: 'ifIndex.1', value: '1' }],
      },
    ]);

    render(<TrapsWorkspace />);

    const table = screen.getByRole('table');
    expect(table.className).toContain('table-fixed');

    const timeHeader = screen.getByRole('columnheader', { name: /Time/i });
    const sourceHeader = screen.getByRole('columnheader', { name: /Source/i });
    expect(timeHeader.getAttribute('aria-sort')).toBe('descending');
    expect(sourceHeader.getAttribute('aria-sort')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /Source/i }));
    expect(sourceHeader.getAttribute('aria-sort')).toBe('ascending');
    expect(timeHeader.getAttribute('aria-sort')).toBeNull();
  });
});
