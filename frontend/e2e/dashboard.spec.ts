import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
const payments = '00000000-0000-0000-0000-000000000001';
const catalog = '00000000-0000-0000-0000-000000000002';
test('real CRUD through Nginx, PostgreSQL and an actual worker check', async ({
  page,
  request,
}, testInfo) => {
  await page.goto('/services/new');
  await page.getByLabel('Nome do serviço').fill('Checkout E2E');
  await page.getByLabel('URL de verificação').fill('http://monitoring-target:8081/');
  await page.getByLabel('Intervalo entre checks (s)').fill('10');
  await page.getByLabel('Timeout (s)').fill('2');
  await page.getByRole('button', { name: 'Cadastrar serviço', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Checkout E2E', exact: true })).toBeVisible();
  const id = new URL(page.url()).pathname.split('/').at(-1)!;
  await expect
    .poll(
      async () => (await (await request.get(`/api/v1/services/${id}/status`)).json()).last_status,
      { timeout: 30_000 },
    )
    .toBe('UP');
  await page.getByRole('button', { name: '↻ Atualizar estado', exact: true }).click();
  await expect(page.getByText('UP', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: '↻ Atualizar período até agora' }).click();
  const metrics = await (await request.get(`/api/v1/services/${id}/metrics`)).json();
  expect(metrics.total_checks).toBeGreaterThan(0);
  expect(metrics.uptime_percentage).toBe(100);
  await expect(page.getByText('100 %', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('real-worker-up.png'), fullPage: true });
  await page.getByRole('link', { name: 'Editar serviço', exact: true }).click();
  await page.getByLabel('Nome do serviço').fill('Checkout E2E atualizado');
  await page.getByLabel('Intervalo entre checks (s)').fill('20');
  await page.getByRole('switch', { name: 'Monitoramento ativo' }).uncheck();
  await page.getByRole('button', { name: 'Salvar alterações' }).click();
  await expect(
    page.getByRole('heading', { name: 'Checkout E2E atualizado', exact: true }),
  ).toBeVisible();
  const persisted = await (await request.get(`/api/v1/services/${id}`)).json();
  expect(persisted).toMatchObject({
    name: 'Checkout E2E atualizado',
    is_active: false,
    check_interval_seconds: 20,
    timeout_seconds: 2,
  });
  await page.reload();
  await expect(page.getByRole('heading', { name: persisted.name, exact: true })).toBeVisible();
  await page.getByRole('button', { name: `Excluir ${persisted.name}`, exact: true }).click();
  await page.getByRole('button', { name: 'Cancelar', exact: true }).click();
  expect((await request.get(`/api/v1/services/${id}`)).status()).toBe(200);
  await page.getByRole('button', { name: `Excluir ${persisted.name}`, exact: true }).click();
  await page.getByRole('button', { name: 'Excluir definitivamente', exact: true }).click();
  await expect(page).toHaveURL(/\/services$/);
  expect((await request.get(`/api/v1/services/${id}`)).status()).toBe(404);
  expect((await request.get(`/api/v1/services/${id}/checks`)).status()).toBe(404);
});
test('historical metrics, distinct p95, chart windows and pagination', async ({
  page,
  request,
}, testInfo) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(`/services/${payments}`);
  await expect(page.getByRole('heading', { name: 'Payments API', exact: true })).toBeVisible();
  const metrics = await (await request.get(`/api/v1/services/${payments}/metrics`)).json();
  expect(metrics).toMatchObject({
    total_checks: 25,
    up_checks: 20,
    down_checks: 5,
    uptime_percentage: 80,
    average_response_time_ms: 22,
  });
  expect(metrics.p95_response_time_ms).toBeCloseTo(32.8);
  await expect(page.getByText('80 %', { exact: true })).toBeVisible();
  await expect(page.getByText('32,8 ms', { exact: true })).toBeVisible();
  await expect(page.getByText('Ⅱ Inativo', { exact: true })).toBeVisible();
  const incidents = page.getByRole('region', { name: 'Incidentes observados', exact: true });
  const incident = incidents.getByRole('row', { name: /Aberto no período/ });
  await expect(incident).toBeVisible();
  await expect(incident.getByRole('cell', { name: '4 min', exact: true })).toBeVisible();
  await expect(incident.getByRole('cell', { name: '1 min', exact: true })).toBeVisible();
  await expect(incident.getByRole('cell', { name: '5', exact: true })).toBeVisible();
  const history = page.getByRole('region', { name: 'Histórico de verificações', exact: true });
  await expect(history.locator('tbody tr')).toHaveCount(20);
  await history.getByRole('button', { name: 'Próxima', exact: true }).click();
  await expect(history.locator('tbody tr')).toHaveCount(5);
  const seriesRequests: string[] = [];
  page.on('request', (req) => {
    if (req.url().includes('/metrics?')) seriesRequests.push(req.url());
  });
  expect(seriesRequests).toHaveLength(0);
  const chartTab = page.getByRole('tab', { name: 'Gráficos', exact: true });
  await page.getByRole('tab', { name: 'Verificações e incidentes' }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(chartTab).toBeFocused();
  expect(seriesRequests).toHaveLength(0);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Histórico de confiabilidade' })).toBeVisible();
  await expect(page.getByRole('img', { name: /Gráfico de disponibilidade/ })).toBeVisible();
  await page.getByRole('button', { name: 'Ver dados dos gráficos em tabela' }).click();
  expect(seriesRequests).toHaveLength(12);
  await expect(page.getByRole('region', { name: 'Tabela de dados dos gráficos' })).toBeVisible();
  await expect(page).toHaveURL(/view=charts/);
  await expect(page.getByText('32,8 ms', { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('historical-charts.png'), fullPage: true });
  expect(errors).toEqual([]);
});
test('history filters combine before paging and leave incidents and graphs independent', async ({
  page,
}) => {
  await page.goto(`/services/${payments}?page=2`);
  const history = page.getByRole('region', { name: 'Histórico de verificações', exact: true });
  const incidents = page.getByRole('region', { name: 'Incidentes observados', exact: true });
  await expect(history.locator('tbody tr')).toHaveCount(5);
  const observedIncident = incidents.getByRole('row', { name: /Aberto no período/ });
  await expect(observedIncident).toBeVisible();
  await history.getByRole('combobox', { name: 'Estado da verificação' }).click();
  await page.getByRole('option', { name: 'UP', exact: true }).click();
  await history.getByLabel('Código HTTP').fill('200');
  await history.getByLabel('Latência mínima (ms)').fill('12');
  await history.getByLabel('Latência máxima (ms)').fill('14');
  await expect(history.getByText('Página 1', { exact: true })).toBeVisible();
  await expect(history.getByText('3 verificações', { exact: true })).toBeVisible();
  await expect(history.locator('tbody tr')).toHaveCount(3);
  expect(new URL(page.url()).searchParams.get('max_latency_ms')).toBe('14');
  await expect(observedIncident).toBeVisible();

  await page.getByRole('tab', { name: 'Gráficos', exact: true }).click();
  await expect(page.getByRole('img', { name: /Gráfico de disponibilidade/ })).toBeVisible();
  await page.getByRole('tab', { name: 'Verificações e incidentes' }).click();
  await expect(history.getByText('3 verificações', { exact: true })).toBeVisible();
  await history.getByRole('button', { name: 'Limpar filtros' }).click();
  await expect(history.getByText('25 verificações', { exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('max_latency_ms')).toBe(false);

  await history.getByLabel('Código HTTP').fill('503');
  await expect(history.getByText('Nenhuma verificação corresponde aos filtros')).toBeVisible();
});
test('empty periods remain unknown, including empty charts', async ({ page }) => {
  await page.goto(`/services/${catalog}`);
  await expect(page.getByText('Sem verificações neste período;', { exact: false })).toBeVisible();
  await expect(page.getByText('Nenhuma verificação no período', { exact: true })).toBeVisible();
  await expect(page.getByText('0 %', { exact: true })).toHaveCount(0);
  await page.getByRole('tab', { name: 'Gráficos', exact: true }).click();
  await expect(page.getByText('Sem dados para os gráficos')).toBeVisible();
  await page.goto(`/services/${catalog}?start=invalid&end=invalid`);
  await expect(page.getByRole('alert')).toContainText('Período inválido');
});
test('visible scope, filtering, pagination and stale update errors', async ({ page }, testInfo) => {
  await page.goto('/');
  await expect(page.getByText('Contagens parciais', { exact: false })).toContainText(
    '20 registros carregados',
  );
  await expect(page.getByText('24', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('× DOWN 1', { exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('dashboard-light.png'), fullPage: true });
  await page.route('**/api/v1/services/overview?*', (route) =>
    route.fulfill({ status: 503, contentType: 'application/json', body: '{}' }),
  );
  await page.getByRole('button', { name: '↻ Atualizar', exact: true }).click();
  await expect(
    page.getByText('⚠ Erro de atualização · dados desatualizados', { exact: true }),
  ).toBeVisible();
  await expect(page.getByText('× DOWN 1', { exact: true })).toBeVisible();
  await page.unroute('**/api/v1/services/overview?*');
  await page.getByRole('button', { name: 'Próxima', exact: true }).click();
  await expect(page.getByText('Contagens parciais', { exact: false })).toContainText(
    '4 registros carregados',
  );
  await page.getByRole('combobox', { name: 'Atividade', exact: true }).click();
  await page.getByRole('option', { name: 'Ativos', exact: true }).click();
  await expect(page.getByText('Nenhum serviço encontrado', { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/activity=active/);
});
test('proxy allowlist and SSRF policy preserve internal boundaries', async ({ request }) => {
  for (const path of [
    '/metrics',
    '/ready',
    '/health',
    '/docs',
    '/openapi.json',
    '/prometheus',
    '/tempo',
    '/alertmanager',
    '/worker',
    '/api/v1/admin',
    '/api/v1/services/not-a-uuid/status',
    '/api/v1/services/not-a-uuid/incidents',
    `/api/v1/services/${payments}/incidents/extra`,
  ]) {
    expect((await request.get(path)).status(), path).toBe(404);
  }
  expect((await request.put('/api/v1/services', { data: {} })).status()).toBe(403);
  expect((await request.get('/api/v1/services/overview')).status()).toBe(200);
  expect((await request.post('/api/v1/services/overview', { data: {} })).status()).toBe(403);
  expect((await request.get(`/api/v1/services/${payments}/incidents`)).status()).toBe(200);
  expect((await request.post(`/api/v1/services/${payments}/incidents`)).status()).toBe(403);
  const rejected = await request.post('/api/v1/services', {
    data: { name: 'Blocked metadata', url: 'http://169.254.169.254/' },
  });
  expect(rejected.status()).toBe(422);
  const response = await request.get('/services/new');
  expect(response.status()).toBe(200);
  expect(response.headers()['content-security-policy']).toContain("connect-src 'self'");
  expect(response.headers()['x-content-type-options']).toBe('nosniff');
});
test('desktop and mobile keyboard navigation, both themes and accessibility', async ({
  page,
}, testInfo) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Visão geral', exact: true })).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Pular para o conteúdo' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#main-content')).toBeFocused();
  expect(
    (await page.getByRole('heading', { name: 'Visão geral', exact: true }).boundingBox())?.y,
  ).toBeGreaterThanOrEqual(72);
  const light = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze();
  expect(light.violations).toEqual([]);
  await page.getByRole('button', { name: 'Alternar tema' }).click();
  await expect(page.locator('html')).toHaveAttribute('data-mantine-color-scheme', 'dark');
  await page.screenshot({ path: testInfo.outputPath('dashboard-dark.png'), fullPage: true });
  const dark = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
  expect(dark.violations).toEqual([]);
  const collapse = page.getByRole('button', { name: 'Recolher barra lateral' });
  await collapse.focus();
  await page.keyboard.press('Enter');
  const expand = page.getByRole('button', { name: 'Expandir barra lateral' });
  await expect(expand).toBeFocused();
  await expect(expand).toHaveAttribute('aria-expanded', 'false');
  const navigation = page.getByRole('navigation', { name: 'Navegação principal' });
  await expect(navigation).toBeVisible();
  expect((await navigation.boundingBox())?.width).toBeLessThan(100);
  await expect(navigation.getByRole('link', { name: 'Visão geral' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(navigation.getByRole('link', { name: 'Jacivaldo Carvalho' })).toHaveText('JC');
  await page.reload();
  await expect(expand).toHaveAttribute('aria-expanded', 'false');
  await expect(page.getByRole('link', { name: 'Jacivaldo Carvalho' })).toHaveAttribute(
    'href',
    'https://www.jacivaldocarvalho.com/',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Abrir navegação' }).click();
  await page.getByRole('link', { name: 'Serviços', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Serviços', exact: true })).toBeVisible();
  await expect(page.locator('#main-content')).toBeFocused();
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(expand).toHaveAttribute('aria-expanded', 'false');
  await expand.click();
  await expect(page.getByRole('link', { name: 'Serviços', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await page.screenshot({ path: testInfo.outputPath('dashboard-mobile.png'), fullPage: true });
  await page.goto('/services/new');
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Cadastrar serviço', exact: true })).toBeVisible();
  await page.getByLabel('Nome do serviço').focus();
  await page.keyboard.type('Keyboard API');
  await expect(page.getByLabel('Nome do serviço')).toHaveValue('Keyboard API');
});

test.describe('localized period controls', () => {
  test.use({ locale: 'en-US', timezoneId: 'America/Belem' });

  test('Gregorian dates use pt-BR and valid changes update the URL once', async ({ page }) => {
    const checkUrls: string[] = [];
    page.on('request', (request) => {
      const url = new URL(request.url());
      if (url.pathname.endsWith('/checks')) checkUrls.push(url.search);
    });
    await page.goto(`/services/${payments}?start=2026-10-01T15:30:00Z&end=2026-10-03T16:45:00Z`);
    const start = page.getByRole('textbox', { name: 'Início · horário local', exact: true });
    const end = page.getByRole('textbox', { name: 'Fim · horário local (exclusivo)', exact: true });
    await expect(start).toHaveValue('01/10/2026 12:30');
    await expect(end).toHaveValue('03/10/2026 13:45');
    const openCalendar = page.getByRole('button', { name: 'Calendário: Início · horário local' });
    await openCalendar.click();
    const calendar = page.getByRole('dialog', { name: 'Calendário: Início · horário local' });
    await expect(calendar.getByText('outubro de 2026')).toBeVisible();
    const day = calendar.getByRole('button', { name: /, 1 de outubro de 2026$/ });
    await day.focus();
    await page.keyboard.press('ArrowRight');
    await expect(calendar.getByRole('button', { name: /, 2 de outubro de 2026$/ })).toBeFocused();
    const accessible = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
      .analyze();
    expect(accessible.violations).toEqual([]);
    await page.keyboard.press('Escape');
    await expect(calendar).toHaveCount(0);
    await expect(openCalendar).toBeFocused();

    await start.fill('31/02/2026 09:00');
    await expect(page.getByRole('alert')).toContainText('Use datas válidas');
    expect(checkUrls).toHaveLength(1);
    await start.fill('02/10/2026 09:15');
    await expect
      .poll(() => new URL(page.url()).searchParams.get('start'))
      .toBe('2026-10-02T12:15:00.000Z');
    expect(checkUrls).toHaveLength(2);
    await expect(start).toBeFocused();
  });
});

test.describe('daylight-saving period controls', () => {
  test.use({ timezoneId: 'America/New_York' });

  test('preserves the original occurrence and asks before applying a new repeated hour', async ({
    page,
  }) => {
    const checkUrls: URL[] = [];
    page.on('request', (request) => {
      const url = new URL(request.url());
      if (url.pathname.endsWith('/checks')) checkUrls.push(url);
    });
    await page.goto(
      `/services/${payments}?start=2026-11-01T06:30:42.123Z&end=2026-11-01T08:00:00Z`,
    );
    const start = page.getByRole('textbox', { name: 'Início · horário local', exact: true });
    const end = page.getByRole('textbox', { name: 'Fim · horário local (exclusivo)', exact: true });
    await expect(start).toHaveValue('01/11/2026 01:30');
    const second = page.getByRole('radio', { name: '2ª ocorrência · UTC−05:00' });
    await expect(second).toBeChecked();
    await end.fill('01/11/2026 02:15');
    await expect.poll(() => checkUrls.length).toBe(2);
    expect(checkUrls[1].searchParams.get('start')).toBe('2026-11-01T06:30:42.123Z');
    expect(checkUrls[1].searchParams.get('end')).toBe('2026-11-01T07:15:00.000Z');

    await start.fill('01/11/2026 01:45');
    const occurrences = page.getByRole('radiogroup', { name: 'Ocorrência do início' });
    await expect(
      page.getByText('O horário local ocorre duas vezes.', { exact: true }),
    ).toBeVisible();
    await expect(second).not.toBeChecked();
    expect(checkUrls).toHaveLength(2);
    await occurrences.getByRole('radio', { name: '1ª ocorrência · UTC−04:00' }).check();
    await expect.poll(() => checkUrls.length).toBe(3);
    expect(checkUrls[2].searchParams.get('start')).toBe('2026-11-01T05:45:00.000Z');
    await occurrences.getByRole('radio', { name: '2ª ocorrência · UTC−05:00' }).check();
    await expect.poll(() => checkUrls.length).toBe(4);
    expect(checkUrls[3].searchParams.get('start')).toBe('2026-11-01T06:45:00.000Z');
    await page.reload();
    await expect(start).toHaveValue('01/11/2026 01:45');
    await expect(second).toBeChecked();
  });

  test('rejects a skipped DST hour without issuing a request', async ({ page }) => {
    const checkUrls: string[] = [];
    page.on('request', (request) => {
      if (new URL(request.url()).pathname.endsWith('/checks')) checkUrls.push(request.url());
    });
    await page.goto(`/services/${payments}?start=2026-03-08T06:00:00Z&end=2026-03-08T09:00:00Z`);
    const start = page.getByRole('textbox', { name: 'Início · horário local', exact: true });
    await start.fill('08/03/2026 02:30');
    await expect(page.getByRole('alert')).toContainText('Este horário local não existe');
    await expect(start).toHaveAttribute('aria-invalid', 'true');
    expect(checkUrls).toHaveLength(1);
    await start.fill('08/03/2026 03:30');
    await expect.poll(() => checkUrls.length).toBe(2);
    expect(new URL(checkUrls[1]).searchParams.get('start')).toBe('2026-03-08T07:30:00.000Z');
    await expect(start).not.toHaveAttribute('aria-invalid', 'true');
  });
});
