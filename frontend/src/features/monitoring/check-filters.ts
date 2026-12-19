import type { CheckFilters, CheckStatus } from '../../shared/api/client';

export const CHECK_FILTER_KEYS = [
  'status',
  'http_status_code',
  'min_latency_ms',
  'max_latency_ms',
] as const;
export type CheckFilterInput = Record<(typeof CHECK_FILTER_KEYS)[number], string>;

const CHECK_STATUS_LABELS: Record<CheckStatus, string> = {
  UP: 'UP',
  DOWN: 'DOWN',
  TIMEOUT: 'Tempo limite',
  DNS_ERROR: 'Erro DNS',
  TLS_ERROR: 'Erro TLS',
  CONNECTION_ERROR: 'Erro de conexão',
  HTTP_ERROR: 'Erro HTTP',
};

export const CHECK_STATUS_OPTIONS = Object.entries(CHECK_STATUS_LABELS).map(([value, label]) => ({
  value,
  label,
}));

export function checkFilterInput(params: URLSearchParams): CheckFilterInput {
  return {
    status: params.get('status') ?? '',
    http_status_code: params.get('http_status_code') ?? '',
    min_latency_ms: params.get('min_latency_ms') ?? '',
    max_latency_ms: params.get('max_latency_ms') ?? '',
  };
}

export function parseCheckFilters(
  input: CheckFilterInput,
): { filters: CheckFilters; error?: undefined } | { filters?: undefined; error: string } {
  const { status, http_status_code: http, min_latency_ms: min, max_latency_ms: max } = input;
  if (status && !Object.hasOwn(CHECK_STATUS_LABELS, status))
    return { error: 'Selecione um estado válido.' };
  const code = http === '' ? undefined : Number(http);
  if (code !== undefined && (!/^\d{3}$/.test(http) || code < 100 || code > 599))
    return { error: 'Informe um código HTTP inteiro de 100 a 599.' };
  const minimum = min === '' ? undefined : Number(min.replace(',', '.'));
  const maximum = max === '' ? undefined : Number(max.replace(',', '.'));
  const decimalPattern = /^(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:e[+-]?\d+)?$/i;
  if (
    [min, max].some((value) => value !== '' && !decimalPattern.test(value)) ||
    [minimum, maximum].some(
      (value) => value !== undefined && (!Number.isFinite(value) || value < 0),
    )
  )
    return { error: 'Informe latências finitas e não negativas, em ms.' };
  if (minimum !== undefined && maximum !== undefined && minimum > maximum)
    return { error: 'A latência mínima deve ser menor ou igual à máxima.' };
  return {
    filters: {
      status: status ? (status as CheckStatus) : undefined,
      http_status_code: code,
      min_latency_ms: minimum,
      max_latency_ms: maximum,
    },
  };
}
