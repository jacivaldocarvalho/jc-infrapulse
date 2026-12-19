import { describe, expect, it } from 'vitest';
import { checkFilterInput, parseCheckFilters } from './check-filters';

describe('check history filter validation', () => {
  it('combines URL filters and preserves zero and fractional bounds', () => {
    const parsed = parseCheckFilters(
      checkFilterInput(
        new URLSearchParams(
          'status=UP&http_status_code=200&min_latency_ms=0&max_latency_ms=12.5&incidentPage=2',
        ),
      ),
    );
    expect(parsed.filters).toEqual({
      status: 'UP',
      http_status_code: 200,
      min_latency_ms: 0,
      max_latency_ms: 12.5,
    });
  });

  it.each([
    'status=bad',
    'http_status_code=99',
    'http_status_code=200.5',
    'max_latency_ms=-1',
    'max_latency_ms=Infinity',
    'min_latency_ms=10&max_latency_ms=9',
  ])('rejects %s', (query) => {
    expect(parseCheckFilters(checkFilterInput(new URLSearchParams(query))).error).toBeDefined();
  });
});
