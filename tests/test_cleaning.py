"""Tests for the cleaning rules (R01-R10) using fake bronze data."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from conftest import AS_OF, ROOT
from nairawatch import config
from nairawatch.cleaning import flatten, rules


def _clean(fake_bronze):
    raw = flatten.build_raw_frame(AS_OF)
    return raw, *rules.clean_rates(raw, AS_OF)


def test_flatten_keeps_raw_values_untouched(fake_bronze):
    raw = flatten.build_raw_frame(AS_OF)
    assert (raw["ngn_rate_raw"] == 0).sum() == 1          # the zero is still a zero
    assert raw["base_currency"].str.islower().all()        # codes not yet standardised
    assert len(raw) == 60 * 4 - 3                          # 3 GBP files are missing


def test_one_row_per_day_per_currency_and_unique_key(fake_bronze):
    _, daily, _ = _clean(fake_bronze)
    assert not daily.duplicated(["rate_date", "currency"]).any()
    assert set(daily["currency"]) == set(config.CURRENCIES)
    assert daily.groupby("currency").size().eq(61).all()   # 60 history days + today (as_of)... filled
    assert (daily["ngn_rate"] > 0).all()
    assert daily["currency"].str.isupper().all()           # R01


def test_missing_days_are_filled_and_flagged(fake_bronze):
    _, daily, _ = _clean(fake_bronze)
    gbp = daily[daily["currency"] == "GBP"]
    filled = gbp[gbp["is_filled"]]
    assert len(filled) >= 3
    assert (filled["fill_method"].isin(["linear", "ffill"])).all()
    # trailing day (today, no second API in this fixture) is carried forward
    assert gbp.iloc[-1]["fill_method"] == "ffill"
    # linear fill lies between its neighbours
    row = filled[filled["fill_method"] == "linear"].iloc[0]
    idx = gbp.index.get_loc(row.name)
    assert min(gbp.iloc[idx - 1]["ngn_rate"], gbp.iloc[idx + 1]["ngn_rate"]) <= row["ngn_rate"] \
        <= max(gbp.iloc[idx - 1]["ngn_rate"], gbp.iloc[idx + 1]["ngn_rate"])


def test_zero_and_impossible_values_are_flagged_and_replaced(fake_bronze):
    _, daily, _ = _clean(fake_bronze)
    eur = daily[daily["currency"] == "EUR"]
    bad = eur[eur["is_invalid_raw"]]
    assert len(bad) == 2                                   # the zero and the x10 value
    assert bad["is_filled"].all()                          # both replaced by a defensible fill
    assert eur["ngn_rate"].max() < 2000                    # the x10 value did not survive


def test_genuine_jump_is_flagged_but_kept(fake_bronze):
    _, daily, _ = _clean(fake_bronze)
    cny = daily[daily["currency"] == "CNY"]
    jumps = cny[cny["is_jump"]]
    assert len(jumps) == 0 or (jumps["daily_change_pct"].abs() > 10).all()
    # a +3% move is under the 10% jump threshold, so it is kept as a normal row
    assert (cny["daily_change_pct"].abs() > 2).any()


def test_duplicate_sources_prefer_fawaz_and_valid_values():
    raw = pd.DataFrame([
        {"rate_date": "2026-11-20", "base_currency": "usd", "source": "exchangerate_api", "ngn_rate_raw": 1450.0, "is_derived": False, "source_file": "x"},
        {"rate_date": "2026-11-20", "base_currency": "usd", "source": "fawazahmed0", "ngn_rate_raw": 1449.0, "is_derived": False, "source_file": "y"},
        {"rate_date": "2026-11-21", "base_currency": " USD ", "source": "fawazahmed0", "ngn_rate_raw": -5, "is_derived": False, "source_file": "y"},
        {"rate_date": "2026-11-21", "base_currency": "usd", "source": "exchangerate_api", "ngn_rate_raw": 1451.0, "is_derived": False, "source_file": "x"},
        {"rate_date": "2026-11-22", "base_currency": "xyz", "source": "fawazahmed0", "ngn_rate_raw": 1.0, "is_derived": False, "source_file": "x"},
    ])
    log = rules.RuleLog()
    out = rules.resolve_duplicates(rules.standardise(raw, AS_OF, log), log)
    out = out.set_index("rate_date")["ngn_rate"]
    assert out[pd.Timestamp("2026-11-20")] == 1449.0       # fawaz beats ER-API
    assert out[pd.Timestamp("2026-11-21")] == 1451.0       # valid beats invalid
    assert len(out) == 2                                   # unknown code 'XYZ' dropped (R01)


def test_every_rule_is_documented_in_the_readme():
    readme = (ROOT / "README.md").read_text()
    missing = [rule for rule in rules.RULES if rule not in readme]
    assert not missing, f"README is missing rules: {missing}"


def test_run_clean_writes_staged_files(fake_bronze, data_dir):
    from nairawatch.cleaning import run_clean

    summary = run_clean(AS_OF)
    assert (data_dir / "bronze" / "raw_rates.csv").exists()
    assert (data_dir / "silver" / "daily_rates.csv").exists()
    report = json.loads((data_dir / "silver" / "cleaning_report.json").read_text())
    assert {entry["rule"] for entry in report["rules"]} >= {"R01", "R04", "R07", "R08", "R10"}
    assert summary["clean_rows"] == 4 * 61
