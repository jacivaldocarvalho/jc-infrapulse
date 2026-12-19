import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { renderPage } from '../../test/render';
import { formatLocalDateTimeInput, parseLocalDateTimeInput } from '../../shared/lib/presentation';
import { CheckHistoryFilters } from './CheckHistoryFilters';
import { PeriodFilter } from './PeriodFilter';

const initial = { status: '', http_status_code: '', min_latency_ms: '', max_latency_ms: '' };

describe('automatic filters', () => {
  it('commits a burst of numeric changes once and rejects inverted ranges', async () => {
    const onApply = vi.fn();
    const user = userEvent.setup();
    renderPage(<CheckHistoryFilters initial={initial} onApply={onApply} />);
    await user.type(screen.getByRole('textbox', { name: 'Código HTTP' }), '200');
    await user.type(screen.getByRole('textbox', { name: 'Latência mínima (ms)' }), '12,5');
    await user.type(screen.getByRole('textbox', { name: 'Latência máxima (ms)' }), '14');
    expect(onApply).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(onApply).toHaveBeenCalledExactlyOnceWith({
        status: undefined,
        http_status_code: 200,
        min_latency_ms: 12.5,
        max_latency_ms: 14,
      }),
    );
    const max = screen.getByRole('textbox', { name: 'Latência máxima (ms)' });
    await user.clear(max);
    await user.type(max, '1');
    expect(await screen.findByRole('alert')).toHaveTextContent('menor ou igual');
    expect(onApply).toHaveBeenCalledTimes(1);
  });

  it('rejects invalid and inverted local dates and preserves unchanged UTC seconds', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    const window = { start: '2026-10-01T12:30:17Z', end: '2026-10-03T13:45:42Z' };
    renderPage(<PeriodFilter window={window} onChange={onChange} />);
    const start = screen.getByRole('textbox', { name: 'Início · horário local' });
    expect(start).toHaveValue(formatLocalDateTimeInput(window.start));
    await user.clear(start);
    await user.type(start, '31/02/2026 10:00');
    expect(await screen.findByRole('alert')).toHaveTextContent('período positivo');
    expect(onChange).not.toHaveBeenCalled();
    await user.clear(start);
    await user.type(start, formatLocalDateTimeInput('2026-10-04T12:00:00Z'));
    await screen.findByRole('alert');
    expect(onChange).not.toHaveBeenCalled();
    const validStart = formatLocalDateTimeInput('2026-10-02T12:00:00Z');
    await user.clear(start);
    await user.type(start, validStart);
    await waitFor(() =>
      expect(onChange).toHaveBeenCalledExactlyOnceWith({
        start: parseLocalDateTimeInput(validStart)?.toISOString(),
        end: window.end,
      }),
    );
    expect(start).toHaveFocus();
  });
});
