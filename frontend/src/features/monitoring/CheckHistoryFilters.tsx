import { Alert, Button, Group, Select, Stack, TextInput } from '@mantine/core';
import { useDebouncedCallback } from '@mantine/hooks';
import { useState } from 'react';
import type { CheckFilters } from '../../shared/api/client';
import {
  CHECK_FILTER_KEYS,
  CHECK_STATUS_OPTIONS,
  type CheckFilterInput,
  parseCheckFilters,
} from './check-filters';

const EMPTY_FILTERS: CheckFilterInput = {
  status: '',
  http_status_code: '',
  min_latency_ms: '',
  max_latency_ms: '',
};

export function CheckHistoryFilters({
  initial,
  onApply,
}: {
  initial: CheckFilterInput;
  onApply: (filters: CheckFilters) => void;
}) {
  const source = JSON.stringify(initial);
  const [draft, setDraft] = useState({ source, input: initial, error: '' });
  if (draft.source !== source) setDraft({ source, input: initial, error: '' });
  const { input, error } = draft.source === source ? draft : { input: initial, error: '' };
  const apply = (next: CheckFilterInput) => {
    const parsed = parseCheckFilters(next);
    setDraft({ source, input: next, error: parsed.error ?? '' });
    const current = parseCheckFilters(initial).filters;
    const valid = parsed.filters;
    if (valid && (!current || CHECK_FILTER_KEYS.some((key) => current[key] !== valid[key]))) {
      onApply(valid);
    }
  };
  const applyLater = useDebouncedCallback((next: CheckFilterInput, previousSource: string) => {
    if (source === previousSource) apply(next);
  }, 450);
  const change = (key: keyof CheckFilterInput, value: string, immediate = false) => {
    const next = { ...input, [key]: value };
    setDraft({ source, input: next, error: '' });
    if (immediate) {
      applyLater.cancel();
      apply(next);
    } else applyLater(next, source);
  };
  return (
    <Stack
      component="section"
      aria-label="Filtros do histórico"
      gap="sm"
      p="lg"
      className="filter-panel"
    >
      <Group align="flex-end">
        <Select
          label="Estado da verificação"
          placeholder="Todos"
          value={input.status || null}
          data={CHECK_STATUS_OPTIONS}
          onChange={(value) => change('status', value ?? '', true)}
          clearable
          clearButtonProps={{ 'aria-label': 'Limpar estado da verificação' }}
        />
        <TextInput
          label="Código HTTP"
          inputMode="numeric"
          maxLength={3}
          w={112}
          value={input.http_status_code}
          onChange={(event) => change('http_status_code', event.currentTarget.value)}
        />
        <TextInput
          label="Latência mínima (ms)"
          inputMode="decimal"
          w={150}
          value={input.min_latency_ms}
          onChange={(event) => change('min_latency_ms', event.currentTarget.value)}
        />
        <TextInput
          label="Latência máxima (ms)"
          inputMode="decimal"
          w={150}
          value={input.max_latency_ms}
          onChange={(event) => change('max_latency_ms', event.currentTarget.value)}
        />
        <Button
          variant="subtle"
          disabled={!Object.values(input).some(Boolean)}
          onClick={() => {
            applyLater.cancel();
            apply(EMPTY_FILTERS);
          }}
        >
          Limpar filtros
        </Button>
      </Group>
      {error && (
        <Alert role="alert" color="red">
          {error}
        </Alert>
      )}
    </Stack>
  );
}
