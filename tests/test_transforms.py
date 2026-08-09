from datetime import datetime
from decimal import Decimal

from wb_rnp.transforms import (
    calculate_kpis,
    calculate_price_metrics,
    latest_asof,
    reduce_serp_batch,
    snapshot_deltas,
)


def test_snapshot_deltas_retains_negative_revision():
    result = snapshot_deltas({"views": 100, "spend": Decimal("50")}, {"views": 90, "spend": Decimal("55")}, ["views", "spend"])

    assert result.values == {"views": -10, "spend": Decimal("5")}
    assert result.revision_flag is True


def test_snapshot_deltas_does_not_invent_first_hour():
    result = snapshot_deltas(None, {"views": 90}, ["views"])

    assert result.values == {"views": None}
    assert result.revision_flag is False


def test_reduce_serp_batch_returns_one_row_per_product():
    rows = [
        {"nm_id": 101, "query": "тюль", "global_position": 5, "price_rub": 900, "is_advert": False, "page_fetched_at": "2026-08-10T12:00:00Z"},
        {"nm_id": 101, "query": "шторы", "global_position": 25, "price_rub": 920, "is_advert": True, "page_fetched_at": "2026-08-10T12:02:00Z"},
        {"nm_id": 202, "query": "тюль", "global_position": 10, "price_rub": 1000, "is_advert": False, "page_fetched_at": "2026-08-10T12:01:00Z"},
    ]

    result = reduce_serp_batch("batch-1", rows)

    own = result[101]
    assert own.avg_position == Decimal("15")
    assert own.median_position == Decimal("15")
    assert own.best_position == 5
    assert own.top10_share == Decimal("0.5")
    assert own.advert_share == Decimal("0.5")
    assert own.public_price == Decimal("900")
    assert own.market_median_price == Decimal("950")


def test_price_metrics_use_minimum_size_and_calculate_spp_and_gaps():
    result = calculate_price_metrics(
        [
            {"basic_price": 1500, "discounted_price": 1050, "club_discounted_price": 997.5},
            {"basic_price": 1400, "discounted_price": 1000, "club_discounted_price": 950},
        ],
        public_price=Decimal("900"),
        market_prices=[Decimal("800"), Decimal("1000"), Decimal("1200")],
    )

    assert result.official_discounted_price == Decimal("1000")
    assert result.spp_rub_est == Decimal("100")
    assert result.spp_percent_est == Decimal("10")
    assert result.market_median_gap == Decimal("-100")
    assert result.market_median_gap_percent == Decimal("-10")


def test_kpis_keep_negative_organic_and_handle_zero_denominators():
    result = calculate_kpis(
        orders=2, ordered_revenue=Decimal("2000"), funnel_opens=10,
        ad_views=0, ad_clicks=12, ad_orders=3, ad_revenue=Decimal("2200"), ad_spend=Decimal("200"),
    )

    assert result.organic_card_opens_est == -2
    assert result.organic_orders_est == -1
    assert result.organic_revenue_est == Decimal("-200")
    assert result.attribution_mismatch_flag is True
    assert result.ad_ctr is None
    assert result.overall_cr == Decimal("20")


def test_latest_asof_never_selects_future_observation():
    observations = [
        {"observed_at": datetime.fromisoformat("2026-08-10T10:00:00+05:00"), "value": 1},
        {"observed_at": datetime.fromisoformat("2026-08-10T12:00:00+05:00"), "value": 2},
    ]

    selected, age = latest_asof(observations, datetime.fromisoformat("2026-08-10T11:00:00+05:00"))

    assert selected["value"] == 1
    assert age == Decimal("1")
