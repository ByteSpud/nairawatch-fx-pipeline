"""Clean task: bronze JSON -> flattened raw table -> silver daily_rates (CSV)."""
from __future__ import annotations

import json
import logging
from datetime import date

from nairawatch import config
from nairawatch.cleaning import flatten, rules

logger = logging.getLogger(__name__)

DATE_FORMAT = "%Y-%m-%d"


def run_clean(as_of: date | str) -> dict:
    """Read bronze files, apply rules R01-R10, write staged CSVs for the load task.

    Outputs (overwritten each run, so re-running is safe):
        data/bronze/raw_rates.csv        - flattened, *unchanged* values
        data/silver/daily_rates.csv      - cleaned, one row per date + currency
        data/silver/cleaning_report.json - what each rule did on this run
    """
    as_of = config.to_date(as_of)
    config.bronze_dir().mkdir(parents=True, exist_ok=True)
    config.silver_dir().mkdir(parents=True, exist_ok=True)

    raw = flatten.build_raw_frame(as_of)
    if raw.empty:
        raise RuntimeError("No bronze files found - did the ingest task run?")
    raw.to_csv(config.bronze_dir() / "raw_rates.csv", index=False)

    daily, log = rules.clean_rates(raw, as_of)
    if daily.empty:
        raise RuntimeError("Cleaning produced no rows - see the rule log above.")
    daily.to_csv(config.silver_dir() / "daily_rates.csv", index=False, date_format=DATE_FORMAT)

    summary = {
        "as_of": as_of.isoformat(),
        "raw_rows": int(len(raw)),
        "clean_rows": int(len(daily)),
        "filled_rows": int(daily["is_filled"].sum()),
        "invalid_rows": int(daily["is_invalid_raw"].sum()),
        "jump_rows": int(daily["is_jump"].sum()),
        "rules": log.as_list(),
    }
    (config.silver_dir() / "cleaning_report.json").write_text(json.dumps(summary, indent=2))
    logger.info("Clean summary: %s", {k: v for k, v in summary.items() if k != "rules"})
    return {k: v for k, v in summary.items() if k != "rules"}
