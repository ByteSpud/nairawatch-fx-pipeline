-- Rebuild gold.fx_summary for one as_of_date (bind parameter :as_of).
-- Window = the last 60 days up to as_of. One extra earlier day is read only so
-- the first day of the window has a previous day to compute its % change from.
-- Idempotent: ON CONFLICT updates the existing (as_of_date, currency) row.
WITH bounds AS (
    SELECT CAST(:as_of AS date)      AS period_end,
           CAST(:as_of AS date) - 59 AS period_start
),
base AS (
    SELECT d.currency,
           d.rate_date,
           d.ngn_rate,
           d.ngn_rate / NULLIF(LAG(d.ngn_rate) OVER (PARTITION BY d.currency ORDER BY d.rate_date), 0) - 1 AS daily_ret
    FROM silver.daily_rates d
    CROSS JOIN bounds b
    WHERE d.rate_date BETWEEN b.period_start - 1 AND b.period_end
),
windowed AS (
    SELECT currency, rate_date, ngn_rate, daily_ret,
           AVG(ngn_rate) OVER w7 AS ma7,
           COUNT(*)      OVER w7 AS n7
    FROM base
    WINDOW w7 AS (PARTITION BY currency ORDER BY rate_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
),
period AS (
    SELECT w.* FROM windowed w CROSS JOIN bounds b WHERE w.rate_date >= b.period_start
),
agg AS (
    SELECT currency,
           MIN(rate_date)                                      AS period_start,
           MAX(rate_date)                                      AS period_end,
           COUNT(*)                                            AS n_days,
           AVG(ngn_rate)                                       AS avg_rate,
           STDDEV_SAMP(daily_ret) * 100                        AS volatility_pct,
           COUNT(*) FILTER (WHERE ABS(daily_ret) > 0.02)       AS days_move_over_2pct
    FROM period
    GROUP BY currency
),
first_day AS (
    SELECT DISTINCT ON (currency) currency, ngn_rate AS first_rate
    FROM period ORDER BY currency, rate_date ASC
),
last_day AS (
    SELECT DISTINCT ON (currency) currency, ngn_rate AS latest_rate,
           CASE WHEN n7 = 7 THEN ma7 END AS ma7_rate
    FROM period ORDER BY currency, rate_date DESC
),
lowest AS (
    SELECT DISTINCT ON (currency) currency, ngn_rate AS min_rate, rate_date AS min_rate_date
    FROM period ORDER BY currency, ngn_rate ASC, rate_date DESC
),
highest AS (
    SELECT DISTINCT ON (currency) currency, ngn_rate AS max_rate, rate_date AS max_rate_date
    FROM period ORDER BY currency, ngn_rate DESC, rate_date DESC
)
INSERT INTO gold.fx_summary (
    as_of_date, currency, period_start, period_end, n_days, latest_rate, ma7_rate,
    latest_vs_ma7, min_rate, min_rate_date, max_rate, max_rate_date, avg_rate,
    period_change_pct, volatility_pct, days_move_over_2pct, volatility_rank, updated_at
)
SELECT CAST(:as_of AS date),
       a.currency, a.period_start, a.period_end, a.n_days,
       l.latest_rate,
       ROUND(l.ma7_rate, 6),
       CASE WHEN l.ma7_rate IS NULL THEN NULL
            WHEN l.latest_rate > l.ma7_rate THEN 'above'
            WHEN l.latest_rate < l.ma7_rate THEN 'below'
            ELSE 'equal' END,
       lo.min_rate, lo.min_rate_date, hi.max_rate, hi.max_rate_date,
       ROUND(a.avg_rate, 6),
       ROUND((l.latest_rate / f.first_rate - 1) * 100, 4),
       ROUND(a.volatility_pct, 4),
       a.days_move_over_2pct,
       RANK() OVER (ORDER BY a.volatility_pct DESC NULLS LAST),
       now()
FROM agg a
JOIN first_day f  USING (currency)
JOIN last_day  l  USING (currency)
JOIN lowest    lo USING (currency)
JOIN highest   hi USING (currency)
ON CONFLICT (as_of_date, currency) DO UPDATE SET
    period_start = EXCLUDED.period_start,
    period_end = EXCLUDED.period_end,
    n_days = EXCLUDED.n_days,
    latest_rate = EXCLUDED.latest_rate,
    ma7_rate = EXCLUDED.ma7_rate,
    latest_vs_ma7 = EXCLUDED.latest_vs_ma7,
    min_rate = EXCLUDED.min_rate,
    min_rate_date = EXCLUDED.min_rate_date,
    max_rate = EXCLUDED.max_rate,
    max_rate_date = EXCLUDED.max_rate_date,
    avg_rate = EXCLUDED.avg_rate,
    period_change_pct = EXCLUDED.period_change_pct,
    volatility_pct = EXCLUDED.volatility_pct,
    days_move_over_2pct = EXCLUDED.days_move_over_2pct,
    volatility_rank = EXCLUDED.volatility_rank,
    updated_at = now();
