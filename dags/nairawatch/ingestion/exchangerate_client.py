"""ExchangeRate-API open endpoint client (today's latest rate).

Rates By Exchange Rate API - https://www.exchangerate-api.com
The open endpoint updates once a day and is rate-limited, so we call it at
most once per run (and not at all if today's file is already saved).
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import requests

from nairawatch import config
from nairawatch.ingestion.fawaz_client import FileOutcome
from nairawatch.ingestion.http_utils import get_with_retry

logger = logging.getLogger(__name__)


def bronze_path(day: date) -> Path:
    """data/bronze/exchangerate_api/2026-11-23.json"""
    return config.bronze_dir() / config.SOURCE_ER / f"{day.isoformat()}.json"


def _validate(content: bytes) -> None:
    payload = json.loads(content)
    if payload.get("result") != "success":
        raise ValueError(f"API result was {payload.get('result')!r}")
    rates = payload.get("rates", {})
    needed = [*config.CURRENCIES, config.TARGET_CURRENCY]
    missing = [code for code in needed if code not in rates]
    if missing:
        raise ValueError(f"rates missing: {missing}")


def fetch_today(
    session: requests.Session,
    as_of: date,
    force: bool = False,
    backoff: float = config.HTTP_BACKOFF_SECONDS,
) -> FileOutcome:
    """Fetch today's latest USD-based rates and save the raw response."""
    target = bronze_path(as_of)
    outcome = FileOutcome(date=as_of.isoformat(), base="usd", status="failed", path=str(target))

    # This endpoint only ever returns "now", so it is meaningless for a back-fill run.
    if as_of != datetime.now(timezone.utc).date():
        outcome.status = "skipped"
        outcome.error = "as_of is not today (UTC); open endpoint only serves the latest rates"
        logger.info("ExchangeRate-API skipped: %s", outcome.error)
        return outcome

    if target.exists() and not force:
        outcome.status = "cached"
        return outcome

    result = get_with_retry(session, config.ER_LATEST_URL, validate=_validate, backoff=backoff)
    outcome.attempts, outcome.error = result.attempts, result.error
    if result.status == "ok":
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(result.content)
        tmp.replace(target)
        outcome.status, outcome.source_url = "downloaded", config.ER_LATEST_URL
    else:
        logger.error("ExchangeRate-API FAILED for %s: %s", as_of, result.error)
    return outcome
