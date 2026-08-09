from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb


class Repository:
    def __init__(self, connection):
        self.connection = connection

    def begin_run(self, scheduled_hour: datetime) -> UUID:
        run_id = uuid4()
        self.connection.execute(
            """
            INSERT INTO ops.pipeline_runs (run_id, scheduled_hour, status)
            VALUES (%s, %s, 'running')
            """,
            (run_id, scheduled_hour),
        )
        return run_id

    def finish_run(self, run_id: UUID, status: str, source_counts: dict, error: str | None = None) -> None:
        self.connection.execute(
            """
            UPDATE ops.pipeline_runs
               SET finished_at = now(), status = %s, source_counts = %s, error = %s
             WHERE run_id = %s
            """,
            (status, Jsonb(source_counts), error, run_id),
        )

    def get_watermark(self, owner_id: str, source_name: str) -> datetime | None:
        row = self.connection.execute(
            """
            SELECT watermark_at FROM ops.source_watermarks
             WHERE owner_id = %s AND source_name = %s
            """,
            (owner_id, source_name),
        ).fetchone()
        return row[0] if row else None

    def set_watermark(self, owner_id: str, source_name: str, value: datetime) -> None:
        self.connection.execute(
            """
            INSERT INTO ops.source_watermarks (owner_id, source_name, watermark_at, updated_at)
            VALUES (%s, %s, %s, now())
            ON CONFLICT (owner_id, source_name) DO UPDATE
              SET watermark_at = excluded.watermark_at, updated_at = excluded.updated_at
            """,
            (owner_id, source_name, value),
        )

    def upsert_orders(self, records, observed_at: datetime) -> set:
        if not records:
            return set()
        current_values = [
            (
                row.owner_id, row.srid, row.nm_id, row.chrt_id, row.created_at, row.updated_at,
                row.status, row.cancel_type, row.seller_price, row.warehouse_name,
                row.warehouse_region, row.is_mp, row.destination_city,
                row.destination_district, row.is_b2b, observed_at, observed_at, Jsonb(row.raw_payload),
            )
            for row in records
        ]
        self._executemany(
            """
            INSERT INTO raw.order_feed_current (
                owner_id, srid, nm_id, chrt_id, created_at, updated_at, status,
                cancel_type, seller_price, warehouse_name, warehouse_region, is_mp,
                destination_city, destination_district, is_b2b, first_seen_at,
                last_seen_at, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (owner_id, srid) DO UPDATE SET
                nm_id = excluded.nm_id, chrt_id = excluded.chrt_id,
                updated_at = excluded.updated_at, status = excluded.status,
                cancel_type = excluded.cancel_type, seller_price = excluded.seller_price,
                last_seen_at = excluded.last_seen_at, raw_payload = excluded.raw_payload
            """,
            current_values,
        )
        self._executemany(
            """
            INSERT INTO raw.order_feed_status_history (
                owner_id, srid, nm_id, status, updated_at, first_seen_at, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (owner_id, srid, status, updated_at) DO NOTHING
            """,
            [
                (row.owner_id, row.srid, row.nm_id, row.status, row.updated_at, observed_at, Jsonb(row.raw_payload))
                for row in records
            ],
        )
        self._executemany(
            """
            INSERT INTO core.dim_product (owner_id, nm_id)
            VALUES (%s, %s) ON CONFLICT (owner_id, nm_id) DO NOTHING
            """,
            [(row.owner_id, row.nm_id) for row in records],
        )
        return {value for row in records for value in (row.created_at.date(), row.updated_at.date())}

    def insert_funnel_snapshots(self, records) -> None:
        self._insert_snapshots(
            """
            INSERT INTO raw.funnel_sku_day_snapshot (
                owner_id, nm_id, business_date, observed_at, open_count, cart_count,
                order_count, order_sum, buyout_count, buyout_sum, currency, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            [
                (r.owner_id, r.nm_id, r.business_date, r.observed_at, r.open_count, r.cart_count,
                 r.order_count, r.order_sum, r.buyout_count, r.buyout_sum, r.currency, Jsonb(r.raw_payload))
                for r in records
            ],
        )

    def insert_ad_snapshots(self, records) -> None:
        self._insert_snapshots(
            """
            INSERT INTO raw.ads_sku_day_snapshot (
                owner_id, advert_id, nm_id, business_date, observed_at, views, clicks,
                carts, orders, spend, attributed_revenue, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            [
                (r.owner_id, r.advert_id, r.nm_id, r.business_date, r.observed_at, r.views,
                 r.clicks, r.carts, r.orders, r.spend, r.attributed_revenue, Jsonb(r.raw_payload))
                for r in records
            ],
        )

    def insert_price_snapshots(self, records) -> None:
        self._insert_snapshots(
            """
            INSERT INTO raw.official_price_snapshot (
                owner_id, nm_id, size_id, observed_at, basic_price, discounted_price,
                club_discounted_price, seller_discount, club_discount, currency,
                tech_size_name, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            [
                (r.owner_id, r.nm_id, r.size_id, r.observed_at, r.basic_price,
                 r.discounted_price, r.club_discounted_price, r.seller_discount,
                 r.club_discount, r.currency, r.tech_size_name, Jsonb(r.raw_payload))
                for r in records
            ],
        )
        if records:
            self._executemany(
                """
                INSERT INTO core.dim_product (owner_id, nm_id)
                VALUES (%s, %s) ON CONFLICT (owner_id, nm_id) DO NOTHING
                """,
                [(row.owner_id, row.nm_id) for row in records],
            )

    def list_product_ids(self, owner_id: str) -> list[int]:
        rows = self.connection.execute(
            "SELECT nm_id FROM core.dim_product WHERE owner_id = %s ORDER BY nm_id", (owner_id,)
        ).fetchall()
        return [int(row[0]) for row in rows]

    def list_unpublished_order_hours(self) -> set[tuple[str, datetime]]:
        rows = self.connection.execute(
            """
            WITH source_hours AS (
                SELECT owner_id,
                       date_trunc('hour', created_at AT TIME ZONE 'Asia/Yekaterinburg')
                           AT TIME ZONE 'Asia/Yekaterinburg' AS hour_start_local
                  FROM raw.order_feed_current
                UNION
                SELECT owner_id,
                       date_trunc('hour', updated_at AT TIME ZONE 'Asia/Yekaterinburg')
                           AT TIME ZONE 'Asia/Yekaterinburg' AS hour_start_local
                  FROM raw.order_feed_status_history
            )
            SELECT s.owner_id, s.hour_start_local
              FROM source_hours s
             WHERE NOT EXISTS (
                 SELECT 1 FROM mart.rnp_sku_hour m
                  WHERE m.owner_id = s.owner_id
                    AND m.hour_start_local = s.hour_start_local
             )
            """
        ).fetchall()
        return {(str(owner_id), hour_start) for owner_id, hour_start in rows}

    def _insert_snapshots(self, sql: str, values: list[tuple]) -> None:
        if values:
            self._executemany(sql, values)

    def _executemany(self, sql: str, values) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(sql, values)

    def refresh_derived_stage(self, owner_id: str, observed_at: datetime) -> None:
        self.connection.execute(
            """
            INSERT INTO stage.funnel_sku_hour_delta (
                hour_start_local, owner_id, nm_id, open_count_delta, cart_count_delta,
                observed_at, revision_flag
            )
            SELECT date_trunc('hour', cur.observed_at AT TIME ZONE 'Asia/Yekaterinburg')
                       AT TIME ZONE 'Asia/Yekaterinburg', cur.owner_id, cur.nm_id,
                   cur.open_count - prev.open_count, cur.cart_count - prev.cart_count,
                   cur.observed_at,
                   (cur.open_count - prev.open_count < 0 OR cur.cart_count - prev.cart_count < 0)
              FROM raw.funnel_sku_day_snapshot cur
              LEFT JOIN LATERAL (
                  SELECT p.open_count, p.cart_count
                    FROM raw.funnel_sku_day_snapshot p
                   WHERE p.owner_id = cur.owner_id AND p.nm_id = cur.nm_id
                     AND p.business_date = cur.business_date
                     AND p.observed_at < date_trunc('hour', cur.observed_at AT TIME ZONE 'Asia/Yekaterinburg')
                           AT TIME ZONE 'Asia/Yekaterinburg'
                   ORDER BY p.observed_at DESC LIMIT 1
              ) prev ON true
             WHERE cur.owner_id = %s AND cur.observed_at = %s AND prev.open_count IS NOT NULL
            ON CONFLICT (hour_start_local, owner_id, nm_id) DO UPDATE SET
              open_count_delta = excluded.open_count_delta,
              cart_count_delta = excluded.cart_count_delta,
              observed_at = excluded.observed_at, revision_flag = excluded.revision_flag
            """,
            (owner_id, observed_at),
        )
        self.connection.execute(
            """
            WITH snapshots AS (
                SELECT owner_id, nm_id, business_date, observed_at,
                       sum(views) AS views, sum(clicks) AS clicks, sum(carts) AS carts,
                       sum(orders) AS orders, sum(spend) AS spend,
                       sum(attributed_revenue) AS attributed_revenue
                  FROM raw.ads_sku_day_snapshot
                 WHERE owner_id = %s
                 GROUP BY 1, 2, 3, 4
            ), current_snapshot AS (
                SELECT * FROM snapshots WHERE observed_at = %s
            ), paired AS (
                SELECT c.*, p.views AS prev_views, p.clicks AS prev_clicks,
                       p.carts AS prev_carts, p.orders AS prev_orders,
                       p.spend AS prev_spend, p.attributed_revenue AS prev_revenue
                  FROM current_snapshot c
                  LEFT JOIN LATERAL (
                      SELECT p.* FROM snapshots p
                       WHERE p.owner_id=c.owner_id AND p.nm_id=c.nm_id
                         AND p.business_date=c.business_date
                         AND p.observed_at < date_trunc('hour', c.observed_at AT TIME ZONE 'Asia/Yekaterinburg')
                               AT TIME ZONE 'Asia/Yekaterinburg'
                       ORDER BY p.observed_at DESC LIMIT 1
                  ) p ON true
            )
            INSERT INTO stage.ads_sku_hour_delta (
                hour_start_local, owner_id, nm_id, views_delta, clicks_delta, carts_delta,
                orders_delta, spend_delta, attributed_revenue_delta, observed_at, revision_flag
            )
            SELECT date_trunc('hour', observed_at AT TIME ZONE 'Asia/Yekaterinburg')
                       AT TIME ZONE 'Asia/Yekaterinburg', owner_id, nm_id,
                   views-prev_views, clicks-prev_clicks, carts-prev_carts, orders-prev_orders,
                   spend-prev_spend, attributed_revenue-prev_revenue, observed_at,
                   (views-prev_views < 0 OR clicks-prev_clicks < 0 OR carts-prev_carts < 0
                    OR orders-prev_orders < 0 OR spend-prev_spend < 0
                    OR attributed_revenue-prev_revenue < 0)
              FROM paired WHERE prev_views IS NOT NULL
            ON CONFLICT (hour_start_local, owner_id, nm_id) DO UPDATE SET
              views_delta=excluded.views_delta, clicks_delta=excluded.clicks_delta,
              carts_delta=excluded.carts_delta, orders_delta=excluded.orders_delta,
              spend_delta=excluded.spend_delta,
              attributed_revenue_delta=excluded.attributed_revenue_delta,
              observed_at=excluded.observed_at, revision_flag=excluded.revision_flag
            """,
            (owner_id, observed_at),
        )
        self.connection.execute(
            """
            WITH expected AS (
                SELECT batch_id, count(DISTINCT (query, dest_label)) AS queries_expected
                  FROM serp.query_totals GROUP BY batch_id
            ), product_prices AS (
                SELECT batch_id, nm_id, min(price_rub) AS price_rub
                  FROM serp.products WHERE price_rub IS NOT NULL GROUP BY batch_id, nm_id
            ), market AS (
                SELECT batch_id, avg(price_rub) AS market_avg_price,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY price_rub) AS market_median_price
                  FROM product_prices GROUP BY batch_id
            ), product AS (
                SELECT p.batch_id, p.nm_id,
                       coalesce(max(p.page_fetched_at), max(b.batch_started_at_utc), max(b.created_at)) AS observed_at,
                       avg(p.global_position) AS avg_position,
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY p.global_position) AS median_position,
                       min(p.global_position) AS best_position, max(p.global_position) AS worst_position,
                       (array_agg(p.global_position ORDER BY p.page_fetched_at DESC))[1] AS latest_position,
                       avg((p.global_position <= 10)::int) AS top10_share,
                       avg((p.global_position <= 20)::int) AS top20_share,
                       avg((p.global_position <= 50)::int) AS top50_share,
                       avg((p.global_position <= 100)::int) AS top100_share,
                       avg(p.is_advert::int) AS advert_share, min(p.price_rub) AS public_price,
                       count(DISTINCT p.query) AS query_count
                  FROM serp.products p JOIN serp.batches b USING (batch_id)
                 WHERE b.status = 'complete'
                   AND NOT EXISTS (SELECT 1 FROM stage.serp_sku_snapshot s
                                    WHERE s.batch_id=p.batch_id AND s.nm_id=p.nm_id)
                 GROUP BY p.batch_id, p.nm_id
            )
            INSERT INTO stage.serp_sku_snapshot (
                batch_id, observed_at, nm_id, avg_position, median_position,
                best_position, worst_position, latest_position, top10_share, top20_share,
                top50_share, top100_share, advert_share, public_price,
                market_avg_price, market_median_price, query_count, queries_expected
            )
            SELECT p.batch_id, p.observed_at, p.nm_id, p.avg_position, p.median_position,
                   p.best_position, p.worst_position, p.latest_position, p.top10_share,
                   p.top20_share, p.top50_share, p.top100_share, p.advert_share,
                   p.public_price, m.market_avg_price, m.market_median_price, p.query_count,
                   e.queries_expected
              FROM product p JOIN market m USING (batch_id) JOIN expected e USING (batch_id)
            ON CONFLICT (batch_id, nm_id) DO NOTHING
            """
        )

    def record_quality_issue(
        self, *, run_id, owner_id, source_name: str, severity: str,
        issue_code: str, details: dict, hour_start_local=None,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO ops.data_quality (
                run_id, owner_id, source_name, severity, issue_code,
                details, hour_start_local
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (run_id, owner_id, source_name, severity, issue_code, Jsonb(details), hour_start_local),
        )
