import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { Providers } from './providers';
import { AppRouter } from './router';
describe('application shell', () => {
  it('offers navigation, keyboard skip link and a working theme toggle', async () => {
    render(
      <Providers>
        <AppRouter />
      </Providers>,
    );
    expect(await screen.findByRole('heading', { name: 'InfraPulse.' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Pular para o conteúdo' })).toHaveAttribute(
      'href',
      '#main-content',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Alternar tema' }));
    expect(document.documentElement).toHaveAttribute('data-mantine-color-scheme', 'dark');
  });

  it('keeps the desktop sidebar preference across mounts and links the footer credit', async () => {
    const app = (
      <Providers>
        <AppRouter />
      </Providers>
    );
    const first = render(app);
    await userEvent.click(screen.getByRole('button', { name: 'Recolher barra lateral' }));
    const expandedControl = screen.getByRole('button', { name: 'Expandir barra lateral' });
    expect(expandedControl).toHaveFocus();
    expect(expandedControl).toHaveAttribute('aria-expanded', 'false');
    first.unmount();
    render(app);
    expect(screen.getByRole('button', { name: 'Expandir barra lateral' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Expandir barra lateral' }));
    expect(screen.getByRole('button', { name: 'Recolher barra lateral' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Abrir navegação' }));
    expect(screen.getByRole('link', { name: 'Jacivaldo Carvalho' })).toHaveAttribute(
      'href',
      'https://www.jacivaldocarvalho.com/',
    );
    localStorage.removeItem('infrapulse-desktop-sidebar-collapsed');
  });
});
