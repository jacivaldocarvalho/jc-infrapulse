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
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export function formatLocalDateTimeInput(iso: string): string {
  const [date, time] = localInput(iso).split('T');
  return `${date.split('-').reverse().join('/')} ${time}`;
}

export function parseLocalDateTimeInput(value: string): Date | null {
  const parts = /^(\d{2})\/(\d{2})\/(\d{4}) (\d{2}):(\d{2})$/.exec(value.trim());
  if (!parts) return null;
  const [, day, month, year, hour, minute] = parts;
  if (year === '0000') return null;
  const date = new Date(0);
  date.setFullYear(Number(year), Number(month) - 1, Number(day));
  date.setHours(Number(hour), Number(minute), 0, 0);
  // Reject overflows and local times skipped by a daylight-saving transition.
  if (
    date.getFullYear() !== Number(year) ||
    date.getMonth() + 1 !== Number(month) ||
    date.getDate() !== Number(day) ||
    date.getHours() !== Number(hour) ||
    date.getMinutes() !== Number(minute)
  )
    return null;
  return date;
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
