-- =============================================================================
-- NairaWatch - SQL analysis  (PostgreSQL)
-- Answers the five questions finance asked. Reads silver.daily_rates.
--
-- Run it:
--   docker compose exec nairawatch-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /sql/analysis.sql'
--
-- Reading the numbers: every rate is NAIRA PER 1 UNIT of the foreign currency.
--   LOWER  rate = naira is STRONGER = CHEAPER to buy the currency  -> best day to buy
--   HIGHER rate = naira is WEAKER   = DEARER  to buy the currency  -> worst day to buy
--
-- "Last 60 days" = the 60 calendar days ending on the most recent date in the table.
-- Each query reads one extra earlier day only where it needs a previous day to compare with.
-- =============================================================================


-- -----------------------------------------------------------------------------
-- Q1. How did each currency move against the naira, week by week, over the last 60 days?
--     Weeks start on Monday. The first and last weeks may be partial (see days_in_week).
--     week_close_change_pct = this week's closing rate vs the previous week's closing rate.
-- -----------------------------------------------------------------------------
WITH latest AS (
    SELECT MAX(rate_date) AS max_date FROM silver.daily_rates
),
recent AS (
    SELECT d.currency, d.rate_date, d.ngn_rate,
           DATE_TRUNC('week', d.rate_date)::date AS week_start
    FROM silver.daily_rates d
    CROSS JOIN latest l
    WHERE d.rate_date >= l.max_date - 59
),
weekly AS (
    SELECT currency,
           week_start,
           COUNT(*)                                          AS days_in_week,
           (ARRAY_AGG(ngn_rate ORDER BY rate_date ASC))[1]   AS week_open,
           (ARRAY_AGG(ngn_rate ORDER BY rate_date DESC))[1]  AS week_close,
           ROUND(AVG(ngn_rate), 2)                           AS week_avg,
           MIN(ngn_rate)                                     AS week_low,
           MAX(ngn_rate)                                     AS week_high
    FROM recent
    GROUP BY currency, week_start
)
SELECT currency,
       week_start,
       days_in_week,
       week_open,
       week_close,
       week_avg,
       week_low,
       week_high,
       ROUND((week_close / LAG(week_close) OVER (PARTITION BY currency ORDER BY week_start) - 1) * 100, 2)
           AS week_close_change_pct
FROM weekly
ORDER BY currency, week_start;


-- -----------------------------------------------------------------------------
-- Q2. Which day was the best (lowest) and worst (highest) day to buy each currency?
--     Ties go to the most recent date.
-- -----------------------------------------------------------------------------
WITH latest AS (
    SELECT MAX(rate_date) AS max_date FROM silver.daily_rates
),
recent AS (
    SELECT d.currency, d.rate_date, d.ngn_rate
    FROM silver.daily_rates d
    CROSS JOIN latest l
    WHERE d.rate_date >= l.max_date - 59
),
ranked AS (
    SELECT currency, rate_date, ngn_rate,
           ROW_NUMBER() OVER (PARTITION BY currency ORDER BY ngn_rate ASC,  rate_date DESC) AS rn_low,
           ROW_NUMBER() OVER (PARTITION BY currency ORDER BY ngn_rate DESC, rate_date DESC) AS rn_high
    FROM recent
)
SELECT lo.currency,
       lo.rate_date  AS best_day_to_buy,
       lo.ngn_rate   AS lowest_rate,
       hi.rate_date  AS worst_day_to_buy,
       hi.ngn_rate   AS highest_rate,
       ROUND((hi.ngn_rate / lo.ngn_rate - 1) * 100, 2) AS cost_difference_pct   -- extra naira paid on the worst day
FROM ranked lo
JOIN ranked hi ON hi.currency = lo.currency AND hi.rn_high = 1
WHERE lo.rn_low = 1
ORDER BY lo.currency;


-- -----------------------------------------------------------------------------
-- Q3. What is the 7-day moving average per currency, and is today's rate above or below it?
--     daily_rates holds a complete calendar (gaps are filled), so 7 rows = 7 days.
-- Q3a. Today's answer: one row per currency.
-- -----------------------------------------------------------------------------
WITH ma AS (
    SELECT currency, rate_date, ngn_rate,
           AVG(ngn_rate) OVER w AS ma7,
           COUNT(*)      OVER w AS days_in_average,
           ROW_NUMBER()  OVER (PARTITION BY currency ORDER BY rate_date DESC) AS recency
    FROM silver.daily_rates
    WINDOW w AS (PARTITION BY currency ORDER BY rate_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
)
SELECT currency,
       rate_date                          AS latest_date,
       ngn_rate                           AS latest_rate,
       ROUND(ma7, 2)                      AS ma7_rate,
       ROUND((ngn_rate / ma7 - 1) * 100, 2) AS pct_vs_ma7,
       CASE WHEN ngn_rate > ma7 THEN 'ABOVE average (naira weaker - dearer to buy)'
            WHEN ngn_rate < ma7 THEN 'BELOW average (naira stronger - cheaper to buy)'
            ELSE 'EQUAL to average' END   AS signal
FROM ma
WHERE recency = 1 AND days_in_average = 7
ORDER BY currency;

-- Q3b. The full 60-day series behind it (for charting).
WITH ma AS (
    SELECT currency, rate_date, ngn_rate,
           AVG(ngn_rate) OVER w AS ma7,
           COUNT(*)      OVER w AS days_in_average
    FROM silver.daily_rates
    WINDOW w AS (PARTITION BY currency ORDER BY rate_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
),
latest AS (
    SELECT MAX(rate_date) AS max_date FROM silver.daily_rates
)
SELECT m.currency,
       m.rate_date,
       m.ngn_rate,
       ROUND(m.ma7, 2) AS ma7_rate,
       CASE WHEN m.ngn_rate > m.ma7 THEN 'above' WHEN m.ngn_rate < m.ma7 THEN 'below' ELSE 'equal' END AS vs_ma7
FROM ma m
CROSS JOIN latest l
WHERE m.days_in_average = 7
  AND m.rate_date >= l.max_date - 59
ORDER BY m.currency, m.rate_date;


-- -----------------------------------------------------------------------------
-- Q4. Which days had a daily move larger than 2%, and for which currencies?
--     LAG() looks at the previous day (including the day before the 60-day window).
-- -----------------------------------------------------------------------------
WITH moves AS (
    SELECT currency, rate_date, ngn_rate,
           LAG(ngn_rate) OVER (PARTITION BY currency ORDER BY rate_date) AS prev_rate
    FROM silver.daily_rates
),
latest AS (
    SELECT MAX(rate_date) AS max_date FROM silver.daily_rates
)
SELECT m.rate_date,
       m.currency,
       m.prev_rate,
       m.ngn_rate,
       ROUND((m.ngn_rate / m.prev_rate - 1) * 100, 2) AS daily_change_pct,
       CASE WHEN m.ngn_rate > m.prev_rate THEN 'naira weakened' ELSE 'naira strengthened' END AS direction
FROM moves m
CROSS JOIN latest l
WHERE m.prev_rate IS NOT NULL
  AND m.rate_date >= l.max_date - 59
  AND ABS(m.ngn_rate / m.prev_rate - 1) > 0.02
ORDER BY m.rate_date, m.currency;


-- -----------------------------------------------------------------------------
-- Q5. Which currency has been the most volatile over the period?
--     Volatility = standard deviation of the daily % changes (rank 1 = most volatile).
--     range_pct (high vs low) and the count of >2% days are shown for context.
-- -----------------------------------------------------------------------------
WITH moves AS (
    SELECT currency, rate_date, ngn_rate,
           ngn_rate / LAG(ngn_rate) OVER (PARTITION BY currency ORDER BY rate_date) - 1 AS daily_ret
    FROM silver.daily_rates
),
latest AS (
    SELECT MAX(rate_date) AS max_date FROM silver.daily_rates
),
period AS (
    SELECT m.* FROM moves m CROSS JOIN latest l
    WHERE m.rate_date >= l.max_date - 59
)
SELECT RANK() OVER (ORDER BY STDDEV_SAMP(daily_ret) DESC) AS volatility_rank,
       currency,
       ROUND(STDDEV_SAMP(daily_ret) * 100, 4)             AS daily_volatility_pct,
       ROUND((MAX(ngn_rate) / MIN(ngn_rate) - 1) * 100, 2) AS range_pct,
       COUNT(*) FILTER (WHERE ABS(daily_ret) > 0.02)      AS days_over_2pct
FROM period
GROUP BY currency
ORDER BY volatility_rank;


-- -----------------------------------------------------------------------------
-- Appendix: row counts for every table (used for the "tables with row counts" screenshot)
-- -----------------------------------------------------------------------------
SELECT 'bronze.raw_rates'   AS table_name, COUNT(*) AS row_count FROM bronze.raw_rates
UNION ALL
SELECT 'silver.daily_rates', COUNT(*) FROM silver.daily_rates
UNION ALL
SELECT 'gold.fx_summary',    COUNT(*) FROM gold.fx_summary
ORDER BY table_name;
