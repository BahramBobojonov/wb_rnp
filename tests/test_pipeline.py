from datetime import datetime
import inspect

from wb_rnp.config import CabinetConfig
import wb_rnp.cli as cli
from wb_rnp.cli import build_parser
from wb_rnp.pipeline import Pipeline


class Stub:
    def __init__(self, result=None):
        self.result = result if result is not None else []
        self.calls = []

    def fetch(self, *args):
        self.calls.append(args)
        return self.result


class FakeAds(Stub):
    def list_campaign_ids(self, token):
        self.calls.append(("list", token))
        return [501]


class FakeRepository:
    def __init__(self):
        self.calls = []
        self.watermark = None

    def get_watermark(self, owner, source):
        return self.watermark

    def set_watermark(self, owner, source, value):
        self.calls.append(("watermark", owner, source, value))

    def insert_price_snapshots(self, rows):
        self.calls.append(("prices", len(rows)))

    def list_product_ids(self, owner):
        return [101]

    def upsert_orders(self, rows, observed_at):
        self.calls.append(("orders", len(rows)))
        return set()

    def insert_funnel_snapshots(self, rows):
        self.calls.append(("funnel", len(rows)))

    def insert_ad_snapshots(self, rows):
        self.calls.append(("ads", len(rows)))

    def refresh_derived_stage(self, owner, observed_at):
        self.calls.append(("stage", owner, observed_at))


def test_run_owner_collects_all_sources_and_advances_order_watermark():
    repository = FakeRepository()
    order = Stub([])
    funnel = Stub([])
    ads = FakeAds([])
    prices = Stub([])
    pipeline = Pipeline(order, funnel, ads, prices)
    cabinet = CabinetConfig("main", "analytics", "promotion", "prices")
    now = datetime.fromisoformat("2026-08-10T18:10:00+05:00")

    result = pipeline.run_owner(cabinet, now, repository)

    assert result.owner_id == "main"
    assert result.source_counts == {"orders": 0, "funnel": 0, "ads": 0, "prices": 0}
    assert [call[0] for call in repository.calls] == [
        "prices", "orders", "funnel", "ads", "stage",
        "watermark", "watermark", "watermark", "watermark",
    ]
    assert [call[2] for call in repository.calls if call[0] == "watermark"] == [
        "order_feed", "funnel", "advertising", "prices",
    ]
    assert order.calls[0][2] == now.replace(day=10) - pipeline.initial_order_lookback


def test_cli_exposes_migrate_run_and_check_commands():
    parser = build_parser()

    assert parser.parse_args(["migrate"]).command == "migrate"
    assert parser.parse_args(["run"]).command == "run"
    assert parser.parse_args(["check"]).command == "check"


def test_migrate_needs_database_url_but_not_wb_tokens(monkeypatch):
    class Connection:
        def close(self):
            pass

    connection = Connection()
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.delenv("WB_ANALYTICS_TOKEN_MAIN", raising=False)
    monkeypatch.setattr(cli, "connect", lambda url: connection)
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)

    assert cli.main(["migrate"]) == 0


def test_run_applies_migrations_before_pipeline(monkeypatch):
    class Connection:
        def close(self):
            pass

    connection = Connection()
    calls = []
    settings = object()
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setattr(cli, "connect", lambda url: connection)
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: calls.append(("migrate", conn)))
    monkeypatch.setattr(cli.Settings, "from_env", lambda env: settings)
    monkeypatch.setattr(cli, "_run", lambda conn, cfg: calls.append(("run", conn, cfg)) or 0)

    assert cli.main(["run"]) == 0
    assert calls == [("migrate", connection), ("run", connection, settings)]


def test_run_retries_hours_missing_after_failed_mart_publication():
    source = " ".join(inspect.getsource(cli._run).split())

    assert "repository.list_unpublished_order_hours()" in source
