"""Load task: staged CSVs -> bronze.raw_rates and silver.daily_rates."""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd
from sqlalchemy import text

from nairawatch import config
from nairawatch.loading import db

logger = logging.getLogger(__name__)


def run_load(as_of: date | str) -> dict:
    """Upsert the staged data. Same day twice = same rows, no duplicates."""
    as_of = config.to_date(as_of)
    raw_csv = config.bronze_dir() / "raw_rates.csv"
    daily_csv = config.silver_dir() / "daily_rates.csv"
    for path in (raw_csv, daily_csv):
        if not path.exists():
            raise FileNotFoundError(f"{path} not found - did the clean task run?")

    raw = pd.read_csv(raw_csv, parse_dates=["rate_date"])
    daily = pd.read_csv(daily_csv, parse_dates=["rate_date"])
    daily["fill_method"] = daily["fill_method"].astype(object).where(daily["fill_method"].notna(), None)

    engine = db.get_engine()
    db.ensure_schema(engine)

    raw_n = db.upsert(
        engine, "bronze", "raw_rates", raw.to_dict("records"),
        conflict_cols=["rate_date", "base_currency", "source"],
        update_cols=["ngn_rate_raw", "is_derived", "source_file"],
    )
    daily_n = db.upsert(
        engine, "silver", "daily_rates", daily.to_dict("records"),
        conflict_cols=["rate_date", "currency"],
        update_cols=[
            "ngn_rate", "source", "is_filled", "fill_method", "is_invalid_raw",
            "is_jump", "daily_change_pct", "quality_flag",
        ],
        touch_col="loaded_at",
    )

    with engine.connect() as conn:
        totals = {
            "raw_rates_total": conn.execute(text("SELECT COUNT(*) FROM bronze.raw_rates")).scalar(),
            "daily_rates_total": conn.execute(text("SELECT COUNT(*) FROM silver.daily_rates")).scalar(),
        }
    summary = {"as_of": as_of.isoformat(), "raw_rows_upserted": raw_n, "daily_rows_upserted": daily_n, **totals}
    logger.info("Load summary: %s", summary)
    return summary
