"""Flatten bronze JSON files into one row per (date, base currency, source).

This step only *reads and reshapes*. It never fixes values - a zero or a
negative rate stays a zero or a negative rate here, so `bronze.raw_rates`
remains a faithful copy of what the APIs said.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from nairawatch import config
from nairawatch.ingestion import exchangerate_client, fawaz_client

logger = logging.getLogger(__name__)

RAW_COLUMNS = [
    "rate_date", "base_currency", "source", "ngn_rate_raw", "is_derived", "source_file",
]


def _relative(path: Path) -> str:
    try:
        return path.relative_to(config.bronze_dir()).as_posix()
    except ValueError:
        return path.as_posix()


def _read_fawaz(as_of: date) -> list[dict]:
    """fawaz JSON looks like {"date": "2026-11-20", "usd": {"ngn": 1450.1, ...}}."""
    rows = []
    for day in config.history_dates(as_of):
        for code in config.CURRENCIES:
            path = fawaz_client.bronze_path(day, code)
            if not path.exists():
                continue  # missing day -> handled later by the cleaning rules
            try:
                payload = json.loads(path.read_text())
            except json.JSONDecodeError:
                logger.error("Unreadable JSON, skipped: %s", path)
                continue
            base = code.lower()
            ngn = payload.get(base, {}).get(config.TARGET_CURRENCY.lower())
            rows.append({
                "rate_date": payload.get("date", day.isoformat()),
                "base_currency": base,                       # as received (lowercase)
                "source": config.SOURCE_FAWAZ,
                "ngn_rate_raw": ngn,
                "is_derived": False,
                "source_file": _relative(path),
            })
    return rows


def _read_exchangerate(as_of: date) -> list[dict]:
    """ER-API returns USD-based rates; NGN per GBP = NGN per USD / GBP per USD."""
    path = exchangerate_client.bronze_path(as_of)
    if not path.exists():
        return []
    payload = json.loads(path.read_text())
    rates = payload.get("rates", {})
    stamp = payload.get("time_last_update_unix")
    rate_date = (
        datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat()
        if stamp else as_of.isoformat()
    )
    rows = []
    for code in config.CURRENCIES:
        ngn_per_usd, per_usd = rates.get(config.TARGET_CURRENCY), rates.get(code)
        try:
            value = ngn_per_usd / per_usd
        except (TypeError, ZeroDivisionError):
            value = None
        rows.append({
            "rate_date": rate_date,
            "base_currency": code,                           # as received (uppercase)
            "source": config.SOURCE_ER,
            "ngn_rate_raw": value,
            "is_derived": code != "USD",
            "source_file": _relative(path),
        })
    return rows


def build_raw_frame(as_of: date | str) -> pd.DataFrame:
    as_of = config.to_date(as_of)
    rows = _read_fawaz(as_of) + _read_exchangerate(as_of)
    frame = pd.DataFrame(rows, columns=RAW_COLUMNS)
    if not frame.empty:
        # keep the table's unique key honest: one row per date + base + source
        frame = frame.drop_duplicates(["rate_date", "base_currency", "source"], keep="last")
    return frame.reset_index(drop=True)
