import { Alert, Group, Paper, Radio, Select, Stack, Text } from '@mantine/core';
import { useDebouncedCallback } from '@mantine/hooks';
import { useState } from 'react';
import type { Window } from '../../shared/api/client';
import {
  formatLocalDateTimeInput,
  formatUtcOffset,
  parseLocalDateTimeInput,
} from '../../shared/lib/presentation';
import { LocalDateTimeField } from './LocalDateTimeField';
import { recentWindow, validWindow } from './windows';

const bounds = ['start', 'end'] as const;
const labels = {
  start: 'Início · horário local',
  end: 'Fim · horário local (exclusivo)',
};
type Bound = (typeof bounds)[number];
type Draft = {
  source: string;
  input: Window;
  choices: Partial<Record<Bound, string>>;
  validated: boolean;
};

function resolveBound(text: string, original: string, choice?: string) {
  const parsed = parseLocalDateTimeInput(text);
  const occurrences = parsed.kind === 'valid' ? parsed.occurrences : [];
  const originalTime = Date.parse(original);
  const originalOption =
    text.trim() === formatLocalDateTimeInput(original)
      ? occurrences
          .find(
            (value) => originalTime >= value.getTime() && originalTime - value.getTime() < 60_000,
          )
          ?.toISOString()
      : undefined;
  const selected =
    occurrences.find((value) => value.toISOString() === choice)?.toISOString() ??
    originalOption ??
    (occurrences.length === 1 ? occurrences[0].toISOString() : undefined);
  return {
    parsed,
    occurrences,
    selected,
    utc: selected === originalOption && selected ? original : selected,
  };
}

export function PeriodFilter({
  window,
  onChange,
}: {
  window: Window;
  onChange: (next: Window) => void;
}) {
  const source = `${window.start}/${window.end}`;
  const initial: Draft = {
    source,
    input: {
      start: formatLocalDateTimeInput(window.start),
      end: formatLocalDateTimeInput(window.end),
    },
    choices: {},
    validated: false,
  };
  const [draft, setDraft] = useState(initial);
  if (draft.source !== source) setDraft(initial);
  const current = draft.source === source ? draft : initial;
  const resolve = (state: Draft, key: Bound) =>
    resolveBound(state.input[key], window[key], state.choices[key]);
  const start = resolve(current, 'start');
  const end = resolve(current, 'end');
  const rangeError = current.validated && start.utc && end.utc && !validWindow(start.utc, end.utc);

  const apply = (next: Draft) => {
    setDraft({ ...next, validated: true });
    const start = resolve(next, 'start').utc;
    const end = resolve(next, 'end').utc;
    if (
      start &&
      end &&
      validWindow(start, end) &&
      (Date.parse(start) !== Date.parse(window.start) || Date.parse(end) !== Date.parse(window.end))
    )
      onChange({ start, end });
  };
  const applyLater = useDebouncedCallback((next: Draft) => {
    if (source === next.source) apply(next);
  }, 550);
  const change = (key: Bound, value: string, immediate = false) => {
    const next = {
      ...current,
      input: { ...current.input, [key]: value },
      choices: { ...current.choices, [key]: undefined },
      validated: false,
    };
    if (immediate) {
      applyLater.cancel();
      apply(next);
    } else {
      setDraft(next);
      applyLater(next);
    }
  };

  return (
    <Paper withBorder p="lg" className="surface-card">
      <Stack gap="sm">
        <Group align="flex-start">
          {bounds.map((key) => {
            const { parsed, occurrences, selected } = key === 'start' ? start : end;
            const error =
              !current.validated || parsed.kind === 'valid'
                ? undefined
                : parsed.kind === 'nonexistent'
                  ? 'Este horário local não existe devido à mudança de fuso. Escolha outro horário.'
                  : 'Use datas válidas em dd/MM/aaaa HH:mm.';
            return (
              <Stack key={key} gap="xs" w={224} maw="100%">
                <LocalDateTimeField
                  label={labels[key]}
                  value={current.input[key]}
                  error={error}
                  onChange={(value, immediate) => change(key, value, immediate)}
                />
                {occurrences.length > 1 &&
                  (current.validated || current.input[key] === initial.input[key]) && (
                    <Radio.Group
                      name={`period-${key}-occurrence`}
                      label={key === 'start' ? 'Ocorrência do início' : 'Ocorrência do fim'}
                      description="O horário local ocorre duas vezes."
                      value={selected ?? ''}
                      onChange={(value) => {
                        applyLater.cancel();
                        apply({ ...current, choices: { ...current.choices, [key]: value } });
                      }}
                    >
                      <Stack gap="xs" mt="xs">
                        {occurrences.map((date, index) => (
                          <Radio
                            key={date.toISOString()}
                            value={date.toISOString()}
                            label={`${index + 1}ª ocorrência · ${formatUtcOffset(date)}`}
                          />
                        ))}
                      </Stack>
                    </Radio.Group>
                  )}
              </Stack>
            );
          })}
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
        {rangeError && (
          <Alert color="red" role="alert">
            Informe um período positivo de até 90 dias.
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
