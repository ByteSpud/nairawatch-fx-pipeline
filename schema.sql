-- =============================================================================
-- NairaWatch schema  (PostgreSQL 16)  -  medallion architecture
--
--   bronze.raw_rates   exactly what the APIs said (flattened, nothing fixed)
--   silver.daily_rates cleaned: one row per date + currency
--   gold.fx_summary    business-ready per-currency summary
--
-- Safe to run many times: everything uses IF NOT EXISTS.
-- Runs automatically the first time the nairawatch-db container starts, and the
-- Airflow load task runs it again (harmlessly) before every load.
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

-- ---------------------------------------------------------------------------
-- BRONZE: raw_rates
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bronze.raw_rates (
    raw_id         BIGSERIAL    PRIMARY KEY,
    rate_date      DATE         NOT NULL,
    base_currency  VARCHAR(10)  NOT NULL,          -- as received: 'usd' (fawaz) or 'USD' (ER-API)
    source         VARCHAR(40)  NOT NULL,          -- 'fawazahmed0' | 'exchangerate_api'
    ngn_rate_raw   NUMERIC,                        -- NGN per 1 base unit, unvalidated (may be 0, negative, NULL)
    is_derived     BOOLEAN      NOT NULL DEFAULT FALSE,  -- TRUE = cross-rate computed from USD-based ER-API data
    source_file    TEXT,                           -- bronze file this row came from
    ingested_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_raw_rates UNIQUE (rate_date, base_currency, source)
);

-- ---------------------------------------------------------------------------
-- SILVER: daily_rates  (unique key = rate_date + currency)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.daily_rates (
    rate_date         DATE          NOT NULL,
    currency          VARCHAR(3)    NOT NULL CHECK (currency IN ('USD', 'GBP', 'EUR', 'CNY')),
    ngn_rate          NUMERIC(18,6) NOT NULL CHECK (ngn_rate > 0),   -- NGN per 1 unit of currency
    source            VARCHAR(40)   NOT NULL,                        -- fawazahmed0 | exchangerate_api | filled
    is_filled         BOOLEAN       NOT NULL DEFAULT FALSE,          -- day was missing and was filled (R08)
    fill_method       VARCHAR(10),                                   -- 'linear' | 'ffill' | NULL
    is_invalid_raw    BOOLEAN       NOT NULL DEFAULT FALSE,          -- raw value was zero/negative/impossible (R04, R06)
    is_jump           BOOLEAN       NOT NULL DEFAULT FALSE,          -- |day-over-day move| > 10% (R09)
    daily_change_pct  NUMERIC(10,4),                                 -- % change vs previous day
    quality_flag      VARCHAR(80)   NOT NULL DEFAULT 'ok',
    loaded_at         TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (rate_date, currency)
);
CREATE INDEX IF NOT EXISTS idx_daily_rates_currency_date
    ON silver.daily_rates (currency, rate_date);

-- ---------------------------------------------------------------------------
-- GOLD: fx_summary  (one row per as_of_date + currency)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gold.fx_summary (
    as_of_date            DATE          NOT NULL,
    currency              VARCHAR(3)    NOT NULL,
    period_start          DATE          NOT NULL,
    period_end            DATE          NOT NULL,
    n_days                INTEGER       NOT NULL,
    latest_rate           NUMERIC(18,6) NOT NULL,
    ma7_rate              NUMERIC(18,6),                -- 7-day moving average at period_end
    latest_vs_ma7         VARCHAR(10),                  -- 'above' | 'below' | 'equal'
    min_rate              NUMERIC(18,6) NOT NULL,       -- best (cheapest) day to buy
    min_rate_date         DATE          NOT NULL,
    max_rate              NUMERIC(18,6) NOT NULL,       -- worst (dearest) day to buy
    max_rate_date         DATE          NOT NULL,
    avg_rate              NUMERIC(18,6) NOT NULL,
    period_change_pct     NUMERIC(10,4),                -- first day -> last day
    volatility_pct        NUMERIC(10,4),                -- std-dev of daily % changes
    days_move_over_2pct   INTEGER       NOT NULL DEFAULT 0,
    volatility_rank       INTEGER,                      -- 1 = most volatile
    updated_at            TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (as_of_date, currency)
);

-- Let `SELECT * FROM daily_rates;` work without typing the schema.
DO $$
BEGIN
    EXECUTE 'ALTER DATABASE ' || quote_ident(current_database())
         || ' SET search_path = bronze, silver, gold, public';
END
$$;
