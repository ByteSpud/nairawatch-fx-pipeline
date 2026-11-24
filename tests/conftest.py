"""Shared test helpers: put dags/ on the path and build realistic fake bronze data."""
from __future__ import annotations

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dags"))

from nairawatch import config  # noqa: E402

BASE_RATES = {"usd": 1450.0, "gbp": 1900.0, "eur": 1670.0, "cny": 205.0}
AS_OF = date(2026, 11, 23)


def fawaz_payload(day: date, base: str, ngn: float) -> dict:
    return {"date": day.isoformat(), base: {"ngn": ngn, "eur": 0.9, "usd": 1.0}}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIRAWATCH_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def fake_bronze(data_dir):
    """61-day random-walk bronze folder with deliberate problems:
    - GBP is missing on 3 days (one gap of 2 + one single)
    - EUR has a zero on one day, and an impossible x10 value on another
    - CNY has a genuine +3% move
    """
    rng = random.Random(7)
    level = dict(BASE_RATES)
    days = config.history_dates(AS_OF)
    for i, day in enumerate(days):
        for base in BASE_RATES:
            level[base] *= 1 + rng.uniform(-0.004, 0.004)
            value = round(level[base], 4)
            if base == "gbp" and i in (10, 11, 30):
                continue
            if base == "eur" and i == 20:
                value = 0
            if base == "eur" and i == 40:
                value = round(value * 10, 4)
            if base == "cny" and i == 25:
                level[base] *= 1.03
                value = round(level[base], 4)
            path = data_dir / "bronze" / config.SOURCE_FAWAZ / day.isoformat() / f"{base}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(fawaz_payload(day, base, value)))
    return days
