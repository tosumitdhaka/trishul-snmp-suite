import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as workbench from '../lib/workbench';
import { TrapsWorkspace } from './TrapsWorkspace';
import { api } from '../lib/api';
import { telemetryStore } from '../context/telemetryStore';

const mockNotify = vi.fn();
const mockRefreshLiveState = vi.fn().mockResolvedValue(undefined);
const mockSetRecentTraps = vi.fn();
const mockBeginTrapSnapshot = () => mockSetRecentTraps;
const mockRemoveLocalTraps = vi.fn();
const mockSessionCurrent = vi.fn();
const mockSetTrapsPaused = vi.fn();
const mockClearHandoff = vi.fn();
const mockConfirm = vi.fn().mockResolvedValue(true);

vi.mock('../context/WorkbenchContext', () => ({
  useWorkbench: () => ({
    beginTrapSnapshot: mockBeginTrapSnapshot,
    beginTrapRemoval: () => ({ isCurrent: mockSessionCurrent, remove: () => api.clearReceivedTraps(), commit: mockRemoveLocalTraps }),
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
    mockRemoveLocalTraps.mockClear();
    mockConfirm.mockResolvedValue(true);
    mockSessionCurrent.mockReturnValue(true);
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

  it('commits a confirmed clear only after the server succeeds', async () => {
    const clear = vi.spyOn(api, 'clearReceivedTraps')
      .mockRejectedValueOnce(new Error('clear unavailable')).mockResolvedValue({ status: 'cleared' });
    vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [], total: 10 });
    render(<TrapsWorkspace />);
    const button = screen.getByRole('button', { name: 'Clear all traps' });
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(button);
    await waitFor(() => expect(mockNotify).toHaveBeenCalledWith('clear unavailable', 'error'));
    expect(mockRemoveLocalTraps).not.toHaveBeenCalled();
    fireEvent.click(button);
    await waitFor(() => expect(mockRemoveLocalTraps).toHaveBeenCalledTimes(1));
    expect(clear).toHaveBeenCalledTimes(2);
  });

  it('never sends Clear if the session changed during confirmation', async () => {
    const clear = vi.spyOn(api, 'clearReceivedTraps').mockResolvedValue({ status: 'cleared' });
    vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [], total: 1 });
    let approve!: (ok: boolean) => void;
    mockConfirm.mockReturnValueOnce(new Promise<boolean>(resolve => { approve = resolve; }));
    render(<TrapsWorkspace />);
    const button = screen.getByRole('button', { name: 'Clear all traps' });
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(button);
    mockSessionCurrent.mockReturnValue(false);
    await act(async () => approve(true));
    expect(clear).not.toHaveBeenCalled();
    expect(mockRemoveLocalTraps).not.toHaveBeenCalled();
  });

  it('downloads one complete snapshot and blocks overlapping downloads', async () => {
    vi.mocked(api.listReceivedTraps).mockResolvedValue({ data: [], total: 10003 });
    const blob = new Blob(['[]']);
    let finish!: () => void;
    const exportRequest = vi.spyOn(api, 'exportReceivedTraps').mockImplementation(() =>
      new Promise(resolve => { finish = () => resolve({ blob, filename: 'received-traps.json' }); }));
    const save = vi.spyOn(workbench, 'downloadBlob').mockImplementation(() => {});
    render(<TrapsWorkspace />);
    const button = screen.getByTitle('Download all received traps as JSON');
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(button);
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(button);
    expect(exportRequest).toHaveBeenCalledTimes(1);
    await act(async () => finish());
    expect(save).toHaveBeenCalledWith(expect.stringMatching(/^received-traps-.*\.json$/), blob);
    expect((button as HTMLButtonElement).disabled).toBe(false);
    expect(api.listReceivedTraps).toHaveBeenCalledTimes(1);
  });

  it('remasks on redecode, failure and drawer close', async () => {
    const result = { event: { community: 'fixture-community' } };
    const decode = vi.spyOn(api, 'decodeTrapPayload').mockResolvedValue(result);
    render(<TrapsWorkspace />);
    fireEvent.click(screen.getByRole('button', { name: 'Decode BER' }));
    fireEvent.change(screen.getByLabelText('BER trap payload'), { target: { value: '00' } });
    const submit = () => fireEvent.click(screen.getByRole('button', { name: 'Decode Payload' }));
    const reveal = async () => {
      fireEvent.click(await screen.findByRole('button', { name: 'Show decoded community string' }));
      expect(screen.getAllByText('fixture-community').length).toBeGreaterThan(0);
    };
    submit();
    await reveal();
    let fail!: (err: Error) => void;
    decode.mockImplementationOnce(() => new Promise((_resolve, reject) => { fail = reject; }));
    submit();
    expect(screen.queryByText('fixture-community')).toBeNull();
    await act(async () => fail(new Error('bad BER')));
    expect(screen.queryByRole('button', { name: 'Hide decoded community string' })).toBeNull();
    submit();
    await reveal();
    fireEvent.click(screen.getByRole('button', { name: /close/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Decode BER' }));
    expect(screen.queryByText('fixture-community')).toBeNull();
  }, 15000);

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
