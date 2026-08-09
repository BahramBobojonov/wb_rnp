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
            (status, source_counts, error, run_id),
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
        self.connection.executemany(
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
        self.connection.executemany(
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
        self.connection.executemany(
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
            self.connection.executemany(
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

    def _insert_snapshots(self, sql: str, values: list[tuple]) -> None:
        if values:
            self.connection.executemany(sql, values)
