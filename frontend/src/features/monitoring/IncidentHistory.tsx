import { Alert, Badge, Button, Group, Paper, Stack, Table, Text, Title } from '@mantine/core';
import type { Window } from '../../shared/api/client';
import { ApiError } from '../../shared/api/errors';
import { dateTime, formatDuration, number } from '../../shared/lib/presentation';
import { Empty, ErrorNotice, Loading, Updated } from '../../shared/ui/Feedback';
import { INCIDENT_LAST_PAGE, INCIDENT_PAGE_SIZE, useIncidents } from './queries';

export function IncidentHistory({
  id,
  window,
  page,
  onPageChange,
}: {
  id: string;
  window: Window;
  page: number;
  onPageChange: (page: number) => void;
}) {
  const incidents = useIncidents(id, window, page);
  const data = incidents.data;
  const invalidPeriod = incidents.error instanceof ApiError && incidents.error.status === 422;
  return (
    <Paper withBorder component="section" aria-labelledby="incident-history-title">
      <Stack p="lg" gap="xs">
        <Title id="incident-history-title" order={2} size="h4">
          Incidentes observados
        </Title>
        <Text size="sm" c="dimmed">
          Falhas consecutivas da sonda até o primeiro UP. Aberto no período significa que nenhum UP
          foi registrado até o fim do recorte.
        </Text>
        <Text size="sm" c="dimmed">
          A duração vai da primeira falha visível à recuperação ou à última falha registrada.
          Lacunas podem ocorrer durante pausas ou por falta de checks. A duração entre amostras não
          prova indisponibilidade contínua nem identifica falhas da plataforma.
        </Text>
        <Text size="xs" c="dimmed">
          Mais recentes primeiro · horários locais
        </Text>
        {incidents.isError &&
          (invalidPeriod ? (
            <Alert role="alert" color="red" title="Período indisponível para incidentes">
              Se o período exceder 100.000 checks, reduza a janela no filtro acima.
              {data && ' Exibindo dados desatualizados.'}
            </Alert>
          ) : (
            <ErrorNotice
              error={incidents.error}
              stale={!!data}
              retry={() => {
                void incidents.refetch();
              }}
            />
          ))}
      </Stack>
      {incidents.isPending && <Loading label="Carregando incidentes do período…" />}
      {data && data.items.length === 0 && (
        <Empty
          title={
            data.total === 0
              ? 'Nenhum incidente observado no período'
              : 'Nenhum incidente nesta página'
          }
          description={
            data.total === 0
              ? 'A janela pode conter somente checks UP ou nenhum check.'
              : 'Volte à primeira página ou ajuste o período.'
          }
        />
      )}
      {!!data?.items.length && (
        <Table.ScrollContainer
          minWidth={1040}
          type="native"
          tabIndex={0}
          role="region"
          aria-label="Tabela de incidentes observados"
        >
          <Table verticalSpacing="sm" horizontalSpacing="lg">
            <Table.Thead>
              <Table.Tr>
                <Table.Th scope="col">Situação</Table.Th>
                <Table.Th scope="col">Primeira falha visível</Table.Th>
                <Table.Th scope="col">Última falha</Table.Th>
                <Table.Th scope="col">Recuperação</Table.Th>
                <Table.Th scope="col">Duração observada</Table.Th>
                <Table.Th scope="col">Falhas</Table.Th>
                <Table.Th scope="col">Maior lacuna</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {data.items.map((incident) => (
                <Table.Tr key={incident.first_failure_id}>
                  <Table.Td>
                    <Badge
                      color="teal"
                      miw="max-content"
                      variant={incident.is_open ? 'default' : 'filled'}
                    >
                      {incident.is_open ? 'Aberto no período' : 'Resolvido'}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    {dateTime(incident.first_failed_at)}
                    {incident.start_truncated && (
                      <Text size="xs" c="dimmed">
                        Início truncado
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>{dateTime(incident.last_failed_at)}</Table.Td>
                  <Table.Td>{dateTime(incident.recovered_at)}</Table.Td>
                  <Table.Td>{formatDuration(incident.observed_duration_seconds * 1000)}</Table.Td>
                  <Table.Td>{number(incident.failure_count)}</Table.Td>
                  <Table.Td>
                    {formatDuration(
                      incident.max_gap_seconds == null ? null : incident.max_gap_seconds * 1000,
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      )}
      {data && (
        <Stack p="lg" gap="xs">
          <Group justify="space-between">
            <Updated at={incidents.dataUpdatedAt} fetching={incidents.isFetching} />
            <Group component="nav" aria-label="Paginação de incidentes">
              <Text size="sm" role="status">
                Página {page} · {data.total} incidentes
              </Text>
              <Button
                variant="default"
                size="xs"
                disabled={page === 1}
                onClick={() => onPageChange(page - 1)}
              >
                Anterior
              </Button>
              <Button
                variant="default"
                size="xs"
                disabled={page >= INCIDENT_LAST_PAGE || page * INCIDENT_PAGE_SIZE >= data.total}
                onClick={() => onPageChange(page + 1)}
              >
                Próxima
              </Button>
              {page > 1 && data.items.length === 0 && (
                <Button size="xs" onClick={() => onPageChange(1)}>
                  Primeira página
                </Button>
              )}
            </Group>
          </Group>
          {data.total > INCIDENT_LAST_PAGE * INCIDENT_PAGE_SIZE && (
            <Text size="xs" c="dimmed">
              Reduza o período para consultar além do limite de paginação.
            </Text>
          )}
        </Stack>
      )}
    </Paper>
  );
}
