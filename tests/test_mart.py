from datetime import datetime, timezone

from wb_rnp.mart import DAILY_VIEW_SQL, REBUILD_SQL, RECONCILE_SQL, MartBuilder


def compact(value):
    return " ".join(value.lower().split())


def test_rebuild_preaggregates_sources_before_joining_serp():
    sql = compact(REBUILD_SQL)

    assert "with spine as" in sql
    assert "orders_created as" in sql
    assert "ads_latest as" in sql
    assert "stage.serp_sku_snapshot" in sql
    assert "raw.order_feed_current join serp.products" not in sql
    assert "on conflict (hour_start_local, owner_id, nm_id) do update" in sql
    assert "buyouts_by_order_qty" in sql
    assert "buyouts_by_status_qty" in sql
    assert "avg_hours_to_buyout" in sql
    assert "min(updated_at) filter (where status = 'buyout')" in sql
    assert "ops.source_watermarks" in sql
    assert "serp_batches_observed" in sql
    assert "serp_query_visibility_rate" in sql
    assert "serp_position_volatility" in sql
    assert "serp_price_volatility" in sql
    assert "coalesce( (fd.open_count_delta - ad.clicks_delta < 0)" in sql
    assert "coalesce( wo.watermark_at is not null" in sql


def test_daily_view_sums_flows_and_takes_last_snapshots():
    sql = compact(DAILY_VIEW_SQL)

    assert "sum(orders_qty)" in sql
    assert "sum(ad_spend_delta)" in sql
    assert "array_agg(public_serp_price order by hour_start_local desc)" in sql
    assert "array_agg(serp_avg_position order by hour_start_local desc)" in sql
    assert "sum(public_serp_price)" not in sql
    assert "sum(serp_avg_position)" not in sql


def test_reconciliation_compares_distinct_orders_and_revenue():
    sql = compact(RECONCILE_SQL)

    assert "count(distinct srid)" in sql
    assert "sum(seller_price)" in sql
    assert "sum(orders_qty)" in sql
    assert "sum(ordered_revenue)" in sql


def test_rebuild_bulk_loads_affected_hours_through_cursor():
    class Cursor:
        def __init__(self):
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def executemany(self, sql, values):
            self.calls.append((sql, list(values)))

    class Connection:
        def __init__(self):
            self.cursor_value = Cursor()
            self.executed = []

        def cursor(self):
            return self.cursor_value

        def execute(self, sql):
            self.executed.append(sql)

    connection = Connection()
    hour = datetime(2026, 8, 10, 18, tzinfo=timezone.utc)

    result = MartBuilder().rebuild_hours(connection, {("main", hour)})

    assert result.affected_hours == 1
    assert connection.cursor_value.calls[0][1] == [("main", hour)]
