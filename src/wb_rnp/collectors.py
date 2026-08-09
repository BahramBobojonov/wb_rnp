from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from .models import AdSnapshot, FunnelSnapshot, OrderRecord, PriceSnapshot


ORDER_FEED_URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v1/order-feed"
FUNNEL_URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v3/sales-funnel/products/history"
PROMOTION_COUNT_URL = "https://advert-api.wildberries.ru/adv/v1/promotion/count"
FULLSTATS_URL = "https://advert-api.wildberries.ru/adv/v3/fullstats"
PRICES_URL = "https://discounts-prices-api.wildberries.ru/api/v2/list/goods/filter"


class OrderFeedCollector:
    def __init__(self, http, limit: int = 10_000):
        self.http = http
        self.limit = max(1, min(limit, 10_000))

    def fetch(self, owner_id: str, token: str, start: datetime, end: datetime) -> list[OrderRecord]:
        period = {"start": start.isoformat(), "end": end.isoformat()}
        rows: list[OrderRecord] = []
        offset = 0
        snapshot_time: str | None = None
        while True:
            payload = {
                "selectedPeriod": period,
                "nmIds": [],
                "subjectIds": [],
                "brandNames": [],
                "tagIds": [],
                "pagination": {"offset": offset, "limit": self.limit},
            }
            if snapshot_time is not None:
                payload["pagination"]["snapshotTime"] = snapshot_time
            response = self.http.request_json("POST", ORDER_FEED_URL, token, payload=payload)
            data = response.get("data") or {}
            response_snapshot = data.get("snapshotTime")
            orders = data.get("orders") or []
            if snapshot_time is None:
                if response_snapshot:
                    snapshot_time = response_snapshot
                elif len(orders) >= self.limit:
                    raise ValueError("Order Feed response has no snapshotTime")
            elif response_snapshot != snapshot_time:
                raise ValueError("Order Feed snapshotTime changed during pagination")

            rows.extend(_order_record(owner_id, item) for item in orders)
            if len(orders) < self.limit:
                break
            offset += self.limit
        return rows


def _order_record(owner_id: str, item: dict) -> OrderRecord:
    return OrderRecord(
        owner_id=owner_id,
        srid=str(item["srid"]),
        nm_id=int(item["nmId"]),
        chrt_id=int(item["chrtId"]),
        created_at=datetime.fromisoformat(item["createdAt"]),
        updated_at=datetime.fromisoformat(item["updatedAt"]),
        status=str(item["status"]),
        cancel_type=item.get("cancelType"),
        seller_price=Decimal(str(item["sellerPrice"])),
        warehouse_name=str(item["warehouseName"]),
        warehouse_region=str(item["warehouseRegion"]),
        is_mp=bool(item["isMp"]),
        destination_city=str(item["destinationCity"]),
        destination_district=str(item["destinationDistrict"]),
        is_b2b=bool(item["isB2b"]),
        raw_payload=item,
    )


class FunnelCollector:
    def __init__(self, http, batch_size: int = 20):
        self.http = http
        self.batch_size = max(1, min(batch_size, 20))

    def fetch(self, owner_id, token, nm_ids, date_from, date_to, observed_at) -> list[FunnelSnapshot]:
        rows: list[FunnelSnapshot] = []
        for index in range(0, len(nm_ids), self.batch_size):
            response = self.http.request_json(
                "POST",
                FUNNEL_URL,
                token,
                payload={
                    "selectedPeriod": {"start": date_from, "end": date_to},
                    "nmIds": nm_ids[index : index + self.batch_size],
                    "skipDeletedNm": False,
                    "aggregationLevel": "day",
                },
            )
            items = response.get("data", response) if isinstance(response, dict) else response
            for item in items or []:
                product = item.get("product") or {}
                currency = str(item.get("currency") or "RUB")
                for event in item.get("history") or []:
                    rows.append(
                        FunnelSnapshot(
                            owner_id=owner_id,
                            nm_id=int(product["nmId"]),
                            business_date=date.fromisoformat(event["date"][:10]),
                            observed_at=observed_at,
                            open_count=int(event.get("openCount") or 0),
                            cart_count=int(event.get("cartCount") or 0),
                            order_count=int(event.get("orderCount") or 0),
                            order_sum=_decimal(event.get("orderSum")),
                            buyout_count=int(event.get("buyoutCount") or 0),
                            buyout_sum=_decimal(event.get("buyoutSum")),
                            currency=currency,
                            raw_payload=event,
                        )
                    )
        return rows


class AdvertisingCollector:
    def __init__(self, http, batch_size: int = 50):
        self.http = http
        self.batch_size = max(1, min(batch_size, 50))

    def list_campaign_ids(self, token: str) -> list[int]:
        response = self.http.request_json("GET", PROMOTION_COUNT_URL, token)
        result: set[int] = set()
        for group in (response or {}).get("adverts") or []:
            for advert in group.get("advert_list") or []:
                value = advert.get("advertId") or advert.get("advert_id") or advert.get("id")
                if value:
                    result.add(int(value))
        return sorted(result)

    def fetch(self, owner_id, token, campaign_ids, date_from, date_to, observed_at) -> list[AdSnapshot]:
        rows: list[AdSnapshot] = []
        for index in range(0, len(campaign_ids), self.batch_size):
            ids = campaign_ids[index : index + self.batch_size]
            response = self.http.request_json(
                "GET",
                FULLSTATS_URL,
                token,
                params={"ids": ",".join(map(str, ids)), "beginDate": date_from, "endDate": date_to},
            )
            for campaign in response or []:
                advert_id = int(campaign["advertId"])
                for day_item in campaign.get("days") or []:
                    business_date = date.fromisoformat(day_item["date"][:10])
                    for app in day_item.get("apps") or []:
                        for item in app.get("nms") or app.get("nm") or []:
                            rows.append(
                                AdSnapshot(
                                    owner_id=owner_id,
                                    advert_id=advert_id,
                                    nm_id=int(item["nmId"]),
                                    business_date=business_date,
                                    observed_at=observed_at,
                                    views=int(item.get("views") or 0),
                                    clicks=int(item.get("clicks") or 0),
                                    carts=int(item.get("atbs") or 0),
                                    orders=int(item.get("orders") or 0),
                                    spend=_decimal(item.get("sum")),
                                    attributed_revenue=_decimal(item.get("sum_price")),
                                    raw_payload=item,
                                )
                            )
        return rows


class PriceCollector:
    def __init__(self, http, limit: int = 1000):
        self.http = http
        self.limit = max(1, min(limit, 1000))

    def fetch(self, owner_id: str, token: str, observed_at: datetime) -> list[PriceSnapshot]:
        rows: list[PriceSnapshot] = []
        offset = 0
        while True:
            response = self.http.request_json(
                "GET", PRICES_URL, token, params={"limit": self.limit, "offset": offset}
            )
            goods = ((response or {}).get("data") or {}).get("listGoods") or []
            if not goods:
                break
            for good in goods:
                for size in good.get("sizes") or []:
                    rows.append(
                        PriceSnapshot(
                            owner_id=owner_id,
                            nm_id=int(good["nmID"]),
                            size_id=int(size["sizeID"]),
                            observed_at=observed_at,
                            basic_price=_optional_decimal(size.get("price")),
                            discounted_price=_optional_decimal(size.get("discountedPrice")),
                            club_discounted_price=_optional_decimal(size.get("clubDiscountedPrice")),
                            seller_discount=_optional_decimal(good.get("discount")),
                            club_discount=_optional_decimal(good.get("clubDiscount")),
                            currency=str(good.get("currencyIsoCode4217") or "RUB"),
                            tech_size_name=str(size.get("techSizeName") or ""),
                            raw_payload={"good": good, "size": size},
                        )
                    )
            offset += self.limit
        return rows


def _decimal(value) -> Decimal:
    return Decimal(str(value or 0))


def _optional_decimal(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))
