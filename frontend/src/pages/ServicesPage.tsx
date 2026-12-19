import {
  Badge,
  Button,
  Checkbox,
  Group,
  Paper,
  Select,
  SimpleGrid,
  Skeleton,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { Link, useSearchParams } from 'react-router';
import { useState } from 'react';
import { useDebouncedCallback } from '@mantine/hooks';
import { useServiceOverview } from '../features/services/queries';
import { dateTime, formatDuration, pageNumber, stateLabel } from '../shared/lib/presentation';
import { Empty, ErrorNotice, Loading, Updated } from '../shared/ui/Feedback';
import { StatusBadge } from '../shared/ui/StatusBadge';
import type { ServiceOverview } from '../shared/api/client';
import { DeleteService } from '../features/services/DeleteService';
const MAX_OFFSET = 10_000;

function GlobalTotals({
  inventory,
  loading,
}: {
  inventory?: ServiceOverview['inventory'] | null;
  loading: boolean;
}) {
  const totals = [
    { label: 'Serviços cadastrados', value: inventory?.total },
    { label: 'Monitoramento ativo', value: inventory?.active },
    { label: 'Monitoramento inativo', value: inventory?.paused },
  ];
  return (
    <section aria-label="Indicadores globais">
      <Group mb="sm">
        <Text size="sm" fw={600}>
          Inventário global
        </Text>
        <Badge variant="outline" color="gray">
          Todos os serviços
        </Badge>
      </Group>
      <SimpleGrid cols={{ base: 1, xs: 3 }}>
        {totals.map(({ label, value }) => (
          <Paper key={label} withBorder p="lg" className="surface-card">
            <Text size="sm" c="dimmed">
              {label}
            </Text>
            <div className="metric-value">
              {loading ? <Skeleton height={32} w={60} aria-hidden="true" /> : (value ?? '—')}
            </div>
          </Paper>
        ))}
      </SimpleGrid>
    </section>
  );
}
export default function ServicesPage({ dashboard = false }: { dashboard?: boolean }) {
  const [params, setParams] = useSearchParams();
  const [live, setLive] = useState(true);
  const limitParam = Number(params.get('limit'));
  const limit = [10, 20, 50].includes(limitParam) ? limitParam : 20;
  const maxPage = Math.floor(MAX_OFFSET / limit) + 1;
  const page = Math.min(pageNumber(params.get('page'), 1), maxPage);
  const offset = (page - 1) * limit;
  const activity = params.get('activity');
  const isActive = activity === 'active' ? true : activity === 'inactive' ? false : undefined;
  const name = (params.get('name') ?? '').replaceAll('\0', '').slice(0, 120);
  const [nameDraft, setNameDraft] = useState({ source: name, value: name });
  if (nameDraft.source !== name) setNameDraft({ source: name, value: name });
  const searchName = nameDraft.source === name ? nameDraft.value : name;
  const stateParam = params.get('state');
  const state =
    stateParam === 'up' || stateParam === 'failing' || stateParam === 'unchecked'
      ? stateParam
      : undefined;
  const list = useServiceOverview(
    { limit, offset, is_active: isActive, name: name || undefined, state },
    live,
  );
  const services = list.data?.items ?? [];
  const total = list.data?.total;
  const inventory = list.data?.inventory;
  const count = (label: string) =>
    list.data
      ? services.filter((service) => stateLabel(service.last_status) === label).length
      : '—';
  const writeParams = (key: string, value: string, pendingName?: string) => {
    const next = new URLSearchParams(params);
    if (value === '' || (key !== 'name' && value === 'all')) next.delete(key);
    else next.set(key, value);
    if (pendingName !== undefined) {
      if (pendingName) next.set('name', pendingName);
      else next.delete('name');
    }
    if (next.toString() === params.toString()) return;
    if (key !== 'page') next.set('page', '1');
    setParams(next, { replace: key === 'name' });
  };
  const applyName = useDebouncedCallback((value: string, source: string) => {
    if (source === name && value !== name) writeParams('name', value);
  }, 350);
  const updateParams = (key: string, value: string) => {
    if (key !== 'page' && searchName !== name) {
      applyName.cancel();
      writeParams(key, value, searchName);
    } else writeParams(key, value);
  };
  const refresh = () => {
    void list.refetch();
  };
  return (
    <Stack gap="xl">
      <Group justify="space-between" align="flex-start">
        <div>
          <Text c="teal" size="xs" fw={700} tt="uppercase" mb={5}>
            Monitoramento de APIs
          </Text>
          <Title order={1}>{dashboard ? 'Visão geral' : 'Serviços'}</Title>
          <Text c="dimmed" mt={6}>
            {dashboard
              ? 'Acompanhe seus serviços. Entenda cada sinal.'
              : 'Gerencie os destinos e suas políticas de verificação.'}
          </Text>
        </div>
        <Button
          component={Link}
          to="/services/new"
          leftSection={<span aria-hidden="true">＋</span>}
        >
          Novo serviço
        </Button>
      </Group>
      {dashboard && <GlobalTotals inventory={inventory} loading={list.isPending} />}
      <Paper withBorder p="lg" className="surface-card">
        <Group justify="space-between" mb="md">
          <div>
            <Title order={2} size="h4">
              Estado dos serviços nesta página
            </Title>
            <Text size="xs" c="dimmed">
              Contagens parciais · {services.length} registros carregados · não representam o total
              global
            </Text>
          </div>
          <Group>
            <Badge color="teal" variant="light">
              ✓ UP {count('UP')}
            </Badge>
            <Badge color="red" variant="light">
              × DOWN {count('DOWN')}
            </Badge>
            <Badge color="gray" variant="light">
              ◌ Sem dados {count('Sem dados')}
            </Badge>
            <Badge color="gray" variant="outline">
              Ⅱ Inativos {list.data ? services.filter((s) => !s.is_active).length : '—'}
            </Badge>
          </Group>
        </Group>
        <Text size="xs" c="dimmed">
          Atividade é independente do último resultado.
        </Text>
      </Paper>
      <Paper withBorder className="surface-card">
        <Group justify="space-between" p="lg" className="filter-panel">
          <Group align="flex-end">
            <TextInput
              label="Nome"
              value={searchName}
              maxLength={120}
              onChange={(event) => {
                const value = event.currentTarget.value.replaceAll('\0', '');
                setNameDraft({ source: name, value });
                applyName(value, name);
              }}
            />
            <Select
              label="Atividade"
              allowDeselect={false}
              value={isActive === undefined ? 'all' : activity}
              data={[
                { value: 'all', label: 'Todos' },
                { value: 'active', label: 'Ativos' },
                { value: 'inactive', label: 'Inativos' },
              ]}
              onChange={(value) => updateParams('activity', value ?? 'all')}
              w={155}
            />
            <Select
              label="Último estado"
              allowDeselect={false}
              value={state ?? 'all'}
              data={[
                { value: 'all', label: 'Todos' },
                { value: 'up', label: 'UP' },
                { value: 'failing', label: 'Com falha' },
                { value: 'unchecked', label: 'Sem dados' },
              ]}
              onChange={(value) => updateParams('state', value ?? 'all')}
              w={155}
            />
            <Select
              label="Por página"
              allowDeselect={false}
              value={String(limit)}
              data={['10', '20', '50']}
              onChange={(value) => updateParams('limit', value ?? '20')}
              w={100}
            />
          </Group>
          <Group>
            <Checkbox
              label="Atualização a cada 30 s"
              checked={live}
              onChange={(event) => setLive(event.currentTarget.checked)}
            />
            <Button variant="default" onClick={refresh} loading={list.isFetching}>
              ↻ Atualizar
            </Button>
          </Group>
        </Group>
        {list.isError && (
          <div style={{ padding: 16 }}>
            <ErrorNotice error={list.error} retry={refresh} stale={!!list.data} />
          </div>
        )}
        {total === null && (
          <Text size="sm" c="dimmed" px="lg" role="status">
            Totais indisponíveis até a próxima atualização bem-sucedida.
          </Text>
        )}
        {list.isPending ? (
          <Loading />
        ) : list.data && services.length === 0 ? (
          <Empty
            title={
              inventory?.total === 0
                ? 'Nenhum serviço cadastrado'
                : total === 0
                  ? 'Nenhum serviço encontrado'
                  : 'Nenhum serviço nesta página'
            }
            description={
              inventory?.total === 0
                ? 'Cadastre um serviço para começar o monitoramento.'
                : total === 0
                  ? 'Ajuste os filtros para encontrar serviços.'
                  : 'Volte à primeira página ou ajuste os filtros.'
            }
          />
        ) : (
          list.data && (
            <Table.ScrollContainer
              minWidth={780}
              type="native"
              tabIndex={0}
              role="region"
              aria-label="Tabela de serviços"
            >
              <Table
                className="data-table"
                verticalSpacing="md"
                horizontalSpacing="lg"
                highlightOnHover
              >
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Serviço</Table.Th>
                    <Table.Th>Último estado</Table.Th>
                    <Table.Th>Última verificação · horário local</Table.Th>
                    <Table.Th>Intervalo</Table.Th>
                    <Table.Th>Ações</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {services.map((service) => (
                    <Table.Tr key={service.id}>
                      <Table.Td>
                        <Link className="service-link" to={`/services/${service.id}`}>
                          {service.name}
                        </Link>
                        <Text size="xs" c="dimmed" maw={290} truncate title={service.url}>
                          {service.url}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <StatusBadge status={service.last_status} active={service.is_active} />
                        {service.last_status && service.last_status !== 'UP' && (
                          <Text size="xs" c="dimmed" mt={4}>
                            {service.last_status}
                          </Text>
                        )}
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm" className="mono">
                          {dateTime(service.last_checked_at)}
                        </Text>
                      </Table.Td>
                      <Table.Td>{formatDuration(service.check_interval_seconds * 1000)}</Table.Td>
                      <Table.Td>
                        <Group gap={4} wrap="nowrap">
                          <Button
                            component={Link}
                            to={`/services/${service.id}/edit`}
                            variant="subtle"
                            size="xs"
                            aria-label={`Editar ${service.name}`}
                          >
                            Editar
                          </Button>
                          <DeleteService service={service} />
                        </Group>
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          )
        )}
        <Group p="lg" justify="space-between">
          {list.data && <Updated at={list.dataUpdatedAt} fetching={list.isFetching} />}
          <Group>
            <Text size="sm">
              Página {page} · {total ?? '—'} serviços no filtro
            </Text>
            <Button
              size="xs"
              variant="default"
              disabled={page === 1}
              onClick={() => updateParams('page', String(page - 1))}
            >
              Anterior
            </Button>
            <Button
              size="xs"
              variant="default"
              disabled={total == null || page >= maxPage || page * limit >= total}
              onClick={() => updateParams('page', String(page + 1))}
            >
              Próxima
            </Button>
            {page > 1 && list.data && services.length === 0 && (
              <Button size="xs" onClick={() => updateParams('page', '1')}>
                Primeira página
              </Button>
            )}
          </Group>
        </Group>
      </Paper>
      <Text size="xs" c="dimmed">
        O estado representa o último resultado persistido, não uma verificação em tempo real.
      </Text>
    </Stack>
  );
}
