import { ActionIcon, Group, Popover, Stack, Text, TextInput } from '@mantine/core';
import { useLayoutEffect, useRef, useState } from 'react';
import { formatLocalDateTimeInput, parseLocalDateTimeInput } from '../../shared/lib/presentation';

const monthLabel = new Intl.DateTimeFormat('pt-BR', { month: 'long', year: 'numeric' });
const dayLabel = new Intl.DateTimeFormat('pt-BR', { dateStyle: 'full' });
const weekdays = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];

export function LocalDateTimeField({
  label,
  value,
  onChange,
  error,
}: {
  label: string;
  value: string;
  error?: string;
  onChange: (value: string, immediate?: boolean) => void;
}) {
  const [opened, setOpened] = useState(false);
  const [cursor, setCursor] = useState(() => new Date());
  const parsed = parseLocalDateTimeInput(value);
  const selected = parsed.kind === 'valid' ? parsed.occurrences[0] : undefined;
  const focusedDay = useRef<HTMLButtonElement>(null);
  const focusRequested = useRef(false);
  useLayoutEffect(() => {
    if (opened && focusRequested.current) {
      focusedDay.current?.focus();
      focusRequested.current = false;
    }
  }, [cursor, opened]);
  const year = cursor.getFullYear();
  const month = cursor.getMonth();
  const firstDay = new Date(year, month, 1, 12).getDay();
  const days = Array.from(
    { length: 42 },
    (_, index) => new Date(year, month, index - firstDay + 1, 12),
  );
  const moveMonth = (delta: number) => setCursor(new Date(year, month + delta, 1, 12));
  return (
    <TextInput
      label={label}
      error={error ? <span role="alert">{error}</span> : undefined}
      placeholder="dd/MM/yyyy HH:mm"
      description="dd/MM/aaaa HH:mm"
      value={value}
      onChange={(event) => onChange(event.currentTarget.value)}
      maw="100%"
      w={224}
      rightSection={
        <Popover
          opened={opened}
          onChange={setOpened}
          position="bottom-end"
          width={282}
          shadow="md"
          trapFocus
          returnFocus
          keepMounted={false}
        >
          <Popover.Target>
            <ActionIcon
              variant="subtle"
              aria-label={`Calendário: ${label}`}
              aria-expanded={opened}
              onClick={() => {
                if (!opened) {
                  setCursor(selected ?? new Date());
                  focusRequested.current = true;
                }
                setOpened((previous) => !previous);
              }}
            >
              <span aria-hidden="true">▦</span>
            </ActionIcon>
          </Popover.Target>
          <Popover.Dropdown role="dialog" aria-label={`Calendário: ${label}`}>
            <Stack gap="sm">
              <Group justify="space-between" wrap="nowrap">
                <ActionIcon
                  variant="default"
                  aria-label="Mês anterior"
                  onClick={() => moveMonth(-1)}
                >
                  ‹
                </ActionIcon>
                <Text size="sm" fw={600} role="status" tt="capitalize">
                  {monthLabel.format(cursor)}
                </Text>
                <ActionIcon variant="default" aria-label="Próximo mês" onClick={() => moveMonth(1)}>
                  ›
                </ActionIcon>
              </Group>
              <div className="calendar-grid">
                {weekdays.map((day) => (
                  <Text key={day} size="xs" c="dimmed" aria-hidden="true">
                    {day}
                  </Text>
                ))}
                {days.map((day) => {
                  const inMonth = day.getMonth() === month;
                  const pressed = selected?.toDateString() === day.toDateString();
                  const focused = cursor.toDateString() === day.toDateString();
                  return (
                    <ActionIcon
                      key={day.getTime()}
                      ref={focused ? focusedDay : undefined}
                      tabIndex={focused ? 0 : -1}
                      onKeyDown={(event) => {
                        const moves: Record<string, number> = {
                          ArrowLeft: -1,
                          ArrowRight: 1,
                          ArrowUp: -7,
                          ArrowDown: 7,
                        };
                        const offset = moves[event.key];
                        if (offset === undefined) return;
                        event.preventDefault();
                        focusRequested.current = true;
                        setCursor(
                          new Date(day.getFullYear(), day.getMonth(), day.getDate() + offset, 12),
                        );
                      }}
                      variant={pressed ? 'filled' : inMonth ? 'subtle' : 'transparent'}
                      color={inMonth ? 'teal' : 'gray'}
                      aria-label={dayLabel.format(day)}
                      aria-pressed={pressed}
                      onClick={() => {
                        const dayText = formatLocalDateTimeInput(day.toISOString()).slice(0, 10);
                        const time = value.match(/ (\d{2}:\d{2})$/)?.[1] ?? '00:00';
                        onChange(`${dayText} ${time}`, true);
                        setOpened(false);
                      }}
                    >
                      {day.getDate()}
                    </ActionIcon>
                  );
                })}
              </div>
              <Text size="xs" c="dimmed">
                Edite a hora no campo de data, em formato 24 h.
              </Text>
            </Stack>
          </Popover.Dropdown>
        </Popover>
      }
      rightSectionPointerEvents="all"
    />
  );
}
