import os
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from wb_rnp.config import Settings
from wb_rnp.timeutils import local_hour, safe_ratio


def test_settings_reads_three_cabinets_without_exposing_tokens(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example")
    monkeypatch.setenv("RNP_CABINETS", "main,second,third")
    for owner in ("MAIN", "SECOND", "THIRD"):
        monkeypatch.setenv(f"WB_ANALYTICS_TOKEN_{owner}", f"analytics-{owner}")
        monkeypatch.setenv(f"WB_PROMOTION_TOKEN_{owner}", f"promotion-{owner}")
        monkeypatch.setenv(f"WB_PRICES_TOKEN_{owner}", f"prices-{owner}")

    settings = Settings.from_env(os.environ)

    assert [item.owner_id for item in settings.cabinets] == ["main", "second", "third"]
    assert "analytics-MAIN" not in repr(settings)
    assert settings.timezone.key == "Asia/Yekaterinburg"
    assert settings.overlap_hours == 2


def test_settings_rejects_missing_category_token(monkeypatch):
    env = {
        "DATABASE_URL": "postgresql://example",
        "RNP_CABINETS": "main",
        "WB_ANALYTICS_TOKEN_MAIN": "analytics",
        "WB_PROMOTION_TOKEN_MAIN": "promotion",
    }

    with pytest.raises(ValueError, match="WB_PRICES_TOKEN_MAIN"):
        Settings.from_env(env)


def test_local_hour_uses_yekaterinburg():
    value = datetime(2026, 8, 10, 12, 45, tzinfo=timezone.utc)

    assert local_hour(value, ZoneInfo("Asia/Yekaterinburg")).isoformat() == "2026-08-10T17:00:00+05:00"


def test_safe_ratio_handles_zero_and_uses_decimal():
    assert safe_ratio(Decimal("10"), Decimal("4")) == Decimal("2.5")
    assert safe_ratio(Decimal("10"), Decimal("0")) is None
    assert safe_ratio(None, Decimal("4")) is None

