import { describe, expect, it } from 'vitest';
import { trapInstant, trapOrder } from './trapHistory';
import { formatRelativeTime } from './workbench';

describe('received history time contract', () => {
  it('reads naive SQLite time as UTC but respects explicit offsets', () => {
    const now = Date.parse('2026-12-01T12:00:16Z');
    for (const timestamp of ['2026-12-01T12:00:00.001000', '2026-12-01T12:00:00.001Z', '2026-12-01T17:30:00.001+05:30']) {
      expect(formatRelativeTime(trapInstant(timestamp), now)).toBe('15s ago');
    }
    expect(trapInstant('unknown')).toBe('unknown');
  });
  it('sorts microseconds before using id for genuine ties', () => {
    const times = ['12:00:00.123950Z', '17:30:00.123100+05:30', '12:00:00.123100'];
    const rows = times.map((t, i) => ({ id: i + 1, timestamp: '2026-12-01T' + t, varbinds: [] }));
    expect(rows.sort(trapOrder).map(row => row.id)).toEqual([1, 3, 2]);
  });
});
