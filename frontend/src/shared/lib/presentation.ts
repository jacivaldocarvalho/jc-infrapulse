import type { CheckStatus } from '../api/client';

const LOCALE = 'pt-BR';
const MISSING = '—';
const localDateTime = new Intl.DateTimeFormat(LOCALE, {
  dateStyle: 'short',
  timeStyle: 'medium',
  hourCycle: 'h23',
});
const localChartDateTime = new Intl.DateTimeFormat(LOCALE, {
  day: '2-digit',
  month: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});
const decimal = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 2 });

export function stateLabel(status: CheckStatus | null): 'UP' | 'DOWN' | 'Sem dados' {
  return status === null ? 'Sem dados' : status === 'UP' ? 'UP' : 'DOWN';
}

export function dateTime(
  value: string | number | null | undefined,
  style: 'full' | 'compact' = 'full',
): string {
  if (value == null) return MISSING;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return MISSING;
  return (style === 'compact' ? localChartDateTime : localDateTime).format(date);
}

export function localInput(iso: string): string {
  const date = new Date(iso);
  return utcClock(
    date.getFullYear(),
    date.getMonth(),
    date.getDate(),
    date.getHours(),
    date.getMinutes(),
  )
    .toISOString()
    .slice(0, 16);
}

export function formatLocalDateTimeInput(iso: string): string {
  const [date, time] = localInput(iso).split('T');
  return `${date.split('-').reverse().join('/')} ${time}`;
}

export type LocalDateTimeResolution =
  { kind: 'invalid' | 'nonexistent' } | { kind: 'valid'; occurrences: Date[] };

function utcClock(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  second = 0,
): Date {
  const date = new Date(0);
  date.setUTCFullYear(year, month, day);
  date.setUTCHours(hour, minute, second, 0);
  return date;
}

function offsetAt(timestamp: number): number {
  const date = new Date(timestamp);
  return (
    utcClock(
      date.getFullYear(),
      date.getMonth(),
      date.getDate(),
      date.getHours(),
      date.getMinutes(),
      date.getSeconds(),
    ).getTime() - timestamp
  );
}

export function parseLocalDateTimeInput(value: string): LocalDateTimeResolution {
  const normalized = value.trim();
  const parts = /^(\d{2})\/(\d{2})\/(\d{4}) (\d{2}):(\d{2})$/.exec(normalized);
  if (!parts) return { kind: 'invalid' };
  const [day, month, year, hour, minute] = parts.slice(1).map(Number);
  const wall = utcClock(year, month - 1, day, hour, minute);
  if (
    year === 0 ||
    wall.getUTCFullYear() !== year ||
    wall.getUTCMonth() + 1 !== month ||
    wall.getUTCDate() !== day ||
    wall.getUTCHours() !== hour ||
    wall.getUTCMinutes() !== minute
  )
    return { kind: 'invalid' };

  // Read the offsets on both sides of a possible transition. Validate each
  // candidate by projecting it back to the same local date and minute.
  const wallTime = wall.getTime();
  const radius = 36 * 3_600_000;
  const offsets = new Set([wallTime - radius, wallTime, wallTime + radius].map(offsetAt));
  const occurrences = Array.from(offsets, (offset) => new Date(wallTime - offset))
    .filter((instant) => formatLocalDateTimeInput(instant.toISOString()) === normalized)
    .sort((a, b) => a.getTime() - b.getTime());
  return occurrences.length ? { kind: 'valid', occurrences } : { kind: 'nonexistent' };
}

export function formatUtcOffset(date: Date): string {
  const minutes = -date.getTimezoneOffset();
  const absolute = Math.abs(minutes);
  const hours = String(Math.floor(absolute / 60)).padStart(2, '0');
  const rest = String(absolute % 60).padStart(2, '0');
  return `UTC${minutes < 0 ? '−' : '+'}${hours}:${rest}`;
}

export function number(value: number | null | undefined, unit = ''): string {
  return value == null || !Number.isFinite(value)
    ? MISSING
    : `${decimal.format(value)}${unit ? ` ${unit}` : ''}`;
}

const smallerDurationUnits = [
  { unit: 'ms', milliseconds: 1, promoteAt: 1000 },
  { unit: 's', milliseconds: 1000, promoteAt: 60 },
  { unit: 'min', milliseconds: 60_000, promoteAt: 60 },
] as const;

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return MISSING;
  if (ms > 0 && ms < 0.005) return `< ${number(0.01, 'ms')}`;
  for (const { unit, milliseconds, promoteAt } of smallerDurationUnits) {
    // Promote after rounding so values just below a boundary never display as 60 s or 1000 ms.
    const value = ms / milliseconds;
    if (value < promoteAt - 0.005) return number(value, unit);
  }
  return number(ms / 3_600_000, 'h');
}

export function pageNumber(raw: string | null, fallback: number, max = 1_000_000): number {
  const value = Number(raw);
  return raw !== null && Number.isInteger(value) && value >= 1 && value <= max ? value : fallback;
}
