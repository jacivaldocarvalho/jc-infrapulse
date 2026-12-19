import { afterEach, describe, expect, it, vi } from 'vitest';
import { dateTime, formatDuration } from './presentation';

describe('local dates', () => {
  afterEach(() => vi.unstubAllEnvs());

  it.each([
    { zone: 'America/Belem', instant: '2026-10-01T03:00:00Z', previous: '30/09/2026, 23:59:59' },
    { zone: 'Asia/Tokyo', instant: '2026-09-30T15:00:00Z', previous: '30/09/2026, 23:59:59' },
  ])(
    'shows midnight as 00:00 in $zone across the day boundary',
    async ({ zone, instant, previous }) => {
      vi.stubEnv('TZ', zone);
      vi.resetModules();
      const { dateTime: format, localInput } = await import('./presentation');
      expect(format(instant)).toBe('01/10/2026, 00:00:00');
      expect(format(instant, 'compact')).toBe('01/10, 00:00');
      expect(format(Date.parse(instant) - 1000)).toBe(previous);
      expect(localInput(instant)).toBe('2026-10-01T00:00');
      expect(new Date(localInput(instant)).toISOString()).toBe(instant.replace('Z', '.000Z'));
    },
  );

  it('formats epoch zero and represents invalid or missing timestamps', () => {
    expect(dateTime(0)).toMatch(/\d\d\/\d\d\/\d{4}/);
    expect(dateTime(null)).toBe('—');
    expect(dateTime(undefined, 'compact')).toBe('—');
    expect(dateTime('invalid')).toBe('—');
  });
});

describe('durations in milliseconds', () => {
  it.each([
    [0, '0 ms'],
    [0.001, '< 0,01 ms'],
    [1.005, '1,01 ms'],
    [999.994, '999,99 ms'],
    [999.995, '1 s'],
    [1000, '1 s'],
    [1234, '1,23 s'],
    [59_994, '59,99 s'],
    [59_995, '1 min'],
    [60_000, '1 min'],
    [90_000, '1,5 min'],
    [3_599_000, '59,98 min'],
    [3_599_700, '1 h'],
    [3_600_000, '1 h'],
    [5_400_000, '1,5 h'],
    [null, '—'],
    [undefined, '—'],
    [NaN, '—'],
    [Infinity, '—'],
    [-1, '—'],
  ])('formats %s as %s', (value, formatted) => {
    expect(formatDuration(value)).toBe(formatted);
  });
});
