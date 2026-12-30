import type { ReceivedTrapEvent } from '../types/api';

export const RECENT_TRAP_LIMIT = 250;

// SQLite history datetimes are UTC but older servers omit the zone; keep
// explicit offsets intact. Date.parse alone loses the last three digits.
export function trapInstant(value: string): string {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(value) ? value + 'Z' : value;
}

// The same immutable event is compared repeatedly as live frames arrive.
const times = new WeakMap<ReceivedTrapEvent, [number, number]>();
function timeParts(row: ReceivedTrapEvent): [number, number] {
  const cached = times.get(row);
  if (cached) return cached;
  const instant = trapInstant(row.timestamp);
  const ms = Date.parse(instant);
  const digits = instant.match(/\.(\d+)/)?.[1] ?? '';
  const result: [number, number] = [Number.isFinite(ms) ? ms : 0, Number(digits.padEnd(6, '0').slice(3, 6))];
  times.set(row, result);
  return result;
}

// Newest first, matching recorded_at DESC, id DESC in list and export.
export function trapOrder(a: ReceivedTrapEvent, b: ReceivedTrapEvent): number {
  const [am, au] = timeParts(a);
  const [bm, bu] = timeParts(b);
  return bm - am || bu - au || (b.id ?? 0) - (a.id ?? 0);
}
