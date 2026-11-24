"""Summary task: refresh gold.fx_summary for the run date."""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

from sqlalchemy import text

from nairawatch import config
from nairawatch.loading import db

logger = logging.getLogger(__name__)

SQL_FILE = Path(__file__).with_name("fx_summary.sql")


def run_summary(as_of: date | str) -> dict:
    """Upsert one row per currency for `as_of`. Re-running updates, never duplicates."""
    as_of = config.to_date(as_of)
    engine = db.get_engine()
    with engine.begin() as conn:
        conn.execute(text(SQL_FILE.read_text()), {"as_of": as_of})
        rows = conn.execute(
            text("SELECT COUNT(*) FROM gold.fx_summary WHERE as_of_date = :d"), {"d": as_of}
        ).scalar()
    if rows == 0:
        raise RuntimeError(f"fx_summary has no rows for {as_of}; is silver.daily_rates empty?")
    logger.info("fx_summary refreshed for %s: %d currencies", as_of, rows)
    return {"as_of": as_of.isoformat(), "summary_rows": int(rows)}
