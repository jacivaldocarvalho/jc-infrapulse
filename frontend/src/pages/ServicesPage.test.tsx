import { http, HttpResponse } from 'msw';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';
import { overviewWithService, server, service } from '../test/server';
import { renderPage } from '../test/render';
import ServicesPage from './ServicesPage';

function Location() {
  return <output aria-label="URL">{useLocation().search}</output>;
}

describe('service inventory', () => {
  it('loads totals and row status in one request and preserves the snapshot on refresh error', async () => {
    const requests: string[] = [];
    server.use(
      http.get('*/api/v1/services*', ({ request }) => {
        requests.push(new URL(request.url).pathname);
        return HttpResponse.json({
          ...overviewWithService(true),
          inventory: { total: 31, active: 25, paused: 6 },
        });
      }),
    );
    renderPage(<ServicesPage dashboard />);
    await screen.findByText('✓ UP 1');
    expect(screen.getByText('31')).toBeInTheDocument();
    expect(screen.getByText(/Contagens parciais/)).toHaveTextContent('1 registros carregados');
    expect(requests).toEqual(['/api/v1/services/overview']);

    server.use(
      http.get('*/api/v1/services/overview', () => new HttpResponse(null, { status: 503 })),
    );
    await userEvent.click(screen.getByRole('button', { name: /Atualizar/ }));
    await screen.findByText('⚠ Erro de atualização · dados desatualizados');
    expect(screen.getByText('✓ UP 1')).toBeInTheDocument();
    expect(screen.getByText('31')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: service.name })).toBeInTheDocument();
    expect(screen.getByText(/Atualizado em/)).toBeInTheDocument();
  });

  it('hydrates filters from the URL, caps offsets and resets pagination on filter changes', async () => {
    const requests: URLSearchParams[] = [];
    server.use(
      http.get('*/api/v1/services/overview', ({ request }) => {
        const query = new URL(request.url).searchParams;
        requests.push(query);
        return HttpResponse.json({
          ...overviewWithService(false),
          total: 25000,
          inventory: { total: 25000, active: 1, paused: 24999 },
        });
      }),
    );
    renderPage(
      <>
        <ServicesPage />
        <Location />
      </>,
      '/?page=9999&limit=50&activity=inactive&state=failing&name=%25_',
    );
    await screen.findByText('Nenhum serviço nesta página');
    expect(Object.fromEntries(requests[0])).toEqual({
      limit: '50',
      offset: '10000',
      is_active: 'false',
      name: '%_',
      state: 'failing',
    });
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();
    const input = screen.getByRole('textbox', { name: 'Nome' });
    expect(input).toHaveValue('%_');
    await userEvent.clear(input);
    await userEvent.type(input, 'all');
    await waitFor(() => expect(requests.at(-1)?.get('name')).toBe('all'));
    expect(screen.getByLabelText('URL')).toHaveTextContent('page=1');
    expect(screen.getByLabelText('URL')).toHaveTextContent('name=all');
    expect(requests).toHaveLength(2);
    expect(requests.at(-1)?.get('offset')).toBe('0');
  });

  it('offers the empty inventory state', async () => {
    renderPage(<ServicesPage />);
    expect(await screen.findByText('Nenhum serviço cadastrado')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();
  });

  it('distinguishes filters without matches', async () => {
    server.use(
      http.get('*/api/v1/services/overview', () =>
        HttpResponse.json({
          ...overviewWithService(false),
          inventory: { total: 1, active: 1, paused: 0 },
        }),
      ),
    );
    renderPage(<ServicesPage />, '/?state=failing');
    expect(await screen.findByText('Nenhum serviço encontrado')).toBeInTheDocument();
  });

  it('offers recovery from request failures', async () => {
    server.use(
      http.get('*/api/v1/services/overview', () => new HttpResponse(null, { status: 503 })),
    );
    renderPage(<ServicesPage />);
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Erro ao carregar'));
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument();
  });
});
