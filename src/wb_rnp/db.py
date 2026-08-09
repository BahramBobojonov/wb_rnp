from __future__ import annotations

from importlib.resources import files

import psycopg


BREAKPOINT = "-- statement-breakpoint"


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url)


def split_migration_statements(sql: str) -> list[str]:
    return [part.strip() for part in sql.split(BREAKPOINT) if part.strip()]


def apply_migrations(connection: psycopg.Connection) -> None:
    migration = files("wb_rnp").joinpath("sql/001_initial.sql").read_text(encoding="utf-8")
    from .mart import DAILY_VIEW_SQL

    with connection.cursor() as cursor:
        for statement in split_migration_statements(migration):
            cursor.execute(statement)
        cursor.execute(DAILY_VIEW_SQL)
        cursor.execute(
            "INSERT INTO ops.schema_migrations (version) VALUES (%s) ON CONFLICT (version) DO NOTHING",
            ("001_initial",),
        )
    connection.commit()
