"""Cleaning & validation rules (R01-R10).

Each rule is a small, named step so it can be explained, tested and documented.
`RULES` below is the single source of truth - the README table mirrors it and a
test fails if the README forgets a rule.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd

from nairawatch import config

logger = logging.getLogger(__name__)

RULES: dict[str, str] = {
    "R01": "Standardise currency codes: trim + UPPERCASE; drop codes outside USD/GBP/EUR/CNY.",
    "R02": "Standardise dates: convert to a real date type; drop unparsable dates and dates outside [as_of-60d, as_of].",
    "R03": "Coerce rates to numbers; anything non-numeric becomes missing.",
    "R04": "Flag invalid rates: missing, zero, negative or infinite are marked is_invalid_raw and never used.",
    "R05": "Resolve duplicates: one row per date + currency; valid beats invalid, then fawazahmed0 beats ExchangeRate-API.",
    "R06": "Flag impossible values: a rate more than 50% away from its centred 7-day median is treated as invalid.",
    "R07": "Complete the calendar: one row for every day from the first valid observation to as_of.",
    "R08": "Fill missing days: linear interpolation between neighbours; carry the last rate forward at the end; never invent history before the first observation.",
    "R09": "Flag sudden jumps: a day-over-day move above 10% is flagged is_jump (kept, because the naira can genuinely move).",
    "R10": "Output contract: rates > 0, unique (rate_date, currency), 6 decimal places, ISO dates.",
}


class RuleLog:
    """Counts what every rule did on this run (saved next to the silver data)."""

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def add(self, rule: str, affected: int, note: str = "") -> None:
        self.entries.append({"rule": rule, "rows_affected": int(affected), "note": note})
        logger.info("%s affected %d row(s) %s", rule, affected, note)

    def as_list(self) -> list[dict]:
        return self.entries


# --------------------------------------------------------------------------- #
# Rules that work on the whole frame
# --------------------------------------------------------------------------- #
def standardise(raw: pd.DataFrame, as_of: date, log: RuleLog) -> pd.DataFrame:
    """R01 - R04."""
    df = raw.copy()

    # R01 currency codes
    df["currency"] = df["base_currency"].astype("string").str.strip().str.upper()
    unknown = ~df["currency"].isin(config.CURRENCIES)
    log.add("R01", unknown.sum(), "rows with an unexpected currency code dropped")
    df = df[~unknown].copy()
    df["currency"] = df["currency"].astype(str)

    # R02 dates
    df["rate_date"] = pd.to_datetime(df["rate_date"], errors="coerce").dt.normalize()
    start = pd.Timestamp(as_of - timedelta(days=config.LOOKBACK_DAYS))
    bad_date = df["rate_date"].isna() | (df["rate_date"] < start) | (df["rate_date"] > pd.Timestamp(as_of))
    log.add("R02", bad_date.sum(), "unparsable or out-of-window dates dropped")
    df = df[~bad_date].copy()

    # R03 numeric
    before_null = df["ngn_rate_raw"].isna()
    df["ngn_rate"] = pd.to_numeric(df["ngn_rate_raw"], errors="coerce").astype(float)
    log.add("R03", (df["ngn_rate"].isna() & ~before_null).sum(), "non-numeric rates set to missing")

    # R04 invalid values
    valid = np.isfinite(df["ngn_rate"]) & (df["ngn_rate"] > 0)
    df["is_invalid_raw"] = ~valid
    log.add("R04", (~valid).sum(), "missing / zero / negative / infinite rates flagged")
    return df[["rate_date", "currency", "ngn_rate", "source", "is_invalid_raw"]]


def resolve_duplicates(df: pd.DataFrame, log: RuleLog) -> pd.DataFrame:
    """R05 - one row per (date, currency): valid first, then source priority."""
    df = df.copy()
    df["_priority"] = df["source"].map(config.SOURCE_PRIORITY).fillna(99)
    df = df.sort_values(["currency", "rate_date", "is_invalid_raw", "_priority"])
    dupes = df.duplicated(["currency", "rate_date"], keep="first")
    log.add("R05", dupes.sum(), "duplicate date+currency rows removed")
    df = df[~dupes].drop(columns="_priority")
    # an invalid value is never used, even if it is the only row we have
    df.loc[df["is_invalid_raw"], "ngn_rate"] = np.nan
    return df


# --------------------------------------------------------------------------- #
# Rules that work on one currency at a time
# --------------------------------------------------------------------------- #
def _longest_run(mask: pd.Series) -> int:
    """Longest streak of consecutive True values."""
    if not mask.any():
        return 0
    groups = (mask != mask.shift()).cumsum()
    return int(mask.groupby(groups).sum().max())


def clean_series(
    currency: str, group: pd.DataFrame, as_of: date, log: RuleLog
) -> pd.DataFrame | None:
    """R06 - R09 for a single currency."""
    g = group.set_index("rate_date").sort_index()
    rate = g["ngn_rate"].astype(float)
    invalid = g["is_invalid_raw"].astype(bool)
    source = g["source"].astype(object)

    # R06 impossible values vs rolling median
    median = rate.rolling(config.OUTLIER_WINDOW, center=True, min_periods=3).median()
    outlier = ((rate / median) - 1).abs() > config.OUTLIER_THRESHOLD
    outlier = outlier.fillna(False).astype(bool)
    if outlier.any():
        log.add("R06", outlier.sum(), f"{currency}: {list(rate.index[outlier].strftime('%Y-%m-%d'))}")
    rate = rate.mask(outlier)
    invalid = invalid | outlier

    first_valid = rate.first_valid_index()
    if first_valid is None:
        log.add("R07", 0, f"{currency}: NO valid observation - currency skipped")
        return None

    # R07 complete calendar (starts at the first valid observation)
    calendar = pd.date_range(first_valid, pd.Timestamp(as_of), freq="D", name="rate_date")
    rate = rate.reindex(calendar)
    invalid = invalid.reindex(calendar, fill_value=False).astype(bool)
    source = source.reindex(calendar)
    missing = rate.isna()
    log.add("R07", missing.sum(), f"{currency}: calendar days without a usable rate")
    longest = _longest_run(missing)
    if longest > config.LONG_GAP_DAYS:
        logger.warning("%s: %d consecutive days filled - check the source", currency, longest)

    # R08 fill: linear inside, carry forward at the end, nothing before the start
    interpolated = rate.interpolate(method="linear", limit_area="inside")
    filled_linear = missing & interpolated.notna()
    filled = interpolated.ffill()
    filled_ffill = missing & ~filled_linear
    log.add("R08", missing.sum(), f"{currency}: {int(filled_linear.sum())} linear, {int(filled_ffill.sum())} forward-fill")

    # R09 sudden jumps (day-over-day on the final series)
    change = filled / filled.shift(1) - 1
    jump = (change.abs() > config.JUMP_THRESHOLD).fillna(False)
    if jump.any():
        log.add("R09", jump.sum(), f"{currency}: {list(calendar[jump].strftime('%Y-%m-%d'))}")

    fill_method = pd.Series(np.where(filled_linear, "linear", np.where(filled_ffill, "ffill", "")), index=calendar)
    flags = []
    for inv, fl, ff, jp in zip(invalid, filled_linear, filled_ffill, jump):
        tags = (["invalid_raw"] if inv else []) + (["filled_linear"] if fl else []) \
            + (["filled_ffill"] if ff else []) + (["jump"] if jp else [])
        flags.append("+".join(tags) if tags else "ok")

    out = pd.DataFrame({
        "rate_date": calendar,
        "currency": currency,
        "ngn_rate": filled.round(6).to_numpy(),
        "source": np.where(missing, "filled", source.fillna("filled")),
        "is_filled": missing.to_numpy(),
        "fill_method": fill_method.replace("", None).to_numpy(),
        "is_invalid_raw": invalid.to_numpy(),
        "is_jump": jump.to_numpy(),
        "daily_change_pct": (change * 100).round(4).to_numpy(),
        "quality_flag": flags,
    })
    return out


def clean_rates(raw: pd.DataFrame, as_of: date | str) -> tuple[pd.DataFrame, RuleLog]:
    """Run R01-R10 and return (daily_rates frame, per-rule log)."""
    as_of = config.to_date(as_of)
    log = RuleLog()
    df = resolve_duplicates(standardise(raw, as_of, log), log)

    parts = []
    for currency in config.CURRENCIES:
        group = df[df["currency"] == currency]
        if group.empty:
            log.add("R07", 0, f"{currency}: no rows received - currency skipped")
            continue
        series = clean_series(currency, group, as_of, log)
        if series is not None:
            parts.append(series)

    columns = [
        "rate_date", "currency", "ngn_rate", "source", "is_filled", "fill_method",
        "is_invalid_raw", "is_jump", "daily_change_pct", "quality_flag",
    ]
    if not parts:
        return pd.DataFrame(columns=columns), log
    out = pd.concat(parts, ignore_index=True).sort_values(["currency", "rate_date"]).reset_index(drop=True)

    # R10 output contract
    assert (out["ngn_rate"] > 0).all(), "R10 violated: non-positive rate in output"
    assert not out.duplicated(["rate_date", "currency"]).any(), "R10 violated: duplicate key"
    log.add("R10", len(out), "rows written (rates > 0, unique key)")
    return out[columns], log
