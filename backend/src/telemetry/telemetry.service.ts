import { CACHE_MANAGER } from '@nestjs/cache-manager';
import { Inject, Injectable } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import type { Cache } from 'cache-manager';
import { sql } from 'kysely';
import { DatabaseService } from '../database/database.service.js';
import type {
  DailyRevenueResponseDto,
  LowStockResponseDto,
  PipelineHealthResponseDto,
  TelemetryOrdersResponseDto,
  TelemetrySummaryDto,
} from './telemetry.dto.js';
import type {
  LowStockQuery,
  OrdersTelemetryQuery,
  PipelineQuery,
  TelemetryWindowQuery,
} from './telemetry.query.js';

const DEFAULT_CACHE_TTL_MS = 30000;

interface OrderSummaryRow {
  order_count: number;
  cancelled_order_count: number;
  refunded_order_count: number;
  gross_total_amount: string;
  paid_amount: string;
  refunded_amount: string;
  net_revenue_amount: string;
  currency: string | null;
}

interface LowStockCountRow {
  low_stock_count: number;
}

interface WebhookCountsRow {
  queued: number;
  processed: number;
  failed: number;
}

interface DailyRevenueRow {
  date: string;
  order_count: number;
  gross_total_amount: string;
  paid_amount: string;
  refunded_amount: string;
  net_revenue_amount: string;
  currency: string | null;
}

interface OrderFeedCountRow {
  total: number;
}

interface OrderFeedRow {
  shopify_order_id: string;
  order_name: string;
  currency: string;
  gross_total_amount: string;
  current_total_amount: string;
  paid_amount: string;
  refunded_amount: string;
  net_revenue_amount: string;
  financial_status: string;
  fulfillment_status: string | null;
  cancelled_at: Date | null;
  is_test: boolean;
  shopify_created_at: Date;
  shopify_updated_at: Date;
}

interface LowStockItemRow {
  shopify_inventory_item_id: string;
  shopify_location_id: string;
  location_name: string | null;
  sku: string | null;
  product_title: string | null;
  variant_title: string | null;
  available: number;
  low_stock_threshold: number;
  tracked: boolean;
  shopify_updated_at: Date | null;
}

interface FailedWebhookRow {
  id: string;
  webhook_id: string;
  topic: string;
  error_message: string | null;
  received_at: Date;
  triggered_at: Date | null;
}

interface ReconciliationReportRow {
  id: string;
  report_date: string;
  orders_checked: number;
  orders_backfilled: number;
  gross_total_amount: string;
  net_revenue_amount: string;
  s3_report_key: string | null;
  status: string;
  created_at: Date;
}

/** Serves cached telemetry aggregations backed by PostgreSQL. */
@Injectable()
export class TelemetryService {
  private readonly inflight = new Map<string, Promise<unknown>>();
  private readonly ttlMs: number;

  constructor(
    private readonly database: DatabaseService,
    @Inject(CACHE_MANAGER) private readonly cacheManager: Cache,
    configService: ConfigService,
  ) {
    this.ttlMs = configService.get<number>(
      'TELEMETRY_CACHE_TTL_MS',
      DEFAULT_CACHE_TTL_MS,
    );
  }

  /** Returns a cached entry or runs loader once across concurrent callers. */
  async getOrSet<T>(key: string, loader: () => Promise<T>): Promise<T> {
    if (this.ttlMs <= 0) {
      return loader();
    }

    const cached = await this.cacheManager.get<T>(key);
    if (cached !== undefined) {
      return cached;
    }

    const existing = this.inflight.get(key) as Promise<T> | undefined;
    if (existing) {
      return existing;
    }

    const promise = (async () => {
      try {
        const value = await loader();
        await this.cacheManager.set(key, value, this.ttlMs);
        return value;
      } finally {
        this.inflight.delete(key);
      }
    })();

    this.inflight.set(key, promise);
    return promise;
  }

  /** Returns cached KPI totals for the requested day window. */
  async getSummary(query: TelemetryWindowQuery): Promise<TelemetrySummaryDto> {
    const cacheKey = `telemetry:summary:days=${query.days}:includeTest=${query.includeTest}`;

    return this.getOrSet(cacheKey, async () => {
      const windowStart = this.utcWindowStartExpr(query.days);
      const testFilter = query.includeTest ? sql`` : sql`AND is_test = false`;

      const [orderResult, lowStockResult, webhookResult] = await Promise.all([
        sql<OrderSummaryRow>`
          SELECT
            COUNT(*)::int AS order_count,
            COUNT(*) FILTER (WHERE cancelled_at IS NOT NULL)::int AS cancelled_order_count,
            COUNT(*) FILTER (WHERE UPPER(financial_status) = 'REFUNDED')::int AS refunded_order_count,
            COALESCE(SUM(gross_total_amount), 0)::numeric(12,2)::text AS gross_total_amount,
            COALESCE(SUM(paid_amount), 0)::numeric(12,2)::text AS paid_amount,
            COALESCE(SUM(refunded_amount), 0)::numeric(12,2)::text AS refunded_amount,
            COALESCE(SUM(net_revenue_amount), 0)::numeric(12,2)::text AS net_revenue_amount,
            MAX(currency) AS currency
          FROM orders
          WHERE shopify_created_at >= ${windowStart}
          ${testFilter}
        `.execute(this.database.db),
        sql<LowStockCountRow>`
          SELECT COUNT(*)::int AS low_stock_count
          FROM inventory_levels il
          INNER JOIN inventory_items ii
            ON ii.shopify_inventory_item_id = il.shopify_inventory_item_id
          WHERE ii.tracked = true
            AND il.available <= il.low_stock_threshold
        `.execute(this.database.db),
        sql<WebhookCountsRow>`
          SELECT
            COUNT(*) FILTER (WHERE status = 'queued')::int AS queued,
            COUNT(*) FILTER (WHERE status = 'processed')::int AS processed,
            COUNT(*) FILTER (WHERE status = 'failed')::int AS failed
          FROM webhook_events
        `.execute(this.database.db),
      ]);

      const orders = orderResult.rows[0];
      const lowStock = lowStockResult.rows[0];
      const webhooks = webhookResult.rows[0];

      return {
        days: query.days,
        includeTest: query.includeTest,
        currency: orders?.currency ?? null,
        orderCount: orders?.order_count ?? 0,
        cancelledOrderCount: orders?.cancelled_order_count ?? 0,
        refundedOrderCount: orders?.refunded_order_count ?? 0,
        grossTotalAmount: orders?.gross_total_amount ?? '0.00',
        paidAmount: orders?.paid_amount ?? '0.00',
        refundedAmount: orders?.refunded_amount ?? '0.00',
        netRevenueAmount: orders?.net_revenue_amount ?? '0.00',
        lowStockCount: lowStock?.low_stock_count ?? 0,
        webhookCounts: {
          queued: webhooks?.queued ?? 0,
          processed: webhooks?.processed ?? 0,
          failed: webhooks?.failed ?? 0,
        },
      };
    });
  }

  /** Returns zero-filled UTC daily revenue buckets for the requested day window. */
  async getDailyRevenue(
    query: TelemetryWindowQuery,
  ): Promise<DailyRevenueResponseDto> {
    const cacheKey = `telemetry:revenue:daily:days=${query.days}:includeTest=${query.includeTest}`;

    return this.getOrSet(cacheKey, async () => {
      const windowStart = this.utcWindowStartExpr(query.days);
      const testFilter = query.includeTest ? sql`` : sql`AND is_test = false`;

      const result = await sql<DailyRevenueRow>`
        WITH days AS (
          SELECT generate_series(
            date_trunc('day', timezone('UTC', now())) - (${query.days - 1} * interval '1 day'),
            date_trunc('day', timezone('UTC', now())),
            interval '1 day'
          )::date AS day
        ),
        daily_orders AS (
          SELECT
            (shopify_created_at AT TIME ZONE 'UTC')::date AS day,
            COUNT(*)::int AS order_count,
            COALESCE(SUM(gross_total_amount), 0)::numeric(12,2)::text AS gross_total_amount,
            COALESCE(SUM(paid_amount), 0)::numeric(12,2)::text AS paid_amount,
            COALESCE(SUM(refunded_amount), 0)::numeric(12,2)::text AS refunded_amount,
            COALESCE(SUM(net_revenue_amount), 0)::numeric(12,2)::text AS net_revenue_amount,
            MAX(currency) AS currency
          FROM orders
          WHERE shopify_created_at >= ${windowStart}
          ${testFilter}
          GROUP BY (shopify_created_at AT TIME ZONE 'UTC')::date
        )
        SELECT
          to_char(d.day, 'YYYY-MM-DD') AS date,
          COALESCE(o.order_count, 0)::int AS order_count,
          COALESCE(o.gross_total_amount, '0.00') AS gross_total_amount,
          COALESCE(o.paid_amount, '0.00') AS paid_amount,
          COALESCE(o.refunded_amount, '0.00') AS refunded_amount,
          COALESCE(o.net_revenue_amount, '0.00') AS net_revenue_amount,
          o.currency AS currency
        FROM days d
        LEFT JOIN daily_orders o ON o.day = d.day
        ORDER BY d.day ASC
      `.execute(this.database.db);

      const currency =
        result.rows.find((row) => row.currency !== null)?.currency ?? null;

      return {
        days: query.days,
        includeTest: query.includeTest,
        currency,
        series: result.rows.map((row) => ({
          date: row.date,
          orderCount: row.order_count,
          grossTotalAmount: row.gross_total_amount,
          paidAmount: row.paid_amount,
          refundedAmount: row.refunded_amount,
          netRevenueAmount: row.net_revenue_amount,
        })),
      };
    });
  }

  /** Returns cached paginated orders ordered deterministically newest-first. */
  async getOrders(
    query: OrdersTelemetryQuery,
  ): Promise<TelemetryOrdersResponseDto> {
    const cacheKey = `telemetry:orders:limit=${query.limit}:offset=${query.offset}:financialStatus=${query.financialStatus ?? 'ALL'}:includeTest=${query.includeTest}`;

    return this.getOrSet(cacheKey, async () => {
      const testFilter = query.includeTest ? sql`` : sql`AND is_test = false`;
      const statusFilter = query.financialStatus
        ? sql`AND UPPER(financial_status) = ${query.financialStatus}`
        : sql``;

      const [countResult, rowsResult] = await Promise.all([
        sql<OrderFeedCountRow>`
          SELECT COUNT(*)::int AS total
          FROM orders
          WHERE 1 = 1
          ${testFilter}
          ${statusFilter}
        `.execute(this.database.db),
        sql<OrderFeedRow>`
          SELECT
            shopify_order_id::text AS shopify_order_id,
            order_name,
            currency,
            gross_total_amount::numeric(12,2)::text AS gross_total_amount,
            current_total_amount::numeric(12,2)::text AS current_total_amount,
            paid_amount::numeric(12,2)::text AS paid_amount,
            refunded_amount::numeric(12,2)::text AS refunded_amount,
            net_revenue_amount::numeric(12,2)::text AS net_revenue_amount,
            financial_status,
            fulfillment_status,
            cancelled_at,
            is_test,
            shopify_created_at,
            shopify_updated_at
          FROM orders
          WHERE 1 = 1
          ${testFilter}
          ${statusFilter}
          ORDER BY shopify_created_at DESC, shopify_order_id DESC
          LIMIT ${query.limit}
          OFFSET ${query.offset}
        `.execute(this.database.db),
      ]);

      return {
        limit: query.limit,
        offset: query.offset,
        financialStatus: query.financialStatus,
        includeTest: query.includeTest,
        total: countResult.rows[0]?.total ?? 0,
        items: rowsResult.rows.map((row) => ({
          shopifyOrderId: row.shopify_order_id,
          orderName: row.order_name,
          currency: row.currency,
          grossTotalAmount: row.gross_total_amount,
          currentTotalAmount: row.current_total_amount,
          paidAmount: row.paid_amount,
          refundedAmount: row.refunded_amount,
          netRevenueAmount: row.net_revenue_amount,
          financialStatus: row.financial_status,
          fulfillmentStatus: row.fulfillment_status,
          cancelledAt: row.cancelled_at ? row.cancelled_at.toISOString() : null,
          isTest: row.is_test,
          shopifyCreatedAt: row.shopify_created_at.toISOString(),
          shopifyUpdatedAt: row.shopify_updated_at.toISOString(),
        })),
      };
    });
  }

  /** Returns cached tracked inventory levels at or below threshold, lowest stock first. */
  async getLowStock(query: LowStockQuery): Promise<LowStockResponseDto> {
    const cacheKey = `telemetry:inventory:low-stock:limit=${query.limit}:offset=${query.offset}:threshold=${query.threshold ?? 'DEFAULT'}`;

    return this.getOrSet(cacheKey, async () => {
      const thresholdExpr =
        query.threshold === null
          ? sql`il.low_stock_threshold`
          : sql`${query.threshold}::int`;

      const [countResult, rowsResult] = await Promise.all([
        sql<{ total: number }>`
          SELECT COUNT(*)::int AS total
          FROM inventory_levels il
          INNER JOIN inventory_items ii
            ON ii.shopify_inventory_item_id = il.shopify_inventory_item_id
          WHERE ii.tracked = true
            AND il.available <= ${thresholdExpr}
        `.execute(this.database.db),
        sql<LowStockItemRow>`
          SELECT
            il.shopify_inventory_item_id::text AS shopify_inventory_item_id,
            il.shopify_location_id::text AS shopify_location_id,
            il.location_name,
            ii.sku,
            ii.product_title,
            ii.variant_title,
            il.available,
            il.low_stock_threshold,
            ii.tracked,
            il.shopify_updated_at
          FROM inventory_levels il
          INNER JOIN inventory_items ii
            ON ii.shopify_inventory_item_id = il.shopify_inventory_item_id
          WHERE ii.tracked = true
            AND il.available <= ${thresholdExpr}
          ORDER BY
            il.available ASC,
            il.shopify_inventory_item_id ASC,
            il.shopify_location_id ASC
          LIMIT ${query.limit}
          OFFSET ${query.offset}
        `.execute(this.database.db),
      ]);

      return {
        limit: query.limit,
        offset: query.offset,
        threshold: query.threshold,
        total: countResult.rows[0]?.total ?? 0,
        items: rowsResult.rows.map((row) => ({
          shopifyInventoryItemId: row.shopify_inventory_item_id,
          shopifyLocationId: row.shopify_location_id,
          locationName: row.location_name,
          sku: row.sku,
          productTitle: row.product_title,
          variantTitle: row.variant_title,
          available: row.available,
          lowStockThreshold: row.low_stock_threshold,
          tracked: row.tracked,
          shopifyUpdatedAt: row.shopify_updated_at
            ? row.shopify_updated_at.toISOString()
            : null,
        })),
      };
    });
  }

  /** Returns cached webhook queue/failure health and latest reconciliation report. */
  async getPipeline(query: PipelineQuery): Promise<PipelineHealthResponseDto> {
    const cacheKey = `telemetry:pipeline:failedLimit=${query.failedLimit}`;

    return this.getOrSet(cacheKey, async () => {
      const [countsResult, failuresResult, reconciliationResult] =
        await Promise.all([
          sql<WebhookCountsRow>`
            SELECT
              COUNT(*) FILTER (WHERE status = 'queued')::int AS queued,
              COUNT(*) FILTER (WHERE status = 'processed')::int AS processed,
              COUNT(*) FILTER (WHERE status = 'failed')::int AS failed
            FROM webhook_events
          `.execute(this.database.db),
          sql<FailedWebhookRow>`
            SELECT
              id::text AS id,
              webhook_id,
              topic,
              error_message,
              received_at,
              triggered_at
            FROM webhook_events
            WHERE status = 'failed'
            ORDER BY received_at DESC, id DESC
            LIMIT ${query.failedLimit}
          `.execute(this.database.db),
          sql<ReconciliationReportRow>`
            SELECT
              id::text AS id,
              to_char(report_date, 'YYYY-MM-DD') AS report_date,
              orders_checked,
              orders_backfilled,
              gross_total_amount::numeric(12,2)::text AS gross_total_amount,
              net_revenue_amount::numeric(12,2)::text AS net_revenue_amount,
              s3_report_key,
              status,
              created_at
            FROM daily_reconciliation_reports
            ORDER BY report_date DESC
            LIMIT 1
          `.execute(this.database.db),
        ]);

      const counts = countsResult.rows[0];
      const latest = reconciliationResult.rows[0];

      return {
        failedLimit: query.failedLimit,
        webhookCounts: {
          queued: counts?.queued ?? 0,
          processed: counts?.processed ?? 0,
          failed: counts?.failed ?? 0,
        },
        recentFailures: failuresResult.rows.map((row) => ({
          id: row.id,
          webhookId: row.webhook_id,
          topic: row.topic,
          errorMessage: row.error_message,
          receivedAt: row.received_at.toISOString(),
          triggeredAt: row.triggered_at ? row.triggered_at.toISOString() : null,
        })),
        latestReconciliation: latest
          ? {
              id: latest.id,
              reportDate: latest.report_date,
              ordersChecked: latest.orders_checked,
              ordersBackfilled: latest.orders_backfilled,
              grossTotalAmount: latest.gross_total_amount,
              netRevenueAmount: latest.net_revenue_amount,
              s3ReportKey: latest.s3_report_key,
              status: latest.status,
              createdAt: latest.created_at.toISOString(),
            }
          : null,
      };
    });
  }

  private utcWindowStartExpr(days: number) {
    return sql<Date>`(date_trunc('day', timezone('UTC', now())) - (${days - 1} * interval '1 day')) AT TIME ZONE 'UTC'`;
  }
}
