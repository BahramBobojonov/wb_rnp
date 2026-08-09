from pathlib import Path

from wb_rnp.db import split_migration_statements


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

