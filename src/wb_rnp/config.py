from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class CabinetConfig:
    owner_id: str
    analytics_token: str = field(repr=False)
    promotion_token: str = field(repr=False)
    prices_token: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    timezone: ZoneInfo
    overlap_hours: int
    cabinets: tuple[CabinetConfig, ...]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        database_url = _required(env, "DATABASE_URL")
        owner_ids = tuple(
            value.strip().lower()
            for value in env.get("RNP_CABINETS", "main,second,third").split(",")
            if value.strip()
        )
        if not owner_ids:
            raise ValueError("RNP_CABINETS must contain at least one cabinet")

        cabinets = []
        for owner_id in owner_ids:
            suffix = owner_id.upper().replace("-", "_")
            cabinets.append(
                CabinetConfig(
                    owner_id=owner_id,
                    analytics_token=_required(env, f"WB_ANALYTICS_TOKEN_{suffix}"),
                    promotion_token=_required(env, f"WB_PROMOTION_TOKEN_{suffix}"),
                    prices_token=_required(env, f"WB_PRICES_TOKEN_{suffix}"),
                )
            )

        timezone_name = env.get("RNP_TIMEZONE", "Asia/Yekaterinburg").strip()
        overlap_hours = int(env.get("RNP_WATERMARK_OVERLAP_HOURS", "2"))
        if overlap_hours < 0:
            raise ValueError("RNP_WATERMARK_OVERLAP_HOURS must be non-negative")
        return cls(
            database_url=database_url,
            timezone=ZoneInfo(timezone_name),
            overlap_hours=overlap_hours,
            cabinets=tuple(cabinets),
        )


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value

