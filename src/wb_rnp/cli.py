from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone

from .collectors import AdvertisingCollector, FunnelCollector, OrderFeedCollector, PriceCollector
from .config import Settings
from .db import apply_migrations, connect
from .http import JsonHttpClient
from .mart import MartBuilder
from .pipeline import Pipeline
from .repository import Repository
from .timeutils import local_hour


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RNP hourly Wildberries marketing mart")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("migrate", help="Create or update PostgreSQL objects")
    subparsers.add_parser("run", help="Run one hourly collection and mart build")
    subparsers.add_parser("check", help="Check the latest pipeline and data quality state")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env(os.environ)
    connection = connect(settings.database_url)
    try:
        if args.command == "migrate":
            apply_migrations(connection)
            return 0
        if args.command == "check":
            return _check(connection)
        return _run(connection, settings)
    finally:
        connection.close()


def _run(connection, settings: Settings) -> int:
    locked = connection.execute("SELECT pg_try_advisory_lock(hashtext(%s))", ("wb_rnp_hourly",)).fetchone()[0]
    if not locked:
        print("RNP hourly run skipped: another job holds the advisory lock")
        return 0
    now = datetime.now(timezone.utc)
    repository = Repository(connection)
    run_id = repository.begin_run(local_hour(now, settings.timezone))
    connection.commit()
    http = JsonHttpClient()
    pipeline = Pipeline(
        OrderFeedCollector(http), FunnelCollector(http), AdvertisingCollector(http), PriceCollector(http),
        overlap_hours=settings.overlap_hours, timezone=settings.timezone,
    )
    affected = set()
    counts = {}
    errors = []
    try:
        for cabinet in settings.cabinets:
            try:
                with connection.transaction():
                    result = pipeline.run_owner(cabinet, now, repository)
                counts[cabinet.owner_id] = result.source_counts
                affected.update(result.affected_hours)
                print(f"owner={cabinet.owner_id} status=collected counts={result.source_counts}")
            except Exception as error:
                errors.append(f"{cabinet.owner_id}: {type(error).__name__}: {error}")
                print(f"owner={cabinet.owner_id} status=failed error={type(error).__name__}")

        if affected:
            with connection.transaction():
                builder = MartBuilder()
                builder.rebuild_hours(connection, affected)
                mismatches = builder.reconcile(connection)
                if mismatches:
                    raise RuntimeError(f"order reconciliation failed for {len(mismatches)} hour(s)")

        status = "success" if not errors else ("partial" if counts else "failed")
        with connection.transaction():
            repository.finish_run(run_id, status, counts, "; ".join(errors) or None)
        return 0 if counts and status != "failed" else 1
    finally:
        connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", ("wb_rnp_hourly",))
        connection.commit()


def _check(connection) -> int:
    row = connection.execute(
        "SELECT status, finished_at FROM ops.pipeline_runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if not row or row[0] == "failed":
        return 1
    hard_issues = connection.execute(
        "SELECT count(*) FROM ops.data_quality WHERE severity = 'error' AND created_at >= now() - interval '2 hours'"
    ).fetchone()[0]
    return 1 if hard_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())

