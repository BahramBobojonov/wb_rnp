from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4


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

