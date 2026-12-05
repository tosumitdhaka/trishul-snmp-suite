import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
    handoff: null,
    clearHandoff: mockClearHandoff,
    refreshLiveState: mockRefreshLiveState,
    notify: mockNotify,
    confirm: mockConfirm,
  }),
}));

describe('TrapsWorkspace Resolve OIDs rollback', () => {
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

    vi.spyOn(api, 'getTrapCatalog').mockResolvedValue({ traps: [] });
    vi.spyOn(api, 'listReceivedTraps').mockResolvedValue({ data: [], total: 0 });
  });

  afterEach(() => {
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
});
