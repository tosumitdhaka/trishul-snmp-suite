import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  CORE_API_BASE,
  MIB_API_BASE,
  SNMP_API_BASE,
  api,
  configureApiBases,
  coreUrl,
  getApiBases,
  mibUrl,
  normalizeApiBase,
  resetApiBases,
  snmpUrl,
} from './api';

describe('API base path configuration', () => {
  afterEach(() => {
    resetApiBases();
    vi.restoreAllMocks();
  });

  it('defaults all domain bases to /api and resolves standard endpoints identically', () => {
    expect(CORE_API_BASE).toBe('/api');
    expect(MIB_API_BASE).toBe('/api');
    expect(SNMP_API_BASE).toBe('/api');
    expect(getApiBases()).toEqual({
      core: '/api',
      mib: '/api',
      snmp: '/api',
    });

    expect(mibUrl('/mibs/status')).toBe('/api/mibs/status');
    expect(mibUrl('/bundles')).toBe('/api/bundles');
    expect(snmpUrl('/simulator/status')).toBe('/api/simulator/status');
    expect(snmpUrl('/walk/execute')).toBe('/api/walk/execute');
    expect(snmpUrl('/traps/status')).toBe('/api/traps/status');
    expect(coreUrl('/settings/app')).toBe('/api/settings/app');
    expect(coreUrl('/meta')).toBe('/api/meta');
    expect(coreUrl('/health')).toBe('/api/health');
    expect(coreUrl('/stats')).toBe('/api/stats');
  });

  it('normalizes trailing slashes and missing leading slashes cleanly', () => {
    expect(normalizeApiBase('/api/')).toBe('/api');
    expect(normalizeApiBase('/api/apps/mib-manager///')).toBe('/api/apps/mib-manager');
    expect(normalizeApiBase('  /api/apps/snmp-lab/  ')).toBe('/api/apps/snmp-lab');
    expect(normalizeApiBase('')).toBe('/api');
    expect(normalizeApiBase(undefined)).toBe('/api');

    configureApiBases({
      mib: '/api/apps/mib-manager/',
      snmp: '/api/apps/snmp-lab///',
      core: '/api/core/',
    });

    expect(getApiBases()).toEqual({
      core: '/api/core',
      mib: '/api/apps/mib-manager',
      snmp: '/api/apps/snmp-lab',
    });
    expect(mibUrl('mibs/status')).toBe('/api/apps/mib-manager/mibs/status');
    expect(mibUrl('/bundles')).toBe('/api/apps/mib-manager/bundles');
    expect(snmpUrl('/simulator/status')).toBe('/api/apps/snmp-lab/simulator/status');
    expect(snmpUrl('/walk/execute')).toBe('/api/apps/snmp-lab/walk/execute');
    expect(snmpUrl('/traps/status')).toBe('/api/apps/snmp-lab/traps/status');
    expect(coreUrl('/settings/app')).toBe('/api/core/settings/app');
  });

  it('routes api client requests through configured domain bases', async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      )
    );
    vi.stubGlobal('fetch', fetchMock);

    // Default bases
    await api.getMibStatus();
    await api.listBundles();
    await api.getSimulatorStatus();
    await api.executeWalk({
      target: '127.0.0.1',
      port: 1161,
      community: 'public',
      oid: '1.3.6.1.2.1.1',
      version: 'v2c',
      mode: 'walk',
    });
    await api.getTrapStatus();
    await api.getAppSettings();

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/mibs/status',
      '/api/bundles',
      '/api/simulator/status',
      '/api/walk/execute',
      '/api/traps/status',
      '/api/settings/app',
    ]);

    fetchMock.mockClear();

    // Runtime overrides (e.g., hosted under trishul-fcaps-ui)
    configureApiBases({
      mib: '/api/apps/mib-manager/',
      snmp: '/api/apps/snmp-lab/',
    });

    await api.getMibStatus();
    await api.listBundles();
    await api.getSimulatorStatus();
    await api.executeWalk({
      target: '127.0.0.1',
      port: 1161,
      community: 'public',
      oid: '1.3.6.1.2.1.1',
      version: 'v2c',
      mode: 'walk',
    });
    await api.getTrapStatus();
    await api.getAppSettings();

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/apps/mib-manager/mibs/status',
      '/api/apps/mib-manager/bundles',
      '/api/apps/snmp-lab/simulator/status',
      '/api/apps/snmp-lab/walk/execute',
      '/api/apps/snmp-lab/traps/status',
      '/api/settings/app',
    ]);
  });

  it('routes blob download/export calls through MIB_API_BASE', async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response('mib-data', {
          status: 200,
          headers: { 'Content-Disposition': 'attachment; filename="mibs.zip"' },
        })
      )
    );
    vi.stubGlobal('fetch', fetchMock);

    configureApiBases({ mib: '/api/apps/mib-manager/' });
    const result = await api.downloadMibSources(['common/SNMPv2-MIB.mib']);

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/apps/mib-manager/mibs/download',
      expect.objectContaining({ method: 'POST' })
    );
    expect(result.filename).toBe('mibs.zip');
  });
});
