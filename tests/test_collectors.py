import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from wb_rnp.collectors import AdvertisingCollector, FunnelCollector, OrderFeedCollector, PriceCollector


FIXTURES = Path("tests/fixtures")


class FakeHttp:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def request_json(self, method, url, token, *, params=None, payload=None):
        self.calls.append({"method": method, "url": url, "token": token, "payload": payload})
        return next(self.responses)


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_order_feed_reuses_first_snapshot_for_pagination():
    empty = {"data": {"snapshotTime": "2026-08-10T18:00:00+05:00", "currency": "RUB", "orders": []}}
    http = FakeHttp([load("order_feed_page_1.json"), load("order_feed_page_2.json"), empty])
    collector = OrderFeedCollector(http, limit=1)

    rows = collector.fetch(
        "main",
        "secret",
        datetime.fromisoformat("2026-08-10T00:00:00+05:00"),
        datetime.fromisoformat("2026-08-10T23:59:59+05:00"),
    )

    assert [call["payload"]["pagination"]["offset"] for call in http.calls] == [0, 1, 2]
    assert "snapshotTime" not in http.calls[0]["payload"]["pagination"]
    assert http.calls[1]["payload"]["pagination"]["snapshotTime"] == "2026-08-10T18:00:00+05:00"
    assert http.calls[2]["payload"]["pagination"]["snapshotTime"] == "2026-08-10T18:00:00+05:00"
    assert all(call["payload"]["selectedPeriod"] == http.calls[0]["payload"]["selectedPeriod"] for call in http.calls)
    assert [row.srid for row in rows] == ["order-1", "order-2"]
    assert rows[0].seller_price == Decimal("1200.5")
    assert rows[0].created_at.tzinfo is not None


def test_order_feed_rejects_snapshot_change_mid_pagination():
    changed = load("order_feed_page_2.json")
    changed["data"]["snapshotTime"] = "2026-08-10T18:01:00+05:00"
    http = FakeHttp([load("order_feed_page_1.json"), changed])
    collector = OrderFeedCollector(http, limit=1)

    try:
        collector.fetch(
            "main",
            "secret",
            datetime.fromisoformat("2026-08-10T00:00:00+05:00"),
            datetime.fromisoformat("2026-08-10T23:59:59+05:00"),
        )
    except ValueError as error:
        assert "snapshotTime changed" in str(error)
    else:
        raise AssertionError("snapshot change must fail")


def test_order_feed_accepts_null_snapshot_when_first_page_is_complete():
    response = load("order_feed_page_1.json")
    response["data"]["snapshotTime"] = None
    http = FakeHttp([response])

    rows = OrderFeedCollector(http, limit=10).fetch(
        "main", "secret",
        datetime.fromisoformat("2026-08-10T00:00:00+05:00"),
        datetime.fromisoformat("2026-08-10T23:59:59+05:00"),
    )

    assert len(rows) == 1
    assert len(http.calls) == 1


def test_order_feed_requires_snapshot_when_another_page_may_exist():
    response = load("order_feed_page_1.json")
    response["data"]["snapshotTime"] = None
    http = FakeHttp([response])

    try:
        OrderFeedCollector(http, limit=1).fetch(
            "main", "secret",
            datetime.fromisoformat("2026-08-10T00:00:00+05:00"),
            datetime.fromisoformat("2026-08-10T23:59:59+05:00"),
        )
    except ValueError as error:
        assert "no snapshotTime" in str(error)
    else:
        raise AssertionError("pagination without snapshotTime must fail")


def test_funnel_collector_normalizes_daily_product_history():
    observed_at = datetime.fromisoformat("2026-08-10T18:10:00+05:00")
    http = FakeHttp([load("funnel_history.json")])

    rows = FunnelCollector(http).fetch("main", "secret", [101], "2026-08-10", "2026-08-10", observed_at)

    assert len(rows) == 1
    assert rows[0].nm_id == 101
    assert rows[0].open_count == 45
    assert rows[0].order_sum == Decimal("6000")
    assert http.calls[0]["payload"]["aggregationLevel"] == "day"


def test_advertising_collector_normalizes_campaign_sku_day():
    observed_at = datetime.fromisoformat("2026-08-10T18:10:00+05:00")
    http = FakeHttp([load("fullstats.json")])

    rows = AdvertisingCollector(http).fetch("main", "secret", [501], "2026-08-10", "2026-08-10", observed_at)

    assert len(rows) == 1
    assert rows[0].advert_id == 501
    assert rows[0].nm_id == 101
    assert rows[0].spend == Decimal("500.5")
    assert rows[0].attributed_revenue == Decimal("3600")


def test_price_collector_normalizes_each_size_and_stops_on_empty_page():
    observed_at = datetime.fromisoformat("2026-08-10T18:10:00+05:00")
    empty = {"data": {"listGoods": []}}
    http = FakeHttp([load("official_prices.json"), empty])

    rows = PriceCollector(http, limit=1).fetch("main", "secret", observed_at)

    assert len(rows) == 1
    assert rows[0].nm_id == 101
    assert rows[0].basic_price == Decimal("1500")
    assert rows[0].discounted_price == Decimal("1050")
    assert rows[0].club_discounted_price == Decimal("997.5")
