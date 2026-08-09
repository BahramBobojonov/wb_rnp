from pathlib import Path
from datetime import datetime
from decimal import Decimal

from wb_rnp.db import split_migration_statements
from wb_rnp.models import OrderRecord
from wb_rnp.repository import Repository


SQL_PATH = Path("src/wb_rnp/sql/001_initial.sql")


def compact_sql() -> str:
    return " ".join(SQL_PATH.read_text(encoding="utf-8").lower().split())


def test_initial_schema_defines_required_namespaces_and_keys():
    sql = compact_sql()

    for schema in ("core", "raw", "stage", "mart", "ops"):
        assert f"create schema if not exists {schema}" in sql
    assert "primary key (owner_id, srid)" in sql
    assert "primary key (hour_start_local, owner_id, nm_id)" in sql
    assert "references serp." not in sql


def test_initial_schema_contains_source_snapshots_and_quality_tables():
    sql = compact_sql()

    for table in (
        "raw.order_feed_current",
        "raw.order_feed_status_history",
        "raw.funnel_sku_day_snapshot",
        "raw.ads_sku_day_snapshot",
        "raw.official_price_snapshot",
        "mart.rnp_sku_hour",
        "ops.pipeline_runs",
        "ops.source_watermarks",
        "ops.data_quality",
    ):
        assert f"create table if not exists {table}" in sql


def test_migration_split_uses_only_explicit_breakpoints():
    sql = "CREATE TABLE a(value text);\n-- statement-breakpoint\nCREATE TABLE b(value text);"

    assert split_migration_statements(sql) == [
        "CREATE TABLE a(value text);",
        "CREATE TABLE b(value text);",
    ]


class RecordingConnection:
    def __init__(self):
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append(("execute", " ".join(sql.split()), params))
        return self

    def executemany(self, sql, params):
        self.executed.append(("executemany", " ".join(sql.split()), list(params)))
        return self

    def fetchone(self):
        return None


def order(status="created"):
    return OrderRecord(
        owner_id="main", srid="order-1", nm_id=101, chrt_id=1001,
        created_at=datetime.fromisoformat("2026-08-10T17:12:00+05:00"),
        updated_at=datetime.fromisoformat("2026-08-10T18:02:00+05:00"),
        status=status, cancel_type=None, seller_price=Decimal("1200.50"),
        warehouse_name="Коледино", warehouse_region="Центральный", is_mp=False,
        destination_city="Екатеринбург", destination_district="Уральский", is_b2b=False,
        raw_payload={"srid": "order-1", "status": status},
    )


def test_upsert_orders_records_current_and_idempotent_status_history():
    connection = RecordingConnection()
    repository = Repository(connection)
    observed_at = datetime.fromisoformat("2026-08-10T18:10:00+05:00")

    affected_dates = repository.upsert_orders([order("buyout")], observed_at)

    sql = " ".join(item[1] for item in connection.executed).lower()
    assert "on conflict (owner_id, srid) do update" in sql
    assert "on conflict (owner_id, srid, status, updated_at) do nothing" in sql
    assert affected_dates == {datetime(2026, 8, 10).date()}
