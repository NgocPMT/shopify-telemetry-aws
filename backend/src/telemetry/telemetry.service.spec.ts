import type { ConfigService } from '@nestjs/config';
import type { Cache } from 'cache-manager';
import {
  DummyDriver,
  Kysely,
  PostgresAdapter,
  PostgresIntrospector,
  PostgresQueryCompiler,
} from 'kysely';
import { describe, expect, it, vi } from 'vitest';
import type { DatabaseService } from '../database/database.service.js';
import type { DB } from '../database/db.types.js';
import { TelemetryService } from './telemetry.service.js';

function createMemoryCacheMock(): Cache & {
  store: Map<string, unknown>;
  get: ReturnType<typeof vi.fn>;
  set: ReturnType<typeof vi.fn>;
} {
  const store = new Map<string, unknown>();
  return {
    store,
    get: vi.fn(async (key: string) => store.get(key)),
    set: vi.fn(async (key: string, value: unknown) => {
      store.set(key, value);
      return value;
    }),
  } as unknown as Cache & {
    store: Map<string, unknown>;
    get: ReturnType<typeof vi.fn>;
    set: ReturnType<typeof vi.fn>;
  };
}

function createConfigService(ttlMs = 30000): ConfigService {
  return {
    get: vi.fn((key: string, fallback?: unknown) =>
      key === 'TELEMETRY_CACHE_TTL_MS' ? ttlMs : fallback,
    ),
  } as unknown as ConfigService;
}

describe('TelemetryService caching', () => {
  it('returns cached value on hit without re-invoking loader', async () => {
    const cache = createMemoryCacheMock();
    const service = new TelemetryService(
      {} as DatabaseService,
      cache,
      createConfigService(30000),
    );
    const loader = vi.fn().mockResolvedValue({ count: 42 });

    const first = await service.getOrSet('telemetry:test', loader);
    const second = await service.getOrSet('telemetry:test', loader);

    expect(first).toEqual({ count: 42 });
    expect(second).toEqual({ count: 42 });
    expect(loader).toHaveBeenCalledTimes(1);
    expect(cache.set).toHaveBeenCalledWith(
      'telemetry:test',
      { count: 42 },
      30000,
    );
  });

  it('deduplicates concurrent cache misses for the same key', async () => {
    const cache = createMemoryCacheMock();
    const service = new TelemetryService(
      {} as DatabaseService,
      cache,
      createConfigService(30000),
    );

    let resolveLoader!: (value: { ok: boolean }) => void;
    const loader = vi.fn(
      () =>
        new Promise<{ ok: boolean }>((resolve) => {
          resolveLoader = resolve;
        }),
    );

    const p1 = service.getOrSet('telemetry:concurrent', loader);
    const p2 = service.getOrSet('telemetry:concurrent', loader);

    await vi.waitFor(() => expect(loader).toHaveBeenCalledTimes(1));
    resolveLoader({ ok: true });

    const [r1, r2] = await Promise.all([p1, p2]);
    expect(r1).toEqual({ ok: true });
    expect(r2).toEqual({ ok: true });
  });

  it('clears in-flight entry on loader error so subsequent calls retry', async () => {
    const cache = createMemoryCacheMock();
    const service = new TelemetryService(
      {} as DatabaseService,
      cache,
      createConfigService(30000),
    );
    const loader = vi
      .fn()
      .mockRejectedValueOnce(new Error('DB transient error'))
      .mockResolvedValueOnce({ recovered: true });

    await expect(service.getOrSet('telemetry:retry', loader)).rejects.toThrow(
      'DB transient error',
    );
    await expect(service.getOrSet('telemetry:retry', loader)).resolves.toEqual({
      recovered: true,
    });
    expect(loader).toHaveBeenCalledTimes(2);
  });

  it('bypasses cache store when TELEMETRY_CACHE_TTL_MS is 0', async () => {
    const cache = createMemoryCacheMock();
    const service = new TelemetryService(
      {} as DatabaseService,
      cache,
      createConfigService(0),
    );
    const loader = vi
      .fn()
      .mockResolvedValueOnce({ n: 1 })
      .mockResolvedValueOnce({ n: 2 });

    await expect(
      service.getOrSet('telemetry:nocache', loader),
    ).resolves.toEqual({
      n: 1,
    });
    await expect(
      service.getOrSet('telemetry:nocache', loader),
    ).resolves.toEqual({
      n: 2,
    });
    expect(loader).toHaveBeenCalledTimes(2);
    expect(cache.get).not.toHaveBeenCalled();
    expect(cache.set).not.toHaveBeenCalled();
  });
});

describe('TelemetryService status normalization queries', () => {
  function createCapturingDatabase(
    rowsQueue: Array<Record<string, unknown>[]>,
  ) {
    const executedSql: string[] = [];
    const driver = new DummyDriver();
    vi.spyOn(driver, 'acquireConnection').mockImplementation(async () => ({
      executeQuery: async (compiled: { sql: string }) => {
        executedSql.push(compiled.sql);
        return { rows: (rowsQueue.shift() ?? []) as never[] };
      },
      streamQuery: async function* () {},
    }));

    const db = new Kysely<DB>({
      dialect: {
        createAdapter: () => new PostgresAdapter(),
        createDriver: () => driver,
        createIntrospector: (kysely) => new PostgresIntrospector(kysely),
        createQueryCompiler: () => new PostgresQueryCompiler(),
      },
    });

    return {
      database: { db } as unknown as DatabaseService,
      executedSql,
    };
  }

  it('uses UPPER(financial_status) when counting refunded orders in getSummary', async () => {
    const { database, executedSql } = createCapturingDatabase([
      [
        {
          order_count: 2,
          cancelled_order_count: 0,
          refunded_order_count: 1,
          gross_total_amount: '100.00',
          paid_amount: '100.00',
          refunded_amount: '50.00',
          net_revenue_amount: '50.00',
          currency: 'USD',
        },
      ],
      [{ low_stock_count: 0 }],
      [{ queued: 0, processed: 2, failed: 0 }],
    ]);

    const service = new TelemetryService(
      database,
      createMemoryCacheMock(),
      createConfigService(0),
    );

    await service.getSummary({ days: 30, includeTest: true });

    expect(executedSql[0]).toContain("UPPER(financial_status) = 'REFUNDED'");
  });

  it('uses UPPER(financial_status) when filtering orders in getOrders', async () => {
    const { database, executedSql } = createCapturingDatabase([
      [{ total: 1 }],
      [],
    ]);

    const service = new TelemetryService(
      database,
      createMemoryCacheMock(),
      createConfigService(0),
    );

    await service.getOrders({
      limit: 25,
      offset: 0,
      financialStatus: 'PAID',
      includeTest: true,
    });

    expect(executedSql[0]).toContain('UPPER(financial_status) =');
    expect(executedSql[1]).toContain('UPPER(financial_status) =');
  });
});
