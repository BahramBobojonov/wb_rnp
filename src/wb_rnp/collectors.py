from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from .models import OrderRecord


ORDER_FEED_URL = "https://seller-analytics-api.wildberries.ru/api/analytics/v1/order-feed"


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
                payload["snapshotTime"] = snapshot_time
            response = self.http.request_json("POST", ORDER_FEED_URL, token, payload=payload)
            data = response.get("data") or {}
            response_snapshot = data.get("snapshotTime")
            if snapshot_time is None:
                if not response_snapshot:
                    raise ValueError("Order Feed response has no snapshotTime")
                snapshot_time = response_snapshot
            elif response_snapshot != snapshot_time:
                raise ValueError("Order Feed snapshotTime changed during pagination")

            orders = data.get("orders") or []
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

