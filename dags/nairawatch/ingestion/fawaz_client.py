"""fawazahmed0 currency-api client: one JSON file per date + base currency."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import requests

from nairawatch import config
from nairawatch.ingestion.http_utils import get_with_retry

logger = logging.getLogger(__name__)


@dataclass
class FileOutcome:
    date: str
    base: str
    status: str      # "downloaded" | "cached" | "missing" | "failed"
    source_url: str = ""
    path: str = ""
    attempts: int = 0
    error: str = ""


def bronze_path(day: date, base: str) -> Path:
    """data/bronze/fawazahmed0/2026-11-20/usd.json"""
    return config.bronze_dir() / config.SOURCE_FAWAZ / day.isoformat() / f"{base.lower()}.json"


def _validator(base: str):
    def validate(content: bytes) -> None:
        payload = json.loads(content)  # raises ValueError on broken JSON
        if config.TARGET_CURRENCY.lower() not in payload.get(base, {}):
            raise ValueError(f"'{config.TARGET_CURRENCY.lower()}' not found under '{base}'")

    return validate


def fetch_day(
    session: requests.Session,
    day: date,
    base: str,
    force: bool = False,
    backoff: float = config.HTTP_BACKOFF_SECONDS,
) -> FileOutcome:
    """Download one raw file (CDN first, then fallback host) unless already saved.

    The response body is written byte-for-byte; it is never parsed and re-saved.
    Past days never change, so an existing file is not downloaded again - this
    is what makes re-running a day safe and cheap.
    """
    base = base.lower()
    target = bronze_path(day, base)
    outcome = FileOutcome(date=day.isoformat(), base=base, status="failed", path=str(target))

    if target.exists() and not force:
        outcome.status = "cached"
        return outcome

    urls = [
        config.FAWAZ_PRIMARY_URL.format(date=day.isoformat(), base=base),
        config.FAWAZ_FALLBACK_URL.format(date=day.isoformat(), base=base),
    ]
    not_found = 0
    for url in urls:
        result = get_with_retry(session, url, validate=_validator(base), backoff=backoff)
        outcome.attempts += result.attempts
        if result.status == "ok":
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(result.content)   # untouched bytes
            tmp.replace(target)               # atomic: no half-written files
            outcome.status, outcome.source_url, outcome.error = "downloaded", url, ""
            return outcome
        if result.status == "not_found":
            not_found += 1
        outcome.error = result.error
        logger.warning("%s %s: %s via %s", day, base, result.error, url)

    outcome.status = "missing" if not_found == len(urls) else "failed"
    logger.error("DATE FAILED: %s %s (%s) - %s", day, base, outcome.status, outcome.error)
    return outcome
