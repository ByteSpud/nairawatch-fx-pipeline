"""Central configuration.

Everything environment-specific (database credentials, folders) is read from
environment variables, which Docker Compose fills from the `.env` file.
Nothing secret is ever written in the code.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

# --------------------------------------------------------------------------- #
# Business constants
# --------------------------------------------------------------------------- #
CURRENCIES = ("USD", "GBP", "EUR", "CNY")  # the four invoice currencies
TARGET_CURRENCY = "NGN"                     # we want NGN per 1 unit of each
LOOKBACK_DAYS = 60                          # history requested from fawazahmed0

SOURCE_FAWAZ = "fawazahmed0"
SOURCE_ER = "exchangerate_api"
# Lower number wins when two sources report the same date + currency.
SOURCE_PRIORITY = {SOURCE_FAWAZ: 1, SOURCE_ER: 2}

# --------------------------------------------------------------------------- #
# API endpoints
# --------------------------------------------------------------------------- #
FAWAZ_PRIMARY_URL = (
    "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@{date}"
    "/v1/currencies/{base}.json"
)
FAWAZ_FALLBACK_URL = "https://{date}.currency-api.pages.dev/v1/currencies/{base}.json"
ER_LATEST_URL = "https://open.er-api.com/v6/latest/USD"

# --------------------------------------------------------------------------- #
# HTTP behaviour
# --------------------------------------------------------------------------- #
HTTP_TIMEOUT_SECONDS = 15
HTTP_MAX_RETRIES = 3        # attempts per URL
HTTP_BACKOFF_SECONDS = 2    # 2s, 4s, 8s ... between attempts

# --------------------------------------------------------------------------- #
# Cleaning thresholds (documented in README -> "Cleaning decisions")
# --------------------------------------------------------------------------- #
OUTLIER_WINDOW = 7          # rolling-median window (days, centred)
OUTLIER_THRESHOLD = 0.50    # >50% away from the rolling median = invalid
JUMP_THRESHOLD = 0.10       # >10% day-over-day move = flagged "jump"
LONG_GAP_DAYS = 7           # warn when more than 7 consecutive days are filled


# --------------------------------------------------------------------------- #
# Paths (bronze / silver folders live under one data directory)
# --------------------------------------------------------------------------- #
def data_dir() -> Path:
    return Path(os.getenv("NAIRAWATCH_DATA_DIR", "data"))


def bronze_dir() -> Path:
    return data_dir() / "bronze"


def silver_dir() -> Path:
    return data_dir() / "silver"


def schema_file() -> Path:
    return Path(os.getenv("NAIRAWATCH_SCHEMA_FILE", "schema.sql"))


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #
def to_date(value: date | datetime | str) -> date:
    """Accept a date, datetime or 'YYYY-MM-DD' string (what Airflow passes)."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def history_dates(as_of: date | str) -> list[date]:
    """The 60 days *before* `as_of`, oldest first.

    `as_of` itself (today) comes from the second API, so the full series is
    60 history days + today = 61 points. The extra point gives the very first
    day of the 60-day analysis window a previous day to compare against.
    """
    end = to_date(as_of)
    return [end - timedelta(days=n) for n in range(LOOKBACK_DAYS, 0, -1)]


# --------------------------------------------------------------------------- #
# Database connection (credentials come from the environment only)
# --------------------------------------------------------------------------- #
def db_url():
    from sqlalchemy.engine import URL

    required = ["NAIRAWATCH_DB_USER", "NAIRAWATCH_DB_PASSWORD", "NAIRAWATCH_DB_NAME"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            f"Missing environment variables: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )
    return URL.create(
        "postgresql+psycopg2",
        username=os.environ["NAIRAWATCH_DB_USER"],
        password=os.environ["NAIRAWATCH_DB_PASSWORD"],
        host=os.getenv("NAIRAWATCH_DB_HOST", "localhost"),
        port=int(os.getenv("NAIRAWATCH_DB_PORT", "5432")),
        database=os.environ["NAIRAWATCH_DB_NAME"],
    )
