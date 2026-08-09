from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .timeutils import local_hour


@dataclass(frozen=True)
class OwnerRunResult:
    owner_id: str
    source_counts: dict[str, int]
    affected_hours: set[tuple[str, datetime]]


class Pipeline:
    initial_order_lookback = timedelta(days=31)

    def __init__(self, order_collector, funnel_collector, advertising_collector, price_collector, *, overlap_hours=2, timezone=None):
        self.order_collector = order_collector
        self.funnel_collector = funnel_collector
        self.advertising_collector = advertising_collector
        self.price_collector = price_collector
        self.overlap = timedelta(hours=overlap_hours)
        self.timezone = timezone or ZoneInfo("Asia/Yekaterinburg")

    def run_owner(self, cabinet, now: datetime, repository) -> OwnerRunResult:
        if now.tzinfo is None:
            raise ValueError("pipeline time must be timezone-aware")
        owner = cabinet.owner_id
        prices = self.price_collector.fetch(owner, cabinet.prices_token, now)
        repository.insert_price_snapshots(prices)
        nm_ids = repository.list_product_ids(owner)

        watermark = repository.get_watermark(owner, "order_feed")
        order_start = (watermark - self.overlap) if watermark else (now - self.initial_order_lookback)
        orders = self.order_collector.fetch(owner, cabinet.analytics_token, order_start, now)
        repository.upsert_orders(orders, now)

        date_to = now.astimezone(self.timezone).date()
        date_from = date_to - timedelta(days=6)
        funnel = self.funnel_collector.fetch(
            owner, cabinet.analytics_token, nm_ids, date_from.isoformat(), date_to.isoformat(), now
        ) if nm_ids else []
        repository.insert_funnel_snapshots(funnel)

        campaign_ids = self.advertising_collector.list_campaign_ids(cabinet.promotion_token)
        ads = self.advertising_collector.fetch(
            owner, cabinet.promotion_token, campaign_ids, date_from.isoformat(), date_to.isoformat(), now
        ) if campaign_ids else []
        repository.insert_ad_snapshots(ads)
        repository.refresh_derived_stage(owner, now)
        repository.set_watermark(owner, "order_feed", now)
        repository.set_watermark(owner, "funnel", now)
        repository.set_watermark(owner, "advertising", now)
        repository.set_watermark(owner, "prices", now)

        affected = {(owner, local_hour(now, self.timezone))}
        for row in orders:
            affected.add((owner, local_hour(row.created_at, self.timezone)))
            affected.add((owner, local_hour(row.updated_at, self.timezone)))
        return OwnerRunResult(
            owner_id=owner,
            source_counts={"orders": len(orders), "funnel": len(funnel), "ads": len(ads), "prices": len(prices)},
            affected_hours=affected,
        )
