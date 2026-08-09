from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from statistics import median

from .timeutils import safe_ratio


@dataclass(frozen=True)
class DeltaResult:
    values: dict[str, object]
    revision_flag: bool


@dataclass(frozen=True)
class SerpSkuSnapshot:
    batch_id: str
    nm_id: int
    observed_at: datetime
    avg_position: Decimal
    median_position: Decimal
    best_position: int
    worst_position: int
    latest_position: int
    top10_share: Decimal
    top20_share: Decimal
    top50_share: Decimal
    top100_share: Decimal
    advert_share: Decimal
    public_price: Decimal | None
    market_avg_price: Decimal | None
    market_median_price: Decimal | None
    query_count: int


@dataclass(frozen=True)
class PriceMetrics:
    official_basic_price: Decimal | None
    official_discounted_price: Decimal | None
    official_club_price: Decimal | None
    public_price: Decimal | None
    spp_rub_est: Decimal | None
    spp_percent_est: Decimal | None
    market_avg_price: Decimal | None
    market_median_price: Decimal | None
    market_avg_gap: Decimal | None
    market_median_gap: Decimal | None
    market_avg_gap_percent: Decimal | None
    market_median_gap_percent: Decimal | None


@dataclass(frozen=True)
class KpiMetrics:
    organic_card_opens_est: int | None
    organic_orders_est: int | None
    organic_revenue_est: Decimal | None
    overall_cr: Decimal | None
    ad_ctr: Decimal | None
    drr_total_orders: Decimal | None
    drr_ad_orders: Decimal | None
    attribution_mismatch_flag: bool


def snapshot_deltas(previous, current, metric_names) -> DeltaResult:
    if previous is None:
        return DeltaResult({name: None for name in metric_names}, False)
    values = {name: _subtract(current.get(name), previous.get(name)) for name in metric_names}
    revision = any(value is not None and value < 0 for value in values.values())
    return DeltaResult(values, revision)


def reduce_serp_batch(batch_id: str, rows: list[dict]) -> dict[int, SerpSkuSnapshot]:
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        grouped.setdefault(int(row["nm_id"]), []).append(row)
    market_prices = [
        min(_decimal(row["price_rub"]) for row in items if row.get("price_rub") is not None)
        for items in grouped.values()
        if any(row.get("price_rub") is not None for row in items)
    ]
    market_avg = sum(market_prices, Decimal(0)) / len(market_prices) if market_prices else None
    market_median = median(market_prices) if market_prices else None

    result = {}
    for nm_id, items in grouped.items():
        positions = [int(item["global_position"]) for item in items]
        prices = [_decimal(item.get("price_rub")) for item in items if item.get("price_rub") is not None]
        latest = max(items, key=lambda item: _parse_datetime(item["page_fetched_at"]))
        count = Decimal(len(positions))
        result[nm_id] = SerpSkuSnapshot(
            batch_id=batch_id,
            nm_id=nm_id,
            observed_at=max(_parse_datetime(item["page_fetched_at"]) for item in items),
            avg_position=Decimal(sum(positions)) / count,
            median_position=Decimal(str(median(positions))),
            best_position=min(positions),
            worst_position=max(positions),
            latest_position=int(latest["global_position"]),
            top10_share=Decimal(sum(value <= 10 for value in positions)) / count,
            top20_share=Decimal(sum(value <= 20 for value in positions)) / count,
            top50_share=Decimal(sum(value <= 50 for value in positions)) / count,
            top100_share=Decimal(sum(value <= 100 for value in positions)) / count,
            advert_share=Decimal(sum(bool(item.get("is_advert")) for item in items)) / count,
            public_price=min(prices) if prices else None,
            market_avg_price=market_avg,
            market_median_price=market_median,
            query_count=len({str(item.get("query") or "") for item in items}),
        )
    return result


def calculate_price_metrics(official_sizes, public_price, market_prices) -> PriceMetrics:
    basic = _minimum(official_sizes, "basic_price")
    discounted = _minimum(official_sizes, "discounted_price")
    club = _minimum(official_sizes, "club_discounted_price")
    public = _optional_decimal(public_price)
    market = [_decimal(value) for value in market_prices if value is not None]
    market_avg = sum(market, Decimal(0)) / len(market) if market else None
    market_median = median(market) if market else None
    spp_rub = discounted - public if discounted is not None and public is not None else None
    spp_percent = safe_ratio(spp_rub, discounted)
    if spp_percent is not None:
        spp_percent *= 100
    return PriceMetrics(
        official_basic_price=basic,
        official_discounted_price=discounted,
        official_club_price=club,
        public_price=public,
        spp_rub_est=spp_rub,
        spp_percent_est=spp_percent,
        market_avg_price=market_avg,
        market_median_price=market_median,
        market_avg_gap=public - market_avg if public is not None and market_avg is not None else None,
        market_median_gap=public - market_median if public is not None and market_median is not None else None,
        market_avg_gap_percent=_percent(public - market_avg, market_avg) if public is not None and market_avg is not None else None,
        market_median_gap_percent=_percent(public - market_median, market_median) if public is not None and market_median is not None else None,
    )


def calculate_kpis(*, orders, ordered_revenue, funnel_opens, ad_views, ad_clicks, ad_orders, ad_revenue, ad_spend) -> KpiMetrics:
    organic_opens = None if funnel_opens is None or ad_clicks is None else int(funnel_opens) - int(ad_clicks)
    organic_orders = None if orders is None or ad_orders is None else int(orders) - int(ad_orders)
    organic_revenue = None if ordered_revenue is None or ad_revenue is None else _decimal(ordered_revenue) - _decimal(ad_revenue)
    return KpiMetrics(
        organic_card_opens_est=organic_opens,
        organic_orders_est=organic_orders,
        organic_revenue_est=organic_revenue,
        overall_cr=_percent(orders, funnel_opens),
        ad_ctr=_percent(ad_clicks, ad_views),
        drr_total_orders=_percent(ad_spend, ordered_revenue),
        drr_ad_orders=_percent(ad_spend, ad_revenue),
        attribution_mismatch_flag=any(value is not None and value < 0 for value in (organic_opens, organic_orders, organic_revenue)),
    )


def latest_asof(observations: list[dict], hour_end: datetime):
    eligible = [item for item in observations if item["observed_at"] <= hour_end]
    if not eligible:
        return None, None
    selected = max(eligible, key=lambda item: item["observed_at"])
    age = Decimal(str((hour_end - selected["observed_at"]).total_seconds())) / Decimal(3600)
    return selected, age


def _subtract(current, previous):
    if current is None or previous is None:
        return None
    return current - previous


def _minimum(rows, key):
    values = [_optional_decimal(row.get(key)) for row in rows]
    present = [value for value in values if value is not None]
    return min(present) if present else None


def _percent(numerator, denominator):
    value = safe_ratio(numerator, denominator)
    return value * 100 if value is not None else None


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _optional_decimal(value) -> Decimal | None:
    return None if value is None else _decimal(value)


def _parse_datetime(value) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
