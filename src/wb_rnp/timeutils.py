from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo


def local_hour(value: datetime, timezone: ZoneInfo) -> datetime:
    if value.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(timezone).replace(minute=0, second=0, microsecond=0)


def safe_ratio(
    numerator: Decimal | int | float | None,
    denominator: Decimal | int | float | None,
) -> Decimal | None:
    if numerator is None or denominator is None:
        return None
    denominator_decimal = Decimal(str(denominator))
    if denominator_decimal == 0:
        return None
    return Decimal(str(numerator)) / denominator_decimal

