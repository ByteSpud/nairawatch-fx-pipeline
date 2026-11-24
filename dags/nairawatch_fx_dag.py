"""NairaWatch FX pipeline - one daily DAG.

    ingest  ->  clean  ->  load  ->  summary
    (bronze)   (silver)   (Postgres)  (gold)

* Scheduled daily (@daily, UTC).
* Every task retries 3 times with exponential back-off.
* Every task is idempotent: re-running a day never creates duplicate rows
  (bronze files are skipped if present, CSVs are overwritten, the database
  writes are upserts keyed on the tables' unique keys).
* `as_of` = the day the run happens (data_interval_end). The pipeline fetches
  the 60 days before it plus today's rate.

All the real work lives in the `nairawatch` package next to this file, so this
file only describes *order and schedule*.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

from nairawatch.alerts import notify_failure
from nairawatch.cleaning import run_clean
from nairawatch.ingestion import run_ingest
from nairawatch.loading import run_load
from nairawatch.summary import run_summary

AS_OF = "{{ data_interval_end.strftime('%Y-%m-%d') }}"

default_args = {
    "owner": "ByteSpud",
    "retries": 3,
    "retry_delay": timedelta(minutes=2),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=15),
    "on_failure_callback": notify_failure,
}

with DAG(
    dag_id="nairawatch_fx_pipeline",
    description="Daily NGN exchange rates: ingest -> clean -> load -> summary",
    default_args=default_args,
    start_date=datetime(2026, 11, 1),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,          # runs share the same staging files, so never overlap
    tags=["nairawatch", "fx", "capstone"],
) as dag:

    ingest = PythonOperator(
        task_id="ingest",
        python_callable=run_ingest,
        op_kwargs={"as_of": AS_OF},
        execution_timeout=timedelta(minutes=20),
    )
    clean = PythonOperator(
        task_id="clean",
        python_callable=run_clean,
        op_kwargs={"as_of": AS_OF},
    )
    load = PythonOperator(
        task_id="load",
        python_callable=run_load,
        op_kwargs={"as_of": AS_OF},
    )
    summary = PythonOperator(
        task_id="summary",
        python_callable=run_summary,
        op_kwargs={"as_of": AS_OF},
    )

    ingest >> clean >> load >> summary
