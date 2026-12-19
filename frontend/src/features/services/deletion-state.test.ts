import { describe, expect, it } from 'vitest';
import { createQueryClient } from '../../app/query-client';
import { overviewWithService, service } from '../../test/server';
import { deletionState, removeDeletedItems, serviceRead } from './deletion-state';

describe('deletion cache invariants', () => {
  it('filters late responses and scopes guards to their QueryClient', async () => {
    const client = createQueryClient();
    const otherClient = createQueryClient();
    const state = deletionState(client);
    state.begin(service.id);
    let calls = 0;
    await expect(
      serviceRead(client, service.id, async () => {
        calls++;
      }),
    ).rejects.toBeDefined();
    expect(calls).toBe(0);
    state.complete(service.id);
    state.finish(service.id);
    expect(removeDeletedItems(client, overviewWithService(true))).toEqual({
      ...overviewWithService(false),
      total: null,
      inventory: null,
    });
    await serviceRead(otherClient, service.id, async () => {
      calls++;
    });
    await serviceRead(
      client,
      service.id,
      async () => {
        calls++;
      },
      true,
    );
    expect(calls).toBe(2);
    client.clear();
    otherClient.clear();
  });
});
