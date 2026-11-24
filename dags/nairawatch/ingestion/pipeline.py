"""Ingest task: 60 days x 4 currencies from fawazahmed0 + today from ExchangeRate-API."""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import date

import requests

from nairawatch import config
from nairawatch.ingestion import exchangerate_client, fawaz_client

logger = logging.getLogger(__name__)


def run_ingest(
    as_of: date | str,
    force: bool = False,
    session: requests.Session | None = None,
    backoff: float = config.HTTP_BACKOFF_SECONDS,
) -> dict:
    """Download everything needed for `as_of` into the bronze folder.

    Idempotent: files already on disk are skipped, so running the same day
    twice changes nothing and sends almost no HTTP requests.
    Returns a small summary (it becomes the Airflow XCom value).
    """
    as_of = config.to_date(as_of)
    session = session or requests.Session()
    outcomes = []

    for day in config.history_dates(as_of):
        for code in config.CURRENCIES:
            outcomes.append(fawaz_client.fetch_day(session, day, code, force, backoff))

    er_outcome = exchangerate_client.fetch_today(session, as_of, force, backoff)

    counts = Counter(o.status for o in outcomes)
    problems = [o for o in outcomes if o.status in ("missing", "failed")]
    usable = counts["downloaded"] + counts["cached"]

    summary = {
        "as_of": as_of.isoformat(),
        "fawaz": dict(counts),
        "exchangerate_api": er_outcome.status,
        "problem_dates": [f"{o.date}/{o.base}:{o.status}" for o in problems],
    }

    # Manifest = audit trail of what this run fetched (never overwritten by other days).
    manifest_dir = config.bronze_dir() / "_manifests"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / f"{as_of.isoformat()}.json").write_text(
        json.dumps({**summary, "files": [o.__dict__ for o in outcomes + [er_outcome]]}, indent=2)
    )

    logger.info("Ingest summary: %s", summary)
    if problems:
        logger.warning("%d file(s) missing/failed: %s", len(problems), summary["problem_dates"])

    # Hard-fail only when there is essentially nothing to work with, so Airflow retries.
    if usable == 0:
        raise RuntimeError("Ingest produced no usable fawazahmed0 files - check network/API.")
    if er_outcome.status == "failed":
        raise RuntimeError("ExchangeRate-API call failed after retries; Airflow will retry the task.")
    return summary
