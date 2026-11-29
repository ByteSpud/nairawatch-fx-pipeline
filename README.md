# NairaWatch FX Rate Pipeline

An automated daily pipeline that collects NGN exchange rates for **USD, GBP, EUR and CNY**, cleans and
validates them, stores them in PostgreSQL, and answers five buying-timing questions in SQL.

Built for **NairaWatch Imports**, a Lagos importer that pays suppliers in four currencies and used to check rates
by hand and paste them into Excel. Final capstone for *Data Engineering with 10Alytics*.

**Stack:** Python · Pandas · SQLAlchemy · PostgreSQL 16 · Apache Airflow 2.10 · Docker Compose
**Architecture:** Medallion (Bronze → Silver → Gold) · **Author:** [@ByteSpud](https://github.com/ByteSpud)

---

## 1. Architecture

```mermaid
flowchart LR
    subgraph SRC[Sources]
        A1[fawazahmed0 currency-api<br/>60 days of history<br/>CDN + fallback host]
        A2[ExchangeRate-API<br/>open.er-api.com<br/>today's rate]
    end

    subgraph AF[Airflow DAG: nairawatch_fx_pipeline - daily]
        direction LR
        T1[ingest] --> T2[clean] --> T3[load] --> T4[summary]
    end

    subgraph BR[BRONZE]
        B1[(data/bronze/*.json<br/>raw files, untouched)]
        B2[(bronze.raw_rates)]
    end
    subgraph SI[SILVER]
        S1[(silver.daily_rates<br/>clean, 1 row per day + currency)]
    end
    subgraph GO[GOLD]
        G1[(gold.fx_summary)]
        G2[analysis.sql<br/>5 business questions]
    end

    A1 --> T1
    A2 --> T1
    T1 --> B1
    B1 --> T2
    T2 -->|Pandas rules R01-R10| S1
    T3 --> B2
    T3 --> S1
    S1 --> T4 --> G1
    S1 --> G2
    G1 --> G2

    subgraph DB[PostgreSQL containers]
        NW[(nairawatch-db<br/>project data)]
        AM[(airflow-db<br/>Airflow metadata only)]
    end
    B2 -.-> NW
    S1 -.-> NW
    G1 -.-> NW
    AF -.-> AM
```

### Medallion layers

| Layer | What it holds | Where it lives | Produced by |
|---|---|---|---|
| **Bronze** | Raw API responses exactly as received, plus a flattened copy with nothing fixed | `data/bronze/**/*.json` and `bronze.raw_rates` | `ingest` (+ flatten in `clean`) and `load` |
| **Silver** | Standardised, validated, gap-filled rates; unique per date + currency | `silver.daily_rates` | `clean` and `load` |
| **Gold** | Business-ready per-currency summary | `gold.fx_summary` | `summary` (SQL window functions) |

### Why this design

* **Modular:** each task is its own package (`ingestion/`, `cleaning/`, `loading/`, `summary/`). The DAG file only
  describes order and schedule, so any step can be tested or run on its own (`python -m nairawatch.cli clean`).
* **Safe re-runs:** bronze files are skipped if they already exist, staging CSVs are overwritten, and all database
  writes are `INSERT ... ON CONFLICT DO UPDATE` on the tables' unique keys. Running the same day twice cannot create
  duplicates (there is a test for this).
* **Two separate PostgreSQL containers:** `nairawatch-db` for project data and `airflow-db` for Airflow's own
  metadata, as the brief requires.
* **Credentials only in `.env`:** nothing secret is in the code or in git.

---

## 2. Project structure

```text
nairawatch-fx-pipeline/
├── docker-compose.yml        # one command starts Airflow + both PostgreSQL databases
├── Dockerfile                # Airflow image with our Python dependencies
├── .env.example              # template for credentials (copy to .env, which is git-ignored)
├── requirements.txt
├── schema.sql                # CREATE TABLE statements (bronze / silver / gold)
├── analysis.sql              # answers to the five business questions
├── dags/
│   ├── nairawatch_fx_dag.py  # the DAG: ingest -> clean -> load -> summary, daily
│   └── nairawatch/           # pipeline code, one sub-package per layer
│       ├── config.py         #   settings, thresholds, paths, DB URL from env
│       ├── alerts.py         #   failure alert callback (stretch)
│       ├── cli.py            #   run steps without Airflow
│       ├── ingestion/        #   BRONZE: http_utils, fawaz_client, exchangerate_client, pipeline
│       ├── cleaning/         #   SILVER: flatten, rules (R01-R10), pipeline
│       ├── loading/          #   db (engine + upsert), pipeline
│       └── summary/          #   GOLD: fx_summary.sql + refresh
├── data/
│   ├── bronze/               # raw JSON per date and currency (created at run time)
│   └── silver/               # clean CSV + cleaning_report.json (created at run time)
├── tests/                    # pytest: ingestion, cleaning rules, README-documents-every-rule
├── docs/
│   ├── data_dictionary.md
│   ├── project_structure.md
│   └── screenshots/          # Airflow success + table row counts
└── README.md
```

---

## 3. How to run

**You need:** Docker Desktop running. Nothing else (Python, PostgreSQL and Airflow all run in containers).

```bash
# 1. Get the code
git clone https://github.com/ByteSpud/nairawatch-fx-pipeline.git
cd nairawatch-fx-pipeline

# 2. Create your settings file and change the passwords
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env

# 3. Start everything (first build takes a few minutes)
docker compose up --build
```

1. Open **http://localhost:8080** and log in with `AIRFLOW_ADMIN_USER` / `AIRFLOW_ADMIN_PASSWORD` from your `.env`.
2. The DAG `nairawatch_fx_pipeline` is already switched on and starts by itself. To run it again, press the ▶ button
   → **Trigger DAG**. Watch `ingest → clean → load → summary` turn green.
3. Check the tables and run the analysis:

```bash
# row counts + the five answers
docker compose exec nairawatch-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /sql/analysis.sql'

# or open a SQL prompt
docker compose exec nairawatch-db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

You can also connect pgAdmin/DBeaver to **localhost:5433** (user, password and database from `.env`).
Port 5433 is used on purpose so it does not clash with a PostgreSQL already installed on your computer (5432).

```bash
docker compose down        # stop (data is kept)
docker compose down -v     # stop and delete all data (fresh start)
```

### Run the tests (optional, no Docker needed)

```bash
pip install -r requirements-dev.txt
pytest
```

### Troubleshooting

| Problem | Fix |
|---|---|
| `port is already allocated` on 5433 or 8080 | Change `NAIRAWATCH_DB_HOST_PORT` in `.env` (or stop whatever uses 8080). |
| DAG missing in the UI | Wait about 30 seconds, then refresh. Check `docker compose logs airflow-scheduler`. |
| Changed `.env` but nothing changed | `docker compose up -d --force-recreate` |
| `permission denied` on `data/` (Linux) | Put the output of `id -u` in `AIRFLOW_UID` in `.env`. |
| `ingest` fails on ExchangeRate-API | Its open endpoint is rate-limited; Airflow retries automatically after 2 minutes. |

---

## 4. Data sources and API credit

| API | Used for | Notes |
|---|---|---|
| [fawazahmed0 currency-api](https://github.com/fawazahmed0/exchange-api) | 60 days of history, one file per date and base currency | CDN `cdn.jsdelivr.net`, fallback host `*.currency-api.pages.dev`; some days are missing |
| [ExchangeRate-API open endpoint](https://www.exchangerate-api.com) | Today's latest rate | Updates once a day, rate-limited, so called **once per run** |

**Rates By [Exchange Rate API](https://www.exchangerate-api.com)** - exchange-rate data for today's rate is provided by
exchangerate-api.com (open access endpoint, attribution required).

ExchangeRate-API returns everything per 1 USD, so NGN per GBP/EUR/CNY is a cross-rate:
`NGN per USD ÷ (units of that currency per USD)`. Those rows are marked `is_derived = TRUE` in `bronze.raw_rates`.

The window is **60 history days + today = 61 data points per currency**. The extra day gives the first day of the
60-day analysis window a previous day to compute its percentage change from.

---

## 5. Cleaning decisions (every rule)

All rules live in `dags/nairawatch/cleaning/rules.py`. Every run writes `data/silver/cleaning_report.json`, which shows
how many rows each rule touched. Thresholds are constants in `config.py`.

| ID | Rule | Why |
|---|---|---|
| **R01** | **Standardise currency codes.** Trim spaces, convert to UPPERCASE (`usd` → `USD`), drop any code that is not USD/GBP/EUR/CNY. | The two APIs disagree on case (`usd` vs `USD`); joins and the `CHECK` constraint need one spelling. |
| **R02** | **Standardise dates.** Convert to a real date type; drop unparsable dates and dates outside `[as_of − 60 days, as_of]`. | Dates as text cannot be sorted, filled or compared reliably. |
| **R03** | **Coerce rates to numbers.** Anything non-numeric becomes missing. | Guarantees arithmetic is safe. |
| **R04** | **Flag invalid rates.** Missing, zero, negative or infinite values are marked `is_invalid_raw` and are never used. | An exchange rate must be a positive number. A zero would make every % change and average wrong. |
| **R05** | **Resolve duplicates.** Keep one row per date + currency: a *valid* value beats an invalid one, then **fawazahmed0 beats ExchangeRate-API**. | One consistent historical source; ExchangeRate-API only supplies today (or a day fawazahmed0 lacks). |
| **R06** | **Flag impossible values.** A rate more than **50%** away from its centred 7-day median is treated as invalid. | Catches typos such as an extra zero (x10) that pass the positive check but would wreck volatility. |
| **R07** | **Complete the calendar.** Create a row for every day from the first valid observation to `as_of`. | Gives the analysis one row per day per currency (needed for a true 7-day average). |
| **R08** | **Fill missing days.** *Interior gaps:* linear interpolation between the neighbouring real rates. *Trailing gap (end of series):* carry the last known rate forward. *Before the first observation:* nothing is invented. Filled rows are marked `is_filled` with `fill_method` = `linear` / `ffill`, and `source = 'filled'`. | FX rates are continuous: a missing day sits between its neighbours, so a straight line is the most defensible estimate. At the end, interpolation is impossible without future data, so the last known rate is the honest choice. Gaps longer than 7 days log a warning. |
| **R09** | **Flag sudden jumps.** A day-over-day move above **10%** sets `is_jump`. The row is **kept**. | The naira can really move sharply (devaluations), so a big move is *flagged for review*, not deleted. Impossible values are handled separately by R06. |
| **R10** | **Output contract.** Rates > 0, unique `(rate_date, currency)`, 6 decimal places, ISO dates. The run fails if this is violated. | Protects the database and the analysis from bad data. |

Each `daily_rates` row carries a `quality_flag` (`ok`, `filled_linear`, `filled_ffill`, `invalid_raw`, `jump`, or a
combination such as `invalid_raw+filled_linear`), so any number in the analysis can be traced back to how it was produced.

---

## 6. Database tables

Full column list in [docs/data_dictionary.md](docs/data_dictionary.md); DDL in [schema.sql](schema.sql).

| Table | Layer | Unique key | Purpose |
|---|---|---|---|
| `bronze.raw_rates` | Bronze | `(rate_date, base_currency, source)` | Flattened copy of the raw responses, nothing fixed |
| `silver.daily_rates` | Silver | `(rate_date, currency)` | Clean daily rates |
| `gold.fx_summary` | Gold | `(as_of_date, currency)` | Latest, moving average, best/worst day, volatility per currency |

`search_path` is set to `bronze, silver, gold`, so `SELECT * FROM daily_rates;` works without the schema name.

---

## 7. The five business questions

All five are answered in [analysis.sql](analysis.sql) using window functions (`LAG`, `AVG() OVER`, `ROW_NUMBER`,
`RANK`, `STDDEV_SAMP`).

| # | Question | Technique |
|---|---|---|
| 1 | Weekly movement per currency, last 60 days | `DATE_TRUNC('week')`, `LAG` on weekly close |
| 2 | Best (lowest) and worst (highest) day to buy | `ROW_NUMBER() OVER (PARTITION BY currency ...)` |
| 3 | 7-day moving average; is today above or below? | `AVG() OVER (ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)` |
| 4 | Days with a daily move larger than 2% | `LAG` for the previous day |
| 5 | Most volatile currency | `STDDEV_SAMP` of daily % changes, `RANK` |

> Rates are **NGN per 1 unit** of foreign currency. **Lower = naira stronger = cheaper to buy.**

### Findings

*Results from the run on 2026-11-29 (UTC), covering the last 60 days. Rates are NGN per 1 unit; lower = cheaper to buy.*

| Currency | Best day to buy | Worst day to buy | Latest vs 7-day avg | Days > 2% move | Volatility rank |
|---|---|---|---|---|---|
| USD | 2026-10-06 (1,322.04) | 2026-11-24 (1,367.30) | −0.15% below | 0 | 4 |
| GBP | 2026-10-06 (1,746.94) | 2026-11-05 (1,816.52) | −0.16% below | 0 | 2 |
| EUR | 2026-11-14 (1,479.26) | 2026-11-05 (1,516.40) | −0.33% below | 0 | 1 |
| CNY | 2026-10-06 (197.17) | 2026-11-24 (205.15) | −0.07% below | 0 | 3 |

- All four currencies are slightly below their 7-day average at the latest rate.
- No currency had a daily move larger than 2%.
- EUR has the highest daily volatility (0.44%); CNY has the widest high-to-low range (4.05%).
- The 2026-11-29 rate is carried forward from 2026-11-28 (rule R08) because that day's rate was not yet published when the run happened.

---

## 8. Evidence screenshots

| Airflow: successful DAG run | Tables with row counts |
|---|---|
| ![Airflow success](docs/screenshots/airflow_success.png) | ![Row counts](docs/screenshots/table_row_counts.png) |

---

## 9. Stretch goals included

* **Failure alerts:** `alerts.notify_failure` logs an ERROR and, if `ALERT_WEBHOOK_URL` is set in `.env`, posts to a
  Slack/Discord/Teams webhook when a task fails after all retries.

## 10. Possible next steps

Load into a cloud PostgreSQL instance, replace Pandas with PySpark for larger histories, add data-quality alerts when
`is_jump` or `is_invalid_raw` rows appear, and build a dashboard on top of `gold.fx_summary`.
