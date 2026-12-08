import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MibsWorkspace } from './MibsWorkspace';
import { api } from '../lib/api';

const mockNavigate = vi.fn();
const mockNotify = vi.fn();
const mockConfirm = vi.fn();
const mockRefreshLiveState = vi.fn();

vi.mock('../context/WorkbenchContext', () => ({
  useWorkbench: () => ({
    navigate: mockNavigate,
    notify: mockNotify,
    confirm: mockConfirm,
    refreshLiveState: mockRefreshLiveState,
    mibSummary: { loaded: 7, failed: 0, traps_available: 5 },
    mibRefreshVersion: 0,
  }),
}));

describe('MibsWorkspace upload staging', () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockNotify.mockReset();
    mockConfirm.mockReset();
    mockRefreshLiveState.mockReset();

    vi.spyOn(api, 'getMibStatus').mockResolvedValue({
      loaded: 7,
      failed: 0,
      mibs: [],
      active_modules: [],
      errors: [],
      failed_modules: [],
      source_inventory: [],
      source_groups: [],
    });
    vi.spyOn(api, 'getTrapCatalog').mockResolvedValue({ traps: [] });
    vi.spyOn(api, 'listBundles').mockResolvedValue({
      bundles: [],
      active_bundle_id: null,
      previous_active_bundle_id: null,
    });
    vi.spyOn(api, 'validateMibBatch').mockImplementation(async (files) => ({
      source_group: 'common',
      can_upload: true,
      upload_blocked_reason: null,
      global_missing_deps: [],
      files: files.map((file) => ({
        filename: file.name,
        storage_name: file.name,
        mib_name: file.name.replace(/\.[^.]+$/, ''),
        valid: true,
        missing_deps: [],
        errors: [],
      })),
    }));
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('appends newly selected files via Add Files and removes individual staged files via X', async () => {
    render(<MibsWorkspace />);

    // Single Upload MIBs CTA (no redundant Choose Files button)
    expect(screen.queryByRole('button', { name: 'Choose Files' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Upload MIBs' })).toBeTruthy();

    const input = screen.getByLabelText('Select MIB files to upload') as HTMLInputElement;
    const fileA = new File(['A-MIB DEFINITIONS ::= BEGIN\nEND\n'], 'A-MIB.mib', { type: 'text/plain' });
    const fileB = new File(['B-MIB DEFINITIONS ::= BEGIN\nEND\n'], 'B-MIB.mib', { type: 'text/plain' });

    // Initial selection opens drawer with 1 staged file and shows "Add Files (1 selected)"
    fireEvent.change(input, { target: { files: [fileA] } });

    await waitFor(() => {
      expect(screen.getByText('Add Files (1 selected)')).toBeTruthy();
      expect(screen.getByLabelText('Remove A-MIB.mib')).toBeTruthy();
    });

    // Adding a second file appends instead of replacing
    fireEvent.change(input, { target: { files: [fileB] } });

    await waitFor(() => {
      expect(screen.getByText('Add Files (2 selected)')).toBeTruthy();
      expect(screen.getByLabelText('Remove A-MIB.mib')).toBeTruthy();
      expect(screen.getByLabelText('Remove B-MIB.mib')).toBeTruthy();
    });

    // Clicking X removes only A-MIB.mib and re-validates with B-MIB.mib remaining
    fireEvent.click(screen.getByLabelText('Remove A-MIB.mib'));

    await waitFor(() => {
      expect(screen.getByText('Add Files (1 selected)')).toBeTruthy();
      expect(screen.queryByLabelText('Remove A-MIB.mib')).toBeNull();
      expect(screen.getByLabelText('Remove B-MIB.mib')).toBeTruthy();
    });
  });
});
