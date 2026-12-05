import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BrowserWorkspace } from './BrowserWorkspace';
import { api } from '../lib/api';

const mockNavigate = vi.fn();
const mockNotify = vi.fn();
const mockClearHandoff = vi.fn();

vi.mock('../context/WorkbenchContext', () => ({
  useWorkbench: () => ({
    navigate: mockNavigate,
    notify: mockNotify,
    mibSummary: null,
    mibRefreshVersion: 0,
    handoff: null,
    clearHandoff: mockClearHandoff,
  }),
}));

describe('BrowserWorkspace Issue #39 fixes', () => {
  beforeEach(() => {
    sessionStorage.clear();
    mockNavigate.mockReset();
    mockNotify.mockReset();
    mockClearHandoff.mockReset();

    vi.spyOn(api, 'getBrowseModules').mockResolvedValue({
      modules: [{ name: 'IF-MIB', objects: 2, notifications: 1 }],
    });

    vi.spyOn(api, 'getModuleTree').mockResolvedValue({
      count: 1,
      modules: [
        {
          name: 'IF-MIB',
          object_count: 2,
          children: [
            {
              entry_type: 'notification',
              name: 'linkDown',
              full_name: 'IF-MIB::linkDown',
              module: 'IF-MIB',
              oid: '1.3.6.1.6.3.1.1.5.3',
              type: 'NotificationType',
              syntax: null,
              access: null,
              status: 'current',
              description: 'Link down notification',
            },
            {
              entry_type: 'object',
              name: 'ifEntry',
              full_name: 'IF-MIB::ifEntry',
              module: 'IF-MIB',
              oid: '1.3.6.1.2.1.2.2.1',
              type: 'MibTableRow',
              syntax: null,
              access: 'not-accessible',
              status: 'current',
              description: 'Interface table row',
              indexes: ['ifIndex', 'ifSubIndex'],
            },
          ],
        },
      ],
    });

    vi.spyOn(api, 'getBrowseNode').mockImplementation(async (oidOrName: string) => {
      if (oidOrName === '1.3.6.1.6.3.1.1.5.3' || oidOrName === 'IF-MIB::linkDown') {
        return {
          node: {
            entry_type: 'notification',
            name: 'linkDown',
            full_name: 'IF-MIB::linkDown',
            module: 'IF-MIB',
            oid: '1.3.6.1.6.3.1.1.5.3',
            type: 'NotificationType',
            syntax: null,
            access: null,
            status: 'current',
            description: 'Link down notification',
          },
          breadcrumb: [],
          trap_objects: [],
        };
      }
      return {
        node: {
          entry_type: 'object',
          name: 'ifEntry',
          full_name: 'IF-MIB::ifEntry',
          module: 'IF-MIB',
          oid: '1.3.6.1.2.1.2.2.1',
          type: 'MibTableRow',
          syntax: null,
          access: 'not-accessible',
          status: 'current',
          description: 'Interface table row',
          indexes: ['ifIndex', 'ifSubIndex'],
        },
        breadcrumb: [],
        trap_objects: [],
      };
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('hides Walk OID on notification nodes and numbers table row indexes in declared order', async () => {
    render(<BrowserWorkspace />);

    // First node auto-selected is linkDown (notification)
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'linkDown' })).toBeTruthy();
    });
    expect(screen.queryByRole('button', { name: /Walk OID/i })).toBeNull();
    expect(screen.getByRole('button', { name: /Use in Traps/i })).toBeTruthy();

    // Select table row node (ifEntry)
    fireEvent.click(screen.getByText('ifEntry'));

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'ifEntry' })).toBeTruthy();
    });
    expect(screen.getByRole('button', { name: /Walk OID/i })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Use in Traps/i })).toBeNull();

    const indexItems = screen.getAllByRole('listitem');
    expect(indexItems.map((el) => el.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
      '1. ifIndex',
      '2. ifSubIndex',
    ]);
  });
});
