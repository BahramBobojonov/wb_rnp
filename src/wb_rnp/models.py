from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class OrderRecord:
    owner_id: str
    srid: str
    nm_id: int
    chrt_id: int
    created_at: datetime
    updated_at: datetime
    status: str
    cancel_type: str | None
    seller_price: Decimal
    warehouse_name: str
    warehouse_region: str
    is_mp: bool
    destination_city: str
    destination_district: str
    is_b2b: bool
    raw_payload: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class FunnelSnapshot:
    owner_id: str
    nm_id: int
    business_date: date
    observed_at: datetime
    open_count: int
    cart_count: int
    order_count: int
    order_sum: Decimal
    buyout_count: int
    buyout_sum: Decimal
    currency: str
    raw_payload: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class AdSnapshot:
    owner_id: str
    advert_id: int
    nm_id: int
    business_date: date
    observed_at: datetime
    views: int
    clicks: int
    carts: int
    orders: int
    spend: Decimal
    attributed_revenue: Decimal
    raw_payload: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class PriceSnapshot:
    owner_id: str
    nm_id: int
    size_id: int
    observed_at: datetime
    basic_price: Decimal | None
    discounted_price: Decimal | None
    club_discounted_price: Decimal | None
    seller_discount: Decimal | None
    club_discount: Decimal | None
    currency: str
    tech_size_name: str
    raw_payload: dict[str, Any] = field(repr=False)

