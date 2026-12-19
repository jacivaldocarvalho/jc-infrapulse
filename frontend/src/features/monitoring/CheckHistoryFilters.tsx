import { Alert, Button, Group, Select, Stack, TextInput } from '@mantine/core';
import { useState } from 'react';
import type { CheckFilters } from '../../shared/api/client';
import { CHECK_STATUS_OPTIONS, type CheckFilterInput, parseCheckFilters } from './check-filters';

export function CheckHistoryFilters({
  initial,
  onApply,
}: {
  initial: CheckFilterInput;
  onApply: (filters: CheckFilters) => void;
}) {
  const [input, setInput] = useState(initial);
  const [error, setError] = useState('');
  const change = (key: keyof CheckFilterInput, value: string) => {
    setInput((previous) => ({ ...previous, [key]: value }));
    setError('');
  };
  return (
    <form
      aria-label="Filtros do histórico"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        const parsed = parseCheckFilters(input);
        if (parsed.error) {
          setError(parsed.error);
          return;
        }
        onApply(parsed.filters ?? {});
      }}
    >
      <Stack gap="sm" px="lg" pb="lg">
        <Group align="flex-end">
          <Select
            label="Estado da verificação"
            placeholder="Todos"
            value={input.status || null}
            data={CHECK_STATUS_OPTIONS}
            onChange={(value) => change('status', value ?? '')}
            clearable
            clearButtonProps={{ 'aria-label': 'Limpar estado da verificação' }}
          />
          <TextInput
            label="Código HTTP"
            type="number"
            min={100}
            max={599}
            step={1}
            value={input.http_status_code}
            onChange={(event) => change('http_status_code', event.currentTarget.value)}
          />
          <TextInput
            label="Latência mínima (ms)"
            type="number"
            min={0}
            step="any"
            value={input.min_latency_ms}
            onChange={(event) => change('min_latency_ms', event.currentTarget.value)}
          />
          <TextInput
            label="Latência máxima (ms)"
            type="number"
            min={0}
            step="any"
            value={input.max_latency_ms}
            onChange={(event) => change('max_latency_ms', event.currentTarget.value)}
          />
          <Group gap="xs">
            <Button type="submit" variant="light">
              Aplicar filtros
            </Button>
            <Button
              variant="subtle"
              onClick={() => {
                setInput({
                  status: '',
                  http_status_code: '',
                  min_latency_ms: '',
                  max_latency_ms: '',
                });
                setError('');
                onApply({});
              }}
            >
              Limpar filtros
            </Button>
          </Group>
        </Group>
        {error && (
          <Alert role="alert" color="red">
            {error}
          </Alert>
        )}
      </Stack>
    </form>
  );
}
