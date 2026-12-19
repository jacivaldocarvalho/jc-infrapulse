import { Alert, Group, Paper, Select, Stack, Text } from '@mantine/core';
import { useDebouncedCallback } from '@mantine/hooks';
import { useState } from 'react';
import type { Window } from '../../shared/api/client';
import { formatLocalDateTimeInput, parseLocalDateTimeInput } from '../../shared/lib/presentation';
import { LocalDateTimeField } from './LocalDateTimeField';
import { recentWindow, validWindow } from './windows';

export function PeriodFilter({
  window,
  onChange,
}: {
  window: Window;
  onChange: (next: Window) => void;
}) {
  const source = `${window.start}/${window.end}`;
  const initial = {
    start: formatLocalDateTimeInput(window.start),
    end: formatLocalDateTimeInput(window.end),
  };
  const [draft, setDraft] = useState({ source, input: initial, error: '' });
  if (draft.source !== source) setDraft({ source, input: initial, error: '' });
  const { input, error } = draft.source === source ? draft : { input: initial, error: '' };
  const apply = (next: typeof input) => {
    const start =
      next.start === initial.start
        ? window.start
        : parseLocalDateTimeInput(next.start)?.toISOString();
    const end =
      next.end === initial.end ? window.end : parseLocalDateTimeInput(next.end)?.toISOString();
    if (!start || !end || !validWindow(start, end)) {
      setDraft({
        source,
        input: next,
        error: 'Use datas válidas em dd/MM/aaaa HH:mm e um período positivo de até 90 dias.',
      });
      return;
    }
    setDraft({ source, input: next, error: '' });
    if (
      Date.parse(start) !== Date.parse(window.start) ||
      Date.parse(end) !== Date.parse(window.end)
    ) {
      onChange({ start, end });
    }
  };
  const applyLater = useDebouncedCallback((next: typeof input, previousSource: string) => {
    if (source === previousSource) apply(next);
  }, 550);
  const change = (key: keyof Window, value: string, immediate = false) => {
    const next = { ...input, [key]: value };
    setDraft({ source, input: next, error: '' });
    if (immediate) {
      applyLater.cancel();
      apply(next);
    } else applyLater(next, source);
  };
  return (
    <Paper withBorder p="lg" className="surface-card">
      <Stack gap="sm">
        <Group align="flex-end">
          <LocalDateTimeField
            label="Início · horário local"
            value={input.start}
            onChange={(value, immediate) => change('start', value, immediate)}
          />
          <LocalDateTimeField
            label="Fim · horário local (exclusivo)"
            value={input.end}
            onChange={(value, immediate) => change('end', value, immediate)}
          />
          <Select
            label="Período rápido"
            placeholder="Selecionar"
            value={null}
            data={[
              { value: '1', label: 'Última hora' },
              { value: '24', label: 'Últimas 24 horas' },
              { value: '168', label: 'Últimos 7 dias' },
              { value: '2160', label: 'Últimos 90 dias' },
            ]}
            onChange={(value) => {
              if (value) {
                applyLater.cancel();
                onChange(recentWindow(Number(value)));
              }
            }}
          />
        </Group>
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        <Text size="xs" c="dimmed">
          Janela fixa com fim exclusivo e limite de 90 dias. O período é atualizado quando as duas
          datas são válidas.
        </Text>
      </Stack>
    </Paper>
  );
}
