import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { renderPage } from '../../test/render';
import { server, service } from '../../test/server';
import { IncidentHistory } from './IncidentHistory';

const endpoint = '*/api/v1/services/:id/incidents';
const start = '2026-10-01T00:00:00Z';
const end = '2026-10-02T00:00:00Z';
const closed = {
  first_failure_id: 'first-failure',
  first_failed_at: '2026-10-01T12:00:00Z',
  last_failed_at: '2026-10-01T12:00:20Z',
  recovered_at: '2026-10-01T12:01:00Z',
  is_open: false,
  failure_count: 2,
  start_truncated: true,
  observed_duration_seconds: 60,
  max_gap_seconds: 40,
};

function History({ initialPage = 1 }: { initialPage?: number }) {
  const [page, setPage] = useState(initialPage);
  const [selectedStart, setStart] = useState(start);
  return (
    <>
      <button
        onClick={() => {
          setStart('2026-10-01T06:00:00Z');
          setPage(1);
        }}
      >
        Trocar período
      </button>
      <IncidentHistory
        id={service.id}
        window={{ start: selectedStart, end }}
        page={page}
        onPageChange={setPage}
      />
    </>
  );
}

describe('observed incidents', () => {
  it('shows observations, distinguishes open and closed incidents, and paginates the same window', async () => {
    const requests: URLSearchParams[] = [];
    server.use(
      http.get(endpoint, ({ request }) => {
        const query = new URL(request.url).searchParams;
        requests.push(query);
        return HttpResponse.json({
          items:
            query.get('offset') === '0'
              ? [closed]
              : [
                  {
                    ...closed,
                    first_failure_id: 'open-failure',
                    is_open: true,
                    recovered_at: null,
                    failure_count: 1,
                    observed_duration_seconds: 0,
                    max_gap_seconds: null,
                    start_truncated: false,
                  },
                ],
          total: 21,
          limit: 20,
          offset: Number(query.get('offset')),
          start,
          end,
        });
      }),
    );
    renderPage(<History />);
    const row = await screen.findByRole('row', { name: /Resolvido/ });
    expect(within(row).getByText('1 min')).toBeVisible();
    expect(within(row).getByText('40 s')).toBeVisible();
    expect(within(row).getByText('2')).toBeVisible();
    expect(within(row).getByText('Início truncado')).toBeVisible();
    expect(within(row).getAllByRole('cell')).toHaveLength(7);
    await userEvent.click(screen.getByRole('button', { name: 'Próxima' }));
    const open = await screen.findByRole('row', { name: /Aberto no período/ });
    expect(within(open).getByText('0 ms')).toBeVisible();
    expect(within(open).getAllByText('—')).toHaveLength(2);
    expect(Object.fromEntries(requests[1])).toEqual({ start, end, limit: '20', offset: '20' });
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();
  });

  it('shows a localized limit error and lets other errors retry into an empty window', async () => {
    server.use(http.get(endpoint, () => new HttpResponse(null, { status: 422 })));
    const first = renderPage(<History />);
    expect(await screen.findByRole('alert')).toHaveTextContent('100.000 checks');
    first.unmount();
    let failed = true;
    server.use(
      http.get(endpoint, () =>
        failed
          ? new HttpResponse(null, { status: 503 })
          : HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, start, end }),
      ),
    );
    renderPage(<History />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Erro ao carregar');
    failed = false;
    await userEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }));
    expect(await screen.findByText('Nenhum incidente observado no período')).toBeVisible();
  });

  it('cancels a previous window and ignores its late response', async () => {
    let originalSignal: AbortSignal | undefined;
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.get(endpoint, async ({ request }) => {
        if (new URL(request.url).searchParams.get('start') === start) {
          originalSignal = request.signal;
          await gate;
          return HttpResponse.json({ items: [closed], total: 1, limit: 20, offset: 0, start, end });
        }
        return HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, start, end });
      }),
    );
    renderPage(<History />);
    try {
      await screen.findByText('Carregando incidentes do período…');
      await userEvent.click(screen.getByRole('button', { name: 'Trocar período' }));
      await screen.findByText('Nenhum incidente observado no período');
      expect(originalSignal?.aborted).toBe(true);
      await act(async () => {
        release();
      });
      expect(screen.queryByText('Resolvido')).not.toBeInTheDocument();
    } finally {
      release();
    }
  });
});
