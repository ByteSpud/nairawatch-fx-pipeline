# Data dictionary

All rates are **NGN per 1 unit** of the foreign currency (lower = naira stronger).

## bronze.raw_rates - what the APIs said (nothing fixed)

| Column | Type | Meaning |
|---|---|---|
| raw_id | BIGSERIAL PK | Surrogate key |
| rate_date | DATE | Date of the rate |
| base_currency | VARCHAR(10) | Currency **as received** (`usd` from fawazahmed0, `USD` from ExchangeRate-API) |
| source | VARCHAR(40) | `fawazahmed0` or `exchangerate_api` |
| ngn_rate_raw | NUMERIC | NGN per 1 base unit, unvalidated (can be 0, negative or NULL) |
| is_derived | BOOLEAN | TRUE when computed as a cross-rate from ExchangeRate-API's USD-based data |
| source_file | TEXT | Bronze file the row came from |
| ingested_at | TIMESTAMPTZ | When the row was first inserted |

Unique: `(rate_date, base_currency, source)`

## silver.daily_rates - clean, one row per date and currency

| Column | Type | Meaning |
|---|---|---|
| rate_date | DATE | Calendar day (no gaps from the first observation to today) |
| currency | VARCHAR(3) | `USD`, `GBP`, `EUR` or `CNY` |
| ngn_rate | NUMERIC(18,6) | NGN per 1 unit, always > 0 |
| source | VARCHAR(40) | `fawazahmed0`, `exchangerate_api`, or `filled` |
| is_filled | BOOLEAN | Day was missing and was filled (rule R08) |
| fill_method | VARCHAR(10) | `linear`, `ffill` or NULL |
| is_invalid_raw | BOOLEAN | The raw value was zero/negative/missing/impossible (R04, R06) |
| is_jump | BOOLEAN | Day-over-day move above 10% (R09) |
| daily_change_pct | NUMERIC(10,4) | % change from the previous day |
| quality_flag | VARCHAR(80) | `ok` or a `+`-joined list of the flags above |
| loaded_at | TIMESTAMPTZ | Last time the row was written |

Primary key: `(rate_date, currency)`

## gold.fx_summary - one row per as-of date and currency (last 60 days)

| Column | Meaning |
|---|---|
| as_of_date, currency | Primary key |
| period_start, period_end, n_days | The window summarised |
| latest_rate | Rate on period_end |
| ma7_rate, latest_vs_ma7 | 7-day moving average at period_end; `above` / `below` / `equal` |
| min_rate, min_rate_date | Best (cheapest) day to buy |
| max_rate, max_rate_date | Worst (dearest) day to buy |
| avg_rate | Average rate over the window |
| period_change_pct | First day to last day, % |
| volatility_pct | Standard deviation of daily % changes |
| days_move_over_2pct | Count of days with a move larger than 2% |
| volatility_rank | 1 = most volatile |
| updated_at | Last refresh time |

Primary key: `(as_of_date, currency)`
