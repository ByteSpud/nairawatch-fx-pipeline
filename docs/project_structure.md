# Project structure

```text
nairawatch-fx-pipeline/
├── docker-compose.yml        # Airflow + nairawatch-db + airflow-db, one command
├── Dockerfile                # Airflow image + Python dependencies
├── .env.example              # credentials template (real .env is git-ignored)
├── requirements.txt
├── schema.sql                # CREATE TABLE: bronze.raw_rates, silver.daily_rates, gold.fx_summary
├── analysis.sql              # the five business questions
├── dags/
│   ├── nairawatch_fx_dag.py  # DAG: ingest >> clean >> load >> summary (daily)
│   └── nairawatch/
│       ├── config.py
│       ├── alerts.py
│       ├── cli.py
│       ├── ingestion/        # BRONZE
│       │   ├── http_utils.py         timeout + retry + backoff
│       │   ├── fawaz_client.py       60-day history, CDN + fallback host
│       │   ├── exchangerate_client.py  today's rate, once per run
│       │   └── pipeline.py
│       ├── cleaning/         # SILVER
│       │   ├── flatten.py            JSON -> one row per date + currency
│       │   ├── rules.py              rules R01-R10
│       │   └── pipeline.py
│       ├── loading/
│       │   ├── db.py                 engine, schema bootstrap, idempotent upsert
│       │   └── pipeline.py
│       └── summary/          # GOLD
│           ├── fx_summary.sql
│           └── refresh.py
├── data/
│   ├── bronze/               # raw JSON (generated)
│   └── silver/               # clean CSV (generated)
├── tests/
├── docs/
│   ├── data_dictionary.md
│   └── screenshots/
└── README.md
```

## How it maps to the brief

| Brief requirement | Where it is |
|---|---|
| 1. Ingest (requests, timeout, retry, log failures, raw files untouched, 2nd API for today) | `dags/nairawatch/ingestion/` |
| 2. Clean and validate (Pandas, fill gaps, flag bad rates, write down rules) | `dags/nairawatch/cleaning/`, README section 5 |
| 3. Store (PostgreSQL in Docker, 3 tables, SQLAlchemy, `.env`) | `docker-compose.yml`, `schema.sql`, `dags/nairawatch/loading/`, `.env.example` |
| 4. Orchestrate (one DAG, 4 tasks, daily, retries, safe re-runs, separate Airflow DB) | `dags/nairawatch_fx_dag.py`, `airflow-db` service |
| 5. Analyse (five questions, window functions, one `analysis.sql`) | `analysis.sql` |
| 6. Present (README + diagram + 5-minute slides) | `README.md`, slides |
