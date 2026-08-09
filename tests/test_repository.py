from pathlib import Path
from datetime import datetime
from decimal import Decimal
import inspect

from wb_rnp.db import apply_migrations, split_migration_statements
from wb_rnp.models import OrderRecord
from wb_rnp.repository import Repository
from psycopg.types.json import Jsonb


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


def test_apply_migrations_records_version():
    class Cursor:
        def __init__(self):
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, sql, params=None):
            self.calls.append((" ".join(sql.split()).lower(), params))

    class Connection:
        def __init__(self):
            self.cursor_value = Cursor()
            self.committed = False

        def cursor(self):
            return self.cursor_value

        def commit(self):
            self.committed = True

    connection = Connection()

    apply_migrations(connection)

    assert any("insert into ops.schema_migrations" in sql for sql, _ in connection.cursor_value.calls)
    assert connection.committed is True


class RecordingConnection:
    def __init__(self):
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append(("execute", " ".join(sql.split()), params))
        return self

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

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


def test_quality_issue_is_persisted_with_structured_details():
    connection = RecordingConnection()
    repository = Repository(connection)

    repository.record_quality_issue(
        run_id=None, owner_id="main", source_name="mart", severity="error",
        issue_code="order_reconciliation", details={"hours": 2},
    )

    sql = connection.executed[-1][1].lower()
    assert "insert into ops.data_quality" in sql
    assert connection.executed[-1][2][4] == "order_reconciliation"


def test_finish_run_persists_source_counts_as_jsonb():
    connection = RecordingConnection()
    repository = Repository(connection)

    repository.finish_run(None, "success", {"main": {"orders": 3}})

    params = connection.executed[-1][2]
    assert isinstance(params[1], Jsonb)


def test_bulk_writes_use_psycopg_cursor_executemany():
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

        def cursor(self):
            return self.cursor_value

    connection = Connection()

    Repository(connection)._insert_snapshots("INSERT INTO sample VALUES (%s)", [(1,)])

    assert connection.cursor_value.calls == [("INSERT INTO sample VALUES (%s)", [(1,)])]


def test_hourly_deltas_use_start_of_hour_baseline_for_idempotent_retries():
    source = " ".join(inspect.getsource(Repository.refresh_derived_stage).lower().split())

    assert "p.observed_at < date_trunc('hour', cur.observed_at" in source
    assert "p.observed_at < date_trunc('hour', c.observed_at" in source


def test_serp_stage_falls_back_to_batch_start_when_page_time_is_null():
    source = " ".join(inspect.getsource(Repository.refresh_derived_stage).lower().split())

    assert "coalesce(max(p.page_fetched_at), max(b.batch_started_at_utc), max(b.created_at))" in source


def test_unpublished_order_hours_are_retried_after_failed_mart_build():
    hour = datetime.fromisoformat("2026-08-10T18:00:00+00:00")

    class Result:
        def fetchall(self):
            return [("main", hour)]

    class Connection:
        def __init__(self):
            self.sql = ""

        def execute(self, sql, params=None):
            self.sql = " ".join(sql.lower().split())
            return Result()

    connection = Connection()

    result = Repository(connection).list_unpublished_order_hours()

    assert result == {("main", hour)}
    assert "union" in connection.sql
    assert "not exists" in connection.sql
    assert "mart.rnp_sku_hour" in connection.sql
